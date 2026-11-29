from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Any

from app.intelligence.fallback_parser import (
    _NON_ACTIONABLE_CHAT_PATTERNS,
    _UNSUPPORTED_PATTERNS,
    _detect_language,
    _mask_quoted_spans,
    parse_record_edit_intent,
)
from app.planning.datetime_resolver import resolve_datetime
from app.schemas.intelligence import (
    BriefingPayload,
    DateScope,
    NavigatePayload,
    NavigationTarget,
    RecordEditPayload,
    RetrieveDomain,
    RetrievePayload,
    RouterResult,
    UndoPayload,
    UndoTargetType,
    VoiceAuthCandidate,
    VoiceAuthPayload,
)

# Creation / messaging wrapper prefixes that must route to plan_or_correction instead of navigate/briefing
_CREATE_WRAPPER_RE = re.compile(
    r"^\s*(?:please\s+)?(?:"
    r"(?:message|whatsapp|wp|email|e-?mail|mail|text|dm|ping|notify)\s+[A-Za-z\u0900-\u097F]|"
    r"tell\s+(?!me\b)[A-Za-z\u0900-\u097F]|"
    r"(?:draft|compose|write|prepare)\s+(?:a\s+|an\s+|new\s+)?(?:message|msg|whatsapp|wp|e-?mail|mail)\b|"
    r"(?:create|add|make|note|write)\s+(?:a\s+|new\s+)?(?:task|to-?do|event|meeting|appointment|reminder)|"
    r"remind\s+me\s+to\b|"
    r"schedule\s+(?:a\s+|an\s+|my\s+)?"
    r")",
    re.IGNORECASE,
)

def _nfkc(pattern: str) -> str:
    return unicodedata.normalize("NFKC", pattern)


_MAX_VOICE_AUTH_CHARS = 120

# Bare affirmations that MUST NOT trigger approval/execution without a server ConfirmationProposal
_GENERIC_AFFIRMATION_RE = re.compile(
    _nfkc(
        r"^(?:yes|yeah|yep|yup|haan|han|hanji|haan\s*ji|ji|ok|okay|sure|theek\s+hai|thik\s+hai|"
        r"kar\s+do|kardo|chalo|done|right|correct|हाँ|हां|जी|ठीक\s+है|ओके|कर\s+दो)[.!?।]*$"
    ),
    re.IGNORECASE,
)

# Safe non-mutating read-only voice auth commands (complete utterance ^...$ only)
_READ_AGAIN_STRICT_RE = re.compile(
    _nfkc(
        r"^(?:plan\s+(?:phir\s+se|dobara)\s+(?:padho|sunao|batao)|"
        r"(?:phir\s+se|dobara)\s+(?:padho|sunao)|"
        r"read\s+(?:the\s+)?plan\s+again|read\s+again|repeat\s+(?:the\s+)?plan|repeat\s+that|"
        r"(?:प्लान\s+)?(?:फिर\s+से|दोबारा)\s+(?:पढ़ो|सुनाओ))$"
    ),
    re.IGNORECASE,
)
_DEFER_EXECUTE_STRICT_RE = re.compile(
    _nfkc(
        r"^(?:abhi\s+(?:execute|run|chalao)\s+mat\s+karo|"
        r"execute\s+mat\s+karo|"
        r"abhi\s+mat\s+chalao|"
        r"execute\s+later|baad\s+mein\s+execute(?:\s+karo)?|hold\s+execution|"
        r"अभी\s+(?:एक्जीक्यूट|रन)\s+मत\s+करो)$"
    ),
    re.IGNORECASE,
)

# Mutating affirmative voice auth commands (complete utterance ^...$ only)
_CANCEL_PLAN_STRICT_RE = re.compile(
    _nfkc(
        r"^(?:plan\s+cancel\s+kar(?:o|do)|"
        r"is\s+plan\s+ko\s+cancel\s+kar(?:o|do)|"
        r"cancel\s+(?:this\s+|the\s+|entire\s+|current\s+)?plan|"
        r"nahi\s*,?\s*ruk\s+jao|ruk\s+jao|"
        r"(?:इस\s+)?प्लान\s+(?:को\s+)?(?:कैंसल|रद्द)\s+(?:करो|कर\s+दो)|"
        r"नहीं\s*,?\s*रुक\s+जाओ|रुक\s+जाओ)$"
    ),
    re.IGNORECASE,
)
_EXECUTE_PLAN_STRICT_RE = re.compile(
    _nfkc(
        r"^(?:execute\s+(?:all\s+)?(?:the\s+)?approved\s+actions?|"
        r"execute\s+(?:the\s+)?plan|execute\s+(?:all\s+|these\s+)?actions?|"
        r"run\s+(?:all\s+)?(?:the\s+)?approved\s+actions?|run\s+(?:the\s+)?plan|"
        r"approved\s+actions?\s+(?:execute|run|chalao)\s*(?:karo|kar\s+do)?|"
        r"plan\s+execute\s+kar(?:o|do)|"
        r"(?:अप्रूव्ड\s+एक्शन|स्वीकृत\s+कार्रवाइयाँ|प्लान)\s*(?:एक्जीक्यूट|रन|चलाओ|निष्पादित)\s*(?:करो)?)$"
    ),
    re.IGNORECASE,
)
_APPROVE_ALL_STRICT_RE = re.compile(
    _nfkc(
        r"^(?:plan\s+approve\s+kar(?:o|do)|"
        r"sab(?:hi)?\s+(?:actions?\s+)?approve\s+kar(?:o|do)|"
        r"saare\s+actions?\s+approve\s+kar(?:o|do)|"
        r"approve\s+(?:the\s+)?(?:entire\s+|current\s+)?plan|"
        r"approve\s+all(?:\s+(?:pending\s+)?actions?)?|"
        r"approve\s+everything|"
        r"(?:प्लान|सब|सभी)\s+(?:को\s+)?(?:अप्रूव|मंज़ूरी|मंजूरी)\s+(?:करो|दो)|"
        r"सभी\s+(?:कार्रवाइयों|एक्शन)\s+को\s+(?:मंज़ूरी|मंजूरी)\s+(?:दो|करो)|"
        r"(?:प्लान|योजना)\s+को\s+(?:मंज़ूरी|मंजूरी)\s+(?:दो|करो))$"
    ),
    re.IGNORECASE,
)

