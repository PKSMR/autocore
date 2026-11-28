import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Bell, Calendar, Check, Home, RefreshCw, RotateCcw } from "lucide-react";
import { ApiError, autoCoreApi } from "../../api/client";
import {
  Alert,
  Button,
  Card,
  EmptyState,
  LoadingState,
  StatusLabel,
} from "../../components/ui";
import { useAccessibility } from "../../context/AccessibilityContext";
import { useDueReminders } from "../../context/DueRemindersContext";
import { formatDateTime } from "../../i18n";
import type {
  CalendarEvent,
  ReminderItem,
  UndoEligibleTargetResponse,
  UndoExecuteResponse,
} from "../../types/autocore";
import { parseUtcDate, resolveTimeZone } from "../../utils/planDiff";
import { pickLocale, UndoConfirmDialog } from "./UndoConfirmDialog";
import routeStyles from "./RoutePage.module.css";
import styles from "./RemindersView.module.css";

type ReminderFilter = "all" | "due" | "scheduled" | "delivered" | "cancelled";

export function RemindersView({ onBackHome }: { onBackHome: () => void }) {
  const { timezone, uiLanguage, t } = useAccessibility();
  const displayTimezone = resolveTimeZone(timezone);
  const {
    dueReminders,
    acknowledgingIds,
    ackError,
    clearAckError,
    refreshDueReminders,
    acknowledgeReminder,
  } = useDueReminders();

  const [reminders, setReminders] = useState<ReminderItem[]>([]);
  const [eventsById, setEventsById] = useState<Record<string, CalendarEvent>>({});
  const [eligibleUndo, setEligibleUndo] = useState<UndoEligibleTargetResponse[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [filter, setFilter] = useState<ReminderFilter>("all");
  const [undoTarget, setUndoTarget] = useState<UndoEligibleTargetResponse | null>(null);
  const [undoNotice, setUndoNotice] = useState<{
    variant: "success" | "info" | "warning";
    message: string;
  } | null>(null);

  const controllerRef = useRef<AbortController | null>(null);

  const loadReminders = useCallback(async () => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setLoading(true);
    setError(null);

    try {
      const [remList, eventList, undoList] = await Promise.all([
        autoCoreApi.listReminders(controller.signal),
        autoCoreApi.listCalendarEvents(100, controller.signal).catch(() => [] as CalendarEvent[]),
        autoCoreApi.getEligibleUndo(50, controller.signal).catch(() => [] as UndoEligibleTargetResponse[]),
      ]);
      if (controller.signal.aborted) return;

      const evMap: Record<string, CalendarEvent> = {};
      for (const ev of eventList) {
        evMap[ev.id] = ev;
      }
      setEventsById(evMap);
      setReminders(remList);
      setEligibleUndo(undoList);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              code: "NETWORK_ERROR",
              message: pickLocale(
                uiLanguage,
                "Could not load reminders from the AutoCore backend.",
                "AutoCore बैकएंड से रिमाइंडर लोड नहीं हो सके।",
              ),
              recoverable: true,
            });
      if (!apiErr.isAborted) {
        setError(apiErr);
      }
    } finally {
      if (controllerRef.current === controller) {
        setLoading(false);
      }
    }
  }, [uiLanguage]);

  useEffect(() => {
    void loadReminders();
    return () => {
      controllerRef.current?.abort();
    };
  }, [loadReminders]);

  const dueIdSet = useMemo(() => new Set(dueReminders.map((r) => r.id)), [dueReminders]);

  const eligibleByReminderId = useMemo(() => {
    const map = new Map<string, UndoEligibleTargetResponse>();
    for (const item of eligibleUndo) {
      if (item.target_type === "reminder") {
        map.set(item.target_id, item);
      }
    }
    return map;
  }, [eligibleUndo]);

  const handleAcknowledge = async (reminderId: string) => {
    const updated = await acknowledgeReminder(reminderId);
    if (updated) {
      setReminders((prev) => prev.map((r) => (r.id === reminderId ? updated : r)));
    }
  };

  const handleRefresh = async () => {
    await Promise.all([loadReminders(), refreshDueReminders()]);
  };

  const handleUndoResult = useCallback(
    (res: UndoExecuteResponse, target: UndoEligibleTargetResponse) => {
      if (res.status === "completed") {
        setReminders((prev) =>
          prev.map((rem) =>
            rem.id === target.target_id || (rem.action_id && rem.action_id === target.action_id)
              ? { ...rem, status: "cancelled" }
              : rem,
          ),
        );
        setEligibleUndo((prev) => prev.filter((item) => item.action_id !== target.action_id));
        void refreshDueReminders();
        setUndoNotice({
          variant: "success",
          message: t("undo.completedNotice", {
            summary: res.summary || target.target_title || target.human_title,
          }),
        });
      } else if (res.status === "already_reverted") {
        setEligibleUndo((prev) => prev.filter((item) => item.action_id !== target.action_id));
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
    [refreshDueReminders, t],
  );

  const counts = useMemo(() => {
    const due = reminders.filter((r) => r.status === "scheduled" && dueIdSet.has(r.id)).length;
    const scheduled = reminders.filter((r) => r.status === "scheduled").length;
    const delivered = reminders.filter((r) => r.status === "delivered").length;
    const cancelled = reminders.filter((r) => r.status === "cancelled").length;
    return { all: reminders.length, due, scheduled, delivered, cancelled };
  }, [dueIdSet, reminders]);

  const filteredReminders = useMemo(() => {
    return reminders.filter((r) => {
      if (filter === "due") return r.status === "scheduled" && dueIdSet.has(r.id);
      if (filter === "scheduled") return r.status === "scheduled";
      if (filter === "delivered") return r.status === "delivered";
      if (filter === "cancelled") return r.status === "cancelled";
      return true;
    });
  }, [dueIdSet, filter, reminders]);

  const filterTabs = [
    { id: "all" as const, label: `${pickLocale(uiLanguage, "All", "सभी")} (${counts.all})` },
    { id: "due" as const, label: `${pickLocale(uiLanguage, "Due now", "अभी देय")} (${counts.due})` },
    {
      id: "scheduled" as const,
      label: `${t("reminders.statusScheduled")} (${counts.scheduled})`,
    },
    {
      id: "delivered" as const,
      label: `${t("reminders.statusDelivered")} (${counts.delivered})`,
    },
    ...(counts.cancelled > 0
      ? [
          {
            id: "cancelled" as const,
            label: `${t("reminders.statusCancelled")} (${counts.cancelled})`,
          },
        ]
      : []),
  ];

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.topBar}>
        <div className={routeStyles.header}>
          <h1 className={`display-section ${routeStyles.title}`}>{t("reminders.title")}</h1>
          <p className={routeStyles.subtitle}>{t("reminders.subtitle")}</p>
        </div>

        <div className={routeStyles.headerActions}>
          <Button variant="primary" leadingIcon={<Home size={16} />} onClick={onBackHome}>
            {pickLocale(uiLanguage, "Create reminder on Home", "होम पर रिमाइंडर बनाएं")}
          </Button>
          <Button
            variant="secondary"
            loading={loading}
            leadingIcon={<RefreshCw size={16} />}
            onClick={() => void handleRefresh()}
          >
            {t("common.refresh")}
          </Button>
        </div>
      </header>

      <div className={styles.toolbar}>
        <div
          className={styles.filterRow}
          role="group"
          aria-label={pickLocale(uiLanguage, "Filter reminders", "रिमाइंडर फ़िल्टर करें")}
        >
          {filterTabs.map((tab) => (
            <button
              key={tab.id}
              type="button"
              aria-pressed={filter === tab.id}
              className={[
                styles.filterButton,
                filter === tab.id ? styles.filterButtonActive : "",
              ]
                .filter(Boolean)
                .join(" ")}
              onClick={() => setFilter(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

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

      {ackError && (
        <Alert
          variant="error"
          title={pickLocale(
            uiLanguage,
            "Could not acknowledge reminder",
            "रिमाइंडर स्वीकार नहीं किया जा सका",
          )}
          actions={
            <Button variant="secondary" onClick={clearAckError}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {ackError.message}
        </Alert>
      )}

      {error && (
        <Alert
          variant="error"
          title={pickLocale(uiLanguage, "Could not load reminders", "रिमाइंडर लोड नहीं हो सके")}
          actions={
            <Button variant="secondary" onClick={() => void handleRefresh()}>
              {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
            </Button>
          }
        >
          {error.message}
        </Alert>
      )}

      {loading && reminders.length === 0 ? (
        <LoadingState
          label={pickLocale(uiLanguage, "Loading reminders...", "रिमाइंडर लोड हो रहे हैं...")}
        />
      ) : filteredReminders.length === 0 ? (
        <EmptyState
          icon={<Bell size={22} />}
          title={
            reminders.length === 0
              ? t("reminders.empty")
              : pickLocale(
                  uiLanguage,
                  "No reminders match this filter",
                  "इस फ़िल्टर से कोई रिमाइंडर मेल नहीं खाता",
                )
          }
          description={
            reminders.length === 0
              ? pickLocale(
                  uiLanguage,
                  "Go to Home to create a reminder by voice, Wispr Flow, or text (for example, 'Remind me to take my medicine tomorrow at 8 AM').",
                  "आवाज़, Wispr Flow या टेक्स्ट से रिमाइंडर बनाने के लिए होम पर जाएं (उदा. 'कल सुबह 8 बजे दवाई लेने की याद दिलाना')।",
                )
              : pickLocale(
                  uiLanguage,
                  "Switch filters above to view other scheduled or acknowledged reminders.",
                  "अन्य निर्धारित या स्वीकृत रिमाइंडर देखने के लिए ऊपर फ़िल्टर बदलें।",
                )
          }
          actions={
            reminders.length === 0 ? (
              <Button variant="primary" onClick={onBackHome}>
                {pickLocale(uiLanguage, "Create a reminder on Home", "होम पर रिमाइंडर बनाएं")}
              </Button>
            ) : (
              <Button variant="secondary" onClick={() => setFilter("all")}>
                {pickLocale(uiLanguage, "Show all reminders", "सभी रिमाइंडर दिखाएं")}
              </Button>
            )
          }
        />
      ) : (
        <ul className={styles.list} aria-label={t("reminders.title")}>
          {filteredReminders.map((rem) => {
            const isDue = rem.status === "scheduled" && dueIdSet.has(rem.id);
            const isDelivered = rem.status === "delivered";
            const isCancelled = rem.status === "cancelled";
            const isAcking = acknowledgingIds.includes(rem.id);
            const linkedEvent = rem.linked_event_id ? eventsById[rem.linked_event_id] : undefined;
            const undoCandidate =
              !isCancelled && rem.status === "scheduled"
                ? eligibleByReminderId.get(rem.id) ??
                  (rem.action_id
                    ? eligibleUndo.find((item) => item.action_id === rem.action_id)
                    : undefined)
                : undefined;

            return (
              <li key={rem.id}>
                <Card variant={isDue ? "strong" : isCancelled ? "quiet" : "default"} className={styles.card}>
                  <div className={styles.topRow}>
                    <div className={styles.titleGroup}>
                      <h2 className={styles.title}>{rem.title}</h2>
                      <div className={styles.meta}>
                        {pickLocale(uiLanguage, "Scheduled for", "निर्धारित समय")}{" "}
                        {formatDateTime(parseUtcDate(rem.remind_at_utc), uiLanguage, displayTimezone)}{" "}
                        ({displayTimezone})
                        {rem.offset_minutes !== null && rem.offset_minutes !== undefined
                          ? ` · ${t("reminders.offsetMinutes", { minutes: rem.offset_minutes })}`
                          : ""}
                      </div>
                      {isDelivered && rem.delivered_at && (
                        <div className={styles.meta}>
                          {pickLocale(uiLanguage, "Acknowledged on", "स्वीकृत समय")}{" "}
                          {formatDateTime(
                            parseUtcDate(rem.delivered_at),
                            uiLanguage,
                            displayTimezone,
                          )}
                        </div>
                      )}
                    </div>

                    {isCancelled ? (
                      <StatusLabel variant="neutral">{t("reminders.statusCancelled")}</StatusLabel>
                    ) : isDelivered ? (
                      <StatusLabel variant="success">{t("reminders.statusDelivered")}</StatusLabel>
                    ) : isDue ? (
                      <StatusLabel variant="warning">
                        {pickLocale(uiLanguage, "Due now", "अभी देय")}
                      </StatusLabel>
                    ) : (
                      <StatusLabel variant="accent">{t("reminders.statusScheduled")}</StatusLabel>
                    )}
                  </div>

                  {rem.linked_event_id && (
                    <div className={styles.linkedNote}>
                      <Calendar size={14} aria-hidden="true" />
                      <span>
                        {t("reminders.linkedEvent", {
                          title: linkedEvent
                            ? `${linkedEvent.title} (${formatDateTime(
                                parseUtcDate(linkedEvent.start_at_utc),
                                uiLanguage,
                                displayTimezone,
                              )})`
                            : rem.linked_event_id,
                        })}
                      </span>
                    </div>
                  )}

                  {(rem.status === "scheduled" || undoCandidate) && !isCancelled && (
                    <div className={styles.actions}>
                      {rem.status === "scheduled" && (
                        <Button
                          variant={isDue ? "primary" : "secondary"}
                          loading={isAcking}
                          disabled={isAcking}
                          leadingIcon={<Check size={16} />}
                          aria-label={t("reminders.acknowledgeAria", { title: rem.title })}
                          onClick={() => void handleAcknowledge(rem.id)}
                        >
                          {pickLocale(uiLanguage, "Acknowledge reminder", t("reminders.acknowledge"))}
                        </Button>
                      )}
                      {undoCandidate && (
                        <Button
                          variant="secondary"
                          leadingIcon={<RotateCcw size={16} />}
                          aria-label={`${t("common.undo")}: ${rem.title}`}
                          onClick={() => setUndoTarget(undoCandidate)}
                        >
                          {t("common.undo")}
                        </Button>
                      )}
                    </div>
                  )}
                </Card>
              </li>
            );
          })}
        </ul>
      )}

      <UndoConfirmDialog
        target={undoTarget}
        onClose={() => setUndoTarget(null)}
        onResult={handleUndoResult}
      />
    </div>
  );
}
