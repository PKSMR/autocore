from __future__ import annotations

import argparse
import contextlib
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
MIGRATIONS_DIR = BACKEND_DIR / "migrations"


def _resolve_default_db_path() -> Path:
    env_url = os.environ.get("AUTOCORE_DATABASE_URL", "").strip()
    if env_url.startswith("sqlite:///") and not env_url.endswith(":memory:"):
        raw = env_url.removeprefix("sqlite:///")
        p = Path(raw)
        return p if p.is_absolute() else (BACKEND_DIR / p).resolve()
    return (REPO_ROOT / "data" / "autocore.db").resolve()


def _expected_alembic_heads() -> list[str] | None:
    """Read Alembic migration heads from backend/migrations when available."""
    if not MIGRATIONS_DIR.exists():
        return None
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        cfg = Config(str(BACKEND_DIR / "alembic.ini"))
        cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
        script = ScriptDirectory.from_config(cfg)
        return sorted(script.get_heads())
    except Exception:
        return None


def verify_sqlite_backup(backup_path: Path) -> dict[str, Any]:
    """Run integrity, foreign-key, Alembic head, and table-count checks on a SQLite DB."""
    if not backup_path.exists() or not backup_path.is_file():
        raise FileNotFoundError(f"Backup file not found: {backup_path}")
    if backup_path.stat().st_size == 0:
        raise ValueError(f"Backup file is empty: {backup_path}")

    with contextlib.closing(sqlite3.connect(str(backup_path), timeout=10.0)) as conn:
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")

        integrity_rows = conn.execute("PRAGMA integrity_check;").fetchall()
        integrity_values = [row[0] for row in integrity_rows]
        if integrity_values != ["ok"]:
            raise RuntimeError(f"SQLite integrity_check failed: {integrity_values}")

        fk_rows = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_rows:
            raise RuntimeError(f"SQLite foreign_key_check failed: {fk_rows}")

        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        if "alembic_version" not in tables:
            raise RuntimeError("Missing 'alembic_version' table; database schema is uninitialized.")

        alembic_versions = sorted(
            row[0] for row in conn.execute("SELECT version_num FROM alembic_version").fetchall()
        )
        expected_heads = _expected_alembic_heads()
        if expected_heads is not None and alembic_versions != expected_heads:
            raise RuntimeError(
                f"Alembic head mismatch: found {alembic_versions}, expected {expected_heads}."
            )
        if not alembic_versions:
            raise RuntimeError("No Alembic revision recorded in 'alembic_version'.")

        table_counts: dict[str, int] = {}
        for tbl in tables:
            quoted = '"' + tbl.replace('"', '""') + '"'
            table_counts[tbl] = int(conn.execute(f"SELECT COUNT(*) FROM {quoted}").fetchone()[0])

    return {
        "status": "ok",
        "path": str(backup_path),
        "integrity_check": "ok",
        "foreign_key_check": "ok",
        "alembic_versions": alembic_versions,
        "expected_heads": expected_heads,
        "table_counts": table_counts,
    }


def backup_sqlite_db(source_path: Path, dest_path: Path) -> dict[str, Any]:
    """Create a WAL-consistent online snapshot using sqlite3.Connection.backup() and verify it."""
    if not source_path.exists() or not source_path.is_file():
        raise FileNotFoundError(f"Source database not found: {source_path}")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest_path.with_name(f".{dest_path.name}.tmp")
    tmp_dest.unlink(missing_ok=True)

    try:
        with contextlib.closing(sqlite3.connect(str(source_path), timeout=10.0)) as src:
            src.execute("PRAGMA busy_timeout=5000;")
            src.execute("PRAGMA query_only=ON;")
            with contextlib.closing(sqlite3.connect(str(tmp_dest), timeout=10.0)) as dst:
                dst.execute("PRAGMA busy_timeout=5000;")
                src.backup(dst)
                dst.commit()

        verification = verify_sqlite_backup(tmp_dest)
        os.replace(tmp_dest, dest_path)
    except Exception:
        tmp_dest.unlink(missing_ok=True)
        raise

    verification["path"] = str(dest_path)
    verification["source"] = str(source_path)
    return verification


def _ensure_target_not_active(target_path: Path, force: bool) -> None:
    """Refuse to overwrite an actively locked or uncheckpointed WAL target unless safe."""
    wal_path = Path(f"{target_path}-wal")
    if wal_path.exists() and wal_path.stat().st_size > 0 and not force:
        raise RuntimeError(
            f"Target database has a non-empty WAL sidecar ({wal_path}). "
            "Stop AutoCore before restoring, or pass --force if the target is stopped."
        )
    if target_path.exists():
        # Probe exclusive lock with a short timeout to reject live active writers.
        try:
            with contextlib.closing(sqlite3.connect(str(target_path), timeout=0.25)) as probe:
                probe.execute("BEGIN EXCLUSIVE;")
                probe.rollback()
        except sqlite3.OperationalError as exc:
            raise RuntimeError(
                f"Target database '{target_path}' appears to be in use by an active process: {exc}"
            ) from exc


def restore_sqlite_backup(backup_path: Path, target_path: Path, force: bool = False) -> dict[str, Any]:
    """Verify a backup and safely restore it into a stopped or disposable target using sqlite3.backup()."""
    verify_sqlite_backup(backup_path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    _ensure_target_not_active(target_path, force=force)

    tmp_target = target_path.with_name(f".{target_path.name}.restore.tmp")
    tmp_target.unlink(missing_ok=True)
    try:
        with contextlib.closing(sqlite3.connect(str(backup_path), timeout=10.0)) as src:
            src.execute("PRAGMA busy_timeout=5000;")
            src.execute("PRAGMA query_only=ON;")
            with contextlib.closing(sqlite3.connect(str(tmp_target), timeout=10.0)) as dst:
                dst.execute("PRAGMA busy_timeout=5000;")
                src.backup(dst)
                dst.commit()

        verify_sqlite_backup(tmp_target)
        # Remove stale WAL/SHM sidecars so prior frames never replay over the restored snapshot.
        Path(f"{target_path}-wal").unlink(missing_ok=True)
        Path(f"{target_path}-shm").unlink(missing_ok=True)
        os.replace(tmp_target, target_path)
    except Exception:
        tmp_target.unlink(missing_ok=True)
        raise

    result = verify_sqlite_backup(target_path)
    result["restored_from"] = str(backup_path)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="AutoCore SQLite WAL-safe backup, verification, and restore utility."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--backup", metavar="DEST", help="Snapshot source database to DEST using sqlite3.backup().")
    mode.add_argument("--verify", metavar="BACKUP_PATH", help="Verify integrity, foreign keys, and Alembic head.")
    mode.add_argument("--restore", metavar="BACKUP_PATH", help="Restore BACKUP_PATH into --target safely.")

    parser.add_argument(
        "--source",
        metavar="SRC",
        help="Source SQLite database path for --backup (defaults to AUTOCORE_DATABASE_URL or data/autocore.db).",
    )
    parser.add_argument(
        "--target",
        metavar="DEST",
        help="Target database path for --restore.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Allow restoring over a stopped target even if a non-empty -wal sidecar exists.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.backup:
            src = Path(args.source).resolve() if args.source else _resolve_default_db_path()
            dest = Path(args.backup).resolve()
            report = backup_sqlite_db(src, dest)
        elif args.verify:
            report = verify_sqlite_backup(Path(args.verify).resolve())
        else:
            if not args.target:
                parser.error("--restore requires --target DEST")
            report = restore_sqlite_backup(
                Path(args.restore).resolve(),
                Path(args.target).resolve(),
                force=args.force,
            )
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, indent=2), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
