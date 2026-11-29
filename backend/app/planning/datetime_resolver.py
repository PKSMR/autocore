from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.errors import ValidationDomainError

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

_NUMBER_WORDS: dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5,
    "chhe": 6, "che": 6, "saat": 7, "sat": 7, "aath": 8, "ath": 8, "nau": 9,
    "das": 10, "gyarah": 11, "barah": 12,
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छे": 6,
    "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12,
}

_WEEKDAYS: dict[str, int] = {
    "monday": 0, "mon": 0, "somvar": 0, "somvaar": 0, "somwar": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "mangalvar": 1, "mangalvaar": 1, "mangalwar": 1,
    "wednesday": 2, "wed": 2, "budhvar": 2, "budhvaar": 2, "budhwar": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "guruvar": 3, "guruvaar": 3, "guruwar": 3, "veerwar": 3, "brihaspativar": 3,
    "friday": 4, "fri": 4, "shukravar": 4, "shukravaar": 4, "shukrawar": 4,
    "saturday": 5, "sat": 5, "shanivar": 5, "shanivaar": 5, "shaniwar": 5,
    "sunday": 6, "sun": 6, "ravivar": 6, "ravivaar": 6, "raviwar": 6, "itwar": 6, "itwaar": 6,
}

_DEVANAGARI_WEEKDAYS: dict[str, int] = {
    "सोमवार": 0,
    "मंगलवार": 1,
    "बुधवार": 2,
    "गुरुवार": 3,
    "बृहस्पतिवार": 3,
    "शुक्रवार": 4,
    "शनिवार": 5,
    "रविवार": 6,
}

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_PAST_KAL_CUES = re.compile(
    r"\b(yesterday|beeta\s+hua|pichle|gaya\s+tha|gayi\s+thi|hua\s+tha|hui\s+thi|"
    r"kar\s+liya\s+tha|did\s+yesterday|last\s+day|tha|thi|the|visited|missed|happened|was|were)\b|"
    r"(?:था|थी|थे|हुआ\s+था|हुई\s+थी|गया\s+था|गई\s+थी|किया\s+था)",
    re.IGNORECASE,
)
_FUTURE_ACTION_CUES = re.compile(
    r"\b(add|schedule|book|set|remind|create|export|bata\s+do|bata|bhejo|bhej\s+do|bhejna|send|draft|"
    r"kar\s+do|kar\s+dena|karna\s+hai|lagana|laga\s+do|laga\s+dena|jaana\s+hai|jana\s+hai|"
    r"milna\s+hai|rakh\s+do)\b|"
    r"(?:जोड़|लगा|भेज|कर\s+दो|कर\s+देना|जाना\s+है|रख\s+दो)",
    re.IGNORECASE,
)

