from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_NUMBER_WORDS: dict[str, int] = {
    "one": 1, "ek": 1, "एक": 1,
    "two": 2, "do": 2, "दो": 2,
    "three": 3, "teen": 3, "तीन": 3,
    "four": 4, "char": 4, "chaar": 4, "चार": 4,
    "five": 5, "paanch": 5, "panch": 5, "पांच": 5, "पाँच": 5,
    "six": 6, "chhah": 6, "che": 6, "chhe": 6, "छह": 6,
    "seven": 7, "saat": 7, "sat": 7, "सात": 7,
    "eight": 8, "aath": 8, "ath": 8, "आठ": 8,
    "nine": 9, "nau": 9, "no": 9, "नौ": 9,
    "ten": 10, "das": 10, "दस": 10,
    "eleven": 11, "gyarah": 11, "gyara": 11, "ग्यारह": 11,
    "twelve": 12, "barah": 12, "bara": 12, "बारह": 12,
}

_WEEKDAYS: dict[str, int] = {
    "monday": 0, "mon": 0, "somwar": 0, "somvar": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "mangalwar": 1, "mangalvar": 1,
    "wednesday": 2, "wed": 2, "budhwar": 2, "budhvar": 2,
    "thursday": 3, "thu": 3, "thurs": 3, "guruwar": 3, "veerwar": 3,
    "friday": 4, "fri": 4, "shukrawar": 4, "shukravar": 4,
    "saturday": 5, "sat": 5, "shaniwar": 5, "shanivar": 5,
    "sunday": 6, "sun": 6, "raviwar": 6, "ravivar": 6, "itwaar": 6,
}

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_PAST_KAL_CUES = re.compile(
    r"\b(yesterday|beeta\s+hua|pichle|gaya\s+tha|hua\s+tha|kar\s+liya\s+tha|did\s+yesterday|last\s+day)\b",
    re.IGNORECASE,
)
_FUTURE_ACTION_CUES = re.compile(
    r"\b(add|schedule|book|set|remind|bata|bhej|send|draft|kar\s+do|karna|lagana|laga|jaana|jana|meeting|appointment)\b",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ResolvedDateTime:
    start_at_utc: datetime | None
    timezone: str
    date_resolved: date | None
    hour: int | None
    minute: int | None
    meridiem: str | None
    date_missing: bool
    time_missing: bool
    time_ambiguous: bool
    kal_ambiguous: bool
    is_in_past: bool
    ambiguity_note: str | None = None


def get_zoneinfo(tz_name: str | None, default_tz: str = "Asia/Kolkata") -> ZoneInfo:
    candidate = tz_name or default_tz
    try:
        return ZoneInfo(candidate)
    except ZoneInfoNotFoundError:
        return ZoneInfo(default_tz)


def resolve_date_expression(
    text: str,
    reference_now_utc: datetime,
    tz_name: str = "Asia/Kolkata",
) -> tuple[date | None, bool, bool]:
    """Resolve date expression deterministically. Returns (date, date_missing, kal_ambiguous)."""
    tz = get_zoneinfo(tz_name)
    local_now = reference_now_utc.astimezone(tz)
    today = local_now.date()
    lower = text.lower()

    # Explicit ISO date YYYY-MM-DD
    iso_match = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", lower)
    if iso_match:
        try:
            y, m, d = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
            return date(y, m, d), False, False
        except ValueError:
            pass

    # Explicit DD/MM/YYYY or DD-MM-YYYY
    dmy_match = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b", lower)
    if dmy_match:
        try:
            d, m, y = int(dmy_match.group(1)), int(dmy_match.group(2)), int(dmy_match.group(3))
            return date(y, m, d), False, False
        except ValueError:
            pass

    # Day + Month name (e.g., "28 November", "nov 28")
    dm_match = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(_MONTHS.keys()) + r")\b",
        lower,
    )
    if dm_match:
        d = int(dm_match.group(1))
        m = _MONTHS[dm_match.group(2)]
        y = today.year
        try:
            candidate = date(y, m, d)
            if candidate < today:
                candidate = date(y + 1, m, d)
            return candidate, False, False
        except ValueError:
            pass

    if re.search(r"\b(day after tomorrow|parso|parson)\b", lower) or "परसों" in text:
        return today + timedelta(days=2), False, False

    if re.search(r"\b(tomorrow|agla\s+din)\b", lower):
        return today + timedelta(days=1), False, False

    if re.search(r"\b(yesterday)\b", lower):
        return today - timedelta(days=1), False, False

    if re.search(r"\b(kal)\b", lower) or "कल" in text:
        has_past = bool(_PAST_KAL_CUES.search(lower))
        has_future = bool(_FUTURE_ACTION_CUES.search(lower))
        if has_past and not has_future:
            return today - timedelta(days=1), False, False
        if has_past and has_future:
            return None, False, True
        # Instructional/planning context ("kal subah 10 baje ... add kar do") -> tomorrow
        return today + timedelta(days=1), False, False

    if re.search(r"\b(today|aaj|aj)\b", lower) or "आज" in text:
        return today, False, False

    for name, wd in _WEEKDAYS.items():
        if re.search(rf"\b{name}\b", lower):
            days_ahead = (wd - today.weekday()) % 7
            if days_ahead == 0:
                days_ahead = 7
            return today + timedelta(days=days_ahead), False, False

    return None, True, False


