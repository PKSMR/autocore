import { useCallback, useEffect, useRef, useState } from "react";

export const MAX_RECORDING_SECONDS = 60;
export const MAX_AUDIO_BYTES = 10 * 1024 * 1024; // 10 MB backend limit

export type RecorderStatus = "idle" | "requesting_permission" | "recording" | "error";

export type RecorderErrorCode =
  | "UNSUPPORTED_BROWSER"
  | "INSECURE_CONTEXT"
  | "PERMISSION_DENIED"
  | "NO_MICROPHONE"
  | "DEVICE_DISCONNECTED"
  | "EMPTY_AUDIO"
  | "PAYLOAD_TOO_LARGE"
  | "RECORDING_FAILED";

export interface RecordedAudioResult {
  blob: Blob;
  mimeType: string;
  durationSeconds: number;
  stoppedAtLimit: boolean;
}

export interface UseVoiceRecorderOptions {
  onRecordingComplete?: (result: RecordedAudioResult) => void;
}

const PREFERRED_MIME_TYPES = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/ogg",
  "audio/mp4",
];

function detectSupportedMimeType(): string {
  if (typeof MediaRecorder === "undefined" || typeof MediaRecorder.isTypeSupported !== "function") {
    return "";
  }
  for (const mime of PREFERRED_MIME_TYPES) {
    if (MediaRecorder.isTypeSupported(mime)) {
      return mime;
    }
  }
  return "";
}

function mapMediaError(err: unknown): { code: RecorderErrorCode; message: string } {
  if (err instanceof DOMException) {
    if (err.name === "NotAllowedError" || err.name === "PermissionDeniedError") {
      return {
        code: "PERMISSION_DENIED",
        message:
          "Microphone permission was denied. Allow microphone access in your browser or use typing / Wispr Flow below.",
      };
    }
    if (err.name === "NotFoundError" || err.name === "DevicesNotFoundError") {
      return {
        code: "NO_MICROPHONE",
        message:
          "No microphone was found on this device. You can still type or dictate with Wispr Flow.",
      };
    }
    if (err.name === "NotReadableError" || err.name === "AbortError") {
      return {
        code: "RECORDING_FAILED",
        message:
          "The microphone is busy or could not be started. Try again or type your instruction.",
      };
    }
  }
  return {
    code: "RECORDING_FAILED",
    message: "Unable to record audio right now. You can type or dictate with Wispr Flow.",
  };
}

