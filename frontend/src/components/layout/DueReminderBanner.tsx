import { Bell, Check } from "lucide-react";
import { useAccessibility } from "../../context/AccessibilityContext";
import { useDueReminders } from "../../context/DueRemindersContext";
import { formatLocalDateTime } from "../../utils/planDiff";
import { Alert, Button } from "../ui";
import styles from "./DueReminderBanner.module.css";

export interface DueReminderBannerProps {
  onOpenReminders: () => void;
}

export function DueReminderBanner({ onOpenReminders }: DueReminderBannerProps) {
  const { dueReminders, acknowledgingIds, ackError, clearAckError, acknowledgeReminder } =
    useDueReminders();
  const { timezone } = useAccessibility();

  if (dueReminders.length === 0 && !ackError) {
    return null;
  }

  return (
    <section className={styles.region} aria-label="Due reminders">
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
      {dueReminders.length > 0 && (
        <>
          <div className="sr-only" role="status" aria-live="polite">
            {dueReminders.length === 1
              ? `1 due reminder: ${dueReminders[0].title}`
              : `${dueReminders.length} due reminders pending acknowledgement.`}
          </div>
          <Alert
            variant="warning"
            title={
              dueReminders.length === 1
                ? "1 due reminder"
                : `${dueReminders.length} due reminders`
            }
            actions={
              <Button variant="secondary" onClick={onOpenReminders} leadingIcon={<Bell size={16} />}>
                View all reminders
              </Button>
            }
          >
            <ul className={styles.list}>
              {dueReminders.map((rem) => {
                const isAcking = acknowledgingIds.includes(rem.id);
                return (
                  <li key={rem.id} className={styles.item}>
                    <div className={styles.itemInfo}>
                      <span className={styles.itemTitle}>{rem.title}</span>
                      <span className={styles.itemTime}>
                        Due {formatLocalDateTime(rem.remind_at_utc, timezone)} ({timezone})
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
                        Acknowledge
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
