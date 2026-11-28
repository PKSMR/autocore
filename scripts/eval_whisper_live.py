"""Live Faster-Whisper Base verification with genuine spoken English, Hindi, and Hinglish audio."""
from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.core.config import Settings
from app.speech.engine import SpeechService

TEST_UTTERANCES = [
    ("english_cal", "en-IN-NeerjaNeural", "en", "Tomorrow morning at ten add my doctor appointment to the calendar and set a reminder one hour before."),
    ("hindi_cal", "hi-IN-SwaraNeural", "hi", "कल सुबह दस बजे डॉक्टर की अपॉइंटमेंट कैलेंडर में जोड़ दें और एक घंटे पहले रिमाइंडर लगा दें।"),
    ("hinglish_mix", "en-IN-NeerjaNeural", None, "Kal subah ten AM doctor appointment add karo aur Aman ko WhatsApp par bata dena."),
    ("english_corr", "en-IN-NeerjaNeural", "en", "Actually change it to eleven AM and remove the email action."),
]


async def _synth_mp3(voice: str, text: str, out_path: Path) -> None:
    import edge_tts
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(str(out_path))


def main() -> int:
    settings = Settings(
        stt_enabled=True,
        stt_model="Systran/faster-whisper-base",
        stt_device="cpu",
        stt_compute_type="int8",
        stt_cache_dir=str(Path(__file__).resolve().parents[1] / "models" / "whisper"),
        stt_download_on_startup=False,
    )
    svc = SpeechService(settings)
    print("Initial STT status:", svc.get_status().model_dump())

    t0 = time.perf_counter()
    loaded = svc.ensure_loaded(allow_download=False)
    cold_load_s = time.perf_counter() - t0
    print(f"Loaded={loaded} cold_load={cold_load_s:.2f}s status={svc.get_status().model_dump()}")
    if not loaded:
        return 1

    with tempfile.TemporaryDirectory() as td:
        for cid, voice, lang_hint, text in TEST_UTTERANCES:
            mp3_path = Path(td) / f"{cid}.mp3"
            asyncio.run(_synth_mp3(voice, text, mp3_path))
            audio_bytes = mp3_path.read_bytes()

            t1 = time.perf_counter()
            res = svc.transcribe_bytes(audio_bytes, language_hint=lang_hint)
            dt_s = time.perf_counter() - t1
            print(
                f"[{cid}] {dt_s:.2f}s | status={res.status} | detected_lang={res.language} "
                f"| dur={res.duration_seconds}s | expected={text!r} | got={res.text!r}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
