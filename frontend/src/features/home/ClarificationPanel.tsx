import { useId, useState } from "react";
import { Alert, Button, TextField } from "../../components/ui";
import type { ClarificationItem } from "../../types/autocore";
import styles from "./ClarificationPanel.module.css";

export interface ClarificationPanelProps {
  clarifications: ClarificationItem[];
  isMutating: boolean;
  mutatingClarificationId: string | null;
  onResolve: (
    clarificationId: string,
    options: {
      selectedOptionValue?: string | null;
      freeTextValue?: string | null;
      cancelClarification?: boolean;
    },
  ) => void;
}

function getFreeTextHint(clr: ClarificationItem): { label: string; placeholder: string } {
  switch (clr.field_name) {
    case "recipient_contact_or_address":
      return {
        label: "Enter phone number or email address",
        placeholder: "e.g. +919800000101 or name@example.com",
      };
    case "reminder_offset_or_time":
      return {
        label: "Or enter minutes before or a specific date and time",
        placeholder: "e.g. 20 or tomorrow 9 AM",
      };
    case "start_at_utc":
      return {
        label: "Or enter a clear date and time",
        placeholder: "e.g. tomorrow 11 AM or 2026-11-29 10:30 AM",
      };
    default:
      return {
        label: "Or type your answer",
        placeholder: "Enter your answer...",
      };
  }
}

export function ClarificationPanel({
  clarifications,
  isMutating,
  mutatingClarificationId,
  onResolve,
}: ClarificationPanelProps) {
  const [draftAnswers, setDraftAnswers] = useState<Record<string, string>>({});
  const headingId = useId();

  if (clarifications.length === 0) return null;

  return (
    <section className={styles.panel} aria-labelledby={headingId}>
      <Alert
        variant="warning"
        role="status"
        title={`Answer ${clarifications.length} question${clarifications.length === 1 ? "" : "s"} before approving`}
      >
        Approval and execution are blocked until these details are confirmed.
      </Alert>

      <h3 id={headingId} className="sr-only">
        Clarification questions
      </h3>

      {clarifications.map((clr) => {
        const isThisBusy = isMutating && mutatingClarificationId === clr.id;
        const allowFreeText = clr.allowed_format !== "choice";
        const textVal = draftAnswers[clr.id] ?? "";
        const { label, placeholder } = getFreeTextHint(clr);

        return (
          <div key={clr.id} className={styles.itemCard}>
            <p className={styles.question}>{clr.question}</p>

            {clr.options.length > 0 && (
              <div className={styles.optionsGrid} role="group" aria-label={clr.question}>
                {clr.options.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    disabled={isMutating}
                    className={styles.optionButton}
                    onClick={() =>
                      onResolve(clr.id, { selectedOptionValue: opt.value })
                    }
                  >
                    <span className={styles.optionLabel}>{opt.label}</span>
                    {opt.description && (
                      <span className={styles.optionDesc}>{opt.description}</span>
                    )}
                  </button>
                ))}
              </div>
            )}

            {allowFreeText && (
              <form
                className={styles.freeTextForm}
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!textVal.trim() || isMutating) return;
                  onResolve(clr.id, { freeTextValue: textVal.trim() });
                }}
              >
                <div className={styles.freeTextInputWrap}>
                  <TextField
                    label={label}
                    value={textVal}
                    disabled={isMutating}
                    placeholder={placeholder}
                    helpText={!textVal.trim() ? "Type an answer above to enable Save answer." : undefined}
                    onChange={(e) =>
                      setDraftAnswers((prev) => ({ ...prev, [clr.id]: e.target.value }))
                    }
                  />
                </div>
                <Button
                  type="submit"
                  variant="primary"
                  disabled={isMutating || !textVal.trim()}
                  loading={isThisBusy}
                >
                  Save answer
                </Button>
              </form>
            )}

            <div className={styles.cancelRow}>
              <span className={styles.cancelHint}>
                Do not want this action? Cancel it from the plan.
              </span>
              <Button
                variant="secondary"
                disabled={isMutating}
                onClick={() => onResolve(clr.id, { cancelClarification: true })}
              >
                Cancel this action
              </Button>
            </div>
          </div>
        );
      })}
    </section>
  );
}
