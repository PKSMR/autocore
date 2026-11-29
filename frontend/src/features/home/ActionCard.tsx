import type { ReactNode } from "react";
import {
  Bell,
  Calendar,
  Check,
  CheckSquare,
  Download,
  Link2,
  Mail,
  MessageSquare,
  Pencil,
  RotateCw,
  Trash2,
  X,
} from "lucide-react";
import { Alert, Button, Card, StatusLabel, type StatusVariant } from "../../components/ui";
import { formatDateTime } from "../../i18n";
import type { ActionExplanation, ActionItem, ActionStatus, ExtendedActionItem } from "../../types/autocore";
import { splitChangedSegment, type ActionChangeItem } from "../../utils/planDiff";
import { useHomeText } from "./homeLabels";
import styles from "./ActionCard.module.css";

const DEVANAGARI_RE = /[\u0900-\u097F]/;

export interface ActionCardProps {
  action: ActionItem;
  index: number;
  timezone: string;
  titleById: Map<string, string>;
  changeInfo?: ActionChangeItem;
  hasPendingClarifications: boolean;
  isSelected: boolean;
  isMutating: boolean;
  isTargetMutating: boolean;
  onToggleSelect: (actionId: string) => void;
  onApproveSingle: (actionId: string) => void;
  onRejectSingle: (actionId: string) => void;
  onEdit: (action: ActionItem) => void;
  onRemove: (action: ActionItem) => void;
  onRetry: (actionId: string) => void;
}

function getActionIcon(actionType: string): ReactNode {
  switch (actionType) {
    case "calendar_create_event":
    case "calendar_reschedule":
      return <Calendar size={18} strokeWidth={2} />;
    case "calendar_export_ics":
      return <Download size={18} strokeWidth={2} />;
    case "task_create":
    case "task_complete":
    case "task_reopen":
    case "task_rename":
      return <CheckSquare size={18} strokeWidth={2} />;
    case "reminder_create":
    case "reminder_reschedule":
    case "reminder_cancel":
      return <Bell size={18} strokeWidth={2} />;
    case "whatsapp_prepare":
      return <MessageSquare size={18} strokeWidth={2} />;
    case "email_draft":
      return <Mail size={18} strokeWidth={2} />;
    default:
      return <CheckSquare size={18} strokeWidth={2} />;
  }
}

export function getActionStatusVariant(status: ActionStatus | string): StatusVariant {
  switch (status) {
    case "completed":
    case "approved":
    case "ready":
      return "success";
    case "needs_clarification":
    case "awaiting_user_action":
      return "warning";
    case "failed":
    case "unknown_outcome":
    case "blocked":
      return "error";
    case "awaiting_approval":
      return "accent";
    default:
      return "neutral";
  }
}

const NON_EDITABLE_STATUSES = new Set<string>([
  "completed",
  "awaiting_user_action",
  "cancelled",
  "executing",
  "unknown_outcome",
]);

export function pickLocalizedExplanation(
  explanation: ActionExplanation | null | undefined,
  uiLanguage: "en" | "hi",
) {
  if (!explanation) return null;
  const pick = (base?: string, enVal?: string, hiVal?: string) =>
    uiLanguage === "hi" ? hiVal || base || enVal || "" : enVal || base || hiVal || "";

  return {
    understood: pick(
      explanation.understood_summary,
      explanation.understood_summary_en,
      explanation.understood_summary_hi,
    ),
    dependencies: pick(
      explanation.dependencies_summary,
      explanation.dependencies_summary_en,
      explanation.dependencies_summary_hi,
    ),
    handoff: pick(
      explanation.handoff_notice,
      explanation.handoff_notice_en,
      explanation.handoff_notice_hi,
    ),
    nextStep: pick(
      explanation.next_step,
      explanation.next_step_en,
      explanation.next_step_hi,
    ),
    reversible: Boolean(explanation.reversible),
  };
}