_TARGET_NOUN_PATTERN = _nfkc(
    r"(?P<target>"
    r"reminder|रिमाइंडर|"
    r"(?:calendar\s+)?event|calendar|meeting|appointment|कैलेंडर|इवेंट|मीटिंग|अपॉइंटमेंट|"
    r"(?:calendar\s+)?(?:ics|export)(?:\s+file)?|आईसीएस|"
    r"whatsapp(?:\s+(?:draft|message|msg))?|message|msg|wp|व्हाट्सएप|मैसेज|"
    r"e-?mail(?:\s+draft)?|mail(?:\s+draft)?|ईमेल|"
    r"task|टास्क|"
    r"(?:this|that)\s+action|(?:is|ye|yeh)\s+action|action|यह\s+एक्शन|इस\s+एक्शन"
    r")"
)
_ACTION_AUTH_EN_STRICT_RE = re.compile(
    _nfkc(
        rf"^(?P<verb>approve|accept|reject|decline|skip)\s+(?:the\s+|this\s+|that\s+)?{_TARGET_NOUN_PATTERN}$"
    ),
    re.IGNORECASE,
)
_ACTION_AUTH_HI_STRICT_RE = re.compile(
    _nfkc(
        rf"^(?:is|ye|yeh|iss|इस|यह)?\s*{_TARGET_NOUN_PATTERN}\s*(?:ko\s+|को\s+)?"
        r"(?P<verb>approve|accept|reject|decline|skip|hatao|hata\s+do|अप्रूव|मंज़ूर|मंजूर|रिजेक्ट|हटाओ)\s*"
        r"(?:karo|kar\s+do|kardo|करो|कर\s+दो|दो)?$"
    ),
    re.IGNORECASE,
)

# Voice-auth domain cues & fail-closed adversarial rejection guards (checked only on unquoted text)
_AUTH_CUE_RE = re.compile(
    _nfkc(
        r"\b(?:approve|approval|approving|reject|rejection|rejecting|decline|declining|execute|executing|execution)\b|"
        r"\bcancel\s+(?:this\s+|the\s+|my\s+|entire\s+|current\s+|a\s+)?plan\b|\bplan\s+cancel\b|"
        r"\bcancel\s+(?:the\s+|this\s+|that\s+)?(?:reminder|appointment|event|meeting|task|message|draft|action)\b|"
        r"मंज़ूरी|मंजूरी|मंज़ूर|मंजूर|अप्रूव|रिजेक्ट|एक्जीक्यूट|रद्द|कैंसल"
    ),
    re.IGNORECASE,
)
_STRICT_AUTH_CUE_RE = re.compile(
    _nfkc(
        r"\b(?:approve|approval|approving|reject|rejection|rejecting|decline|declining|execute|executing|execution)\b|"
        r"\bcancel\s+(?:this\s+|the\s+|my\s+|entire\s+|current\s+|a\s+)?plan\b|\bplan\s+cancel\b|"
        r"मंज़ूरी|मंजूरी|मंज़ूर|मंजूर|अप्रूव|रिजेक्ट|एक्जीक्यूट|रद्द|कैंसल"
    ),
    re.IGNORECASE,
)
_HAS_APPROVE_VERB_RE = re.compile(
    _nfkc(r"\b(?:approve|approval|accept)\b|मंज़ूरी|मंजूरी|मंज़ूर|मंजूर|अप्रूव"),
    re.IGNORECASE,
)
_HAS_EXECUTE_VERB_RE = re.compile(
    _nfkc(r"\b(?:execute|run)\b|एक्जीक्यूट|चलाओ"),
    re.IGNORECASE,
)
_HAS_REJECT_OR_CANCEL_RE = re.compile(
    _nfkc(r"\b(?:reject|decline|cancel)\b|रिजेक्ट|रद्द|कैंसल"),
    re.IGNORECASE,
)
_MIXED_CONTRAST_RE = re.compile(
    _nfkc(
        r"\b(?:but\s+not|but\s+do\s+not|but\s+don'?t|except|excluding|other\s+than|lekin|magar)\b|"
        r"लेकिन|मगर|नहीं\s+बल्कि"
    ),
    re.IGNORECASE,
)
_QUESTION_EXPLANATION_RE = re.compile(
    _nfkc(
        r"\b(?:how|what|why|when|where|which|who|explain|meaning|means|mean|"
        r"can\s+you\s+tell|could\s+you\s+tell|tell\s+me\s+(?:what|how|if|whether)|"
        r"kaise|kyu|kyon|kya\s+hota|kya\s+matlab|bataiye|samjhao)\b|"
        r"कैसे|क्यों|क्या\s+होता|क्या\s+मतलब|समझाओ|बताइए"
    ),
    re.IGNORECASE,
)
_HYPOTHETICAL_RE = re.compile(
    _nfkc(
        r"\b(?:if|suppose|imagine|assuming|assume|what\s+if|in\s+case|agar|maan\s+lo|socho)\b|"
        r"अगर|मान\s+लो|सोचो"
    ),
    re.IGNORECASE,
)
_REPORTED_SPEECH_RE = re.compile(
    _nfkc(
        r"\b(?:i\s+said|he\s+said|she\s+said|they\s+said|someone\s+said|"
        r"told\s+me|asked\s+me|yesterday|earlier|last\s+time|"
        r"bola\s+tha|kaha\s+tha|bola\s+hai|kaha\s+hai)\b|"
        r"बोला\s+था|कहा\s+था"
    ),
    re.IGNORECASE,
)
_AUTH_NEGATION_RE = re.compile(
    _nfkc(r"\b(?:do\s+not|don'?t|never|not|no|stop|mat|nahi|nahin|na)\b|मत|नहीं|ना"),
    re.IGNORECASE,
)

