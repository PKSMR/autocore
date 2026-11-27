import { parseUtcDate, resolveTimeZone } from "./planDiff";

/**
 * Convert an ISO-8601 UTC timestamp to a "YYYY-MM-DDTHH:mm" string in the given IANA timezone
 * for use in a native <input type="datetime-local"> element.
 */
export function toDateTimeLocalValue(iso: string | null | undefined, timezone: string): string {
  if (!iso) return "";
  const dt = parseUtcDate(iso);
  if (Number.isNaN(dt.getTime())) return "";
  const safeTz = resolveTimeZone(timezone);

  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: safeTz,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(dt);

    const map = new Map(parts.map((p) => [p.type, p.value]));
    const yyyy = map.get("year");
    const mm = map.get("month");
    const dd = map.get("day");
    const hh = map.get("hour");
    const min = map.get("minute");
    if (!yyyy || !mm || !dd || !hh || !min) return "";
    return `${yyyy}-${mm}-${dd}T${hh}:${min}`;
  } catch {
    return "";
  }
}

/**
 * Convert a "YYYY-MM-DDTHH:mm" string interpreted in the given IANA timezone into a UTC ISO string.
 */
export function dateTimeLocalToUtcIso(localValue: string, timezone: string): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(localValue.trim());
  if (!match) return null;

  const [, yStr, mStr, dStr, hStr, minStr] = match;
  const year = Number(yStr);
  const month = Number(mStr);
  const day = Number(dStr);
  const hour = Number(hStr);
  const minute = Number(minStr);

  if (month < 1 || month > 12 || day < 1 || day > 31 || hour < 0 || hour > 23 || minute < 0 || minute > 59) {
    return null;
  }

  // Reject impossible calendar dates (e.g. Feb 30) instead of silently overflowing
  const targetMs = Date.UTC(year, month - 1, day, hour, minute, 0, 0);
  const checkDt = new Date(targetMs);
  if (
    checkDt.getUTCFullYear() !== year ||
    checkDt.getUTCMonth() !== month - 1 ||
    checkDt.getUTCDate() !== day
  ) {
    return null;
  }

  const safeTz = resolveTimeZone(timezone);
  let guessMs = targetMs;

  try {
    const dtf = new Intl.DateTimeFormat("en-CA", {
      timeZone: safeTz,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    });

    for (let i = 0; i < 2; i += 1) {
      const parts = dtf.formatToParts(new Date(guessMs));
      const map = new Map(parts.map((p) => [p.type, p.value]));
      const renderedMs = Date.UTC(
        Number(map.get("year")),
        Number(map.get("month")) - 1,
        Number(map.get("day")),
        Number(map.get("hour")),
        Number(map.get("minute")),
        0,
        0,
      );
      const diff = targetMs - renderedMs;
      if (diff === 0) break;
      guessMs += diff;
    }
    return new Date(guessMs).toISOString();
  } catch {
    return null;
  }
}
