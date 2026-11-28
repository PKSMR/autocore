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
import {
  normalizeUiLocale,
  translate,
  type TranslationKey,
  type UiLocale,
} from "../i18n";
import type {
  PreferredLanguage,
  PreferencesResponse,
  PreferencesUpdateRequest,
  TextScale,
} from "../types/autocore";

export type { TextScale } from "../types/autocore";
export type { UiLocale } from "../i18n";

interface AccessibilityContextValue {
  textScale: TextScale;
  setTextScale: (scale: TextScale) => void;
  reducedMotion: boolean;
  setReducedMotion: (reduced: boolean) => void;
  preferredLanguage: PreferredLanguage;
  uiLanguage: UiLocale;
  setUiLanguage: (lang: UiLocale) => void;
  inputLanguage: PreferredLanguage;
  assistedMode: boolean;
  setAssistedMode: (enabled: boolean) => void;
  onboardingCompleted: boolean;
  defaultReminderOffsetMinutes: number | null;
  defaultEventDurationMinutes: number;
  briefingOnStartup: boolean;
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
  resetPreferences: () => Promise<void>;
  t: (key: TranslationKey | (string & {}), params?: Record<string, string | number>) => string;
}

const AccessibilityContext = createContext<AccessibilityContextValue | null>(null);

const STORAGE_KEY_SCALE = "autocore.textScale";
const STORAGE_KEY_MOTION = "autocore.reducedMotion";
const STORAGE_KEY_UI_LANGUAGE = "autocore.uiLanguage";
const STORAGE_KEY_ASSISTED_MODE = "autocore.assistedMode";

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

