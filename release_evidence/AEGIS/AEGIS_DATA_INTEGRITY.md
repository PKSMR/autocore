# Operation Aegis — Data Integrity, Retrieval, Undo & Portability Report

## 1. Pre-Limit SQL Retrieval Filtering (`backend/app/services/retrieval.py`)

**Defect Remediated (`AEG-04`):** Prior retrieval logic fetched `LIMIT N` rows first and applied `status_filter` / `channel_filter` afterward in Python, hiding valid matching records beyond page 1 and reporting misleading counts.

**Implemented Controls (`1c214f7`):**
- `status_filter` and `channel_filter` are translated directly into SQLAlchemy `.where(...)` predicates **before** ordering, `COUNT(*)`, and `.limit(limit)`.
- Response metadata includes exact `total_count`, `returned_count`, `limit`, and `has_more` (`returned_count < total_count`).
- Bilingual EN/HI retrieval summaries dynamically reflect filtered result sets and overflow (`has_more=True`), verified in `test_aegis_data_and_session.py`.

---

## 2. Bounded Compensating Undo (`backend/app/services/undo.py`, `backend/app/api/v1/router.py`)

**Defect Remediated (`AEG-05`):** Removed unsafe fallback matching that could guess a loosely related action target when exact target criteria failed.

**Implemented Controls:**
- `filter_undo_candidates` filters strictly by resolved domain type, text tokens, or explicit target reference; unmatched queries (e.g. `"undo last reminder"` when zero eligible reminders exist or `"undo task NonExistentXYZ"`) return `undo_candidates=[]` cleanly with zero proposal created.
- Voice-routed undo requires a `ConfirmationProposalRecord` bound to `action_id`, `target_record_id`, and `expected_target_updated_at`. Direct `POST /api/v1/undo` likewise rejects `expected_target_updated_at` mismatches with `status="rejected"`, `reason_code="INTERVENING_EDIT"`, and returns `already_reverted=True` on idempotent repeats (`completed` -> `already_reverted`).

---

## 3. Streaming Size-Capped & Strictly Validated Import/Export (`backend/app/services/portability.py`, `backend/app/api/v1/router.py`)

**Defect Remediated (`AEG-09`):** Eliminated pre-parse OOM/DoS buffering and permissive coercion in JSON data import.

**Implemented Controls:**
- `_read_import_body(request, max_bytes=MAX_IMPORT_BYTES)` reads `request.stream()` chunk-by-chunk, aborts as soon as cumulative bytes exceed **`2 MiB` (`2,097,152` bytes)**, AND enforces fast rejection on declared `Content-Length > 2 MiB` — defending even against chunked transfer encoding or spoofed `Content-Length: 128` headers with `HTTP 413`.
- **Strict Boolean Parameter Parsing:** `parse_strict_bool` accepts only true booleans or exact `"true"`/`"false"` JSON/query semantics where appropriate, rejecting strings like `replace_existing="false"` or `"0"` / `?replace_existing=0` cleanly with `HTTP 422` (`aegis-reviewer` Vector 8).
- **Structural & Referential Bounds:**
  - `MAX_IMPORT_DEPTH = 12` (rejects deeply nested JSON DoS objects with `422`).
  - `MAX_IMPORT_ENTITIES = 5000` (rejects oversized bundles with `422`).
  - Strict IANA `ZoneInfo` validation (`Mars/Olympus` rejected `422`).
  - `end_at_utc <= start_at_utc` rejected `422`; dangling foreign keys (e.g., `event_id="evt_missing"` on reminders) rejected `422`.
- **`expected_preview_hash` Binding:** Preview computes a canonical SHA-256 hash (`preview_hash`) over the normalized import payload; `/import/apply` requires `expected_preview_hash` matching when supplied and fails closed (`422`) on tampering between preview and apply.
- **CSV Formula Injection Hygiene:** Exported CSV fields escape leading `=`, `+`, `-`, `@`, `\t`, and `\r`.

---

## 4. Database Migrations & SQLite WAL Integrity

- Added Alembic migration `0003_aegis_confirmations_and_sessions` (`demo_sessions`, `confirmation_proposals`) cleanly on top of `0002_omega_enhancements`.
- Verified `scripts/backup_db.py` WAL-safe live SQLite `--backup` -> `--verify` -> `--restore --force` roundtrip at revision `0003_aegis_confirmations_and_sessions`, returning `foreign_key_check="ok"` and `integrity_check="ok"`.
