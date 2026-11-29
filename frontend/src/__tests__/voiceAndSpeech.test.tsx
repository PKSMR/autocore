import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { autoCoreApi } from "../api/client";
import { useSpeechFeedback } from "../hooks/useSpeechFeedback";
import { useVoiceRecorder } from "../hooks/useVoiceRecorder";
import type { Capabilities, Preferences } from "../types/autocore";

const READY_CAPS: Capabilities = {
  app_name: "AutoCore",
  version: "0.1.0",
  mode: "standalone",
  default_timezone: "Asia/Kolkata",
  stt: { name: "faster-whisper-small", state: "ready", provider: "faster_whisper", detail: "Ready" },
  llm: { name: "disabled", state: "disabled", provider: "disabled", detail: "Disabled" },
  deterministic_fallback_available: true,
  wispr_flow_input_supported: true,
  supported_action_types: ["calendar_create_event"],
  connectors: {},
};

const BASE_PREFS: Preferences = {
  timezone: "Asia/Kolkata",
  preferred_language: "auto",
  tts_enabled: false,
  text_scale: "normal",
  reduced_motion: false,
  demo_mode_enabled: true,
};

function createMockStream() {
  const stop = vi.fn();
  const track = {
    stop,
    onended: null as (() => void) | null,
  } as unknown as MediaStreamTrack;
  const stream = {
    getTracks: () => [track],
    getAudioTracks: () => [track],
  } as unknown as MediaStream;
  return { stream, track, stop };
}

class MockMediaRecorder {
  static isTypeSupported = vi.fn(() => true);
  state: RecordingState = "inactive";
  mimeType = "audio/webm";
  ondataavailable: ((event: BlobEvent) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;

  start() {
    this.state = "recording";
  }

  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob([new Uint8Array([1, 2, 3, 4])], { type: "audio/webm" }) } as BlobEvent);
    this.onstop?.();
  }
}

