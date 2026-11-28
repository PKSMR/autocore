import { useCallback, useEffect, useRef, useState, type MouseEvent } from "react";
import {
  Copy,
  Download,
  ExternalLink,
  History,
  Mail,
  MessageSquare,
  RefreshCw,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  autoCoreApi,
  downloadCalendarIcsFromUrl,
  getCalendarIcsDownloadUrl,
  isSafeExternalActionUrl,
} from "../../api/client";
import {
  Alert,
  Button,
  Card,
  Dialog,
  EmptyState,
  LoadingState,
  StatusLabel,
  type StatusVariant,
} from "../../components/ui";
import { useAccessibility } from "../../context/AccessibilityContext";
import type { ActionItem, CommunicationDraft, Plan } from "../../types/autocore";
import { formatLocalDateTime } from "../../utils/planDiff";
import styles from "./HistoryView.module.css";
import routeStyles from "./RoutePage.module.css";

const HISTORY_PAGE_SIZE = 10;

function toApiError(err: unknown, fallbackMessage: string): ApiError {
  if (err instanceof ApiError) return err;
  return new ApiError({
    status: 0,
    code: "NETWORK_ERROR",
    message: fallbackMessage,
    recoverable: true,
  });
}

function getPlanStatusVariant(status: string): StatusVariant {
  switch (status) {
    case "completed":
    case "ready":
      return "success";
    case "needs_clarification":
    case "awaiting_user_action":
    case "partially_completed":
      return "warning";
    case "failed":
      return "error";
    case "awaiting_approval":
      return "accent";
    default:
      return "neutral";
  }
}

