"""Compare Faster-Whisper Base vs Small across English, Hindi, Hinglish, speed, noise, and silence."""
from __future__ import annotations

import asyncio
import io
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import Settings
from app.speech.engine import SpeechService, _decode_audio_16k_mono

CASES = [
    ("en_compound", "en-IN-NeerjaNeural", "+0%", "en", False, "Tomorrow morning at 10 add doctor appointment and set a reminder one hour before."),
    ("hinglish_3act", "en-IN-NeerjaNeural", "+0%", None, False, "Kal subah 10 baje doctor ki appointment calendar mein add kar do, Aman ko WhatsApp par bata do aur ek ghante pehle reminder laga dena."),
    ("hinglish_fast", "en-IN-NeerjaNeural", "+25%", None, False, "10 nahi, 11 baje kar do."),
    ("hinglish_slow", "en-IN-NeerjaNeural", "-20%", None, False, "Aman ko mat bhejna, Rahul ko bhejna."),
    ("hindi_devanagari", "hi-IN-SwaraNeural", "+0%", "hi", False, "कल सुबह दस बजे डॉक्टर की अपॉइंटमेंट कैलेंडर में जोड़ दें और एक घंटे पहले रिमाइंडर लगा दें।"),
    ("en_noisy_15db", "en-IN-NeerjaNeural", "+0%", "en", True, "Schedule meeting on Friday at 3:30 PM with Dr. Meera Nair."),
    ("hinglish_noisy", "en-IN-NeerjaNeural", "+0%", None, True, "Kal subah 9 baje dentist appointment add karo aur Rahul ko email bhejna."),
    ("incomplete_short", "en-IN-NeerjaNeural", "+0%", None, False, "Kal subah"),
]


async def _synth(voice: str, rate: str, text: str, path: Path) -> None:
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate).save(str(path))


def _add_noise_to_wav(mp3_path: Path, snr_db: float = 15.0) -> bytes:
    pcm = _decode_audio_16k_mono(str(mp3_path))
    rms_sig = float(np.sqrt(np.mean(pcm ** 2)) + 1e-8)
    rms_noise = rms_sig / (10.0 ** (snr_db / 20.0))
    rng = np.random.default_rng(42)
    noisy = np.clip(pcm + rng.normal(0.0, rms_noise, size=pcm.shape).astype(np.float32), -1.0, 1.0)
    int16 = (noisy * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(int16.tobytes())
    return buf.getvalue()


def _silence_wav(seconds: float = 1.5) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buf.getvalue()


def _dir_size_mb(p: Path) -> float:
    return sum(f.stat().st_size for f in p.rglob("*") if f.is_file()) / (1024 * 1024)


def run_model(model_tag: str, cache_subdir: Path) -> None:
    import subprocess
    import os

    def _rss_mb() -> float:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {os.getpid()}).WorkingSet64"],
            text=True,
        ).strip()
        return int(out) / (1024 * 1024)

    rss_before = _rss_mb()
    svc = SpeechService(
        Settings(
            stt_enabled=True,
            stt_model=f"Systran/{model_tag}",
            stt_device="cpu",
            stt_compute_type="int8",
            stt_cache_dir=str(cache_subdir),
            stt_download_on_startup=False,
        )
    )
    t0 = time.perf_counter()
    ok = svc.ensure_loaded(allow_download=False)
    cold_s = time.perf_counter() - t0
    rss_loaded = _rss_mb()
    print(f"\n=== {model_tag} (disk={_dir_size_mb(cache_subdir):.1f} MB | loaded={ok} | cold={cold_s:.2f}s | delta_rss={rss_loaded - rss_before:.1f} MB) ===")
    if not ok:
        print("NOT AVAILABLE:", svc.get_status())
        return

    with tempfile.TemporaryDirectory() as td:
        for cid, voice, rate, lang_hint, add_noise, expected in CASES:
            mp3 = Path(td) / f"{cid}.mp3"
            asyncio.run(_synth(voice, rate, expected, mp3))
            audio_bytes = _add_noise_to_wav(mp3) if add_noise else mp3.read_bytes()
            t1 = time.perf_counter()
            res = svc.transcribe_bytes(audio_bytes, language_hint=lang_hint)
            dt = time.perf_counter() - t1
            print(f"  [{cid:16s}] {dt:4.2f}s | {res.status:24s} | lang={str(res.language):4s} | got={res.text!r}")

        t1 = time.perf_counter()
        sil = svc.transcribe_bytes(_silence_wav(1.5))
        print(f"  [{'silence_1.5s':16s}] {time.perf_counter() - t1:4.2f}s | {sil.status:24s} | got={sil.text!r}")


def main() -> int:
    root = Path(__file__).resolve().parents[1] / "models" / "whisper"
    for tag in ("faster-whisper-base", "faster-whisper-small"):
        sub = root / tag
        if sub.exists():
            # Run each in a fresh subprocess so RSS measurement is isolated per model
            import subprocess
            subprocess.run([sys.executable, __file__, "--single", tag], check=True)
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--single":
        tag = sys.argv[2]
        run_model(tag, Path(__file__).resolve().parents[1] / "models" / "whisper" / tag)
    else:
        raise SystemExit(main())