_NEGATED_AM_RE = re.compile(
    r"\b(?:not\s+(?:in\s+the\s+)?(?:morning|a\.m\.|am)|"
    r"(?:aaj|kal|today|tomorrow)?\s*(?:am|a\.m\.|morning|subah|savere|bhor)\s+(?:matlab\s+)?(?:(?:aaj|kal|today|tomorrow)\s+)?nahi|"
    r"nahi\s+(?:am|a\.m\.|morning|subah|savere))\b(?=\W|$)|"
    r"(?:सुबह|सवेरे)\s*नहीं|नहीं\s*(?:सुबह|सवेरे)",
    re.IGNORECASE,
)
_NEGATED_PM_RE = re.compile(
    r"\b(?:not\s+(?:in\s+the\s+|at\s+)?(?:evening|afternoon|night|p\.m\.|pm)|"
    r"(?:aaj|kal|today|tomorrow)?\s*(?:pm|p\.m\.|evening|afternoon|night|shaam|sham|raat)\s+(?:matlab\s+)?(?:(?:aaj|kal|today|tomorrow)\s+)?nahi|"
    r"nahi\s+(?:pm|p\.m\.|evening|afternoon|night|shaam|sham|raat))\b(?=\W|$)|"
    r"(?:शाम|रात)\s*नहीं|नहीं\s*(?:शाम|रात)",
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
    date_invalid: bool = False
    time_invalid: bool = False
    invalid_reason: str | None = None
    dst_nonexistent: bool = False
    dst_ambiguous: bool = False
    dst_note: str | None = None
    past_warning: str | None = None
    dst_options: list[dict[str, str]] = field(default_factory=list)


def get_zoneinfo(tz_name: str | None, default_tz: str = "Asia/Kolkata") -> ZoneInfo:
    candidate = tz_name or default_tz
    try:
        return ZoneInfo(candidate)
    except ZoneInfoNotFoundError:
        return ZoneInfo(default_tz)


def _normalize_text(text: str) -> str:
    return text.translate(_DEVANAGARI_DIGITS)


def normalize_relative_date_expr(text: str) -> str:
    """Normalize underscore/hyphen/variant relative date tokens into a canonical form."""
    norm = _normalize_text(text).strip()
    norm = re.sub(r"(?<=[A-Za-z])[_-]+(?=[A-Za-z])", " ", norm)
    norm = re.sub(
        r"\b(?:tomorrow\s+future|tommorow|tomorow|tommorrow|tmrw|tmw|agla\s+din)\b",
        "tomorrow",
        norm,
        flags=re.IGNORECASE,
    )
    norm = re.sub(r"\b(?:yesterday\s+past|beeta\s+kal)\b", "yesterday", norm, flags=re.IGNORECASE)
    norm = re.sub(r"\b(?:day\s+after\s+tomorrow|overmorrow)\b", "day after tomorrow", norm, flags=re.IGNORECASE)
    norm = re.sub(r"\bday\s+before\s+yesterday\b", "day before yesterday", norm, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", norm).strip()


def _resolve_date_internal(
    text: str,
    reference_now_utc: datetime,
    tz_name: str = "Asia/Kolkata",
) -> tuple[date | None, bool, bool, bool, str | None]:
    """Resolve date expression deterministically.

    Returns (date_resolved, date_missing, kal_ambiguous, date_invalid, invalid_reason).
    """
    norm_text = normalize_relative_date_expr(text)
    tz = get_zoneinfo(tz_name)
    local_now = reference_now_utc.astimezone(tz)
    today = local_now.date()
    lower = norm_text.lower()

    # Step 1: Explicit ISO date YYYY-MM-DD
    iso_match = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", lower)
    if iso_match:
        y, m, d = int(iso_match.group(1)), int(iso_match.group(2)), int(iso_match.group(3))
        try:
            return date(y, m, d), False, False, False, None
        except ValueError:
            return None, True, False, True, f"Invalid calendar date '{iso_match.group(0)}'."

    # Step 2: Explicit DD/MM/YYYY or DD-MM-YYYY
    dmy_match = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2})\b", lower)
    if dmy_match:
        d, m, y = int(dmy_match.group(1)), int(dmy_match.group(2)), int(dmy_match.group(3))
        try:
            return date(y, m, d), False, False, False, None
        except ValueError:
            return None, True, False, True, f"Invalid calendar date '{dmy_match.group(0)}'."

    month_pat = "|".join(_MONTHS.keys())

    # Step 3a: Day + Month name [+ Year] (e.g., "28 November", "28 Nov 2026")
    dm_match = re.search(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({month_pat})(?:\s*,?\s*(20\d{{2}}))?\b",
        lower,
    )
    if dm_match:
        d = int(dm_match.group(1))
        m = _MONTHS[dm_match.group(2)]
        y = int(dm_match.group(3)) if dm_match.group(3) else today.year
        try:
            candidate = date(y, m, d)
            if not dm_match.group(3) and candidate < today:
                candidate = date(y + 1, m, d)
            return candidate, False, False, False, None
        except ValueError:
            return None, True, False, True, f"Invalid calendar date '{dm_match.group(0)}'."

    # Step 3b: Month name + Day [+ Year] (e.g., "nov 28", "December 15", "December 15, 2026")
    md_match = re.search(
        rf"\b({month_pat})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,?\s*(20\d{{2}}))?\b",
        lower,
    )
    if md_match:
        m = _MONTHS[md_match.group(1)]
        d = int(md_match.group(2))
        y = int(md_match.group(3)) if md_match.group(3) else today.year
        try:
            candidate = date(y, m, d)
            if not md_match.group(3) and candidate < today:
                candidate = date(y + 1, m, d)
            return candidate, False, False, False, None
        except ValueError:
            return None, True, False, True, f"Invalid calendar date '{md_match.group(0)}'."

    has_past = bool(_PAST_KAL_CUES.search(norm_text))
    has_future = bool(_FUTURE_ACTION_CUES.search(norm_text))

    # Step 4: Relative Hindi / English offsets (parso, tomorrow, yesterday, kal, today)
    if re.search(r"\bday before yesterday\b", lower):
        return today - timedelta(days=2), False, False, False, None

    if re.search(r"\b(day after tomorrow|parso|parson)\b", lower) or "परसों" in norm_text:
        if has_past and not has_future:
            return today - timedelta(days=2), False, False, False, None
        return today + timedelta(days=2), False, False, False, None

    if re.search(r"\b(tomorrow|tommorow|tomorow|tommorrow|agla\s+din)\b", lower):
        return today + timedelta(days=1), False, False, False, None

    if re.search(r"\b(yesterday)\b", lower):
        return today - timedelta(days=1), False, False, False, None

    if re.search(r"\b(kal)\b", lower) or "कल" in norm_text:
        if has_past and not has_future:
            return today - timedelta(days=1), False, False, False, None
        if has_past and has_future:
            return None, False, True, False, None
        return today + timedelta(days=1), False, False, False, None

    if re.search(r"\b(today|tonight|aaj|aj)\b", lower) or "आज" in norm_text:
        return today, False, False, False, None

    # Step 5: Weekdays (distinguish "this <weekday>" vs "next <weekday>" vs Devanagari)
    for name, wd in _WEEKDAYS.items():
        m_wd = re.search(rf"\b(?:(this|coming|next|agle|agla)\s+)?{name}\b", lower)
        if m_wd:
            mod = (m_wd.group(1) or "").lower()
            days_ahead = (wd - today.weekday()) % 7
            if mod == "this" or mod == "coming":
                # "this Monday" refers to the upcoming occurrence (or today if today matches)
                return today + timedelta(days=days_ahead), False, False, False, None
            if mod in {"next", "agle", "agla"}:
                # "next Monday" / "agle Somwar" refers strictly to the occurrence after "this" (+7 days)
                return today + timedelta(days=days_ahead + 7), False, False, False, None
            if days_ahead == 0:
                days_ahead = 7
            return today + timedelta(days=days_ahead), False, False, False, None

    for deva_name, wd in _DEVANAGARI_WEEKDAYS.items():
        if deva_name in norm_text:
            days_ahead = (wd - today.weekday()) % 7
            if f"अगले {deva_name}" in norm_text or f"अगला {deva_name}" in norm_text:
                return today + timedelta(days=days_ahead + 7), False, False, False, None
            if days_ahead == 0:
                days_ahead = 7
            return today + timedelta(days=days_ahead), False, False, False, None

    return None, True, False, False, None