export function useVoiceRecorder(options?: UseVoiceRecorderOptions) {
  const [status, setStatus] = useState<RecorderStatus>("idle");
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);
  const [audioLevel, setAudioLevel] = useState<number>(0);
  const [errorCode, setErrorCode] = useState<RecorderErrorCode | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const isBrowserSupported =
    typeof navigator !== "undefined" &&
    typeof navigator.mediaDevices?.getUserMedia === "function" &&
    typeof MediaRecorder !== "undefined";

  const isSecureContext =
    typeof window === "undefined" ? true : window.isSecureContext !== false;

  const streamRef = useRef<MediaStream | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const totalBytesRef = useRef<number>(0);
  const timerRef = useRef<number | null>(null);
  const levelRafRef = useRef<number | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const startedAtRef = useRef<number>(0);
  const sessionIdRef = useRef<number>(0);
  const isStartingRef = useRef<boolean>(false);
  const cancelledRef = useRef<boolean>(false);
  const limitReachedRef = useRef<boolean>(false);
  const sizeExceededRef = useRef<boolean>(false);
  const onCompleteRef = useRef(options?.onRecordingComplete);
  onCompleteRef.current = options?.onRecordingComplete;

  const cleanupResources = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (levelRafRef.current !== null) {
      window.cancelAnimationFrame(levelRafRef.current);
      levelRafRef.current = null;
    }
    if (audioCtxRef.current) {
      void audioCtxRef.current.close().catch(() => undefined);
      audioCtxRef.current = null;
    }
    if (recorderRef.current) {
      recorderRef.current.ondataavailable = null;
      recorderRef.current.onerror = null;
      recorderRef.current.onstop = null;
      recorderRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.onended = null;
        track.stop();
      }
      streamRef.current = null;
    }
    setAudioLevel(0);
  }, []);

  const clearError = useCallback(() => {
    setErrorCode(null);
    setErrorMessage(null);
    setStatus((prev) => (prev === "error" ? "idle" : prev));
  }, []);

  const cancelRecording = useCallback(() => {
    sessionIdRef.current += 1;
    isStartingRef.current = false;
    cancelledRef.current = true;
    const rec = recorderRef.current;
    if (rec) {
      rec.ondataavailable = null;
      rec.onerror = null;
      rec.onstop = null;
      if (rec.state !== "inactive") {
        try {
          rec.stop();
        } catch {
          // Ignore stop errors during cancellation
        }
      }
    }
    chunksRef.current = [];
    totalBytesRef.current = 0;
    cleanupResources();
    setElapsedSeconds(0);
    setStatus("idle");
  }, [cleanupResources]);

  const stopRecording = useCallback(() => {
    const rec = recorderRef.current;
    if (!rec || rec.state === "inactive") {
      cleanupResources();
      setStatus("idle");
      return;
    }
    try {
      rec.stop();
    } catch {
      cleanupResources();
      setErrorCode("RECORDING_FAILED");
      setErrorMessage("Could not stop recording cleanly.");
      setStatus("error");
    }
  }, [cleanupResources]);

  const startRecording = useCallback(async () => {
    if (isStartingRef.current || status === "recording" || status === "requesting_permission") {
      return;
    }

    if (!isSecureContext) {
      setErrorCode("INSECURE_CONTEXT");
      setErrorMessage(
        "Microphone access requires a secure browser context (localhost or HTTPS). Please type or use Wispr Flow.",
      );
      setStatus("error");
      return;
    }

    if (!isBrowserSupported) {
      setErrorCode("UNSUPPORTED_BROWSER");
      setErrorMessage(
        "This browser does not support audio recording. You can still type or dictate with Wispr Flow.",
      );
      setStatus("error");
      return;
    }

    isStartingRef.current = true;
    const sessionId = ++sessionIdRef.current;
    setErrorCode(null);
    setErrorMessage(null);
    setElapsedSeconds(0);
    cancelledRef.current = false;
    limitReachedRef.current = false;
    sizeExceededRef.current = false;
    chunksRef.current = [];
    totalBytesRef.current = 0;
    setStatus("requesting_permission");

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      isStartingRef.current = false;
      if (sessionId !== sessionIdRef.current || cancelledRef.current) {
        return;
      }
      const mapped = mapMediaError(err);
      setErrorCode(mapped.code);
      setErrorMessage(mapped.message);
      setStatus("error");
      return;
    }

    isStartingRef.current = false;
    if (sessionId !== sessionIdRef.current || cancelledRef.current) {
      for (const track of stream.getTracks()) {
        track.onended = null;
        track.stop();
      }
      return;
    }

    streamRef.current = stream;
    const mimeType = detectSupportedMimeType();
    let recorder: MediaRecorder;
    try {
      recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
    } catch {
      cleanupResources();
      setErrorCode("RECORDING_FAILED");
      setErrorMessage("Could not initialize audio recorder in this browser.");
      setStatus("error");
      return;
    }

    recorderRef.current = recorder;

    // Detect unexpected microphone disconnection
    for (const track of stream.getAudioTracks()) {
      track.onended = () => {
        if (sessionId !== sessionIdRef.current) return;
        const activeRec = recorderRef.current;
        if (activeRec) {
          activeRec.ondataavailable = null;
          activeRec.onerror = null;
          activeRec.onstop = null;
          if (activeRec.state === "recording") {
            try {
              activeRec.stop();
            } catch {
              // ignore
            }
          }
        }
        sessionIdRef.current += 1;
        chunksRef.current = [];
        totalBytesRef.current = 0;
        cleanupResources();
        setErrorCode("DEVICE_DISCONNECTED");
        setErrorMessage(
          "Your microphone disconnected while recording. Check your device or type your instruction.",
        );
        setStatus("error");
      };
    }

    // Real-time audio level meter using actual microphone input (omitted when reduced motion is enabled)
    const prefersReducedMotion =
      typeof document !== "undefined" &&
      (document.documentElement.getAttribute("data-reduced-motion") === "true" ||
        window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);
    try {
      const AudioCtx = window.AudioContext;
      if (AudioCtx && !prefersReducedMotion) {
        const ctx = new AudioCtx();
        audioCtxRef.current = ctx;
        const source = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        const dataArray = new Uint8Array(analyser.frequencyBinCount);
        const updateLevel = () => {
          if (
            sessionId !== sessionIdRef.current ||
            !recorderRef.current ||
            recorderRef.current.state !== "recording"
          ) {
            return;
          }
          analyser.getByteTimeDomainData(dataArray);
          let sum = 0;
          for (let i = 0; i < dataArray.length; i += 1) {
            const norm = (dataArray[i] - 128) / 128;
            sum += norm * norm;
          }
          const rms = Math.sqrt(sum / dataArray.length);
          setAudioLevel(Math.min(1, rms * 3.5));
          levelRafRef.current = window.requestAnimationFrame(updateLevel);
        };
        levelRafRef.current = window.requestAnimationFrame(updateLevel);
      }
    } catch {
      // Optional meter only; recording still works without AudioContext
    }

    recorder.ondataavailable = (event: BlobEvent) => {
      if (sessionId !== sessionIdRef.current) return;
      if (!event.data || event.data.size === 0) return;
      totalBytesRef.current += event.data.size;
      if (totalBytesRef.current > MAX_AUDIO_BYTES) {
        sizeExceededRef.current = true;
        if (recorder.state === "recording") {
          try {
            recorder.stop();
          } catch {
            // ignore
          }
        }
        return;
      }
      chunksRef.current.push(event.data);
    };

    recorder.onerror = () => {
      if (sessionId !== sessionIdRef.current) return;
      cleanupResources();
      setErrorCode("RECORDING_FAILED");
      setErrorMessage("Recording stopped due to an audio error.");
      setStatus("error");
    };

    recorder.onstop = () => {
      if (sessionId !== sessionIdRef.current) return;
      const wasCancelled = cancelledRef.current;
      const wasOversized = sizeExceededRef.current;
      const hitLimit = limitReachedRef.current;
      const recordedChunks = chunksRef.current;
      const finalMime = recorder.mimeType || mimeType || "audio/webm";
      const duration = Math.max(
        1,
        Math.round((Date.now() - startedAtRef.current) / 1000),
      );

      chunksRef.current = [];
      totalBytesRef.current = 0;
      cleanupResources();

      if (wasCancelled) {
        setStatus("idle");
        return;
      }

      if (wasOversized) {
        setErrorCode("PAYLOAD_TOO_LARGE");
        setErrorMessage(
          "Recording exceeded the 10 MB maximum size. Please record a shorter instruction.",
        );
        setStatus("error");
        return;
      }

      const blob = new Blob(recordedChunks, { type: finalMime });
      if (blob.size === 0) {
        setErrorCode("EMPTY_AUDIO");
        setErrorMessage(
          "No audio was captured. Please speak clearly or type your instruction below.",
        );
        setStatus("error");
        return;
      }

      setStatus("idle");
      onCompleteRef.current?.({
        blob,
        mimeType: finalMime,
        durationSeconds: Math.min(duration, MAX_RECORDING_SECONDS),
        stoppedAtLimit: hitLimit,
      });
    };

    startedAtRef.current = Date.now();
    setStatus("recording");
    recorder.start(250);

    timerRef.current = window.setInterval(() => {
      if (sessionId !== sessionIdRef.current) return;
      const secs = Math.floor((Date.now() - startedAtRef.current) / 1000);
      setElapsedSeconds(secs);
      if (secs >= MAX_RECORDING_SECONDS) {
        limitReachedRef.current = true;
        if (recorderRef.current && recorderRef.current.state === "recording") {
          try {
            recorderRef.current.stop();
          } catch {
            // ignore
          }
        }
      }
    }, 500);
  }, [cleanupResources, isBrowserSupported, isSecureContext, status]);

  // Ensure tracks and timers are always released on unmount
  useEffect(() => {
    return () => {
      sessionIdRef.current += 1;
      isStartingRef.current = false;
      cancelledRef.current = true;
      const rec = recorderRef.current;
      if (rec) {
        rec.ondataavailable = null;
        rec.onerror = null;
        rec.onstop = null;
        if (rec.state !== "inactive") {
          try {
            rec.stop();
          } catch {
            // ignore
          }
        }
      }
      cleanupResources();
    };
  }, [cleanupResources]);

  return {
    status,
    elapsedSeconds,
    audioLevel,
    errorCode,
    errorMessage,
    isBrowserSupported,
    isSecureContext,
    startRecording,
    stopRecording,
    cancelRecording,
    clearError,
  };
}
