import { useRef, useState } from "react";
import { Copy, Download, ExternalLink, RotateCw } from "lucide-react";
import { getCalendarIcsDownloadUrl, isSafeExternalActionUrl } from "../../api/client";
import { Alert, Button, Card, StatusLabel } from "../../components/ui";
import type { ActionItem, Plan } from "../../types/autocore";
import { getActionStatusVariant } from "./ActionCard";
import styles from "./ExecutionResults.module.css";
import { getPlanStatusVariant } from "./PlanStatusBanner";

const DEVANAGARI_RE = /[\u0900-\u097F]/;

export interface ExecutionResultsProps {
  plan: Plan;
  isMutating: boolean;
  mutatingActionId: string | null;
  onRetryAction: (actionId: string) => void;
}

const OUTCOME_STATUSES = new Set<string>([
  "completed",
  "awaiting_user_action",
  "failed",
  "unknown_outcome",
  "blocked",
  "cancelled",
]);

export function ExecutionResults({
  plan,
  isMutating,
  mutatingActionId,
  onRetryAction,
}: ExecutionResultsProps) {
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [copyErrorId, setCopyErrorId] = useState<string | null>(null);
  const [copyAnnouncement, setCopyAnnouncement] = useState("");
  const copyCountRef = useRef(0);

  const resultActions = [...plan.actions]
    .filter((a) => OUTCOME_STATUSES.has(a.status))
    .sort((a, b) => a.execution_order - b.execution_order);

  if (resultActions.length === 0) return null;

  const handleCopy = async (action: ActionItem, text: string) => {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard API unavailable");
      }
      await navigator.clipboard.writeText(text);
      setCopyErrorId(null);
      setCopiedId(action.id);
      copyCountRef.current += 1;
      setCopyAnnouncement(`Copied draft for ${action.human_title} (${copyCountRef.current}).`);
    } catch {
      setCopiedId(null);
      setCopyErrorId(action.id);
      setCopyAnnouncement("Could not copy automatically. Select and copy the text box above.");
    }
  };

  const renderActionResultBody = (action: ActionItem) => {
    if (action.status === "failed") {
      return (
        <>
          <Alert variant="error" title="Action failed">
            {action.error_message || action.result_summary || "This action did not succeed."}
          </Alert>
          <div className={styles.actionsRow}>
            <Button
              variant="primary"
              disabled={isMutating}
              loading={isMutating && mutatingActionId === action.id}
              leadingIcon={<RotateCw size={18} />}
              onClick={() => onRetryAction(action.id)}
            >
              Retry this action
            </Button>
          </div>
        </>
      );
    }

    if (action.status === "unknown_outcome") {
      return (
        <Alert variant="error" title="Outcome uncertain — check before acting again">
          {action.error_message ||
            "This action timed out or was interrupted. Check your local calendar, reminders, or drafts before retrying so nothing happens twice."}
        </Alert>
      );
    }

    if (action.status === "blocked") {
      return (
        <Alert variant="warning" title="Blocked by dependency">
          {action.error_message || "An earlier step did not complete."}
        </Alert>
      );
    }

    if (action.status === "cancelled") {
      return <p className={styles.truthNote}>Cancelled — no changes were made for this step.</p>;
    }

    // Completed or Awaiting User Action
    switch (action.action_type) {
      case "calendar_create_event": {
        const eventId = action.result_payload?.event_id;
        const icsUrl =
          action.result_payload?.ics_export_url ||
          (eventId ? getCalendarIcsDownloadUrl(eventId) : null);
        return (
          <>
            <p className={styles.truthNote}>
              Saved in AutoCore&apos;s local calendar (not synced automatically to Google Calendar
              or an external clinic).
            </p>
            {isSafeExternalActionUrl(icsUrl) && (
              <div className={styles.actionsRow}>
                <a
                  href={icsUrl}
                  download
                  className={`${styles.externalLink} ${styles.secondaryLink}`}
                >
                  <Download size={18} aria-hidden="true" />
                  <span>Download .ics calendar file</span>
                </a>
              </div>
            )}
          </>
        );
      }

      case "calendar_export_ics": {
        const eventId = action.result_payload?.event_id;
        const downloadUrl =
          action.result_payload?.ics_download_url ||
          (eventId ? getCalendarIcsDownloadUrl(eventId) : null);
        return (
          <div className={styles.actionsRow}>
            {isSafeExternalActionUrl(downloadUrl) && (
              <a
                href={downloadUrl}
                download={action.result_payload?.ics_filename || "autocore-event.ics"}
                className={styles.externalLink}
              >
                <Download size={18} aria-hidden="true" />
                <span>Download .ics file</span>
              </a>
            )}
          </div>
        );
      }

      case "reminder_create":
        return (
          <p className={styles.truthNote}>
            Reminder saved locally. Reminders alert you while AutoCore is open; background OS
            notifications when closed are not guaranteed.
          </p>
        );

      case "whatsapp_prepare": {
        const waUrl = action.result_payload?.whatsapp_url;
        const message = action.result_payload?.message ?? action.params.message;
        return (
          <>
            <div
              className={styles.messageBox}
              lang={DEVANAGARI_RE.test(message) ? "hi" : undefined}
            >
              {message}
            </div>
            <p className={styles.truthNote}>
              Prepared only — AutoCore has <strong>not</strong> sent this WhatsApp message. Open
              WhatsApp and tap Send yourself.
            </p>
            <div className={styles.actionsRow}>
              {isSafeExternalActionUrl(waUrl) && (
                <a
                  href={waUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.externalLink}
                >
                  <span>Open WhatsApp</span>
                  <ExternalLink size={18} aria-hidden="true" />
                </a>
              )}
              <Button
                variant="secondary"
                leadingIcon={<Copy size={16} />}
                onClick={() => void handleCopy(action, message)}
              >
                Copy message
              </Button>
              {copiedId === action.id && <span className={styles.copyNotice}>Copied</span>}
              {copyErrorId === action.id && (
                <span className={styles.copyNotice}>
                  Copy unavailable — select the message text above manually.
                </span>
              )}
            </div>
          </>
        );
      }

      case "email_draft": {
        const mailtoUrl = action.result_payload?.mailto_url;
        const copyRequired = Boolean(action.result_payload?.copy_required);
        const subject = action.result_payload?.subject ?? action.params.subject;
        const body = action.result_payload?.body ?? action.params.body;
        const fullCopyText = `Subject: ${subject}\n\n${body}`;

        return (
          <>
            <div
              className={styles.messageBox}
              lang={DEVANAGARI_RE.test(fullCopyText) ? "hi" : undefined}
            >
              <div>
                <strong>Subject:</strong> {subject}
              </div>
              <div>{body}</div>
            </div>
            <p className={styles.truthNote}>
              Saved locally as a draft — AutoCore has <strong>not</strong> sent this email.
              {copyRequired
                ? " This draft is too long for a mailto link; copy the text below into your email app."
                : " Open your email app to review and send."}
            </p>
            <div className={styles.actionsRow}>
              {!copyRequired && isSafeExternalActionUrl(mailtoUrl) && (
                <a
                  href={mailtoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.externalLink}
                >
                  <span>Open email draft</span>
                  <ExternalLink size={18} aria-hidden="true" />
                </a>
              )}
              <Button
                variant={copyRequired ? "primary" : "secondary"}
                leadingIcon={<Copy size={16} />}
                onClick={() => void handleCopy(action, fullCopyText)}
              >
                Copy email text
              </Button>
              {copiedId === action.id && <span className={styles.copyNotice}>Copied</span>}
              {copyErrorId === action.id && (
                <span className={styles.copyNotice}>
                  Copy unavailable — select the email text above manually.
                </span>
              )}
            </div>
          </>
        );
      }

      default:
        return null;
    }
  };

  return (
    <section className={styles.section} aria-labelledby="execution-results-heading">
      <div className={styles.header}>
        <h2 id="execution-results-heading" className={styles.heading}>
          Results
        </h2>
        <StatusLabel variant={getPlanStatusVariant(plan.status)}>{plan.status_label}</StatusLabel>
      </div>

      <ol className={styles.list}>
        {resultActions.map((action) => (
          <li key={action.id}>
            <Card variant="strong" className={styles.resultCard}>
              <div className={styles.topRow}>
                <h3 className={styles.title}>{action.human_title}</h3>
                <StatusLabel variant={getActionStatusVariant(action.status)}>
                  {action.status_label}
                </StatusLabel>
              </div>
              {action.result_summary && <p className={styles.summary}>{action.result_summary}</p>}
              {renderActionResultBody(action)}
            </Card>
          </li>
        ))}
      </ol>

      <div className="sr-only" role="status" aria-live="polite">
        {copyAnnouncement}
      </div>
    </section>
  );
}