def resolve_date_expression(
    text: str,
    reference_now_utc: datetime,
    tz_name: str = "Asia/Kolkata",
) -> tuple[date | None, bool, bool]:
    """Resolve date expression deterministically. Returns (date, date_missing, kal_ambiguous)."""
    d, date_missing, kal_ambig, _invalid, _reason = _resolve_date_internal(
        text, reference_now_utc, tz_name
    )
    return d, date_missing, kal_ambig


def _extract_period_evidence(text: str) -> tuple[str | None, bool, str]:
    """Analyze affirmative and negated AM/PM evidence cleanly.

    Returns (period_hint, conflict_detected, cleaned_lower_text).
    """
    norm = _normalize_text(text)

    neg_am = bool(_NEGATED_AM_RE.search(norm))
    neg_pm = bool(_NEGATED_PM_RE.search(norm))

    cleaned_norm = _NEGATED_AM_RE.sub(" ", norm)
    cleaned_norm = _NEGATED_PM_RE.sub(" ", cleaned_norm)
    cleaned_lower = cleaned_norm.lower()

    pos_am = bool(
        re.search(r"\b(morning|subah|savere|bhor)\b", cleaned_lower)
        or re.search(r"(?<![a-z0-9])a\.?m\.?(?=\W|$)", cleaned_lower)
        or "सुबह" in cleaned_norm
        or "सवेरे" in cleaned_norm
    )
    pos_pm = bool(
        re.search(r"\b(evening|afternoon|night|shaam|sham|dopahar|raat)\b", cleaned_lower)
        or re.search(r"(?<![a-z0-9])p\.?m\.?(?=\W|$)", cleaned_lower)
        or any(w in cleaned_norm for w in ("शाम", "दोपहर", "रात"))
    )

    explicit_am_or_pm = bool(
        re.search(r"\b(?:am|a\.m\.|subah|morning)\s*(?:or|ya|/)\s*(?:pm|p\.m\.|shaam|evening|night)\b", cleaned_lower)
    )

    conflict = explicit_am_or_pm or (pos_am and pos_pm) or (pos_am and neg_am) or (pos_pm and neg_pm) or (neg_am and neg_pm)
    if conflict:
        return None, True, cleaned_lower

    if pos_am or (neg_pm and not pos_pm):
        return "am", False, cleaned_lower
    if pos_pm or (neg_am and not pos_am):
        return "pm", False, cleaned_lower
    return None, False, cleaned_lower


