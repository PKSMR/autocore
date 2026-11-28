from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.planning.datetime_resolver import (
    _resolve_time_internal,
    extract_reminder_offset_minutes,
    normalize_relative_date_expr,
    resolve_datetime,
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
    r"order\s+(?:(?!\btask\b|\breminder\b|\bcalendar\b|\bwhatsapp\b|\bemail\b).){1,80}"
    r"\b(?:from\s+(?:swiggy|zomato|uber\s*eats|amazon|flipkart|blinkit|zepto|instamart)|"
    r"on\s+(?:swiggy|zomato|amazon|flipkart)|for\s+(?:dinner|lunch|breakfast))|"
    r"navigate\s+to|directions\s+to|google\s+maps|who\s+(?:are|is)\s+(?:you|the\s+president|pm)|"
    r"how\s+are\s+you"
    r")\b",
    re.IGNORECASE,
)

_FULL_NEGATIVE_REFUSAL_RE = re.compile(
    r"\b(?:forget\s+it|never\s+mind|don'?t\s+(?:create|add|do|save|send|make|set)\s+any(?:thing)?|"
    r"chhod\s+do|rehne\s+do|kuch(?:h)?\s+(?:bhi\s+)?(?:mat|nahi)\s*(?:karo|karna|bhejna|save|add)?)\b|"
    r"(?:^|[,;.!?]\s*)(?:mat\s+karo|मत\s+करो)\s*[.!?।]*$|"
    r"(?:रहने\s+दो|छोड़\s+दो|नहीं\s+करना\s+है|"
    r"कुछ\s+भी\s+(?:सेव|ऐड|बना\w*|लगा\w*|कर\w*|भेज\w*)\s*(?:मत|नहीं)|"
    r"किसी\s+को\s+(?:कोई\s+)?(?:मैसेज|ईमेल|व्हाट्स\s*[एऐ]प)?\s*नहीं\s+भेजना)",
    re.IGNORECASE,
)

_CANCEL_PLAN_RE = re.compile(
    r"\b((?:cancel|abort|discard|drop)\s+(?:(?:this|the|entire|whole|all|current|pending|full|pura|poora|of)\s+)*plan|"
    r"cancel\s+everything|sab\s+cancel|pura\s+plan\s+cancel|poora\s+plan\s+cancel|"
    r"(?<!bas\s)(?<!sirf\s)rehne\s+do|chhod\s+do|mat\s+karo\s+kuch|पूरा\s+प्लान\s+(?:कैंसल|रद्द))\b",
    re.IGNORECASE,
)

