import { Bell, Check } from "lucide-react";
import { useAccessibility } from "../../context/AccessibilityContext";
import { useDueReminders } from "../../context/DueRemindersContext";
import { formatDateTime } from "../../i18n";
import { parseUtcDate, resolveTimeZone } from "../../utils/planDiff";
import { Alert, Button } from "../ui";
import styles from "./DueReminderBanner.module.css";

export interface DueReminderBannerProps {
  onOpenReminders: () => void;
}

export function DueReminderBanner({ onOpenReminders }: DueReminderBannerProps) {
  const { dueReminders, acknowledgingIds, ackError, clearAckError, acknowledgeReminder } =
    useDueReminders();
  const { timezone, uiLanguage, t } = useAccessibility();
  const displayTimezone = resolveTimeZone(timezone);

  if (dueReminders.length === 0 && !ackError) {
    return null;
  }

  return (
    <section className={styles.region} aria-label={t("reminders.title")}>
      {ackError && (
        <Alert
          variant="error"
          title={
            uiLanguage === "hi"
              ? "रिमाइंडर स्वीकार नहीं किया जा सका"
              : "Could not acknowledge reminder"
          }
          actions={
            <Button variant="secondary" onClick={clearAckError}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {ackError.message}
        </Alert>
      )}
      {dueReminders.length > 0 && (
        <>
          <div className="sr-only" role="status" aria-live="polite">
            {dueReminders.length === 1
              ? uiLanguage === "hi"
                ? `1 देय रिमाइंडर: ${dueReminders[0].title}`
                : `1 due reminder: ${dueReminders[0].title}`
              : uiLanguage === "hi"
                ? `${dueReminders.length} देय रिमाइंडर स्वीकृति के लिए लंबित हैं।`
                : `${dueReminders.length} due reminders pending acknowledgement.`}
          </div>
          <Alert
            variant="warning"
            title={
              dueReminders.length === 1
                ? t("reminders.dueBannerSingle")
                : t("reminders.dueBannerMany", { count: dueReminders.length })
            }
            actions={
              <Button variant="secondary" onClick={onOpenReminders} leadingIcon={<Bell size={16} />}>
                {uiLanguage === "hi" ? "सभी रिमाइंडर देखें" : "View all reminders"}
              </Button>
            }
          >
            <ul className={styles.list}>
              {dueReminders.map((rem) => {
                const isAcking = acknowledgingIds.includes(rem.id);
                const formattedTime = formatDateTime(
                  parseUtcDate(rem.remind_at_utc),
                  uiLanguage,
                  displayTimezone,
                );
                return (
                  <li key={rem.id} className={styles.item}>
                    <div className={styles.itemInfo}>
                      <span className={styles.itemTitle}>{rem.title}</span>
                      <span className={styles.itemTime}>
                        {uiLanguage === "hi"
                          ? `देय: ${formattedTime} (${displayTimezone})`
                          : `Due ${formattedTime} (${displayTimezone})`}
                      </span>
                    </div>
                    <div className={styles.itemActions}>
                      <Button
                        variant="primary"
                        loading={isAcking}
                        disabled={isAcking}
                        leadingIcon={<Check size={16} />}
                        onClick={() => void acknowledgeReminder(rem.id)}
                      >
                        {t("reminders.acknowledge")}
                      </Button>
                    </div>
                  </li>
                );
              })}
            </ul>
          </Alert>
        </>
      )}
    </section>
  );
}
