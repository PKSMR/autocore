import type { ChangeEvent, FormEvent, ReactNode } from "react";
import { useEffect, useId, useState } from "react";
import {
  Download,
  FileSpreadsheet,
  LogOut,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Upload,
} from "lucide-react";
import { ApiError, autoCoreApi, triggerBlobDownload } from "../../api/client";
import { Alert, Button, Card, Dialog, StatusLabel, TextField } from "../../components/ui";
import { useAccessibility, type TextScale } from "../../context/AccessibilityContext";
import { useCapabilities } from "../../context/CapabilitiesContext";
import { usePwaInstall } from "../../swRegister";
import type {
  CsvEntityType,
  ImportApplyResponse,
  ImportPreviewResponse,
  PreferredLanguage,
} from "../../types/autocore";
import { pickLocale } from "../routes/UndoConfirmDialog";
import routeStyles from "../routes/RoutePage.module.css";
import styles from "./SettingsView.module.css";

const TIMEZONE_OPTIONS = [
  "Asia/Kolkata",
  "UTC",
  "Asia/Dubai",
  "Asia/Singapore",
  "Europe/London",
  "America/New_York",
  "America/Los_Angeles",
];

async function readFileAsText(file: File): Promise<string> {
  if (typeof file.text === "function") {
    return file.text();
  }
  return new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(typeof reader.result === "string" ? reader.result : "");
    reader.onerror = () => reject(reader.error ?? new Error("Failed to read file"));
    reader.readAsText(file);
  });
}

function extractEntityCount(entry: unknown): number {
  if (typeof entry === "number" && Number.isFinite(entry)) return entry;
  if (typeof entry === "object" && entry !== null) {
    const obj = entry as Record<string, unknown>;
    if (typeof obj.total === "number" && Number.isFinite(obj.total)) return obj.total;
    if (typeof obj.new === "number" && Number.isFinite(obj.new)) {
      const dup = typeof obj.duplicates === "number" && Number.isFinite(obj.duplicates) ? obj.duplicates : 0;
      return obj.new + dup;
    }
  }
  return 0;
}

function summarizeDuplicates(
  duplicates: Record<string, unknown>,
  uiLanguage: "en" | "hi",
): string[] {
  const warnings: string[] = [];
  const sections: { key: string; label: string }[] = [
    { key: "contacts", label: pickLocale(uiLanguage, "Contacts", "संपर्क") },
    { key: "tasks", label: pickLocale(uiLanguage, "Tasks", "कार्य") },
    { key: "calendar_events", label: pickLocale(uiLanguage, "Calendar events", "कैलेंडर कार्यक्रम") },
    { key: "reminders", label: pickLocale(uiLanguage, "Reminders", "रिमाइंडर") },
    { key: "templates", label: pickLocale(uiLanguage, "Templates", "टेम्पलेट") },
  ];

  for (const sec of sections) {
    const list = duplicates[sec.key];
    if (Array.isArray(list) && list.length > 0) {
      warnings.push(
        pickLocale(
          uiLanguage,
          `${sec.label}: ${list.length} matching existing record(s)`,
          `${sec.label}: ${list.length} मौजूदा रिकॉर्ड से मेल खाते हैं`,
        ),
      );
    }
  }

  if (duplicates.preferences_conflict === true) {
    warnings.push(
      pickLocale(
        uiLanguage,
        "Preferences: existing preferences already exist on this installation",
        "प्राथमिकताएं: इस उपकरण पर प्राथमिकताएं पहले से मौजूद हैं",
      ),
    );
  }

  return warnings;
}

function sumCountsRecord(record: Record<string, number> | undefined): number {
  if (!record) return 0;
  return Object.values(record).reduce((acc, v) => acc + (typeof v === "number" ? v : 0), 0);
}

