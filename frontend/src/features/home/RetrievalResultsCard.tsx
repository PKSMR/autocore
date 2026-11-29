import { useState } from "react";
import { Download, Search, X } from "lucide-react";
import { ApiError, downloadCalendarIcsFromUrl, isSafeExternalActionUrl } from "../../api/client";
import { Alert, Button, Card, StatusLabel } from "../../components/ui";
import { formatDateTime } from "../../i18n";
import type { AssistantRetrievalItem, AssistantRetrievalPayload } from "../../types/autocore";
import { useHomeText } from "./homeLabels";
import styles from "./RetrievalResultsCard.module.css";

export interface RetrievalResultsCardProps {
  retrieval: AssistantRetrievalPayload | null;
  onClose: () => void;
}

function getRouteHashForItem(item: AssistantRetrievalItem, queryType: string): {
  hash: string;
  labelKey: "extra.openCalendar" | "extra.openTasks" | "extra.openReminders" | "extra.openHistory";
} {
  if (item.type === "calendar_event" || queryType === "calendar") {
    return { hash: "#/calendar", labelKey: "extra.openCalendar" };
  }
  if (item.type === "task" || queryType === "tasks") {
    return { hash: "#/tasks", labelKey: "extra.openTasks" };
  }
  if (item.type === "reminder" || queryType === "reminders") {
    return { hash: "#/reminders", labelKey: "extra.openReminders" };
  }
  return { hash: "#/history", labelKey: "extra.openHistory" };
}

export function RetrievalResultsCard({ retrieval, onClose }: RetrievalResultsCardProps) {
  const { t, tx, uiLanguage, timezone } = useHomeText();
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  if (!retrieval) return null;

  const summary =
    uiLanguage === "hi"
      ? retrieval.summary_hi || retrieval.summary_en
      : retrieval.summary_en || retrieval.summary_hi;

  const handleDownloadIcs = async (item: AssistantRetrievalItem) => {
    if (!item.ics_url || downloadingId === item.id) return;
    setDownloadingId(item.id);
    setDownloadError(null);
    try {
      await downloadCalendarIcsFromUrl(item.ics_url, `autocore-${item.id}.ics`);
    } catch (err) {
      setDownloadError(
        err instanceof ApiError ? err.message : tx("extra.icsDownloadFailedDefault"),
      );
    } finally {
      setDownloadingId((prev) => (prev === item.id ? null : prev));
    }
  };

  return (
    <Card variant="strong" className={styles.card}>
      <div className={styles.header}>
        <div className={styles.titleGroup}>
          <h2 className={styles.title}>
            <Search size={18} aria-hidden="true" style={{ display: "inline", marginRight: 8 }} />
            {t("route.retrievalTitle")}
          </h2>
          <p className={styles.summary}>
            {summary || t("route.retrievalCount", { count: retrieval.total_count })}
          </p>
        </div>
        <Button variant="quiet" onClick={onClose} leadingIcon={<X size={16} />}>
          {t("common.close")}
        </Button>
      </div>

      {downloadError && (
        <Alert variant="error" title={tx("extra.couldNotDownloadIcs")}>
          {downloadError}
        </Alert>
      )}

      {retrieval.items.length === 0 ? (
        <p className={styles.summary}>{t("route.retrievalEmpty")}</p>
      ) : (
        <ul className={styles.list}>
          {retrieval.items.map((item) => {
            const rawIso =
              (typeof item.start_at_utc === "string" && item.start_at_utc) ||
              (typeof item.due_at_utc === "string" && item.due_at_utc) ||
              (typeof item.remind_at_utc === "string" && item.remind_at_utc) ||
              (typeof item.created_at === "string" && item.created_at) ||
              null;
            const itemTz = typeof item.timezone === "string" ? item.timezone : timezone;
            const routeInfo = getRouteHashForItem(item, retrieval.query_type);

            return (
              <li key={item.id} className={styles.item}>
                <div className={styles.itemMain}>
                  <span className={styles.itemTitle}>
                    {item.title || item.summary || item.id}
                  </span>
                  {rawIso && (
                    <span className={styles.itemMeta}>
                      {formatDateTime(rawIso, uiLanguage, itemTz)}
                    </span>
                  )}
                  {typeof item.location === "string" && item.location && (
                    <span className={styles.itemMeta}>{item.location}</span>
                  )}
                </div>

                <div className={styles.itemActions}>
                  {item.status && <StatusLabel variant="neutral">{item.status}</StatusLabel>}
                  {isSafeExternalActionUrl(item.ics_url) && (
                    <Button
                      variant="secondary"
                      loading={downloadingId === item.id}
                      onClick={() => void handleDownloadIcs(item)}
                      leadingIcon={<Download size={16} />}
                    >
                      {t("calendar.downloadIcs")}
                    </Button>
                  )}
                  <a href={routeInfo.hash} className={styles.routeLink}>
                    {tx(routeInfo.labelKey)}
                  </a>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </Card>
  );
}
