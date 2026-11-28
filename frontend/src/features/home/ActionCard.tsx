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
import type { ActionItem, ActionStatus } from "../../types/autocore";
import { formatLocalDateTime, splitChangedSegment, type ActionChangeItem } from "../../utils/planDiff";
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

function getActionIcon(actionType: ActionItem["action_type"]): ReactNode {
  switch (actionType) {
    case "calendar_create_event":
      return <Calendar size={18} strokeWidth={2} />;
    case "calendar_export_ics":
      return <Download size={18} strokeWidth={2} />;
    case "task_create":
    case "task_complete":
      return <CheckSquare size={18} strokeWidth={2} />;
    case "reminder_create":
      return <Bell size={18} strokeWidth={2} />;
    case "whatsapp_prepare":
      return <MessageSquare size={18} strokeWidth={2} />;
    case "email_draft":
      return <Mail size={18} strokeWidth={2} />;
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
  const details: { label: string; value: string }[] = [];
  let subjectPreview: string | null = null;
  let messagePreview: string | null = null;

  switch (action.action_type) {
    case "calendar_create_event": {
      details.push({ label: "Event", value: action.params.title });
      if (action.params.start_at_utc) {
        details.push({
          label: "When",
          value: `${formatLocalDateTime(action.params.start_at_utc, action.params.timezone ?? timezone)} (${action.params.timezone ?? timezone})`,
        });
      }
      if (action.params.duration_minutes) {
        details.push({ label: "Duration", value: `${action.params.duration_minutes} minutes` });
      }
      if (action.params.location) {
        details.push({ label: "Location", value: action.params.location });
      }
      break;
    }
    case "calendar_export_ics": {
      if (action.params.title) {
        details.push({ label: "Calendar export", value: action.params.title });
      }
      break;
    }
    case "task_create": {
      details.push({ label: "Task", value: action.params.title });
      if (action.params.due_at_utc) {
        details.push({
          label: "Due",
          value: formatLocalDateTime(action.params.due_at_utc, action.params.timezone ?? timezone),
        });
      }
      if (action.params.description) {
        messagePreview = action.params.description;
      }
      break;
    }
    case "task_complete": {
      details.push({
        label: "Task to complete",
        value: action.params.task_title_query || action.params.task_id || "Pending task",
      });
      break;
    }
    case "reminder_create": {
      details.push({ label: "Reminder", value: action.params.title });
      if (action.params.remind_at_utc) {
        details.push({
          label: "Remind at",
          value: `${formatLocalDateTime(action.params.remind_at_utc, action.params.timezone ?? timezone)} (${action.params.timezone ?? timezone})`,
        });
      }
      if (action.params.offset_minutes !== null && action.params.offset_minutes !== undefined) {
        details.push({ label: "Timing", value: `${action.params.offset_minutes} minutes before` });
      }
      break;
    }
    case "whatsapp_prepare": {
      const recipient = action.params.recipient_name || action.params.recipient_query;
      details.push({
        label: "Recipient",
        value: action.params.phone_e164 ? `${recipient} (${action.params.phone_e164})` : recipient,
      });
      messagePreview = action.params.message
        .replace(/\{datetime\}/g, "[date & time — pending clarification]")
        .replace(/\{time\}/g, "[time — pending clarification]");
      break;
    }
    case "email_draft": {
      const recipient = action.params.recipient_name || action.params.recipient_query;
      details.push({
        label: "Recipient",
        value: action.params.recipient_email
          ? `${recipient} (${action.params.recipient_email})`
          : recipient,
      });
      subjectPreview = action.params.subject;
      messagePreview = action.params.body
        .replace(/\{datetime\}/g, "[date & time — pending clarification]")
        .replace(/\{time\}/g, "[time — pending clarification]");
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
                aria-label={`Select ${action.human_title}`}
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
                .replace(/\{datetime\}/g, "[date & time — pending clarification]")
                .replace(/\{time\}/g, "[time — pending clarification]")}
            </p>
          </div>
        </div>

        <StatusLabel variant={getActionStatusVariant(action.status)}>
          {action.status_label}
        </StatusLabel>
      </div>

      {changeInfo && (changeInfo.fieldChanges.length > 0 || changeInfo.approvalInvalidated) && (
        <div
          className={[
            styles.diffBox,
            changeInfo.approvalInvalidated ? styles.diffBoxWarning : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <strong>Updated:</strong>{" "}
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
              Previous approval cleared — please review and approve again.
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
              <strong>Subject:</strong> {subjectPreview}
            </div>
          )}
          {isLengthyMessage ? (
            <>
              <div>{messagePreview!.slice(0, 220)}…</div>
              <details>
                <summary className={styles.expandSummary}>Read full message</summary>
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
          <span>Linked to: {depNames.join(", ")}</span>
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
                Approve
              </Button>
              <Button
                variant="secondary"
                disabled={isMutating}
                onClick={() => onRejectSingle(action.id)}
                leadingIcon={<X size={16} />}
              >
                Reject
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
                Edit
              </Button>
              <Button
                variant="quiet"
                disabled={isMutating}
                onClick={() => onRemove(action)}
                leadingIcon={<Trash2 size={16} />}
              >
                Remove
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
              Retry failed action
            </Button>
          )}
        </div>
      )}
    </Card>
  );
}