export function SettingsView({ onBackHome }: { onBackHome: () => void }) {
  const {
    textScale,
    setTextScale,
    reducedMotion,
    setReducedMotion,
    uiLanguage,
    setUiLanguage,
    inputLanguage,
    preferredLanguage,
    assistedMode,
    setAssistedMode,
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
    syncPreferences,
    resetPreferences,
    t,
  } = useAccessibility();
  const { authRequired, authenticated, logoutDemoSession } = useCapabilities();
  const { canInstall, isInstalled, promptInstall } = usePwaInstall();

  const [signingOut, setSigningOut] = useState(false);
  const [installingPwa, setInstallingPwa] = useState(false);

  // Schedule & briefing defaults form state
  const [durationInput, setDurationInput] = useState(String(defaultEventDurationMinutes));
  const [offsetInput, setOffsetInput] = useState(
    defaultReminderOffsetMinutes !== null && defaultReminderOffsetMinutes !== undefined
      ? String(defaultReminderOffsetMinutes)
      : "",
  );
  const [defaultsError, setDefaultsError] = useState<string | null>(null);
  const [defaultsSavedMsg, setDefaultsSavedMsg] = useState<string | null>(null);
  const [savingDefaults, setSavingDefaults] = useState(false);

  // Onboarding & Reset dialogs
  const [onboardingOpen, setOnboardingOpen] = useState(false);
  const [resetDialogOpen, setResetDialogOpen] = useState(false);
  const [resetting, setResetting] = useState(false);
  const [resetSuccessMsg, setResetSuccessMsg] = useState<string | null>(null);

  // Data Portability state
  const [exportingJson, setExportingJson] = useState(false);
  const [exportingCsvEntity, setExportingCsvEntity] = useState<CsvEntityType | null>(null);
  const [portabilityError, setPortabilityError] = useState<string | null>(null);
  const [portabilitySuccess, setPortabilitySuccess] = useState<string | null>(null);

  const [importFileName, setImportFileName] = useState<string | null>(null);
  const [importPayload, setImportPayload] = useState<unknown | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [previewingImport, setPreviewingImport] = useState(false);
  const [importPreview, setImportPreview] = useState<ImportPreviewResponse | null>(null);
  const [replaceExisting, setReplaceExisting] = useState(false);
  const [importOptionNotice, setImportOptionNotice] = useState<string | null>(null);
  const [confirmImportOpen, setConfirmImportOpen] = useState(false);
  const [applyingImport, setApplyingImport] = useState(false);
  const [importResult, setImportResult] = useState<ImportApplyResponse | null>(null);

  const tzSelectId = useId();
  const importInputId = useId();

  useEffect(() => {
    setDurationInput(String(defaultEventDurationMinutes));
  }, [defaultEventDurationMinutes]);

  useEffect(() => {
    setOffsetInput(
      defaultReminderOffsetMinutes !== null && defaultReminderOffsetMinutes !== undefined
        ? String(defaultReminderOffsetMinutes)
        : "",
    );
  }, [defaultReminderOffsetMinutes]);

  const effectiveInputLanguage = inputLanguage || preferredLanguage || "auto";

  const scaleOptions: { value: TextScale; label: string }[] = [
    { value: "normal", label: t("settings.scaleNormal") },
    { value: "large", label: t("settings.scaleLarge") },
    { value: "xl", label: t("settings.scaleXl") },
  ];

  const languageOptions: { value: PreferredLanguage; label: ReactNode }[] = [
    { value: "auto", label: t("settings.langAuto") },
    { value: "en", label: t("settings.langEn") },
    { value: "hi", label: t("settings.langHi") },
    { value: "hinglish", label: t("settings.langHinglish") },
  ];

  const csvOptions: { entity: CsvEntityType; label: string }[] = [
    { entity: "contacts", label: t("nav.contacts") },
    { entity: "tasks", label: t("nav.tasks") },
    { entity: "calendar_events", label: t("nav.calendar") },
    { entity: "reminders", label: t("nav.reminders") },
  ];

  const timezoneChoices = TIMEZONE_OPTIONS.includes(timezone)
    ? TIMEZONE_OPTIONS
    : [timezone, ...TIMEZONE_OPTIONS];

  const handleSaveDefaults = async (event: FormEvent) => {
    event.preventDefault();
    if (savingDefaults) return;
    setDefaultsError(null);
    setDefaultsSavedMsg(null);

    const parsedDuration = Number(durationInput.trim());
    if (!Number.isInteger(parsedDuration) || parsedDuration < 5 || parsedDuration > 480) {
      setDefaultsError(
        pickLocale(
          uiLanguage,
          "Default event duration must be a whole number between 5 and 480 minutes.",
          "डिफ़ॉल्ट कार्यक्रम अवधि 5 से 480 मिनट के बीच की पूर्ण संख्या होनी चाहिए।",
        ),
      );
      return;
    }

    const trimmedOffset = offsetInput.trim();
    let parsedOffset: number | null = null;
    if (trimmedOffset !== "") {
      parsedOffset = Number(trimmedOffset);
      if (!Number.isInteger(parsedOffset) || parsedOffset < 0 || parsedOffset > 10080) {
        setDefaultsError(
          pickLocale(
            uiLanguage,
            "Reminder lead time must be empty or a whole number between 0 and 10080 minutes.",
            "रिमाइंडर अग्रिम समय खाली या 0 से 10080 मिनट के बीच की पूर्ण संख्या होना चाहिए।",
          ),
        );
        return;
      }
    }

    setSavingDefaults(true);
    try {
      await updatePreferences({
        default_event_duration_minutes: parsedDuration,
        default_reminder_offset_minutes: parsedOffset,
      });
      setDefaultsSavedMsg(
        pickLocale(uiLanguage, "Schedule defaults saved.", "समय-सारणी डिफ़ॉल्ट सहेजे गए।"),
      );
    } finally {
      setSavingDefaults(false);
    }
  };

  const handleClearReminderOffset = async () => {
    setOffsetInput("");
    setDefaultsError(null);
    setDefaultsSavedMsg(null);
    setSavingDefaults(true);
    try {
      await updatePreferences({ default_reminder_offset_minutes: null });
      setDefaultsSavedMsg(
        pickLocale(
          uiLanguage,
          "Default reminder lead time cleared.",
          "डिफ़ॉल्ट रिमाइंडर अग्रिम समय हटाया गया।",
        ),
      );
    } finally {
      setSavingDefaults(false);
    }
  };

  const handleConfirmReset = async () => {
    if (resetting) return;
    setResetting(true);
    setResetSuccessMsg(null);
    try {
      await resetPreferences();
      setResetDialogOpen(false);
      setResetSuccessMsg(
        pickLocale(
          uiLanguage,
          "Preferences restored to defaults.",
          "प्राथमिकताएं डिफ़ॉल्ट पर रीसेट की गईं।",
        ),
      );
    } finally {
      setResetting(false);
    }
  };

  const handleExportJsonBundle = async () => {
    if (exportingJson) return;
    setExportingJson(true);
    setPortabilityError(null);
    setPortabilitySuccess(null);
    try {
      const bundle = await autoCoreApi.exportBundle();
      const blob = new Blob([JSON.stringify(bundle, null, 2)], {
        type: "application/json;charset=utf-8",
      });
      triggerBlobDownload(blob, "autocore-export.json");
      setPortabilitySuccess(
        pickLocale(
          uiLanguage,
          "Downloaded JSON export bundle (autocore-export.json).",
          "JSON निर्यात बंडल (autocore-export.json) डाउनलोड किया गया।",
        ),
      );
    } catch (err) {
      setPortabilityError(
        err instanceof ApiError
          ? err.message
          : pickLocale(uiLanguage, "Could not export JSON bundle.", "JSON बंडल निर्यात नहीं हो सका।"),
      );
    } finally {
      setExportingJson(false);
    }
  };

  const handleExportCsv = async (entityType: CsvEntityType) => {
    if (exportingCsvEntity) return;
    setExportingCsvEntity(entityType);
    setPortabilityError(null);
    setPortabilitySuccess(null);
    try {
      const result = await autoCoreApi.exportCsv(entityType, { download: true });
      setPortabilitySuccess(
        pickLocale(
          uiLanguage,
          `Downloaded CSV export (${result.filename}).`,
          `CSV निर्यात (${result.filename}) डाउनलोड किया गया।`,
        ),
      );
    } catch (err) {
      setPortabilityError(
        err instanceof ApiError
          ? err.message
          : pickLocale(uiLanguage, "Could not export CSV file.", "CSV फ़ाइल निर्यात नहीं हो सकी।"),
      );
    } finally {
      setExportingCsvEntity(null);
    }
  };

  const handleSelectImportFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    setImportPreview(null);
    setImportResult(null);
    setImportError(null);
    setImportOptionNotice(null);
    setPortabilitySuccess(null);

    if (!file) {
      setImportFileName(null);
      setImportPayload(null);
      return;
    }

    setImportFileName(file.name);
    try {
      const text = await readFileAsText(file);
      const parsed: unknown = JSON.parse(text);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        throw new Error("Invalid JSON bundle object");
      }
      setImportPayload(parsed);
    } catch {
      setImportPayload(null);
      setImportError(t("settings.importInvalidFile"));
    }
  };

  const handlePreviewImport = async () => {
    if (!importPayload || previewingImport) return;
    setPreviewingImport(true);
    setImportError(null);
    setImportOptionNotice(null);
    setImportResult(null);
    try {
      const preview = await autoCoreApi.previewImport(importPayload, {
        replaceExisting: Boolean(replaceExisting),
      });
      if (!preview.valid) {
        setImportError(t("settings.importInvalidFile"));
        setImportPreview(null);
        return;
      }
      setImportPreview(preview);
    } catch (err) {
      setImportError(
        err instanceof ApiError ? err.message : t("settings.importInvalidFile"),
      );
      setImportPreview(null);
    } finally {
      setPreviewingImport(false);
    }
  };

  const handleApplyImport = async () => {
    if (!importPayload || !importPreview || applyingImport) return;
    setApplyingImport(true);
    setImportError(null);
    try {
      const res = await autoCoreApi.applyImport(importPayload, Boolean(replaceExisting), {
        expectedPreviewHash: importPreview.preview_hash ?? null,
        ...(importPreview.preview_id ? { previewId: importPreview.preview_id } : {}),
      });
      setImportResult(res);
      setConfirmImportOpen(false);
      setImportPreview(null);
      setPortabilitySuccess(null);
    } catch (err) {
      setImportError(
        err instanceof ApiError
          ? err.message
          : pickLocale(uiLanguage, "Import failed.", "आयात विफल रहा।"),
      );
      setConfirmImportOpen(false);
    } finally {
      setApplyingImport(false);
    }
  };

  const handleCompleteOnboarding = (markCompleted: boolean) => {
    if (markCompleted) {
      void updatePreferences({ onboarding_completed: true });
    }
    setOnboardingOpen(false);
  };

  const previewCounts = importPreview?.counts ?? {};
  const duplicateWarnings = importPreview
    ? summarizeDuplicates(importPreview.duplicates ?? {}, uiLanguage)
    : [];

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.header}>
        <h1 className={`display-section ${routeStyles.title}`}>{t("settings.title")}</h1>
        <p className={routeStyles.subtitle}>{t("settings.subtitle")}</p>
      </header>

      <Alert
        variant={preferencesError ? "warning" : preferencesSynced ? "success" : "info"}
        title={
          preferencesError
            ? t("settings.offlineTitle")
            : preferencesSynced
              ? t("settings.syncedTitle")
              : t("settings.loadingTitle")
        }
        actions={
          <>
            {!preferencesSynced && (
              <StatusLabel variant="neutral">
                {hasPendingLocalChanges ? t("settings.localPending") : t("settings.localActive")}
              </StatusLabel>
            )}
            <Button
              variant="secondary"
              loading={preferencesLoading}
              leadingIcon={<RefreshCw size={16} />}
              onClick={() => void syncPreferences()}
            >
              {hasPendingLocalChanges ? t("settings.pushLocal") : t("settings.syncButton")}
            </Button>
          </>
        }
      >
        {preferencesError ? preferencesError.message : t("settings.syncHelp")}
      </Alert>

      {resetSuccessMsg && (
        <Alert
          variant="success"
          title={t("settings.resetTitle")}
          actions={
            <Button variant="quiet" onClick={() => setResetSuccessMsg(null)}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {resetSuccessMsg}
        </Alert>
      )}

      {/* UI Language */}
      <Card variant="strong" className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.uiLanguageTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.uiLanguageDescription")}</p>
        <div className={styles.optionRow} role="group" aria-label={t("settings.uiLanguageTitle")}>
          <button
            type="button"
            aria-pressed={uiLanguage === "en"}
            className={[
              styles.optionButton,
              uiLanguage === "en" ? styles.optionButtonActive : "",
            ]
              .filter(Boolean)
              .join(" ")}
            onClick={() => setUiLanguage("en")}
          >
            {t("settings.uiLanguageEn")}
          </button>
          <button
            type="button"
            lang="hi"
            aria-pressed={uiLanguage === "hi"}
            className={[
              styles.optionButton,
              uiLanguage === "hi" ? styles.optionButtonActive : "",
            ]
              .filter(Boolean)
              .join(" ")}
            onClick={() => setUiLanguage("hi")}
          >
            {t("settings.uiLanguageHi")}
          </button>
        </div>
      </Card>

      {/* Guided / Assisted Mode */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.assistedModeTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.assistedModeDescription")}</p>
        <div className={styles.optionRow} role="group" aria-label={t("settings.assistedModeTitle")}>
          <button
            type="button"
            aria-pressed={!assistedMode}
            className={[
              styles.optionButton,
              !assistedMode ? styles.optionButtonActive : "",
            ]
              .filter(Boolean)
              .join(" ")}
            onClick={() => setAssistedMode(false)}
          >
            {t("settings.assistedModeOff")}
          </button>
          <button
            type="button"
            aria-pressed={assistedMode}
            className={[
              styles.optionButton,
              assistedMode ? styles.optionButtonActive : "",
            ]
              .filter(Boolean)
              .join(" ")}
            onClick={() => setAssistedMode(true)}
          >
            {t("settings.assistedModeOn")}
          </button>
        </div>
      </Card>

      {/* Text Size */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.textSizeTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.textSizeDescription")}</p>
        <div className={styles.optionRow} role="group" aria-label={t("settings.textSizeTitle")}>
          {scaleOptions.map((option) => {
            const active = textScale === option.value;
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                className={[styles.optionButton, active ? styles.optionButtonActive : ""]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setTextScale(option.value)}
              >
                {option.label}
              </button>
            );
          })}
        </div>
      </Card>

      {/* Motion */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.motionTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.motionDescription")}</p>
        <div className={styles.optionRow} role="group" aria-label={t("settings.motionTitle")}>
          <button
            type="button"
            aria-pressed={!reducedMotion}
            className={[styles.optionButton, !reducedMotion ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => setReducedMotion(false)}
          >
            {t("settings.motionStandard")}
          </button>
          <button
            type="button"
            aria-pressed={reducedMotion}
            className={[styles.optionButton, reducedMotion ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => setReducedMotion(true)}
          >
            {t("settings.motionReduced")}
          </button>
        </div>
      </Card>

      {/* Spoken Feedback */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.speechTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.speechDescription")}</p>
        <div className={styles.optionRow} role="group" aria-label={t("settings.speechTitle")}>
          <button
            type="button"
            aria-pressed={!ttsEnabled}
            className={[styles.optionButton, !ttsEnabled ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => void updatePreferences({ tts_enabled: false })}
          >
            {t("settings.speechOff")}
          </button>
          <button
            type="button"
            aria-pressed={ttsEnabled}
            className={[styles.optionButton, ttsEnabled ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => void updatePreferences({ tts_enabled: true })}
          >
            {t("settings.speechOn")}
          </button>
        </div>
      </Card>

      {/* Command Input Language & Timezone */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.commandLanguageTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.commandLanguageDescription")}</p>
        <div
          className={styles.optionRow}
          role="group"
          aria-label={pickLocale(uiLanguage, "Preferred command language", "पसंदीदा निर्देश भाषा")}
        >
          {languageOptions.map((option) => {
            const active = effectiveInputLanguage === option.value;
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                className={[styles.optionButton, active ? styles.optionButtonActive : ""]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() =>
                  void updatePreferences({
                    input_language: option.value,
                    preferred_language: option.value,
                  })
                }
              >
                {option.label}
              </button>
            );
          })}
        </div>

        <div className={styles.selectField}>
          <label htmlFor={tzSelectId} className={styles.selectLabel}>
            {t("settings.timezoneLabel")}
          </label>
          <select
            id={tzSelectId}
            className={styles.select}
            value={timezone}
            onChange={(e) => void updatePreferences({ timezone: e.target.value })}
          >
            {timezoneChoices.map((tz) => (
              <option key={tz} value={tz}>
                {tz}
              </option>
            ))}
          </select>
        </div>
      </Card>

      {/* Schedule & Briefing Defaults */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.defaultsTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.defaultsDescription")}</p>

        <form className={styles.defaultsForm} onSubmit={(e) => void handleSaveDefaults(e)} noValidate>
          <div className={styles.defaultsGrid}>
            <TextField
              label={t("settings.defaultDurationLabel")}
              type="number"
              min={5}
              max={480}
              value={durationInput}
              onChange={(e) => {
                setDurationInput(e.target.value);
                if (defaultsError) setDefaultsError(null);
              }}
            />

            <div className={styles.offsetRow}>
              <TextField
                label={t("settings.defaultReminderOffsetLabel")}
                type="number"
                min={0}
                max={10080}
                value={offsetInput}
                placeholder={pickLocale(uiLanguage, "None", "कोई नहीं")}
                onChange={(e) => {
                  setOffsetInput(e.target.value);
                  if (defaultsError) setDefaultsError(null);
                }}
              />
              <Button
                type="button"
                variant="quiet"
                disabled={savingDefaults || offsetInput.trim() === ""}
                onClick={() => void handleClearReminderOffset()}
              >
                {t("common.clear")}
              </Button>
            </div>
          </div>

          <div className={styles.optionRow}>
            <Button type="submit" variant="secondary" loading={savingDefaults}>
              {t("common.save")}
            </Button>
          </div>
        </form>

        {defaultsError && (
          <Alert variant="error" title={t("common.errorGeneric")}>
            {defaultsError}
          </Alert>
        )}

        {defaultsSavedMsg && (
          <Alert variant="success" title={t("settings.defaultsTitle")}>
            {defaultsSavedMsg}
          </Alert>
        )}

        <label className={styles.checkboxLabel}>
          <input
            type="checkbox"
            checked={briefingOnStartup}
            onChange={(e) => void updatePreferences({ briefing_on_startup: e.target.checked })}
          />
          <span>{t("settings.briefingStartupLabel")}</span>
        </label>
      </Card>

      {/* Demonstration Mode */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.demoModeTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.demoModeDescription")}</p>
        <div className={styles.optionRow} role="group" aria-label={t("settings.demoModeTitle")}>
          <button
            type="button"
            aria-pressed={demoModeEnabled}
            className={[styles.optionButton, demoModeEnabled ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => void updatePreferences({ demo_mode_enabled: true })}
          >
            {t("common.enabled")}
          </button>
          <button
            type="button"
            aria-pressed={!demoModeEnabled}
            className={[styles.optionButton, !demoModeEnabled ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => void updatePreferences({ demo_mode_enabled: false })}
          >
            {t("common.disabled")}
          </button>
        </div>
      </Card>

      {/* PWA Install Card (only shown when installable or already installed) */}
      {((canInstall && !isInstalled) || isInstalled) && (
        <Card className={styles.group}>
          <h2 className={styles.groupTitle}>{t("pwa.installTitle")}</h2>
          <p className={styles.groupDescription}>
            {isInstalled ? t("pwa.installedNotice") : t("pwa.installDescription")}
          </p>
          {canInstall && !isInstalled && (
            <div className={styles.optionRow}>
              <Button
                variant="primary"
                aria-disabled={installingPwa || undefined}
                leadingIcon={<Download size={16} />}
                onClick={() => {
                  if (installingPwa) return;
                  setInstallingPwa(true);
                  void promptInstall().finally(() => setInstallingPwa(false));
                }}
              >
                {t("pwa.installButton")}
              </Button>
            </div>
          )}
        </Card>
      )}

      {/* Onboarding & Reset Preferences */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.resetTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.resetDescription")}</p>
        <div className={styles.optionRow}>
          <Button
            variant="secondary"
            leadingIcon={<Sparkles size={16} />}
            onClick={() => setOnboardingOpen(true)}
          >
            {t("settings.restartOnboarding")}
          </Button>
          <Button
            variant="destructive"
            leadingIcon={<RotateCcw size={16} />}
            onClick={() => setResetDialogOpen(true)}
          >
            {t("settings.resetButton")}
          </Button>
        </div>
      </Card>

      {/* Data Portability (Export & Import) */}
      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>{t("settings.portabilityTitle")}</h2>
        <p className={styles.groupDescription}>{t("settings.portabilityDescription")}</p>

        <Alert
          variant="warning"
          title={pickLocale(
            uiLanguage,
            "Privacy notice for exported files",
            "निर्यात की गई फ़ाइलों के लिए गोपनीयता सूचना",
          )}
        >
          {pickLocale(
            uiLanguage,
            "Exported files may contain private personal records (contacts, tasks, calendar events, reminders, and templates). Demo access tokens and raw microphone audio are never exported.",
            "निर्यात की गई फ़ाइलों में आपके निजी व्यक्तिगत रिकॉर्ड (संपर्क, कार्य, कैलेंडर कार्यक्रम, रिमाइंडर और टेम्पलेट) हो सकते हैं। डेमो एक्सेस टोकन और कच्चा माइक्रोफ़ोन ऑडियो कभी निर्यात नहीं होते।",
          )}
        </Alert>

        {portabilityError && (
          <Alert
            variant="error"
            title={t("common.errorGeneric")}
            actions={
              <Button variant="quiet" onClick={() => setPortabilityError(null)}>
                {t("common.dismiss")}
              </Button>
            }
          >
            {portabilityError}
          </Alert>
        )}

        {portabilitySuccess && (
          <Alert
            variant="success"
            title={t("settings.portabilityTitle")}
            actions={
              <Button variant="quiet" onClick={() => setPortabilitySuccess(null)}>
                {t("common.dismiss")}
              </Button>
            }
          >
            {portabilitySuccess}
          </Alert>
        )}

        <div className={styles.subSection}>
          <h3 className={styles.subTitle}>{t("settings.exportJson")}</h3>
          <div className={styles.optionRow}>
            <Button
              variant="primary"
              loading={exportingJson}
              leadingIcon={<Download size={16} />}
              onClick={() => void handleExportJsonBundle()}
            >
              {t("settings.exportJson")}
            </Button>
          </div>
        </div>

        <div className={styles.subSection}>
          <h3 className={styles.subTitle}>{t("settings.exportCsvLabel")}</h3>
          <div className={styles.optionRow}>
            {csvOptions.map((item) => (
              <Button
                key={item.entity}
                variant="secondary"
                loading={exportingCsvEntity === item.entity}
                disabled={exportingCsvEntity !== null && exportingCsvEntity !== item.entity}
                leadingIcon={<FileSpreadsheet size={16} />}
                onClick={() => void handleExportCsv(item.entity)}
              >
                {item.label}
              </Button>
            ))}
          </div>
        </div>

        <div className={styles.subSection}>
          <label htmlFor={importInputId} className={styles.subTitle}>
            {t("settings.importLabel")}
          </label>
          <input
            id={importInputId}
            type="file"
            accept="application/json,.json"
            className={styles.fileInput}
            onChange={(e) => void handleSelectImportFile(e)}
          />
          {importFileName && (
            <span className="text-meta">
              {pickLocale(uiLanguage, "Selected file:", "चयनित फ़ाइल:")} {importFileName}
            </span>
          )}

          {importError && (
            <Alert variant="error" title={t("settings.importLabel")}>
              {importError}
            </Alert>
          )}

          {importOptionNotice && (
            <Alert variant="info" title={t("settings.importLabel")}>
              {importOptionNotice}
            </Alert>
          )}

          <label className={styles.checkboxLabel}>
            <input
              type="checkbox"
              checked={replaceExisting}
              disabled={previewingImport || applyingImport}
              onChange={(e) => {
                const nextChecked = e.target.checked;
                setReplaceExisting(nextChecked);
                if (importPreview) {
                  setImportPreview(null);
                  setConfirmImportOpen(false);
                  setImportOptionNotice(
                    pickLocale(
                      uiLanguage,
                      "Import mode changed. Preview the import again to lock the updated option before applying.",
                      "आयात विकल्प बदल गया है। लागू करने से पहले नया विकल्प लॉक करने के लिए कृपया फिर से पूर्वावलोकन करें।",
                    ),
                  );
                }
              }}
            />
            <span>{t("settings.importReplaceExisting")}</span>
          </label>

          <div className={styles.optionRow}>
            <Button
              variant="secondary"
              loading={previewingImport}
              disabled={!importPayload || previewingImport || applyingImport}
              leadingIcon={<Upload size={16} />}
              onClick={() => void handlePreviewImport()}
            >
              {t("settings.importPreview")}
            </Button>
          </div>

          {importPreview && (
            <div className={styles.previewBox}>
              <p style={{ margin: 0 }}>
                {t("settings.importPreviewSummary", {
                  contacts: extractEntityCount(previewCounts.contacts),
                  tasks: extractEntityCount(previewCounts.tasks),
                  events: extractEntityCount(previewCounts.calendar_events),
                  reminders: extractEntityCount(previewCounts.reminders),
                  templates: extractEntityCount(previewCounts.templates),
                })}
              </p>

              {duplicateWarnings.length > 0 && (
                <Alert
                  variant="warning"
                  title={pickLocale(
                    uiLanguage,
                    "Duplicate / existing records detected",
                    "डुप्लीकेट / मौजूदा रिकॉर्ड मिले",
                  )}
                >
                  <ul className={styles.duplicateList}>
                    {duplicateWarnings.map((warning, idx) => (
                      <li key={idx}>{warning}</li>
                    ))}
                  </ul>
                </Alert>
              )}

              <div className={styles.optionRow}>
                <Button
                  variant="primary"
                  disabled={applyingImport}
                  onClick={() => setConfirmImportOpen(true)}
                >
                  {t("settings.importApply")}
                </Button>
              </div>
            </div>
          )}

          {importResult && (
            <Alert variant="success" title={t("settings.importSuccess")}>
              {pickLocale(
                uiLanguage,
                `Created: ${sumCountsRecord(importResult.created)}, Updated: ${sumCountsRecord(importResult.updated)}, Skipped: ${sumCountsRecord(importResult.skipped)}.`,
                `निर्मित: ${sumCountsRecord(importResult.created)}, अपडेट: ${sumCountsRecord(importResult.updated)}, छोड़े गए: ${sumCountsRecord(importResult.skipped)}।`,
              )}
            </Alert>
          )}
        </div>
      </Card>

      {/* Protected Demo Session */}
      {authRequired && authenticated && (
        <Card className={styles.group}>
          <h2 className={styles.groupTitle}>{t("auth.sessionTitle")}</h2>
          <p className={styles.groupDescription}>{t("auth.sessionDescription")}</p>
          <div className={styles.optionRow}>
            <Button
              variant="secondary"
              loading={signingOut}
              leadingIcon={<LogOut size={16} />}
              onClick={() => {
                setSigningOut(true);
                void logoutDemoSession().finally(() => setSigningOut(false));
              }}
            >
              {t("auth.signOut")}
            </Button>
          </div>
        </Card>
      )}

      <div>
        <Button variant="secondary" onClick={onBackHome}>
          {t("common.backHome")}
        </Button>
      </div>

      {/* Onboarding Guide Dialog */}
      <Dialog
        open={onboardingOpen}
        onClose={() => setOnboardingOpen(false)}
        title={t("onboarding.title")}
        footer={
          <>
            <Button variant="quiet" onClick={() => handleCompleteOnboarding(true)}>
              {t("onboarding.skip")}
            </Button>
            <Button variant="primary" onClick={() => handleCompleteOnboarding(true)}>
              {t("onboarding.finish")}
            </Button>
          </>
        }
      >
        <div className={styles.onboardingStack}>
          <p style={{ margin: 0 }}>{t("onboarding.subtitle")}</p>

          <div className={styles.onboardingStep}>
            <strong>{t("onboarding.stepLanguage")}</strong>
            <div className={styles.optionRow} role="group" aria-label={t("onboarding.stepLanguage")}>
              <button
                type="button"
                aria-pressed={uiLanguage === "en"}
                className={[
                  styles.optionButton,
                  uiLanguage === "en" ? styles.optionButtonActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setUiLanguage("en")}
              >
                {t("settings.uiLanguageEn")}
              </button>
              <button
                type="button"
                lang="hi"
                aria-pressed={uiLanguage === "hi"}
                className={[
                  styles.optionButton,
                  uiLanguage === "hi" ? styles.optionButtonActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setUiLanguage("hi")}
              >
                {t("settings.uiLanguageHi")}
              </button>
            </div>
          </div>

          <div className={styles.onboardingStep}>
            <strong>{t("onboarding.stepGuided")}</strong>
            <div className={styles.optionRow} role="group" aria-label={t("onboarding.stepGuided")}>
              <button
                type="button"
                aria-pressed={!assistedMode}
                className={[
                  styles.optionButton,
                  !assistedMode ? styles.optionButtonActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setAssistedMode(false)}
              >
                {t("settings.assistedModeOff")}
              </button>
              <button
                type="button"
                aria-pressed={assistedMode}
                className={[
                  styles.optionButton,
                  assistedMode ? styles.optionButtonActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setAssistedMode(true)}
              >
                {t("settings.assistedModeOn")}
              </button>
            </div>
          </div>

          <div className={styles.onboardingStep}>
            <strong>{t("onboarding.stepSafety")}</strong>
            <Alert variant="info" title={t("onboarding.stepSafety")}>
              {t("onboarding.safetyNote")}
            </Alert>
          </div>
        </div>
      </Dialog>

      {/* Reset Preferences Confirmation Dialog */}
      <Dialog
        open={resetDialogOpen}
        onClose={() => {
          if (!resetting) setResetDialogOpen(false);
        }}
        dismissible={!resetting}
        title={t("settings.resetTitle")}
        footer={
          <>
            <Button
              variant="secondary"
              disabled={resetting}
              onClick={() => setResetDialogOpen(false)}
            >
              {t("common.cancel")}
            </Button>
            <Button
              variant="destructive"
              loading={resetting}
              disabled={resetting}
              onClick={() => void handleConfirmReset()}
            >
              {t("common.confirm")}
            </Button>
          </>
        }
      >
        <p style={{ margin: 0 }}>{t("settings.resetConfirm")}</p>
      </Dialog>

      {/* Import Apply Confirmation Dialog */}
      <Dialog
        open={confirmImportOpen}
        onClose={() => {
          if (!applyingImport) setConfirmImportOpen(false);
        }}
        dismissible={!applyingImport}
        title={t("settings.importApply")}
        footer={
          <>
            <Button
              variant="secondary"
              disabled={applyingImport}
              onClick={() => setConfirmImportOpen(false)}
            >
              {t("common.cancel")}
            </Button>
            <Button
              variant="primary"
              loading={applyingImport}
              disabled={applyingImport}
              onClick={() => void handleApplyImport()}
            >
              {t("common.confirm")}
            </Button>
          </>
        }
      >
        <div className={styles.onboardingStack}>
          <p style={{ margin: 0 }}>
            {t("settings.importPreviewSummary", {
              contacts: extractEntityCount(previewCounts.contacts),
              tasks: extractEntityCount(previewCounts.tasks),
              events: extractEntityCount(previewCounts.calendar_events),
              reminders: extractEntityCount(previewCounts.reminders),
              templates: extractEntityCount(previewCounts.templates),
            })}
          </p>
          <p style={{ margin: 0 }}>
            {replaceExisting
              ? pickLocale(
                  uiLanguage,
                  "Existing matching records will be updated with imported values.",
                  "मौजूदा मेल खाते रिकॉर्ड आयात किए गए मानों से अपडेट होंगे।",
                )
              : pickLocale(
                  uiLanguage,
                  "Existing matching records will be preserved (skipped).",
                  "मौजूदा मेल खाते रिकॉर्ड सुरक्षित रहेंगे (छोड़े जाएंगे)।",
                )}
          </p>
        </div>
      </Dialog>
    </div>
  );
}