_CALENDAR_CUES = re.compile(
    r"\b(calendar|calender|appointment|apointment|meeting|schedule|schedle|scedul\w*|event|doctor|clinic|dentist|hospital|interview|"
    r"checkup|check-up|consultation|standup(?!\s+comedy)|briefing|workshop|webinar|"
    r"block\s+(?:half\s+an?\s+hour|\d+\s*(?:min|minute|minutes|hour|hours|hr|hrs)|time|slot|my\s+calendar|this|next|coming|today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?:daily|team|client|weekly|morning)\s+(?:standup|sync)|"
    r"(?:client|family|team|doctor|standup|sync|parent[- ]teacher|vendor|bank|sales|status|review)\s+call|call\s+with|"
    r"(?:roadmap|project|quarterly|budget|sprint|performance|design|annual)\s+review|"
    r"dental\s+cleaning|dental\s+visit|"
    r"(?:pharmacy|clinic|doctor|hospital|dentist|therapy|physio(?:therapy)?|bank|temple|branch|site|office)\s+visit|"
    r"(?:gym|workout|yoga|therapy|physio(?:therapy)?|training|study|dance|music)\s+(?:class|classes|session))\b|"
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
    r"\b((?:add|create|note\s+down|write|make)\s+(?:a\s+|new\s+|two\s+|three\s+)?(?:[\w-]+\s+)?tasks?|task(?:\s+(?:bhi|ko))?\s+(?:add|bana\s*(?:do|dena)?|likh\s*(?:do|dena)?)|"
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


_QUOTED_SPAN_RE = re.compile(
    r'"[^"\n]{1,500}"|(?<![\w])\'[^\'\n]{1,500}\'(?![\w])|“[^”\n]{1,500}”'
)


def _mask_quoted_spans(text: str) -> tuple[str, list[str]]:
    """Replace quoted message/title payloads with placeholders for safe cue/negation scanning."""
    quoted: list[str] = []

    def _repl(m: re.Match[str]) -> str:
        idx = len(quoted)
        quoted.append(m.group(0))
        return f" __QUOTED_{idx}__ "

    return _QUOTED_SPAN_RE.sub(_repl, text), quoted


@dataclass(slots=True)
class NegativeConstraints:
    blocked_actions: set[str]
    excluded_recipients: list[str]
    block_whatsapp: bool
    block_email: bool


_CLAUSE_BREAK_LOOKAHEAD = (
    r"(?:[,;.!?]|"
    r"\b(?:just|instead|but(?!\s+not)|only|also)\b|"
    r"\band\s+(?:add|create|schedule|book|set|send|message|whatsapp|email|draft|remind|export|mark|complete|finish|ping)\b|"
    r"$)"
)

_NEGATED_ACTION_CLAUSE_RE = re.compile(
    rf"(?:,?\s*\bwithout\b)\s+(?:(?!{_CLAUSE_BREAK_LOOKAHEAD}).)+|"
    rf"(?:,?\s*\bbut\s+not\b)\s+(?:(?!{_CLAUSE_BREAK_LOOKAHEAD}).)+|"
    rf"\b(?:don'?t|do\s+not|never|skip)\s+(?:cancel|abort|discard|drop|remove|delete|"
    rf"send(?:ing)?|whatsapp|message|msg|email|mail|inform|tell|ping|"
    rf"add(?:ing)?|creat(?:e|ing)|schedul(?:e|ing)|book(?:ing)?|export(?:ing)?|set(?:ting)?|remind(?:ing)?)\b"
    rf"(?:(?!{_CLAUSE_BREAK_LOOKAHEAD}).)*|"
    r"\bno\s+(?:reminder|reminders|ics|icalendar|export|email|e-?mail|whatsapp|wp|message|msg|task|tasks|calendar\s+event)\b|"
    r"\b[A-Za-z\u0900-\u097F.]+\s+ko\s+(?:whatsapp|wp|message|msg|email|mail)?\s*(?:mat|nahi)\s*(?:bhej(?:na|o)?|bata(?:na|o)?|kar(?:na|o)?)?\b|"
    r"[A-Za-z\u0900-\u097F.]+\s+को\s+(?:व्हाट्स\s*[एऐ]प|मैसेज|ईमेल)?\s*(?:मत|नहीं)\s*(?:भेज(?:ना|ो)?|बता(?:ना|ओ)?|कर(?:ना|ो|ें)?)?|"
    r"\b(?:reminder|ics|export|email|e-?mail|whatsapp|wp|message|msg|task|kaam)\b[^,;.!?]{0,28}\b(?:mat|nahi)\s*(?:lagana|laga(?:o|na|dena)?|karna|kar(?:o|na|dena)?|bhejna|bhej(?:o|na)?|banana|bana(?:o|na)?|jodna)\b|"
    r"(?:रिमाइंडर|आईसीएस|एक्सपोर्ट|ईमेल|व्हाट्स\s*[एऐ]प|मैसेज|टास्क)\s*(?:मत|नहीं)\s*(?:लगा(?:ना|ओ)?|कर(?:ना|ओ|ें)?|भेज(?:ना|ओ)?|बना(?:ना|ओ)?)?|"
    r"\b(?:bina)\s+[^,;.!?]{1,40}?\b(?:ke|liye|kar(?:e|ke)?|lagaye)\b|"
    r"\b(?:cancel|abort|remove|delete|hatao|hata\s+do)\s+mat(?:\s+kar(?:na|o)?)?\b",
    re.IGNORECASE,
)

_NEGATED_CANCEL_VERB_RE = re.compile(
    r"^\s*(?:don'?t|do\s+not|never|skip)?\s*(?:cancel|abort|discard|drop|remove|delete|hatao|hata\s+do)\b",
    re.IGNORECASE,
)
_OVERRIDE_MARKER_RE = re.compile(
    r"\b(?:actually|wait|on\s+second\s+thought|instead|balki)\b",
    re.IGNORECASE,
)


def _has_full_negative_refusal(text: str) -> bool:
    """Return True when the utterance expresses a full do-nothing/refusal intent with no positive override."""
    unquoted, _ = _mask_quoted_spans(text)
    if not _FULL_NEGATIVE_REFUSAL_RE.search(unquoted):
        return False
    ovr_m = _OVERRIDE_MARKER_RE.search(unquoted)
    check_span = unquoted[ovr_m.end():] if ovr_m else unquoted
    if ovr_m and _FULL_NEGATIVE_REFUSAL_RE.search(check_span):
        return True
    pos_span = _strip_negated_clauses(check_span)
    if any(
        cue.search(pos_span)
        for cue in (
            _CALENDAR_CUES,
            _REMINDER_CUES,
            _WHATSAPP_CUES,
            _EMAIL_CUES,
            _TASK_CREATE_CUES,
            _TASK_COMPLETE_CUES,
            _ICS_CUES,
        )
    ):
        return False
    return True


def _strip_negated_clauses(text: str) -> str:
    """Remove explicitly negated action clauses before positive intent/conflict detection."""
    unquoted, quoted = _mask_quoted_spans(text)
    cleaned = _NEGATED_ACTION_CLAUSE_RE.sub(" ", unquoted)
    for idx, q in enumerate(quoted):
        cleaned = cleaned.replace(f"__QUOTED_{idx}__", q)
    return re.sub(r"\s+", " ", cleaned).strip()


def extract_negative_constraints_detailed(text: str) -> NegativeConstraints:
    """Detect explicit exclusions across channels, actions, and recipients (ignoring quoted payloads)."""
    unquoted, _ = _mask_quoted_spans(text)
    lower = unquoted.lower()
    excluded: list[str] = []
    rec_stop = {
        "whatsapp", "wp", "email", "mail", "message", "msg", "reminder", "reminders",
        "sab", "koi", "kuch", "a", "an", "any", "the", "him", "her", "them",
        "calendar", "event", "meeting", "appointment", "task", "ics", "file", "it", "this", "that",
    }
    for pat in (
        r"\b((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Za-z]+)\s+ko\s+mat\s+bhej",
        r"\b((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Za-z]+)\s+ko\s+(?:message|whatsapp|email)\s+mat\b",
        r"\b((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Za-z]+)\s+ko\s+nahi\b",
        r"\b(?:don'?t|do\s+not|no|never|skip|without)\s+(?:send(?:ing)?\s+(?:(?:a|an|the)\s+)?(?:whatsapp|wp|message|msg|email|mail)\s+to\s+|send(?:ing)?\s+|(?:message|messag(?:e|ing)|whatsapp|email|e-?mail|mail|inform|tell|ping)\s+)((?:(?:dr|mr|mrs|ms)\.?\s+)?[A-Za-z]+)(?=\s+(?:a\s+message|an?\s+email|message|email|whatsapp|msg)\b|\W|$)",
        r"((?:(?:डॉ\.?\s+)?[\u0900-\u097F]+|[A-Za-z]+))\s+को\s+(?:व्हाट्स\s*[एऐ]प|मैसेज|ईमेल)?\s*(?:मत|नहीं)\s*(?:भेज|बता|कर)",
    ):
        for m in re.finditer(pat, unquoted, re.IGNORECASE):
            cand = m.group(1).strip()
            if cand and cand.lower() not in rec_stop:
                excluded.append(cand)

    blocked_actions: set[str] = set()
    for m in _NEGATED_ACTION_CLAUSE_RE.finditer(unquoted):
        span = m.group(0)
        span_l = span.lower()
        # Negating cancellation ("do not cancel the appointment") must NOT block calendar_create_event
        if _NEGATED_CANCEL_VERB_RE.search(span_l) or re.search(r"\b(?:cancel|abort|remove|delete|hatao|hata\s+do)\s+mat\b", span_l):
            continue
        if _REMINDER_CUES.search(span) or re.search(r"\breminders?\b|रिमाइंडर", span_l):
            blocked_actions.add("reminder_create")
        if _ICS_CUES.search(span) or re.search(r"\b(?:ics|icalendar|export(?:ing)?)\b|आईसीएस", span_l):
            blocked_actions.add("calendar_export_ics")
        if _TASK_CREATE_CUES.search(span) or re.search(r"\btasks?\b|टास्क", span_l):
            blocked_actions.add("task_create")
        if _WHATSAPP_CUES.search(span):
            blocked_actions.add("whatsapp_prepare")
        if _EMAIL_CUES.search(span) or re.search(r"\be-?mail\b|ईमेल", span_l):
            blocked_actions.add("email_draft")
        if _CALENDAR_CUES.search(span):
            blocked_actions.add("calendar_create_event")

    # Standalone Hindi/Hinglish channel exclusions outside clause matches
    neg_wa_raw = ("whatsapp_prepare" in blocked_actions) or bool(
        re.search(
            r"(?:whatsapp|wp|message|msg|bata)\s+(?:mat|nahi|na|don'?t|do\s+not)\b|"
            r"\b(?:don'?t|do\s+not|no|without|mat|nahi)\s+(?:send(?:ing)?\s+)?(?:a\s+|an\s+|any\s+)?(?:whatsapp|wp|message|msg)\b|"
            r"(?:व्हाट्स\s*[एऐ]प|मैसेज)\s*(?:मत|नहीं)\s*(?:भेज(?:ना|ो)?|कर(?:ना|ो|ें)?)",
            lower,
        )
    )
    neg_email_raw = ("email_draft" in blocked_actions) or bool(
        re.search(
            r"(?:e-?mail|mail)\s+(?:mat|nahi|na|don'?t|do\s+not)\b|"
            r"\b(?:don'?t|do\s+not|no|without|mat|nahi)\s+(?:send(?:ing)?\s+)?(?:an?\s+|any\s+)?(?:e-?mail|mail)\b|"
            r"ईमेल\s*(?:मत|नहीं)\s*(?:भेजना|करना)",
            lower,
        )
    )

    stripped_pos = _NEGATED_ACTION_CLAUSE_RE.sub(" ", unquoted)
    has_other_pos_wa = bool(excluded) and bool(_WHATSAPP_CUES.search(stripped_pos))
    has_other_pos_email = bool(excluded) and bool(_EMAIL_CUES.search(stripped_pos))
    block_whatsapp = neg_wa_raw and not has_other_pos_wa
    block_email = neg_email_raw and not has_other_pos_email
    if not block_whatsapp:
        blocked_actions.discard("whatsapp_prepare")
    else:
        blocked_actions.add("whatsapp_prepare")
    if not block_email:
        blocked_actions.discard("email_draft")
    else:
        blocked_actions.add("email_draft")

    # Explicit override marker ("actually, do add a reminder", "instead set a reminder")
    ovr_m = _OVERRIDE_MARKER_RE.search(unquoted)
    if ovr_m:
        tail = unquoted[ovr_m.end():]
        tail_pos = _NEGATED_ACTION_CLAUSE_RE.sub(" ", tail)
        if _REMINDER_CUES.search(tail_pos):
            blocked_actions.discard("reminder_create")
        if _ICS_CUES.search(tail_pos):
            blocked_actions.discard("calendar_export_ics")
        if _TASK_CREATE_CUES.search(tail_pos):
            blocked_actions.discard("task_create")
        if _CALENDAR_CUES.search(tail_pos):
            blocked_actions.discard("calendar_create_event")
        if _WHATSAPP_CUES.search(tail_pos):
            blocked_actions.discard("whatsapp_prepare")
            block_whatsapp = False
        if _EMAIL_CUES.search(tail_pos):
            blocked_actions.discard("email_draft")
            block_email = False

    return NegativeConstraints(
        blocked_actions=blocked_actions,
        excluded_recipients=list(dict.fromkeys(excluded)),
        block_whatsapp=block_whatsapp,
        block_email=block_email,
    )


def _extract_negative_constraints(text: str) -> tuple[bool, bool, list[str]]:
    """Detect explicit negative instructions like 'email mat bhejna' or 'Aman ko mat bhejna'."""
    nc = extract_negative_constraints_detailed(text)
    return nc.block_whatsapp, nc.block_email, nc.excluded_recipients


def _split_message_payload_clause(text: str) -> tuple[str, str | None]:
    """Separate a message-wrapper command clause from its reported/quoted body content.

    Prevents e.g. 'Aman ko WhatsApp message prepare karo ki kal 10 baje clinic jana hai'
    or 'Message Aman "do not cancel"' from triggering unintended actions/negations.
    """
    unquoted, quoted = _mask_quoted_spans(text)
    has_explicit_multi_action = bool(
        re.search(
            r"(?:\bcalendar\s+mein\s+add|\bschedule\s+|\badd\s+.+\b(?:to\s+calendar|meeting|appointment)\b|\breminder\s+(?:laga|set)\b)",
            unquoted,
            re.IGNORECASE,
        )
    )
    if not (_WHATSAPP_CUES.search(unquoted) or _EMAIL_CUES.search(unquoted)) or has_explicit_multi_action:
        return text, None

    if quoted and not (_CALENDAR_CUES.search(unquoted) or _REMINDER_CUES.search(unquoted)):
        last_q = quoted[-1]
        header = re.sub(rf"__QUOTED_{len(quoted) - 1}__", "", unquoted)
        for idx, q in enumerate(quoted[:-1]):
            header = header.replace(f"__QUOTED_{idx}__", q)
        header = re.sub(r"\s+", " ", header).strip(" :")
        body = last_q[1:-1].strip()
        if body:
            return header, body

    m = re.search(
        r"(?:\b(?:prepare\s+karo|bhej(?:o|na)?|send|draft|write|likho|inform|tell|bata\s+do|message)\b|"
        r"तैयार\s+कर(?:ो|ें|ना)|लिख(?:ो|ें|ना)|भेज(?:ो|ें|ना)|बता(?:ओ|एं|ना)|"
        r"(?:मैसेज|ईमेल|ड्राफ्ट)\s+(?:तैयार\s+कर|बना|लिख|भेज)(?:ो|ें|ना)?)"
        r".{0,35}?(?:\b(?:ki|that|saying|stating|mentioning)\b|कि)\s+(.+)$",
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
        if re.search(
            rf"\b(?:whatsapp|wp|message|msg|email|mail|inform|tell)\s+{re.escape(ex)}\b|\b{re.escape(ex)}\s+ko\s+(?:whatsapp|bata|bhejo|message)\b",
            positive_lower,
            re.IGNORECASE,
        ):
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
        "uh", "uhh", "um", "umm", "er", "err", "ah", "hmm", "hmmm", "it", "this", "that", "someone", "somebody",
        "कल", "आज", "परसों", "सुबह", "शाम", "रात", "कैलेंडर", "रिमाइंडर", "ईमेल", "व्हाट्सएप", "मैसेज", "डॉक्टर", "ड्राफ्ट",
    }

    # Strip trailing connector words like 'at'/'for'/'about' captured next to inline email/phone
    hon_pat = (
        r"(?:^|\s)((?:dr|mr|mrs|ms|prof)\.?\s+[A-Za-z]+(?:\s+[A-Z][a-z]+)?)\s+(?:at|on|ko|to|ke\s+saath|with|without|about|regarding|for|par)\b|"
        r"\b(?:inform|tell|message|whatsapp|email|mail|ping|text|dm|notify|send\s+to|to)\s+((?:dr|mr|mrs|ms|prof)\.?\s+[A-Za-z]+(?:\s+[A-Z][a-z]+)?)(?=\s+(?:at|on|about|regarding|for)\b|\s|$)|"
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

    # Check English patterns: "to <Name>", "inform <Name>", "tell <Name>", "message <Name>", "ping <Name>"
    for pat in (
        r"\b(?:inform|tell|message|whatsapp|email|mail|ping|text|dm|notify)\s+(?:my\s+(?:son|daughter|wife|husband|brother|sister|friend)\s+)?([A-Za-z][A-Za-z]+(?:\s+[A-Z][a-z]+)?)\b",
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
            src_tr = str(active_plan_summary.get("source_transcript") or "")
            if src_tr:
                src_rec = _extract_recipient(src_tr, known_contacts, excluded, None)
                if src_rec and src_rec.lower() not in excluded_l:
                    return src_rec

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


def _extract_duration_minutes_with_flag(text: str) -> tuple[int, bool]:
    """Extract explicit calendar event duration in minutes and whether it was explicitly specified."""
    lower = text.lower()
    m_range = re.search(
        r"\bfrom\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm))\s+to\s+(\d{1,2}(?::\d{2})?\s*(?:am|pm))\b",
        lower,
    )
    if m_range:
        h1, min1, _m1, a1, _i1, _e1 = _resolve_time_internal(m_range.group(1))
        h2, min2, _m2, a2, _i2, _e2 = _resolve_time_internal(m_range.group(2))
        if h1 is not None and h2 is not None and not a1 and not a2:
            diff = (h2 * 60 + (min2 or 0)) - (h1 * 60 + (min1 or 0))
            if 5 <= diff <= 1440:
                return diff, True

    if re.search(r"\b(?:block|for)\s+(?:half\s+an?\s+hour|30\s*(?:min|mins|minute|minutes))\b(?!\s*(?:before|prior|pehle|pahle))", lower):
        return 30, True
    m_dur = re.search(
        r"\b(?:block|for)\s+(\d{1,3})\s*(min|mins|minute|minutes|hour|hours|hr|hrs)\b(?!\s*(?:before|prior|pehle|pahle))",
        lower,
    )
    if m_dur:
        val = int(m_dur.group(1))
        unit = m_dur.group(2)
        mins = val * 60 if unit.startswith(("h")) else val
        if 5 <= mins <= 1440:
            return mins, True
    return 60, False


def _extract_duration_minutes(text: str) -> int:
    """Extract explicit calendar event duration in minutes (ignoring 'before/pehle' reminder offsets)."""
    mins, _explicit = _extract_duration_minutes_with_flag(text)
    return mins


def _extract_multi_calendar_titles(text: str) -> list[str] | None:
    """Detect explicit multi-meeting requests such as 'two overlapping meetings ...: X and Y'."""
    m = re.search(
        r"\b(?:two|2)\s+(?:overlapping\s+)?(?:meetings|events|appointments|calls|sessions)\b[^:]{0,60}:\s*(.+)$",
        text,
        re.IGNORECASE,
    )
    if not m:
        return None
    tail = _strip_negated_clauses(m.group(1)).strip(" .")
    parts = [p.strip(" ,.") for p in re.split(r"\s+(?:and|&|aur)\s+|,\s*", tail, flags=re.IGNORECASE) if p.strip(" ,.")]
    if len(parts) >= 2:
        return [p[:80].title() for p in parts[:4]]
    return None


def _extract_event_title(text: str) -> str:
    pos_text = _strip_negated_clauses(text)
    lower = pos_text.lower()
    if "doctor" in lower or "डॉक्टर" in pos_text:
        return "Doctor Appointment"
    if "dentist" in lower:
        return "Dentist Appointment"
    if "meeting" in lower or "मीटिंग" in pos_text:
        m = re.search(r"\bmeeting\s+(?:with\s+)?([A-Za-z0-9\s]{2,40})", pos_text, re.IGNORECASE)
        if m:
            snippet = m.group(1).split(",")[0].strip()
            return f"Meeting ({snippet[:40]})"
        return "Meeting"
    if "appointment" in lower or "अपॉइंटमेंट" in pos_text:
        return "Appointment"

    # Strip secondary messaging/ics clauses and 'for the <title>' patterns
    primary = re.split(r",|\balso\b", pos_text, maxsplit=1, flags=re.IGNORECASE)[0]
    for_m = re.search(r"\bfor\s+(?:the\s+|a\s+|an\s+)?([A-Za-z0-9][A-Za-z0-9\s-]{2,60})$", primary.strip(" ."), re.IGNORECASE)
    if for_m:
        cand = for_m.group(1).strip(" .,-")
        if len(cand) >= 3:
            return cand[:80].title()

    title_source = re.sub(
        r"\b(?:and|aur)?\s*(?:export|generate|download|create)\s+(?:an?\s+)?\.?ics(?:\s+file)?\b",
        " ",
        primary,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b(kal|aaj|parso|today|tomorrow|next|this|coming|monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
        r"subah|shaam|raat|morning|evening|afternoon|at|on|in|to|my|for|the|a|an|mein|baje|"
        r"add|block|kindly|do|needful|and|half|hour|schedule|calendar|event|please|karo|karna|kar\s+do|kar\s+dena)\b",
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
        r"\b(?:please|isme|iske\s+liye|bhi|also|add\s+(?:a\s+)?(?:new\s+)?to-?do|add\s+(?:a\s+)?(?:new\s+)?task(?:\s+to)?|"
        r"create\s+(?:a\s+)?(?:new\s+)?task(?:\s+to)?|to-?do(?:\s+list)?\s*(?:mein\s+)?add\s*(?:karo|kar\s+do)?|"
        r"(?:ek\s+)?task\s+(?:bana\s*(?:do|dena)?|likh\s*(?:do|dena)?|add\s*(?:karo|kar\s+do)?)|"
        r"kaam\s+(?:add|bana\s*(?:do|dena)?))\b|"
        r"(?:टास्क|काम)\s*(?:जोड़(?:ो|ें|ना)|बना\s*(?:दो|देना)|लिख\s*(?:दो|देना))",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\b(?:ek|a|an|karo|kar\s+do|kar\s+dena|add|task|ka|ki|ke\s+liye|please)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-:;")
    if len(cleaned) >= 2:
        return cleaned[:120].title()
    return "Follow-Up Task"


def _try_parse_correction(
    text: str,
    active_plan_summary: dict | None,
    known_contacts: list[str],
    tz_name: str = "Asia/Kolkata",
) -> IntelligenceOutput | None:
    """Parse follow-up corrections when there is an active pending plan."""
    if not active_plan_summary or not active_plan_summary.get("has_editable_actions"):
        return None

    unquoted, _ = _mask_quoted_spans(text)
    pos_text = _strip_negated_clauses(unquoted)
    lower = unquoted.lower()
    pos_lower = pos_text.lower()
    lang = _detect_language(text)
    corrections: list[ProposedCorrection] = []
    active_actions = active_plan_summary.get("actions") or []
    editable_types = {
        str(a.get("action_type"))
        for a in active_actions
        if a.get("status") not in {"completed", "awaiting_user_action", "cancelled", "executing", "unknown_outcome"}
    }

    # Keep-only correction ("Bas calendar event rehne do", "Sirf reminder rakho")
    keep_only_m = re.search(
        r"^(?:bas|sirf|only|just(?:\s+keep)?|keep\s+only)\s+(.+?)\s*(?:rehne\s+do|rakho|rakhna|keep|hi\s+rakho|रखो|रहने\s+दो)\b",
        pos_lower,
    )
    if keep_only_m:
        kept_phrase = keep_only_m.group(1)
        kept_types: set[str] = set()
        if any(w in kept_phrase for w in ("calendar", "event", "meeting", "appointment", "कैलेंडर", "मीटिंग", "अपॉइंटमेंट")):
            kept_types.add("calendar_create_event")
        if "reminder" in kept_phrase or "रिमाइंडर" in kept_phrase:
            kept_types.add("reminder_create")
        if any(w in kept_phrase for w in ("whatsapp", "message", "msg")):
            kept_types.add("whatsapp_prepare")
        if "email" in kept_phrase or "mail" in kept_phrase:
            kept_types.add("email_draft")
        if "task" in kept_phrase:
            kept_types.update({"task_create", "task_complete"})
        if "ics" in kept_phrase or "export" in kept_phrase:
            kept_types.add("calendar_export_ics")
        hint_map = {
            "calendar_create_event": "calendar",
            "calendar_export_ics": "ics",
            "reminder_create": "reminder",
            "whatsapp_prepare": "whatsapp",
            "email_draft": "email",
            "task_create": "task",
            "task_complete": "task",
        }
        if kept_types:
            seen_hints: set[str] = set()
            for atype in sorted(editable_types - kept_types):
                h = hint_map.get(atype)
                if h and h not in seen_hints:
                    seen_hints.add(h)
                    corrections.append(ProposedCorrection(operation="remove_action", target_hint=h))
            if corrections:
                return IntelligenceOutput(
                    kind="correction",
                    interpretation_mode="deterministic_fallback",
                    language_detected=lang,  # type: ignore[arg-type]
                    summary="Keep only requested action(s) and remove others.",
                    corrections=corrections,
                )

    if _CANCEL_PLAN_RE.search(pos_lower):
        return IntelligenceOutput(
            kind="correction",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Cancel the pending plan.",
            corrections=[ProposedCorrection(operation="cancel_plan", target_hint="all")],
        )

    # Revert / undo last time change ("Pehle wala time wapas kar do", "Undo last time change")
    if re.search(
        r"\b(?:pehle\s+wala|purana|previous|prior|original|last)\s+(?:time|samay|waqt|date|schedule|version)\s+"
        r"(?:wapas|vaapas|restore|revert|kar\s+do|laa\s+do)\b|"
        r"\b(?:undo|revert)\s+(?:the\s+)?(?:last\s+)?(?:time|date|change|correction|edit)\b|"
        r"पहले\s+वाला\s+(?:टाइम|समय)\s+वापस|पुराना\s+(?:टाइम|समय)\s+वापस",
        pos_lower,
    ):
        return IntelligenceOutput(
            kind="correction",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Revert the plan back to its previous scheduled time.",
            corrections=[ProposedCorrection(operation="revert_last", target_hint="calendar")],
        )

    # Channel change ("Send it by email instead of WhatsApp", "WhatsApp ki jagah email kar do")
    chan_swap_m = re.search(
        r"\b(email|e-?mail|whatsapp|wp)\b.{0,24}\b(?:instead\s+of|rather\s+than)\s+(email|e-?mail|whatsapp|wp)\b|"
        r"\b(email|e-?mail|whatsapp|wp)\s+(?:ki\s+jagah|ke\s+bajay)\s+(email|e-?mail|whatsapp|wp)\b",
        pos_lower,
    )
    if chan_swap_m:
        if chan_swap_m.group(1) and chan_swap_m.group(2):
            new_ch_raw, old_ch_raw = chan_swap_m.group(1), chan_swap_m.group(2)
        else:
            old_ch_raw, new_ch_raw = chan_swap_m.group(3), chan_swap_m.group(4)
        old_ch = "email" if "mail" in old_ch_raw else "whatsapp"
        new_ch = "email" if "mail" in new_ch_raw else "whatsapp"
        if old_ch != new_ch:
            existing_rec = next(
                (
                    str(a.get("recipient"))
                    for a in active_actions
                    if a.get("action_type") in {"whatsapp_prepare", "email_draft"} and a.get("recipient")
                ),
                "unknown",
            )
            cal_act_info = next((a for a in active_actions if a.get("action_type") == "calendar_create_event"), None)
            src_id = cal_act_info["id"] if cal_act_info else None
            ev_t = cal_act_info.get("title", "Scheduled Event") if cal_act_info else "Scheduled Event"
            new_atype = "email_draft" if new_ch == "email" else "whatsapp_prepare"
            new_params: dict = (
                {
                    "recipient_query": existing_rec,
                    "subject": f"Update: {ev_t}",
                    "body": f"Hello {existing_rec},\n\nThis is a note regarding {ev_t} scheduled for {{datetime}}.\n\nRegards",
                    "source_action_ref": src_id,
                    "body_template": f"Hello {existing_rec},\n\nThis is a note regarding {ev_t} scheduled for {{datetime}}.\n\nRegards" if src_id else None,
                }
                if new_atype == "email_draft"
                else {
                    "recipient_query": existing_rec,
                    "message": f"Hi {existing_rec}, quick update: {ev_t} is scheduled for {{datetime}}.",
                    "source_action_ref": src_id,
                    "message_template": f"Hi {existing_rec}, quick update: {ev_t} is scheduled for {{datetime}}." if src_id else None,
                }
            )
            return IntelligenceOutput(
                kind="correction",
                interpretation_mode="deterministic_fallback",
                language_detected=lang,  # type: ignore[arg-type]
                summary=f"Switch communication channel from {old_ch} to {new_ch}.",
                corrections=[
                    ProposedCorrection(operation="remove_action", target_hint=old_ch),
                    ProposedCorrection(
                        operation="add_action",
                        target_hint=new_ch,
                        new_action=ProposedActionSpec(
                            ref_id=f"add_{new_ch}",
                            action_type=new_atype,  # type: ignore[arg-type]
                            params=new_params,
                            data_dependency_refs=[src_id] if src_id else [],
                            human_title=f"Prepare {new_ch} for {existing_rec}",
                            human_description=f"Switch draft to {new_ch} for {existing_rec}.",
                        ),
                    ),
                ],
            )

    has_active_comm = bool(editable_types & {"whatsapp_prepare", "email_draft"})
    is_msg_content_edit = bool(
        re.search(
            r"\b(?:change|update|edit|replace)\s+(?:the\s+)?(?:whatsapp\s+|email\s+)?(?:message|text|body|subject|content)\s+to\b",
            pos_lower,
        )
    )
    has_also_add = bool(re.search(r"\b(?:also|too|as\s+well|additionally|bhi)\b|भी", pos_lower)) and not bool(
        re.search(r"\b(?:instead\s+of|rather\s+than|ki\s+jagah|ke\s+bajay|replace)\b|की\s+जगह", pos_lower)
    )

    rec_stop_words = {
        "whatsapp", "wp", "email", "mail", "message", "msg", "draft", "calendar",
        "reminder", "task", "ics", "it", "this", "that", "time", "date", "tomorrow",
        "today", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "usko", "isko", "unko", "unhe", "him", "her", "them",
        "baje", "am", "pm", "samay", "waqt", "बजे",
        "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
        "ek", "do", "teen", "char", "chaar", "paanch", "panch", "chhe", "che", "saat", "sat", "aath", "ath", "nau", "das", "gyarah", "barah",
        "एक", "दो", "तीन", "चार", "पाँच", "पांच", "छह", "छे", "सात", "आठ", "नौ", "दस", "ग्यारह", "बारह",
    }

    old_rec_hint: str | None = None
    new_rec_cand: str | None = None
    is_time_context = bool(re.search(r"\b(?:baje|o'clock|am|pm)\b|बजे", pos_lower))
    if has_active_comm and not is_msg_content_edit and not has_also_add and not is_time_context:
        # 1. "<old> ki jagah <new> [ko bhej do]" / "<old> की जगह <new>"
        m_jagah = re.search(
            r"\b([A-Za-z\u0900-\u097F.]+)\s+(?:ki\s+jagah|ke\s+bajay)\s+([A-Za-z\u0900-\u097F]+(?:\s+[A-Za-z\u0900-\u097F]+)?)(?=\s+(?:ko|par|pe|bhej|send|message|whatsapp|email|kar)\b|[,.!?]|$)|"
            r"([A-Za-z\u0900-\u097F.]+)\s+(?:की\s+जगह|के\s+बजाय)\s+([A-Za-z\u0900-\u097F]+(?:\s+[A-Za-z\u0900-\u097F]+)?)(?=\s+(?:को|पर|भेज|मैसेज|ईमेल|कर)|[,.!?]|$)",
            unquoted,
            re.IGNORECASE,
        )
        if m_jagah:
            old_rec_hint = (m_jagah.group(1) or m_jagah.group(3) or "").strip()
            new_rec_cand = (m_jagah.group(2) or m_jagah.group(4) or "").strip()

        # 2. "Send [the WhatsApp/email message] to <new> instead of <old>" / "Prepare it for <new> instead of <old>"
        if not new_rec_cand:
            m_instead_after = re.search(
                r"\b(?:send|prepare|draft|message|whatsapp|email|mail|forward|make)\s+"
                r"(?:(?:the|an?|this|that|it)\s+)?(?:(?:whatsapp|wp|email|mail)\s+)?(?:(?:message|msg|draft|note)\s+)?"
                r"(?:to|for)\s+([A-Za-z][A-Za-z. ]{1,40}?)\s+(?:instead\s+of|rather\s+than)\s+([A-Za-z][A-Za-z. ]{1,40}?)(?=\s*[,.!?]|$)",
                unquoted,
                re.IGNORECASE,
            )
            if m_instead_after:
                new_rec_cand = m_instead_after.group(1).strip()
                old_rec_hint = m_instead_after.group(2).strip()

        # 3. "Instead of <old>, send [it] to <new>" / "Replace <old> with <new>" / "Change recipient to <new>"
        if not new_rec_cand:
            m_instead_before = re.search(
                r"\binstead\s+of\s+([A-Za-z][A-Za-z. ]{1,40}?)\s*,?\s*(?:send|prepare|message|whatsapp|email|mail|make|for|to)\s+"
                r"(?:(?:it|the\s+message|whatsapp|email)\s+)?(?:to|for)?\s*([A-Za-z][A-Za-z. ]{1,40}?)(?=\s*[,.!?]|$)|"
                r"\breplace\s+([A-Za-z][A-Za-z. ]{1,40}?)\s+with\s+([A-Za-z][A-Za-z. ]{1,40}?)(?=\s*[,.!?]|$)|"
                r"\b(?:change|update|switch)\s+(?:the\s+)?recipient\s+to\s+([A-Za-z][A-Za-z. ]{1,40}?)(?=\s*[,.!?]|$)",
                unquoted,
                re.IGNORECASE,
            )
            if m_instead_before:
                if m_instead_before.group(2):
                    old_rec_hint, new_rec_cand = m_instead_before.group(1).strip(), m_instead_before.group(2).strip()
                elif m_instead_before.group(4):
                    old_rec_hint, new_rec_cand = m_instead_before.group(3).strip(), m_instead_before.group(4).strip()
                elif m_instead_before.group(5):
                    new_rec_cand = m_instead_before.group(5).strip()

        # 4. Existing "<old> ko mat bhejna, <new> ko bhejna" / "send to <new>"
        if not new_rec_cand:
            m_ko = re.search(
                r"\b([A-Za-z]+)\s+ko\s+bhej(?:na|o)?\b|"
                r"\b(?:send\s+to|(?:prepare|send|make)\s+(?:it\s+)?(?:for|to))\s+([A-Za-z][A-Za-z. ]{1,40}?)(?=\s*\(|\s+(?:instead|not|mat)\b|[,.!?]|\s|$)",
                pos_lower,
                re.IGNORECASE,
            )
            if m_ko:
                new_rec_cand = (m_ko.group(1) or m_ko.group(2) or "").strip()

    if new_rec_cand and new_rec_cand.lower() in rec_stop_words:
        new_rec_cand = None
    if old_rec_hint and old_rec_hint.lower() in rec_stop_words:
        old_rec_hint = None

    # Remove specific action ONLY from non-negated text ("email wala action hata do", "remove reminder")
    remove_m = re.search(
        r"\b(remove|delete|hata\s+do|hatao|cancel|drop|mat\s+bhejna|mat\s+laga)\b",
        pos_lower,
    )
    if remove_m and not new_rec_cand:
        target = "auto"
        if "email" in pos_lower or "mail" in pos_lower:
            target = "email"
        elif "whatsapp" in pos_lower or "message" in pos_lower or "msg" in pos_lower:
            target = "whatsapp"
        elif "reminder" in pos_lower:
            target = "reminder"
        elif "ics" in pos_lower or "export" in pos_lower:
            target = "ics"
        elif "calendar" in pos_lower or "appointment" in pos_lower or "meeting" in pos_lower or "event" in pos_lower:
            target = "calendar"
        elif "task" in pos_lower:
            target = "task"
        if target != "auto":
            corrections.append(ProposedCorrection(operation="remove_action", target_hint=target))

    # Recipient replacement
    neg_c = extract_negative_constraints_detailed(text)
    excluded = neg_c.excluded_recipients
    if new_rec_cand:
        if not old_rec_hint and excluded:
            old_rec_hint = excluded[0]
        target = (
            "email"
            if ("email" in lower or "mail" in lower)
            else ("whatsapp" if ("whatsapp" in lower or "wp" in lower) else "auto")
        )
        new_rec_norm = new_rec_cand.title() if new_rec_cand.islower() else new_rec_cand
        old_rec_norm = (old_rec_hint.title() if old_rec_hint.islower() else old_rec_hint) if old_rec_hint else None
        corrections.append(
            ProposedCorrection(
                operation="replace_recipient",
                target_hint=target,
                new_recipient_query=new_rec_norm,
                exclude_recipient_query=old_rec_norm,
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
        if "reminder_create" in editable_types:
            corrections.append(
                ProposedCorrection(
                    operation="update_offset",
                    target_hint="reminder",
                    new_offset_minutes=offset,
                )
            )
        elif "calendar_create_event" in editable_types:
            cal_act_info = next((a for a in active_actions if a.get("action_type") == "calendar_create_event"), None)
            src_id = cal_act_info["id"] if cal_act_info else None
            ev_t = cal_act_info.get("title", "Event") if cal_act_info else "Event"
            corrections.append(
                ProposedCorrection(
                    operation="add_action",
                    target_hint="calendar",
                    new_action=ProposedActionSpec(
                        ref_id="add_rem",
                        action_type="reminder_create",
                        params={
                            "title": f"Reminder: {ev_t}",
                            "offset_minutes": offset,
                            "source_action_ref": src_id,
                            "timezone": tz_name,
                        },
                        depends_on_refs=[src_id] if src_id else [],
                        data_dependency_refs=[src_id] if src_id else [],
                        human_title=f"Set reminder: {ev_t}",
                        human_description=f"Set reminder {offset} min before '{ev_t}'.",
                    ),
                )
            )

    # Date update ("actually kal nahi, parso", "Shift it to day after tomorrow", "Same time tomorrow")
    wd_tok = (
        r"(?:day[\s_-]+after[\s_-]+tomorrow|day[\s_-]+before[\s_-]+yesterday|"
        r"today|tomorrow|aaj|kal|parso|parson|"
        r"(?:(?:this|next|coming|agle|agla|is|अगले|अगला)[\s_-]+)?(?:"
        r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
        r"somwar|somvar|mangalwar|mangalvar|budhwar|budhvar|guruwar|guruvar|veerwar|"
        r"shukrawar|shukravar|shaniwar|shanivar|ravivar|raviwar|"
        r"सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार)|\d{4}-\d{2}-\d{2})"
    )
    date_corr_m = re.search(
        rf"(?:nahi|not|नहीं)\s*,?\s*({wd_tok})(?=\W|$)|"
        rf"(?:move|shift|change\s+(?:the\s+)?date|reschedule)\s+(?:(?:it|the\s+(?:event|meeting|appointment))\s+)?to\s+({wd_tok})(?=\W|$)|"
        rf"({wd_tok})\s+(?:ko|को)\s+(?:shift|move|badal|kar\s+do|कर|शिफ्ट)|"
        rf"\bsame\s+time\s+(?:on\s+)?({wd_tok})(?=\W|$)|"
        rf"({wd_tok})\s+same\s+time\b|"
        rf"\bwahi\s+.{{2,40}}?\b({wd_tok})(?=\W|$)",
        pos_lower,
    )
    if date_corr_m:
        expr = next((g for g in date_corr_m.groups() if g), None)
        if expr:
            corrections.append(
                ProposedCorrection(
                    operation="update_date",
                    target_hint="calendar",
                    new_date_expr=normalize_relative_date_expr(expr),
                )
            )

    # Time update ("2 nahi 3 baje kar dena", "Do ki jagah teen baje.", "Actually make it three.", "Not two, three.")
    _word_num_map: dict[str, int] = {
        "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
        "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
        "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5,
        "chhe": 6, "che": 6, "saat": 7, "sat": 7, "aath": 8, "ath": 8, "nau": 9,
        "das": 10, "gyarah": 11, "barah": 12,
        "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5, "छह": 6, "छे": 6,
        "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "ग्यारह": 11, "बारह": 12,
    }
    _word_num_pat = "|".join(_word_num_map.keys())
    _num_or_word_pat = rf"(?:\d{{1,2}}(?::\d{{2}})?|{_word_num_pat})"
    _time_unit_opt = r"(?:\s*(?:a\.m\.|p\.m\.|am|pm|o'clock|baje|बजे))?"

    cleaned_for_time = re.sub(
        rf"(?<!\w){_num_or_word_pat}{_time_unit_opt}\s*(?:nahi|not|नहीं)(?!\w)",
        " ",
        pos_text,
        flags=re.IGNORECASE,
    )
    cleaned_for_time = re.sub(
        rf"(?<!\w)(?:not|मत)\s+{_num_or_word_pat}{_time_unit_opt}(?=\s*[,;.]|\s+{_num_or_word_pat}|$)",
        " ",
        cleaned_for_time,
        flags=re.IGNORECASE,
    )
    cleaned_for_time = re.sub(r"^.*?(?:की\s+जगह|के\s+बजाय|ki\s+jagah|ke\s+bajay)\s+", " ", cleaned_for_time, flags=re.IGNORECASE)
    cleaned_for_time = re.sub(r"\b(?:instead\s+of|rather\s+than)\b.*$", " ", cleaned_for_time, flags=re.IGNORECASE)
    has_correction_cue = bool(
        re.search(
            rf"\b(nahi|instead|actually|make\s+it|change\s+(?:the\s+|its\s+|it\s+)?(?:time\s+)?to|"
            rf"update\s+(?:the\s+|its\s+)?(?:time\s+)?to|shift\s+(?:the\s+)?(?:time\s+)?to|"
            rf"reschedule\s+(?:to|for)|ki\s+jagah|ke\s+bajay|kar\s+do|kar\s+dena|karo|"
            rf"rakh\s+do|rakh\s+dena|badlo|not\s+{_num_or_word_pat})\b|"
            rf"(?:कर\s+दो|कर\s+देना|रख\s+दो|रख\s+देना|की\s+जगह|के\s+बजाय|बदलो|नहीं)",
            pos_lower,
        )
    )
    if has_correction_cue and offset is None:
        h, m, mer, _ambig, t_inv, t_err = _resolve_time_internal(cleaned_for_time)
        if t_inv:
            from app.core.errors import ValidationDomainError
            raise ValidationDomainError(t_err or "Invalid time in correction.")
        if (
            h is None
            and not date_corr_m
            and not new_rec_cand
            and not corrections
            and (editable_types & {"calendar_create_event", "reminder_create"})
        ):
            # Support bare hour corrections like "Actually make it three." or "Not two, three."
            from app.planning.datetime_resolver import (
                _extract_period_evidence,
                apply_meridiem,
            )

            p_hint, p_conflict, bare_src = _extract_period_evidence(cleaned_for_time)
            bare_src = re.sub(r"\b20\d{2}-\d{1,2}-\d{1,2}\b|\b\d{1,2}[/-]\d{1,2}[/-]20\d{2}\b", " ", bare_src)
            bare_m = re.search(
                rf"(?:make\s+it|change\s+(?:it|time)?\s+to|update\s+(?:it|time)?\s+to|shift\s+(?:it|time)?\s+to|"
                rf"actually|instead|ki\s+jagah|ke\s+bajay|[,;]|^)\s*({_word_num_pat}|\d{{1,2}}(?::\d{{2}})?)"
                rf"(?=\s*(?:baje|बजे|kar\s+do|kar\s+dena|कर\s+दो|कर\s+देना|instead|am|pm|[.,!?]|$))",
                bare_src,
                re.IGNORECASE,
            )
            if bare_m and not p_conflict:
                tok = bare_m.group(1).strip().lower()
                if ":" in tok:
                    hh_s, mm_s = tok.split(":", 1)
                    cand_h, cand_m = int(hh_s), int(mm_s)
                elif tok.isdigit():
                    cand_h, cand_m = int(tok), 0
                else:
                    cand_h, cand_m = _word_num_map.get(tok, -1), 0
                if 1 <= cand_h <= 12 and 0 <= cand_m <= 59:
                    h = apply_meridiem(cand_h, p_hint) if p_hint in {"am", "pm"} else cand_h
                    m = cand_m
                    mer = p_hint
        if h is not None:
            new_mer = mer if mer in {"am", "pm"} else None
            time_target = (
                "reminder"
                if ("reminder" in lower and not any(w in lower for w in ("calendar", "appointment", "meeting", "event")))
                else "calendar"
            )
            corrections.append(
                ProposedCorrection(
                    operation="update_time",
                    target_hint=time_target,
                    new_hour=h,
                    new_minute=m or 0,
                    new_meridiem=new_mer,  # type: ignore[arg-type]
                )
            )

    # Add action to active unexecuted plan ("Also export an ICS file for it.", "Isme ek preparation task bhi add kar do.", "Usko bhi bata dena")
    if not corrections:
        has_additive_cue = bool(
            re.search(
                r"\b(also|too|as\s+well|additionally|plus|bhi|ek\s+aur|isme|iske\s+liye|iske\s+saath|for\s+(?:it|this|that))\b|"
                r"भी|इसमें|इसके\s+लिए|इसके\s+साथ|जोड़|"
                r"\b(?:add|include|attach|export)\s+(?:an?\s+)?(?:reminder|task|\.ics|ics|whatsapp|email)\b",
                pos_lower,
            )
        )
        if has_additive_cue:
            cal_act_info = next((a for a in active_actions if a.get("action_type") == "calendar_create_event"), None)
            src_id = cal_act_info["id"] if cal_act_info else None
            ev_t = cal_act_info.get("title", "Scheduled Event") if cal_act_info else "Scheduled Event"

            if _ICS_CUES.search(pos_text) and "calendar_export_ics" not in neg_c.blocked_actions:
                corrections.append(
                    ProposedCorrection(
                        operation="add_action",
                        target_hint="calendar",
                        new_action=ProposedActionSpec(
                            ref_id="add_ics",
                            action_type="calendar_export_ics",
                            params={"source_action_ref": src_id, "title": ev_t},
                            depends_on_refs=[src_id] if src_id else [],
                            data_dependency_refs=[src_id] if src_id else [],
                            human_title="Prepare .ics calendar export",
                            human_description=f"Generate .ics file for '{ev_t}'.",
                        ),
                    )
                )
            if (_TASK_CREATE_CUES.search(pos_text) or re.search(r"\btask\b|टास्क", pos_lower)) and "task_create" not in neg_c.blocked_actions:
                t_title = _extract_task_title(pos_text)
                corrections.append(
                    ProposedCorrection(
                        operation="add_action",
                        target_hint="plan",
                        new_action=ProposedActionSpec(
                            ref_id="add_task",
                            action_type="task_create",
                            params={"title": t_title, "timezone": tz_name},
                            human_title=f"Create task: {t_title}",
                            human_description=f"Add local task '{t_title}'.",
                        ),
                    )
                )
            if _REMINDER_CUES.search(pos_text) and "reminder_create" not in neg_c.blocked_actions:
                rem_title = f"Reminder: {ev_t}" if src_id else _extract_event_title(pos_text)
                corrections.append(
                    ProposedCorrection(
                        operation="add_action",
                        target_hint="calendar" if src_id else "plan",
                        new_action=ProposedActionSpec(
                            ref_id="add_rem",
                            action_type="reminder_create",
                            params={
                                "title": rem_title,
                                "offset_minutes": offset,
                                "source_action_ref": src_id,
                                "timezone": tz_name,
                            },
                            depends_on_refs=[src_id] if src_id else [],
                            data_dependency_refs=[src_id] if src_id else [],
                            human_title=f"Set reminder: {rem_title}",
                            human_description="Configure local reminder.",
                        ),
                    )
                )
            if (_WHATSAPP_CUES.search(pos_text) or re.search(r"\b(?:ping|bata\s+dena|bata\s+do)\b", pos_lower)) and not neg_c.block_whatsapp:
                rec = _extract_recipient(text, known_contacts, excluded, active_plan_summary) or "unknown"
                tmpl = f"Hi {rec}, quick update: {ev_t} is scheduled for {{datetime}}."
                wa_p: dict = {
                    "recipient_query": rec,
                    "message": tmpl if src_id else f"Hi {rec}, {text}",
                    "source_action_ref": src_id,
                    "message_template": tmpl if src_id else None,
                }
                corrections.append(
                    ProposedCorrection(
                        operation="add_action",
                        target_hint="whatsapp",
                        new_action=ProposedActionSpec(
                            ref_id="add_wa",
                            action_type="whatsapp_prepare",
                            params=wa_p,
                            data_dependency_refs=[src_id] if src_id else [],
                            human_title=f"Prepare WhatsApp message for {rec}",
                            human_description=f"Prepare WhatsApp draft for {rec} (requires your Send tap).",
                        ),
                    )
                )
            if _EMAIL_CUES.search(pos_text) and not neg_c.block_email:
                rec = _extract_recipient(text, known_contacts, excluded, active_plan_summary) or "unknown"
                tmpl = f"Hello {rec},\n\nThis is a note regarding {ev_t} scheduled for {{datetime}}.\n\nRegards"
                em_p: dict = {
                    "recipient_query": rec,
                    "subject": f"Update: {ev_t}",
                    "body": tmpl if src_id else f"Hello {rec},\n\n{text}\n",
                    "source_action_ref": src_id,
                    "body_template": tmpl if src_id else None,
                }
                corrections.append(
                    ProposedCorrection(
                        operation="add_action",
                        target_hint="email",
                        new_action=ProposedActionSpec(
                            ref_id="add_email",
                            action_type="email_draft",
                            params=em_p,
                            data_dependency_refs=[src_id] if src_id else [],
                            human_title=f"Prepare email draft for {rec}",
                            human_description="Prepare local email draft.",
                        ),
                    )
                )

    if corrections:
        out_excluded = list(dict.fromkeys([*excluded, *( [old_rec_hint] if (old_rec_hint and new_rec_cand) else [] )]))
        return IntelligenceOutput(
            kind="correction",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Update pending plan based on user's correction.",
            corrections=corrections,
            excluded_recipients=out_excluded[:10],
        )
    return None


def _restore_quoted_capture(value: str, quoted: list[str]) -> str:
    """Restore masked quoted placeholders cleanly for entity queries/titles."""
    restored = value
    for idx, q in enumerate(quoted):
        inner = q[1:-1].strip() if len(q) >= 2 else q
        restored = restored.replace(f"__QUOTED_{idx}__", inner)
    return re.sub(r"\s+", " ", restored).strip(" .?!'\"“”")


def parse_record_edit_intent(
    raw_text: str,
    *,
    has_active_plan: bool = False,
    active_types: set[str] | None = None,
) -> dict[str, str] | None:
    """Extract deterministic record-edit intent (5 Stage B record-edit types) without quoted-text hijacking."""
    unquoted, quoted = _mask_quoted_spans(raw_text)
    unquoted = re.sub(r"\s+", " ", unquoted).strip()
    if not unquoted:
        return None
    active_set = active_types or set()

    # 1. task_reopen
    m_reopen = (
        re.search(r"\breopen\s+(?:the\s+|my\s+)?task\s+(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\btask\s+(.+?)\s+(?:ko\s+)?(?:reopen|phir\s+se\s+open|dobara\s+kholo)\s*(?:karo|kar\s+do)?$", unquoted, re.IGNORECASE)
        or re.search(r"\bmark\s+(?:the\s+|my\s+)?task\s+(.+?)\s+(?:as\s+)?pending$", unquoted, re.IGNORECASE)
        or re.search(r"(?:टास्क|तास्क)\s+(.+?)\s+(?:को\s+)?(?:दोबारा\s+खोलो|फिर\s+से\s+खोलो|रीओपन\s+करो)$", unquoted)
    )
    if m_reopen:
        q = _restore_quoted_capture(m_reopen.group(1), quoted)
        if q:
            return {"edit_type": "task_reopen", "target_query": q}

    # 2. task_rename
    m_rename = (
        re.search(r"\brename\s+(?:the\s+|my\s+)?task\s+(.+?)\s+to\s+(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\bchange\s+(?:the\s+|my\s+)?task\s+(.+?)\s+title\s+to\s+(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\btask\s+(.+?)\s+(?:ka\s+naam|title)\s+(.+?)\s+(?:kar\s+do|karo|rakh\s+do)$", unquoted, re.IGNORECASE)
    )
    if m_rename:
        old_q = _restore_quoted_capture(m_rename.group(1), quoted)
        new_t = _restore_quoted_capture(m_rename.group(2), quoted)
        if old_q and new_t:
            return {"edit_type": "task_rename", "target_query": old_q, "new_title": new_t}

    # 3. reminder_cancel
    m_rem_cancel = (
        re.search(r"\b(?:cancel|delete)\s+(?:my\s+|the\s+)?reminder\s+(?:for\s+|about\s+)?(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\breminder\s+(.+?)\s+(?:ko\s+)?(?:cancel|hata\s+do|hatao)\s*(?:karo|kar\s+do)?$", unquoted, re.IGNORECASE)
        or re.search(r"रिमाइंडर\s+(.+?)\s+(?:को\s+)?(?:कैंसल|रद्द|हटा)\s*(?:करो|दो)?$", unquoted)
    )
    if m_rem_cancel and "reminder_create" not in active_set:
        q = _restore_quoted_capture(m_rem_cancel.group(1), quoted)
        if q:
            return {"edit_type": "reminder_cancel", "target_query": q}

    # 4. reminder_reschedule
    m_rem_resched = (
        re.search(r"\breschedule\s+(?:my\s+|the\s+)?reminder\s+(?:for\s+|about\s+)?(.+?)\s+(?:to|for)\s+(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\bmove\s+(?:my\s+|the\s+)?reminder\s+(?:for\s+|about\s+)?(.+?)\s+to\s+(.+)$", unquoted, re.IGNORECASE)
    )
    if m_rem_resched and "reminder_create" not in active_set:
        q = _restore_quoted_capture(m_rem_resched.group(1), quoted)
        dt_expr = _restore_quoted_capture(m_rem_resched.group(2), quoted)
        if q and dt_expr:
            return {"edit_type": "reminder_reschedule", "target_query": q, "dt_expr": dt_expr}

    # 5. calendar_reschedule
    is_active_pronoun = bool(re.search(r"\b(?:reschedule|move|shift)\s+it\b", unquoted, re.IGNORECASE))
    if not (has_active_plan and (is_active_pronoun or "calendar_create_event" in active_set)):
        m_cal_resched = (
            re.search(
                r"\b(?:reschedule|move|shift)\s+(?:my\s+|the\s+)?(.+?)\s+(?:appointment|meeting|event)\s+(?:to|for)\s+(.+)$",
                unquoted,
                re.IGNORECASE,
            )
            or re.search(
                r"\b(?:reschedule|move|shift)\s+(?:my\s+|the\s+)?(appointment|meeting|event)\s+(?:to|for)\s+(.+)$",
                unquoted,
                re.IGNORECASE,
            )
            or re.search(
                r"\b(.+?)\s+(?:appointment|meeting|event)\s+ko\s+(.+?)\s+(?:par|pe|ko|mein)?\s*(?:shift|reschedule)\s*(?:karo|kar\s+do)?$",
                unquoted,
                re.IGNORECASE,
            )
        )
        if m_cal_resched:
            q = _restore_quoted_capture(m_cal_resched.group(1), quoted)
            dt_expr = _restore_quoted_capture(m_cal_resched.group(2), quoted)
            if q and dt_expr:
                return {"edit_type": "calendar_reschedule", "target_query": q, "dt_expr": dt_expr}

    return None


def _build_record_edit_spec(
    parsed: dict[str, str],
    reference_now_utc: datetime,
    tz_name: str,
) -> ProposedActionSpec:
    edit_type = parsed["edit_type"]
    q = parsed["target_query"]
    if edit_type == "task_reopen":
        return ProposedActionSpec(
            ref_id="act_task_reopen",
            action_type="task_reopen",
            params={"task_title_query": q},
            human_title=f"Reopen task: {q}",
            human_description=f"Reopen task matching '{q}' as pending.",
        )
    if edit_type == "task_rename":
        new_title = parsed["new_title"]
        return ProposedActionSpec(
            ref_id="act_task_rename",
            action_type="task_rename",
            params={"task_title_query": q, "new_title": new_title},
            human_title=f"Rename task: {q} -> {new_title}",
            human_description=f"Rename task matching '{q}' to '{new_title}'.",
        )
    if edit_type == "reminder_cancel":
        return ProposedActionSpec(
            ref_id="act_rem_cancel",
            action_type="reminder_cancel",
            params={"reminder_title_query": q},
            human_title=f"Cancel reminder: {q}",
            human_description=f"Cancel reminder matching '{q}'.",
        )

    dt_expr = parsed["dt_expr"]
    dt_res = resolve_datetime(dt_expr, reference_now_utc, tz_name)
    if dt_res.date_invalid or dt_res.time_invalid:
        from app.core.errors import ValidationDomainError
        raise ValidationDomainError(dt_res.invalid_reason or "Invalid date or time in reschedule command.")

    if edit_type == "reminder_reschedule":
        rem_params: dict = {
            "reminder_title_query": q,
            "new_remind_at_utc": None if (dt_res.dst_nonexistent or dt_res.time_ambiguous or dt_res.kal_ambiguous) else (dt_res.start_at_utc.isoformat() if dt_res.start_at_utc else None),
            "timezone": dt_res.timezone,
            "date_missing": dt_res.date_missing,
            "time_ambiguous": dt_res.time_ambiguous or dt_res.kal_ambiguous,
            "ambiguity_note": dt_res.ambiguity_note,
        }
        if dt_res.dst_options:
            rem_params["conflict_options"] = dt_res.dst_options
        if dt_res.time_ambiguous and dt_res.hour is not None:
            rem_params["hour_hint"] = dt_res.hour
            rem_params["minute_hint"] = dt_res.minute or 0
        if dt_res.date_resolved is not None and dt_res.time_missing:
            rem_params["date_hint"] = dt_res.date_resolved.isoformat()
        if dt_res.date_missing and not dt_res.time_missing and not dt_res.time_ambiguous and dt_res.hour is not None:
            rem_params["time_hint"] = f"{dt_res.hour:02d}:{dt_res.minute or 0:02d}"
        return ProposedActionSpec(
            ref_id="act_rem_resched",
            action_type="reminder_reschedule",
            params=rem_params,
            human_title=f"Reschedule reminder: {q}",
            human_description=f"Reschedule reminder matching '{q}' to {dt_expr}.",
        )

    # calendar_reschedule
    dur_mins, dur_explicit = _extract_duration_minutes_with_flag(dt_expr)
    cal_params: dict = {
        "event_title_query": q,
        "new_start_at_utc": None if (dt_res.dst_nonexistent or dt_res.time_ambiguous or dt_res.kal_ambiguous) else (dt_res.start_at_utc.isoformat() if dt_res.start_at_utc else None),
        "new_end_at_utc": (
            (dt_res.start_at_utc + timedelta(minutes=dur_mins)).isoformat()
            if (dur_explicit and dt_res.start_at_utc and not dt_res.dst_nonexistent and not dt_res.time_ambiguous and not dt_res.kal_ambiguous)
            else None
        ),
        "duration_minutes": dur_mins if dur_explicit else None,
        "timezone": dt_res.timezone,
        "date_missing": dt_res.date_missing,
        "time_ambiguous": dt_res.time_ambiguous or dt_res.kal_ambiguous,
        "ambiguity_note": dt_res.ambiguity_note,
    }
    if dt_res.dst_options:
        cal_params["conflict_options"] = dt_res.dst_options
    if dt_res.time_ambiguous and dt_res.hour is not None:
        cal_params["hour_hint"] = dt_res.hour
        cal_params["minute_hint"] = dt_res.minute or 0
    if dt_res.date_resolved is not None and dt_res.time_missing:
        cal_params["date_hint"] = dt_res.date_resolved.isoformat()
    if dt_res.date_missing and not dt_res.time_missing and not dt_res.time_ambiguous and dt_res.hour is not None:
        cal_params["time_hint"] = f"{dt_res.hour:02d}:{dt_res.minute or 0:02d}"
    return ProposedActionSpec(
        ref_id="act_cal_resched",
        action_type="calendar_reschedule",
        params=cal_params,
        human_title=f"Reschedule event: {q}",
        human_description=f"Reschedule calendar event matching '{q}' to {dt_expr}.",
    )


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
    correction_result = _try_parse_correction(text, active_plan_summary, known, tz_name=tz_name)
    if correction_result is not None:
        return correction_result

    if _has_full_negative_refusal(text):
        return IntelligenceOutput(
            kind="unsupported",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Request declined per user's negative instruction.",
            unsupported_reason="No actions were created because the instruction asked not to save or send anything.",
        )

    # Check Stage B record-edit intents (task_reopen, task_rename, calendar_reschedule, reminder_reschedule, reminder_cancel)
    has_active_plan = bool(active_plan_summary and active_plan_summary.get("has_editable_actions"))
    active_types = (
        {
            str(a.get("action_type"))
            for a in (active_plan_summary.get("actions") or [])
            if str(a.get("status") or "") not in {"completed", "awaiting_user_action", "cancelled", "executing", "unknown_outcome"}
        }
        if has_active_plan and active_plan_summary
        else set()
    )
    record_edit_parsed = parse_record_edit_intent(
        text,
        has_active_plan=has_active_plan,
        active_types=active_types,
    )
    if record_edit_parsed is not None:
        edit_spec = _build_record_edit_spec(record_edit_parsed, reference_now_utc, tz_name)
        return IntelligenceOutput(
            kind="new_plan",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary=f"Prepared record edit: {edit_spec.human_title}.",
            actions=[edit_spec],
        )

    neg_c = extract_negative_constraints_detailed(text)
    block_wa, block_email, excluded = neg_c.block_whatsapp, neg_c.block_email, neg_c.excluded_recipients
    blocked_actions = neg_c.blocked_actions
    pos_clause_text = _strip_negated_clauses(text)
    command_clause, payload_body = _split_message_payload_clause(pos_clause_text)
    cue_clause, _ = _mask_quoted_spans(command_clause)

    has_calendar = bool(_CALENDAR_CUES.search(cue_clause)) and "calendar_create_event" not in blocked_actions
    has_reminder = bool(_REMINDER_CUES.search(cue_clause)) and "reminder_create" not in blocked_actions
    has_whatsapp = bool(_WHATSAPP_CUES.search(cue_clause)) and not block_wa and "whatsapp_prepare" not in blocked_actions
    has_email = bool(_EMAIL_CUES.search(cue_clause)) and not block_email and "email_draft" not in blocked_actions
    if has_calendar and (has_email or has_whatsapp):
        explicit_schedule_verb = bool(
            re.search(
                r"\b(calendar|calender|schedule|schedle|book|block|add|create|set|put|rakh|daal|dal|jaana\s+hai|jana\s+hai|milna\s+hai)\b|"
                r"(?:calendar|calender|appointment|apointment|meeting|event|briefing|session|visit|class|doctor|डॉक्टर|मीटिंग|अपॉइंटमेंट|बैठक|समीक्षा).{0,40}(?:\b(?:add|kar\s+do|kar\s+dena|karo|karna|rakh|daal|dal|book|put)\b|ऐड|एड|जोड़|बना|रख|करो|करें|डाल)|"
                r"कैलेंडर|शेड्यूल|जोड़|लगाएं|जाना\s+है|जानी\s+है|पहुँचना\s+है|मिलना\s+है|डाल\s+(?:दो|देना)",
                cue_clause,
                re.IGNORECASE,
            )
        )
        if not explicit_schedule_verb:
            has_calendar = False
    has_task_complete = bool(_TASK_COMPLETE_CUES.search(cue_clause)) and "task_complete" not in blocked_actions
    has_task_create = bool(_TASK_CREATE_CUES.search(cue_clause)) and not has_task_complete and "task_create" not in blocked_actions
    has_ics = bool(_ICS_CUES.search(cue_clause)) and "calendar_export_ics" not in blocked_actions

    uncertainty_hint, conflict_note, conflict_opts = _detect_conflicting_or_uncertain_intent(
        text, known, has_whatsapp, has_email, excluded
    )

    # Resolve date/time on the positive/unquoted text when negation or quotes exist
    dt_source = pos_clause_text if payload_body is None else command_clause
    dt_res = resolve_datetime(dt_source, reference_now_utc, tz_name)
    if dt_res.date_invalid or dt_res.time_invalid:
        from app.core.errors import ValidationDomainError
        raise ValidationDomainError(dt_res.invalid_reason or "Invalid date or time in command.")
    offset_min = extract_reminder_offset_minutes(pos_clause_text)

    has_cal_entity = bool(_CALENDAR_CUES.search(cue_clause)) and "calendar_create_event" not in blocked_actions
    if has_ics:
        # Distinguish "Export existing <event> to ICS" vs bare "Export .ics" (unsupported) vs "Schedule <event> and export ICS"
        pre_ics = re.split(r"\.?\bics\b|आईसीएस", cue_clause, maxsplit=1, flags=re.IGNORECASE)[0]
        has_cal_create_verb = bool(
            re.search(
                r"\b(add|schedule|schedle|create|book|block|set|put|rakh|daal|dal|banao)\b|बनाओ|जोड़|रख|डाल",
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
        and "calendar_create_event" not in blocked_actions
        and (
            dt_res.hour is not None
            or re.search(r"\b(add|schedule|create|book|block|set)\b|बनाओ|जोड़", cue_clause, re.IGNORECASE)
        )
        and has_cal_entity
    ):
        has_calendar = True

    actions: list[ProposedActionSpec] = []
    cal_ref: str | None = None
    event_title = _extract_event_title(text)
    duration_minutes, duration_explicit = _extract_duration_minutes_with_flag(pos_clause_text)

    if has_calendar:
        multi_titles = _extract_multi_calendar_titles(pos_clause_text)
        titles_to_create = multi_titles if multi_titles else [event_title]
        for idx_cal, cal_title in enumerate(titles_to_create):
            ref_cal = "act_cal" if idx_cal == 0 else f"act_cal_{idx_cal + 1}"
            if idx_cal == 0:
                cal_ref = ref_cal
            cal_params: dict = {
                "title": cal_title,
                "start_at_utc": None if (conflict_note or dt_res.dst_nonexistent) else (dt_res.start_at_utc.isoformat() if dt_res.start_at_utc else None),
                "end_at_utc": None if (conflict_note or dt_res.dst_nonexistent) else ((dt_res.start_at_utc + timedelta(minutes=duration_minutes)).isoformat() if dt_res.start_at_utc else None),
                "duration_minutes": duration_minutes,
                "duration_explicit": duration_explicit,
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
                    ref_id=ref_cal,
                    action_type="calendar_create_event",
                    params=cal_params,
                    depends_on_refs=[],
                    data_dependency_refs=[],
                    human_title=f"Add calendar event: {cal_title}",
                    human_description=f"Create local calendar event '{cal_title}'.",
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
        if act.action_type == "calendar_reschedule" and (not act.params.get("new_start_at_utc") or act.params.get("date_missing") or act.params.get("time_ambiguous")):
            return False
        if act.action_type == "reminder_reschedule" and (not act.params.get("new_remind_at_utc") or act.params.get("date_missing") or act.params.get("time_ambiguous")):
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
