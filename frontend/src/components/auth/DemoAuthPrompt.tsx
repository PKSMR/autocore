import { useState, type FormEvent } from "react";
import { Eye, EyeOff, Lock } from "lucide-react";
import { ApiError } from "../../api/client";
import { useCapabilities } from "../../context/CapabilitiesContext";
import { Alert, Button, Dialog, TextField } from "../ui";
import styles from "./DemoAuthPrompt.module.css";

export function DemoAuthPrompt() {
  const { needsUnlock, authNotice, clearAuthNotice, unlockDemoSession } = useCapabilities();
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
      setFieldError("Enter the demo access token to continue.");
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
              message: "Unable to verify the demo access token.",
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
      title="Demo access required"
    >
      <p className={styles.description}>
        Protected demo mode is active on this AutoCore server. Enter the demo access token to
        unlock voice, planning, calendar, and contact features.
      </p>

      {authNotice && (
        <Alert variant="info" title="Session locked">
          {authNotice}
        </Alert>
      )}

      {submitError && (
        <Alert variant="error" title="Could not unlock demo access">
          <div>{submitError.message}</div>
          {submitError.recoveryHint && <div>{submitError.recoveryHint}</div>}
        </Alert>
      )}

      <form className={styles.form} onSubmit={(e) => void handleSubmit(e)} noValidate>
        <div className={styles.tokenRow}>
          <TextField
            label="Demo access token"
            type={showToken ? "text" : "password"}
            value={token}
            onChange={(e) => {
              setToken(e.target.value);
              if (fieldError) setFieldError(null);
            }}
            autoComplete="current-password"
            placeholder="Enter demo access token"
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
              {showToken ? "Hide token" : "Show token"}
            </Button>
          </div>
        </div>

        <p className={styles.note}>
          AutoCore exchanges your token for an HttpOnly session cookie on this origin and never
          stores the raw token in browser storage.
        </p>

        <div className={styles.actions}>
          <Button
            type="submit"
            variant="primary"
            loading={submitting}
            leadingIcon={<Lock size={16} />}
          >
            Unlock AutoCore
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
