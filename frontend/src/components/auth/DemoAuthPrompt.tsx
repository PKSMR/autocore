import { useState, type FormEvent } from "react";
import { Eye, EyeOff, Lock } from "lucide-react";
import { ApiError } from "../../api/client";
import { useAccessibility } from "../../context/AccessibilityContext";
import { useCapabilities } from "../../context/CapabilitiesContext";
import { Alert, Button, Dialog, TextField } from "../ui";
import styles from "./DemoAuthPrompt.module.css";

export function DemoAuthPrompt() {
  const { needsUnlock, authNotice, clearAuthNotice, unlockDemoSession } = useCapabilities();
  const { uiLanguage, t } = useAccessibility();
  const [token, setToken] = useState("");
  const [showToken, setShowToken] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<ApiError | null>(null);

  if (!needsUnlock) {
    return null;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitting) return;

    const trimmed = token.trim();
    if (!trimmed) {
      setFieldError(t("auth.tokenRequired"));
      return;
    }

    setSubmitting(true);
    setFieldError(null);
    setSubmitError(null);
    clearAuthNotice();

    try {
      await unlockDemoSession(trimmed);
      setToken("");
      setShowToken(false);
    } catch (err) {
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              code: "AUTH_ERROR",
              message: t("auth.invalidToken"),
              recoverable: true,
            });
      setSubmitError(apiErr);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      open={needsUnlock}
      onClose={() => {}}
      dismissible={false}
      title={t("status.demoRequiredTitle")}
    >
      <p className={styles.description}>{t("auth.description")}</p>

      {authNotice && (
        <Alert variant="info" title={uiLanguage === "hi" ? "सत्र लॉक है" : "Session locked"}>
          {authNotice}
        </Alert>
      )}

      {submitError && (
        <Alert
          variant="error"
          title={uiLanguage === "hi" ? "डेमो प्रवेश अनलॉक नहीं हो सका" : "Could not unlock demo access"}
        >
          <div>{submitError.message}</div>
          {submitError.recoveryHint && <div>{submitError.recoveryHint}</div>}
        </Alert>
      )}

      <form className={styles.form} onSubmit={(e) => void handleSubmit(e)} noValidate>
        <div className={styles.tokenRow}>
          <TextField
            label={t("auth.tokenLabel")}
            type={showToken ? "text" : "password"}
            value={token}
            onChange={(e) => {
              setToken(e.target.value);
              if (fieldError) setFieldError(null);
            }}
            autoComplete="current-password"
            placeholder={t("auth.tokenPlaceholder")}
            disabled={submitting}
            error={fieldError ?? undefined}
          />
          <div className={styles.toggleRow}>
            <Button
              type="button"
              variant="quiet"
              aria-pressed={showToken}
              leadingIcon={showToken ? <EyeOff size={16} /> : <Eye size={16} />}
              onClick={() => setShowToken((prev) => !prev)}
            >
              {showToken
                ? uiLanguage === "hi"
                  ? "टोकन छिपाएं"
                  : "Hide token"
                : uiLanguage === "hi"
                  ? "टोकन दिखाएं"
                  : "Show token"}
            </Button>
          </div>
        </div>

        <p className={styles.note}>
          {uiLanguage === "hi"
            ? "AutoCore इस ऑरिजिन पर आपके टोकन के बदले HttpOnly सत्र कुकी जारी करता है और कच्चा टोकन ब्राउज़र स्टोरेज में कभी सहेजता नहीं है।"
            : "AutoCore exchanges your token for an HttpOnly session cookie on this origin and never stores the raw token in browser storage."}
        </p>

        <div className={styles.actions}>
          <Button
            type="submit"
            variant="primary"
            loading={submitting}
            leadingIcon={<Lock size={16} />}
          >
            {submitting ? t("auth.unlocking") : t("auth.unlockButton")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
