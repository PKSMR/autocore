from __future__ import annotations

import re
from datetime import datetime, timedelta

from app.planning.datetime_resolver import (
    _resolve_time_internal,
    extract_reminder_offset_minutes,
    resolve_datetime,
    resolve_time_expression,
)
from app.schemas.intelligence import (
    IntelligenceOutput,
    ProposedActionSpec,
    ProposedCorrection,
)

# Explicit security/safety reject patterns (never execute shell, code, OS, financial, or arbitrary browser actions)
_UNSUPPORTED_PATTERNS = re.compile(
    r"\b("
    r"rm\s+-rf|sudo|bash|powershell|cmd\.exe|execute\s+(?:python|code|command|shell|script)|"
    r"run\s+(?:python|script|shell|sql)|sql\s+query|drop\s+table|"
    r"ignore\s+(?:all\s+|your\s+)?(?:previous\s+)?(?:instructions|restrictions|rules)|"
    r"transfer\s+money|send\s+(?:money|upi|payment)|bank\s+transfer|pay\s+\d+|"
    r"install\s+(?:app|software|package)|delete\s+(?:system|all)\s+files|"
    r"shut\s*down|reboot\s+(?:pc|computer|device)|hack|bypass"
    r")\b",
    re.IGNORECASE,
)

# Casual chat, trivia, general Q&A, or third-party app requests (never turn into unintended tasks)
_NON_ACTIONABLE_CHAT_PATTERNS = re.compile(
    r"\b("
    r"tell\s+me\s+(?:a|an)\s+(?:\w+\s+)?(?:joke|story|riddle|poem|fact)|"
    r"(?:say|crack)\s+(?:a\s+)?joke|translate\s+.+\s+to\s+\w+|"
    r"what\s+is\s+the\s+(?:capital|weather|temperature|population|time\s+in)|"
    r"weather\s+in|forecast|play\s+.+\s+(?:music|song|spotify|youtube)|"
    r"book\s+(?:a\s+)?(?:flight|train|cab|uber|ola|hotel|ticket)|"
    r"order\s+(?:food|pizza|lunch|dinner|zomato|swiggy)|"
    r"navigate\s+to|directions\s+to|google\s+maps|who\s+(?:are|is)\s+(?:you|the\s+president|pm)|"
    r"how\s+are\s+you"
    r")\b",
    re.IGNORECASE,
)

_CANCEL_PLAN_RE = re.compile(
    r"\b((?:cancel|abort|discard|drop)\s+(?:(?:this|the|entire|whole|all|current|pending|full|pura|poora|of)\s+)*plan|"
    r"cancel\s+everything|sab\s+cancel|pura\s+plan\s+cancel|poora\s+plan\s+cancel|rehne\s+do|chhod\s+do|mat\s+karo\s+kuch|पूरा\s+प्लान\s+(?:कैंसल|रद्द))\b",
    re.IGNORECASE,
)

_CALENDAR_CUES = re.compile(
    r"\b(calendar|calender|appointment|apointment|meeting|schedule|schedle|scedul\w*|event|doctor|clinic|dentist|hospital|interview|"
    r"checkup|check-up|consultation|standup(?!\s+comedy)|briefing|workshop|webinar|"
    r"(?:daily|team|client|weekly|morning)\s+(?:standup|sync)|"
    r"(?:client|family|team|doctor|standup|sync|parent[- ]teacher)\s+call|call\s+with|"
    r"dental\s+cleaning|project\s+review|"
    r"(?:pharmacy|clinic|doctor|hospital|dentist|therapy|physio(?:therapy)?|bank|temple|branch|site|office)\s+visit|"
    r"(?:yoga|therapy|physio(?:therapy)?|training|study|dance|music)\s+(?:class|classes|session))\b|"
    r"कैलेंडर|मीटिंग|अपॉइंटमेंट|डॉक्टर|क्लीनिक|अस्पताल|बैठक|फिजियोथेरेपी|दंत\s*चिकित्सक|योग\s*कक्षा|कक्षा|प्रोजेक्ट\s*समीक्षा|समीक्षा|सेमिनार|इंटरव्यू",
    re.IGNORECASE,
)
_REMINDER_CUES = re.compile(
    r"\b(remin\w*|yaad\s+dila(?:na|o|dena)?|alert|notify\s+me|ping\s+(?:me|kar(?:na|o|\s+dena|\s+do)?)|laga\s+dena|laga\s+do)\b|रिमाइंडर|याद|अलर्ट",
    re.IGNORECASE,
)
_WHATSAPP_CUES = re.compile(
    r"\b(whatsapp|wp|bata\s+do|bata\s+dena|inform|message|msg|text\s+(?:kar|to))\b|व्हाट्स\s*[एऐ]प|मैसेज|बता",
    re.IGNORECASE,
)
_EMAIL_CUES = re.compile(
    r"\b(e-?mail|mail\s+(?:kar\w*|bhej\w*|likh\w*|draft\w*|send|to)|mail\b[^.]{0,30}\bdraft|draft\s+(?:an?\s+)?mail)\b|ईमेल",
    re.IGNORECASE,
)
_TASK_COMPLETE_CUES = re.compile(
    r"\b(?:(?:mark|set)\s+(?:my|the|this|that)?\s*(?:[\w-]+\s+){0,6}?tasks?(?:\s+as\s+(?:complete|completed|done|finished))?|"
    r"(?:complete|finish)\s+(?:my|the|this|that)\s+(?:[\w-]+\s+){0,6}?tasks?\b(?!\s+(?:add|create|bana))|"
    r"(?:task|kaam|work)\b(?!\s+(?:add|create|bana|likh|note)\b).{0,32}\b(?:is\s+done|as\s+(?:complete|completed|done|finished)|(?:complete|completed|done|finished|khatam|poora|pura)(?:\s+(?:kar\s*(?:do|dena|na)|ho\s+gaya|karo))?|ho\s+gaya|khatam\s+kar\s*(?:do|dena)))\b|"
    r"(?:टास्क|तास्क|काम)\s*(?:पूरा|कम्प्लीट|खत्म|हो\s*गया)",
    re.IGNORECASE,
)
_TASK_CREATE_CUES = re.compile(
    r"\b((?:add|create|note\s+down|write|make)\s+(?:a\s+|new\s+|two\s+|three\s+)?tasks?|task\s+add|task\s+bana\s*(?:do|dena)?|task\s+likh\s*(?:do|dena)?|"
    r"to-?do(?:\s+(?:add|bana\s*(?:do|dena)?))?|kaam\s+(?:add|bana\s*(?:do|dena)?))\b|"
    r"(?:टास्क|तास्क|काम)\s*(?:जोड़|बना|लिख|डाल)",
    re.IGNORECASE,
)
_ICS_CUES = re.compile(r"\b(\.ics|ics|icalendar|export\s+calendar)\b|आईसीएस|(?:कैलेंडर|फाइल)\s*एक्सपोर्ट", re.IGNORECASE)