def _resolve_time_internal(
    text: str,
) -> tuple[int | None, int | None, str | None, bool, bool, str | None]:
    """Resolve time with explicit negation handling, noon/midnight, bounds checks, and word numbers.

    Returns (hour24, minute, meridiem, time_ambiguous, time_invalid, invalid_reason).
    """
    norm_text = _normalize_text(text)
    # Explicit time ranges ("from 9 AM to 1 PM") resolve the start time without cross-range AM/PM conflict
    range_m = re.search(
        r"\bfrom\s+(\d{1,2}(?::\d{2})?\s*(?:a\.m\.|p\.m\.|am|pm))\s+to\s+(\d{1,2}(?::\d{2})?\s*(?:a\.m\.|p\.m\.|am|pm))\b",
        norm_text,
        re.IGNORECASE,
    )
    if range_m:
        return _resolve_time_internal(range_m.group(1))
    period_hint, period_conflict, cleaned_lower = _extract_period_evidence(norm_text)

    # Step 1: Explicit noon / midnight expressions BEFORE generic number matches
    noon_m = re.search(
        r"\b(?:(?:at\s+)?12(?::(\d{2}))?\s*(?:noon|midday)|noon|dopahar\s+12(?::(\d{2}))?(?:\s*baje)?)\b|"
        r"दोपहर\s+12(?::(\d{2}))?(?:\s*बजे)?",
        cleaned_lower,
    )
    if noon_m:
        mm_str = noon_m.group(1) or noon_m.group(2) or noon_m.group(3)
        mm = int(mm_str) if mm_str is not None else 0
        if mm > 59:
            return None, None, None, False, True, f"Invalid minute '{mm}' in time expression."
        if period_hint == "am":
            return 12, mm, None, True, False, None
        return 12, mm, "pm", False, False, None

    mid_m = re.search(
        r"\b(?:(?:at\s+)?12(?::(\d{2}))?\s*midnight|midnight|aadhi\s+raat(?:\s+12(?::(\d{2}))?(?:\s*baje)?)?)\b|"
        r"आधी\s+रात(?:\s+12(?::(\d{2}))?(?:\s*बजे)?)?",
        cleaned_lower,
    )
    if mid_m:
        mm_str = mid_m.group(1) or mid_m.group(2) or mid_m.group(3)
        mm = int(mm_str) if mm_str is not None else 0
        if mm > 59:
            return None, None, None, False, True, f"Invalid minute '{mm}' in time expression."
        if period_hint == "pm":
            return 0, mm, None, True, False, None
        return 0, mm, "am", False, False, None

    word_pat = "|".join(_NUMBER_WORDS.keys())

    # Step 1.4: Hindi/Hinglish fractional hours ("saade nau", "साढ़े 9", "sava 10", "paune 8")
    frac_m = re.search(
        rf"(?:^|\W)(saade|sadhe|saa?dhe|sava|sawaa|paune|साढ़े|सवा|पौने)\s+(\d{{1,2}}|{word_pat})(?=\W|$)",
        cleaned_lower,
    )
    if frac_m:
        kind = frac_m.group(1)
        tok = frac_m.group(2)
        hour = int(tok) if tok.isdigit() else _NUMBER_WORDS[tok]
        if hour > 23 or hour == 0:
            return None, None, None, False, True, f"Invalid hour '{hour}' in time expression."
        if kind in {"saade", "sadhe", "saadhe", "साढ़े"}:
            minute = 30
        elif kind in {"sava", "sawaa", "सवा"}:
            minute = 15
        else:
            minute = 45
            hour = 12 if hour == 1 else hour - 1
        if period_conflict:
            return hour, minute, None, True, False, None
        h24, m24, mer, ambig = _resolve_with_period_hint(hour, minute, period_hint)
        return h24, m24, mer, ambig, False, None

    # Step 1.5: "half past X [am/pm]" before unit_match so "half past 8 pm" -> 20:30
    half_m = re.search(
        rf"\bhalf\s+past\s+(\d{{1,2}}|{word_pat})(?:\s*(a\.m\.|p\.m\.|am|pm)(?=\W|$))?",
        cleaned_lower,
    )
    if half_m:
        tok = half_m.group(1)
        hour = int(tok) if tok.isdigit() else _NUMBER_WORDS[tok]
        mer_raw = half_m.group(2)
        if hour > 23:
            return None, None, None, False, True, f"Invalid hour '{hour}' in time expression."
        if mer_raw:
            mer = "am" if mer_raw.startswith("a") else "pm"
            if hour == 0 or hour > 12:
                return None, None, None, False, True, f"Invalid 12-hour time '{half_m.group(0).strip()}'."
            if period_conflict:
                return hour, 30, None, True, False, None
            return apply_meridiem(hour, mer), 30, mer, False, False, None
        if period_conflict:
            return hour, 30, None, True, False, None
        h24, m24, mer, ambig = _resolve_with_period_hint(hour, 30, period_hint)
        return h24, m24, mer, ambig, False, None

    # Step 2: HH:MM [am/pm/a.m./p.m./baje]
    hm_match = re.search(
        r"(?<!\d)(\d{1,2}):(\d{2})(?:\s*(a\.m\.|p\.m\.|am|pm)(?=\W|$)|\s*(?:baje|बजे)(?=\W|$))?",
        cleaned_lower,
    )
    if hm_match:
        hour = int(hm_match.group(1))
        minute = int(hm_match.group(2))
        mer_raw = hm_match.group(3)
        if minute > 59 or hour > 23:
            return None, None, None, False, True, f"Invalid time '{hm_match.group(0).strip()}': hour must be 0-23 and minute must be 0-59."
        if mer_raw:
            mer = "am" if mer_raw.startswith("a") else "pm"
            if hour == 0 or hour > 12:
                return None, None, None, False, True, f"Invalid 12-hour time '{hm_match.group(0).strip()}'."
            if period_conflict:
                return hour, minute, None, True, False, None
            return apply_meridiem(hour, mer), minute, mer, False, False, None
        if period_conflict:
            return (hour % 12 or 12) if 1 <= hour <= 12 else hour, minute, None, True, False, None
        h24, m24, mer, ambig = _resolve_with_period_hint(hour, minute, period_hint)
        return h24, m24, mer, ambig, False, None

    # Step 3: <hour> am/pm/a.m./p.m./o'clock/baje (supports optional leading "at ")
    unit_match = re.search(
        r"\b(\d{1,2})\s*(a\.m\.|p\.m\.|am|pm|baje|o'clock|बजे)(?=\W|$)",
        cleaned_lower,
    )
    if unit_match:
        hour = int(unit_match.group(1))
        unit = unit_match.group(2)
        if unit.startswith(("a", "p")):
            mer = "am" if unit.startswith("a") else "pm"
            if hour == 0 or hour > 12:
                return None, None, None, False, True, f"Invalid 12-hour time '{unit_match.group(0).strip()}'."
            if period_conflict:
                return hour, 0, None, True, False, None
            return apply_meridiem(hour, mer), 0, mer, False, False, None
        if hour > 23:
            return None, None, None, False, True, f"Invalid hour '{hour}' in time expression."
        if period_conflict:
            return hour, 0, None, True, False, None
        h24, m24, mer, ambig = _resolve_with_period_hint(hour, 0, period_hint)
        return h24, m24, mer, ambig, False, None

    # Step 4: "at <hour>" without explicit am/pm/noon/midnight
    at_match = re.search(r"\bat\s+(\d{1,2})\b", cleaned_lower)
    if at_match:
        hour = int(at_match.group(1))
        if hour > 23:
            return None, None, None, False, True, f"Invalid hour '{hour}' in time expression."
        if period_conflict:
            return hour, 0, None, True, False, None
        h24, m24, mer, ambig = _resolve_with_period_hint(hour, 0, period_hint)
        return h24, m24, mer, ambig, False, None

    # Step 5: Word-number hour expressions ("at eight", "eight o'clock", "subah saat baje")
    word_unit_m = re.search(
        rf"\b({word_pat})\s*(a\.m\.|p\.m\.|am|pm|baje|o'clock|बजे)(?=\W|$)|\bat\s+({word_pat})\b",
        cleaned_lower,
    )
    if word_unit_m:
        w = word_unit_m.group(1) or word_unit_m.group(3)
        hour = _NUMBER_WORDS[w]
        unit = word_unit_m.group(2) or ""
        if unit.startswith(("a", "p")):
            if hour == 0:
                return None, None, None, False, True, f"Invalid 12-hour time '{word_unit_m.group(0).strip()}'."
            mer = "am" if unit.startswith("a") else "pm"
            if period_conflict:
                return hour, 0, None, True, False, None
            return apply_meridiem(hour, mer), 0, mer, False, False, None
        if period_conflict:
            return hour, 0, None, True, False, None
        h24, m24, mer, ambig = _resolve_with_period_hint(hour, 0, period_hint)
        return h24, m24, mer, ambig, False, None

    # Step 6: Bare 1..12 hour paired with stripped/inferred meridiem evidence (e.g. "Tomorrow 8 not AM")
    if period_hint in {"am", "pm"} or period_conflict:
        month_pat = "|".join(_MONTHS.keys())
        stripped = re.sub(r"\b20\d{2}-\d{1,2}-\d{1,2}\b|\b\d{1,2}[/-]\d{1,2}[/-]20\d{2}\b", " ", cleaned_lower)
        stripped = re.sub(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{month_pat})(?:\s*,?\s*20\d{{2}})?\b", " ", stripped)
        stripped = re.sub(rf"\b(?:{month_pat})\s+\d{{1,2}}(?:st|nd|rd|th)?(?:\s*,?\s*20\d{{2}})?\b", " ", stripped)
        stripped = re.sub(r"\b\d{1,3}\s*(?:min|mins|minute|minutes|hour|hours|hr|hrs)\s*(?:before|prior|pehle|pahle)?\b", " ", stripped)
        bare_m = re.search(r"\b([1-9]|1[0-2])\b", stripped)
        if bare_m:
            hour = int(bare_m.group(1))
            if period_conflict:
                return hour, 0, None, True, False, None
            h24, m24, mer, ambig = _resolve_with_period_hint(hour, 0, period_hint)
            return h24, m24, mer, ambig, False, None

    return None, None, None, False, False, None


