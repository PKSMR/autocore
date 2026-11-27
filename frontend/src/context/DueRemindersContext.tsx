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
import type { ReminderItem } from "../types/autocore";
import { parseUtcDate } from "../utils/planDiff";
import { useAccessibility } from "./AccessibilityContext";
import { useCapabilities } from "./CapabilitiesContext";

const POLL_INTERVAL_MS = 30_000;
const DEVANAGARI_RE = /[\u0900-\u097F]/;

interface DueRemindersContextValue {
  dueReminders: ReminderItem[];
  loading: boolean;
  error: ApiError | null;
  ackError: ApiError | null;
  acknowledgingIds: string[];
  refreshDueReminders: () => Promise<void>;
  acknowledgeReminder: (reminderId: string) => Promise<ReminderItem | null>;
  clearAckError: () => void;
  setVoiceCaptureActive: (active: boolean) => void;
}

const DueRemindersContext = createContext<DueRemindersContextValue | null>(null);

function deduplicateReminders(items: ReminderItem[]): ReminderItem[] {
  const byId = new Map<string, ReminderItem>();
  for (const item of items) {
    byId.set(item.id, item);
  }
  return Array.from(byId.values()).sort(
    (a, b) => parseUtcDate(a.remind_at_utc).getTime() - parseUtcDate(b.remind_at_utc).getTime(),
  );
}

export function DueRemindersProvider({ children }: { children: ReactNode }) {
  const { backendStatus } = useCapabilities();
  const { ttsEnabled, preferredLanguage } = useAccessibility();

  const [dueReminders, setDueReminders] = useState<ReminderItem[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [ackError, setAckError] = useState<ApiError | null>(null);
  const [acknowledgingIds, setAcknowledgingIds] = useState<string[]>([]);

  const inFlightRef = useRef<AbortController | null>(null);
  const ackLockRef = useRef<Set<string>>(new Set());
  const announcedIdsRef = useRef<Set<string>>(new Set());
  const pollGenRef = useRef<number>(0);
  const voiceCaptureActiveRef = useRef<boolean>(false);
  const ttsEnabledRef = useRef<boolean>(ttsEnabled);
  const preferredLanguageRef = useRef<string>(preferredLanguage);

  ttsEnabledRef.current = ttsEnabled;
  preferredLanguageRef.current = preferredLanguage;

  const clearAckError = useCallback(() => setAckError(null), []);

  const announceNewReminders = useCallback((items: ReminderItem[]) => {
    if (!ttsEnabledRef.current || voiceCaptureActiveRef.current) return;
    if (
      typeof window === "undefined" ||
      !("speechSynthesis" in window) ||
      typeof SpeechSynthesisUtterance === "undefined"
    ) {
      return;
    }
    // Never interrupt active microphone recording or ongoing/queued spoken playback
    if (window.speechSynthesis.speaking || window.speechSynthesis.pending) return;

    const fresh = items.filter((r) => !announcedIdsRef.current.has(r.id));
    if (fresh.length === 0) return;

    for (const item of fresh) {
      announcedIdsRef.current.add(item.id);
    }

    try {
      const titles = fresh.map((r) => r.title).join(", ");
      const hasDevanagari = DEVANAGARI_RE.test(titles);
      const utterance = new SpeechSynthesisUtterance(
        fresh.length === 1 ? `Reminder due: ${titles}` : `${fresh.length} reminders due: ${titles}`,
      );
      utterance.lang =
        hasDevanagari || preferredLanguageRef.current === "hi" ? "hi-IN" : "en-IN";
      window.speechSynthesis.speak(utterance);
    } catch {
      // Ignore TTS failure; visual banner remains authoritative
    }
  }, []);

  const setVoiceCaptureActive = useCallback(
    (active: boolean) => {
      voiceCaptureActiveRef.current = active;
    },
    [],
  );

  const refreshDueReminders = useCallback(async () => {
    if (backendStatus !== "available") return;
    if (inFlightRef.current) return;

    const controller = new AbortController();
    const pollGen = pollGenRef.current;
    inFlightRef.current = controller;
    setLoading(true);

    try {
      const items = await autoCoreApi.listDueReminders(controller.signal);
      if (controller.signal.aborted || pollGen !== pollGenRef.current) return;
      const deduped = deduplicateReminders(items);
      setDueReminders(deduped);
      setError(null);
      announceNewReminders(deduped);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              code: "NETWORK_ERROR",
              message: "Could not check due reminders.",
              recoverable: true,
            });
      if (!apiErr.isAborted) {
        setError(apiErr);
      }
    } finally {
      if (inFlightRef.current === controller) {
        inFlightRef.current = null;
        setLoading(false);
      }
    }
  }, [announceNewReminders, backendStatus]);

  useEffect(() => {
    if (backendStatus !== "available") {
      return;
    }

    // Initial check when backend becomes available
    void refreshDueReminders();

    const intervalId = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void refreshDueReminders();
      }
    }, POLL_INTERVAL_MS);

    const handleVisibilityChange = () => {
      if (document.visibilityState === "visible") {
        void refreshDueReminders();
      }
    };

    document.addEventListener("visibilitychange", handleVisibilityChange);

    return () => {
      window.clearInterval(intervalId);
      document.removeEventListener("visibilitychange", handleVisibilityChange);
      inFlightRef.current?.abort();
      inFlightRef.current = null;
    };
  }, [backendStatus, refreshDueReminders]);

  const acknowledgeReminder = useCallback(async (reminderId: string): Promise<ReminderItem | null> => {
    if (ackLockRef.current.has(reminderId)) return null;
    ackLockRef.current.add(reminderId);
    setAckError(null);
    setAcknowledgingIds((prev) => (prev.includes(reminderId) ? prev : [...prev, reminderId]));

    try {
      const updated = await autoCoreApi.acknowledgeReminder(reminderId);
      pollGenRef.current += 1;
      inFlightRef.current?.abort();
      inFlightRef.current = null;
      if (updated.status !== "scheduled") {
        setDueReminders((prev) => prev.filter((item) => item.id !== reminderId));
      } else {
        setDueReminders((prev) =>
          deduplicateReminders(prev.map((item) => (item.id === reminderId ? updated : item))),
        );
      }
      setError(null);
      setAckError(null);
      return updated;
    } catch (err) {
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              code: "ACKNOWLEDGE_FAILED",
              message: "Could not acknowledge reminder.",
              recoverable: true,
            });
      setAckError(apiErr);
      return null;
    } finally {
      ackLockRef.current.delete(reminderId);
      setAcknowledgingIds((prev) => prev.filter((id) => id !== reminderId));
    }
  }, []);

  const value = useMemo<DueRemindersContextValue>(
    () => ({
      dueReminders,
      loading,
      error,
      ackError,
      acknowledgingIds,
      refreshDueReminders,
      acknowledgeReminder,
      clearAckError,
      setVoiceCaptureActive,
    }),
    [
      dueReminders,
      loading,
      error,
      ackError,
      acknowledgingIds,
      refreshDueReminders,
      acknowledgeReminder,
      clearAckError,
      setVoiceCaptureActive,
    ],
  );

  return <DueRemindersContext.Provider value={value}>{children}</DueRemindersContext.Provider>;
}

export function useDueReminders(): DueRemindersContextValue {
  const ctx = useContext(DueRemindersContext);
  if (!ctx) {
    throw new Error("useDueReminders must be used within DueRemindersProvider");
  }
  return ctx;
}