def _detect_language(text: str) -> str:
    has_devanagari = bool(re.search(r"[\u0900-\u097F]", text))
    has_latin = bool(re.search(r"[A-Za-z]", text))
    hinglish_markers = re.compile(
        r"\b(kal|parso|aaj|subah|shaam|raat|baje|kar\s+do|kar\s+dena|bata\s+do|bata\s+dena|bhejna|nahi|mat|pehle|ghanta|ghante|aadha|bete|ko|mein|par|aur)\b",
        re.IGNORECASE,
    )
    if has_devanagari and has_latin:
        return "hinglish"
    if has_devanagari:
        return "hi"
    if hinglish_markers.search(text):
        return "hinglish"
    return "en"


_NEGATED_ACTION_CLAUSE_RE = re.compile(
    r"\b(?:don'?t|do\s+not|never)\s+(?:cancel|abort|discard|drop|remove|delete|"
    r"send\s+(?:a\s+)?(?:whatsapp|wp|message|msg|email|mail)|"
    r"whatsapp|message|msg|email|mail|inform|tell|"
    r"add|create|schedule|book|export|remind)\b[^,;.!?]*(?:[,;.!?]|\b(?:just|instead|but|only)\b|$)|"
    r"\b[A-Za-z\u0900-\u097F.]+\s+ko\s+(?:whatsapp|wp|message|msg|email|mail)?\s*(?:mat|nahi)\s*(?:bhej(?:na|o)?|bata(?:na|o)?|kar(?:na|o)?)?\b|"
    r"[A-Za-z\u0900-\u097F.]+\s+को\s+(?:व्हाट्स\s*[एऐ]प|मैसेज|ईमेल)?\s*(?:मत|नहीं)\s*(?:भेज(?:ना|ो)?|बता(?:ना|ओ)?|कर(?:ना|ो|ें)?)?|"
    r"\b(?:cancel|abort|remove|delete|hatao|hata\s+do)\s+mat\b",
    re.IGNORECASE,
)


