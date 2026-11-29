from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging
import os
import tempfile
import threading
import wave
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.schemas.api import ModelStatusResponse, TranscriptionResponse

logger = logging.getLogger(__name__)


class AudioDurationExceededError(ValueError):
    """Raised incrementally during audio decoding when duration exceeds max_audio_seconds."""

    def __init__(self, duration_seconds: float, message: str) -> None:
        super().__init__(message)
        self.duration_seconds = duration_seconds


class SpeechBusyError(RuntimeError):
    """Raised when concurrent STT admission limit is reached."""


class SpeechTimeoutError(TimeoutError):
    """Raised when STT decode/transcription exceeds configured deadline."""


def sweep_orphaned_stt_temp_files() -> int:
    """Remove any orphaned autocore_stt_* temp files left behind by prior interrupted runs."""
    removed = 0
    tmp_dir = Path(tempfile.gettempdir())
    try:
        for path in tmp_dir.glob("autocore_stt_*"):
            if path.is_file():
                try:
                    path.unlink()
                    removed += 1
                except OSError:
                    pass
    except OSError:
        pass
    return removed


def detect_audio_format(data: bytes) -> str | None:
    """Validate audio container using magic bytes rather than trusting file extensions."""
    if len(data) < 12:
        return None
    # Reject UTF-16 BOMs (FF FE / FE FF) before MP3 sync-bit checks
    if data[:2] in {b"\xff\xfe", b"\xfe\xff"}:
        return None
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "webm"
    if data[:4] == b"OggS":
        return "ogg"
    if data[:3] == b"ID3":
        return "mp3"
    if (
        data[0] == 0xFF
        and (data[1] & 0xE0) == 0xE0
        and ((data[1] >> 3) & 0x03) != 1
        and ((data[1] >> 1) & 0x03) != 0
        and ((data[2] >> 4) & 0x0F) != 0x0F
        and ((data[2] >> 2) & 0x03) != 0x03
    ):
        return "mp3"
    if data[4:8] == b"ftyp":
        return "m4a"
    return None


def _inspect_wav_duration(path: str) -> float | None:
    try:
        with wave.open(path, "rb") as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            channels = wf.getnchannels()
            if channels <= 0 or channels > 8 or rate < 800 or rate > 192000:
                return None
            if rate > 0:
                return frames / float(rate)
    except Exception:
        return None
    return None


def _decode_audio_16k_mono(path: str, max_audio_seconds: int = 60):
    """Decode audio to 16 kHz mono float32 numpy array with incremental frame-by-frame duration cap."""
    import av
    import numpy as np

    max_samples = max(1, int(max_audio_seconds)) * 16000
    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=16000)
    chunks: list[np.ndarray] = []
    total_samples = 0

    with av.open(path, mode="r") as container:
        if not container.streams.audio:
            raise ValueError("No audio stream found in container.")
        stream = container.streams.audio[0]
        channels = getattr(stream, "channels", None)
        if channels is not None and (channels <= 0 or channels > 8):
            raise ValueError("Unsupported audio channel count.")
        sample_rate = getattr(stream, "sample_rate", None)
        if sample_rate is not None and (sample_rate < 800 or sample_rate > 192000):
            raise ValueError("Unsupported audio sample rate.")

        if stream.duration is not None and stream.time_base is not None:
            est_seconds = float(stream.duration * stream.time_base)
            if est_seconds > float(max_audio_seconds) + 0.5:
                raise AudioDurationExceededError(
                    est_seconds,
                    f"Recording exceeds maximum duration of {max_audio_seconds} seconds.",
                )

        def _append_resampled(resampled_frame) -> None:
            nonlocal total_samples
            arr = resampled_frame.to_ndarray().reshape(-1)
            total_samples += len(arr)
            if total_samples > max_samples:
                raise AudioDurationExceededError(
                    total_samples / 16000.0,
                    f"Recording exceeds maximum duration of {max_audio_seconds} seconds.",
                )
            if len(arr) > 0:
                chunks.append(arr)

        for frame in container.decode(audio=0):
            for resampled in resampler.resample(frame):
                _append_resampled(resampled)
        for resampled in resampler.resample(None):
            _append_resampled(resampled)

    if not chunks:
        return np.zeros((0,), dtype=np.float32)
    pcm = np.concatenate(chunks).astype(np.float32) / 32768.0
    return pcm