def resolve_time_expression(text: str) -> tuple[int | None, int | None, str | None, bool]:
    """Resolve time of day deterministically without inventing missing meridiem."""
    hour, minute, meridiem, time_ambiguous, _invalid, _reason = _resolve_time_internal(text)
    return hour, minute, meridiem, time_ambiguous


def apply_meridiem(hour: int, meridiem: str) -> int:
    if hour < 0 or hour > 23:
        raise ValidationDomainError(f"Invalid hour '{hour}'; hour must be between 0 and 23.")
    if meridiem not in {"am", "pm"}:
        raise ValidationDomainError(f"Invalid meridiem '{meridiem}'; expected 'am' or 'pm'.")
    if meridiem == "am":
        return 0 if hour == 12 else (hour if hour < 12 else hour - 12)
    return 12 if hour == 12 else (hour + 12 if hour < 12 else hour)


def _apply_meridiem(hour: int, meridiem: str) -> int:
    return apply_meridiem(hour, meridiem)


def _resolve_with_period_hint(
    hour: int, minute: int, period_hint: str | None
) -> tuple[int | None, int | None, str | None, bool]:
    if hour > 23 or minute > 59:
        return None, None, None, False
    if hour >= 13:
        return hour, minute, "pm", False
    if hour == 0:
        return 0, minute, "am", False
    if period_hint == "am":
        return apply_meridiem(hour, "am"), minute, "am", False
    if period_hint == "pm":
        return apply_meridiem(hour, "pm"), minute, "pm", False
    # Ambiguous 1..12 hour without AM/PM cue
    return hour, minute, None, True


