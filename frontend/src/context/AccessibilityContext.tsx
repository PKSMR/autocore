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
import type {
  PreferredLanguage,
  PreferencesUpdateRequest,
  TextScale,
} from "../types/autocore";

export type { TextScale } from "../types/autocore";

interface AccessibilityContextValue {
  textScale: TextScale;
  setTextScale: (scale: TextScale) => void;
  reducedMotion: boolean;
  setReducedMotion: (reduced: boolean) => void;
  preferredLanguage: PreferredLanguage;
  timezone: string;
  ttsEnabled: boolean;
  demoModeEnabled: boolean;
  preferencesLoading: boolean;
  preferencesSynced: boolean;
  hasPendingLocalChanges: boolean;
  preferencesError: ApiError | null;
  updatePreferences: (patch: PreferencesUpdateRequest) => Promise<void>;
  refreshPreferences: () => Promise<void>;
  syncPreferences: () => Promise<void>;
}

const AccessibilityContext = createContext<AccessibilityContextValue | null>(null);

const STORAGE_KEY_SCALE = "autocore.textScale";
const STORAGE_KEY_MOTION = "autocore.reducedMotion";

function isValidScale(value: string | null | undefined): value is TextScale {
  return value === "normal" || value === "large" || value === "xl";
}

function isValidLanguage(value: string | null | undefined): value is PreferredLanguage {
  return value === "auto" || value === "en" || value === "hi" || value === "hinglish";
}

function safeStorageGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeStorageSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota/privacy-mode errors cleanly
  }
}

function getInitialScale(): TextScale {
  if (typeof window === "undefined") return "normal";
  const saved = safeStorageGet(STORAGE_KEY_SCALE);
  return isValidScale(saved) ? saved : "normal";
}

