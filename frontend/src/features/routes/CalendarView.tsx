import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { Calendar, Clock, Download, Globe, MapPin, RefreshCw } from "lucide-react";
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
} from "../../components/ui";
import { useAccessibility } from "../../context/AccessibilityContext";
import type { CalendarEvent } from "../../types/autocore";
import { formatLocalDateTime, parseUtcDate, resolveTimeZone } from "../../utils/planDiff";
import routeStyles from "./RoutePage.module.css";
import styles from "./CalendarView.module.css";

interface DateGroup {
  dateKey: string;
  dateLabel: string;
  events: CalendarEvent[];
}

function getLocalDateKey(iso: string, timezone: string): string {
  const dt = parseUtcDate(iso);
  if (Number.isNaN(dt.getTime())) return "unknown";
  const tz = resolveTimeZone(timezone);
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      timeZone: tz,
    }).formatToParts(dt);
    const year = parts.find((p) => p.type === "year")?.value ?? "";
    const month = parts.find((p) => p.type === "month")?.value ?? "";
    const day = parts.find((p) => p.type === "day")?.value ?? "";
    return year && month && day ? `${year}-${month}-${day}` : "unknown";
  } catch {
    return iso.slice(0, 10) || "unknown";
  }
}

function formatDateGroupHeading(iso: string, timezone: string): string {
  const dt = parseUtcDate(iso);
  if (Number.isNaN(dt.getTime())) return "Unscheduled date";
  const tz = resolveTimeZone(timezone);
  try {
    return new Intl.DateTimeFormat("en-IN", {
      weekday: "long",
      day: "numeric",
      month: "short",
      year: "numeric",
      timeZone: tz,
    }).format(dt);
  } catch {
    return iso.slice(0, 10);
  }
}