def _check_dst_transition(
    resolved_date: date,
    hour: int,
    minute: int,
    tz: ZoneInfo,
) -> tuple[datetime, bool, bool, str | None, list[dict[str, str]]]:
    """Build timezone-aware datetime and detect DST nonexistent / repeated fold hours."""
    naive = datetime.combine(resolved_date, time(hour=hour, minute=minute))
    dt_fold0 = naive.replace(tzinfo=tz, fold=0)
    dt_fold1 = naive.replace(tzinfo=tz, fold=1)

    roundtrip0 = dt_fold0.astimezone(timezone.utc).astimezone(tz)
    nonexistent = (
        roundtrip0.date() != resolved_date
        or roundtrip0.hour != hour
        or roundtrip0.minute != minute
    )
    if nonexistent:
        shifted_str = roundtrip0.strftime("%I:%M %p %Z").lstrip("0")
        before_dt = roundtrip0 - timedelta(hours=1)
        note = (
            f"{naive.strftime('%I:%M %p').lstrip('0')} on {resolved_date.isoformat()} does not exist in {tz} "
            f"due to a Daylight Saving Time spring-forward jump (shifted equivalent would be {shifted_str})."
        )
        opts = [
            {
                "value": f"{resolved_date.isoformat()} {roundtrip0.strftime('%H:%M')}",
                "label": f"Use shifted time ({shifted_str})",
            },
            {
                "value": f"{before_dt.date().isoformat()} {before_dt.strftime('%H:%M')}",
                "label": f"Use 1 hour earlier ({before_dt.strftime('%I:%M %p %Z').lstrip('0')})",
            },
        ]
        return dt_fold0.astimezone(timezone.utc), True, False, note, opts

    ambiguous_fold = dt_fold0.utcoffset() != dt_fold1.utcoffset()
    if ambiguous_fold:
        lbl0 = dt_fold0.strftime("%I:%M %p %Z (first occurrence)").lstrip("0")
        lbl1 = dt_fold1.strftime("%I:%M %p %Z (second occurrence)").lstrip("0")
        note = (
            f"{naive.strftime('%I:%M %p').lstrip('0')} occurs twice on {resolved_date.isoformat()} in {tz} "
            f"due to a Daylight Saving Time fall-back transition."
        )
        opts = [
            {"value": dt_fold0.astimezone(timezone.utc).isoformat(), "label": lbl0},
            {"value": dt_fold1.astimezone(timezone.utc).isoformat(), "label": lbl1},
        ]
        return dt_fold0.astimezone(timezone.utc), False, True, note, opts

    return dt_fold0.astimezone(timezone.utc), False, False, None, []


