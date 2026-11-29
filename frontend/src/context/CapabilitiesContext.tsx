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
import {
  ApiError,
  autoCoreApi,
  subscribeUnauthenticated,
  type AuthMode,
  type AuthSessionStatus,
} from "../api/client";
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
  authRequired: boolean;
  authenticated: boolean;
  authMode: AuthMode;
  needsUnlock: boolean;
  authNotice: string | null;
  clearAuthNotice: () => void;
  unlockDemoSession: (token: string) => Promise<void>;
  logoutDemoSession: () => Promise<void>;
  refresh: () => Promise<void>;
}

const CapabilitiesContext = createContext<CapabilitiesContextValue | null>(null);

function deriveStatusCopy(
  backendStatus: BackendConnectionStatus,
  capabilities: Capabilities | null,
  error: ApiError | null,
  needsUnlock: boolean,
): { headline: string; detail: string } {
  if (needsUnlock) {
    return {
      headline: "Demo access required",
      detail: "Protected demo mode is active. Enter the demo access token to unlock AutoCore.",
    };
  }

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

  if (stt === "ready" || stt === "initializing") {
    return {
      headline: llm === "ready" ? "Voice & typing ready" : "Voice & text rules ready",
      detail:
        stt === "initializing"
          ? "Local speech recognition is warming up and ready on demand."
          : llm === "ready"
            ? "Local speech recognition and language understanding are ready."
            : "Local speech recognition is ready. Built-in text rules are active for command understanding.",
    };
  }

  if (stt === "downloading") {
    return {
      headline: "Voice recognition preparing — typing works now",
      detail: capabilities.stt.detail || "Speech recognition is downloading. You can type or dictate with Wispr Flow while it finishes.",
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

function toApiError(err: unknown, fallbackMessage: string): ApiError {
  if (err instanceof ApiError) return err;
  return new ApiError({
    status: 0,
    code: "NETWORK_ERROR",
    message: fallbackMessage,
    recoverable: true,
  });
}

export function CapabilitiesProvider({ children }: { children: ReactNode }) {
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendConnectionStatus>("checking");
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiError | null>(null);

  const [authRequired, setAuthRequired] = useState<boolean>(false);
  const [authenticated, setAuthenticated] = useState<boolean>(true);
  const [authMode, setAuthMode] = useState<AuthMode>("open");
  const [authNotice, setAuthNotice] = useState<string | null>(null);

  const inFlightRef = useRef<AbortController | null>(null);

  const clearAuthNotice = useCallback(() => setAuthNotice(null), []);

  const enterLockedState = useCallback((apiErr: ApiError | null, notice?: string) => {
    setAuthRequired(true);
    setAuthenticated(false);
    setAuthMode("demo_protected");
    setCapabilities(null);
    setBackendStatus("unavailable");
    setError(apiErr);
    if (notice) {
      setAuthNotice(notice);
    }
  }, []);

  const refresh = useCallback(async () => {
    if (inFlightRef.current) {
      return;
    }

    const controller = new AbortController();
    inFlightRef.current = controller;
    setLoading(true);

    try {
      let session: AuthSessionStatus | null = null;
      try {
        session = await autoCoreApi.getAuthSession(controller.signal);
      } catch (sessionErr) {
        if (controller.signal.aborted) return;
        const apiErr = toApiError(sessionErr, "Unable to check AutoCore session.");
        if (apiErr.isAborted) return;
        if (apiErr.isUnauthenticated) {
          enterLockedState(apiErr);
          return;
        }
        // Fallback to getCapabilities when /auth/session is absent (404) or unmocked in unit tests.
      }

      if (controller.signal.aborted) return;

      if (session) {
        setAuthRequired(session.auth_required);
        setAuthenticated(session.auth_required ? session.authenticated : true);
        setAuthMode(session.mode);

        if (session.auth_required && !session.authenticated) {
          enterLockedState(null);
          return;
        }
      }

      const caps = await autoCoreApi.getCapabilities(controller.signal);
      if (controller.signal.aborted) return;

      setCapabilities(caps);
      setBackendStatus("available");
      setError(null);
      if (!session) {
        setAuthRequired(false);
        setAuthenticated(true);
        setAuthMode("open");
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(err, "Unable to check AutoCore backend availability.");
      if (apiErr.isAborted) return;
      if (apiErr.isUnauthenticated) {
        enterLockedState(apiErr);
      } else {
        setBackendStatus("unavailable");
        setError(apiErr);
      }
    } finally {
      if (inFlightRef.current === controller) {
        inFlightRef.current = null;
        setLoading(false);
      }
    }
  }, [enterLockedState]);

  useEffect(() => {
    const unsubscribe = subscribeUnauthenticated((apiErr) => {
      inFlightRef.current?.abort();
      inFlightRef.current = null;
      setLoading(false);
      enterLockedState(
        apiErr,
        "Your demo session expired or was signed out. Enter the demo access token to continue.",
      );
    });
    return unsubscribe;
  }, [enterLockedState]);

  useEffect(() => {
    void refresh();
    return () => {
      inFlightRef.current?.abort();
      inFlightRef.current = null;
    };
  }, [refresh]);

  const unlockDemoSession = useCallback(
    async (token: string) => {
      const status = await autoCoreApi.createAuthSession(token);
      setAuthRequired(status.auth_required);
      setAuthenticated(status.auth_required ? status.authenticated : true);
      setAuthMode(status.mode);
      setAuthNotice(null);
      setError(null);

      inFlightRef.current?.abort();
      inFlightRef.current = null;
      await refresh();
    },
    [refresh],
  );

  const logoutDemoSession = useCallback(async () => {
    inFlightRef.current?.abort();
    inFlightRef.current = null;
    try {
      const res = await autoCoreApi.logoutAuthSession();
      if (res && typeof res === "object" && "auth_required" in res) {
        setAuthRequired(res.auth_required);
        setAuthenticated(res.auth_required ? res.authenticated : true);
        setAuthMode(res.mode);
        if (res.auth_required && !res.authenticated) {
          enterLockedState(null, "You have signed out of protected demo mode.");
          return;
        }
      }
    } catch (err) {
      const apiErr = toApiError(err, "Unable to complete sign out.");
      if (!apiErr.isUnauthenticated) {
        setError(apiErr);
      }
    }
    if (authRequired) {
      enterLockedState(null, "You have signed out of protected demo mode.");
    } else {
      await refresh();
    }
  }, [authRequired, enterLockedState, refresh]);

  const needsUnlock = authRequired && !authenticated;
  const warmupPollCountRef = useRef<number>(0);

  useEffect(() => {
    if (needsUnlock || backendStatus !== "available" || !capabilities) {
      warmupPollCountRef.current = 0;
      return;
    }
    const sttWarming =
      capabilities.stt.state === "initializing" || capabilities.stt.state === "downloading";
    const llmWarming = capabilities.llm.state === "initializing";
    if (!sttWarming && !llmWarming) {
      warmupPollCountRef.current = 0;
      return;
    }
    if (warmupPollCountRef.current >= 12) {
      return;
    }

    let cancelled = false;
    const timerId = window.setTimeout(() => {
      if (cancelled) return;
      warmupPollCountRef.current += 1;
      void autoCoreApi
        .getCapabilities()
        .then((nextCaps) => {
          if (!cancelled) {
            setCapabilities(nextCaps);
          }
        })
        .catch(() => {
          // Keep current state cleanly if background warmup poll fails transiently
        });
    }, 2500);

    return () => {
      cancelled = true;
      window.clearTimeout(timerId);
    };
  }, [backendStatus, capabilities, needsUnlock]);

  const canRecordAudio =
    !needsUnlock &&
    backendStatus === "available" &&
    (capabilities?.stt.state === "ready" || capabilities?.stt.state === "initializing");

  const canInterpretCommands =
    !needsUnlock &&
    backendStatus === "available" &&
    Boolean(
      capabilities &&
        (capabilities.deterministic_fallback_available || capabilities.llm.state === "ready"),
    );

  const { headline, detail } = useMemo(
    () => deriveStatusCopy(backendStatus, capabilities, error, needsUnlock),
    [backendStatus, capabilities, error, needsUnlock],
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
      authRequired,
      authenticated,
      authMode,
      needsUnlock,
      authNotice,
      clearAuthNotice,
      unlockDemoSession,
      logoutDemoSession,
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
      authRequired,
      authenticated,
      authMode,
      needsUnlock,
      authNotice,
      clearAuthNotice,
      unlockDemoSession,
      logoutDemoSession,
      refresh,
    ],
  );

  return <CapabilitiesContext.Provider value={value}>{children}</CapabilitiesContext.Provider>;
}

export function useOptionalCapabilities(): CapabilitiesContextValue | null {
  return useContext(CapabilitiesContext);
}

export function useCapabilities(): CapabilitiesContextValue {
  const ctx = useContext(CapabilitiesContext);
  if (!ctx) {
    throw new Error("useCapabilities must be used within CapabilitiesProvider");
  }
  return ctx;
}
