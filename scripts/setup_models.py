"""Keyless local model downloader and integrity setup script for AutoCore (LFM3-1.7B + Faster-Whisper)."""
from __future__ import annotations

import argparse
import os
import socket
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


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


WHISPER_BASE_FILES = {
    "config.json": "https://huggingface.co/Systran/faster-whisper-base/resolve/main/config.json",
    "model.bin": "https://huggingface.co/Systran/faster-whisper-base/resolve/main/model.bin",
    "tokenizer.json": "https://huggingface.co/Systran/faster-whisper-base/resolve/main/tokenizer.json",
    "vocabulary.txt": "https://huggingface.co/Systran/faster-whisper-base/resolve/main/vocabulary.txt",
}

WHISPER_SMALL_FILES = {
    "config.json": "https://huggingface.co/Systran/faster-whisper-small/resolve/main/config.json",
    "model.bin": "https://huggingface.co/Systran/faster-whisper-small/resolve/main/model.bin",
    "tokenizer.json": "https://huggingface.co/Systran/faster-whisper-small/resolve/main/tokenizer.json",
    "vocabulary.txt": "https://huggingface.co/Systran/faster-whisper-small/resolve/main/vocabulary.txt",
}

LLM_MODEL_URL = "https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF/resolve/main/LFM3-1.7B-Q4_K_M.gguf"
LLM_MODEL_FILE = "LFM3-1.7B-Q4_K_M.gguf"
LLM_LICENSE_URL = "https://huggingface.co/LiquidAI/LFM3-1.7B-GGUF/resolve/main/LICENSE"


def _probe_range(url: str) -> tuple[int | None, bool]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "AutoCore-ModelSetup/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        final_url = resp.geturl()
        size_str = resp.headers.get("Content-Length")
        accepts = "bytes" in (resp.headers.get("Accept-Ranges") or "").lower()
    if final_url != url:
        req2 = urllib.request.Request(final_url, method="HEAD", headers={"User-Agent": "AutoCore-ModelSetup/1.0"})
        with urllib.request.urlopen(req2, timeout=30) as resp2:
            size_str = resp2.headers.get("Content-Length") or size_str
            accepts = accepts or ("bytes" in (resp2.headers.get("Accept-Ranges") or "").lower())
    return (int(size_str) if size_str and size_str.isdigit() else None), accepts


def _download_chunk(url: str, start: int, end: int, part_path: Path) -> None:
    expected = end - start + 1
    if part_path.exists() and part_path.stat().st_size == expected:
        return
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "AutoCore-ModelSetup/1.0", "Range": f"bytes={start}-{end}"},
    )
    with urllib.request.urlopen(req, timeout=180) as resp, open(part_path, "wb") as out:
        while True:
            buf = resp.read(512 * 1024)
            if not buf:
                break
            out.write(buf)


def download_file(url: str, dest: Path, workers: int = 8) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"[skip] {dest} already exists ({dest.stat().st_size} bytes)")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")

    total_size, accepts_ranges = _probe_range(url)
    if accepts_ranges and total_size and total_size > 32 * 1024 * 1024 and workers > 1:
        print(f"[download] {url} -> {dest} ({total_size / (1024 * 1024):.1f} MB in {workers} parallel ranges)")
        chunk_size = total_size // workers
        ranges: list[tuple[int, int, Path]] = []
        for idx in range(workers):
            s = idx * chunk_size
            e = (total_size - 1) if idx == workers - 1 else ((idx + 1) * chunk_size - 1)
            ranges.append((s, e, dest.with_suffix(f"{dest.suffix}.part{idx}")))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_download_chunk, url, s, e, p) for s, e, p in ranges]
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
        os.replace(tmp, dest)
        print(f"[done] {dest} ({dest.stat().st_size} bytes)")
        return

    print(f"[download] {url} -> {dest}")
    req = urllib.request.Request(url, headers={"User-Agent": "AutoCore-ModelSetup/1.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
        while True:
            chunk = resp.read(512 * 1024)
            if not chunk:
                break
            out.write(chunk)
    os.replace(tmp, dest)
    print(f"[done] {dest} ({dest.stat().st_size} bytes)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download AutoCore local CPU models (keyless).")
    parser.add_argument("--models-dir", default="models", help="Target directory for cached model weights.")
    parser.add_argument("--whisper-only", action="store_true", help="Download only Faster-Whisper.")
    parser.add_argument("--whisper-model", choices=["base", "small", "both"], default="base", help="Which Whisper model(s) to download.")
    parser.add_argument("--llm-only", action="store_true", help="Download only LFM3-1.7B Q4_K_M GGUF.")
    args = parser.parse_args()
    _prefer_ipv4_if_ipv6_broken()

    root = Path(args.models_dir)
    if not args.llm_only:
        if args.whisper_model in ("base", "both"):
            whisper_dir = root / "whisper" / "faster-whisper-base"
            for name, url in WHISPER_BASE_FILES.items():
                download_file(url, whisper_dir / name)
        if args.whisper_model in ("small", "both"):
            whisper_dir = root / "whisper" / "faster-whisper-small"
            for name, url in WHISPER_SMALL_FILES.items():
                download_file(url, whisper_dir / name)

    if not args.whisper_only:
        download_file(LLM_MODEL_URL, root / "llm" / LLM_MODEL_FILE)
        download_file(LLM_LICENSE_URL, root / "llm" / "LFM3_LICENSE.txt")


if __name__ == "__main__":
    main()
