import type { ReactNode } from "react";
import { useId, useState } from "react";
import { LogOut, RefreshCw } from "lucide-react";
import { Alert, Button, Card, StatusLabel } from "../../components/ui";
import { useAccessibility, type TextScale } from "../../context/AccessibilityContext";
import { useCapabilities } from "../../context/CapabilitiesContext";
import type { PreferredLanguage } from "../../types/autocore";
import routeStyles from "../routes/RoutePage.module.css";
import styles from "./SettingsView.module.css";

const SCALE_OPTIONS: { value: TextScale; label: string }[] = [
  { value: "normal", label: "Normal (100%)" },
  { value: "large", label: "Large (112.5%)" },
  { value: "xl", label: "Extra large (125%)" },
];

const LANGUAGE_OPTIONS: { value: PreferredLanguage; label: ReactNode }[] = [
  { value: "auto", label: "Auto-detect" },
  { value: "en", label: "English" },
  {
    value: "hi",
    label: (
      <>
        Hindi (<span lang="hi">हिंदी</span>)
      </>
    ),
  },
  { value: "hinglish", label: "Hinglish" },
];

const TIMEZONE_OPTIONS = [
  "Asia/Kolkata",
  "UTC",
  "Asia/Dubai",
  "Asia/Singapore",
  "Europe/London",
  "America/New_York",
  "America/Los_Angeles",
];

export function SettingsView({ onBackHome }: { onBackHome: () => void }) {
  const {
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
    syncPreferences,
  } = useAccessibility();
  const { authRequired, authenticated, logoutDemoSession } = useCapabilities();
  const [signingOut, setSigningOut] = useState(false);

  const tzSelectId = useId();
  const timezoneChoices = TIMEZONE_OPTIONS.includes(timezone)
    ? TIMEZONE_OPTIONS
    : [timezone, ...TIMEZONE_OPTIONS];

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.header}>
        <h1 className={`display-section ${routeStyles.title}`}>ACCESSIBILITY &amp; SETTINGS</h1>
        <p className={routeStyles.subtitle}>
          Adjust text size, motion, command language, timezone, and spoken feedback preferences.
        </p>
      </header>

      <Alert
        variant={preferencesError ? "warning" : preferencesSynced ? "success" : "info"}
        title={
          preferencesError
            ? "Saved locally — backend sync unavailable"
            : preferencesSynced
              ? "Preferences synced with AutoCore"
              : "Loading saved preferences..."
        }
        actions={
          <>
            {!preferencesSynced && (
              <StatusLabel variant="neutral">
                {hasPendingLocalChanges ? "Local edits pending sync" : "Local display active"}
              </StatusLabel>
            )}
            <Button
              variant="secondary"
              loading={preferencesLoading}
              leadingIcon={<RefreshCw size={16} />}
              onClick={() => void syncPreferences()}
            >
              {hasPendingLocalChanges ? "Push local changes" : "Sync preferences"}
            </Button>
          </>
        }
      >
        {preferencesError
          ? preferencesError.message
          : "Display and accessibility changes take effect immediately across all pages."}
      </Alert>

      <Card variant="strong" className={styles.group}>
        <h2 className={styles.groupTitle}>Text size</h2>
        <p className={styles.groupDescription}>
          Increase interface text size across all screens without hiding controls.
        </p>
        <div className={styles.optionRow} role="group" aria-label="Text size">
          {SCALE_OPTIONS.map((option) => {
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

      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>Motion</h2>
        <p className={styles.groupDescription}>
          Minimize transitions and animation across the interface.
        </p>
        <div className={styles.optionRow} role="group" aria-label="Reduce motion">
          <button
            type="button"
            aria-pressed={!reducedMotion}
            className={[styles.optionButton, !reducedMotion ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => setReducedMotion(false)}
          >
            Standard motion
          </button>
          <button
            type="button"
            aria-pressed={reducedMotion}
            className={[styles.optionButton, reducedMotion ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => setReducedMotion(true)}
          >
            Reduced motion
          </button>
        </div>
      </Card>

      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>Spoken feedback</h2>
        <p className={styles.groupDescription}>
          Optionally read plan summaries and newly due reminders aloud while AutoCore is open. You
          can always stop or replay speech on screen.
        </p>
        <div className={styles.optionRow} role="group" aria-label="Spoken feedback">
          <button
            type="button"
            aria-pressed={!ttsEnabled}
            className={[styles.optionButton, !ttsEnabled ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => void updatePreferences({ tts_enabled: false })}
          >
            Off (manual playback only)
          </button>
          <button
            type="button"
            aria-pressed={ttsEnabled}
            className={[styles.optionButton, ttsEnabled ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => void updatePreferences({ tts_enabled: true })}
          >
            Read summaries aloud
          </button>
        </div>
      </Card>

      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>Command language &amp; timezone</h2>
        <p className={styles.groupDescription}>
          Preferred command language guides speech transcription and command understanding
          (English, Hindi, Hinglish). Interface menus and buttons remain in English.
        </p>
        <div className={styles.optionRow} role="group" aria-label="Preferred command language">
          {LANGUAGE_OPTIONS.map((option) => {
            const active = preferredLanguage === option.value;
            return (
              <button
                key={option.value}
                type="button"
                aria-pressed={active}
                className={[styles.optionButton, active ? styles.optionButtonActive : ""]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => void updatePreferences({ preferred_language: option.value })}
              >
                {option.label}
              </button>
            );
          })}
        </div>

        <div className={styles.selectField}>
          <label htmlFor={tzSelectId} className={styles.selectLabel}>
            Timezone (used for calendar, reminders, tasks, and history dates)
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

      <Card className={styles.group}>
        <h2 className={styles.groupTitle}>Demonstration mode</h2>
        <p className={styles.groupDescription}>
          Marks whether fictional demonstration contacts and sample workflows are enabled in
          settings. Never seeds contacts automatically unless you choose Add demo contacts on the
          Contacts page.
        </p>
        <div className={styles.optionRow} role="group" aria-label="Demo mode">
          <button
            type="button"
            aria-pressed={demoModeEnabled}
            className={[styles.optionButton, demoModeEnabled ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => void updatePreferences({ demo_mode_enabled: true })}
          >
            Enabled
          </button>
          <button
            type="button"
            aria-pressed={!demoModeEnabled}
            className={[styles.optionButton, !demoModeEnabled ? styles.optionButtonActive : ""]
              .filter(Boolean)
              .join(" ")}
            onClick={() => void updatePreferences({ demo_mode_enabled: false })}
          >
            Disabled
          </button>
        </div>
      </Card>

      {authRequired && authenticated && (
        <Card className={styles.group}>
          <h2 className={styles.groupTitle}>Protected demo session</h2>
          <p className={styles.groupDescription}>
            You are signed in with an HttpOnly session cookie for protected demo mode. Sign out to
            lock AutoCore on this browser.
          </p>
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
              Sign out
            </Button>
          </div>
        </Card>
      )}

      <div>
        <Button variant="secondary" onClick={onBackHome}>
          Return to Home
        </Button>
      </div>
    </div>
  );
}
