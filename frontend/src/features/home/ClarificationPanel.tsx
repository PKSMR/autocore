import { useId, useState } from "react";
import { Alert, Button, TextField } from "../../components/ui";
import type { ClarificationItem } from "../../types/autocore";
import { useHomeText, type ExtraHomeKey } from "./homeLabels";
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

function getFreeTextHintKeys(clr: ClarificationItem): {
  labelKey: ExtraHomeKey;
  placeholderKey: ExtraHomeKey;
} {
  switch (clr.field_name) {
    case "recipient_contact_or_address":
      return {
        labelKey: "extra.hintContactLabel",
        placeholderKey: "extra.hintContactPlaceholder",
      };
    case "reminder_offset_or_time":
      return {
        labelKey: "extra.hintOffsetLabel",
        placeholderKey: "extra.hintOffsetPlaceholder",
      };
    case "start_at_utc":
      return {
        labelKey: "extra.hintStartLabel",
        placeholderKey: "extra.hintStartPlaceholder",
      };
    default:
      return {
        labelKey: "extra.hintDefaultLabel",
        placeholderKey: "extra.hintDefaultPlaceholder",
      };
  }
}

export function ClarificationPanel({
  clarifications,
  isMutating,
  mutatingClarificationId,
  onResolve,
}: ClarificationPanelProps) {
  const { tx } = useHomeText();
  const [draftAnswers, setDraftAnswers] = useState<Record<string, string>>({});
  const headingId = useId();

  if (clarifications.length === 0) return null;

  return (
    <section className={styles.panel} aria-labelledby={headingId}>
      <Alert
        variant="warning"
        role="status"
        title={tx("extra.clarificationHeader", {
          count: clarifications.length,
          plural: clarifications.length === 1 ? "" : "s",
        })}
      >
        {tx("extra.clarificationBlockedNote")}
      </Alert>

      <h3 id={headingId} className="sr-only">
        {tx("extra.clarificationQuestionsAria")}
      </h3>

      {clarifications.map((clr) => {
        const isThisBusy = isMutating && mutatingClarificationId === clr.id;
        const allowFreeText = clr.allowed_format !== "choice";
        const textVal = draftAnswers[clr.id] ?? "";
        const { labelKey, placeholderKey } = getFreeTextHintKeys(clr);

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
                    label={tx(labelKey)}
                    value={textVal}
                    disabled={isMutating}
                    placeholder={tx(placeholderKey)}
                    helpText={!textVal.trim() ? tx("extra.typeToEnableSave") : undefined}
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
                  {tx("extra.saveAnswer")}
                </Button>
              </form>
            )}

            <div className={styles.cancelRow}>
              <span className={styles.cancelHint}>
                {tx("extra.cancelActionHint")}
              </span>
              <Button
                variant="secondary"
                disabled={isMutating}
                onClick={() => onResolve(clr.id, { cancelClarification: true })}
              >
                {tx("extra.cancelThisAction")}
              </Button>
            </div>
          </div>
        );
      })}
    </section>
  );
}