function getActionStatusVariant(status: string): StatusVariant {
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

function getDraftChannelLabel(channel: string): string {
  if (channel === "whatsapp") return "WhatsApp";
  if (channel === "email") return "Email";
  return channel;
}

interface CopyFeedbackState {
  copiedKey: string | null;
  copyErrorKey: string | null;
  onCopy: (key: string, text: string) => void;
}

function HistoryActionDetailItem({
  action,
  planTimezone,
  userTimezone,
  copyState,
}: {
  action: ActionItem;
  planTimezone: string;
  userTimezone: string;
  copyState: CopyFeedbackState;
}) {
  const effectiveTimezone = userTimezone || planTimezone;
  const { copiedKey, copyErrorKey, onCopy } = copyState;
  const [downloadingIcs, setDownloadingIcs] = useState(false);
  const [icsError, setIcsError] = useState<string | null>(null);

  const handleDownloadIcs = async (
    event: MouseEvent<HTMLAnchorElement>,
    icsUrl: string,
    fallbackFilename: string,
  ) => {
    event.preventDefault();
    if (downloadingIcs) return;
    setDownloadingIcs(true);
    setIcsError(null);
    try {
      await downloadCalendarIcsFromUrl(icsUrl, fallbackFilename);
    } catch (err) {
      const apiErr = toApiError(err, "Unable to download the .ics calendar file.");
      setIcsError(apiErr.message);
    } finally {
      setDownloadingIcs(false);
    }
  };

  const renderOutcomeDetails = () => {
    if (action.status === "failed") {
      return (
        <Alert variant="error" title="Action failed">
          {action.error_message || action.result_summary || "This action did not succeed."}
        </Alert>
      );
    }

    if (action.status === "unknown_outcome") {
      return (
        <Alert variant="error" title="Outcome uncertain — check before acting again">
          {action.error_message ||
            "This action timed out or was interrupted. Check your local calendar, reminders, or drafts."}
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

    switch (action.action_type) {
      case "calendar_create_event": {
        const eventId = action.result_payload?.event_id;
        const icsUrl =
          action.result_payload?.ics_export_url ||
          (eventId ? getCalendarIcsDownloadUrl(eventId) : null);
        const filename = eventId ? `autocore-${eventId}.ics` : "autocore-event.ics";
        const startAt = action.result_payload?.start_at_utc ?? action.params.start_at_utc;
        return (
          <>
            {startAt && (
              <p className={styles.truthNote}>
                Scheduled time: {formatLocalDateTime(startAt, effectiveTimezone)}
              </p>
            )}
            <p className={styles.truthNote}>
              Saved in AutoCore&apos;s local calendar (not automatically synced to external
              calendars).
            </p>
            {isSafeExternalActionUrl(icsUrl) && (
              <div className={styles.actionsRow}>
                <a
                  href={icsUrl}
                  download={filename}
                  aria-busy={downloadingIcs || undefined}
                  className={`${styles.externalLink} ${styles.secondaryLink}`}
                  onClick={(e) => void handleDownloadIcs(e, icsUrl, filename)}
                >
                  <Download size={18} aria-hidden="true" />
                  <span>
                    {downloadingIcs ? "Downloading .ics…" : "Download .ics calendar file"}
                  </span>
                </a>
              </div>
            )}
            {icsError && (
              <Alert variant="error" title="Could not download .ics file">
                {icsError}
              </Alert>
            )}
          </>
        );
      }

      case "calendar_export_ics": {
        const eventId = action.result_payload?.event_id ?? action.params.event_id;
        const downloadUrl =
          action.result_payload?.ics_download_url ||
          (eventId ? getCalendarIcsDownloadUrl(eventId) : null);
        const filename = action.result_payload?.ics_filename || "autocore-event.ics";
        return isSafeExternalActionUrl(downloadUrl) ? (
          <>
            <div className={styles.actionsRow}>
              <a
                href={downloadUrl}
                download={filename}
                aria-busy={downloadingIcs || undefined}
                className={`${styles.externalLink} ${styles.secondaryLink}`}
                onClick={(e) => void handleDownloadIcs(e, downloadUrl, filename)}
              >
                <Download size={18} aria-hidden="true" />
                <span>{downloadingIcs ? "Downloading .ics…" : "Download .ics file"}</span>
              </a>
            </div>
            {icsError && (
              <Alert variant="error" title="Could not download .ics file">
                {icsError}
              </Alert>
            )}
          </>
        ) : null;
      }

      case "reminder_create": {
        const remindAt = action.params.remind_at_utc;
        return (
          <>
            {remindAt && (
              <p className={styles.truthNote}>
                Reminder time: {formatLocalDateTime(remindAt, effectiveTimezone)}
              </p>
            )}
            <p className={styles.truthNote}>
              Reminder saved locally. Alerts appear while AutoCore is open.
            </p>
          </>
        );
      }

      case "whatsapp_prepare": {
        const waUrl = action.result_payload?.whatsapp_url;
        const message = action.result_payload?.message ?? action.params.message;
        const recipient =
          action.result_payload?.recipient_name ||
          action.params.recipient_name ||
          action.params.recipient_query;
        const copyKey = `action-${action.id}`;

        return (
          <>
            {recipient && <p className={styles.recipientLine}>Recipient: {recipient}</p>}
            <div className={styles.messageBox}>{message}</div>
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
                onClick={() => onCopy(copyKey, message)}
              >
                Copy message
              </Button>
              {copiedKey === copyKey && <span className={styles.copyNotice}>Copied</span>}
              {copyErrorKey === copyKey && (
                <span className={styles.copyFallbackNotice}>
                  Copy manually from the message box above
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
        const recipient =
          action.result_payload?.recipient_name ||
          action.params.recipient_name ||
          action.params.recipient_query;
        const fullText = subject ? `Subject: ${subject}\n\n${body}` : body;
        const copyKey = `action-${action.id}`;

        return (
          <>
            {recipient && <p className={styles.recipientLine}>Recipient: {recipient}</p>}
            <div className={styles.messageBox}>
              {subject && (
                <div className={styles.subjectLine}>
                  <strong>Subject:</strong> {subject}
                </div>
              )}
              <div>{body}</div>
            </div>
            <p className={styles.truthNote}>
              Saved locally as a draft — AutoCore has <strong>not</strong> sent this email.
              {copyRequired
                ? " This draft is too long for a mailto link; copy the text above into your email app."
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
                onClick={() => onCopy(copyKey, fullText)}
              >
                Copy email text
              </Button>
              {copiedKey === copyKey && <span className={styles.copyNotice}>Copied</span>}
              {copyErrorKey === copyKey && (
                <span className={styles.copyFallbackNotice}>
                  Copy manually from the draft box above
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
    <li>
      <Card variant="default" compact className={styles.actionCard}>
        <div className={styles.actionHeader}>
          <h3 className={styles.actionTitle}>{action.human_title}</h3>
          <StatusLabel variant={getActionStatusVariant(action.status)}>
            {action.status_label}
          </StatusLabel>
        </div>
        {action.human_description && (
          <p className={styles.actionDescription}>{action.human_description}</p>
        )}
        {action.result_summary && (
          <p className={styles.actionResultSummary}>{action.result_summary}</p>
        )}
        {renderOutcomeDetails()}
      </Card>
    </li>
  );
}

function HistoryPlanCard({
  plan,
  timezone,
  onInspect,
}: {
  plan: Plan;
  timezone: string;
  onInspect: (plan: Plan) => void;
}) {
  const activeCount = plan.actions.filter((a) => a.status !== "cancelled").length;

  return (
    <li>
      <Card variant="strong" className={styles.card}>
        <div className={styles.cardTopRow}>
          <div className={styles.cardTitleGroup}>
            <h3 className={styles.cardTitle}>{plan.summary}</h3>
          </div>
          <StatusLabel variant={getPlanStatusVariant(plan.status)}>
            {plan.status_label}
          </StatusLabel>
        </div>

        <div className={styles.transcriptBox}>
          <span className={styles.transcriptLabel}>Instruction</span>
          <span>{plan.source_transcript}</span>
        </div>

        <dl className={styles.metaGrid}>
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>Created:</dt>
            <dd className={styles.metaValue}>
              {formatLocalDateTime(plan.created_at, timezone)}
            </dd>
          </div>
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>Updated:</dt>
            <dd className={styles.metaValue}>
              {formatLocalDateTime(plan.updated_at, timezone)}
            </dd>
          </div>
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>Actions:</dt>
            <dd className={styles.metaValue}>
              {activeCount} active action{activeCount === 1 ? "" : "s"}
            </dd>
          </div>
        </dl>

        <div className={styles.cardFooter}>
          <span className="text-meta">
            v{plan.current_version} ·{" "}
            {plan.interpretation_mode === "local_llm" ? "Local AI" : "Built-in rules"}
          </span>
          <Button variant="secondary" onClick={() => onInspect(plan)}>
            Inspect details
          </Button>
        </div>
      </Card>
    </li>
  );
}

function DraftCard({
  draft,
  timezone,
  copyState,
}: {
  draft: CommunicationDraft;
  timezone: string;
  copyState: CopyFeedbackState;
}) {
  const channelLabel = getDraftChannelLabel(draft.channel);
  const isWhatsApp = draft.channel === "whatsapp";
  const hasSafeLink = isSafeExternalActionUrl(draft.action_url);
  const copyKey = `draft-${draft.id}`;
  const fullCopyText = draft.subject ? `Subject: ${draft.subject}\n\n${draft.body}` : draft.body;
  const { copiedKey, copyErrorKey, onCopy } = copyState;

  return (
    <li>
      <Card variant="default" className={styles.card}>
        <div className={styles.cardTopRow}>
          <div className={styles.cardTitleGroup}>
            <div className={styles.toolbar}>
              <span className={styles.channelTag}>
                {isWhatsApp ? (
                  <MessageSquare size={14} aria-hidden="true" />
                ) : (
                  <Mail size={14} aria-hidden="true" />
                )}
                <span>{channelLabel}</span>
              </span>
              <h3 className={styles.cardTitle}>{draft.recipient_name}</h3>
            </div>
            <p className={styles.recipientLine}>{draft.recipient_address}</p>
          </div>
          <StatusLabel variant="warning">Prepared — awaiting your action</StatusLabel>
        </div>

        <div className={styles.messageBox}>
          {draft.subject && (
            <div className={styles.subjectLine}>
              <strong>Subject:</strong> {draft.subject}
            </div>
          )}
          <div>{draft.body}</div>
        </div>

        <dl className={styles.metaGrid}>
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>Prepared:</dt>
            <dd className={styles.metaValue}>
              {formatLocalDateTime(draft.created_at, timezone)}
            </dd>
          </div>
        </dl>

        <p className={styles.truthNote}>
          Prepared only — AutoCore has <strong>not</strong> sent this {channelLabel} message.
          {hasSafeLink
            ? " Review and send it yourself using the button below."
            : " Copy the text below and paste it into your app to send."}
        </p>

        <div className={styles.actionsRow}>
          {hasSafeLink && draft.action_url && (
            <a
              href={draft.action_url}
              target="_blank"
              rel="noopener noreferrer"
              className={styles.externalLink}
            >
              <span>{isWhatsApp ? "Open WhatsApp" : "Open email draft"}</span>
              <ExternalLink size={18} aria-hidden="true" />
            </a>
          )}
          <Button
            variant={hasSafeLink ? "secondary" : "primary"}
            leadingIcon={<Copy size={16} />}
            onClick={() => onCopy(copyKey, fullCopyText)}
          >
            Copy text
          </Button>
          {copiedKey === copyKey && <span className={styles.copyNotice}>Copied</span>}
          {copyErrorKey === copyKey && (
            <span className={styles.copyFallbackNotice}>
              Could not copy automatically — select and copy the text above
            </span>
          )}
        </div>
      </Card>
    </li>
  );
}

export function HistoryView({
  onBackHome,
  hasActivePlan = false,
  onHistoryCleared,
}: {
  onBackHome: () => void;
  hasActivePlan?: boolean;
  onHistoryCleared?: () => void;
}) {
  const { timezone } = useAccessibility();

  const [plans, setPlans] = useState<Plan[]>([]);
  const [plansLoading, setPlansLoading] = useState<boolean>(true);
  const [plansRefreshing, setPlansRefreshing] = useState<boolean>(false);
  const [loadingMore, setLoadingMore] = useState<boolean>(false);
  const [hasMore, setHasMore] = useState<boolean>(false);
  const [plansError, setPlansError] = useState<ApiError | null>(null);
  const [loadMoreError, setLoadMoreError] = useState<ApiError | null>(null);

  const [drafts, setDrafts] = useState<CommunicationDraft[]>([]);
  const [draftsLoading, setDraftsLoading] = useState<boolean>(true);
  const [draftsError, setDraftsError] = useState<ApiError | null>(null);

  const [selectedPlanSummary, setSelectedPlanSummary] = useState<Plan | null>(null);
  const [inspectedPlan, setInspectedPlan] = useState<Plan | null>(null);
  const [inspectLoading, setInspectLoading] = useState<boolean>(false);
  const [inspectError, setInspectError] = useState<ApiError | null>(null);

  const [clearDialogOpen, setClearDialogOpen] = useState<boolean>(false);
  const [isClearing, setIsClearing] = useState<boolean>(false);
  const [clearError, setClearError] = useState<ApiError | null>(null);
  const [clearNotice, setClearNotice] = useState<string | null>(null);

  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [copyErrorKey, setCopyErrorKey] = useState<string | null>(null);
  const [copyAnnouncement, setCopyAnnouncement] = useState<string>("");

  const historyControllerRef = useRef<AbortController | null>(null);
  const loadMoreControllerRef = useRef<AbortController | null>(null);
  const draftsControllerRef = useRef<AbortController | null>(null);
  const inspectControllerRef = useRef<AbortController | null>(null);

  const fetchInitialHistory = useCallback(async (isRefresh = false) => {
    historyControllerRef.current?.abort();
    loadMoreControllerRef.current?.abort();
    const controller = new AbortController();
    historyControllerRef.current = controller;

    if (isRefresh) {
      setPlansRefreshing(true);
    } else {
      setPlansLoading(true);
    }
    setPlansError(null);
    setLoadMoreError(null);

    try {
      const items = await autoCoreApi.getHistory(HISTORY_PAGE_SIZE, 0, controller.signal);
      if (controller.signal.aborted) return;
      setPlans(items);
      setHasMore(items.length === HISTORY_PAGE_SIZE);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(err, "Could not load plan history.");
      if (!apiErr.isAborted) {
        setPlansError(apiErr);
      }
    } finally {
      if (historyControllerRef.current === controller) {
        setPlansLoading(false);
        setPlansRefreshing(false);
      }
    }
  }, []);

  const fetchDrafts = useCallback(async () => {
    draftsControllerRef.current?.abort();
    const controller = new AbortController();
    draftsControllerRef.current = controller;

    setDraftsLoading(true);
    setDraftsError(null);

    try {
      const items = await autoCoreApi.listDrafts(controller.signal);
      if (controller.signal.aborted) return;
      setDrafts(items);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(err, "Could not load prepared communication drafts.");
      if (!apiErr.isAborted) {
        setDraftsError(apiErr);
      }
    } finally {
      if (draftsControllerRef.current === controller) {
        setDraftsLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void fetchInitialHistory(false);
    void fetchDrafts();

    return () => {
      historyControllerRef.current?.abort();
      loadMoreControllerRef.current?.abort();
      draftsControllerRef.current?.abort();
      inspectControllerRef.current?.abort();
    };
  }, [fetchInitialHistory, fetchDrafts]);

  const handleRefreshAll = useCallback(() => {
    setClearNotice(null);
    void fetchInitialHistory(plans.length > 0);
    void fetchDrafts();
  }, [fetchDrafts, fetchInitialHistory, plans.length]);

  const handleLoadMore = useCallback(async () => {
    if (loadingMore || plansLoading || plansRefreshing || !hasMore) return;

    loadMoreControllerRef.current?.abort();
    const controller = new AbortController();
    loadMoreControllerRef.current = controller;

    setLoadingMore(true);
    setLoadMoreError(null);

    try {
      const nextPage = await autoCoreApi.getHistory(
        HISTORY_PAGE_SIZE,
        plans.length,
        controller.signal,
      );
      if (controller.signal.aborted) return;

      setPlans((prev) => {
        const seen = new Set(prev.map((item) => item.id));
        const uniqueAdditions = nextPage.filter((item) => !seen.has(item.id));
        return [...prev, ...uniqueAdditions];
      });
      setHasMore(nextPage.length === HISTORY_PAGE_SIZE);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(err, "Could not load more plan history.");
      if (!apiErr.isAborted) {
        setLoadMoreError(apiErr);
      }
    } finally {
      if (loadMoreControllerRef.current === controller) {
        setLoadingMore(false);
      }
    }
  }, [hasMore, loadingMore, plans.length, plansLoading, plansRefreshing]);

  const loadPlanDetails = useCallback(async (plan: Plan) => {
    inspectControllerRef.current?.abort();
    const controller = new AbortController();
    inspectControllerRef.current = controller;

    setSelectedPlanSummary(plan);
    setInspectedPlan(null);
    setInspectLoading(true);
    setInspectError(null);

    try {
      const fullPlan = await autoCoreApi.getPlan(plan.id, controller.signal);
      if (controller.signal.aborted) return;
      setInspectedPlan(fullPlan);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(err, "Could not load plan details.");
      if (!apiErr.isAborted) {
        setInspectError(apiErr);
      }
    } finally {
      if (inspectControllerRef.current === controller) {
        setInspectLoading(false);
      }
    }
  }, []);

  const closeInspectDialog = useCallback(() => {
    inspectControllerRef.current?.abort();
    setSelectedPlanSummary(null);
    setInspectedPlan(null);
    setInspectLoading(false);
    setInspectError(null);
  }, []);

  const openClearDialog = useCallback(() => {
    setClearError(null);
    setClearDialogOpen(true);
  }, []);

  const closeClearDialog = useCallback(() => {
    if (isClearing) return;
    setClearDialogOpen(false);
    setClearError(null);
  }, [isClearing]);

  const handleConfirmClear = useCallback(async () => {
    if (isClearing) return;
    historyControllerRef.current?.abort();
    loadMoreControllerRef.current?.abort();
    inspectControllerRef.current?.abort();
    setIsClearing(true);
    setClearError(null);

    try {
      const result = await autoCoreApi.clearHistory();
      setPlans([]);
      setHasMore(false);
      setPlansError(null);
      setLoadMoreError(null);
      closeInspectDialog();
      setClearDialogOpen(false);
      setClearNotice(
        result.notice ||
          `Cleared ${result.deleted_plans} local plan record${result.deleted_plans === 1 ? "" : "s"}.`,
      );
      onHistoryCleared?.();
    } catch (err) {
      setClearError(toApiError(err, "Could not clear local history."));
    } finally {
      setIsClearing(false);
    }
  }, [closeInspectDialog, isClearing, onHistoryCleared]);

  const copyCountRef = useRef(0);
  const handleCopy = useCallback(async (key: string, text: string) => {
    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error("Clipboard API unavailable");
      }
      await navigator.clipboard.writeText(text);
      setCopyErrorKey(null);
      setCopiedKey(key);
      copyCountRef.current += 1;
      setCopyAnnouncement(`Copied draft text (${key}, ${copyCountRef.current}).`);
    } catch {
      setCopiedKey(null);
      setCopyErrorKey(key);
      copyCountRef.current += 1;
      setCopyAnnouncement(`Could not copy automatically (${key}, ${copyCountRef.current}). Select and copy the text shown above.`);
    }
  }, []);

  const copyState: CopyFeedbackState = {
    copiedKey,
    copyErrorKey,
    onCopy: (key, text) => {
      void handleCopy(key, text);
    },
  };

  const sortedDetailActions = inspectedPlan
    ? [...inspectedPlan.actions].sort((a, b) => a.execution_order - b.execution_order)
    : [];

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.header}>
        <h1 className={`display-section ${routeStyles.title}`}>HISTORY</h1>
        <p className={routeStyles.subtitle}>
          Review past instruction plans, truthful execution records, and prepared communication
          drafts in read-only mode.
        </p>
      </header>

      {clearNotice && (
        <Alert
          variant="success"
          title="Local history cleared"
          actions={
            <Button variant="quiet" onClick={() => setClearNotice(null)}>
              Dismiss
            </Button>
          }
        >
          {clearNotice}
        </Alert>
      )}

      {/* Plan History Section */}
      <section className={styles.section} aria-labelledby="plan-history-heading">
        <div className={styles.sectionHeader}>
          <div className={styles.sectionTitleGroup}>
            <h2 id="plan-history-heading" className={styles.sectionHeading}>
              Plan history
            </h2>
            <p className={styles.sectionSubtitle}>
              Chronological record of recent plans. Inspecting a plan here does not change your
              active Home workflow.
            </p>
          </div>

          <div className={styles.toolbar}>
            <Button
              variant="secondary"
              leadingIcon={<RefreshCw size={16} />}
              loading={plansRefreshing}
              disabled={plansLoading || loadingMore || isClearing}
              onClick={handleRefreshAll}
            >
              Refresh
            </Button>
            <Button
              variant="destructive"
              leadingIcon={<Trash2 size={16} />}
              disabled={plansLoading || plansRefreshing || loadingMore || isClearing}
              onClick={openClearDialog}
            >
              Clear local history
            </Button>
          </div>
        </div>

        {plansLoading && <LoadingState label="Loading plan history…" />}

        {!plansLoading && plansError && (
          <Alert
            variant="error"
            title="Could not load plan history"
            actions={
              <Button variant="secondary" onClick={() => void fetchInitialHistory(false)}>
                Try again
              </Button>
            }
          >
            <div>{plansError.message}</div>
            {plansError.recoveryHint && <div>{plansError.recoveryHint}</div>}
          </Alert>
        )}

        {!plansLoading && !plansError && plans.length === 0 && (
          <EmptyState
            headingLevel="h3"
            icon={<History size={22} />}
            title="No local plan history yet"
            description="Plans you create and review on Home will appear here for read-only inspection."
            actions={
              <Button variant="primary" onClick={onBackHome}>
                Return to Home
              </Button>
            }
          />
        )}

        {!plansLoading && plans.length > 0 && (
          <>
            <ol className={styles.list}>
              {plans.map((plan) => (
                <HistoryPlanCard
                  key={plan.id}
                  plan={plan}
                  timezone={timezone}
                  onInspect={(target) => void loadPlanDetails(target)}
                />
              ))}
            </ol>

            {loadMoreError && (
              <Alert
                variant="error"
                title="Could not load older plans"
                actions={
                  <Button variant="secondary" onClick={() => void handleLoadMore()}>
                    Try again
                  </Button>
                }
              >
                {loadMoreError.message}
              </Alert>
            )}

            {hasMore && (
              <div className={styles.paginationRow}>
                <Button
                  variant="secondary"
                  loading={loadingMore}
                  disabled={loadingMore || plansRefreshing || isClearing}
                  onClick={() => void handleLoadMore()}
                >
                  Load more
                </Button>
              </div>
            )}
          </>
        )}
      </section>

      {/* Prepared Communication Drafts Section */}
      <section className={styles.section} aria-labelledby="prepared-drafts-heading">
        <div className={styles.sectionHeader}>
          <div className={styles.sectionTitleGroup}>
            <h2 id="prepared-drafts-heading" className={styles.sectionHeading}>
              Prepared communication drafts
            </h2>
            <p className={styles.sectionSubtitle}>
              WhatsApp messages and email drafts prepared by your plans. AutoCore never sends
              messages automatically.
            </p>
          </div>
        </div>

        {draftsLoading && <LoadingState label="Loading prepared communication drafts…" />}

        {!draftsLoading && draftsError && (
          <Alert
            variant="error"
            title="Could not load prepared drafts"
            actions={
              <Button variant="secondary" onClick={() => void fetchDrafts()}>
                Try again
              </Button>
            }
          >
            <div>{draftsError.message}</div>
            {draftsError.recoveryHint && <div>{draftsError.recoveryHint}</div>}
          </Alert>
        )}

        {!draftsLoading && !draftsError && drafts.length === 0 && (
          <EmptyState
            headingLevel="h3"
            icon={<MessageSquare size={22} />}
            title="No prepared drafts yet"
            description="When a plan prepares a WhatsApp message or email draft, it stays saved here until you open and send it yourself."
          />
        )}

        {!draftsLoading && !draftsError && drafts.length > 0 && (
          <ul className={styles.list}>
            {drafts.map((draft) => (
              <DraftCard
                key={draft.id}
                draft={draft}
                timezone={timezone}
                copyState={copyState}
              />
            ))}
          </ul>
        )}
      </section>

      {/* Read-only Plan Inspection Dialog */}
      <Dialog
        open={selectedPlanSummary !== null}
        onClose={closeInspectDialog}
        title={inspectedPlan?.summary || selectedPlanSummary?.summary || "Plan details"}
        footer={
          <Button variant="secondary" onClick={closeInspectDialog}>
            Close
          </Button>
        }
      >
        {inspectLoading && <LoadingState label="Loading plan details…" />}

        {!inspectLoading && inspectError && selectedPlanSummary && (
          <Alert
            variant="error"
            title="Could not load plan details"
            actions={
              <Button variant="secondary" onClick={() => void loadPlanDetails(selectedPlanSummary)}>
                Try again
              </Button>
            }
          >
            <div>{inspectError.message}</div>
            {inspectError.recoveryHint && <div>{inspectError.recoveryHint}</div>}
          </Alert>
        )}

        {!inspectLoading && !inspectError && inspectedPlan && (
          <div className={styles.detailStack}>
            <div className={styles.detailMeta}>
              <div className={styles.detailMetaRow}>
                <StatusLabel variant={getPlanStatusVariant(inspectedPlan.status)}>
                  {inspectedPlan.status_label}
                </StatusLabel>
                <span className="text-meta">
                  v{inspectedPlan.current_version} · {inspectedPlan.timezone} ·{" "}
                  {inspectedPlan.interpretation_mode === "local_llm"
                    ? "Local AI"
                    : "Built-in rules"}
                </span>
              </div>

              <div className={styles.transcriptBox}>
                <span className={styles.transcriptLabel}>Instruction</span>
                <span>{inspectedPlan.source_transcript}</span>
              </div>

              <dl className={styles.metaGrid}>
                <div className={styles.metaItem}>
                  <dt className={styles.metaTerm}>Created:</dt>
                  <dd className={styles.metaValue}>
                    {formatLocalDateTime(inspectedPlan.created_at, timezone)}
                  </dd>
                </div>
                <div className={styles.metaItem}>
                  <dt className={styles.metaTerm}>Updated:</dt>
                  <dd className={styles.metaValue}>
                    {formatLocalDateTime(inspectedPlan.updated_at, timezone)}
                  </dd>
                </div>
              </dl>
            </div>

            {sortedDetailActions.length === 0 ? (
              <p className={styles.truthNote}>No actions were recorded for this plan.</p>
            ) : (
              <ol className={styles.actionList}>
                {sortedDetailActions.map((action) => (
                  <HistoryActionDetailItem
                    key={action.id}
                    action={action}
                    planTimezone={inspectedPlan.timezone}
                    userTimezone={timezone}
                    copyState={copyState}
                  />
                ))}
              </ol>
            )}
          </div>
        )}
      </Dialog>

      {/* Clear Local History Confirmation Dialog */}
      <Dialog
        open={clearDialogOpen}
        onClose={closeClearDialog}
        dismissible={!isClearing}
        title="Clear local history?"
        footer={
          <>
            <Button variant="secondary" disabled={isClearing} onClick={closeClearDialog}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              loading={isClearing}
              disabled={isClearing}
              onClick={() => void handleConfirmClear()}
            >
              Confirm clear history
            </Button>
          </>
        }
      >
        <div className={styles.detailStack}>
          <p>
            Clearing local history permanently removes local plan records and conversation session
            history from this server.
          </p>
          <ul className={styles.dialogWarningList}>
            <li>
              <strong>What is deleted:</strong> local plan history and conversation session records.
            </li>
            <li>
              <strong>What is kept:</strong> saved calendar events, reminders, tasks, and prepared
              communication drafts are not deleted.
            </li>
            <li>
              <strong>External actions:</strong> previously executed actions cannot be reversed or
              unsent.
            </li>
          </ul>

          {hasActivePlan && (
            <Alert variant="warning" title="Active Home plan will also be cleared">
              You currently have an active plan open on Home. Clearing local history will also
              remove that active plan from the server.
            </Alert>
          )}

          {clearError && (
            <Alert variant="error" title="Could not clear local history">
              <div>{clearError.message}</div>
              {clearError.recoveryHint && <div>{clearError.recoveryHint}</div>}
            </Alert>
          )}
        </div>
      </Dialog>

      <div className="sr-only" role="status" aria-live="polite">
        {copyAnnouncement}
      </div>
    </div>
  );
}