# Briefing patterns
_BRIEFING_RE = re.compile(
    r"\b(?:daily\s+briefing|morning\s+briefing|today'?s?\s+briefing|"
    r"aaj\s+ka\s+briefing|subah\s+ka\s+briefing|mera\s+(?:daily\s+)?briefing|"
    r"aaj\s+kya\s+hai\s+mera|give\s+me\s+(?:my\s+)?briefing)\b|"
    r"आज\s+का\s+ब्रीफिंग|सुबह\s+का\s+ब्रीफिंग|आज\s+क्या\s+है\s+मेरा",
    re.IGNORECASE,
)

# Navigation whitelist patterns (checked only on unquoted text without retrieve/query modifiers)
_NAV_DISQUALIFY_RE = re.compile(
    r"\b(?:today|tomorrow|this\s+week|overdue|recent|upcoming|pending|completed|done|scheduled|"
    r"aaj|kal|parso|is\s+hafte|agla|agli|agle|kab|kitne|kaun|kaunse|kya|what|which|when|how\s+many|"
    r"meeting|meetings|appointment|appointments|event|events|draft|drafts|result|banaya|kiya)\b|"
    r"आज|कल|परसों|इस\s+हफ्ते|अगला|अगली|कब|कितने|कौनसे|क्या|मीटिंग|अपॉइंटमेंट|ड्राफ्ट",
    re.IGNORECASE,
)
_NAV_TARGET_RULES: tuple[tuple[NavigationTarget, re.Pattern[str]], ...] = (
    (
        "home",
        re.compile(
            r"\b(?:open\s+home|go\s+home|go\s+to\s+home|home\s+page|ghar\s+wale\s+page\s+par\s+jao|"
            r"ghar\s+par\s+jao|home\s+par\s+jao|home\s+kholo|home\s+dikhao)\b|"
            r"^(?:home|होम)$|(?:होम|घर\s+वाले\s+पेज)\s*(?:खोलो|पर\s+जाओ|दिखाओ)",
            re.IGNORECASE,
        ),
    ),
    (
        "history",
        re.compile(
            r"\b(?:open\s+history|show\s+(?:my\s+)?history|go\s+to\s+history|history\s+(?:dikhao|kholo)|"
            r"purane\s+plans?\s+dikhao)\b|^(?:history|इतिहास|हिस्ट्री)$|(?:इतिहास|हिस्ट्री)\s*(?:खोलो|दिखाओ)",
            re.IGNORECASE,
        ),
    ),
    (
        "contacts",
        re.compile(
            r"\b(?:open\s+contacts?|show\s+(?:my\s+)?contacts?|go\s+to\s+contacts?|"
            r"(?:mere\s+)?contacts?\s+(?:kholo|dikhao))\b|^(?:contacts|संपर्क|कॉन्टैक्ट्स)$|"
            r"(?:संपर्क|कॉन्टैक्ट्स)\s*(?:खोलो|दिखाओ)",
            re.IGNORECASE,
        ),
    ),
    (
        "calendar",
        re.compile(
            r"\b(?:open\s+calendar|show\s+(?:my\s+)?calendar|go\s+to\s+calendar|"
            r"(?:mera\s+)?calendar\s+(?:kholo|dikhao))\b|^(?:calendar|कैलेंडर)$|"
            r"कैलेंडर\s*(?:खोलो|दिखाओ)",
            re.IGNORECASE,
        ),
    ),
    (
        "tasks",
        re.compile(
            r"\b(?:open\s+tasks?|show\s+(?:my\s+)?tasks?|go\s+to\s+tasks?|"
            r"(?:mere\s+)?tasks?\s+(?:kholo|dikhao)|to-?do\s+(?:list\s+)?(?:kholo|dikhao))\b|"
            r"^(?:tasks|टास्क)$|टास्क\s*(?:खोलो|दिखाओ)",
            re.IGNORECASE,
        ),
    ),
    (
        "reminders",
        re.compile(
            r"\b(?:open\s+reminders?|show\s+(?:my\s+)?reminders?|go\s+to\s+reminders?|"
            r"(?:mere\s+)?reminders?\s+(?:kholo|dikhao))\b|^(?:reminders|रिमाइंडर)$|"
            r"रिमाइंडर\s*(?:खोलो|दिखाओ)",
            re.IGNORECASE,
        ),
    ),
    (
        "settings",
        re.compile(
            r"\b(?:open\s+settings?|show\s+(?:my\s+)?settings?|go\s+to\s+settings?|"
            r"settings?\s+(?:kholo|dikhao)|preferences?\s+(?:kholo|dikhao))\b|"
            r"^(?:settings|preferences|सेटिंग्स)$|सेटिंग्स\s*(?:खोलो|दिखाओ)",
            re.IGNORECASE,
        ),
    ),
)