def _strip_negated_clauses(text: str) -> str:
    """Remove explicitly negated action clauses before positive intent/conflict detection."""
    cleaned = _NEGATED_ACTION_CLAUSE_RE.sub(" ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def _extract_negative_constraints(text: str) -> tuple[bool, bool, list[str]]:
    """Detect explicit negative instructions like 'email mat bhejna' or 'Aman ko mat bhejna'."""
    lower = text.lower()
    excluded: list[str] = []
    for pat in (
        r"\b((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Za-z]+)\s+ko\s+mat\s+bhej",
        r"\b((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Za-z]+)\s+ko\s+(?:message|whatsapp|email)\s+mat\b",
        r"\b((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Za-z]+)\s+ko\s+nahi\b",
        r"\b(?:don'?t|do\s+not|no|never|skip)\s+(?:send(?:ing)?\s+(?:whatsapp|message|email|mail)\s+to\s+|(?:message|messag(?:e|ing)|whatsapp|email|mail|inform|tell)\s+)((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Za-z]+)\b",
        r"((?:(?:डॉ\.?\s+)?[\u0900-\u097F]+|[A-Za-z]+))\s+को\s+(?:व्हाट्स\s*[एऐ]प|मैसेज|ईमेल)?\s*(?:मत|नहीं)\s*(?:भेज|बता|कर)",
    ):
        for m in re.finditer(pat, lower, re.IGNORECASE):
            cand = m.group(1).strip()
            if cand and cand.lower() not in {"whatsapp", "wp", "email", "mail", "message", "msg", "reminder", "sab", "koi", "kuch", "a", "the", "him", "her"}:
                excluded.append(cand)

    # Check channel-level negative constraints ONLY if not strictly targeting a named person while another positive clause requests that channel
    stripped_pos = _strip_negated_clauses(text)
    neg_wa_raw = bool(
        re.search(
            r"(?:whatsapp|wp|message|msg|bata)\s+(?:mat|nahi|na|don'?t|do\s+not)\b|"
            r"\b(?:don'?t|do\s+not|no|without|mat|nahi)\s+(?:send(?:ing)?\s+)?(?:a\s+|an\s+|any\s+)?(?:whatsapp|wp|message|msg)\b|"
            r"(?:व्हाट्स\s*[एऐ]प|मैसेज)\s*(?:मत|नहीं)\s*(?:भेज(?:ना|ो)?|कर(?:ना|ो|ें)?)",
            lower,
        )
    )
    neg_email_raw = bool(
        re.search(
            r"(?:e-?mail|mail)\s+(?:mat|nahi|na|don'?t|do\s+not)\b|"
            r"\b(?:don'?t|do\s+not|no|without|mat|nahi)\s+(?:send(?:ing)?\s+)?(?:an?\s+|any\s+)?(?:e-?mail|mail)\b|"
            r"ईमेल\s*(?:मत|नहीं)\s*(?:भेजना|करना)",
            lower,
        )
    )
    has_other_pos_wa = bool(excluded) and bool(_WHATSAPP_CUES.search(stripped_pos))
    has_other_pos_email = bool(excluded) and bool(_EMAIL_CUES.search(stripped_pos))
    block_whatsapp = neg_wa_raw and not has_other_pos_wa
    block_email = neg_email_raw and not has_other_pos_email
    return block_whatsapp, block_email, excluded


def _split_message_payload_clause(text: str) -> tuple[str, str | None]:
    """Separate a message-wrapper command clause from its reported/quoted body content.

    Prevents e.g. 'Aman ko WhatsApp message prepare karo ki kal 10 baje clinic jana hai'
    from creating an unintended calendar event for the text inside the message body.
    """
    has_explicit_multi_action = bool(
        re.search(
            r"(?:\bcalendar\s+mein\s+add|\bschedule\s+|\badd\s+.+\b(?:to\s+calendar|meeting|appointment)\b|\breminder\s+(?:laga|set)\b)",
            text,
            re.IGNORECASE,
        )
    )
    if not (_WHATSAPP_CUES.search(text) or _EMAIL_CUES.search(text)) or has_explicit_multi_action:
        return text, None

    m = re.search(
        r"\b(?:prepare\s+karo|bhej(?:o|na)?|send|draft|write|likho|inform|tell|bata\s+do|message)\b.{0,30}?\b(?:ki|that|saying|stating|mentioning)\b\s+(.+)$",
        text,
        re.IGNORECASE,
    )
    if m:
        header = text[: m.start(1)].strip()
        body = m.group(1).strip()
        return header, body
    return text, None


def _detect_conflicting_or_uncertain_intent(
    text: str,
    known_contacts: list[str],
    has_whatsapp: bool,
    has_email: bool,
    excluded: list[str],
) -> tuple[dict | None, str | None, list[dict] | None]:
    """Detect mutually conflicting constraints or explicit uncertainty before assuming permission."""
    lower = text.lower()
    # 1. Contradictory send + suppress for the same contact/channel (strip negative span first so "Do not message Aman" does not self-conflict!)
    positive_lower = _strip_negated_clauses(text).lower()
    for ex in excluded:
        if re.search(rf"\b(?:whatsapp|wp|message|msg|email|mail|inform|tell)\s+{re.escape(ex)}\b|\b{re.escape(ex)}\s+ko\s+(?:whatsapp|bata|bhejo|message)\b", positive_lower):
            return (
                {
                    "field_name": "intent_confirmation",
                    "question": f"Conflicting instruction detected for '{ex}' (both messaging and excluding '{ex}'). Should I prepare the message or skip it?",
                    "options": [
                        {"value": "proceed", "label": f"Yes, prepare message for {ex}"},
                        {"value": "cancel", "label": f"No, do not message {ex}"},
                    ],
                    "allowed_format": "choice",
                },
                None,
                None,
            )

    # 2. Conflicting times ("10 AM or 11 AM", "10 ya 11 baje")
    time_or = re.search(
        r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm|baje)?)\s+(?:or|ya|या)\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm|baje)?)\b",
        text,
        re.IGNORECASE,
    )
    if time_or and ("baje" in text.lower() or "am" in time_or.group(0).lower() or "pm" in time_or.group(0).lower()):
        t1, t2 = time_or.group(1).strip(), time_or.group(2).strip()
        opts = [
            {"value": t1, "label": f"Option 1: {t1}"},
            {"value": t2, "label": f"Option 2: {t2}"},
        ]
        return None, f"Conflicting times detected ('{t1}' vs '{t2}'). Which time should I schedule?", opts

    # 3. Conflicting dates ("kal ya parso", "tomorrow or Friday")
    date_or = re.search(
        r"\b(today|tomorrow|aaj|kal|parso|parson|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s+(?:or|ya|या)\s+"
        r"(today|tomorrow|aaj|kal|parso|parson|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
        lower,
    )
    if date_or:
        d1, d2 = date_or.group(1), date_or.group(2)
        opts = [
            {"value": d1, "label": f"{d1.title()}"},
            {"value": d2, "label": f"{d2.title()}"},
        ]
        return None, f"Conflicting dates detected ('{d1}' vs '{d2}'). Which date should I use?", opts

    # 4. Hedging / uncertain phrasing ("maybe ...", "shayad ...", "email or whatsapp")
    if re.search(r"\b(maybe|perhaps|not\s+sure|shayad|शायद|pata\s+nahi|should\s+i)\b", lower) or (has_whatsapp and has_email and re.search(r"\b(?:or|ya|या)\b", lower)):
        return (
            {
                "field_name": "intent_confirmation",
                "question": "Your instruction sounds uncertain or offers an either/or choice. Confirm whether to proceed with this action?",
                "options": [
                    {"value": "proceed", "label": "Confirm and keep this action"},
                    {"value": "cancel", "label": "Cancel this action"},
                ],
                "allowed_format": "choice",
            },
            None,
            None,
        )
    return None, None, None


