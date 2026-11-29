import { useEffect, useRef, useState, type MouseEvent } from "react";
import { Copy, Download, ExternalLink, RotateCcw, RotateCw } from "lucide-react";
import {
  ApiError,
  autoCoreApi,
  downloadCalendarIcsFromUrl,
  getCalendarIcsDownloadUrl,
  isSafeExternalActionUrl,
} from "../../api/client";
import { Alert, Button, Card, Dialog, StatusLabel } from "../../components/ui";
import type { UndoResultNotice } from "../../hooks/usePlanWorkflow";
import type {
  ActionItem,
  ExtendedActionItem,
  Plan,
  UndoEligibleTargetResponse,
} from "../../types/autocore";
import { getActionStatusVariant, pickLocalizedExplanation } from "./ActionCard";
import { useHomeText } from "./homeLabels";
import { getPlanStatusVariant } from "./PlanStatusBanner";
import styles from "./ExecutionResults.module.css";

const DEVANAGARI_RE = /[\u0900-\u097F]/;

export interface ExecutionResultsProps {
  plan: Plan;
  isMutating: boolean;
  mutatingActionId: string | null;
  revertedActionIds?: string[];
  undoResultNotice?: UndoResultNotice | null;
  onRetryAction: (actionId: string) => void;
  onUndoAction?: (params: {
    actionId: string;
    expectedTargetRevision?: number | null;
    expectedTargetUpdatedAt?: string | null;
    cancelLinkedReminders?: boolean;
  }) => Promise<unknown>;
}

const OUTCOME_STATUSES = new Set<string>([
  "completed",
  "awaiting_user_action",
  "failed",
  "unknown_outcome",
  "blocked",
  "cancelled",
]);

const LOCAL_REVERSIBLE_TYPES = new Set<string>([
  "calendar_create_event",
  "calendar_reschedule",
  "task_create",
  "task_complete",
  "task_reopen",
  "task_rename",
  "reminder_create",
  "reminder_reschedule",
  "reminder_cancel",
]);