_ACTIVE_PLAN_TIME_REVERT_RE = re.compile(
    r"\b(?:pehle\s+wala|purana|previous|prior|original)\s+(?:time|samay|waqt|date|schedule|version)|"
    r"(?:undo|revert)\s+(?:the\s+)?(?:last\s+)?(?:time|date|change|correction|edit)\b",
    re.IGNORECASE,
)

_RETRIEVE_ACTION_CREATE_RE = re.compile(
    r"\b(?:add|create|schedule|book|set|remind\s+me\s+(?:at|in|before|on)|"
    r"(?:draft|compose|prepare|send)\s+(?:a\s+|an\s+)?(?:whatsapp|message|msg|email|mail)|"
    r"laga\s+(?:do|dena)|bana\s+(?:do|dena)|"
    r"bhej\s*(?:o|do|dena)|daal\s*(?:do|dena))\b|"
    r"(?:लगा\s*(?:दो|देना)|बना\s*(?:ओ|दो|देना)|भेज\s*(?:ो|दो|देना)|डाल\s*(?:दो|देना))",
    re.IGNORECASE,
)

_NON_PENDING_STATUSES = {
    "completed",
    "awaiting_user_action",
    "cancelled",
    "executing",
    "unknown_outcome",
}


def _match_voice_auth_target_type(unquoted_lower: str) -> tuple[str | None, str]:
    if any(w in unquoted_lower for w in ("reminder", "रिमाइंडर")):
        return "reminder_create", "reminder"
    if any(w in unquoted_lower for w in ("calendar", "event", "meeting", "appointment", "कैलेंडर", "मीटिंग", "अपॉइंटमेंट")):
        return "calendar_create_event", "calendar event"
    if any(w in unquoted_lower for w in ("ics", "export", "आईसीएस")):
        return "calendar_export_ics", "ICS export"
    if any(w in unquoted_lower for w in ("whatsapp", "wp", "message", "msg", "व्हाट्सएप", "मैसेज")):
        return "whatsapp_prepare", "WhatsApp draft"
    if any(w in unquoted_lower for w in ("email", "e-mail", "mail", "ईमेल")):
        return "email_draft", "email draft"
    if any(w in unquoted_lower for w in ("task", "टास्क")):
        return "task", "task"
    if any(w in unquoted_lower for w in ("this action", "is action", "that action", "यह एक्शन", "इस एक्शन")):
        return "any", "action"
    return None, "action"


def _resolve_voice_auth_candidates(
    active_plan_summary: dict[str, Any] | None,
    target_type: str,
) -> list[VoiceAuthCandidate]:
    if not active_plan_summary:
        return []
    actions = active_plan_summary.get("actions") or []
    out: list[VoiceAuthCandidate] = []
    for a in actions:
        status = str(a.get("status") or "")
        if status in _NON_PENDING_STATUSES:
            continue
        atype = str(a.get("action_type") or "")
        matched = (
            target_type == "any"
            or (target_type == "task" and atype in {"task_create", "task_complete"})
            or atype == target_type
        )
        if matched and a.get("id"):
            out.append(
                VoiceAuthCandidate(
                    action_id=str(a["id"]),
                    action_type=atype,
                    title=str(a.get("title") or atype),
                )
            )
    return out


def _reject_voice_auth(
    lang: str,
    active_plan_id: str | None,
    reason: str,
    category: str,
    *,
    approve_execute_separated: bool = True,
) -> RouterResult:
    return RouterResult(
        route_type="voice_auth",
        language_detected=lang,  # type: ignore[arg-type]
        is_read_only=True,
        requires_confirmation=False,
        rejection_reason=reason,
        voice_auth=VoiceAuthPayload(
            decision="rejected",
            plan_id=active_plan_id,
            rejected_reason=reason,
            rejection_category=category,
            approve_execute_separated=approve_execute_separated,
        ),
        spoken_feedback=reason,
    )