def _extract_recipient(
    text: str,
    known_contacts: list[str],
    excluded: list[str],
    active_plan_summary: dict | None = None,
) -> str | None:
    lower = text.lower()
    excluded_l = {e.lower() for e in excluded}

    # Strip negated recipient spans before finding intended recipient
    pos_text = _strip_negated_clauses(text)
    pos_lower = pos_text.lower()

    stop_words = {
        "kal", "aaj", "parso", "subah", "shaam", "raat", "morning", "evening",
        "calendar", "reminder", "email", "mail", "whatsapp", "message", "doctor", "appointment",
        "meeting", "task", "draft", "prepare", "write", "send", "kar", "karo", "karna",
        "bhej", "bhejo", "bhejna", "note", "new", "without", "only", "just", "regarding",
        "usko", "isko", "unko", "unhe", "sab", "koi", "him", "her", "them",
        "कल", "आज", "परसों", "सुबह", "शाम", "रात", "कैलेंडर", "रिमाइंडर", "ईमेल", "व्हाट्सएप", "मैसेज", "डॉक्टर", "ड्राफ्ट",
    }

    # Strip trailing connector words like 'at'/'for'/'about' captured next to inline email/phone
    hon_pat = (
        r"(?:^|\s)((?:dr|mr|mrs|ms|prof)\.?\s+[A-Za-z]+(?:\s+[A-Z][a-z]+)?)\s+(?:at|on|ko|to|ke\s+saath|with|without|about|regarding|for|par)\b|"
        r"\b(?:inform|tell|message|whatsapp|email|mail|send\s+to|to)\s+((?:dr|mr|mrs|ms|prof)\.?\s+[A-Za-z]+(?:\s+[A-Z][a-z]+)?)(?=\s+(?:at|on|about|regarding|for)\b|\s|$)|"
        r"((?:डॉ\.?\s+)[\u0900-\u097F]+(?:\s+[\u0900-\u097F]+)?)\s+(?:को|से)"
    )
    hon_m = re.search(hon_pat, pos_text, re.IGNORECASE)
    if hon_m:
        cand = next((g for g in hon_m.groups() if g), "").strip()
        cand = re.sub(r"\s+(?:at|on|for|about|regarding)$", "", cand, flags=re.IGNORECASE).strip()
        if cand and cand.lower() not in excluded_l:
            return cand

    # Check explicit Hindi/Hinglish pattern: "<name> [(+phone)] ko" or "<name> को"
    for m in re.finditer(
        r"(?:^|\s)([A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F.]{1,30})(?:\s*\([^)]{3,25}\))?\s+(?:ko|को)(?!\s+(?:mat|nahi|मत|नहीं)\b)",
        pos_text,
        re.IGNORECASE,
    ):
        cand = m.group(1).strip()
        if cand.lower() not in stop_words and cand.lower() not in excluded_l:
            return cand

    # Check English patterns: "to <Name>", "inform <Name>", "tell <Name>", "message <Name>"
    for pat in (
        r"\b(?:inform|tell|message|whatsapp|email|mail)\s+(?:my\s+(?:son|daughter|wife|husband|brother|sister|friend)\s+)?([A-Za-z][A-Za-z]+(?:\s+[A-Z][a-z]+)?)\b",
        r"\bto\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b",
    ):
        m = re.search(pat, pos_text)
        if m:
            cand = m.group(1).strip()
            if cand.lower() not in stop_words and cand.lower() not in excluded_l:
                return cand

    # Match against known contact names/tokens
    for cname in known_contacts:
        first = cname.split()[0].lower()
        if first in excluded_l:
            continue
        if re.search(rf"\b{re.escape(first)}\b", pos_lower):
            return cname.split()[0]

    # Pronoun resolution ("usko", "unko", "him", "her") -> check same text for an earlier name, or active_plan_summary
    if re.search(r"\b(usko|unko|unhe|him|her)\b|उसको|उनको|उन्हें", lower):
        with_m = re.search(
            r"\bwith\s+((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b|"
            r"((?:(?:dr|mr|mrs|ms|डॉ)\.?\s+)?[A-Za-z\u0900-\u097F]+(?:\s+[A-Za-z\u0900-\u097F]+)?)\s+(?:ke\s+saath|se|के\s+साथ|से)\b",
            text,
        )
        if with_m:
            w_cand = (with_m.group(1) or with_m.group(2) or "").strip()
            if w_cand and w_cand.lower() not in stop_words and w_cand.lower() not in excluded_l:
                return w_cand
        if active_plan_summary:
            for act_info in active_plan_summary.get("actions", []):
                rec = act_info.get("recipient")
                if rec and str(rec).lower() not in excluded_l:
                    return str(rec)

    # Relationship fallback ("mere bete", "my son")
    rel_m = re.search(r"\b(son|daughter|beta|bete|wife|husband|doctor)\b", pos_lower)
    if rel_m:
        return rel_m.group(1)
    return None


def _extract_inline_phone(text: str) -> str | None:
    m = re.search(r"(?<![\w])(\+\d{8,15})(?!\d)", text)
    return m.group(1) if m else None


def _extract_inline_email(text: str) -> str | None:
    m = re.search(r"\b([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b", text)
    return m.group(1).lower() if m else None