export function ExecutionResults({
  plan,
  isMutating,
  mutatingActionId,
  revertedActionIds = [],
  undoResultNotice = null,
  onRetryAction,
  onUndoAction,
}: ExecutionResultsProps) {
  const { t, tx, uiLanguage } = useHomeText();
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [copyErrorId, setCopyErrorId] = useState<string | null>(null);
  const [copyAnnouncement, setCopyAnnouncement] = useState("");
  const [downloadingIcsId, setDownloadingIcsId] = useState<string | null>(null);
  const [icsError, setIcsError] = useState<{ actionId: string; message: string } | null>(null);
  const [eligibleUndoMap, setEligibleUndoMap] = useState<Map<string, UndoEligibleTargetResponse>>(
    () => new Map(),
  );
  const [undoConfirmAction, setUndoConfirmAction] = useState<ActionItem | null>(null);
  const [cancelLinkedReminders, setCancelLinkedReminders] = useState(false);
  const copyCountRef = useRef(0);

  const resultActions = [...plan.actions]
    .filter((a) => OUTCOME_STATUSES.has(a.status))
    .sort((a, b) => a.execution_order - b.execution_order);

  const completedKey = resultActions
    .filter((a) => a.status === "completed")
    .map((a) => `${a.id}:${a.status}`)
    .join("|");

  useEffect(() => {
    if (!completedKey || !onUndoAction) {
      setEligibleUndoMap(new Map());
      return;
    }
    let cancelled = false;
    const controller = new AbortController();
    void (async () => {
      try {
        const list = await autoCoreApi.getEligibleUndo(50, controller.signal);
        if (cancelled || !Array.isArray(list)) return;
        const map = new Map<string, UndoEligibleTargetResponse>();
        for (const item of list) {
          map.set(item.action_id, item);
        }
        setEligibleUndoMap(map);
      } catch {
        // Ignore gracefully when offline or endpoint unmocked in unit tests
      }
    })();
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [completedKey, onUndoAction, revertedActionIds.length]);

  if (resultActions.length === 0) return null;

  const handleDownloadIcs = async (
    event: MouseEvent<HTMLAnchorElement>,
    actionId: string,
    icsUrl: string,
    fallbackFilename: string,
  ) => {
    event.preventDefault();
    if (downloadingIcsId === actionId) return;
    setDownloadingIcsId(actionId);
    setIcsError((prev) => (prev?.actionId === actionId ? null : prev));
    try {
      const result = await downloadCalendarIcsFromUrl(icsUrl, fallbackFilename);
      setCopyAnnouncement(`Downloaded ${result.filename}.`);
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : tx("extra.icsDownloadFailedDefault");
      setIcsError({ actionId, message });
      setCopyAnnouncement(`Calendar download failed: ${message}`);
    } finally {
      setDownloadingIcsId((prev) => (prev === actionId ? null : prev));
    }
  };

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
      setCopyAnnouncement(tx("extra.copyUnavailableManual"));
    }
  };

  const renderActionResultBody = (action: ActionItem) => {
    const ext = action as ExtendedActionItem;

    if (action.status === "failed") {
      return (
        <>
          <Alert variant="error" title={tx("extra.actionFailedTitle")}>
            {action.error_message || action.result_summary || tx("extra.actionFailedDefault")}
          </Alert>
          <div className={styles.actionsRow}>
            <Button
              variant="primary"
              disabled={isMutating}
              loading={isMutating && mutatingActionId === action.id}
              leadingIcon={<RotateCw size={18} />}
              onClick={() => onRetryAction(action.id)}
            >
              {tx("extra.retryThisAction")}
            </Button>
          </div>
        </>
      );
    }

    if (action.status === "unknown_outcome") {
      return (
        <Alert variant="error" title={tx("extra.unknownOutcomeTitle")}>
          {action.error_message || tx("extra.unknownOutcomeBody")}
        </Alert>
      );
    }

    if (action.status === "blocked") {
      return (
        <Alert variant="warning" title={tx("extra.blockedByDepTitle")}>
          {action.error_message || tx("extra.blockedByDepDefault")}
        </Alert>
      );
    }

    if (action.status === "cancelled") {
      return <p className={styles.truthNote}>{tx("extra.cancelledTruthNote")}</p>;
    }

    // Completed or Awaiting User Action
    switch (ext.action_type) {
      case "calendar_create_event": {
        const eventId = ext.result_payload?.event_id;
        const icsUrl =
          ext.result_payload?.ics_export_url ||
          (eventId ? getCalendarIcsDownloadUrl(eventId) : null);
        const filename = eventId ? `autocore-${eventId}.ics` : "autocore-event.ics";
        return (
          <>
            <p className={styles.truthNote}>{tx("extra.calendarSavedLocal")}</p>
            {isSafeExternalActionUrl(icsUrl) && (
              <div className={styles.actionsRow}>
                <a
                  href={icsUrl}
                  download={filename}
                  aria-busy={downloadingIcsId === action.id || undefined}
                  className={`${styles.externalLink} ${styles.secondaryLink}`}
                  onClick={(e) => void handleDownloadIcs(e, action.id, icsUrl, filename)}
                >
                  <Download size={18} aria-hidden="true" />
                  <span>
                    {downloadingIcsId === action.id
                      ? tx("extra.downloadingIcs")
                      : tx("extra.downloadIcsCalendar")}
                  </span>
                </a>
              </div>
            )}
            {icsError?.actionId === action.id && (
              <Alert variant="error" title={tx("extra.couldNotDownloadIcs")}>
                {icsError.message}
              </Alert>
            )}
          </>
        );
      }

      case "calendar_export_ics": {
        const eventId = ext.result_payload?.event_id;
        const downloadUrl =
          ext.result_payload?.ics_download_url ||
          (eventId ? getCalendarIcsDownloadUrl(eventId) : null);
        const filename = ext.result_payload?.ics_filename || "autocore-event.ics";
        return (
          <>
            <p className={styles.truthNote}>{t("plan.icsReadyNotice")}</p>
            <div className={styles.actionsRow}>
              {isSafeExternalActionUrl(downloadUrl) && (
                <a
                  href={downloadUrl}
                  download={filename}
                  aria-busy={downloadingIcsId === action.id || undefined}
                  className={styles.externalLink}
                  onClick={(e) => void handleDownloadIcs(e, action.id, downloadUrl, filename)}
                >
                  <Download size={18} aria-hidden="true" />
                  <span>
                    {downloadingIcsId === action.id
                      ? tx("extra.downloadingIcs")
                      : tx("extra.downloadIcsFile")}
                  </span>
                </a>
              )}
            </div>
            {icsError?.actionId === action.id && (
              <Alert variant="error" title={tx("extra.couldNotDownloadIcs")}>
                {icsError.message}
              </Alert>
            )}
          </>
        );
      }

      case "reminder_create":
        return <p className={styles.truthNote}>{tx("extra.reminderSavedLocal")}</p>;

      case "whatsapp_prepare": {
        const waUrl = ext.result_payload?.whatsapp_url;
        const message = ext.result_payload?.message ?? ext.params.message;
        return (
          <>
            <div
              className={styles.messageBox}
              lang={DEVANAGARI_RE.test(message) ? "hi" : undefined}
            >
              {message}
            </div>
            <p className={styles.truthNote}>
              {tx("extra.waPreparedPrefix")} <strong>{tx("extra.waPreparedNot")}</strong>{" "}
              {tx("extra.waPreparedSuffix")}
            </p>
            <div className={styles.actionsRow}>
              {isSafeExternalActionUrl(waUrl) && (
                <a
                  href={waUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.externalLink}
                >
                  <span>{tx("extra.openWhatsApp")}</span>
                  <ExternalLink size={18} aria-hidden="true" />
                </a>
              )}
              <Button
                variant="secondary"
                leadingIcon={<Copy size={16} />}
                onClick={() => void handleCopy(action, message)}
              >
                {t("plan.copyMessage")}
              </Button>
              {copiedId === action.id && <span className={styles.copyNotice}>{t("common.copied")}</span>}
              {copyErrorId === action.id && (
                <span className={styles.copyNotice}>{tx("extra.copyUnavailableManual")}</span>
              )}
            </div>
          </>
        );
      }

      case "email_draft": {
        const mailtoUrl = ext.result_payload?.mailto_url;
        const copyRequired = Boolean(ext.result_payload?.copy_required);
        const subject = ext.result_payload?.subject ?? ext.params.subject;
        const body = ext.result_payload?.body ?? ext.params.body;
        const fullCopyText = `Subject: ${subject}\n\n${body}`;

        return (
          <>
            <div
              className={styles.messageBox}
              lang={DEVANAGARI_RE.test(fullCopyText) ? "hi" : undefined}
            >
              <div>
                <strong>{tx("extra.subjectLabel")}:</strong> {subject}
              </div>
              <div>{body}</div>
            </div>
            <p className={styles.truthNote}>
              {tx("extra.emailSavedPrefix")} <strong>{tx("extra.waPreparedNot")}</strong>{" "}
              {copyRequired
                ? tx("extra.emailSavedSuffixLong")
                : tx("extra.emailSavedSuffixShort")}
            </p>
            <div className={styles.actionsRow}>
              {!copyRequired && isSafeExternalActionUrl(mailtoUrl) && (
                <a
                  href={mailtoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.externalLink}
                >
                  <span>{tx("extra.openEmailDraft")}</span>
                  <ExternalLink size={18} aria-hidden="true" />
                </a>
              )}
              <Button
                variant={copyRequired ? "primary" : "secondary"}
                leadingIcon={<Copy size={16} />}
                onClick={() => void handleCopy(action, fullCopyText)}
              >
                {tx("extra.copyEmailText")}
              </Button>
              {copiedId === action.id && <span className={styles.copyNotice}>{t("common.copied")}</span>}
              {copyErrorId === action.id && (
                <span className={styles.copyNotice}>{tx("extra.copyUnavailableManual")}</span>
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
          {tx("extra.resultsHeading")}
        </h2>
        <StatusLabel variant={getPlanStatusVariant(plan.status)}>{plan.status_label}</StatusLabel>
      </div>

      {undoResultNotice && (
        <Alert variant={undoResultNotice.variant}>{undoResultNotice.message}</Alert>
      )}

      <ol className={styles.list}>
        {resultActions.map((action) => {
          const isReverted = revertedActionIds.includes(action.id);
          const eligibleEntry = eligibleUndoMap.get(action.id);
          const canUndo =
            Boolean(onUndoAction) &&
            !isReverted &&
            action.status === "completed" &&
            LOCAL_REVERSIBLE_TYPES.has(action.action_type) &&
            (Boolean(eligibleEntry) || Boolean(action.explanation?.reversible));
          const explanation = pickLocalizedExplanation(action.explanation, uiLanguage);

          return (
            <li key={action.id}>
              <Card variant="strong" className={styles.resultCard}>
                <div className={styles.topRow}>
                  <h3 className={styles.title}>{action.human_title}</h3>
                  <div className={styles.badgesRow}>
                    <StatusLabel variant={getActionStatusVariant(action.status)}>
                      {action.status_label}
                    </StatusLabel>
                    {isReverted && (
                      <StatusLabel variant="neutral">{tx("extra.revertedBadge")}</StatusLabel>
                    )}
                  </div>
                </div>
                {action.result_summary && <p className={styles.summary}>{action.result_summary}</p>}
                {renderActionResultBody(action)}
                {explanation && (
                  <div className={styles.explanationNote}>
                    {explanation.handoff && (
                      <div>
                        <strong>{t("plan.explanationHandoff")}:</strong> {explanation.handoff}
                      </div>
                    )}
                    {explanation.nextStep && (
                      <div>
                        <strong>{t("plan.explanationNextStep")}:</strong> {explanation.nextStep}
                      </div>
                    )}
                  </div>
                )}
                {canUndo && (
                  <div className={styles.actionsRow}>
                    <Button
                      variant="secondary"
                      disabled={isMutating}
                      loading={isMutating && mutatingActionId === action.id}
                      leadingIcon={<RotateCcw size={16} />}
                      onClick={() => {
                        setCancelLinkedReminders(false);
                        setUndoConfirmAction(action);
                      }}
                    >
                      {t("common.undo")}
                    </Button>
                  </div>
                )}
              </Card>
            </li>
          );
        })}
      </ol>

      <Dialog
        open={Boolean(undoConfirmAction)}
        onClose={() => !isMutating && setUndoConfirmAction(null)}
        dismissible={!isMutating}
        title={t("undo.confirmTitle")}
        footer={
          <div className={styles.dialogFooter}>
            <Button
              variant="secondary"
              disabled={isMutating}
              onClick={() => setUndoConfirmAction(null)}
            >
              {t("common.cancel")}
            </Button>
            <Button
              variant="destructive"
              loading={isMutating}
              onClick={async () => {
                if (!undoConfirmAction || !onUndoAction) return;
                const target = eligibleUndoMap.get(undoConfirmAction.id);
                const actionId = undoConfirmAction.id;
                await onUndoAction({
                  actionId,
                  ...(typeof target?.target_revision === "number"
                    ? { expectedTargetRevision: target.target_revision }
                    : {}),
                  expectedTargetUpdatedAt: target?.target_updated_at ?? null,
                  cancelLinkedReminders,
                });
                setUndoConfirmAction(null);
              }}
            >
              {t("undo.button")}
            </Button>
          </div>
        }
      >
        <p>
          {t("undo.confirmBody", {
            title: undoConfirmAction?.human_title ?? "",
          })}
        </p>
        {undoConfirmAction?.action_type === "calendar_create_event" && (
          <label className={styles.undoCheckboxRow}>
            <input
              type="checkbox"
              checked={cancelLinkedReminders}
              onChange={(e) => setCancelLinkedReminders(e.target.checked)}
            />
            <span>{t("undo.cancelLinkedReminders")}</span>
          </label>
        )}
      </Dialog>

      <div className="sr-only" role="status" aria-live="polite">
        {copyAnnouncement}
      </div>
    </section>
  );
}
