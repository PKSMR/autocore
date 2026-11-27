import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Bell, Calendar, Check, Home, RefreshCw } from "lucide-react";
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
import type { CalendarEvent, ReminderItem } from "../../types/autocore";
import { formatLocalDateTime } from "../../utils/planDiff";
import routeStyles from "./RoutePage.module.css";
import styles from "./RemindersView.module.css";

type ReminderFilter = "all" | "due" | "scheduled" | "delivered";

export function RemindersView({ onBackHome }: { onBackHome: () => void }) {
  const { timezone } = useAccessibility();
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
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [filter, setFilter] = useState<ReminderFilter>("all");
  const controllerRef = useRef<AbortController | null>(null);

  const loadReminders = useCallback(async () => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setLoading(true);
    setError(null);

    try {
      const [remList, eventList] = await Promise.all([
        autoCoreApi.listReminders(controller.signal),
        autoCoreApi.listCalendarEvents(100, controller.signal).catch(() => [] as CalendarEvent[]),
      ]);
      if (controller.signal.aborted) return;

      const evMap: Record<string, CalendarEvent> = {};
      for (const ev of eventList) {
        evMap[ev.id] = ev;
      }
      setEventsById(evMap);
      setReminders(remList);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr =
        err instanceof ApiError
          ? err
          : new ApiError({
              status: 0,
              code: "NETWORK_ERROR",
              message: "Could not load reminders from the AutoCore backend.",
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
  }, []);

  useEffect(() => {
    void loadReminders();
    return () => {
      controllerRef.current?.abort();
    };
  }, [loadReminders]);

  const dueIdSet = useMemo(() => new Set(dueReminders.map((r) => r.id)), [dueReminders]);

  const handleAcknowledge = async (reminderId: string) => {
    const updated = await acknowledgeReminder(reminderId);
    if (updated) {
      setReminders((prev) => prev.map((r) => (r.id === reminderId ? updated : r)));
    }
  };

  const handleRefresh = async () => {
    await Promise.all([loadReminders(), refreshDueReminders()]);
  };

  const counts = useMemo(() => {
    const due = reminders.filter((r) => r.status === "scheduled" && dueIdSet.has(r.id)).length;
    const scheduled = reminders.filter((r) => r.status === "scheduled").length;
    const delivered = reminders.filter((r) => r.status === "delivered").length;
    return { all: reminders.length, due, scheduled, delivered };
  }, [dueIdSet, reminders]);

  const filteredReminders = useMemo(() => {
    return reminders.filter((r) => {
      if (filter === "due") return r.status === "scheduled" && dueIdSet.has(r.id);
      if (filter === "scheduled") return r.status === "scheduled";
      if (filter === "delivered") return r.status === "delivered";
      return true;
    });
  }, [dueIdSet, filter, reminders]);

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.topBar}>
        <div className={routeStyles.header}>
          <h1 className={`display-section ${routeStyles.title}`}>REMINDERS</h1>
          <p className={routeStyles.subtitle}>
            View scheduled, due, and acknowledged reminders. Reminder alerts require AutoCore to
            remain open; background operating-system push notifications when closed are not
            promised.
          </p>
        </div>

        <div className={routeStyles.headerActions}>
          <Button variant="primary" leadingIcon={<Home size={16} />} onClick={onBackHome}>
            Create reminder on Home
          </Button>
          <Button
            variant="secondary"
            loading={loading}
            leadingIcon={<RefreshCw size={16} />}
            onClick={() => void handleRefresh()}
          >
            Refresh
          </Button>
        </div>
      </header>

      <div className={styles.toolbar}>
        <div className={styles.filterRow} role="group" aria-label="Filter reminders">
          {(
            [
              { id: "all", label: `All (${counts.all})` },
              { id: "due", label: `Due now (${counts.due})` },
              { id: "scheduled", label: `Scheduled (${counts.scheduled})` },
              { id: "delivered", label: `Acknowledged (${counts.delivered})` },
            ] as const
          ).map((tab) => (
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

      {ackError && (
        <Alert
          variant="error"
          title="Could not acknowledge reminder"
          actions={
            <Button variant="secondary" onClick={clearAckError}>
              Dismiss
            </Button>
          }
        >
          {ackError.message}
        </Alert>
      )}

      {error && (
        <Alert
          variant="error"
          title="Could not load reminders"
          actions={
            <Button variant="secondary" onClick={() => void handleRefresh()}>
              Try again
            </Button>
          }
        >
          {error.message}
        </Alert>
      )}

      {loading && reminders.length === 0 ? (
        <LoadingState label="Loading reminders..." />
      ) : filteredReminders.length === 0 ? (
        <EmptyState
          icon={<Bell size={22} />}
          title={
            reminders.length === 0
              ? "No reminders yet"
              : "No reminders match this filter"
          }
          description={
            reminders.length === 0
              ? "Go to Home to create a reminder by voice, Wispr Flow, or text (for example, 'Remind me to take my medicine tomorrow at 8 AM')."
              : "Switch filters above to view other scheduled or acknowledged reminders."
          }
          actions={
            reminders.length === 0 ? (
              <Button variant="primary" onClick={onBackHome}>
                Create a reminder on Home
              </Button>
            ) : (
              <Button variant="secondary" onClick={() => setFilter("all")}>
                Show all reminders
              </Button>
            )
          }
        />
      ) : (
        <ul className={styles.list} aria-label="Reminders list">
          {filteredReminders.map((rem) => {
            const isDue = rem.status === "scheduled" && dueIdSet.has(rem.id);
            const isDelivered = rem.status === "delivered";
            const isAcking = acknowledgingIds.includes(rem.id);
            const linkedEvent = rem.linked_event_id ? eventsById[rem.linked_event_id] : undefined;

            return (
              <li key={rem.id}>
                <Card variant={isDue ? "strong" : "default"} className={styles.card}>
                  <div className={styles.topRow}>
                    <div className={styles.titleGroup}>
                      <h2 className={styles.title}>{rem.title}</h2>
                      <div className={styles.meta}>
                        Scheduled for {formatLocalDateTime(rem.remind_at_utc, timezone)} (
                        {timezone})
                        {rem.offset_minutes !== null && rem.offset_minutes !== undefined
                          ? ` · ${rem.offset_minutes} min before event`
                          : ""}
                      </div>
                      {isDelivered && rem.delivered_at && (
                        <div className={styles.meta}>
                          Acknowledged on {formatLocalDateTime(rem.delivered_at, timezone)}
                        </div>
                      )}
                    </div>

                    {isDelivered ? (
                      <StatusLabel variant="success">Acknowledged</StatusLabel>
                    ) : isDue ? (
                      <StatusLabel variant="warning">Due now</StatusLabel>
                    ) : (
                      <StatusLabel variant="accent">Scheduled</StatusLabel>
                    )}
                  </div>

                  {rem.linked_event_id && (
                    <div className={styles.linkedNote}>
                      <Calendar size={14} aria-hidden="true" />
                      <span>
                        Linked event:{" "}
                        {linkedEvent
                          ? `${linkedEvent.title} (${formatLocalDateTime(linkedEvent.start_at_utc, timezone)})`
                          : rem.linked_event_id}
                      </span>
                    </div>
                  )}

                  {rem.status === "scheduled" && (
                    <div className={styles.actions}>
                      <Button
                        variant={isDue ? "primary" : "secondary"}
                        loading={isAcking}
                        disabled={isAcking}
                        leadingIcon={<Check size={16} />}
                        onClick={() => void handleAcknowledge(rem.id)}
                      >
                        Acknowledge reminder
                      </Button>
                    </div>
                  )}
                </Card>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
