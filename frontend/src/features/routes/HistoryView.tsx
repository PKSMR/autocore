import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import {
  Copy,
  Download,
  ExternalLink,
  History,
  Mail,
  MessageSquare,
  RefreshCw,
  RotateCcw,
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
import { formatDateTime, pluralize, type UiLocale } from "../../i18n";
import type {
  ActionItem,
  CommunicationDraft,
  Plan,
  UndoEligibleTargetResponse,
  UndoExecuteResponse,
} from "../../types/autocore";
import { parseUtcDate, resolveTimeZone } from "../../utils/planDiff";
import { pickLocale, UndoConfirmDialog } from "./UndoConfirmDialog";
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

function getDraftChannelLabel(channel: string, uiLanguage: UiLocale): string {
  if (channel === "whatsapp") return "WhatsApp";
  if (channel === "email") return pickLocale(uiLanguage, "Email", "ईमेल");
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
  undoCandidate,
  isReverted,
  onRequestUndo,
}: {
  action: ActionItem;
  planTimezone: string;
  userTimezone: string;
  copyState: CopyFeedbackState;
  undoCandidate?: UndoEligibleTargetResponse;
  isReverted?: boolean;
  onRequestUndo: (target: UndoEligibleTargetResponse) => void;
}) {
  const { uiLanguage, t } = useAccessibility();
  const effectiveTimezone = resolveTimeZone(userTimezone || planTimezone);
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
      const apiErr = toApiError(
        err,
        pickLocale(
          uiLanguage,
          "Unable to download the .ics calendar file.",
          ".ics कैलेंडर फ़ाइल डाउनलोड नहीं हो सकी।",
        ),
      );
      setIcsError(apiErr.message);
    } finally {
      setDownloadingIcs(false);
    }
  };

  const nonReversibleExternalNote =
    action.action_type === "whatsapp_prepare" ||
    action.action_type === "email_draft" ||
    action.action_type === "calendar_export_ics";

  const renderOutcomeDetails = () => {
    if (action.status === "failed") {
      return (
        <Alert
          variant="error"
          title={pickLocale(uiLanguage, "Action failed", "कार्य विफल रहा")}
        >
          {action.error_message ||
            action.result_summary ||
            pickLocale(uiLanguage, "This action did not succeed.", "यह कार्य सफल नहीं हुआ।")}
        </Alert>
      );
    }

    if (action.status === "unknown_outcome") {
      return (
        <Alert
          variant="error"
          title={pickLocale(
            uiLanguage,
            "Outcome uncertain — check before acting again",
            "परिणाम अनिश्चित — दोबारा चलाने से पहले जांचें",
          )}
        >
          {action.error_message || t("plan.unknownOutcomeNotice")}
        </Alert>
      );
    }

    if (action.status === "blocked") {
      return (
        <Alert
          variant="warning"
          title={pickLocale(uiLanguage, "Blocked by dependency", "निर्भरता के कारण अवरुद्ध")}
        >
          {action.error_message ||
            pickLocale(uiLanguage, "An earlier step did not complete.", "पिछला चरण पूर्ण नहीं हुआ।")}
        </Alert>
      );
    }

    if (action.status === "cancelled" || isReverted) {
      return (
        <p className={styles.truthNote}>
          {isReverted
            ? t("undo.alreadyRevertedNotice")
            : pickLocale(
                uiLanguage,
                "Cancelled — no changes were made for this step.",
                "रद्द — इस चरण के लिए कोई बदलाव नहीं किया गया।",
              )}
        </p>
      );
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
                {pickLocale(uiLanguage, "Scheduled time:", "निर्धारित समय:")}{" "}
                {formatDateTime(parseUtcDate(startAt), uiLanguage, effectiveTimezone)}
              </p>
            )}
            <p className={styles.truthNote}>
              {pickLocale(
                uiLanguage,
                "Saved in AutoCore's local calendar (not automatically synced to external calendars).",
                "AutoCore के स्थानीय कैलेंडर में सहेजा गया (बाहरी कैलेंडर में स्वतः सिंक नहीं किया गया)।",
              )}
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
                    {downloadingIcs
                      ? pickLocale(uiLanguage, "Downloading .ics…", ".ics डाउनलोड हो रहा है…")
                      : pickLocale(
                          uiLanguage,
                          "Download .ics calendar file",
                          ".ics कैलेंडर फ़ाइल डाउनलोड करें",
                        )}
                  </span>
                </a>
              </div>
            )}
            {icsError && (
              <Alert
                variant="error"
                title={pickLocale(
                  uiLanguage,
                  "Could not download .ics file",
                  ".ics फ़ाइल डाउनलोड नहीं हो सकी",
                )}
              >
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
        return (
          <>
            {isSafeExternalActionUrl(downloadUrl) && (
              <div className={styles.actionsRow}>
                <a
                  href={downloadUrl}
                  download={filename}
                  aria-busy={downloadingIcs || undefined}
                  className={`${styles.externalLink} ${styles.secondaryLink}`}
                  onClick={(e) => void handleDownloadIcs(e, downloadUrl, filename)}
                >
                  <Download size={18} aria-hidden="true" />
                  <span>
                    {downloadingIcs
                      ? pickLocale(uiLanguage, "Downloading .ics…", ".ics डाउनलोड हो रहा है…")
                      : pickLocale(uiLanguage, "Download .ics file", ".ics फ़ाइल डाउनलोड करें")}
                  </span>
                </a>
              </div>
            )}
            {icsError && (
              <Alert
                variant="error"
                title={pickLocale(
                  uiLanguage,
                  "Could not download .ics file",
                  ".ics फ़ाइल डाउनलोड नहीं हो सकी",
                )}
              >
                {icsError}
              </Alert>
            )}
          </>
        );
      }

      case "reminder_create": {
        const remindAt = action.params.remind_at_utc;
        return (
          <>
            {remindAt && (
              <p className={styles.truthNote}>
                {pickLocale(uiLanguage, "Reminder time:", "रिमाइंडर समय:")}{" "}
                {formatDateTime(parseUtcDate(remindAt), uiLanguage, effectiveTimezone)}
              </p>
            )}
            <p className={styles.truthNote}>
              {pickLocale(
                uiLanguage,
                "Reminder saved locally. Alerts appear while AutoCore is open.",
                "रिमाइंडर स्थानीय रूप से सहेजा गया। अलर्ट AutoCore खुले रहने पर दिखते हैं।",
              )}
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
            {recipient && (
              <p className={styles.recipientLine}>
                {pickLocale(uiLanguage, "Recipient:", "प्राप्तकर्ता:")} {recipient}
              </p>
            )}
            <div className={styles.messageBox}>{message}</div>
            <p className={styles.truthNote}>
              {pickLocale(
                uiLanguage,
                "Prepared only — AutoCore has not sent this WhatsApp message. Open WhatsApp and tap Send yourself.",
                "केवल तैयार ड्राफ्ट — AutoCore ने यह WhatsApp संदेश नहीं भेजा है। स्वयं भेजने के लिए WhatsApp खोलें।",
              )}
            </p>
            <div className={styles.actionsRow}>
              {isSafeExternalActionUrl(waUrl) && (
                <a
                  href={waUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.externalLink}
                >
                  <span>{pickLocale(uiLanguage, "Open WhatsApp", "WhatsApp खोलें")}</span>
                  <ExternalLink size={18} aria-hidden="true" />
                </a>
              )}
              <Button
                variant="secondary"
                leadingIcon={<Copy size={16} />}
                onClick={() => onCopy(copyKey, message)}
              >
                {t("plan.copyMessage")}
              </Button>
              {copiedKey === copyKey && (
                <span className={styles.copyNotice}>{t("common.copied")}</span>
              )}
              {copyErrorKey === copyKey && (
                <span className={styles.copyFallbackNotice}>
                  {pickLocale(
                    uiLanguage,
                    "Copy manually from the message box above",
                    "ऊपर दिए संदेश बॉक्स से मैन्युअल रूप से कॉपी करें",
                  )}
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
            {recipient && (
              <p className={styles.recipientLine}>
                {pickLocale(uiLanguage, "Recipient:", "प्राप्तकर्ता:")} {recipient}
              </p>
            )}
            <div className={styles.messageBox}>
              {subject && (
                <div className={styles.subjectLine}>
                  <strong>{pickLocale(uiLanguage, "Subject:", "विषय:")}</strong> {subject}
                </div>
              )}
              <div>{body}</div>
            </div>
            <p className={styles.truthNote}>
              {pickLocale(
                uiLanguage,
                "Saved locally as a draft — AutoCore has not sent this email.",
                "स्थानीय ड्राफ्ट के रूप में सहेजा गया — AutoCore ने यह ईमेल नहीं भेजा है।",
              )}
              {copyRequired
                ? pickLocale(
                    uiLanguage,
                    " This draft is too long for a mailto link; copy the text above into your email app.",
                    " यह ड्राफ्ट mailto लिंक के लिए बहुत लंबा है; ऊपर दिया टेक्स्ट अपने ईमेल ऐप में कॉपी करें।",
                  )
                : pickLocale(
                    uiLanguage,
                    " Open your email app to review and send.",
                    " समीक्षा करने और भेजने के लिए अपना ईमेल ऐप खोलें।",
                  )}
            </p>
            <div className={styles.actionsRow}>
              {!copyRequired && isSafeExternalActionUrl(mailtoUrl) && (
                <a
                  href={mailtoUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={styles.externalLink}
                >
                  <span>{pickLocale(uiLanguage, "Open email draft", "ईमेल ड्राफ्ट खोलें")}</span>
                  <ExternalLink size={18} aria-hidden="true" />
                </a>
              )}
              <Button
                variant={copyRequired ? "primary" : "secondary"}
                leadingIcon={<Copy size={16} />}
                onClick={() => onCopy(copyKey, fullText)}
              >
                {pickLocale(uiLanguage, "Copy email text", "ईमेल टेक्स्ट कॉपी करें")}
              </Button>
              {copiedKey === copyKey && (
                <span className={styles.copyNotice}>{t("common.copied")}</span>
              )}
              {copyErrorKey === copyKey && (
                <span className={styles.copyFallbackNotice}>
                  {pickLocale(
                    uiLanguage,
                    "Copy manually from the draft box above",
                    "ऊपर दिए ड्राफ्ट बॉक्स से मैन्युअल रूप से कॉपी करें",
                  )}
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
          <StatusLabel
            variant={isReverted ? "neutral" : getActionStatusVariant(action.status)}
          >
            {isReverted ? t("calendar.cancelledBadge") : action.status_label}
          </StatusLabel>
        </div>
        {action.human_description && (
          <p className={styles.actionDescription}>{action.human_description}</p>
        )}
        {action.result_summary && (
          <p className={styles.actionResultSummary}>{action.result_summary}</p>
        )}
        {renderOutcomeDetails()}
        {undoCandidate && !isReverted && action.status === "completed" && (
          <div className={styles.actionsRow}>
            <Button
              variant="secondary"
              leadingIcon={<RotateCcw size={16} />}
              onClick={() => onRequestUndo(undoCandidate)}
            >
              {t("undo.button")}
            </Button>
          </div>
        )}
        {nonReversibleExternalNote &&
          !isReverted &&
          (action.status === "completed" || action.status === "awaiting_user_action") && (
            <p className={styles.truthNote}>
              {pickLocale(
                uiLanguage,
                "Cannot be undone — prepared external drafts and exported .ics files cannot be recalled or unsent by AutoCore.",
                "पूर्ववत नहीं किया जा सकता — तैयार किए गए बाहरी ड्राफ्ट और निर्यात की गई .ics फ़ाइलें AutoCore द्वारा वापस नहीं ली जा सकतीं।",
              )}
            </p>
          )}
      </Card>
    </li>
  );
}

function HistoryPlanCard({
  plan,
  timezone,
  uiLanguage,
  onInspect,
}: {
  plan: Plan;
  timezone: string;
  uiLanguage: UiLocale;
  onInspect: (plan: Plan) => void;
}) {
  const activeCount = plan.actions.filter((a) => a.status !== "cancelled").length;
  const displayTz = resolveTimeZone(timezone);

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
          <span className={styles.transcriptLabel}>
            {pickLocale(uiLanguage, "Instruction", "निर्देश")}
          </span>
          <span>{plan.source_transcript}</span>
        </div>

        <dl className={styles.metaGrid}>
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>{pickLocale(uiLanguage, "Created:", "निर्मित:")}</dt>
            <dd className={styles.metaValue}>
              {formatDateTime(parseUtcDate(plan.created_at), uiLanguage, displayTz)}
            </dd>
          </div>
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>{pickLocale(uiLanguage, "Updated:", "अपडेट:")}</dt>
            <dd className={styles.metaValue}>
              {formatDateTime(parseUtcDate(plan.updated_at), uiLanguage, displayTz)}
            </dd>
          </div>
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>{pickLocale(uiLanguage, "Actions:", "कार्य:")}</dt>
            <dd className={styles.metaValue}>
              {pluralize(uiLanguage, activeCount, {
                one: uiLanguage === "hi" ? "{count} सक्रिय कार्य" : "{count} active action",
                other: uiLanguage === "hi" ? "{count} सक्रिय कार्य" : "{count} active actions",
              })}
            </dd>
          </div>
        </dl>

        <div className={styles.cardFooter}>
          <span className="text-meta">
            v{plan.current_version} ·{" "}
            {plan.interpretation_mode === "local_llm"
              ? pickLocale(uiLanguage, "Local AI", "स्थानीय AI")
              : pickLocale(uiLanguage, "Built-in rules", "अंतर्निहित नियम")}
          </span>
          <Button variant="secondary" onClick={() => onInspect(plan)}>
            {pickLocale(uiLanguage, "Inspect details", "विवरण देखें")}
          </Button>
        </div>
      </Card>
    </li>
  );
}

function DraftCard({
  draft,
  timezone,
  uiLanguage,
  copyState,
}: {
  draft: CommunicationDraft;
  timezone: string;
  uiLanguage: UiLocale;
  copyState: CopyFeedbackState;
}) {
  const { t } = useAccessibility();
  const displayTz = resolveTimeZone(timezone);
  const channelLabel = getDraftChannelLabel(draft.channel, uiLanguage);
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
          <StatusLabel variant="warning">
            {pickLocale(
              uiLanguage,
              "Prepared — awaiting your action",
              "तैयार — आपकी कार्रवाई की प्रतीक्षा में",
            )}
          </StatusLabel>
        </div>

        <div className={styles.messageBox}>
          {draft.subject && (
            <div className={styles.subjectLine}>
              <strong>{pickLocale(uiLanguage, "Subject:", "विषय:")}</strong> {draft.subject}
            </div>
          )}
          <div>{draft.body}</div>
        </div>

        <dl className={styles.metaGrid}>
          <div className={styles.metaItem}>
            <dt className={styles.metaTerm}>{pickLocale(uiLanguage, "Prepared:", "तैयार:")}</dt>
            <dd className={styles.metaValue}>
              {formatDateTime(parseUtcDate(draft.created_at), uiLanguage, displayTz)}
            </dd>
          </div>
        </dl>

        <p className={styles.truthNote}>
          {pickLocale(
            uiLanguage,
            `Prepared only — AutoCore has not sent this ${channelLabel} message.`,
            `केवल तैयार ड्राफ्ट — AutoCore ने यह ${channelLabel} संदेश नहीं भेजा है।`,
          )}
          {hasSafeLink
            ? pickLocale(
                uiLanguage,
                " Review and send it yourself using the button below.",
                " नीचे दिए बटन से स्वयं समीक्षा करें और भेजें।",
              )
            : pickLocale(
                uiLanguage,
                " Copy the text below and paste it into your app to send.",
                " भेजने के लिए नीचे दिया टेक्स्ट कॉपी करके अपने ऐप में पेस्ट करें।",
              )}{" "}
          {pickLocale(
            uiLanguage,
            "Prepared drafts cannot be recalled or undone externally.",
            "तैयार ड्राफ्ट को बाहरी रूप से वापस नहीं लिया जा सकता।",
          )}
        </p>

        <div className={styles.actionsRow}>
          {hasSafeLink && draft.action_url && (
            <a
              href={draft.action_url}
              target="_blank"
              rel="noopener noreferrer"
              className={styles.externalLink}
            >
              <span>
                {isWhatsApp
                  ? pickLocale(uiLanguage, "Open WhatsApp", "WhatsApp खोलें")
                  : pickLocale(uiLanguage, "Open email draft", "ईमेल ड्राफ्ट खोलें")}
              </span>
              <ExternalLink size={18} aria-hidden="true" />
            </a>
          )}
          <Button
            variant={hasSafeLink ? "secondary" : "primary"}
            leadingIcon={<Copy size={16} />}
            onClick={() => onCopy(copyKey, fullCopyText)}
          >
            {pickLocale(uiLanguage, "Copy text", "टेक्स्ट कॉपी करें")}
          </Button>
          {copiedKey === copyKey && <span className={styles.copyNotice}>{t("common.copied")}</span>}
          {copyErrorKey === copyKey && (
            <span className={styles.copyFallbackNotice}>
              {pickLocale(
                uiLanguage,
                "Could not copy automatically — select and copy the text above",
                "स्वतः कॉपी नहीं हो सका — ऊपर दिया टेक्स्ट चुनकर कॉपी करें",
              )}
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
  const { timezone, uiLanguage, t } = useAccessibility();
  const displayTz = resolveTimeZone(timezone);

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

  const [eligibleUndo, setEligibleUndo] = useState<UndoEligibleTargetResponse[]>([]);
  const [revertedActionIds, setRevertedActionIds] = useState<Set<string>>(() => new Set());
  const [undoTarget, setUndoTarget] = useState<UndoEligibleTargetResponse | null>(null);
  const [undoNotice, setUndoNotice] = useState<{
    variant: "success" | "info" | "warning";
    message: string;
  } | null>(null);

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

  const fetchEligibleUndo = useCallback(async () => {
    try {
      const items = await autoCoreApi.getEligibleUndo(20);
      setEligibleUndo(items);
    } catch {
      // Optional enhancement: keep history usable even if undo endpoint is unavailable
    }
  }, []);

  const fetchInitialHistory = useCallback(
    async (isRefresh = false) => {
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
        const apiErr = toApiError(
          err,
          pickLocale(uiLanguage, "Could not load plan history.", "योजना इतिहास लोड नहीं हो सका।"),
        );
        if (!apiErr.isAborted) {
          setPlansError(apiErr);
        }
      } finally {
        if (historyControllerRef.current === controller) {
          setPlansLoading(false);
          setPlansRefreshing(false);
        }
      }
    },
    [uiLanguage],
  );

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
      const apiErr = toApiError(
        err,
        pickLocale(
          uiLanguage,
          "Could not load prepared communication drafts.",
          "तैयार संचार ड्राफ्ट लोड नहीं हो सके।",
        ),
      );
      if (!apiErr.isAborted) {
        setDraftsError(apiErr);
      }
    } finally {
      if (draftsControllerRef.current === controller) {
        setDraftsLoading(false);
      }
    }
  }, [uiLanguage]);

  useEffect(() => {
    void fetchInitialHistory(false);
    void fetchDrafts();
    void fetchEligibleUndo();

    return () => {
      historyControllerRef.current?.abort();
      loadMoreControllerRef.current?.abort();
      draftsControllerRef.current?.abort();
      inspectControllerRef.current?.abort();
    };
  }, [fetchInitialHistory, fetchDrafts, fetchEligibleUndo]);

  const handleRefreshAll = useCallback(() => {
    setClearNotice(null);
    void fetchInitialHistory(plans.length > 0);
    void fetchDrafts();
    void fetchEligibleUndo();
  }, [fetchDrafts, fetchEligibleUndo, fetchInitialHistory, plans.length]);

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
      const apiErr = toApiError(
        err,
        pickLocale(uiLanguage, "Could not load more plan history.", "और योजना इतिहास लोड नहीं हो सका।"),
      );
      if (!apiErr.isAborted) {
        setLoadMoreError(apiErr);
      }
    } finally {
      if (loadMoreControllerRef.current === controller) {
        setLoadingMore(false);
      }
    }
  }, [hasMore, loadingMore, plans.length, plansLoading, plansRefreshing, uiLanguage]);

  const loadPlanDetails = useCallback(
    async (plan: Plan) => {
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
        const apiErr = toApiError(
          err,
          pickLocale(uiLanguage, "Could not load plan details.", "योजना विवरण लोड नहीं हो सका।"),
        );
        if (!apiErr.isAborted) {
          setInspectError(apiErr);
        }
      } finally {
        if (inspectControllerRef.current === controller) {
          setInspectLoading(false);
        }
      }
    },
    [uiLanguage],
  );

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
      setEligibleUndo([]);
      closeInspectDialog();
      setClearDialogOpen(false);
      setClearNotice(
        result.notice || t("history.clearedNotice", { count: result.deleted_plans }),
      );
      onHistoryCleared?.();
    } catch (err) {
      setClearError(
        toApiError(
          err,
          pickLocale(uiLanguage, "Could not clear local history.", "स्थानीय इतिहास साफ़ नहीं हो सका।"),
        ),
      );
    } finally {
      setIsClearing(false);
    }
  }, [closeInspectDialog, isClearing, onHistoryCleared, t, uiLanguage]);

  const handleUndoResult = useCallback(
    (res: UndoExecuteResponse, target: UndoEligibleTargetResponse) => {
      if (res.status === "completed") {
        setEligibleUndo((prev) => prev.filter((item) => item.action_id !== target.action_id));
        setRevertedActionIds((prev) => new Set(prev).add(target.action_id));
        setUndoNotice({
          variant: "success",
          message: t("undo.completedNotice", {
            summary: res.summary || target.target_title || target.human_title,
          }),
        });
      } else if (res.status === "already_reverted") {
        setEligibleUndo((prev) => prev.filter((item) => item.action_id !== target.action_id));
        setRevertedActionIds((prev) => new Set(prev).add(target.action_id));
        setUndoNotice({
          variant: "info",
          message: t("undo.alreadyRevertedNotice"),
        });
      } else {
        setUndoNotice({
          variant: "warning",
          message: t("undo.rejectedNotice", {
            reason: res.explanation || res.reason_code || t("common.errorGeneric"),
          }),
        });
      }
    },
    [t],
  );

  const copyCountRef = useRef(0);
  const handleCopy = useCallback(
    async (key: string, text: string) => {
      try {
        if (!navigator.clipboard?.writeText) {
          throw new Error("Clipboard API unavailable");
        }
        await navigator.clipboard.writeText(text);
        setCopyErrorKey(null);
        setCopiedKey(key);
        copyCountRef.current += 1;
        setCopyAnnouncement(
          pickLocale(
            uiLanguage,
            `Copied draft text (${key}, ${copyCountRef.current}).`,
            `ड्राफ्ट टेक्स्ट कॉपी हो गया (${key}, ${copyCountRef.current})।`,
          ),
        );
      } catch {
        setCopiedKey(null);
        setCopyErrorKey(key);
        copyCountRef.current += 1;
        setCopyAnnouncement(
          pickLocale(
            uiLanguage,
            `Could not copy automatically (${key}, ${copyCountRef.current}). Select and copy the text shown above.`,
            `स्वतः कॉपी नहीं हो सका (${key}, ${copyCountRef.current})। ऊपर दिखाया गया टेक्स्ट चुनकर कॉपी करें।`,
          ),
        );
      }
    },
    [uiLanguage],
  );

  const copyState: CopyFeedbackState = {
    copiedKey,
    copyErrorKey,
    onCopy: (key, text) => {
      void handleCopy(key, text);
    },
  };

  const eligibleByActionId = useMemo(() => {
    const map = new Map<string, UndoEligibleTargetResponse>();
    for (const item of eligibleUndo) {
      map.set(item.action_id, item);
    }
    return map;
  }, [eligibleUndo]);

  const sortedDetailActions = inspectedPlan
    ? [...inspectedPlan.actions].sort((a, b) => a.execution_order - b.execution_order)
    : [];

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.header}>
        <h1 className={`display-section ${routeStyles.title}`}>{t("history.title")}</h1>
        <p className={routeStyles.subtitle}>{t("history.subtitle")}</p>
      </header>

      {clearNotice && (
        <Alert
          variant="success"
          title={pickLocale(uiLanguage, "Local history cleared", "स्थानीय इतिहास साफ़ किया गया")}
          actions={
            <Button variant="quiet" onClick={() => setClearNotice(null)}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {clearNotice}
        </Alert>
      )}

      {undoNotice && (
        <Alert
          variant={undoNotice.variant}
          title={t("undo.title")}
          actions={
            <Button variant="quiet" onClick={() => setUndoNotice(null)}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {undoNotice.message}
        </Alert>
      )}

      {/* Bounded Compensating Undo Section */}
      {eligibleUndo.length > 0 && (
        <section className={styles.section} aria-labelledby="undo-eligible-heading">
          <div className={styles.sectionHeader}>
            <div className={styles.sectionTitleGroup}>
              <h2 id="undo-eligible-heading" className={styles.sectionHeading}>
                {t("undo.title")}
              </h2>
              <p className={styles.sectionSubtitle}>{t("undo.subtitle")}</p>
            </div>
          </div>

          <ul className={styles.list}>
            {eligibleUndo.map((item) => (
              <li key={item.action_id}>
                <Card variant="default" className={styles.card}>
                  <div className={styles.cardTopRow}>
                    <div className={styles.cardTitleGroup}>
                      <h3 className={styles.cardTitle}>
                        {item.target_title || item.human_title}
                      </h3>
                      <p className={styles.truthNote}>
                        {item.human_title} ·{" "}
                        {formatDateTime(parseUtcDate(item.completed_at), uiLanguage, displayTz)}
                      </p>
                    </div>
                    <Button
                      variant="secondary"
                      leadingIcon={<RotateCcw size={16} />}
                      aria-label={`${t("undo.button")}: ${item.target_title || item.human_title}`}
                      onClick={() => setUndoTarget(item)}
                    >
                      {t("undo.button")}
                    </Button>
                  </div>
                </Card>
              </li>
            ))}
          </ul>
        </section>
      )}

      {/* Plan History Section */}
      <section className={styles.section} aria-labelledby="plan-history-heading">
        <div className={styles.sectionHeader}>
          <div className={styles.sectionTitleGroup}>
            <h2 id="plan-history-heading" className={styles.sectionHeading}>
              {pickLocale(uiLanguage, "Plan history", "योजना इतिहास")}
            </h2>
            <p className={styles.sectionSubtitle}>
              {pickLocale(
                uiLanguage,
                "Chronological record of recent plans. Inspecting a plan here does not change your active Home workflow.",
                "हाल की योजनाओं का कालानुक्रमिक रिकॉर्ड। यहां योजना देखने से आपका सक्रिय होम कार्यप्रवाह नहीं बदलता।",
              )}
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
              {t("common.refresh")}
            </Button>
            <Button
              variant="destructive"
              leadingIcon={<Trash2 size={16} />}
              disabled={plansLoading || plansRefreshing || loadingMore || isClearing}
              onClick={openClearDialog}
            >
              {t("history.clearButton")}
            </Button>
          </div>
        </div>

        {plansLoading && (
          <LoadingState
            label={pickLocale(uiLanguage, "Loading plan history…", "योजना इतिहास लोड हो रहा है…")}
          />
        )}

        {!plansLoading && plansError && (
          <Alert
            variant="error"
            title={pickLocale(uiLanguage, "Could not load plan history", "योजना इतिहास लोड नहीं हो सका")}
            actions={
              <Button variant="secondary" onClick={() => void fetchInitialHistory(false)}>
                {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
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
            title={pickLocale(uiLanguage, "No local plan history yet", "अभी कोई स्थानीय योजना इतिहास नहीं")}
            description={t("history.empty")}
            actions={
              <Button variant="primary" onClick={onBackHome}>
                {t("common.backHome")}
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
                  uiLanguage={uiLanguage}
                  onInspect={(target) => void loadPlanDetails(target)}
                />
              ))}
            </ol>

            {loadMoreError && (
              <Alert
                variant="error"
                title={pickLocale(
                  uiLanguage,
                  "Could not load older plans",
                  "पुरानी योजनाएं लोड नहीं हो सकीं",
                )}
                actions={
                  <Button variant="secondary" onClick={() => void handleLoadMore()}>
                    {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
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
                  {t("common.loadMore")}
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
              {pickLocale(uiLanguage, "Prepared communication drafts", "तैयार संचार ड्राफ्ट")}
            </h2>
            <p className={styles.sectionSubtitle}>
              {pickLocale(
                uiLanguage,
                "WhatsApp messages and email drafts prepared by your plans. AutoCore never sends messages automatically.",
                "आपकी योजनाओं द्वारा तैयार किए गए WhatsApp संदेश और ईमेल ड्राफ्ट। AutoCore कभी भी स्वतः संदेश नहीं भेजता।",
              )}
            </p>
          </div>
        </div>

        {draftsLoading && (
          <LoadingState
            label={pickLocale(
              uiLanguage,
              "Loading prepared communication drafts…",
              "तैयार संचार ड्राफ्ट लोड हो रहे हैं…",
            )}
          />
        )}

        {!draftsLoading && draftsError && (
          <Alert
            variant="error"
            title={pickLocale(
              uiLanguage,
              "Could not load prepared drafts",
              "तैयार ड्राफ्ट लोड नहीं हो सके",
            )}
            actions={
              <Button variant="secondary" onClick={() => void fetchDrafts()}>
                {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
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
            title={pickLocale(uiLanguage, "No prepared drafts yet", "अभी कोई तैयार ड्राफ्ट नहीं")}
            description={pickLocale(
              uiLanguage,
              "When a plan prepares a WhatsApp message or email draft, it stays saved here until you open and send it yourself.",
              "जब कोई योजना WhatsApp संदेश या ईमेल ड्राफ्ट तैयार करती है, तो वह यहां सहेजा रहता है जब तक आप उसे स्वयं खोलकर न भेजें।",
            )}
          />
        )}

        {!draftsLoading && !draftsError && drafts.length > 0 && (
          <ul className={styles.list}>
            {drafts.map((draft) => (
              <DraftCard
                key={draft.id}
                draft={draft}
                timezone={timezone}
                uiLanguage={uiLanguage}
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
        title={
          inspectedPlan?.summary ||
          selectedPlanSummary?.summary ||
          pickLocale(uiLanguage, "Plan details", "योजना विवरण")
        }
        footer={
          <Button variant="secondary" onClick={closeInspectDialog}>
            {t("common.close")}
          </Button>
        }
      >
        {inspectLoading && (
          <LoadingState
            label={pickLocale(uiLanguage, "Loading plan details…", "योजना विवरण लोड हो रहा है…")}
          />
        )}

        {!inspectLoading && inspectError && selectedPlanSummary && (
          <Alert
            variant="error"
            title={pickLocale(uiLanguage, "Could not load plan details", "योजना विवरण लोड नहीं हो सका")}
            actions={
              <Button variant="secondary" onClick={() => void loadPlanDetails(selectedPlanSummary)}>
                {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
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
                    ? pickLocale(uiLanguage, "Local AI", "स्थानीय AI")
                    : pickLocale(uiLanguage, "Built-in rules", "अंतर्निहित नियम")}
                </span>
              </div>

              <div className={styles.transcriptBox}>
                <span className={styles.transcriptLabel}>
                  {pickLocale(uiLanguage, "Instruction", "निर्देश")}
                </span>
                <span>{inspectedPlan.source_transcript}</span>
              </div>

              <dl className={styles.metaGrid}>
                <div className={styles.metaItem}>
                  <dt className={styles.metaTerm}>
                    {pickLocale(uiLanguage, "Created:", "निर्मित:")}
                  </dt>
                  <dd className={styles.metaValue}>
                    {formatDateTime(parseUtcDate(inspectedPlan.created_at), uiLanguage, displayTz)}
                  </dd>
                </div>
                <div className={styles.metaItem}>
                  <dt className={styles.metaTerm}>
                    {pickLocale(uiLanguage, "Updated:", "अपडेट:")}
                  </dt>
                  <dd className={styles.metaValue}>
                    {formatDateTime(parseUtcDate(inspectedPlan.updated_at), uiLanguage, displayTz)}
                  </dd>
                </div>
              </dl>
            </div>

            {sortedDetailActions.length === 0 ? (
              <p className={styles.truthNote}>
                {pickLocale(
                  uiLanguage,
                  "No actions were recorded for this plan.",
                  "इस योजना के लिए कोई कार्य दर्ज नहीं किया गया।",
                )}
              </p>
            ) : (
              <ol className={styles.actionList}>
                {sortedDetailActions.map((action) => (
                  <HistoryActionDetailItem
                    key={action.id}
                    action={action}
                    planTimezone={inspectedPlan.timezone}
                    userTimezone={timezone}
                    copyState={copyState}
                    undoCandidate={eligibleByActionId.get(action.id)}
                    isReverted={revertedActionIds.has(action.id)}
                    onRequestUndo={(target) => setUndoTarget(target)}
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
        title={t("history.clearConfirmTitle")}
        footer={
          <>
            <Button variant="secondary" disabled={isClearing} onClick={closeClearDialog}>
              {t("common.cancel")}
            </Button>
            <Button
              variant="destructive"
              loading={isClearing}
              disabled={isClearing}
              onClick={() => void handleConfirmClear()}
            >
              {pickLocale(uiLanguage, "Confirm clear history", "इतिहास साफ़ करने की पुष्टि करें")}
            </Button>
          </>
        }
      >
        <div className={styles.detailStack}>
          <p>{t("history.clearConfirmBody")}</p>
          <ul className={styles.dialogWarningList}>
            <li>
              <strong>{pickLocale(uiLanguage, "What is deleted:", "क्या हटाया जाता है:")}</strong>{" "}
              {pickLocale(
                uiLanguage,
                "local plan history and conversation session records.",
                "स्थानीय योजना इतिहास और बातचीत सत्र रिकॉर्ड।",
              )}
            </li>
            <li>
              <strong>{pickLocale(uiLanguage, "What is kept:", "क्या सुरक्षित रहता है:")}</strong>{" "}
              {pickLocale(
                uiLanguage,
                "saved calendar events, reminders, tasks, and prepared communication drafts are not deleted.",
                "सहेजे गए कैलेंडर कार्यक्रम, रिमाइंडर, कार्य और तैयार संचार ड्राफ्ट नहीं हटाए जाते।",
              )}
            </li>
            <li>
              <strong>{pickLocale(uiLanguage, "External actions:", "बाहरी कार्य:")}</strong>{" "}
              {pickLocale(
                uiLanguage,
                "previously executed actions cannot be reversed or unsent.",
                "पहले से निष्पादित कार्य वापस या अन-सेंड नहीं किए जा सकते।",
              )}
            </li>
          </ul>

          {hasActivePlan && (
            <Alert
              variant="warning"
              title={pickLocale(
                uiLanguage,
                "Active Home plan will also be cleared",
                "सक्रिय होम योजना भी साफ़ हो जाएगी",
              )}
            >
              {pickLocale(
                uiLanguage,
                "You currently have an active plan open on Home. Clearing local history will also remove that active plan from the server.",
                "आपके पास अभी होम पर एक सक्रिय योजना खुली है। स्थानीय इतिहास साफ़ करने पर वह सक्रिय योजना भी सर्वर से हट जाएगी।",
              )}
            </Alert>
          )}

          {clearError && (
            <Alert
              variant="error"
              title={pickLocale(
                uiLanguage,
                "Could not clear local history",
                "स्थानीय इतिहास साफ़ नहीं हो सका",
              )}
            >
              <div>{clearError.message}</div>
              {clearError.recoveryHint && <div>{clearError.recoveryHint}</div>}
            </Alert>
          )}
        </div>
      </Dialog>

      <UndoConfirmDialog
        target={undoTarget}
        onClose={() => setUndoTarget(null)}
        onResult={handleUndoResult}
      />

      <div className="sr-only" role="status" aria-live="polite">
        {copyAnnouncement}
      </div>
    </div>
  );
}