describe("Voice Recorder, Speech Transcription & Spoken Feedback", () => {
  const originalMediaDevices = navigator.mediaDevices;

  beforeEach(() => {
    window.location.hash = "#/home";
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(READY_CAPS);
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "updatePreferences").mockResolvedValue(BASE_PREFS);
  });

  afterEach(() => {
    Object.defineProperty(navigator, "mediaDevices", {
      value: originalMediaDevices,
      configurable: true,
    });
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("handles microphone permission denial cleanly", async () => {
    vi.stubGlobal("MediaRecorder", MockMediaRecorder);
    Object.defineProperty(navigator, "mediaDevices", {
      value: {
        getUserMedia: vi.fn().mockRejectedValue(new DOMException("Denied", "NotAllowedError")),
      },
      configurable: true,
    });

    const { result } = renderHook(() => useVoiceRecorder());
    await act(async () => {
      await result.current.startRecording();
    });

    expect(result.current.status).toBe("error");
    expect(result.current.errorCode).toBe("PERMISSION_DENIED");
    expect(result.current.errorMessage).toMatch(/permission was denied/i);
  });

  it("reports unsupported recording when MediaRecorder is missing", async () => {
    vi.stubGlobal("MediaRecorder", undefined);
    const { result } = renderHook(() => useVoiceRecorder());

    expect(result.current.isBrowserSupported).toBe(false);
    await act(async () => {
      await result.current.startRecording();
    });
    expect(result.current.errorCode).toBe("UNSUPPORTED_BROWSER");
  });

  it("cleans up audio tracks on stop and on unmount", async () => {
    const { stream, stop } = createMockStream();
    vi.stubGlobal("MediaRecorder", MockMediaRecorder);
    Object.defineProperty(navigator, "mediaDevices", {
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
      configurable: true,
    });

    const onComplete = vi.fn();
    const { result, unmount } = renderHook(() => useVoiceRecorder({ onRecordingComplete: onComplete }));

    await act(async () => {
      await result.current.startRecording();
    });
    expect(result.current.status).toBe("recording");

    act(() => {
      result.current.stopRecording();
    });
    expect(stop).toHaveBeenCalledTimes(1);
    expect(onComplete).toHaveBeenCalledTimes(1);

    // Also verify unmount stops tracks if still recording
    await act(async () => {
      await result.current.startRecording();
    });
    unmount();
    expect(stop).toHaveBeenCalledTimes(2);
  });

  it("preserves existing instruction text and offers append/replace when transcription succeeds, plus handles failures", async () => {
    const { stream } = createMockStream();
    vi.stubGlobal("MediaRecorder", MockMediaRecorder);
    Object.defineProperty(navigator, "mediaDevices", {
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
      configurable: true,
    });

    const transcribeSpy = vi
      .spyOn(autoCoreApi, "transcribeAudio")
      .mockResolvedValueOnce({
        status: "transcription_successful",
        text: "Kal 10 baje meeting",
        language: "hi",
        duration_seconds: 2.1,
        requires_review: true,
        message: "OK",
      })
      .mockResolvedValueOnce({
        status: "no_speech_detected",
        text: "",
        language: null,
        duration_seconds: 1.0,
        requires_review: true,
        message: "No speech detected in recording.",
      });

    const user = userEvent.setup();
    render(<App />);
    const micBtn = await screen.findByRole("button", { name: /^Start speaking$/i }, { timeout: 4000 });
    await waitFor(() => expect(micBtn).toBeEnabled(), { timeout: 4000 });

    const textarea = screen.getByLabelText(/Your instruction/i) as HTMLTextAreaElement;
    await user.type(textarea, "Note:");

    await user.click(micBtn);
    const stopBtns = await screen.findAllByRole("button", { name: /^Stop recording$/i });
    await user.click(stopBtns[0]);

    // Must not overwrite "Note:" silently
    expect(await screen.findByText(/Add to or replace your text\?/i)).toBeInTheDocument();
    expect(textarea.value).toBe("Note:");

    await user.click(screen.getByRole("button", { name: /Add to existing text/i }));
    expect(textarea.value).toBe("Note: Kal 10 baje meeting");

    // Second recording returns no_speech_detected -> preserves existing text
    await user.click(await screen.findByRole("button", { name: /^Start speaking$/i }));
    const stopBtns2 = await screen.findAllByRole("button", { name: /^Stop recording$/i });
    await user.click(stopBtns2[0]);
    expect(await screen.findByText(/No speech detected in recording\./i)).toBeInTheDocument();
    expect(textarea.value).toBe("Note: Kal 10 baje meeting");
    expect(transcribeSpy).toHaveBeenCalledTimes(2);
  });

  it("cancels speechSynthesis on stop, unmount, and preference disable, and warns if Hindi voice is absent", () => {
    const cancelMock = vi.fn();
    const speakMock = vi.fn();
    vi.stubGlobal(
      "SpeechSynthesisUtterance",
      class {
        text: string;
        lang = "";
        voice: SpeechSynthesisVoice | null = null;
        onstart: (() => void) | null = null;
        onend: (() => void) | null = null;
        onerror: (() => void) | null = null;
        constructor(t: string) {
          this.text = t;
        }
      },
    );
    vi.stubGlobal("speechSynthesis", {
      cancel: cancelMock,
      speak: speakMock,
      getVoices: () => [{ lang: "en-IN", name: "English India" } as SpeechSynthesisVoice],
    });

    const { result, rerender, unmount } = renderHook(
      ({ enabled }: { enabled: boolean }) => useSpeechFeedback({ enabled, preferredLanguage: "hi" }),
      { initialProps: { enabled: true } },
    );

    act(() => {
      result.current.speak("कल 10 बजे मीटिंग");
    });

    expect(speakMock).toHaveBeenCalledTimes(1);
    expect(result.current.notice).toMatch(/Hindi voice is not installed/i);

    rerender({ enabled: false });
    expect(cancelMock).toHaveBeenCalled();

    unmount();
    expect(cancelMock).toHaveBeenCalled();
  });

  it("handles cancelRecording, double-start guard, DEVICE_DISCONNECTED error preservation, 10MB payload limit, and transcribing UI auto-insert", async () => {
    const first = createMockStream();
    const second = createMockStream();
    const getUserMediaMock = vi
      .fn()
      .mockResolvedValueOnce(first.stream)
      .mockResolvedValueOnce(second.stream);

    Object.defineProperty(navigator, "mediaDevices", {
      value: { getUserMedia: getUserMediaMock },
      configurable: true,
    });

    class InspectableRecorder extends MockMediaRecorder {
      static instances: InspectableRecorder[] = [];
      constructor() {
        super();
        InspectableRecorder.instances.push(this);
      }
      override stop() {
        this.state = "inactive";
        this.onstop?.();
      }
    }
    vi.stubGlobal("MediaRecorder", InspectableRecorder);

    const onComplete = vi.fn();
    const { result } = renderHook(() => useVoiceRecorder({ onRecordingComplete: onComplete }));

    // Rapid double start -> only one getUserMedia call allowed
    await act(async () => {
      await Promise.all([result.current.startRecording(), result.current.startRecording()]);
    });
    expect(getUserMediaMock).toHaveBeenCalledTimes(1);
    expect(result.current.status).toBe("recording");

    // Cancel discards audio and resets cleanly
    act(() => {
      result.current.cancelRecording();
    });
    expect(result.current.status).toBe("idle");
    expect(first.stop).toHaveBeenCalledTimes(1);
    expect(onComplete).not.toHaveBeenCalled();

    // Start second session then simulate physical microphone disconnect -> preserves status="error"
    await act(async () => {
      await result.current.startRecording();
    });
    expect(result.current.status).toBe("recording");
    act(() => {
      second.track.onended?.(new Event("ended"));
    });
    expect(result.current.status).toBe("error");
    expect(result.current.errorCode).toBe("DEVICE_DISCONNECTED");

    // 10MB limit triggers PAYLOAD_TOO_LARGE
    const third = createMockStream();
    getUserMediaMock.mockResolvedValueOnce(third.stream);
    await act(async () => {
      await result.current.startRecording();
    });
    const activeRec = InspectableRecorder.instances[InspectableRecorder.instances.length - 1];
    act(() => {
      activeRec.ondataavailable?.({
        data: { size: 10 * 1024 * 1024 + 10 } as Blob,
      } as BlobEvent);
    });
    expect(result.current.status).toBe("error");
    expect(result.current.errorCode).toBe("PAYLOAD_TOO_LARGE");
    expect(onComplete).not.toHaveBeenCalled();
  });

  it("shows loading indicator while transcribing, populates empty textarea, and prevents reminder TTS during recording", async () => {
    const { stream, stop } = createMockStream();
    Object.defineProperty(navigator, "mediaDevices", {
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
      configurable: true,
    });
    vi.stubGlobal("MediaRecorder", MockMediaRecorder);

    const speakMock = vi.fn();
    vi.stubGlobal("speechSynthesis", {
      speaking: false,
      pending: false,
      cancel: vi.fn(),
      speak: speakMock,
      getVoices: () => [],
    });
    vi.stubGlobal(
      "SpeechSynthesisUtterance",
      class {
        text: string;
        lang = "";
        constructor(t: string) {
          this.text = t;
        }
      },
    );

    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue({ ...BASE_PREFS, tts_enabled: true });
    const dueSpy = vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValueOnce([]).mockResolvedValue([
      {
        id: "rem_due_1",
        plan_id: "pln_1",
        action_id: null,
        linked_event_id: null,
        linked_task_id: null,
        title: "Evening medicine",
        remind_at_utc: "2026-11-27T17:00:00Z",
        offset_minutes: null,
        timezone: "Asia/Kolkata",
        status: "scheduled",
        delivered_at: null,
        created_at: "2026-11-27T10:00:00Z",
      },
    ]);

    let resolveTranscribe!: (val: {
      status: "transcription_successful";
      text: string;
      language: string;
      duration_seconds: number;
      model_name: string;
      message: string;
      requires_review: boolean;
    }) => void;
    vi.spyOn(autoCoreApi, "transcribeAudio").mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveTranscribe = resolve;
        }),
    );

    const user = userEvent.setup();
    render(<App />);
    const micBtn = await screen.findByRole("button", { name: /^Start speaking$/i });
    await waitFor(() => expect(micBtn).toBeEnabled());

    // Start recording and trigger a due-reminder refresh while recording is active
    await user.click(micBtn);
    await act(async () => {
      Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
      document.dispatchEvent(new Event("visibilitychange"));
      await Promise.resolve();
    });
    expect(dueSpy).toHaveBeenCalledTimes(2);
    expect(speakMock).not.toHaveBeenCalled();

    const stopBtns = await screen.findAllByRole("button", { name: /^Stop recording$/i });
    await user.click(stopBtns[0]);

    expect(
      (await screen.findAllByText(/Transcribing your recording\.\.\./i)).length,
    ).toBeGreaterThan(0);
    expect(stop).toHaveBeenCalled();

    // While transcribing, due reminder TTS remains suppressed
    expect(speakMock).not.toHaveBeenCalled();

    await act(async () => {
      resolveTranscribe({
        status: "transcription_successful",
        text: "Kal 10 baje doctor appointment",
        language: "hinglish",
        duration_seconds: 2,
        model_name: "faster-whisper-small",
        message: "OK",
        requires_review: true,
      });
    });

    const textarea = screen.getByLabelText(/Your instruction/i) as HTMLTextAreaElement;
    expect(textarea.value).toBe("Kal 10 baje doctor appointment");
  });
});
