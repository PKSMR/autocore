"""Keyless, pinned, SHA-256 verified model downloader for AutoCore (LFM3-1.7B + Faster-Whisper)."""
from __future__ import annotations

import argparse
import hashlib
import os
import socket
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ModelArtifact:
    rel_path: str
    url: str
    expected_bytes: int
    sha256: str


# Pinned immutable Hugging Face revisions (no mutable /resolve/main/ URLs)
LFM3_REV = "cd0c74c575b5c416f3011b5b4c298077f26ca8c2"
WHISPER_SMALL_REV = "536b0662742c02347bc0e980a01041f333bce120"
WHISPER_BASE_REV = "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"

WHISPER_SMALL_ARTIFACTS = [
    ModelArtifact(
        "whisper/faster-whisper-small/config.json",
        f"https://huggingface.co/Systran/faster-whisper-small/resolve/{WHISPER_SMALL_REV}/config.json",
        2370,
        "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828",
    ),
    ModelArtifact(
        "whisper/faster-whisper-small/model.bin",
        f"https://huggingface.co/Systran/faster-whisper-small/resolve/{WHISPER_SMALL_REV}/model.bin",
        483546902,
        "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671",
    ),
    ModelArtifact(
        "whisper/faster-whisper-small/tokenizer.json",
        f"https://huggingface.co/Systran/faster-whisper-small/resolve/{WHISPER_SMALL_REV}/tokenizer.json",
        2203239,
        "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    ),
    ModelArtifact(
        "whisper/faster-whisper-small/vocabulary.txt",
        f"https://huggingface.co/Systran/faster-whisper-small/resolve/{WHISPER_SMALL_REV}/vocabulary.txt",
        459861,
        "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    ),
]

WHISPER_BASE_ARTIFACTS = [
    ModelArtifact(
        "whisper/faster-whisper-base/config.json",
        f"https://huggingface.co/Systran/faster-whisper-base/resolve/{WHISPER_BASE_REV}/config.json",
        2309,
        "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a",
    ),
    ModelArtifact(
        "whisper/faster-whisper-base/model.bin",
        f"https://huggingface.co/Systran/faster-whisper-base/resolve/{WHISPER_BASE_REV}/model.bin",
        145217532,
        "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9",
    ),
    ModelArtifact(
        "whisper/faster-whisper-base/tokenizer.json",
        f"https://huggingface.co/Systran/faster-whisper-base/resolve/{WHISPER_BASE_REV}/tokenizer.json",
        2203239,
        "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab",
    ),
    ModelArtifact(
        "whisper/faster-whisper-base/vocabulary.txt",
        f"https://huggingface.co/Systran/faster-whisper-base/resolve/{WHISPER_BASE_REV}/vocabulary.txt",
        459861,
        "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913",
    ),
]

LLM_ARTIFACTS = [
    ModelArtifact(
        "llm/LFM3-1.7B-Q4_K_M.gguf",
        f"https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF/resolve/{LFM3_REV}/LFM3-1.7B-Q4_K_M.gguf",
        1099627808,
        "3793e1e6e2266919d6e015287221b41100175a98eddaba92e111aed3b05c93c4",
    ),
    ModelArtifact(
        "llm/LFM3_LICENSE.txt",
        f"https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF/resolve/{LFM3_REV}/LICENSE",
        10574,
        "4d28ca14dedc0b3d0fcc2b3339f0e79931faa33874f3d24f522183a8fc70068c",
    ),
]


def _prefer_ipv4_if_ipv6_broken() -> None:
    """Use IPv4 DNS resolution when IPv6 routing is unavailable, preserving full TLS verification."""
    orig_getaddrinfo = socket.getaddrinfo

    def _ipv4_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if family == 0:
            try:
                return orig_getaddrinfo(host, port, socket.AF_INET, type, proto, flags)
            except socket.gaierror:
                pass
        return orig_getaddrinfo(host, port, family, type, proto, flags)

    socket.getaddrinfo = _ipv4_getaddrinfo  # type: ignore[assignment]


def verify_file_integrity(path: Path, expected_bytes: int, expected_sha256: str) -> bool:
    if not path.is_file() or path.stat().st_size != expected_bytes:
        return False
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest().lower() == expected_sha256.lower()


def _probe_range(url: str) -> tuple[int | None, bool]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "AutoCore-ModelSetup/1.1"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        final_url = resp.geturl()
        size_str = resp.headers.get("Content-Length")
        accepts = "bytes" in (resp.headers.get("Accept-Ranges") or "").lower()
    if final_url != url:
        req2 = urllib.request.Request(final_url, method="HEAD", headers={"User-Agent": "AutoCore-ModelSetup/1.1"})
        with urllib.request.urlopen(req2, timeout=30) as resp2:
            size_str = resp2.headers.get("Content-Length") or size_str
            accepts = accepts or ("bytes" in (resp2.headers.get("Accept-Ranges") or "").lower())
    return (int(size_str) if size_str and size_str.isdigit() else None), accepts


def _download_chunk(url: str, start: int, end: int, part_path: Path) -> None:
    expected = end - start + 1
    if part_path.exists() and part_path.stat().st_size == expected:
        return
    # Remove truncated/corrupt chunk cleanly before retrying
    part_path.unlink(missing_ok=True)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "AutoCore-ModelSetup/1.1", "Range": f"bytes={start}-{end}"},
    )
    with urllib.request.urlopen(req, timeout=180) as resp, open(part_path, "wb") as out:
        while True:
            buf = resp.read(512 * 1024)
            if not buf:
                break
            out.write(buf)
    if part_path.stat().st_size != expected:
        part_path.unlink(missing_ok=True)
        raise RuntimeError(f"Chunk {part_path.name} incomplete; safe cleanup applied for retry.")