def _try_route_voice_auth(
    unquoted: str,
    lang: str,
    has_active_plan: bool,
    active_plan_id: str | None,
    active_plan_summary: dict[str, Any] | None,
    explicit_confirmation_context: bool,
) -> RouterResult | None:
    del explicit_confirmation_context  # Never trust client-supplied confirmation flags
    norm = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", unquoted or "")).strip()
    if not norm:
        return None
    stripped = re.sub(r"[.!।,;:\s]+$", "", norm).strip()

    # 1. Generic affirmations ("yes", "haan", "ok", "kar do") without server proposal -> reject non-mutating
    if _GENERIC_AFFIRMATION_RE.fullmatch(norm):
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Generic affirmations like 'yes', 'haan', 'ok', or 'kar do' are rejected without an active server confirmation proposal. Say 'Plan approve karo' or 'Approve all' explicitly.",
            "generic_affirmation",
        )

    # 2. Safe non-mutating reads (read_again, defer_execute) via strict full-utterance match
    if _READ_AGAIN_STRICT_RE.fullmatch(stripped):
        if not has_active_plan or not active_plan_id:
            return RouterResult(
                route_type="plan_or_correction",
                language_detected=lang,  # type: ignore[arg-type]
                is_read_only=True,
                requires_confirmation=False,
                rejection_reason="Voice confirmation is only valid when an active plan exists.",
                spoken_feedback="There is no active plan to approve, reject, cancel, or execute.",
            )
        return RouterResult(
            route_type="voice_auth",
            language_detected=lang,  # type: ignore[arg-type]
            is_read_only=True,
            requires_confirmation=False,
            voice_auth=VoiceAuthPayload(decision="read_again", plan_id=active_plan_id),
            spoken_feedback="Reading the active plan summary again.",
        )

    if _DEFER_EXECUTE_STRICT_RE.fullmatch(stripped):
        if not has_active_plan or not active_plan_id:
            return RouterResult(
                route_type="plan_or_correction",
                language_detected=lang,  # type: ignore[arg-type]
                is_read_only=True,
                requires_confirmation=False,
                rejection_reason="Voice confirmation is only valid when an active plan exists.",
                spoken_feedback="There is no active plan to approve, reject, cancel, or execute.",
            )
        return RouterResult(
            route_type="voice_auth",
            language_detected=lang,  # type: ignore[arg-type]
            is_read_only=True,
            requires_confirmation=False,
            voice_auth=VoiceAuthPayload(decision="defer_execute", plan_id=active_plan_id),
            spoken_feedback="Execution deferred. Approved actions remain pending until you choose to execute.",
        )

    # 3. Mixed / contradictory authorization checks
    has_auth_cue = bool(_AUTH_CUE_RE.search(norm))
    has_approve_word = bool(_HAS_APPROVE_VERB_RE.search(norm))
    has_execute_word = bool(_HAS_EXECUTE_VERB_RE.search(norm))
    has_reject_or_cancel = bool(_HAS_REJECT_OR_CANCEL_RE.search(norm))

    if has_approve_word and has_execute_word:
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Approve and execute must be kept separate. First approve the plan, then say 'Execute approved actions'.",
            "approve_execute_combined",
            approve_execute_separated=True,
        )
    if has_approve_word and has_reject_or_cancel:
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Mixed approve and reject/cancel commands cannot be authorized together. Issue one explicit decision at a time.",
            "mixed_contradictory",
        )
    if has_auth_cue and _MIXED_CONTRAST_RE.search(norm):
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Contradictory or conditional authorization phrases are rejected for safety.",
            "mixed_contradictory",
        )

    # 4. Questions & explanations
    if has_auth_cue and (norm.endswith(("?", "？")) or _QUESTION_EXPLANATION_RE.search(norm)):
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Questions and explanation requests do not authorize plan actions.",
            "question_or_explanation",
        )

    # 5. Hypothetical statements
    if has_auth_cue and _HYPOTHETICAL_RE.search(norm):
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Hypothetical statements do not authorize plan actions.",
            "hypothetical",
        )

    # 6. Reported speech / past attribution
    if has_auth_cue and _REPORTED_SPEECH_RE.search(norm):
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Reported or past speech does not authorize plan actions.",
            "reported_speech",
        )

    # 7. Direct negation (note: "Abhi execute mat karo" was handled in step 2; "Abhi execute mat karna" & "Nahi..." reject here)
    if has_auth_cue and _AUTH_NEGATION_RE.search(norm):
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Negated authorization commands are rejected and will not approve, cancel, or execute actions.",
            "direct_negation",
        )

    # 8. Overly long inputs containing voice-auth cues
    if len(norm) > _MAX_VOICE_AUTH_CHARS and _STRICT_AUTH_CUE_RE.search(norm):
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Authorization command is too long; please issue a short, exact confirmation instruction.",
            "too_long",
        )

    # 9. Strict complete-utterance (^...$) affirmative matching
    matched_payload: VoiceAuthPayload | None = None
    spoken: str | None = None

    if _CANCEL_PLAN_STRICT_RE.fullmatch(stripped):
        matched_payload = VoiceAuthPayload(decision="cancel_plan", plan_id=active_plan_id)
        spoken = "Prepared confirmation to cancel the active plan."
    elif _EXECUTE_PLAN_STRICT_RE.fullmatch(stripped):
        matched_payload = VoiceAuthPayload(decision="execute_plan", plan_id=active_plan_id)
        spoken = "Prepared confirmation to execute approved actions."
    elif _APPROVE_ALL_STRICT_RE.fullmatch(stripped):
        matched_payload = VoiceAuthPayload(decision="approve_all", plan_id=active_plan_id)
        spoken = "Prepared confirmation to approve all eligible actions. Execute remains separate."
    else:
        act_match = _ACTION_AUTH_EN_STRICT_RE.fullmatch(stripped) or _ACTION_AUTH_HI_STRICT_RE.fullmatch(stripped)
        if act_match:
            verb = act_match.group("verb").lower()
            target_phrase = act_match.group("target").lower()
            target_type, target_label = _match_voice_auth_target_type(target_phrase)
            if target_type is not None:
                is_reject = verb in {"reject", "decline", "skip", "hatao", "hata do", "रिजेक्ट", "हटाओ"}
                decision = "reject_action" if is_reject else "approve_action"
                candidates = _resolve_voice_auth_candidates(active_plan_summary, target_type)
                needs_disambig = False
                clar_q: str | None = None
                target_ids: list[str] = []
                if active_plan_summary is not None:
                    if len(candidates) == 1:
                        target_ids = [candidates[0].action_id]
                    elif len(candidates) > 1:
                        needs_disambig = True
                        target_ids = [c.action_id for c in candidates]
                        verb_word = "reject" if is_reject else "approve"
                        clar_q = (
                            f"Multiple {target_label} actions exist in this plan "
                            f"({', '.join(c.title for c in candidates)}). Which one should I {verb_word}?"
                        )
                    else:
                        needs_disambig = True
                        clar_q = f"No pending {target_label} action was found in the active plan."
                matched_payload = VoiceAuthPayload(
                    decision=decision,  # type: ignore[arg-type]
                    plan_id=active_plan_id,
                    target_action_type=None if target_type == "any" else target_type,
                    target_action_ids=target_ids,
                    needs_disambiguation=needs_disambig,
                    clarification_question=clar_q,
                    candidates=candidates,
                )
                spoken = clar_q or f"Prepared confirmation to {decision.replace('_', ' ')} for {target_label}."

    if matched_payload is not None:
        if not has_active_plan or not active_plan_id:
            return RouterResult(
                route_type="plan_or_correction",
                language_detected=lang,  # type: ignore[arg-type]
                is_read_only=True,
                requires_confirmation=False,
                rejection_reason="Voice confirmation is only valid when an active plan exists.",
                spoken_feedback="There is no active plan to approve, reject, cancel, or execute.",
            )
        return RouterResult(
            route_type="voice_auth",
            language_detected=lang,  # type: ignore[arg-type]
            is_read_only=matched_payload.needs_disambiguation,
            requires_confirmation=not matched_payload.needs_disambiguation,
            voice_auth=matched_payload,
            spoken_feedback=spoken,
        )

    # 10. Reject unrecognized / trailing-clause voice-auth attempts (never fall through to plan_or_correction)
    if _STRICT_AUTH_CUE_RE.search(norm):
        return _reject_voice_auth(
            lang,
            active_plan_id,
            "Unrecognized or compound authorization instruction. Please issue a single exact confirmation command.",
            "unrecognized_or_trailing_clause",
        )

    return None


