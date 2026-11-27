import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiError, autoCoreApi } from "../api/client";
import type { Capabilities } from "../types/autocore";

export type BackendConnectionStatus = "checking" | "available" | "unavailable";

interface CapabilitiesContextValue {
  capabilities: Capabilities | null;
  backendStatus: BackendConnectionStatus;
  loading: boolean;
  error: ApiError | null;
  canRecordAudio: boolean;
  canInterpretCommands: boolean;
  statusHeadline: string;
  statusDetail: string;
  refresh: () => Promise<void>;
}

const CapabilitiesContext = createContext<CapabilitiesContextValue | null>(null);

function deriveStatusCopy(
  backendStatus: BackendConnectionStatus,
  capabilities: Capabilities | null,
  error: ApiError | null,
): { headline: string; detail: string } {
  if (backendStatus === "checking" && !capabilities) {
    return {
      headline: "Checking AutoCore availability...",
      detail: "Connecting to the local AutoCore service. You can already type in the instruction box.",
    };
  }

  if (backendStatus === "unavailable" || !capabilities) {
    return {
      headline: "Backend unavailable",
      detail:
        error?.message ??
        "The AutoCore backend is not reachable right now. You can still compose your instruction and retry when the server is running.",
    };
  }

  const stt = capabilities.stt.state;
  const llm = capabilities.llm.state;
  const fallbackOk = capabilities.deterministic_fallback_available;

  if (stt === "ready") {
    return {
      headline: llm === "ready" ? "Voice & typing ready" : "Voice & text rules ready",
      detail:
        llm === "ready"
          ? "Local speech recognition and language understanding are ready."
          : "Local speech recognition is ready. Built-in text rules are active for command understanding.",
    };
  }

  if (stt === "downloading" || stt === "initializing") {
    return {
      headline: "Voice recognition preparing — typing works now",
      detail: capabilities.stt.detail || "Speech recognition is starting up. You can type or dictate with Wispr Flow while it finishes.",
    };
  }

  if (fallbackOk || llm === "ready") {
    return {
      headline: "Ready for typing & Wispr Flow dictation",
      detail:
        "Voice recording is unavailable on this device, but typing and Wispr Flow dictation work normally.",
    };
  }

  return {
    headline: "Command understanding unavailable",
    detail: "No language interpreter is currently available on the backend.",
  };
}

export function CapabilitiesProvider({ children }: { children: ReactNode }) {
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendConnectionStatus>("checking");
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiError | null>(null);
  const inFlightRef = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    if (inFlightRef.current) {
      return;
    }

    const controller = new AbortController();
    inFlightRef.current = controller;
    setLoading(true);

    try {
      const caps = await autoCoreApi.getCapabilities(controller.signal);
      if (controller.signal.aborted) return;
      setCapabilities(caps);
      setBackendStatus("available");
      setError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              code: "NETWORK_ERROR",
              message: "Unable to check AutoCore backend availability.",
              recoverable: true,
            });
      if (!apiErr.isAborted) {
        setBackendStatus("unavailable");
        setError(apiErr);
      }
    } finally {
      if (inFlightRef.current === controller) {
        inFlightRef.current = null;
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void refresh();
    return () => {
      inFlightRef.current?.abort();
      inFlightRef.current = null;
    };
  }, [refresh]);

  const canRecordAudio =
    backendStatus === "available" && capabilities?.stt.state === "ready";

  const canInterpretCommands =
    backendStatus === "available" &&
    Boolean(
      capabilities &&
        (capabilities.deterministic_fallback_available || capabilities.llm.state === "ready"),
    );

  const { headline, detail } = useMemo(
    () => deriveStatusCopy(backendStatus, capabilities, error),
    [backendStatus, capabilities, error],
  );

  const value = useMemo<CapabilitiesContextValue>(
    () => ({
      capabilities,
      backendStatus,
      loading,
      error,
      canRecordAudio,
      canInterpretCommands,
      statusHeadline: headline,
      statusDetail: detail,
      refresh,
    }),
    [
      capabilities,
      backendStatus,
      loading,
      error,
      canRecordAudio,
      canInterpretCommands,
      headline,
      detail,
      refresh,
    ],
  );

  return <CapabilitiesContext.Provider value={value}>{children}</CapabilitiesContext.Provider>;
}

export function useCapabilities(): CapabilitiesContextValue {
  const ctx = useContext(CapabilitiesContext);
  if (!ctx) {
    throw new Error("useCapabilities must be used within CapabilitiesProvider");
  }
  return ctx;
}