function safeStorageRemove(key: string): void {
  try {
    window.localStorage.removeItem(key);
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

function getInitialUiLanguage(): UiLocale {
  if (typeof window === "undefined") return "en";
  const saved = safeStorageGet(STORAGE_KEY_UI_LANGUAGE);
  return normalizeUiLocale(saved);
}

function getInitialAssistedMode(): boolean {
  if (typeof window === "undefined") return false;
  return safeStorageGet(STORAGE_KEY_ASSISTED_MODE) === "true";
}

export function AccessibilityProvider({ children }: { children: ReactNode }) {
  const [textScale, setTextScaleState] = useState<TextScale>(getInitialScale);
  const [reducedMotion, setReducedMotionState] = useState<boolean>(getInitialReducedMotion);
  const [preferredLanguage, setPreferredLanguage] = useState<PreferredLanguage>("auto");
  const [uiLanguage, setUiLanguageState] = useState<UiLocale>(getInitialUiLanguage);
  const [inputLanguage, setInputLanguage] = useState<PreferredLanguage>("auto");
  const [assistedMode, setAssistedModeState] = useState<boolean>(getInitialAssistedMode);
  const [onboardingCompleted, setOnboardingCompleted] = useState<boolean>(false);
  const [defaultReminderOffsetMinutes, setDefaultReminderOffsetMinutes] = useState<number | null>(
    null,
  );
  const [defaultEventDurationMinutes, setDefaultEventDurationMinutes] = useState<number>(60);
  const [briefingOnStartup, setBriefingOnStartup] = useState<boolean>(false);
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

  useEffect(() => {
    document.documentElement.lang = uiLanguage;
    if (uiLanguage === "en") {
      safeStorageRemove(STORAGE_KEY_UI_LANGUAGE);
    } else {
      safeStorageSet(STORAGE_KEY_UI_LANGUAGE, uiLanguage);
    }
  }, [uiLanguage]);

  useEffect(() => {
    document.documentElement.setAttribute("data-assisted", String(assistedMode));
    if (!assistedMode) {
      safeStorageRemove(STORAGE_KEY_ASSISTED_MODE);
    } else {
      safeStorageSet(STORAGE_KEY_ASSISTED_MODE, "true");
    }
  }, [assistedMode]);

  const applyServerPreferences = useCallback((prefs: PreferencesResponse) => {
    if (isValidScale(prefs.text_scale)) {
      setTextScaleState(prefs.text_scale);
    }
    setReducedMotionState(Boolean(prefs.reduced_motion));
    if (isValidLanguage(prefs.preferred_language)) {
      setPreferredLanguage(prefs.preferred_language);
    }
    if (prefs.ui_language !== undefined) {
      setUiLanguageState(normalizeUiLocale(prefs.ui_language));
    }
    if (prefs.input_language !== undefined && isValidLanguage(prefs.input_language)) {
      setInputLanguage(prefs.input_language);
    } else if (isValidLanguage(prefs.preferred_language)) {
      setInputLanguage(prefs.preferred_language);
    }
    if (prefs.assisted_mode !== undefined) {
      setAssistedModeState(Boolean(prefs.assisted_mode));
    }
    if (prefs.onboarding_completed !== undefined) {
      setOnboardingCompleted(Boolean(prefs.onboarding_completed));
    }
    if (prefs.default_reminder_offset_minutes !== undefined) {
      setDefaultReminderOffsetMinutes(prefs.default_reminder_offset_minutes ?? null);
    }
    if (typeof prefs.default_event_duration_minutes === "number") {
      setDefaultEventDurationMinutes(prefs.default_event_duration_minutes);
    }
    if (prefs.briefing_on_startup !== undefined) {
      setBriefingOnStartup(Boolean(prefs.briefing_on_startup));
    }
    if (prefs.timezone) {
      setTimezone(prefs.timezone);
    }
    setTtsEnabled(Boolean(prefs.tts_enabled));
    setDemoModeEnabled(Boolean(prefs.demo_mode_enabled));
  }, []);

  const refreshPreferences = useCallback(
    async (forceApply = true) => {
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
    },
    [applyServerPreferences],
  );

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
      if (patch.ui_language !== undefined && patch.ui_language !== null) {
        setUiLanguageState(normalizeUiLocale(patch.ui_language));
      }
      if (patch.input_language !== undefined && patch.input_language !== null) {
        setInputLanguage(patch.input_language);
      }
      if (patch.assisted_mode !== undefined && patch.assisted_mode !== null) {
        setAssistedModeState(patch.assisted_mode);
      }
      if (patch.onboarding_completed !== undefined && patch.onboarding_completed !== null) {
        setOnboardingCompleted(patch.onboarding_completed);
      }
      if ("default_reminder_offset_minutes" in patch) {
        setDefaultReminderOffsetMinutes(patch.default_reminder_offset_minutes ?? null);
      }
      if (
        patch.default_event_duration_minutes !== undefined &&
        patch.default_event_duration_minutes !== null
      ) {
        setDefaultEventDurationMinutes(patch.default_event_duration_minutes);
      }
      if (patch.briefing_on_startup !== undefined && patch.briefing_on_startup !== null) {
        setBriefingOnStartup(patch.briefing_on_startup);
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

  const resetPreferences = useCallback(async () => {
    userMutatedRef.current = true;
    const seq = ++mutationSeqRef.current;
    try {
      const updated = await autoCoreApi.resetPreferences();
      if (seq !== mutationSeqRef.current) return;
      pendingPatchRef.current = {};
      setHasPendingLocalChanges(false);
      applyServerPreferences(updated);
      setPreferencesSynced(true);
      setPreferencesError(null);
    } catch (err) {
      if (seq !== mutationSeqRef.current) return;
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              code: "NETWORK_ERROR",
              message: "Could not reset preferences on the backend.",
              recoverable: true,
            });
      setPreferencesSynced(false);
      setPreferencesError(apiErr);
    }
  }, [applyServerPreferences]);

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

  const setUiLanguage = useCallback(
    (lang: UiLocale) => {
      void updatePreferences({ ui_language: lang });
    },
    [updatePreferences],
  );

  const setAssistedMode = useCallback(
    (enabled: boolean) => {
      void updatePreferences({ assisted_mode: enabled });
    },
    [updatePreferences],
  );

  const t = useCallback(
    (key: TranslationKey | (string & {}), params?: Record<string, string | number>) =>
      translate(uiLanguage, key, params),
    [uiLanguage],
  );

  const value = useMemo<AccessibilityContextValue>(
    () => ({
      textScale,
      setTextScale,
      reducedMotion,
      setReducedMotion,
      preferredLanguage,
      uiLanguage,
      setUiLanguage,
      inputLanguage,
      assistedMode,
      setAssistedMode,
      onboardingCompleted,
      defaultReminderOffsetMinutes,
      defaultEventDurationMinutes,
      briefingOnStartup,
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
      resetPreferences,
      t,
    }),
    [
      textScale,
      setTextScale,
      reducedMotion,
      setReducedMotion,
      preferredLanguage,
      uiLanguage,
      setUiLanguage,
      inputLanguage,
      assistedMode,
      setAssistedMode,
      onboardingCompleted,
      defaultReminderOffsetMinutes,
      defaultEventDurationMinutes,
      briefingOnStartup,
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
      resetPreferences,
      t,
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