export function ActionCard({
  action,
  index,
  timezone,
  titleById,
  changeInfo,
  hasPendingClarifications,
  isSelected,
  isMutating,
  isTargetMutating,
  onToggleSelect,
  onApproveSingle,
  onRejectSingle,
  onEdit,
  onRemove,
  onRetry,
}: ActionCardProps) {
  const { t, tx, uiLanguage } = useHomeText();

  const details: { label: string; value: string }[] = [];
  let subjectPreview: string | null = null;
  let messagePreview: string | null = null;

  const datetimePlaceholder = tx("extra.pendingDatetimeToken");
  const timePlaceholder = tx("extra.pendingTimeToken");

  const extAction = action as ExtendedActionItem;

  switch (extAction.action_type) {
    case "calendar_create_event": {
      details.push({ label: tx("extra.fieldEvent"), value: extAction.params.title });
      if (extAction.params.start_at_utc) {
        const tz = extAction.params.timezone ?? timezone;
        details.push({
          label: tx("extra.fieldWhen"),
          value: `${formatDateTime(extAction.params.start_at_utc, uiLanguage, tz)} (${tz})`,
        });
      }
      if (extAction.params.duration_minutes) {
        details.push({
          label: tx("extra.fieldDuration"),
          value: tx("extra.minutesUnit", { minutes: extAction.params.duration_minutes }),
        });
      }
      if (extAction.params.location) {
        details.push({ label: tx("extra.fieldLocation"), value: extAction.params.location });
      }
      break;
    }
    case "calendar_reschedule": {
      details.push({
        label: tx("extra.fieldEvent"),
        value: extAction.params.event_title_query || extAction.params.event_id || extAction.human_title,
      });
      if (extAction.params.new_start_at_utc) {
        const tz = extAction.params.timezone ?? timezone;
        details.push({
          label: tx("extra.fieldWhen"),
          value: `${formatDateTime(extAction.params.new_start_at_utc, uiLanguage, tz)} (${tz})`,
        });
      }
      break;
    }
    case "calendar_export_ics": {
      if (extAction.params.title) {
        details.push({ label: tx("extra.fieldCalendarExport"), value: extAction.params.title });
      }
      break;
    }
    case "task_create": {
      details.push({ label: tx("extra.fieldTask"), value: extAction.params.title });
      if (extAction.params.due_at_utc) {
        details.push({
          label: tx("extra.fieldDue"),
          value: formatDateTime(
            extAction.params.due_at_utc,
            uiLanguage,
            extAction.params.timezone ?? timezone,
          ),
        });
      }
      if (extAction.params.description) {
        messagePreview = extAction.params.description;
      }
      break;
    }
    case "task_complete": {
      details.push({
        label: tx("extra.fieldTaskToComplete"),
        value:
          extAction.params.task_title_query ||
          extAction.params.task_id ||
          tx("extra.pendingTaskFallback"),
      });
      break;
    }
    case "task_reopen": {
      details.push({
        label: tx("extra.fieldTaskToUpdate"),
        value:
          extAction.params.task_title_query ||
          extAction.params.task_id ||
          tx("extra.pendingTaskFallback"),
      });
      break;
    }
    case "task_rename": {
      details.push({
        label: tx("extra.fieldTaskToUpdate"),
        value:
          extAction.params.task_title_query ||
          extAction.params.task_id ||
          tx("extra.pendingTaskFallback"),
      });
      details.push({
        label: tx("extra.fieldNewTitle"),
        value: extAction.params.new_title,
      });
      break;
    }
    case "reminder_create": {
      details.push({ label: tx("extra.fieldReminder"), value: extAction.params.title });
      if (extAction.params.remind_at_utc) {
        const tz = extAction.params.timezone ?? timezone;
        details.push({
          label: tx("extra.fieldRemindAt"),
          value: `${formatDateTime(extAction.params.remind_at_utc, uiLanguage, tz)} (${tz})`,
        });
      }
      if (extAction.params.offset_minutes !== null && extAction.params.offset_minutes !== undefined) {
        details.push({
          label: tx("extra.fieldTiming"),
          value: tx("extra.minutesBeforeUnit", { minutes: extAction.params.offset_minutes }),
        });
      }
      break;
    }
    case "reminder_reschedule": {
      details.push({
        label: tx("extra.fieldReminder"),
        value:
          extAction.params.reminder_title_query ||
          extAction.params.reminder_id ||
          extAction.human_title,
      });
      if (extAction.params.new_remind_at_utc) {
        const tz = extAction.params.timezone ?? timezone;
        details.push({
          label: tx("extra.fieldRemindAt"),
          value: `${formatDateTime(extAction.params.new_remind_at_utc, uiLanguage, tz)} (${tz})`,
        });
      }
      break;
    }
    case "reminder_cancel": {
      details.push({
        label: tx("extra.fieldReminder"),
        value:
          extAction.params.reminder_title_query ||
          extAction.params.reminder_id ||
          extAction.human_title,
      });
      break;
    }
    case "whatsapp_prepare": {
      const recipient = extAction.params.recipient_name || extAction.params.recipient_query;
      details.push({
        label: tx("extra.fieldRecipient"),
        value: extAction.params.phone_e164
          ? `${recipient} (${extAction.params.phone_e164})`
          : recipient,
      });
      messagePreview = extAction.params.message
        .replace(/\{datetime\}/g, datetimePlaceholder)
        .replace(/\{time\}/g, timePlaceholder);
      break;
    }
    case "email_draft": {
      const recipient = extAction.params.recipient_name || extAction.params.recipient_query;
      details.push({
        label: tx("extra.fieldRecipient"),
        value: extAction.params.recipient_email
          ? `${recipient} (${extAction.params.recipient_email})`
          : recipient,
      });
      subjectPreview = extAction.params.subject;
      messagePreview = extAction.params.body
        .replace(/\{datetime\}/g, datetimePlaceholder)
        .replace(/\{time\}/g, timePlaceholder);
      break;
    }
  }

  const depNames = action.depends_on
    .map((depId) => titleById.get(depId))
    .filter((name): name is string => Boolean(name));

  const isSelectable =
    action.status === "awaiting_approval" ||
    action.status === "ready" ||
    action.status === "approved";
  const isEditable = !NON_EDITABLE_STATUSES.has(action.status);
  const canApproveOrReject = action.status === "awaiting_approval" && !hasPendingClarifications;
  const canRetry = action.status === "failed";
  const isLengthyMessage = Boolean(messagePreview && messagePreview.length > 220);

  const conflictEvents = Array.isArray(action.conflicts) ? action.conflicts : [];
  const hasConflict = Boolean(action.conflict_warning || conflictEvents.length > 0);
  const explanation = pickLocalizedExplanation(action.explanation, uiLanguage);

  return (
    <Card
      variant={action.status === "cancelled" ? "quiet" : "strong"}
      className={[styles.card, action.status === "cancelled" ? styles.cancelledCard : ""]
        .filter(Boolean)
        .join(" ")}
    >
      <div className={styles.topRow}>
        <div className={styles.leftHeader}>
          {isSelectable && (
            <label className={styles.selectLabel}>
              <input
                type="checkbox"
                className={styles.checkbox}
                checked={isSelected}
                disabled={isMutating}
                aria-label={tx("extra.selectActionAria", { title: action.human_title })}
                onChange={() => onToggleSelect(action.id)}
              />
            </label>
          )}
          <span className={styles.stepNum}>{String(index + 1).padStart(2, "0")}</span>
          <span className={styles.iconBox} aria-hidden="true">
            {getActionIcon(action.action_type)}
          </span>
          <div className={styles.titleBlock}>
            <h3
              className={styles.title}
              lang={DEVANAGARI_RE.test(action.human_title) ? "hi" : undefined}
            >
              {action.human_title}
            </h3>
            <p
              className={styles.description}
              lang={DEVANAGARI_RE.test(action.human_description) ? "hi" : undefined}
            >
              {action.human_description
                .replace(/\{datetime\}/g, datetimePlaceholder)
                .replace(/\{time\}/g, timePlaceholder)}
            </p>
          </div>
        </div>

        <StatusLabel variant={getActionStatusVariant(action.status)}>
          {action.status_label}
        </StatusLabel>
      </div>

      {hasConflict && (
        <Alert variant="warning" title={t("plan.conflictTitle")}>
          <div>{action.conflict_warning || t("plan.conflictDetail")}</div>
          {conflictEvents.length > 0 && (
            <ul className={styles.conflictList}>
              {conflictEvents.map((ev, idx) => {
                const evTitle = typeof ev.title === "string" ? ev.title : "Event";
                const evStart = typeof ev.start_at_utc === "string" ? ev.start_at_utc : null;
                const evTz = typeof ev.timezone === "string" ? ev.timezone : timezone;
                return (
                  <li key={typeof ev.event_id === "string" ? ev.event_id : String(idx)}>
                    {evTitle}
                    {evStart ? ` — ${formatDateTime(evStart, uiLanguage, evTz)}` : ""}
                  </li>
                );
              })}
            </ul>
          )}
        </Alert>
      )}

      {changeInfo && (changeInfo.fieldChanges.length > 0 || changeInfo.approvalInvalidated) && (
        <div
          className={[
            styles.diffBox,
            changeInfo.approvalInvalidated ? styles.diffBoxWarning : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <strong>{tx("extra.updatedPrefix")}</strong>{" "}
          {changeInfo.fieldChanges.map((fc, i) => {
            const seg = splitChangedSegment(fc.before, fc.after);
            return (
              <span key={fc.field}>
                {i > 0 ? "; " : ""}
                {fc.label}: {seg.prefix}
                {seg.removed && <span className={styles.diffBefore}>{seg.removed}</span>}
                {seg.removed && seg.added ? " → " : ""}
                {seg.added && <span className={styles.diffAfter}>{seg.added}</span>}
                {seg.suffix}
              </span>
            );
          })}
          {changeInfo.approvalInvalidated && (
            <div className={styles.diffReapproveLine}>
              {tx("extra.previousApprovalCleared")}
            </div>
          )}
        </div>
      )}

      {details.length > 0 && (
        <div className={styles.detailGrid}>
          {details.map((item) => (
            <div key={`${item.label}-${item.value}`} className={styles.detailItem}>
              <span className={styles.detailLabel}>{item.label}</span>
              <span
                className={styles.detailValue}
                lang={DEVANAGARI_RE.test(item.value) ? "hi" : undefined}
              >
                {item.value}
              </span>
            </div>
          ))}
        </div>
      )}

      {(subjectPreview || messagePreview) && (
        <div
          className={styles.messageBox}
          lang={
            DEVANAGARI_RE.test(`${subjectPreview ?? ""} ${messagePreview ?? ""}`) ? "hi" : undefined
          }
        >
          {subjectPreview && (
            <div>
              <strong>{tx("extra.subjectLabel")}:</strong> {subjectPreview}
            </div>
          )}
          {isLengthyMessage ? (
            <>
              <div>{messagePreview!.slice(0, 220)}…</div>
              <details>
                <summary className={styles.expandSummary}>{tx("extra.readFullMessage")}</summary>
                <div>{messagePreview}</div>
              </details>
            </>
          ) : (
            messagePreview
          )}
        </div>
      )}

      {depNames.length > 0 && (
        <div className={styles.dependencyNote}>
          <Link2 size={14} aria-hidden="true" />
          <span>{tx("extra.linkedTo", { names: depNames.join(", ") })}</span>
        </div>
      )}

      {explanation && (
        <div className={styles.explanationBox}>
          <div className={styles.explanationTitle}>{t("plan.explanationTitle")}</div>
          <dl className={styles.explanationList}>
            {explanation.understood && (
              <div className={styles.explanationRow}>
                <dt className={styles.explanationTerm}>{t("plan.explanationUnderstood")}:</dt>
                <dd className={styles.explanationDesc}>{explanation.understood}</dd>
              </div>
            )}
            {explanation.dependencies && (
              <div className={styles.explanationRow}>
                <dt className={styles.explanationTerm}>{t("plan.explanationDependencies")}:</dt>
                <dd className={styles.explanationDesc}>{explanation.dependencies}</dd>
              </div>
            )}
            {explanation.handoff && (
              <div className={styles.explanationRow}>
                <dt className={styles.explanationTerm}>{t("plan.explanationHandoff")}:</dt>
                <dd className={styles.explanationDesc}>{explanation.handoff}</dd>
              </div>
            )}
            {explanation.nextStep && (
              <div className={styles.explanationRow}>
                <dt className={styles.explanationTerm}>{t("plan.explanationNextStep")}:</dt>
                <dd className={styles.explanationDesc}>{explanation.nextStep}</dd>
              </div>
            )}
          </dl>
          <div>
            <StatusLabel variant={explanation.reversible ? "success" : "neutral"}>
              {explanation.reversible
                ? t("plan.explanationReversible")
                : t("plan.explanationNonReversible")}
            </StatusLabel>
          </div>
        </div>
      )}

      {(action.status === "failed" ||
        action.status === "blocked" ||
        action.status === "unknown_outcome") &&
        action.error_message && (
          <Alert variant="error" title={action.status_label}>
            {action.error_message}
          </Alert>
        )}

      {(isEditable || canApproveOrReject || canRetry) && (
        <div className={styles.actionsBar}>
          {canApproveOrReject && (
            <>
              <Button
                variant="primary"
                disabled={isMutating}
                loading={isTargetMutating}
                onClick={() => onApproveSingle(action.id)}
                leadingIcon={<Check size={16} />}
              >
                {tx("extra.approveBtn")}
              </Button>
              <Button
                variant="secondary"
                disabled={isMutating}
                onClick={() => onRejectSingle(action.id)}
                leadingIcon={<X size={16} />}
              >
                {t("plan.rejectAction")}
              </Button>
            </>
          )}

          {isEditable && (
            <>
              <Button
                variant="secondary"
                disabled={isMutating}
                onClick={() => onEdit(action)}
                leadingIcon={<Pencil size={16} />}
              >
                {t("common.edit")}
              </Button>
              <Button
                variant="quiet"
                disabled={isMutating}
                onClick={() => onRemove(action)}
                leadingIcon={<Trash2 size={16} />}
              >
                {tx("extra.removeBtn")}
              </Button>
            </>
          )}

          {canRetry && (
            <Button
              variant="primary"
              disabled={isMutating}
              loading={isTargetMutating}
              onClick={() => onRetry(action.id)}
              leadingIcon={<RotateCw size={16} />}
            >
              {t("plan.retryAction")}
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}
