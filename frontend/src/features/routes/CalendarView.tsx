import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { Calendar, Clock, Download, Globe, MapPin, RefreshCw, RotateCcw } from "lucide-react";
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
import { formatDateTime, pluralize, type UiLocale } from "../../i18n";
import type {
  CalendarEvent,
  UndoEligibleTargetResponse,
  UndoExecuteResponse,
} from "../../types/autocore";
import { parseUtcDate, resolveTimeZone } from "../../utils/planDiff";
import { pickLocale, UndoConfirmDialog } from "./UndoConfirmDialog";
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

function formatDateGroupHeading(iso: string, timezone: string, locale: UiLocale): string {
  const dt = parseUtcDate(iso);
  if (Number.isNaN(dt.getTime())) {
    return pickLocale(locale, "Unscheduled date", "अनिर्धारित तिथि");
  }
  const tz = resolveTimeZone(timezone);
  const intlLocale = locale === "hi" ? "hi-IN" : "en-IN";
  try {
    return new Intl.DateTimeFormat(intlLocale, {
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

function formatTimeOnly(iso: string, timezone: string, locale: UiLocale): string {
  const dt = parseUtcDate(iso);
  if (Number.isNaN(dt.getTime())) return iso;
  const tz = resolveTimeZone(timezone);
  const intlLocale = locale === "hi" ? "hi-IN" : "en-IN";
  try {
    return new Intl.DateTimeFormat(intlLocale, {
      hour: "numeric",
      minute: "2-digit",
      hour12: true,
      timeZone: tz,
    }).format(dt);
  } catch {
    return iso;
  }
}

function formatEventTimeRange(
  startIso: string,
  endIso: string,
  timezone: string,
  locale: UiLocale,
): string {
  const tz = resolveTimeZone(timezone);
  const startKey = getLocalDateKey(startIso, tz);
  const endKey = getLocalDateKey(endIso, tz);
  const startTime = formatTimeOnly(startIso, tz, locale);
  if (startKey === endKey) {
    const endTime = formatTimeOnly(endIso, tz, locale);
    return `${startTime} – ${endTime}`;
  }
  return `${startTime} – ${formatDateTime(parseUtcDate(endIso), locale, tz)}`;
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

function groupEventsByDate(
  events: CalendarEvent[],
  timezone: string,
  locale: UiLocale,
): DateGroup[] {
  const groups = new Map<string, DateGroup>();
  for (const event of events) {
    const dateKey = getLocalDateKey(event.start_at_utc, timezone);
    const existing = groups.get(dateKey);
    if (existing) {
      existing.events.push(event);
    } else {
      groups.set(dateKey, {
        dateKey,
        dateLabel: formatDateGroupHeading(event.start_at_utc, timezone, locale),
        events: [event],
      });
    }
  }
  return Array.from(groups.values());
}

function getEventTimingState(
  event: CalendarEvent,
  nowMs: number,
): "cancelled" | "upcoming" | "in_progress" | "previous" {
  if (event.status === "cancelled") {
    return "cancelled";
  }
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
  const { timezone, uiLanguage, t } = useAccessibility();
  const displayTimezone = resolveTimeZone(timezone);

  const [events, setEvents] = useState<CalendarEvent[]>([]);
  const [eligibleUndo, setEligibleUndo] = useState<UndoEligibleTargetResponse[]>([]);
  const [showCancelled, setShowCancelled] = useState<boolean>(true);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [referenceNowMs, setReferenceNowMs] = useState<number>(() => Date.now());

  const [selectedEventSummary, setSelectedEventSummary] = useState<CalendarEvent | null>(null);
  const [detailEvent, setDetailEvent] = useState<CalendarEvent | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [detailError, setDetailError] = useState<ApiError | null>(null);
  const [downloadingEventId, setDownloadingEventId] = useState<string | null>(null);
  const [icsDownloadError, setIcsDownloadError] = useState<string | null>(null);

  const [undoTarget, setUndoTarget] = useState<UndoEligibleTargetResponse | null>(null);
  const [undoNotice, setUndoNotice] = useState<{
    variant: "success" | "info" | "warning";
    message: string;
  } | null>(null);

  const listControllerRef = useRef<AbortController | null>(null);
  const detailControllerRef = useRef<AbortController | null>(null);

  const loadEvents = useCallback(async () => {
    listControllerRef.current?.abort();
    const controller = new AbortController();
    listControllerRef.current = controller;
    setLoading(true);
    setError(null);

    try {
      const [data, undoList] = await Promise.all([
        autoCoreApi.listCalendarEvents(50, controller.signal),
        autoCoreApi.getEligibleUndo(50, controller.signal).catch(() => [] as UndoEligibleTargetResponse[]),
      ]);
      if (controller.signal.aborted) return;
      setEvents(sortEventsChronologically(data));
      setEligibleUndo(undoList);
      setReferenceNowMs(Date.now());
      setError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(
        err,
        pickLocale(uiLanguage, "Unable to load calendar events.", "कैलेंडर कार्यक्रम लोड नहीं हो सके।"),
      );
      if (!apiErr.isAborted) {
        setError(apiErr);
      }
    } finally {
      if (listControllerRef.current === controller) {
        setLoading(false);
      }
    }
  }, [uiLanguage]);

  useEffect(() => {
    void loadEvents();
    return () => {
      listControllerRef.current?.abort();
      detailControllerRef.current?.abort();
    };
  }, [loadEvents]);

  const loadEventDetails = useCallback(
    async (event: CalendarEvent) => {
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
        const apiErr = toApiError(
          err,
          pickLocale(uiLanguage, "Unable to load event details.", "कार्यक्रम का विवरण लोड नहीं हो सका।"),
        );
        if (!apiErr.isAborted) {
          setDetailError(apiErr);
        }
      } finally {
        if (detailControllerRef.current === controller) {
          setDetailLoading(false);
        }
      }
    },
    [uiLanguage],
  );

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
        const apiErr = toApiError(
          err,
          pickLocale(
            uiLanguage,
            "Unable to download the .ics calendar file.",
            ".ics कैलेंडर फ़ाइल डाउनलोड नहीं हो सकी।",
          ),
        );
        setIcsDownloadError(apiErr.message);
      } finally {
        setDownloadingEventId((prev) => (prev === eventId ? null : prev));
      }
    },
    [downloadingEventId, uiLanguage],
  );

  const eligibleByEventId = useMemo(() => {
    const map = new Map<string, UndoEligibleTargetResponse>();
    for (const item of eligibleUndo) {
      if (item.target_type === "calendar_event") {
        map.set(item.target_id, item);
      }
    }
    return map;
  }, [eligibleUndo]);

  const handleUndoResult = useCallback(
    (res: UndoExecuteResponse, target: UndoEligibleTargetResponse) => {
      if (res.status === "completed") {
        setEvents((prev) =>
          prev.map((ev) =>
            ev.id === target.target_id || (ev.action_id && ev.action_id === target.action_id)
              ? { ...ev, status: "cancelled" }
              : ev,
          ),
        );
        setEligibleUndo((prev) => prev.filter((item) => item.action_id !== target.action_id));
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
    [t],
  );

  const {
    upcomingGroups,
    previousGroups,
    cancelledGroups,
    upcomingCount,
    previousCount,
    cancelledCount,
  } = useMemo(() => {
    const sorted = sortEventsChronologically(events);
    const upcoming: CalendarEvent[] = [];
    const previous: CalendarEvent[] = [];
    const cancelled: CalendarEvent[] = [];

    for (const ev of sorted) {
      const timing = getEventTimingState(ev, referenceNowMs);
      if (timing === "cancelled") {
        cancelled.push(ev);
      } else if (timing === "previous") {
        previous.push(ev);
      } else {
        upcoming.push(ev);
      }
    }

    return {
      upcomingGroups: groupEventsByDate(upcoming, displayTimezone, uiLanguage),
      previousGroups: groupEventsByDate(previous, displayTimezone, uiLanguage),
      cancelledGroups: groupEventsByDate(cancelled, displayTimezone, uiLanguage),
      upcomingCount: upcoming.length,
      previousCount: previous.length,
      cancelledCount: cancelled.length,
    };
  }, [events, referenceNowMs, displayTimezone, uiLanguage]);

  const activeDetailEvent = detailEvent ?? selectedEventSummary;
  const detailIcsUrl = activeDetailEvent ? getCalendarIcsDownloadUrl(activeDetailEvent.id) : null;
  const safeDetailIcsUrl = isSafeExternalActionUrl(detailIcsUrl) ? detailIcsUrl : null;

  const renderEventCard = (event: CalendarEvent) => {
    const timingState = getEventTimingState(event, referenceNowMs);
    const icsUrl = getCalendarIcsDownloadUrl(event.id);
    const safeIcsUrl = isSafeExternalActionUrl(icsUrl) ? icsUrl : null;
    const timeRange = formatEventTimeRange(
      event.start_at_utc,
      event.end_at_utc,
      displayTimezone,
      uiLanguage,
    );
    const undoCandidate =
      timingState !== "cancelled"
        ? eligibleByEventId.get(event.id) ??
          (event.action_id
            ? eligibleUndo.find((item) => item.action_id === event.action_id)
            : undefined)
        : undefined;

    return (
      <li key={event.id}>
        <Card
          variant={timingState === "previous" || timingState === "cancelled" ? "quiet" : "strong"}
          className={[
            styles.eventCard,
            timingState === "previous" || timingState === "cancelled" ? styles.previousCard : "",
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
                  (
                  <span className="sr-only">
                    {pickLocale(uiLanguage, "Timezone ", "समय क्षेत्र ")}
                  </span>
                  {displayTimezone})
                </span>
              </p>
            </div>

            {timingState === "cancelled" ? (
              <StatusLabel variant="neutral">{t("calendar.cancelledBadge")}</StatusLabel>
            ) : timingState === "previous" ? (
              <StatusLabel variant="neutral">
                {pickLocale(uiLanguage, "Previous", "पिछला")}
              </StatusLabel>
            ) : timingState === "in_progress" ? (
              <StatusLabel variant="accent">
                {pickLocale(uiLanguage, "Happening now", "अभी चल रहा है")}
              </StatusLabel>
            ) : (
              <StatusLabel variant="success">
                {pickLocale(uiLanguage, "Upcoming", "आगामी")}
              </StatusLabel>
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
              aria-label={`${pickLocale(uiLanguage, "View details", "विवरण देखें")}: ${event.title}`}
              onClick={() => void loadEventDetails(event)}
            >
              {pickLocale(uiLanguage, "View details", "विवरण देखें")}
            </Button>

            {safeIcsUrl && timingState !== "cancelled" && (
              <a
                href={safeIcsUrl}
                download={`autocore-${event.id}.ics`}
                aria-busy={downloadingEventId === event.id || undefined}
                className={styles.icsLink}
                aria-label={`${t("calendar.downloadIcs")}: ${event.title}`}
                onClick={(e) =>
                  void handleDownloadIcs(e, event.id, safeIcsUrl, `autocore-${event.id}.ics`)
                }
              >
                <Download size={16} aria-hidden="true" />
                <span>
                  {downloadingEventId === event.id
                    ? pickLocale(uiLanguage, "Downloading .ics…", ".ics डाउनलोड हो रहा है…")
                    : t("calendar.downloadIcs")}
                </span>
              </a>
            )}

            {undoCandidate && (
              <Button
                variant="secondary"
                leadingIcon={<RotateCcw size={16} />}
                aria-label={`${t("common.undo")}: ${event.title}`}
                onClick={() => setUndoTarget(undoCandidate)}
              >
                {t("common.undo")}
              </Button>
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
          <h1 className={`display-section ${routeStyles.title}`}>{t("calendar.title")}</h1>
          <p className={routeStyles.subtitle}>{t("calendar.subtitle")}</p>
        </div>

        <div className={routeStyles.headerActions}>
          <Button variant="primary" onClick={onBackHome}>
            {pickLocale(uiLanguage, "Create event on Home", "होम पर कार्यक्रम बनाएं")}
          </Button>
          <Button
            variant="secondary"
            loading={loading}
            leadingIcon={<RefreshCw size={16} />}
            onClick={() => void loadEvents()}
          >
            {t("common.refresh")}
          </Button>
        </div>
      </header>

      <Alert
        variant="info"
        title={pickLocale(uiLanguage, "Local calendar storage", "स्थानीय कैलेंडर संग्रहण")}
      >
        {pickLocale(
          uiLanguage,
          "Events are stored locally in AutoCore and can be exported as .ics files to open in another calendar app. AutoCore does not sync directly with Google Calendar or Outlook.",
          "कार्यक्रम AutoCore में स्थानीय रूप से सहेजे जाते हैं और किसी अन्य कैलेंडर ऐप में खोलने के लिए .ics फ़ाइल के रूप में निर्यात किए जा सकते हैं। AutoCore सीधे Google Calendar या Outlook के साथ सिंक नहीं करता।",
        )}
      </Alert>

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

      <div className={styles.metaRow}>
        <span className={styles.timezoneLabel}>
          <Globe size={16} aria-hidden="true" />
          <span>
            {pickLocale(uiLanguage, "Times shown in", "समय प्रदर्शित क्षेत्र")}{" "}
            <strong>{displayTimezone}</strong>
          </span>
        </span>
        <div style={{ display: "flex", alignItems: "center", gap: "12px", flexWrap: "wrap" }}>
          {cancelledCount > 0 && (
            <label
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "6px",
                minHeight: "44px",
                cursor: "pointer",
              }}
            >
              <input
                type="checkbox"
                checked={showCancelled}
                onChange={(e) => setShowCancelled(e.target.checked)}
              />
              <span>{t("calendar.showCancelled")}</span>
            </label>
          )}
          {!loading && !error && (
            <span className={styles.sectionCount}>
              {pluralize(uiLanguage, events.length, {
                one: uiLanguage === "hi" ? "{count} कार्यक्रम" : "{count} event",
                other: uiLanguage === "hi" ? "{count} कार्यक्रम" : "{count} events",
              })}
            </span>
          )}
        </div>
      </div>

      {loading && events.length === 0 ? (
        <LoadingState
          label={pickLocale(uiLanguage, "Loading calendar events…", "कैलेंडर कार्यक्रम लोड हो रहे हैं…")}
        />
      ) : error && events.length === 0 ? (
        <Alert
          variant="error"
          title={pickLocale(
            uiLanguage,
            "Could not load calendar events",
            "कैलेंडर कार्यक्रम लोड नहीं हो सके",
          )}
          actions={
            <>
              <Button variant="secondary" onClick={() => void loadEvents()}>
                {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
              </Button>
              <Button variant="quiet" onClick={onBackHome}>
                {t("common.backHome")}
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
              title={pickLocale(
                uiLanguage,
                "Could not refresh calendar events",
                "कैलेंडर कार्यक्रम ताज़ा नहीं हो सके",
              )}
              actions={
                <Button variant="secondary" onClick={() => void loadEvents()}>
                  {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
                </Button>
              }
            >
              {error.message}
            </Alert>
          )}

          {icsDownloadError && selectedEventSummary === null && (
            <Alert
              variant="error"
              title={pickLocale(
                uiLanguage,
                "Could not download .ics file",
                ".ics फ़ाइल डाउनलोड नहीं हो सकी",
              )}
              actions={
                <Button variant="quiet" onClick={() => setIcsDownloadError(null)}>
                  {t("common.dismiss")}
                </Button>
              }
            >
              {icsDownloadError}
            </Alert>
          )}

          {events.length === 0 ? (
            <EmptyState
              icon={<Calendar size={22} />}
              title={t("calendar.empty")}
              description={pickLocale(
                uiLanguage,
                "Events scheduled from your commands on Home will appear here in chronological order with .ics export links.",
                "होम पर आपके निर्देशों से निर्धारित कार्यक्रम यहां .ics निर्यात लिंक के साथ कालानुक्रम में दिखाई देंगे।",
              )}
              actions={
                <Button variant="primary" onClick={onBackHome}>
                  {pickLocale(uiLanguage, "Create event on Home", "होम पर कार्यक्रम बनाएं")}
                </Button>
              }
            />
          ) : (
            <div className={styles.sections}>
              {upcomingGroups.length > 0 && (
                <section aria-labelledby="calendar-upcoming-heading" className={styles.agendaSection}>
                  <div className={styles.sectionHeader}>
                    <h2 id="calendar-upcoming-heading" className={styles.sectionHeading}>
                      {pickLocale(uiLanguage, "Upcoming events", "आगामी कार्यक्रम")}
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
                      {pickLocale(uiLanguage, "Previous events", "पिछले कार्यक्रम")}
                    </h2>
                    <span className={styles.sectionCount}>{previousCount}</span>
                  </div>
                  {renderDateGroups(previousGroups)}
                </section>
              )}

              {showCancelled && cancelledGroups.length > 0 && (
                <section aria-labelledby="calendar-cancelled-heading" className={styles.agendaSection}>
                  <div className={styles.sectionHeader}>
                    <h2 id="calendar-cancelled-heading" className={styles.sectionHeading}>
                      {pickLocale(uiLanguage, "Cancelled events", "रद्द किए गए कार्यक्रम")}
                    </h2>
                    <span className={styles.sectionCount}>{cancelledCount}</span>
                  </div>
                  {renderDateGroups(cancelledGroups)}
                </section>
              )}
            </div>
          )}
        </>
      )}

      <Dialog
        open={selectedEventSummary !== null}
        onClose={closeDetailDialog}
        title={
          activeDetailEvent?.title ??
          pickLocale(uiLanguage, "Event details", "कार्यक्रम का विवरण")
        }
        footer={
          <>
            {safeDetailIcsUrl && activeDetailEvent && activeDetailEvent.status !== "cancelled" && (
              <a
                href={safeDetailIcsUrl}
                download={`autocore-${activeDetailEvent.id}.ics`}
                aria-busy={downloadingEventId === activeDetailEvent.id || undefined}
                className={`${styles.icsLink} ${styles.icsPrimary}`}
                aria-label={`${pickLocale(uiLanguage, "Download .ics file for", ".ics फ़ाइल डाउनलोड करें:")} ${activeDetailEvent.title}`}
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
                    ? pickLocale(uiLanguage, "Downloading .ics…", ".ics डाउनलोड हो रहा है…")
                    : t("calendar.downloadIcs")}
                </span>
              </a>
            )}
            <Button variant="secondary" onClick={closeDetailDialog}>
              {t("common.close")}
            </Button>
          </>
        }
      >
        {icsDownloadError && (
          <Alert
            variant="error"
            title={pickLocale(
              uiLanguage,
              "Could not download .ics file",
              ".ics फ़ाइल डाउनलोड नहीं हो सकी",
            )}
          >
            {icsDownloadError}
          </Alert>
        )}
        {detailLoading ? (
          <LoadingState
            label={pickLocale(uiLanguage, "Loading event details…", "कार्यक्रम विवरण लोड हो रहा है…")}
          />
        ) : detailError ? (
          <Alert
            variant="error"
            title={pickLocale(
              uiLanguage,
              "Could not load event details",
              "कार्यक्रम विवरण लोड नहीं हो सका",
            )}
            actions={
              selectedEventSummary && (
                <Button
                  variant="secondary"
                  onClick={() => void loadEventDetails(selectedEventSummary)}
                >
                  {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
                </Button>
              )
            }
          >
            {detailError.message}
          </Alert>
        ) : detailEvent ? (
          <dl className={styles.detailList}>
            <div className={styles.detailItem}>
              <dt className={styles.detailTerm}>{pickLocale(uiLanguage, "Starts", "प्रारंभ")}</dt>
              <dd className={styles.detailValue}>
                {formatDateTime(parseUtcDate(detailEvent.start_at_utc), uiLanguage, displayTimezone)}
              </dd>
            </div>
            <div className={styles.detailItem}>
              <dt className={styles.detailTerm}>{pickLocale(uiLanguage, "Ends", "समाप्ति")}</dt>
              <dd className={styles.detailValue}>
                {formatDateTime(parseUtcDate(detailEvent.end_at_utc), uiLanguage, displayTimezone)}
              </dd>
            </div>
            <div className={styles.detailItem}>
              <dt className={styles.detailTerm}>
                {pickLocale(uiLanguage, "Display timezone", "प्रदर्शित समय क्षेत्र")}
              </dt>
              <dd className={styles.detailValue}>
                {displayTimezone}
                {detailEvent.timezone && detailEvent.timezone !== displayTimezone
                  ? pickLocale(
                      uiLanguage,
                      ` (event created in ${detailEvent.timezone})`,
                      ` (${detailEvent.timezone} में बनाया गया)`,
                    )
                  : ""}
              </dd>
            </div>
            {detailEvent.location && detailEvent.location.trim() && (
              <div className={styles.detailItem}>
                <dt className={styles.detailTerm}>{pickLocale(uiLanguage, "Location", "स्थान")}</dt>
                <dd className={styles.detailValue}>{detailEvent.location}</dd>
              </div>
            )}
            {detailEvent.description && detailEvent.description.trim() && (
              <div className={styles.detailItem}>
                <dt className={styles.detailTerm}>
                  {pickLocale(uiLanguage, "Description", "विवरण")}
                </dt>
                <dd className={styles.detailValue}>{detailEvent.description}</dd>
              </div>
            )}
            <div className={styles.detailItem}>
              <dt className={styles.detailTerm}>
                {pickLocale(uiLanguage, "Calendar reference", "कैलेंडर संदर्भ")}
              </dt>
              <dd className={styles.detailMeta}>UID: {detailEvent.ics_uid}</dd>
            </div>
          </dl>
        ) : null}
      </Dialog>

      <UndoConfirmDialog
        target={undoTarget}
        onClose={() => setUndoTarget(null)}
        onResult={handleUndoResult}
      />
    </div>
  );
}