function formatTimeOnly(iso: string, timezone: string): string {
  const dt = parseUtcDate(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const tz = resolveTimeZone(timezone);
  try {
    return new Intl.DateTimeFormat("en-IN", {
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
      timeZone: tz,
    }).format(dt);
  } catch {
    return iso;
  }
}

function formatEventTimeRange(startIso: string, endIso: string, timezone: string): string {
  const tz = resolveTimeZone(timezone);
  const startKey = getLocalDateKey(startIso, tz);
  const endKey = getLocalDateKey(endIso, tz);
  const startTime = formatTimeOnly(startIso, tz);
  if (startKey === endKey) {
    const endTime = formatTimeOnly(endIso, tz);
    return `${startTime} – ${endTime}`;
  }
  return `${startTime} – ${formatLocalDateTime(endIso, tz)}`;
}

function sortEventsChronologically(events: CalendarEvent[]): CalendarEvent[] {
  return [...events].sort((a, b) => {
    const aStart = parseUtcDate(a.start_at_utc).getTime();
    const bStart = parseUtcDate(b.start_at_utc).getTime();
    if (!Number.isNaN(aStart) && !Number.isNaN(bStart) && aStart !== bStart) {
      return aStart - bStart;
    }
    const aEnd = parseUtcDate(a.end_at_utc).getTime();
    const bEnd = parseUtcDate(b.end_at_utc).getTime();
    if (!Number.isNaN(aEnd) && !Number.isNaN(bEnd) && aEnd !== bEnd) {
      return aEnd - bEnd;
    }
    return a.id.localeCompare(b.id);
  });
}

function groupEventsByDate(events: CalendarEvent[], timezone: string): DateGroup[] {
  const groups = new Map<string, DateGroup>();
  for (const event of events) {
    const dateKey = getLocalDateKey(event.start_at_utc, timezone);
    const existing = groups.get(dateKey);
    if (existing) {
      existing.events.push(event);
    } else {
      groups.set(dateKey, {
        dateKey,
        dateLabel: formatDateGroupHeading(event.start_at_utc, timezone),
        events: [event],
      });
    }
  }
  return Array.from(groups.values());
}

function getEventTimingState(
  event: CalendarEvent,
  nowMs: number,
): "upcoming" | "in_progress" | "previous" {
  const startMs = parseUtcDate(event.start_at_utc).getTime();
  const endMs = parseUtcDate(event.end_at_utc).getTime();
  const boundaryMs = !Number.isNaN(endMs) ? endMs : startMs;
  if (!Number.isNaN(boundaryMs) && boundaryMs < nowMs) {
    return "previous";
  }
  if (!Number.isNaN(startMs) && startMs <= nowMs) {
    return "in_progress";
  }
  return "upcoming";
}

function toApiError(err: unknown, fallbackMessage: string): ApiError {
  if (err instanceof ApiError) return err;
  return new ApiError({
    status: 0,
    code: "NETWORK_ERROR",
    message: err instanceof Error && err.message ? err.message : fallbackMessage,
    recoverable: true,
  });
}

export function CalendarView({ onBackHome }: { onBackHome: () => void }) {
  const { timezone } = useAccessibility();
  const displayTimezone = resolveTimeZone(timezone);

  const [events, setEvents] = useState<CalendarEvent[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [referenceNowMs, setReferenceNowMs] = useState<number>(() => Date.now());

  const [selectedEventSummary, setSelectedEventSummary] = useState<CalendarEvent | null>(null);
  const [detailEvent, setDetailEvent] = useState<CalendarEvent | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [detailError, setDetailError] = useState<ApiError | null>(null);
  const [downloadingEventId, setDownloadingEventId] = useState<string | null>(null);
  const [icsDownloadError, setIcsDownloadError] = useState<string | null>(null);

  const listControllerRef = useRef<AbortController | null>(null);
  const detailControllerRef = useRef<AbortController | null>(null);

  const loadEvents = useCallback(async () => {
    listControllerRef.current?.abort();
    const controller = new AbortController();
    listControllerRef.current = controller;
    setLoading(true);
    setError(null);

    try {
      const data = await autoCoreApi.listCalendarEvents(50, controller.signal);
      if (controller.signal.aborted) return;
      setEvents(sortEventsChronologically(data));
      setReferenceNowMs(Date.now());
      setError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(err, "Unable to load calendar events.");
      if (!apiErr.isAborted) {
        setError(apiErr);
      }
    } finally {
      if (listControllerRef.current === controller) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadEvents();
    return () => {
      listControllerRef.current?.abort();
      detailControllerRef.current?.abort();
    };
  }, [loadEvents]);

  const loadEventDetails = useCallback(async (event: CalendarEvent) => {
    detailControllerRef.current?.abort();
    const controller = new AbortController();
    detailControllerRef.current = controller;

    setSelectedEventSummary(event);
    setDetailEvent(null);
    setDetailLoading(true);
    setDetailError(null);

    try {
      const fullEvent = await autoCoreApi.getCalendarEvent(event.id, controller.signal);
      if (controller.signal.aborted) return;
      setDetailEvent(fullEvent);
      setDetailError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(err, "Unable to load event details.");
      if (!apiErr.isAborted) {
        setDetailError(apiErr);
      }
    } finally {
      if (detailControllerRef.current === controller) {
        setDetailLoading(false);
      }
    }
  }, []);

  const closeDetailDialog = useCallback(() => {
    detailControllerRef.current?.abort();
    setSelectedEventSummary(null);
    setDetailEvent(null);
    setDetailError(null);
    setDetailLoading(false);
    setIcsDownloadError(null);
  }, []);

  const handleDownloadIcs = useCallback(
    async (
      event: MouseEvent<HTMLAnchorElement>,
      eventId: string,
      icsUrl: string,
      filename: string,
    ) => {
      event.preventDefault();
      if (downloadingEventId === eventId) return;
      setDownloadingEventId(eventId);
      setIcsDownloadError(null);
      try {
        await downloadCalendarIcsFromUrl(icsUrl, filename);
      } catch (err) {
        const apiErr = toApiError(err, "Unable to download the .ics calendar file.");
        setIcsDownloadError(apiErr.message);
      } finally {
        setDownloadingEventId((prev) => (prev === eventId ? null : prev));
      }
    },
    [downloadingEventId],
  );

  const { upcomingGroups, previousGroups, upcomingCount, previousCount } = useMemo(() => {
    const sorted = sortEventsChronologically(events);
    const upcoming: CalendarEvent[] = [];
    const previous: CalendarEvent[] = [];

    for (const ev of sorted) {
      if (getEventTimingState(ev, referenceNowMs) === "previous") {
        previous.push(ev);
      } else {
        upcoming.push(ev);
      }
    }

    return {
      upcomingGroups: groupEventsByDate(upcoming, displayTimezone),
      previousGroups: groupEventsByDate(previous, displayTimezone),
      upcomingCount: upcoming.length,
      previousCount: previous.length,
    };
  }, [events, referenceNowMs, displayTimezone]);

  const activeDetailEvent = detailEvent ?? selectedEventSummary;
  const detailIcsUrl = activeDetailEvent ? getCalendarIcsDownloadUrl(activeDetailEvent.id) : null;
  const safeDetailIcsUrl = isSafeExternalActionUrl(detailIcsUrl) ? detailIcsUrl : null;

  const renderEventCard = (event: CalendarEvent) => {
    const timingState = getEventTimingState(event, referenceNowMs);
    const icsUrl = getCalendarIcsDownloadUrl(event.id);
    const safeIcsUrl = isSafeExternalActionUrl(icsUrl) ? icsUrl : null;
    const timeRange = formatEventTimeRange(event.start_at_utc, event.end_at_utc, displayTimezone);

    return (
      <li key={event.id}>
        <Card
          variant={timingState === "previous" ? "quiet" : "strong"}
          className={[
            styles.eventCard,
            timingState === "previous" ? styles.previousCard : "",
          ]
            .filter(Boolean)
            .join(" ")}
        >
          <div className={styles.eventHeader}>
            <div className={styles.eventTitleBlock}>
              <h4 className={styles.eventTitle}>{event.title}</h4>
              <p className={styles.eventTime}>
                <Clock size={16} aria-hidden="true" />
                <span>{timeRange}</span>
                <span>
                  (<span className="sr-only">Timezone </span>
                  {displayTimezone})
                </span>
              </p>
            </div>

            {timingState === "previous" ? (
              <StatusLabel variant="neutral">Previous</StatusLabel>
            ) : timingState === "in_progress" ? (
              <StatusLabel variant="accent">Happening now</StatusLabel>
            ) : (
              <StatusLabel variant="success">Upcoming</StatusLabel>
            )}
          </div>

          {event.location && event.location.trim() && (
            <p className={styles.eventDetailLine}>
              <MapPin size={16} className={styles.inlineIcon} aria-hidden="true" />
              <span>{event.location}</span>
            </p>
          )}

          {event.description && event.description.trim() && (
            <p className={styles.eventDescription}>{event.description}</p>
          )}

          <div className={styles.eventActions}>
            <Button
              variant="secondary"
              aria-label={`View details: ${event.title}`}
              onClick={() => void loadEventDetails(event)}
            >
              View details
            </Button>

            {safeIcsUrl && (
              <a
                href={safeIcsUrl}
                download={`autocore-${event.id}.ics`}
                aria-busy={downloadingEventId === event.id || undefined}
                className={styles.icsLink}
                aria-label={`Download .ics: ${event.title}`}
                onClick={(e) =>
                  void handleDownloadIcs(e, event.id, safeIcsUrl, `autocore-${event.id}.ics`)
                }
              >
                <Download size={16} aria-hidden="true" />
                <span>{downloadingEventId === event.id ? "Downloading .ics…" : "Download .ics"}</span>
              </a>
            )}
          </div>
        </Card>
      </li>
    );
  };

  const renderDateGroups = (groups: DateGroup[]) => (
    <div className={styles.dateGroups}>
      {groups.map((group) => (
        <div key={group.dateKey} className={styles.dateGroup}>
          <h3 className={styles.dateHeading}>{group.dateLabel}</h3>
          <ul className={styles.eventList}>{group.events.map(renderEventCard)}</ul>
        </div>
      ))}
    </div>
  );

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.topBar}>
        <div className={routeStyles.header}>
          <h1 className={`display-section ${routeStyles.title}`}>CALENDAR</h1>
          <p className={routeStyles.subtitle}>
            Review your locally saved agenda and download .ics files for external calendar apps.
          </p>
        </div>

        <div className={routeStyles.headerActions}>
          <Button variant="primary" onClick={onBackHome}>
            Create event on Home
          </Button>
          <Button
            variant="secondary"
            loading={loading}
            leadingIcon={<RefreshCw size={16} />}
            onClick={() => void loadEvents()}
          >
            Refresh
          </Button>
        </div>
      </header>

      <Alert variant="info" title="Local calendar storage">
        Events are stored locally in AutoCore and can be exported as .ics files to open in another
        calendar app. AutoCore does not sync directly with Google Calendar or Outlook.
      </Alert>

      <div className={styles.metaRow}>
        <span className={styles.timezoneLabel}>
          <Globe size={16} aria-hidden="true" />
          <span>
            Times shown in <strong>{displayTimezone}</strong>
          </span>
        </span>
        {!loading && !error && (
          <span className={styles.sectionCount}>
            {events.length} {events.length === 1 ? "event" : "events"}
          </span>
        )}
      </div>

      {loading && events.length === 0 ? (
        <LoadingState label="Loading calendar events…" />
      ) : error && events.length === 0 ? (
        <Alert
          variant="error"
          title="Could not load calendar events"
          actions={
            <>
              <Button variant="secondary" onClick={() => void loadEvents()}>
                Try again
              </Button>
              <Button variant="quiet" onClick={onBackHome}>
                Return to Home
              </Button>
            </>
          }
        >
          <p>{error.message}</p>
          {error.recoveryHint && <p>{error.recoveryHint}</p>}
        </Alert>
      ) : (
        <>
          {error && (
            <Alert
              variant="error"
              title="Could not refresh calendar events"
              actions={
                <Button variant="secondary" onClick={() => void loadEvents()}>
                  Try again
                </Button>
              }
            >
              {error.message}
            </Alert>
          )}

          {icsDownloadError && selectedEventSummary === null && (
            <Alert
              variant="error"
              title="Could not download .ics file"
              actions={
                <Button variant="quiet" onClick={() => setIcsDownloadError(null)}>
                  Dismiss
                </Button>
              }
            >
              {icsDownloadError}
            </Alert>
          )}

          {events.length === 0 ? (
            <EmptyState
              icon={<Calendar size={22} />}
              title="No calendar events yet"
              description="Events scheduled from your commands on Home will appear here in chronological order with .ics export links."
              actions={
                <Button variant="primary" onClick={onBackHome}>
                  Create event on Home
                </Button>
              }
            />
          ) : (
            <div className={styles.sections}>
              {upcomingGroups.length > 0 && (
                <section aria-labelledby="calendar-upcoming-heading" className={styles.agendaSection}>
                  <div className={styles.sectionHeader}>
                    <h2 id="calendar-upcoming-heading" className={styles.sectionHeading}>
                      Upcoming events
                    </h2>
                    <span className={styles.sectionCount}>{upcomingCount}</span>
                  </div>
                  {renderDateGroups(upcomingGroups)}
                </section>
              )}

              {previousGroups.length > 0 && (
                <section aria-labelledby="calendar-previous-heading" className={styles.agendaSection}>
                  <div className={styles.sectionHeader}>
                    <h2 id="calendar-previous-heading" className={styles.sectionHeading}>
                      Previous events
                    </h2>
                    <span className={styles.sectionCount}>{previousCount}</span>
                  </div>
                  {renderDateGroups(previousGroups)}
                </section>
              )}
            </div>
          )}
        </>
      )}

      <Dialog
        open={selectedEventSummary !== null}
        onClose={closeDetailDialog}
        title={activeDetailEvent?.title ?? "Event details"}
        footer={
          <>
            {safeDetailIcsUrl && activeDetailEvent && (
              <a
                href={safeDetailIcsUrl}
                download={`autocore-${activeDetailEvent.id}.ics`}
                aria-busy={downloadingEventId === activeDetailEvent.id || undefined}
                className={`${styles.icsLink} ${styles.icsPrimary}`}
                aria-label={`Download .ics file for ${activeDetailEvent.title}`}
                onClick={(e) =>
                  void handleDownloadIcs(
                    e,
                    activeDetailEvent.id,
                    safeDetailIcsUrl,
                    `autocore-${activeDetailEvent.id}.ics`,
                  )
                }
              >
                <Download size={16} aria-hidden="true" />
                <span>
                  {downloadingEventId === activeDetailEvent.id
                    ? "Downloading .ics…"
                    : "Download .ics"}
                </span>
              </a>
            )}
            <Button variant="secondary" onClick={closeDetailDialog}>
              Close
            </Button>
          </>
        }
      >
        {icsDownloadError && (
          <Alert variant="error" title="Could not download .ics file">
            {icsDownloadError}
          </Alert>
        )}
        {detailLoading ? (
          <LoadingState label="Loading event details…" />
        ) : detailError ? (
          <Alert
            variant="error"
            title="Could not load event details"
            actions={
              selectedEventSummary && (
                <Button
                  variant="secondary"
                  onClick={() => void loadEventDetails(selectedEventSummary)}
                >
                  Try again
                </Button>
              )
            }
          >
            {detailError.message}
          </Alert>
        ) : detailEvent ? (
          <dl className={styles.detailList}>
            <div className={styles.detailItem}>
              <dt className={styles.detailTerm}>Starts</dt>
              <dd className={styles.detailValue}>
                {formatLocalDateTime(detailEvent.start_at_utc, displayTimezone)}
              </dd>
            </div>
            <div className={styles.detailItem}>
              <dt className={styles.detailTerm}>Ends</dt>
              <dd className={styles.detailValue}>
                {formatLocalDateTime(detailEvent.end_at_utc, displayTimezone)}
              </dd>
            </div>
            <div className={styles.detailItem}>
              <dt className={styles.detailTerm}>Display timezone</dt>
              <dd className={styles.detailValue}>
                {displayTimezone}
                {detailEvent.timezone && detailEvent.timezone !== displayTimezone
                  ? ` (event created in ${detailEvent.timezone})`
                  : ""}
              </dd>
            </div>
            {detailEvent.location && detailEvent.location.trim() && (
              <div className={styles.detailItem}>
                <dt className={styles.detailTerm}>Location</dt>
                <dd className={styles.detailValue}>{detailEvent.location}</dd>
              </div>
            )}
            {detailEvent.description && detailEvent.description.trim() && (
              <div className={styles.detailItem}>
                <dt className={styles.detailTerm}>Description</dt>
                <dd className={styles.detailValue}>{detailEvent.description}</dd>
              </div>
            )}
            <div className={styles.detailItem}>
              <dt className={styles.detailTerm}>Calendar reference</dt>
              <dd className={styles.detailMeta}>UID: {detailEvent.ics_uid}</dd>
            </div>
          </dl>
        ) : null}
      </Dialog>
    </div>
  );
}