def resolve_datetime(
    text: str,
    reference_now_utc: datetime,
    tz_name: str = "Asia/Kolkata",
    fallback_date: date | None = None,
    fallback_meridiem: str | None = None,
    fallback_time: tuple[int, int] | None = None,
) -> ResolvedDateTime:
    """Resolve full timezone-aware UTC datetime, DST checks, invalid bounds, and ambiguity flags."""
    tz = get_zoneinfo(tz_name)
    resolved_date, date_missing, kal_ambiguous, date_invalid, date_err = _resolve_date_internal(
        text, reference_now_utc, tz_name
    )
    if resolved_date is None and fallback_date is not None and not kal_ambiguous and not date_invalid:
        resolved_date = fallback_date
        date_missing = False

    hour, minute, meridiem, time_ambiguous, time_invalid, time_err = _resolve_time_internal(text)
    if not time_invalid:
        if hour is not None and time_ambiguous and fallback_meridiem in {"am", "pm"}:
            hour = apply_meridiem(hour if hour <= 12 else hour - 12, fallback_meridiem)
            meridiem = fallback_meridiem
            time_ambiguous = False
        elif hour is None and fallback_time is not None:
            fb_h, fb_m = fallback_time
            if 0 <= fb_h <= 23 and 0 <= fb_m <= 59:
                hour, minute = fb_h, fb_m
                meridiem = "am" if fb_h < 12 else "pm"
                time_ambiguous = False

    time_missing = hour is None and not time_invalid
    invalid_reason = date_err or time_err

    start_at_utc: datetime | None = None
    is_in_past = False
    ambiguity_note: str | None = None
    dst_nonexistent = False
    dst_ambiguous = False
    dst_note: str | None = None
    past_warning: str | None = None
    dst_options: list[dict[str, str]] = []

    if invalid_reason:
        ambiguity_note = invalid_reason
    elif kal_ambiguous:
        ambiguity_note = "The word 'kal' could mean yesterday or tomorrow in this context."
    elif time_ambiguous:
        h_disp = hour if hour is not None else "?"
        m_disp = minute if minute is not None else 0
        ambiguity_note = f"Time '{h_disp}:{m_disp:02d}' is ambiguous (AM or PM not specified)."
    elif resolved_date is not None and hour is not None and minute is not None:
        utc_dt, dst_nonexistent, dst_ambiguous, dst_note, dst_options = _check_dst_transition(
            resolved_date, hour, minute, tz
        )
        if dst_nonexistent:
            # Never silently jump nonexistent DST spring-forward times by an hour
            ambiguity_note = dst_note
            start_at_utc = None
        else:
            start_at_utc = utc_dt
            is_in_past = start_at_utc < reference_now_utc
            if dst_ambiguous:
                ambiguity_note = dst_note
            if is_in_past:
                past_warning = (
                    f"The resolved time ({start_at_utc.astimezone(tz).strftime('%d %b %Y %I:%M %p %Z')}) is in the past."
                )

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
        date_invalid=date_invalid,
        time_invalid=time_invalid,
        invalid_reason=invalid_reason,
        dst_nonexistent=dst_nonexistent,
        dst_ambiguous=dst_ambiguous,
        dst_note=dst_note,
        past_warning=past_warning,
        dst_options=dst_options,
    )