def download_artifact(art: ModelArtifact, root: Path, workers: int = 8) -> None:
    dest = root / art.rel_path
    if dest.exists():
        if verify_file_integrity(dest, art.expected_bytes, art.sha256):
            print(f"[verified] {dest} ({art.expected_bytes} bytes, sha256 ok)")
            return
        print(f"[warn] {dest} failed SHA-256/size verification; re-downloading cleanly.")
        dest.unlink(missing_ok=True)

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.unlink(missing_ok=True)

    total_size, accepts_ranges = _probe_range(art.url)
    if accepts_ranges and total_size == art.expected_bytes and total_size > 32 * 1024 * 1024 and workers > 1:
        print(f"[download] {art.rel_path} ({total_size / (1024 * 1024):.1f} MB in {workers} parallel ranges)")
        chunk_size = total_size // workers
        ranges: list[tuple[int, int, Path]] = []
        for idx in range(workers):
            s = idx * chunk_size
            e = (total_size - 1) if idx == workers - 1 else ((idx + 1) * chunk_size - 1)
            ranges.append((s, e, dest.with_suffix(f"{dest.suffix}.part{idx}")))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_download_chunk, art.url, s, e, p) for s, e, p in ranges]
            for f in futs:
                f.result()
        with open(tmp, "wb") as out:
            for _, _, p in ranges:
                with open(p, "rb") as src:
                    while True:
                        buf = src.read(1024 * 1024)
                        if not buf:
                            break
                        out.write(buf)
                p.unlink(missing_ok=True)
    else:
        print(f"[download] {art.rel_path}")
        req = urllib.request.Request(art.url, headers={"User-Agent": "AutoCore-ModelSetup/1.1"})
        with urllib.request.urlopen(req, timeout=180) as resp, open(tmp, "wb") as out:
            while True:
                chunk = resp.read(512 * 1024)
                if not chunk:
                    break
                out.write(chunk)

    if not verify_file_integrity(tmp, art.expected_bytes, art.sha256):
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum verification failed for {art.rel_path}; corrupted file rejected.")

    os.replace(tmp, dest)
    print(f"[done] {dest} ({dest.stat().st_size} bytes, sha256 verified)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download and SHA-256 verify AutoCore local CPU models.")
    parser.add_argument("--models-dir", default="models", help="Target directory for cached model weights.")
    parser.add_argument("--whisper-only", action="store_true", help="Download only Faster-Whisper.")
    parser.add_argument("--whisper-model", choices=["small", "base", "both"], default="small", help="Which Whisper model(s) to download/verify (default: small).")
    parser.add_argument("--llm-only", action="store_true", help="Download only LFM3-1.7B Q4_K_M GGUF.")
    parser.add_argument("--verify-only", action="store_true", help="Only verify already cached model files without downloading.")
    args = parser.parse_args()
    _prefer_ipv4_if_ipv6_broken()

    root = Path(args.models_dir)
    artifacts: list[ModelArtifact] = []
    if not args.llm_only:
        if args.whisper_model in ("small", "both"):
            artifacts.extend(WHISPER_SMALL_ARTIFACTS)
        if args.whisper_model in ("base", "both"):
            artifacts.extend(WHISPER_BASE_ARTIFACTS)
    if not args.whisper_only:
        artifacts.extend(LLM_ARTIFACTS)

    if args.verify_only:
        all_ok = True
        for art in artifacts:
            ok = verify_file_integrity(root / art.rel_path, art.expected_bytes, art.sha256)
            print(f"[{'OK' if ok else 'FAIL'}] {art.rel_path}")
            all_ok = all_ok and ok
        raise SystemExit(0 if all_ok else 1)

    for art in artifacts:
        download_artifact(art, root)


if __name__ == "__main__":
    main()