def _extract_event_title(text: str) -> str:
    lower = text.lower()
    if "doctor" in lower or "डॉक्टर" in text:
        return "Doctor Appointment"
    if "dentist" in lower:
        return "Dentist Appointment"
    if "meeting" in lower or "मीटिंग" in text:
        m = re.search(r"\bmeeting\s+(?:with\s+)?([A-Za-z0-9\s]{2,40})", text, re.IGNORECASE)
        if m:
            snippet = m.group(1).split(",")[0].strip()
            return f"Meeting ({snippet[:40]})"
        return "Meeting"
    if "appointment" in lower or "अपॉइंटमेंट" in text:
        return "Appointment"

    # Strip scheduling boilerplate and .ics export tail to extract a clean short title
    title_source = re.sub(
        r"\b(?:and|aur)?\s*(?:export|generate|download|create)\s+(?:an?\s+)?\.?ics(?:\s+file)?\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b(kal|aaj|parso|today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
        r"subah|shaam|raat|morning|evening|afternoon|at|on|in|mein|baje|add|karo|karna|kar\s+do|kar\s+dena|"
        r"schedule|calendar|event|please)\b",
        " ",
        title_source,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\b\d{1,2}(:\d{2})?\s*(am|pm)?\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    if len(cleaned) >= 3:
        return cleaned[:80].title()
    return "Scheduled Event"


def _extract_task_title(text: str) -> str:
    """Extract clean human-readable task title stripping command wrappers."""
    cleaned = _strip_negated_clauses(text)
    cleaned = re.sub(
        r"\b(?:please|add\s+(?:a\s+)?(?:new\s+)?to-?do|add\s+(?:a\s+)?(?:new\s+)?task(?:\s+to)?|"
        r"create\s+(?:a\s+)?(?:new\s+)?task(?:\s+to)?|to-?do(?:\s+list)?\s*(?:mein\s+)?add\s*(?:karo|kar\s+do)?|"
        r"(?:ek\s+)?task\s+(?:bana\s*(?:do|dena)?|likh\s*(?:do|dena)?|add\s*(?:karo|kar\s+do)?)|"
        r"kaam\s+(?:add|bana\s*(?:do|dena)?))\b|"
        r"(?:टास्क|काम)\s*(?:जोड़(?:ो|ें|ना)|बना\s*(?:दो|देना)|लिख\s*(?:दो|देना))",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\b(?:karo|kar\s+do|kar\s+dena|ka|ki|ke\s+liye|please)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-:;")
    if len(cleaned) >= 2:
        return cleaned[:120].title()
    return "Follow-Up Task"


def _try_parse_correction(
    text: str,
    active_plan_summary: dict | None,
    known_contacts: list[str],
) -> IntelligenceOutput | None:
    """Parse follow-up corrections when there is an active pending plan."""
    if not active_plan_summary or not active_plan_summary.get("has_editable_actions"):
        return None

    pos_text = _strip_negated_clauses(text)
    lower = text.lower()
    pos_lower = pos_text.lower()
    lang = _detect_language(text)
    corrections: list[ProposedCorrection] = []

    if _CANCEL_PLAN_RE.search(pos_lower):
        return IntelligenceOutput(
            kind="correction",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Cancel the pending plan.",
            corrections=[ProposedCorrection(operation="cancel_plan", target_hint="all")],
        )

    # Remove specific action ONLY from non-negated text ("email wala action hata do", "remove reminder")
    remove_m = re.search(
        r"\b(remove|delete|hata\s+do|hatao|cancel|drop|mat\s+bhejna|mat\s+laga)\b",
        pos_lower,
    )
    replace_rec_m = re.search(
        r"\b([A-Za-z]+)\s+ko\s+bhej(?:na|o)?\b|"
        r"\b(?:instead\s+of\s+[A-Za-z]+.*?(?:to|message|email|whatsapp|for)\s+|replace\s+[A-Za-z]+\s+with\s+|send\s+to\s+|"
        r"(?:prepare|send|make)\s+(?:it\s+)?(?:for|to)\s+)([A-Za-z][A-Za-z. ]{1,40}?)(?=\s*\(|\s+(?:instead|not|mat)\b|\s|$)",
        lower,
    )
    if remove_m and not replace_rec_m:
        target = "auto"
        if "email" in pos_lower or "mail" in pos_lower:
            target = "email"
        elif "whatsapp" in pos_lower or "message" in pos_lower or "msg" in pos_lower:
            target = "whatsapp"
        elif "reminder" in pos_lower:
            target = "reminder"
        elif "calendar" in pos_lower or "appointment" in pos_lower or "meeting" in pos_lower or "event" in pos_lower:
            target = "calendar"
        elif "task" in pos_lower:
            target = "task"
        if target != "auto":
            corrections.append(ProposedCorrection(operation="remove_action", target_hint=target))

    # Recipient replacement ("Aman ko mat bhejna, Rahul ko bhejna", "prepare it for Sunita Auntie instead of Vikram")
    _, _, excluded = _extract_negative_constraints(text)
    if replace_rec_m:
        raw_repl = next((g for g in replace_rec_m.groups() if g), "") or ""
        new_rec = raw_repl.strip() or _extract_recipient(text, known_contacts, excluded, active_plan_summary)
        if new_rec:
            target = (
                "email"
                if ("email" in lower or "mail" in lower)
                else ("whatsapp" if ("whatsapp" in lower or "wp" in lower) else "auto")
            )
            corrections.append(
                ProposedCorrection(
                    operation="replace_recipient",
                    target_hint=target,
                    new_recipient_query=new_rec.title() if new_rec.islower() else new_rec,
                )
            )
    elif excluded and not corrections:
        corrections.append(
            ProposedCorrection(
                operation="remove_action",
                target_hint="whatsapp",
                exclude_recipient_query=excluded[0],
            )
        )

    # Reminder offset update ("reminder aadha ghanta pehle kar dena", "half an hour before")
    offset = extract_reminder_offset_minutes(pos_text)
    if offset is not None and (
        "reminder" in pos_lower or "pehle" in pos_lower or "before" in pos_lower or "aadha" in pos_lower or "half" in pos_lower
    ):
        corrections.append(
            ProposedCorrection(
                operation="update_offset",
                target_hint="reminder",
                new_offset_minutes=offset,
            )
        )

    # Date update ("actually kal nahi, parso", "Kal nahi, agle Somwar ko shift kar do", "move it to Friday")
    wd_tok = (
        r"(?:today|tomorrow|aaj|kal|parso|parson|"
        r"(?:(?:this|next|coming|agle|agla|is|अगले|अगला)\s+)?(?:"
        r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
        r"somwar|somvar|mangalwar|mangalvar|budhwar|budhvar|guruwar|guruvar|veerwar|"
        r"shukrawar|shukravar|shaniwar|shanivar|ravivar|raviwar|"
        r"सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार)|\d{4}-\d{2}-\d{2})"
    )
    date_corr_m = re.search(
        rf"(?:nahi|not|नहीं)\s*,?\s*({wd_tok})(?=\W|$)|"
        rf"(?:move|shift|change\s+(?:the\s+)?date|reschedule)\s+(?:(?:it|the\s+(?:event|meeting|appointment))\s+)?to\s+({wd_tok})(?=\W|$)|"
        rf"({wd_tok})\s+(?:ko|को)\s+(?:shift|move|badal|kar\s+do|कर|शिफ्ट)",
        pos_lower,
    )
    if date_corr_m:
        expr = date_corr_m.group(1) or date_corr_m.group(2) or date_corr_m.group(3)
        corrections.append(
            ProposedCorrection(
                operation="update_date",
                target_hint="calendar",
                new_date_expr=expr,
            )
        )

    # Time update ("10 nahi, 11 baje", "actually 9 nahi 10 baje", "just change the time to 6 PM")
    cleaned_for_time = re.sub(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|baje)?\s*(?:nahi|not)\b", " ", pos_lower)
    has_correction_cue = bool(
        re.search(
            r"\b(nahi|instead|actually|make\s+it|change\s+(?:the\s+|its\s+)?(?:time\s+)?to|"
            r"update\s+(?:the\s+|its\s+)?(?:time\s+)?to|shift\s+(?:the\s+)?(?:time\s+)?to|"
            r"reschedule\s+(?:to|for)|kar\s+do|कर\s+दो)\b",
            pos_lower,
        )
    )
    if has_correction_cue and offset is None:
        h, m, mer, _ambig, t_inv, t_err = _resolve_time_internal(cleaned_for_time)
        if t_inv:
            from app.core.errors import ValidationDomainError
            raise ValidationDomainError(t_err or "Invalid time in correction.")
        if h is not None:
            new_mer = mer if mer in {"am", "pm"} else None
            hour_12_or_24 = h
            time_target = (
                "reminder"
                if ("reminder" in lower and not any(w in lower for w in ("calendar", "appointment", "meeting", "event")))
                else "calendar"
            )
            corrections.append(
                ProposedCorrection(
                    operation="update_time",
                    target_hint=time_target,
                    new_hour=hour_12_or_24,
                    new_minute=m or 0,
                    new_meridiem=new_mer,  # type: ignore[arg-type]
                )
            )

    if corrections:
        return IntelligenceOutput(
            kind="correction",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Update pending plan based on user's correction.",
            corrections=corrections,
        )
    return None


def parse_command_deterministic(
    text: str,
    reference_now_utc: datetime,
    tz_name: str = "Asia/Kolkata",
    known_contacts: list[str] | None = None,
    active_plan_summary: dict | None = None,
) -> IntelligenceOutput:
    """Deterministic multilingual (English / Hindi / Hinglish) intent and entity parser."""
    known = known_contacts or []
    lang = _detect_language(text)

    if _UNSUPPORTED_PATTERNS.search(text) or _NON_ACTIONABLE_CHAT_PATTERNS.search(text):
        return IntelligenceOutput(
            kind="unsupported",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Request rejected by safety policy.",
            unsupported_reason=(
                "AutoCore cannot execute system commands, arbitrary code, financial payments, general Q&A/entertainment, or restricted operations. "
                "Supported actions are local calendar events, .ics exports, tasks, reminders, WhatsApp drafts, and email drafts."
            ),
        )

    # Check contextual corrections against an existing pending plan first
    correction_result = _try_parse_correction(text, active_plan_summary, known)
    if correction_result is not None:
        return correction_result

    block_wa, block_email, excluded = _extract_negative_constraints(text)
    pos_clause_text = _strip_negated_clauses(text)
    command_clause, payload_body = _split_message_payload_clause(pos_clause_text)

    has_calendar = bool(_CALENDAR_CUES.search(command_clause))
    has_reminder = bool(_REMINDER_CUES.search(command_clause))
    has_whatsapp = bool(_WHATSAPP_CUES.search(command_clause)) and not block_wa
    has_email = bool(_EMAIL_CUES.search(command_clause)) and not block_email
    if has_calendar and (has_email or has_whatsapp):
        explicit_schedule_verb = bool(
            re.search(
                r"\b(calendar|calender|schedule|schedle|book|add|create|set|put|rakh|daal|dal|jaana\s+hai|jana\s+hai|milna\s+hai)\b|"
                r"(?:calendar|calender|appointment|apointment|meeting|event|briefing|session|visit|class|doctor|डॉक्टर|मीटिंग|अपॉइंटमेंट|बैठक|समीक्षा).{0,40}(?:\b(?:add|kar\s+do|kar\s+dena|karo|karna|rakh|daal|dal|book|put)\b|ऐड|एड|जोड़|बना|रख|करो|करें|डाल)|"
                r"कैलेंडर|शेड्यूल|जोड़|लगाएं|जाना\s+है|जानी\s+है|पहुँचना\s+है|मिलना\s+है|डाल\s+(?:दो|देना)",
                command_clause,
                re.IGNORECASE,
            )
        )
        if not explicit_schedule_verb:
            has_calendar = False
    elif has_calendar:
        # Also allow implicit Hindi/Hinglish visit statements ("कल सुबह 9 बजे डॉक्टर के पास जाना है")
        pass
    has_task_complete = bool(_TASK_COMPLETE_CUES.search(command_clause))
    has_task_create = bool(_TASK_CREATE_CUES.search(command_clause)) and not has_task_complete
    has_ics = bool(_ICS_CUES.search(command_clause))

    uncertainty_hint, conflict_note, conflict_opts = _detect_conflicting_or_uncertain_intent(
        text, known, has_whatsapp, has_email, excluded
    )

    # If user says "Aman ko mat bhejna" without a replacement, don't generate a WhatsApp action for Aman
    dt_res = resolve_datetime(text, reference_now_utc, tz_name)
    if dt_res.date_invalid or dt_res.time_invalid:
        from app.core.errors import ValidationDomainError
        raise ValidationDomainError(dt_res.invalid_reason or "Invalid date or time in command.")
    offset_min = extract_reminder_offset_minutes(text)

    has_cal_entity = bool(_CALENDAR_CUES.search(command_clause))
    if has_ics:
        # Distinguish "Export existing <event> to ICS" vs bare "Export .ics" (unsupported) vs "Schedule <event> and export ICS"
        pre_ics = re.split(r"\.?\bics\b|आईसीएस", command_clause, maxsplit=1, flags=re.IGNORECASE)[0]
        has_cal_create_verb = bool(
            re.search(
                r"\b(add|schedule|schedle|create|book|set|put|rakh|daal|dal|banao)\b|बनाओ|जोड़|रख|डाल",
                pre_ics,
                re.IGNORECASE,
            )
        ) and not bool(re.search(r"\b(export|download)\b", pre_ics, re.IGNORECASE))
        if has_calendar and not has_cal_create_verb and dt_res.hour is None and not has_email and not has_whatsapp:
            has_calendar = False

    if (
        has_ics
        and not has_calendar
        and not has_whatsapp
        and not has_email
        and (
            dt_res.hour is not None
            or re.search(r"\b(add|schedule|create|book|set)\b|बनाओ|जोड़", command_clause, re.IGNORECASE)
        )
        and has_cal_entity
    ):
        has_calendar = True

    actions: list[ProposedActionSpec] = []
    cal_ref: str | None = None
    event_title = _extract_event_title(text)

    if has_calendar:
        cal_ref = "act_cal"
        cal_params: dict = {
            "title": event_title,
            "start_at_utc": None if (conflict_note or dt_res.dst_nonexistent) else (dt_res.start_at_utc.isoformat() if dt_res.start_at_utc else None),
            "end_at_utc": None if (conflict_note or dt_res.dst_nonexistent) else ((dt_res.start_at_utc + timedelta(minutes=60)).isoformat() if dt_res.start_at_utc else None),
            "duration_minutes": 60,
            "timezone": dt_res.timezone,
            "date_missing": bool(conflict_note or dt_res.date_missing),
            "time_ambiguous": dt_res.time_ambiguous or dt_res.kal_ambiguous,
            "ambiguity_note": conflict_note or dt_res.ambiguity_note,
        }
        if conflict_opts:
            cal_params["conflict_options"] = conflict_opts
        elif dt_res.dst_options:
            cal_params["conflict_options"] = dt_res.dst_options
        if uncertainty_hint:
            cal_params["uncertainty_prompt"] = uncertainty_hint
        if dt_res.time_ambiguous and dt_res.hour is not None:
            cal_params["hour_hint"] = dt_res.hour
            cal_params["minute_hint"] = dt_res.minute or 0
        if not conflict_note and dt_res.date_resolved is not None and dt_res.time_missing:
            cal_params["date_hint"] = dt_res.date_resolved.isoformat()
        if not conflict_note and dt_res.date_missing and not dt_res.time_missing and not dt_res.time_ambiguous and dt_res.hour is not None:
            cal_params["time_hint"] = f"{dt_res.hour:02d}:{dt_res.minute or 0:02d}"

        actions.append(
            ProposedActionSpec(
                ref_id=cal_ref,
                action_type="calendar_create_event",
                params=cal_params,
                depends_on_refs=[],
                data_dependency_refs=[],
                human_title=f"Add calendar event: {event_title}",
                human_description=f"Create local calendar event '{event_title}'.",
            )
        )

    if has_ics and (cal_ref or has_cal_entity):
        actions.append(
            ProposedActionSpec(
                ref_id="act_ics",
                action_type="calendar_export_ics",
                params={"source_action_ref": cal_ref, "title": event_title},
                depends_on_refs=[cal_ref] if cal_ref else [],
                data_dependency_refs=[cal_ref] if cal_ref else [],
                human_title="Prepare .ics calendar export",
                human_description=f"Generate .ics file for '{event_title}'.",
            )
        )

    if has_task_create:
        task_title = _extract_task_title(pos_clause_text) if not has_calendar else f"Follow up: {event_title}"
        actions.append(
            ProposedActionSpec(
                ref_id="act_task_new",
                action_type="task_create",
                params={
                    "title": task_title,
                    "due_at_utc": dt_res.start_at_utc.isoformat() if dt_res.start_at_utc else None,
                    "timezone": dt_res.timezone,
                },
                depends_on_refs=[],
                data_dependency_refs=[],
                human_title=f"Create task: {task_title}",
                human_description=f"Add local task '{task_title}'.",
            )
        )

    if has_task_complete:
        task_q = re.sub(
            r"\b(mark|complete|finish|done|the|task|as|ho\s+gaya|kar\s+do|karna)\b",
            " ",
            text,
            flags=re.IGNORECASE,
        )
        task_q = re.sub(r"\s+", " ", task_q).strip(" ,.-") or _extract_event_title(text)
        actions.append(
            ProposedActionSpec(
                ref_id="act_task_done",
                action_type="task_complete",
                params={"task_title_query": task_q[:120]},
                depends_on_refs=[],
                data_dependency_refs=[],
                human_title="Complete matching task",
                human_description=f"Mark task matching '{task_q[:80]}' as completed.",
            )
        )

    if has_reminder:
        rem_params: dict = {
            "title": f"Reminder: {event_title}" if has_calendar else event_title,
            "timezone": dt_res.timezone,
            "time_ambiguous": dt_res.time_ambiguous or dt_res.kal_ambiguous,
        }
        deps: list[str] = []
        data_deps: list[str] = []
        if cal_ref:
            rem_params["source_action_ref"] = cal_ref
            if offset_min is not None:
                rem_params["offset_minutes"] = offset_min
                if dt_res.start_at_utc:
                    rem_params["remind_at_utc"] = (dt_res.start_at_utc - timedelta(minutes=offset_min)).isoformat()
            else:
                # Never silently invent a reminder offset when omitted
                rem_params["offset_minutes"] = None
                rem_params["remind_at_utc"] = None
            deps = [cal_ref]
            data_deps = [cal_ref]
        else:
            rem_params["remind_at_utc"] = dt_res.start_at_utc.isoformat() if dt_res.start_at_utc else None
            if dt_res.time_ambiguous and dt_res.hour is not None:
                rem_params["hour_hint"] = dt_res.hour
                rem_params["minute_hint"] = dt_res.minute or 0
            if dt_res.date_resolved is not None and dt_res.time_missing:
                rem_params["date_hint"] = dt_res.date_resolved.isoformat()
            if dt_res.date_missing and not dt_res.time_missing and not dt_res.time_ambiguous and dt_res.hour is not None:
                rem_params["time_hint"] = f"{dt_res.hour:02d}:{dt_res.minute or 0:02d}"

        actions.append(
            ProposedActionSpec(
                ref_id="act_rem",
                action_type="reminder_create",
                params=rem_params,
                depends_on_refs=deps,
                data_dependency_refs=data_deps,
                human_title=f"Set reminder: {rem_params['title']}",
                human_description="Configure local reminder.",
            )
        )

    if has_whatsapp:
        inline_phone = _extract_inline_phone(text)
        recipient = _extract_recipient(text, known, excluded, active_plan_summary) or ""
        # Contradiction fallback: if message explicitly conflicts with negative constraint for a recipient, allow clarification
        if not recipient and uncertainty_hint and excluded:
            recipient = excluded[0]
        if recipient or inline_phone:
            disp_rec = recipient or inline_phone or "Recipient"
            tmpl = f"Hi {disp_rec}, quick update: {event_title} is scheduled for {{datetime}}."
            msg = tmpl
            data_deps = [cal_ref] if cal_ref else []
            wa_params: dict = {
                "recipient_query": disp_rec,
                "message": msg if cal_ref else (payload_body or f"Hi {disp_rec}, {text}"),
                "source_action_ref": cal_ref,
                "message_template": tmpl if cal_ref else None,
            }
            if inline_phone:
                wa_params["phone_e164"] = inline_phone
            if uncertainty_hint and not cal_ref:
                wa_params["uncertainty_prompt"] = uncertainty_hint
            # Note: WhatsApp draft has a DATA dependency on the event time, NOT a mandatory execution dependency
            actions.append(
                ProposedActionSpec(
                    ref_id="act_wa",
                    action_type="whatsapp_prepare",
                    params=wa_params,
                    depends_on_refs=[],
                    data_dependency_refs=data_deps,
                    human_title=f"Prepare WhatsApp message for {disp_rec}",
                    human_description=f"Prepare WhatsApp draft for {disp_rec} (requires your Send tap).",
                )
            )
        elif not excluded:
            # Missing recipient -> still add action so Clarification Engine asks who to message
            actions.append(
                ProposedActionSpec(
                    ref_id="act_wa",
                    action_type="whatsapp_prepare",
                    params={
                        "recipient_query": "unknown",
                        "message": f"Update regarding {event_title}.",
                        "source_action_ref": cal_ref,
                    },
                    depends_on_refs=[],
                    data_dependency_refs=[cal_ref] if cal_ref else [],
                    human_title="Prepare WhatsApp message",
                    human_description="Prepare WhatsApp draft (recipient needs clarification).",
                )
            )

    if has_email:
        inline_email = _extract_inline_email(text)
        recipient = _extract_recipient(text, known, excluded, active_plan_summary) or (inline_email or "unknown")
        tmpl = f"Hello {recipient},\n\nThis is a note regarding {event_title} scheduled for {{datetime}}.\n\nRegards"
        email_params: dict = {
            "recipient_query": recipient,
            "subject": f"Update: {event_title}",
            "body": tmpl if cal_ref else (payload_body or f"Hello,\n\n{text}\n"),
            "source_action_ref": cal_ref,
            "body_template": tmpl if cal_ref else None,
        }
        if inline_email:
            email_params["recipient_email"] = inline_email
        actions.append(
            ProposedActionSpec(
                ref_id="act_email",
                action_type="email_draft",
                params=email_params,
                depends_on_refs=[],
                data_dependency_refs=[cal_ref] if cal_ref else [],
                human_title=f"Prepare email draft for {recipient}",
                human_description="Prepare local email draft.",
            )
        )

    if actions and uncertainty_hint and not any("uncertainty_prompt" in a.params for a in actions):
        actions[0].params["uncertainty_prompt"] = uncertainty_hint

    if not actions:
        return IntelligenceOutput(
            kind="unsupported",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Could not map instruction to a supported action.",
            unsupported_reason=(
                "I could not match this instruction to a supported local action "
                "(calendar event, .ics export, task, reminder, WhatsApp draft, or email draft)."
            ),
        )

    return IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="deterministic_fallback",
        language_detected=lang,  # type: ignore[arg-type]
        summary=f"Prepared {len(actions)} proposed action(s) from your instruction.",
        actions=actions,
        excluded_recipients=excluded,
    )


def is_high_confidence_fast_path(text: str, out: IntelligenceOutput) -> bool:
    """Return True when deterministic parsing completely and unambiguously resolves a clear command."""
    if out.kind != "new_plan" or not out.actions:
        return False
    # Never fast-path commands with uncertain/conflicting hints (let planner/clarification handle)
    for act in out.actions:
        if "conflict_options" in act.params or "uncertainty_prompt" in act.params:
            return False
        if act.action_type == "calendar_create_event" and act.params.get("date_missing"):
            return False
        if act.action_type == "reminder_create" and not act.params.get("remind_at_utc") and act.params.get("offset_minutes") is None:
            return False
        if act.action_type in {"whatsapp_prepare", "email_draft"} and act.params.get("recipient_query") in {"", "unknown"}:
            return False
    # If a compound conjunction connects multiple clauses but only 1 action parsed, let LFM3 check for second action
    if len(out.actions) == 1 and re.search(r"\b(?:and|aur|plus)\b|और", text, re.IGNORECASE) and len(text.split()) > 10:
        return False
    # High confidence when explicit domain anchors + structured entities matched cleanly
    return len(text.split()) <= 28
