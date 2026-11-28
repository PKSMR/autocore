import { RefreshCw, Volume2, VolumeX, X } from "lucide-react";
import type { ApiError } from "../../api/client";
import { Alert, Button, Card, LoadingState, StatusLabel } from "../../components/ui";
import { formatDateTime } from "../../i18n";
import type { DailyBriefingResponse } from "../../types/autocore";
import { useHomeText } from "./homeLabels";
import styles from "./DailyBriefingCard.module.css";

export interface DailyBriefingCardProps {
  briefing: DailyBriefingResponse | null;
  loading: boolean;
  error: ApiError | null;
  isSpeaking: boolean;
  speechSupported: boolean;
  speechNotice: string | null;
  onRefresh: () => void;
  onSpeak: (text: string) => void;
  onStopSpeaking: () => void;
  onClose: () => void;
}

export function DailyBriefingCard({
  briefing,
  loading,
  error,
  isSpeaking,
  speechSupported,
  speechNotice,
  onRefresh,
  onSpeak,
  onStopSpeaking,
  onClose,
}: DailyBriefingCardProps) {
  const { t, tx, uiLanguage, timezone } = useHomeText();

  if (!briefing && !loading && !error) {
    return null;
  }

  const effectiveSummary = briefing
    ? uiLanguage === "hi"
      ? briefing.summary_hi || briefing.summary
      : briefing.summary_en || briefing.summary
    : "";

  const isEmpty =
    briefing &&
    briefing.appointments_today.length === 0 &&
    !briefing.next_upcoming_event &&
    briefing.due_tasks.length === 0 &&
    briefing.reminders.length === 0;

  return (
    <Card variant="strong" className={styles.card}>
      <div className={styles.header}>
        <div className={styles.titleGroup}>
          <h2 className={styles.title}>{t("briefing.title")}</h2>
          <p className={styles.subtitle}>
            {t("briefing.subtitle", { timezone: briefing?.timezone ?? timezone })}
          </p>
        </div>
        <div className={styles.controls}>
          {effectiveSummary &&
            (isSpeaking ? (
              <Button
                variant="secondary"
                onClick={onStopSpeaking}
                leadingIcon={<VolumeX size={16} />}
              >
                {t("speech.stopSpeaking")}
              </Button>
            ) : (
              <Button
                variant="secondary"
                disabled={!speechSupported}
                onClick={() => onSpeak(effectiveSummary)}
                leadingIcon={<Volume2 size={16} />}
              >
                {t("briefing.speak")}
              </Button>
            ))}
          <Button
            variant="secondary"
            loading={loading}
            onClick={onRefresh}
            leadingIcon={<RefreshCw size={16} />}
          >
            {t("briefing.refresh")}
          </Button>
          <Button variant="quiet" onClick={onClose} leadingIcon={<X size={16} />}>
            {t("common.close")}
          </Button>
        </div>
      </div>

      {loading && !briefing && <LoadingState label={tx("extra.briefingLoading")} />}

      {error && (
        <Alert variant="warning" title={t("briefing.title")}>
          {error.message}
        </Alert>
      )}

      {speechNotice && (
        <p className={styles.speechNotice} role="status" aria-live="polite">
          {speechNotice}
        </p>
      )}

      {briefing && (
        <>
          <p
            className={styles.summary}
            lang={uiLanguage === "hi" ? "hi" : undefined}
          >
            {effectiveSummary}
          </p>

          {isEmpty ? (
            <p className={styles.subtitle}>{t("briefing.empty")}</p>
          ) : (
            <div className={styles.grid}>
              {briefing.next_upcoming_event && (
                <section className={styles.section} aria-label={t("briefing.nextEvent")}>
                  <div className={styles.sectionHeader}>
                    <h3 className={styles.sectionTitle}>{t("briefing.nextEvent")}</h3>
                    <a href="#/calendar" className={styles.routeLink}>
                      {tx("extra.openCalendar")}
                    </a>
                  </div>
                  <div className={styles.item}>
                    <span>{briefing.next_upcoming_event.title}</span>
                    <span className={styles.meta}>
                      {formatDateTime(
                        briefing.next_upcoming_event.start_at_utc,
                        uiLanguage,
                        briefing.timezone,
                      )}
                    </span>
                  </div>
                </section>
              )}

              <section className={styles.section} aria-label={t("briefing.appointmentsToday")}>
                <div className={styles.sectionHeader}>
                  <h3 className={styles.sectionTitle}>
                    {t("briefing.appointmentsToday")} ({briefing.appointments_today.length})
                  </h3>
                  <a href="#/calendar" className={styles.routeLink}>
                    {tx("extra.openCalendar")}
                  </a>
                </div>
                {briefing.appointments_today.length > 0 && (
                  <ul className={styles.list}>
                    {briefing.appointments_today.map((ev) => (
                      <li key={ev.id} className={styles.item}>
                        <span>{ev.title}</span>
                        <span className={styles.meta}>
                          {formatDateTime(ev.start_at_utc, uiLanguage, briefing.timezone)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className={styles.section} aria-label={t("briefing.dueTasks")}>
                <div className={styles.sectionHeader}>
                  <h3 className={styles.sectionTitle}>
                    {t("briefing.dueTasks")} ({briefing.due_tasks.length})
                  </h3>
                  <a href="#/tasks" className={styles.routeLink}>
                    {tx("extra.openTasks")}
                  </a>
                </div>
                {briefing.due_tasks.length > 0 && (
                  <ul className={styles.list}>
                    {briefing.due_tasks.map((task) => (
                      <li key={task.id} className={styles.item}>
                        <span>{task.title}</span>
                        {task.is_overdue && (
                          <StatusLabel variant="warning">
                            {t("briefing.overdueBadge")}
                          </StatusLabel>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              <section className={styles.section} aria-label={t("briefing.reminders")}>
                <div className={styles.sectionHeader}>
                  <h3 className={styles.sectionTitle}>
                    {t("briefing.reminders")} ({briefing.reminders.length})
                  </h3>
                  <a href="#/reminders" className={styles.routeLink}>
                    {tx("extra.openReminders")}
                  </a>
                </div>
                {briefing.reminders.length > 0 && (
                  <ul className={styles.list}>
                    {briefing.reminders.map((rem) => (
                      <li key={rem.id} className={styles.item}>
                        <span>{rem.title}</span>
                        <span className={styles.meta}>
                          {formatDateTime(rem.remind_at_utc, uiLanguage, briefing.timezone)}
                          {rem.is_overdue ? ` · ${t("briefing.overdueBadge")}` : ""}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </div>
          )}
        </>
      )}
    </Card>
  );
}
