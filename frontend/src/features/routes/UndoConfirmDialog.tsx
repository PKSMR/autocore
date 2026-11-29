import { useEffect, useState } from "react";
import { ApiError, autoCoreApi } from "../../api/client";
import { Alert, Button, Dialog } from "../../components/ui";
import { useAccessibility } from "../../context/AccessibilityContext";
import type { UndoEligibleTargetResponse, UndoExecuteResponse } from "../../types/autocore";

export function pickLocale(uiLanguage: "en" | "hi", enText: string, hiText: string): string {
  return uiLanguage === "hi" ? hiText : enText;
}

export interface UndoConfirmDialogProps {
  target: UndoEligibleTargetResponse | null;
  onClose: () => void;
  onResult: (result: UndoExecuteResponse, target: UndoEligibleTargetResponse) => void;
}

export function UndoConfirmDialog({ target, onClose, onResult }: UndoConfirmDialogProps) {
  const { uiLanguage, t } = useAccessibility();
  const [cancelLinkedReminders, setCancelLinkedReminders] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [inlineNotice, setInlineNotice] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    setCancelLinkedReminders(false);
    setInlineNotice(null);
    setErrorMsg(null);
  }, [target?.action_id]);

  const isCalendarEvent = target?.target_type === "calendar_event";
  const displayTitle = target?.target_title || target?.human_title || "";

  const handleConfirm = async () => {
    if (!target || submitting) return;
    setSubmitting(true);
    setErrorMsg(null);
    setInlineNotice(null);

    try {
      const res = await autoCoreApi.executeUndo({
        action_id: target.action_id,
        ...(typeof target.target_revision === "number"
          ? { expected_target_revision: target.target_revision }
          : {}),
        expected_target_updated_at: target.target_updated_at ?? null,
        cancel_linked_reminders: isCalendarEvent ? cancelLinkedReminders : undefined,
      });

      if (
        res.status === "rejected" &&
        res.reason_code === "LINKED_ACTIVE_REMINDERS" &&
        isCalendarEvent &&
        !cancelLinkedReminders
      ) {
        setInlineNotice(
          res.explanation ||
            pickLocale(
              uiLanguage,
              "This calendar event has linked active reminders. Check the option below to cancel them too.",
              "इस कैलेंडर कार्यक्रम से सक्रिय रिमाइंडर जुड़े हैं। उन्हें भी रद्द करने के लिए नीचे दिया विकल्प चुनें।",
            ),
        );
        return;
      }

      onResult(res, target);
      onClose();
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : err instanceof Error && err.message
            ? err.message
            : t("common.errorGeneric");
      setErrorMsg(message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog
      open={target !== null}
      onClose={() => {
        if (!submitting) onClose();
      }}
      dismissible={!submitting}
      title={t("undo.confirmTitle")}
      footer={
        <>
          <Button variant="secondary" disabled={submitting} onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button
            variant="destructive"
            loading={submitting}
            disabled={submitting}
            onClick={() => void handleConfirm()}
          >
            {t("common.confirm")}
          </Button>
        </>
      }
    >
      <p style={{ margin: 0 }}>{t("undo.confirmBody", { title: displayTitle })}</p>

      {isCalendarEvent && (
        <label
          style={{
            display: "flex",
            alignItems: "center",
            gap: "8px",
            marginTop: "12px",
            minHeight: "44px",
            cursor: "pointer",
          }}
        >
          <input
            type="checkbox"
            checked={cancelLinkedReminders}
            disabled={submitting}
            onChange={(e) => setCancelLinkedReminders(e.target.checked)}
          />
          <span>{t("undo.cancelLinkedReminders")}</span>
        </label>
      )}

      {inlineNotice && (
        <Alert
          variant="warning"
          title={pickLocale(uiLanguage, "Linked reminders found", "जुड़े हुए रिमाइंडर मिले")}
        >
          {inlineNotice}
        </Alert>
      )}

      {errorMsg && (
        <Alert variant="error" title={t("common.errorGeneric")}>
          {errorMsg}
        </Alert>
      )}
    </Dialog>
  );
}