def _extract_single_offset_minutes(norm_text: str) -> int | None:
    """Extract offset minutes from a single normalized clause without replacement markers."""
    lower = norm_text.lower()

    if re.search(r"\b(half\s+an?\s+hour|aa?dha\s+gh?ant[ae]|30\s*(?:min|minute|minutes|m))\b", lower) or "आधा घंटा" in norm_text or "आधे घंटे" in norm_text:
        return 30
    if re.search(r"\b(quarter\s+hour|15\s*(?:min|minute|minutes|m))\b", lower):
        return 15
    if re.search(r"\b(an?\s+hour|1\s*hour|1\s*hr|(?:ek|1)\s+gh?ant[ae])\b", lower) or "एक घंटा" in norm_text or "एक घंटे" in norm_text:
        return 60
    if re.search(r"\b(2\s*hours?|do\s+gh?ant[ae])\b", lower):
        return 120

    m_min = re.search(r"\b(\d{1,3})\s*(?:min|mins|minute|minutes|मिनट)\s*(?:before|prior|pehle|pahle|पहले)?\b", lower)
    if m_min:
        return int(m_min.group(1))

    m_hr = re.search(r"\b(\d{1,2})\s*(?:hour|hours|hr|hrs|gh?ant[ae]|घंटा|घंटे)\s*(?:before|prior|pehle|pahle|पहले)?\b", lower)
    if m_hr:
        return int(m_hr.group(1)) * 60

    return None


def extract_reminder_offset_minutes(text: str) -> int | None:
    """Extract relative reminder offset in minutes, honoring replacement phrases over old values."""
    norm_text = _normalize_text(text)

    # Replacement order 1: "<old> ki jagah / ke bajay / nahi <new>" -> take <new>
    m_after = re.search(
        r"(?:ki\s+jagah|ke\s+bajay|की\s+जगह|के\s+बजाय)\s+(.+)$",
        norm_text,
        re.IGNORECASE,
    )
    if m_after:
        cand = _extract_single_offset_minutes(m_after.group(1))
        if cand is not None:
            return cand

    m_not = re.search(
        r"(?:nahi|नहीं|not)\s*,?\s*((?:\d{1,3}|half|aadha|ek|quarter|an?).+)$",
        norm_text,
        re.IGNORECASE,
    )
    if m_not:
        cand = _extract_single_offset_minutes(m_not.group(1))
        if cand is not None:
            return cand

    # Replacement order 2: "<new> instead of / rather than <old>" -> take <new>
    m_instead = re.search(
        r"^(.+?)\s+(?:instead\s+of|rather\s+than)\b",
        norm_text,
        re.IGNORECASE,
    )
    if m_instead:
        cand = _extract_single_offset_minutes(m_instead.group(1))
        if cand is not None:
            return cand

    return _extract_single_offset_minutes(norm_text)