def resolve_time_expression(text: str) -> tuple[int | None, int | None, str | None, bool]:
    """
    Extract (hour_24, minute, meridiem_source, time_ambiguous).
    Returns time_ambiguous=True when hour is 1..12 without AM/PM or Hindi period cues.
    """
    lower = text.lower()

    period_hint: str | None = None
    if re.search(r"\b(morning|subah|savere|bhor|am)\b", lower) or "सुबह" in text:
        period_hint = "am"
    elif re.search(r"\b(afternoon|dopahar)\b", lower) or "दोपहर" in text:
        period_hint = "afternoon"
    elif re.search(r"\b(evening|shaam|sham|raat|night|pm)\b", lower) or "शाम" in text or "रात" in text:
        period_hint = "pm"

    # Pattern 1: HH:MM (optional am/pm)
    hm_match = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm|a\.m\.|p\.m\.)?\b", lower)
    if hm_match:
        hour = int(hm_match.group(1))
        minute = int(hm_match.group(2))
        explicit_ampm = hm_match.group(3)
        if explicit_ampm:
            meridiem = "am" if explicit_ampm.startswith("a") else "pm"
            hour24 = _apply_meridiem(hour, meridiem)
            return hour24, minute, meridiem, False
        if 13 <= hour <= 23:
            return hour, minute, "24h", False
        if hour == 0:
            return 0, minute, "24h", False
        return _resolve_with_period_hint(hour, minute, period_hint)

    # Pattern 2: Numeric hour with am/pm or baje or "at N"
    num_match = re.search(
        r"\b(\d{1,2})\s*(am|pm|a\.m\.|p\.m\.|baje|o'clock|बजे)\b|\bat\s+(\d{1,2})\b",
        lower,
    )
    if num_match:
        raw_h = num_match.group(1) or num_match.group(3)
        hour = int(raw_h)
        unit = (num_match.group(2) or "").lower()
        if unit.startswith("a"):
            return _apply_meridiem(hour, "am"), 0, "am", False
        if unit.startswith("p"):
            return _apply_meridiem(hour, "pm"), 0, "pm", False
        if 13 <= hour <= 23:
            return hour, 0, "24h", False
        return _resolve_with_period_hint(hour, 0, period_hint)

    # Pattern 3: Word number + baje / बजे / at / o'clock ("das baje", "ten o'clock", "दस बजे")
    word_pattern = "|".join(re.escape(k) for k in _NUMBER_WORDS.keys())
    word_match = re.search(
        rf"(?:^|\s)({word_pattern})\s*(?:baje|बजे|o'clock|am|pm)(?:\s|$|[.,!?])|\bat\s+({word_pattern})\b",
        lower,
    )
    if word_match:
        word = word_match.group(1) or word_match.group(2)
        hour = _NUMBER_WORDS[word]
        return _resolve_with_period_hint(hour, 0, period_hint)

    # Pattern 4: Explicit midnight / noon phrases
    if re.search(r"\b(?:12\s+)?midnight\b|\baadhi\s+raat\b", lower) or "आधी रात" in text:
        return 0, 0, "am", False
    if re.search(r"\b(?:12\s+)?noon\b", lower):
        return 12, 0, "pm", False

    return None, None, None, False


def apply_meridiem(hour: int, meridiem: str) -> int:
    """Convert a 12-hour (or 24-hour) hour and 'am'/'pm' into a 24-hour value."""
    if hour > 23:
        return 23
    if meridiem == "am":
        return 0 if hour == 12 else hour
    if meridiem == "pm":
        return 12 if hour == 12 else (hour + 12 if hour < 12 else hour)
    return hour