class SpeechService:
    """Local CPU Faster-Whisper speech recognition service with bounded concurrency and memory caps."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._lock = threading.Lock()
        self._transcribe_lock = threading.Lock()
        self._model: Any = None
        self._state: str = "disabled" if not self.settings.stt_enabled else "not_installed"
        self._detail: str = (
            "Speech recognition disabled by configuration."
            if not self.settings.stt_enabled
            else "Faster-Whisper not initialized yet."
        )
        max_workers = max(1, self.settings.stt_max_concurrent_transcriptions)
        self._concurrency_sem = threading.BoundedSemaphore(max_workers)
        self._executor_lock = threading.Lock()
        self._executor: ThreadPoolExecutor | None = None
        self._warmup_lock = threading.Lock()
        self._warmup_started = False
        self._detect_initial_state()

    def warmup_async(self) -> bool:
        """Start non-blocking background Whisper warmup when local weights are already cached."""
        if not self.settings.stt_enabled or self._model is not None or self._state != "initializing":
            return False
        with self._warmup_lock:
            if self._warmup_started or self._model is not None or self._state != "initializing":
                return False
            self._warmup_started = True
            t = threading.Thread(
                target=self.ensure_loaded,
                kwargs={"allow_download": False},
                name="autocore-stt-warmup",
                daemon=True,
            )
            t.start()
            return True

    def _get_executor(self) -> ThreadPoolExecutor:
        with self._executor_lock:
            if self._executor is None:
                max_workers = max(1, self.settings.stt_max_concurrent_transcriptions)
                self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="autocore-stt")
            return self._executor

    def shutdown(self) -> None:
        with self._executor_lock:
            if self._executor is not None:
                self._executor.shutdown(wait=False, cancel_futures=True)
                self._executor = None

    def _detect_initial_state(self) -> None:
        if not self.settings.stt_enabled:
            self._state = "disabled"
            return
        try:
            import faster_whisper  # noqa: F401
        except ImportError:
            self._state = "not_installed"
            self._detail = "faster-whisper package is not installed; Wispr Flow dictation and text input remain available."
            return

        cache_dir = Path(self.settings.stt_cache_dir)
        target_slug = self.settings.stt_model.split("/")[-1]
        preferred = cache_dir / target_slug / "model.bin"
        model_bins = [preferred] if preferred.exists() else (list(cache_dir.glob("**/model.bin")) if cache_dir.exists() else [])
        if model_bins:
            self._state = "initializing"
            self._detail = "Cached local Whisper model found; ready to load on demand."
        else:
            self._state = "not_installed"
            self._detail = (
                f"Model weights for '{self.settings.stt_model}' are not cached yet; "
                "use Wispr Flow dictation / text input or run model setup."
            )

    def get_status(self) -> ModelStatusResponse:
        return ModelStatusResponse(
            name=self.settings.stt_model,
            state=self._state,  # type: ignore[arg-type]
            provider="faster-whisper",
            detail=self._detail,
        )

    def ensure_loaded(self, allow_download: bool = False) -> bool:
        if not self.settings.stt_enabled:
            return False
        if self._model is not None:
            self._state = "ready"
            return True

        with self._lock:
            if self._model is not None:
                self._state = "ready"
                return True
            try:
                from faster_whisper import WhisperModel
            except ImportError:
                self._state = "not_installed"
                self._detail = "faster-whisper is not installed."
                return False

            cache_dir = Path(self.settings.stt_cache_dir)
            cache_dir.mkdir(parents=True, exist_ok=True)
            target_slug = self.settings.stt_model.split("/")[-1]
            preferred = cache_dir / target_slug / "model.bin"
            model_bins = [preferred] if preferred.exists() else list(cache_dir.glob("**/model.bin"))
            has_local_weights = bool(model_bins)
            if not has_local_weights and not allow_download and not self.settings.stt_download_on_startup:
                self._state = "not_installed"
                self._detail = "Whisper model weights not downloaded yet; text and Wispr Flow input work without them."
                return False

            # Prefer explicit local directory if model.bin was pre-downloaded into cache_dir
            model_ref = (
                str(model_bins[0].parent)
                if has_local_weights and (model_bins[0].parent / "config.json").exists()
                else self.settings.stt_model
            )
            use_local_only = has_local_weights or not (allow_download or self.settings.stt_download_on_startup)

            self._state = "downloading" if not has_local_weights else "initializing"
            try:
                self._model = WhisperModel(
                    model_ref,
                    device=self.settings.stt_device,
                    compute_type=self.settings.stt_compute_type,
                    download_root=str(cache_dir),
                    local_files_only=use_local_only,
                )
                self._state = "ready"
                self._detail = f"Loaded {self.settings.stt_model} ({self.settings.stt_device}/{self.settings.stt_compute_type})."
                return True
            except Exception as exc:
                self._state = "failed"
                self._detail = f"Whisper initialization failed: {type(exc).__name__}"
                logger.warning("Whisper load failed: %s", type(exc).__name__)
                return False

    def transcribe_bytes(
        self,
        audio_bytes: bytes,
        language_hint: str | None = None,
        *,
        settings_override: Settings | None = None,
    ) -> TranscriptionResponse:
        cfg = settings_override or self.settings
        if not cfg.stt_enabled:
            return TranscriptionResponse(
                status="model_unavailable",
                text="",
                message="Local speech recognition is disabled. Use Wispr Flow dictation or type your command.",
            )

        if not audio_bytes or len(audio_bytes) < 64:
            return TranscriptionResponse(
                status="no_speech_detected",
                text="",
                message="Recording was empty. Please speak clearly or type your command.",
            )

        if len(audio_bytes) > cfg.max_audio_bytes:
            return TranscriptionResponse(
                status="transcription_failed",
                text="",
                message=f"Audio exceeds maximum allowed size ({cfg.max_audio_bytes // (1024 * 1024)} MB).",
            )

        fmt = detect_audio_format(audio_bytes)
        if fmt is None:
            return TranscriptionResponse(
                status="transcription_failed",
                text="",
                message="Unsupported or corrupted audio format. Supported formats: WAV, WebM, OGG, MP3, M4A.",
            )

        if not self.ensure_loaded(allow_download=False):
            return TranscriptionResponse(
                status="model_unavailable",
                text="",
                message=(
                    "Local Whisper speech model is not ready yet. "
                    "You can dictate using Wispr Flow or type directly into the command box."
                ),
            )

        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(prefix="autocore_stt_", suffix=f".{fmt}", delete=False) as tf:
                tf.write(audio_bytes)
                tmp_path = tf.name

            if fmt == "wav":
                wav_dur = _inspect_wav_duration(tmp_path)
                if wav_dur is not None and wav_dur > cfg.max_audio_seconds:
                    return TranscriptionResponse(
                        status="transcription_failed",
                        text="",
                        duration_seconds=round(wav_dur, 2),
                        message=f"Recording exceeds maximum duration of {cfg.max_audio_seconds} seconds.",
                    )

            audio_np = _decode_audio_16k_mono(tmp_path, max_audio_seconds=cfg.max_audio_seconds)
            duration = len(audio_np) / 16000.0
            if duration > cfg.max_audio_seconds:
                return TranscriptionResponse(
                    status="transcription_failed",
                    text="",
                    duration_seconds=round(duration, 2),
                    message=f"Recording exceeds maximum duration of {cfg.max_audio_seconds} seconds.",
                )
            if len(audio_np) < 800:
                return TranscriptionResponse(
                    status="no_speech_detected",
                    text="",
                    duration_seconds=round(duration, 2),
                    message="Recording was too short or silent.",
                )

            lang = language_hint if language_hint in {"en", "hi"} else None
            initial_prompt = (
                "कल सुबह 10 बजे डॉक्टर की अपॉइंटमेंट कैलेंडर में जोड़ दो, WhatsApp पर बता दो और reminder लगा दो।"
                if lang == "hi"
                else (
                    "Kal subah 10 baje doctor appointment calendar mein add kar do, Aman ko WhatsApp par bata do, aur reminder laga dena."
                    if lang is None
                    else None
                )
            )
            with self._transcribe_lock:
                segments, info = self._model.transcribe(
                    audio_np,
                    language=lang,
                    beam_size=cfg.stt_beam_size,
                    vad_filter=cfg.stt_vad_filter,
                    initial_prompt=initial_prompt,
                )
                text = " ".join(seg.text.strip() for seg in segments if seg.text and seg.text.strip()).strip()

            if not text:
                return TranscriptionResponse(
                    status="no_speech_detected",
                    text="",
                    language=getattr(info, "language", None),
                    duration_seconds=round(duration, 2),
                    message="No clear speech was detected in the recording. Please try again or type your request.",
                )

            return TranscriptionResponse(
                status="transcription_successful",
                text=text,
                language=getattr(info, "language", None),
                duration_seconds=round(duration, 2) if duration else None,
                requires_review=True,
                message="Transcription ready. Review or edit before generating a plan.",
            )
        except AudioDurationExceededError as exc:
            return TranscriptionResponse(
                status="transcription_failed",
                text="",
                duration_seconds=round(exc.duration_seconds, 2),
                message=f"Recording exceeds maximum duration of {cfg.max_audio_seconds} seconds.",
            )
        except Exception as exc:
            logger.warning("Audio transcription error: %s", type(exc).__name__)
            return TranscriptionResponse(
                status="transcription_failed",
                text="",
                message="Could not decode or transcribe audio. Please re-record or type your command.",
            )
        finally:
            # Privacy invariant: never retain raw microphone recordings
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    async def transcribe_bytes_async(
        self,
        audio_bytes: bytes,
        language_hint: str | None = None,
        *,
        settings_override: Settings | None = None,
    ) -> TranscriptionResponse:
        """Run CPU-bound decode and Whisper inference in bounded executor off the asyncio loop."""
        cfg = settings_override or self.settings
        if not self._concurrency_sem.acquire(blocking=False):
            raise SpeechBusyError("Speech recognition is currently busy. Please retry shortly.")

        def _worker() -> TranscriptionResponse:
            try:
                if settings_override is not None:
                    try:
                        return self.transcribe_bytes(
                            audio_bytes,
                            language_hint=language_hint,
                            settings_override=settings_override,
                        )
                    except TypeError:
                        # Support test monkeypatches of transcribe_bytes(audio_bytes, language_hint=...)
                        return self.transcribe_bytes(audio_bytes, language_hint=language_hint)
                return self.transcribe_bytes(audio_bytes, language_hint=language_hint)
            finally:
                self._concurrency_sem.release()

        loop = asyncio.get_running_loop()
        try:
            future = loop.run_in_executor(self._get_executor(), _worker)
        except Exception:
            self._concurrency_sem.release()
            raise

        try:
            return await asyncio.wait_for(future, timeout=max(0.1, float(cfg.stt_timeout_seconds)))
        except asyncio.TimeoutError as exc:
            raise SpeechTimeoutError("Speech transcription timed out.") from exc


_speech_service: SpeechService | None = None


def get_speech_service() -> SpeechService:
    global _speech_service
    if _speech_service is None:
        _speech_service = SpeechService()
    return _speech_service