def _try_route_undo(unquoted: str, lang: str, has_active_plan: bool) -> RouterResult | None:
    if has_active_plan and _ACTIVE_PLAN_TIME_REVERT_RE.search(unquoted):
        return None

    lower = unquoted.lower()
    if not re.search(
        r"\b(?:undo|revert|wapas\s+lo|vaapas\s+lo)\b|वापस\s+लो",
        lower,
    ):
        return None
    if _AUTH_NEGATION_RE.search(unquoted) or _QUESTION_EXPLANATION_RE.search(unquoted) or _HYPOTHETICAL_RE.search(unquoted) or _REPORTED_SPEECH_RE.search(unquoted) or unquoted.endswith(("?", "？")):
        return None

    target_type: UndoTargetType | None = None
    entity_query: str | None = None

    if re.search(r"\b(?:task\s+completion|completing\s+(?:the\s+)?task|task\s+complete)\b", lower):
        target_type = "task_completion"
    elif re.search(r"\b(?:task|tasks|टास्क)\b", lower) or "टास्क" in unquoted:
        target_type = "task"
    elif re.search(r"\b(?:reminder|reminders|रिमाइंडर)\b", lower) or "रिमाइंडर" in unquoted:
        target_type = "reminder"
    elif re.search(r"\b(?:event|events|calendar|appointment|meeting|इवेंट|मीटिंग|अपॉइंटमेंट)\b", lower):
        target_type = "calendar_event"
    elif re.search(r"\b(?:last\s+action|that\s+action|aakhri\s+action|pichla\s+action)\b", lower):
        target_type = "last_action"

    if target_type is None:
        return None

    m_named = re.search(
        r"\b(?:undo|revert)\s+(?:the\s+|that\s+|last\s+)?(?:created\s+)?(?:task|reminder|calendar\s+event|event|meeting|appointment)\s+(?:for\s+|named\s+|called\s+)?([A-Za-z0-9\u0900-\u097F\s._-]{2,60})$",
        unquoted,
        re.IGNORECASE,
    )
    if m_named:
        cand = m_named.group(1).strip(" .?!")
        if cand.lower() not in {"wapas lo", "vaapas lo"}:
            entity_query = cand

    return RouterResult(
        route_type="undo",
        language_detected=lang,  # type: ignore[arg-type]
        is_read_only=False,
        requires_confirmation=False,
        undo=UndoPayload(target_type=target_type, entity_query=entity_query),
        spoken_feedback=f"Preparing bounded undo for {target_type.replace('_', ' ')}.",
    )


def _try_route_record_edit(
    raw_text: str,
    lang: str,
    has_active_plan: bool,
    active_plan_summary: dict[str, Any] | None,
    reference_now_utc: datetime | None,
    tz_name: str,
) -> RouterResult | None:
    active_types = set()
    if has_active_plan and active_plan_summary and active_plan_summary.get("has_editable_actions"):
        active_types = {
            str(a.get("action_type"))
            for a in (active_plan_summary.get("actions") or [])
            if str(a.get("status") or "") not in _NON_PENDING_STATUSES
        }

    parsed = parse_record_edit_intent(
        raw_text,
        has_active_plan=has_active_plan,
        active_types=active_types,
    )
    if parsed is None:
        return None

    edit_type = parsed["edit_type"]
    q = parsed["target_query"]

    if edit_type == "task_reopen":
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=RecordEditPayload(edit_type="task_reopen", target_query=q, timezone=tz_name),
            spoken_feedback=f"Reopening task '{q}'.",
        )
    if edit_type == "task_rename":
        new_t = parsed["new_title"]
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=RecordEditPayload(
                edit_type="task_rename",
                target_query=q,
                new_title=new_t,
                timezone=tz_name,
            ),
            spoken_feedback=f"Renaming task '{q}' to '{new_t}'.",
        )
    if edit_type == "reminder_cancel":
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=RecordEditPayload(edit_type="reminder_cancel", target_query=q, timezone=tz_name),
            spoken_feedback=f"Cancelling reminder '{q}'.",
        )
    if edit_type == "reminder_reschedule":
        dt_expr = parsed["dt_expr"]
        payload = _build_reschedule_payload("reminder_reschedule", q, dt_expr, reference_now_utc, tz_name)
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=payload,
            spoken_feedback=f"Rescheduling reminder '{q}' to {dt_expr}.",
        )
    if edit_type == "calendar_reschedule":
        dt_expr = parsed["dt_expr"]
        payload = _build_reschedule_payload("calendar_reschedule", q, dt_expr, reference_now_utc, tz_name)
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=payload,
            spoken_feedback=f"Rescheduling '{q}' to {dt_expr}.",
        )
    return None