def _apply_meridiem(hour: int, meridiem: str) -> int:
    return apply_meridiem(hour, meridiem)


def _resolve_with_period_hint(
    hour: int, minute: int, period_hint: str | None
) -> tuple[int | None, int | None, str | None, bool]:
    if not (1 <= hour <= 12) or not (0 <= minute <= 59):
        return None, None, None, False
    if period_hint == "am":
        return _apply_meridiem(hour, "am"), minute, "am", False
    if period_hint == "pm":
        return _apply_meridiem(hour, "pm"), minute, "pm", False
    if period_hint == "afternoon":
        if hour == 12 or 1 <= hour <= 5:
            return _apply_meridiem(hour, "pm"), minute, "pm", False
        return hour, minute, None, True
    return hour, minute, None, True


def resolve_datetime(
    text: str,
    reference_now_utc: datetime,
    tz_name: str = "Asia/Kolkata",
    fallback_date: date | None = None,
    fallback_meridiem: str | None = None,
    fallback_time: tuple[int, int] | None = None,
) -> ResolvedDateTime:
    """Resolve full timezone-aware UTC datetime and ambiguity flags."""
    tz = get_zoneinfo(tz_name)
    resolved_date, date_missing, kal_ambiguous = resolve_date_expression(text, reference_now_utc, tz_name)
    if resolved_date is None and fallback_date is not None and not kal_ambiguous:
        resolved_date = fallback_date
        date_missing = False

    hour, minute, meridiem, time_ambiguous = resolve_time_expression(text)
    if hour is not None and time_ambiguous and fallback_meridiem in {"am", "pm"}:
        hour = apply_meridiem(hour if hour <= 12 else hour - 12, fallback_meridiem)
        meridiem = fallback_meridiem
        time_ambiguous = False
    elif hour is None and fallback_time is not None:
        hour, minute = fallback_time
        meridiem = "am" if hour < 12 else "pm"
        time_ambiguous = False

    time_missing = hour is None

    start_at_utc: datetime | None = None
    is_in_past = False
    ambiguity_note: str | None = None

    if kal_ambiguous:
        ambiguity_note = "The word 'kal' could mean yesterday or tomorrow in this context."
    elif time_ambiguous:
        ambiguity_note = f"Time '{hour}:{(minute or 0):02d}' is ambiguous (AM or PM not specified)."
    elif resolved_date is not None and hour is not None and minute is not None:
        local_dt = datetime.combine(resolved_date, time(hour=hour, minute=minute), tzinfo=tz)
        start_at_utc = local_dt.astimezone(timezone.utc)
        is_in_past = start_at_utc < reference_now_utc

    return ResolvedDateTime(
        start_at_utc=start_at_utc,
        timezone=str(tz),
        date_resolved=resolved_date,
        hour=hour,
        minute=minute,
        meridiem=meridiem,
        date_missing=date_missing,
        time_missing=time_missing,
        time_ambiguous=time_ambiguous,
        kal_ambiguous=kal_ambiguous,
        is_in_past=is_in_past,
        ambiguity_note=ambiguity_note,
    )


def extract_reminder_offset_minutes(text: str) -> int | None:
    """Extract relative reminder offset in minutes (e.g., 'ek ghante pehle' -> 60)."""
    lower = text.lower()

    if re.search(r"\b(half\s+an?\s+hour|aa?dha\s+gh?ant[ae]|30\s*(?:min|minute|minutes|m))\b", lower) or "आधा घंटा" in text or "आधे घंटे" in text:
        return 30
    if re.search(r"\b(quarter\s+hour|15\s*(?:min|minute|minutes|m))\b", lower):
        return 15
    if re.search(r"\b(an?\s+hour|1\s*hour|1\s*hr|(?:ek|1)\s+gh?ant[ae])\b", lower) or "एक घंटा" in text or "एक घंटे" in text:
        return 60
    if re.search(r"\b(2\s*hours?|do\s+gh?ant[ae])\b", lower):
        return 120

    m_min = re.search(r"\b(\d{1,3})\s*(?:min|mins|minute|minutes)\s*(?:before|prior|pehle|pahle)?\b", lower)
    if m_min:
        return int(m_min.group(1))

    m_hr = re.search(r"\b(\d{1,2})\s*(?:hour|hours|hr|hrs|gh?ant[ae])\s*(?:before|prior|pehle|pahle)?\b", lower)
    if m_hr:
        return int(m_hr.group(1)) * 60

    return None