function getInitialReducedMotion(): boolean {
  if (typeof window === "undefined") return false;
  const saved = safeStorageGet(STORAGE_KEY_MOTION);
  if (saved === "true") return true;
  if (saved === "false") return false;
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

export function AccessibilityProvider({ children }: { children: ReactNode }) {
  const [textScale, setTextScaleState] = useState<TextScale>(getInitialScale);
  const [reducedMotion, setReducedMotionState] = useState<boolean>(getInitialReducedMotion);
  const [preferredLanguage, setPreferredLanguage] = useState<PreferredLanguage>("auto");
  const [timezone, setTimezone] = useState<string>("Asia/Kolkata");
  const [ttsEnabled, setTtsEnabled] = useState<boolean>(false);
  const [demoModeEnabled, setDemoModeEnabled] = useState<boolean>(true);
  const [preferencesLoading, setPreferencesLoading] = useState<boolean>(true);
  const [preferencesSynced, setPreferencesSynced] = useState<boolean>(false);
  const [hasPendingLocalChanges, setHasPendingLocalChanges] = useState<boolean>(false);
  const [preferencesError, setPreferencesError] = useState<ApiError | null>(null);

  // Prevents initial server GET from overwriting explicit user changes made before fetch resolves
  const userMutatedRef = useRef<boolean>(false);
  const pendingPatchRef = useRef<PreferencesUpdateRequest>({});
  const mutationSeqRef = useRef<number>(0);
  const controllerRef = useRef<AbortController | null>(null);

  useEffect(() => {
    document.documentElement.setAttribute("data-text-scale", textScale);
    safeStorageSet(STORAGE_KEY_SCALE, textScale);
  }, [textScale]);

  useEffect(() => {
    document.documentElement.setAttribute("data-reduced-motion", String(reducedMotion));
    safeStorageSet(STORAGE_KEY_MOTION, String(reducedMotion));
  }, [reducedMotion]);

  const applyServerPreferences = useCallback(
    (prefs: {
      timezone: string;
      preferred_language: string;
      tts_enabled: boolean;
      text_scale: string;
      reduced_motion: boolean;
      demo_mode_enabled: boolean;
    }) => {
      if (isValidScale(prefs.text_scale)) {
        setTextScaleState(prefs.text_scale);
      }
      setReducedMotionState(Boolean(prefs.reduced_motion));
      if (isValidLanguage(prefs.preferred_language)) {
        setPreferredLanguage(prefs.preferred_language);
      }
      if (prefs.timezone) {
        setTimezone(prefs.timezone);
      }
      setTtsEnabled(Boolean(prefs.tts_enabled));
      setDemoModeEnabled(Boolean(prefs.demo_mode_enabled));
    },
    [],
  );

  const refreshPreferences = useCallback(async (forceApply = true) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setPreferencesLoading(true);

    try {
      const prefs = await autoCoreApi.getPreferences(controller.signal);
      if (controller.signal.aborted) return;
      if (forceApply || !userMutatedRef.current) {
        applyServerPreferences(prefs);
      }
      setPreferencesSynced(true);
      setPreferencesError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              code: "NETWORK_ERROR",
              message: "Could not load saved preferences from the backend.",
              recoverable: true,
            });
      if (!apiErr.isAborted) {
        setPreferencesSynced(false);
        setPreferencesError(apiErr);
      }
    } finally {
      if (controllerRef.current === controller) {
        setPreferencesLoading(false);
      }
    }
  }, [applyServerPreferences]);

  useEffect(() => {
    void refreshPreferences(false);
    return () => {
      controllerRef.current?.abort();
    };
  }, [refreshPreferences]);

  const updatePreferences = useCallback(
    async (patch: PreferencesUpdateRequest) => {
      userMutatedRef.current = true;
      const seq = ++mutationSeqRef.current;

      // Apply display preferences locally right away so UI remains responsive
      if (patch.text_scale !== undefined && patch.text_scale !== null && isValidScale(patch.text_scale)) {
        setTextScaleState(patch.text_scale);
      }
      if (patch.reduced_motion !== undefined && patch.reduced_motion !== null) {
        setReducedMotionState(patch.reduced_motion);
      }
      if (patch.preferred_language !== undefined && patch.preferred_language !== null) {
        setPreferredLanguage(patch.preferred_language);
      }
      if (patch.timezone !== undefined && patch.timezone !== null) {
        setTimezone(patch.timezone);
      }
      if (patch.tts_enabled !== undefined && patch.tts_enabled !== null) {
        setTtsEnabled(patch.tts_enabled);
      }
      if (patch.demo_mode_enabled !== undefined && patch.demo_mode_enabled !== null) {
        setDemoModeEnabled(patch.demo_mode_enabled);
      }

      try {
        const payload = { ...pendingPatchRef.current, ...patch };
        const updated = await autoCoreApi.updatePreferences(payload);
        if (seq !== mutationSeqRef.current) return;
        pendingPatchRef.current = {};
        setHasPendingLocalChanges(false);
        applyServerPreferences(updated);
        setPreferencesSynced(true);
        setPreferencesError(null);
      } catch (err) {
        if (seq !== mutationSeqRef.current) return;
        pendingPatchRef.current = { ...pendingPatchRef.current, ...patch };
        setHasPendingLocalChanges(true);
        const apiErr =
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: "NETWORK_ERROR",
                message: "Saved locally, but could not sync preference to the backend.",
                recoverable: true,
              });
        setPreferencesSynced(false);
        setPreferencesError(apiErr);
      }
    },
    [applyServerPreferences],
  );

  const syncPreferences = useCallback(async () => {
    const pending = pendingPatchRef.current;
    if (Object.keys(pending).length > 0) {
      await updatePreferences(pending);
      return;
    }
    await refreshPreferences(true);
  }, [refreshPreferences, updatePreferences]);

  const setTextScale = useCallback(
    (scale: TextScale) => {
      void updatePreferences({ text_scale: scale });
    },
    [updatePreferences],
  );

  const setReducedMotion = useCallback(
    (reduced: boolean) => {
      void updatePreferences({ reduced_motion: reduced });
    },
    [updatePreferences],
  );

  const value = useMemo<AccessibilityContextValue>(
    () => ({
      textScale,
      setTextScale,
      reducedMotion,
      setReducedMotion,
      preferredLanguage,
      timezone,
      ttsEnabled,
      demoModeEnabled,
      preferencesLoading,
      preferencesSynced,
      hasPendingLocalChanges,
      preferencesError,
      updatePreferences,
      refreshPreferences,
      syncPreferences,
    }),
    [
      textScale,
      setTextScale,
      reducedMotion,
      setReducedMotion,
      preferredLanguage,
      timezone,
      ttsEnabled,
      demoModeEnabled,
      preferencesLoading,
      preferencesSynced,
      hasPendingLocalChanges,
      preferencesError,
      updatePreferences,
      refreshPreferences,
      syncPreferences,
    ],
  );

  return <AccessibilityContext.Provider value={value}>{children}</AccessibilityContext.Provider>;
}

export function useAccessibility(): AccessibilityContextValue {
  const ctx = useContext(AccessibilityContext);
  if (!ctx) {
    throw new Error("useAccessibility must be used within AccessibilityProvider");
  }
  return ctx;
}