def _build_reschedule_payload(
    edit_type: str,
    target_query: str,
    dt_expr: str,
    reference_now_utc: datetime | None,
    tz_name: str,
) -> RecordEditPayload:
    resolved_iso: str | None = None
    date_missing = False
    time_ambiguous = False
    if reference_now_utc is not None:
        dt_res = resolve_datetime(dt_expr, reference_now_utc, tz_name)
        date_missing = dt_res.date_missing
        time_ambiguous = dt_res.time_ambiguous or dt_res.kal_ambiguous
        if dt_res.start_at_utc is not None and not dt_res.dst_nonexistent and not time_ambiguous:
            resolved_iso = dt_res.start_at_utc.isoformat()
    return RecordEditPayload(
        edit_type=edit_type,  # type: ignore[arg-type]
        target_query=target_query,
        new_datetime_expr=dt_expr,
        resolved_start_at_utc=resolved_iso,
        timezone=tz_name,
        date_missing=date_missing,
        time_ambiguous=time_ambiguous,
    )


def _try_route_navigate(unquoted: str, lang: str) -> RouterResult | None:
    if _NAV_DISQUALIFY_RE.search(unquoted):
        return None
    for target, pattern in _NAV_TARGET_RULES:
        m = pattern.search(unquoted)
        if m:
            return RouterResult(
                route_type="navigate",
                language_detected=lang,  # type: ignore[arg-type]
                is_read_only=True,
                navigate=NavigatePayload(target=target, matched_phrase=m.group(0).strip()),
                spoken_feedback=f"Opening {target}.",
            )
    return None


def _extract_retrieve_entity(unquoted: str) -> str | None:
    m_ke = re.search(
        r"\b([A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F.]{1,30})\s+(?:ke\s+liye|ko|के\s+लिए|को)\b",
        unquoted,
        re.IGNORECASE,
    )
    if m_ke:
        cand = m_ke.group(1).strip()
        stop = {
            "aaj", "kal", "parso", "mere", "meri", "mera", "is", "abhi", "last",
            "recent", "pending", "kya", "kab", "kaun", "kaunse", "kitne", "maine",
            "आज", "कल", "मेरे", "मेरी", "मेरा", "क्या", "कब", "कौनसे",
        }
        if cand.lower() not in stop:
            return cand

    m_for = re.search(
        r"\b(?:for|to|about|regarding)\s+([A-Z][A-Za-z0-9]{1,30}(?:\s+[A-Z][A-Za-z0-9]{1,30})?)\b",
        unquoted,
    )
    if m_for:
        cand = m_for.group(1).strip()
        if cand.lower() not in {"today", "tomorrow", "me", "my"}:
            return cand
    return None


def _try_route_retrieve(unquoted: str, lang: str) -> RouterResult | None:
    lower = unquoted.lower()

    # Do not intercept imperative creation commands
    if _RETRIEVE_ACTION_CREATE_RE.search(unquoted):
        return None

    has_query_cue = bool(
        re.search(
            r"\b(?:kya|kab|kitne|kaun|kaunse|batao|dikhao|show|list|what|which|when|how\s+many|"
            r"check|find|do\s+i\s+have|are\s+there|overdue|pending|recent|draft|drafts|banaya\s+tha|"
            r"complete\s+kar\s+liya|complete\s+karne\s+hain|last\s+plan|abhi\s+kya\s+kiya)\b|"
            r"क्या|कब|कितने|कौनसे|बताओ|दिखाओ|ओवरड्यू|पेंडिंग|ड्राफ्ट|बनाया\s+था|पूरा\s+किया",
            lower,
        )
    ) or "?" in unquoted
    if not has_query_cue:
        return None

    domain: RetrieveDomain | None = None
    channel_filter: str | None = None

    if re.search(r"\b(?:draft|drafts|banaya\s+tha|likha\s+tha)\b|ड्राफ्ट|बनाया\s+था", lower):
        domain = "drafts"
        if re.search(r"\b(?:e-?mail|mail)\b|ईमेल", lower):
            channel_filter = "email"
        elif re.search(r"\b(?:whatsapp|wp)\b|व्हाट्सएप", lower):
            channel_filter = "whatsapp"
    elif re.search(
        r"\b(?:last\s+plan|recent\s+plan|plan\s+ka\s+result|result\s+kya\s+tha|"
        r"abhi\s+kya\s+kiya|what\s+did\s+i\s+(?:just\s+)?do|history)\b|"
        r"पिछला\s+प्लान|अभी\s+क्या\s+किया|इतिहास",
        lower,
    ):
        domain = "history"
    elif re.search(r"\b(?:reminders?)\b|रिमाइंडर", lower):
        domain = "reminders"
    elif re.search(r"\b(?:tasks?|to-?do|complete\s+kar\s+liya|complete\s+karne\s+hain)\b|टास्क", lower):
        domain = "tasks"
    elif re.search(
        r"\b(?:meetings?|appointments?|events?|calendar|schedule)\b|मीटिंग|अपॉइंटमेंट|इवेंट|कैलेंडर",
        lower,
    ):
        domain = "calendar"

    if domain is None:
        return None

    # Extract date_scope
    date_scope: DateScope = "all"
    if re.search(r"\boverdue\b|ओवरड्यू", lower):
        date_scope = "overdue"
    elif re.search(r"\b(?:tomorrow|kal)\b|कल", lower):
        date_scope = "tomorrow"
    elif re.search(r"\b(?:today|aaj)\b|आज", lower):
        date_scope = "today"
    elif re.search(r"\b(?:this\s+week|is\s+hafte|hafte)\b|इस\s+हफ्ते", lower):
        date_scope = "this_week"
    elif re.search(r"\b(?:next|agla|agli|agle|upcoming)\b|अगला|अगली", lower):
        date_scope = "upcoming"
    elif re.search(r"\b(?:recent|last|abhi|just|banaya\s+tha|kar\s+liya)\b|हाल|अभी|बनाया\s+था", lower):
        date_scope = "recent"

    # Extract status_filter
    status_filter: str | None = None
    if date_scope == "overdue":
        status_filter = "overdue"
    elif re.search(r"\b(?:completed|complete\s+kar\s+liya|kar\s+liya|done|finished)\b|पूरा\s+किया|कम्प्लीट\s+किया", lower):
        status_filter = "completed"
    elif re.search(r"\b(?:pending|complete\s+karne\s+hain|karne\s+hain|baki|remaining|to\s+do)\b|पेंडिंग|बाकी", lower):
        status_filter = "pending"
    elif domain == "reminders" and date_scope == "upcoming":
        status_filter = "scheduled"

    entity_query = _extract_retrieve_entity(unquoted)

    return RouterResult(
        route_type="retrieve",
        language_detected=lang,  # type: ignore[arg-type]
        is_read_only=True,
        requires_confirmation=False,
        retrieve=RetrievePayload(
            query_domain=domain,
            date_scope=date_scope,
            status_filter=status_filter,
            entity_query=entity_query,
            channel_filter=channel_filter,  # type: ignore[arg-type]
        ),
        spoken_feedback=f"Checking your {domain} ({date_scope}).",
    )


def route_utterance(
    text: str,
    *,
    has_active_plan: bool = False,
    active_plan_id: str | None = None,
    active_plan_summary: dict[str, Any] | None = None,
    explicit_confirmation_context: bool = False,
    reference_now_utc: datetime | None = None,
    tz_name: str = "Asia/Kolkata",
) -> RouterResult:
    """Deterministically classify user utterances before heavy planning/LLM inference.

    Quoted text payloads are masked before matching navigation, voice auth, briefing,
    or record-edit triggers so quoted phrases inside messages never hijack routing.
    """
    raw = unicodedata.normalize("NFKC", text or "").strip()
    lang = _detect_language(raw) if raw else "unknown"
    masked_curly = re.sub(r"‘[^’\n]{1,500}’", " __QUOTED_CURLY__ ", raw)
    unquoted, _ = _mask_quoted_spans(masked_curly)
    unquoted = re.sub(r"\s+", " ", unquoted).strip()

    if not unquoted:
        return RouterResult(route_type="plan_or_correction", language_detected=lang)  # type: ignore[arg-type]

    # Safety / unsupported patterns fall straight through to deterministic/LLM safety rejection
    if _UNSUPPORTED_PATTERNS.search(unquoted) or _NON_ACTIONABLE_CHAT_PATTERNS.search(unquoted):
        return RouterResult(route_type="plan_or_correction", language_detected=lang)  # type: ignore[arg-type]

    # Message/task creation wrapper commands (e.g. "Message Aman ...", "Create task ...") must not hijack routes
    is_wrapped_command = bool(_CREATE_WRAPPER_RE.search(unquoted))

    if not is_wrapped_command:
        va_res = _try_route_voice_auth(
            unquoted=unquoted,
            lang=lang,
            has_active_plan=has_active_plan,
            active_plan_id=active_plan_id,
            active_plan_summary=active_plan_summary,
            explicit_confirmation_context=explicit_confirmation_context,
        )
        if va_res is not None:
            return va_res

        if _BRIEFING_RE.search(unquoted):
            return RouterResult(
                route_type="briefing",
                language_detected=lang,  # type: ignore[arg-type]
                is_read_only=True,
                requires_confirmation=False,
                briefing=BriefingPayload(date_scope="today", language=lang),  # type: ignore[arg-type]
                spoken_feedback="Preparing your daily briefing.",
            )

        undo_res = _try_route_undo(unquoted, lang, has_active_plan)
        if undo_res is not None:
            return undo_res

        edit_res = _try_route_record_edit(
            raw_text=raw,
            lang=lang,
            has_active_plan=has_active_plan,
            active_plan_summary=active_plan_summary,
            reference_now_utc=reference_now_utc,
            tz_name=tz_name,
        )
        if edit_res is not None:
            return edit_res

        nav_res = _try_route_navigate(unquoted, lang)
        if nav_res is not None:
            return nav_res

        ret_res = _try_route_retrieve(unquoted, lang)
        if ret_res is not None:
            return ret_res

    return RouterResult(
        route_type="plan_or_correction",
        language_detected=lang,  # type: ignore[arg-type]
        is_read_only=False,
        requires_confirmation=False,
    )
