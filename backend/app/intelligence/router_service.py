from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.intelligence.fallback_parser import (
    _NON_ACTIONABLE_CHAT_PATTERNS,
    _UNSUPPORTED_PATTERNS,
    _detect_language,
    _mask_quoted_spans,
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
    r"(?:create|add|make|note|write)\s+(?:a\s+|new\s+)?(?:task|to-?do|event|meeting|appointment|reminder)|"
    r"remind\s+me\s+to\b|"
    r"schedule\s+(?:a\s+|an\s+|my\s+)?"
    r")",
    re.IGNORECASE,
)

# Bare affirmations that MUST NOT trigger approval/execution outside explicit confirmation context
_GENERIC_AFFIRMATION_RE = re.compile(
    r"^\s*(?:yes|yeah|yep|yup|haan|han|hanji|haan\s*ji|ji|ok|okay|sure|theek\s+hai|thik\s+hai|"
    r"kar\s+do|chalo|done|right|correct|हाँ|हां|जी|ठीक\s+है|ओके)\s*[.!?]*\s*$",
    re.IGNORECASE,
)

# Voice auth patterns (checked ONLY on unquoted text)
_DEFER_EXECUTE_RE = re.compile(
    r"\b(?:abhi\s+(?:execute|run|chalao)\s+mat\s+kar(?:o|na)?|"
    r"execute\s+mat\s+kar(?:o|na)?|"
    r"(?:don'?t|do\s+not|never)\s+execute(?:\s+(?:yet|now))?|"
    r"execute\s+later|baad\s+mein\s+execute|hold\s+execution|abhi\s+mat\s+chalao)\b|"
    r"अभी\s+(?:एक्जीक्यूट|रन)\s+मत\s+करो",
    re.IGNORECASE,
)
_EXECUTE_PLAN_RE = re.compile(
    r"\b(?:execute\s+(?:approved\s+actions?|all\s+approved|the\s+plan|plan|actions?)|"
    r"run\s+(?:approved\s+actions?|the\s+plan)|"
    r"approved\s+actions?\s+(?:execute|run|chalao)\s*(?:karo|kar\s+do)?|"
    r"plan\s+execute\s+kar(?:o|do))\b|"
    r"(?:अप्रूव्ड\s+एक्शन|प्लान)\s*(?:एक्जीक्यूट|रन|चलाओ)",
    re.IGNORECASE,
)
_READ_AGAIN_RE = re.compile(
    r"\b(?:plan\s+(?:phir\s+se|dobara)\s+(?:padho|sunao|batao)|"
    r"(?:phir\s+se|dobara)\s+(?:padho|sunao)|"
    r"read\s+(?:the\s+)?plan\s+again|read\s+again|repeat\s+(?:the\s+)?plan|repeat\s+that)\b|"
    r"(?:प्लान\s+)?(?:फिर\s+से|दोबारा)\s+(?:पढ़ो|सुनाओ)",
    re.IGNORECASE,
)
_CANCEL_PLAN_VOICE_RE = re.compile(
    r"\b(?:plan\s+cancel\s+kar(?:o|do)|cancel\s+(?:this\s+|the\s+|entire\s+|current\s+)?plan|"
    r"nahi\s*,?\s*ruk\s+jao|ruk\s+jao)\b|"
    r"प्लान\s+(?:कैंसल|रद्द)\s+करो|नहीं\s*,?\s*रुक\s+जाओ|रुक\s+जाओ",
    re.IGNORECASE,
)
_APPROVE_ALL_RE = re.compile(
    r"\b(?:plan\s+approve\s+kar(?:o|do)|"
    r"sab(?:hi)?\s+(?:actions?\s+)?approve\s+kar(?:o|do)|"
    r"saare\s+actions?\s+approve\s+kar(?:o|do)|"
    r"approve\s+(?:the\s+)?plan|"
    r"approve\s+all(?:\s+actions?)?|"
    r"approve\s+everything|"
    r"(?:yes|haan)\s*,?\s*(?:plan\s+)?approve\s+kar(?:o|do)|"
    r"(?:yes|haan)\s*,?\s*approve\s+(?:the\s+)?(?:plan|all))\b|"
    r"(?:प्लान|सब|सभी)\s+अप्रूव\s+करो",
    re.IGNORECASE,
)
_ACTION_REJECT_VERB_RE = re.compile(
    r"\b(?:reject|decline|skip|hatao|hata\s+do)\b|रिजेक्ट",
    re.IGNORECASE,
)
_ACTION_APPROVE_VERB_RE = re.compile(
    r"\b(?:approve|accept)\b|अप्रूव",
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
    r"send\s+(?:a\s+)?(?:whatsapp|message|email)|laga\s+(?:do|dena)|bana\s+(?:do|dena)|"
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


def _try_route_voice_auth(
    unquoted: str,
    lang: str,
    has_active_plan: bool,
    active_plan_id: str | None,
    active_plan_summary: dict[str, Any] | None,
    explicit_confirmation_context: bool,
) -> RouterResult | None:
    lower = unquoted.lower()

    # Reject bare generic affirmations outside explicit confirmation context
    if _GENERIC_AFFIRMATION_RE.match(unquoted):
        if has_active_plan and active_plan_id and explicit_confirmation_context:
            return RouterResult(
                route_type="voice_auth",
                language_detected=lang,  # type: ignore[arg-type]
                requires_confirmation=True,
                voice_auth=VoiceAuthPayload(
                    decision="approve_all",
                    plan_id=active_plan_id,
                    approve_execute_separated=True,
                ),
                spoken_feedback="Plan actions approved. Say 'Execute approved actions' when ready to run.",
            )
        return RouterResult(
            route_type="plan_or_correction",
            language_detected=lang,  # type: ignore[arg-type]
            rejection_reason=(
                "Generic affirmations like 'yes' or 'haan' are rejected outside an explicit confirmation context. "
                "Please say 'Plan approve karo' or 'Approve all' explicitly."
            ),
            spoken_feedback="Please say 'Approve plan' or 'Plan approve karo' explicitly to confirm.",
        )

    has_approve_word = bool(_ACTION_APPROVE_VERB_RE.search(unquoted))
    has_execute_word = bool(_EXECUTE_PLAN_RE.search(unquoted) or re.search(r"\b(?:execute|run)\b|एक्जीक्यूट", lower))
    if has_approve_word and has_execute_word and not _DEFER_EXECUTE_RE.search(unquoted):
        msg = "Approve and execute must be kept separate. First approve the plan, then say 'Execute approved actions'."
        if has_active_plan and active_plan_id:
            return RouterResult(
                route_type="voice_auth",
                language_detected=lang,  # type: ignore[arg-type]
                requires_confirmation=True,
                voice_auth=VoiceAuthPayload(
                    decision="rejected",
                    plan_id=active_plan_id,
                    rejected_reason=msg,
                    approve_execute_separated=True,
                ),
                rejection_reason=msg,
                spoken_feedback=msg,
            )
        return RouterResult(
            route_type="plan_or_correction",
            language_detected=lang,  # type: ignore[arg-type]
            rejection_reason=msg,
            spoken_feedback=msg,
        )

    matched_payload: VoiceAuthPayload | None = None
    spoken: str | None = None

    if _DEFER_EXECUTE_RE.search(unquoted):
        matched_payload = VoiceAuthPayload(decision="defer_execute", plan_id=active_plan_id)
        spoken = "Execution deferred. Approved actions remain pending until you choose to execute."
    elif _EXECUTE_PLAN_RE.search(unquoted):
        matched_payload = VoiceAuthPayload(decision="execute_plan", plan_id=active_plan_id)
        spoken = "Executing already approved actions."
    elif _READ_AGAIN_RE.search(unquoted):
        matched_payload = VoiceAuthPayload(decision="read_again", plan_id=active_plan_id)
        spoken = "Reading the active plan summary again."
    elif _CANCEL_PLAN_VOICE_RE.search(unquoted):
        matched_payload = VoiceAuthPayload(decision="cancel_plan", plan_id=active_plan_id)
        spoken = "Cancelling the active plan."
    else:
        target_type, target_label = _match_voice_auth_target_type(lower)
        is_reject = bool(_ACTION_REJECT_VERB_RE.search(unquoted))
        is_approve_specific = has_approve_word and target_type is not None and not _APPROVE_ALL_RE.search(unquoted)

        if target_type is not None and (is_reject or is_approve_specific):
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
            spoken = clar_q or f"Recorded {decision.replace('_', ' ')} for {target_label}."
        elif _APPROVE_ALL_RE.search(unquoted):
            matched_payload = VoiceAuthPayload(decision="approve_all", plan_id=active_plan_id)
            spoken = "All eligible actions approved. Say 'Execute approved actions' when ready to run."

    if matched_payload is None:
        return None

    if not has_active_plan or not active_plan_id:
        return RouterResult(
            route_type="plan_or_correction",
            language_detected=lang,  # type: ignore[arg-type]
            rejection_reason="Voice confirmation is only valid when an active plan exists.",
            spoken_feedback="There is no active plan to approve, reject, cancel, or execute.",
        )

    return RouterResult(
        route_type="voice_auth",
        language_detected=lang,  # type: ignore[arg-type]
        is_read_only=matched_payload.decision in {"read_again", "defer_execute"},
        requires_confirmation=matched_payload.decision != "read_again",
        voice_auth=matched_payload,
        spoken_feedback=spoken,
    )


def _try_route_undo(unquoted: str, lang: str, has_active_plan: bool) -> RouterResult | None:
    if has_active_plan and _ACTIVE_PLAN_TIME_REVERT_RE.search(unquoted):
        return None

    lower = unquoted.lower()
    if not re.search(
        r"\b(?:undo|revert|wapas\s+lo|vaapas\s+lo)\b|वापस\s+लो",
        lower,
    ):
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
        r"\b(?:undo|revert)\s+(?:the\s+|that\s+|last\s+)?(?:created\s+)?(?:task|reminder|calendar\s+event|event|meeting|appointment)\s+(?:for\s+|named\s+|called\s+)?([A-Za-z0-9\s-]{2,60})$",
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
    unquoted: str,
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

    # 1. task_reopen
    m_reopen = (
        re.search(r"\breopen\s+(?:the\s+|my\s+)?task\s+(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\btask\s+(.+?)\s+(?:ko\s+)?(?:reopen|phir\s+se\s+open|dobara\s+kholo)\s*(?:karo|kar\s+do)?$", unquoted, re.IGNORECASE)
        or re.search(r"\bmark\s+(?:the\s+|my\s+)?task\s+(.+?)\s+(?:as\s+)?pending$", unquoted, re.IGNORECASE)
    )
    if m_reopen:
        q = m_reopen.group(1).strip(" .?!")
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=RecordEditPayload(edit_type="task_reopen", target_query=q, timezone=tz_name),
            spoken_feedback=f"Reopening task '{q}'.",
        )

    # 2. task_rename
    m_rename = (
        re.search(r"\brename\s+(?:the\s+|my\s+)?task\s+(.+?)\s+to\s+(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\bchange\s+(?:the\s+|my\s+)?task\s+(.+?)\s+title\s+to\s+(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\btask\s+(.+?)\s+(?:ka\s+naam|title)\s+(.+?)\s+(?:kar\s+do|karo|rakh\s+do)$", unquoted, re.IGNORECASE)
    )
    if m_rename:
        old_q = m_rename.group(1).strip(" .?!'\"")
        new_t = m_rename.group(2).strip(" .?!'\"")
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=RecordEditPayload(
                edit_type="task_rename",
                target_query=old_q,
                new_title=new_t,
                timezone=tz_name,
            ),
            spoken_feedback=f"Renaming task '{old_q}' to '{new_t}'.",
        )

    # 3. reminder_cancel (avoid hijacking active-plan removal when active plan has an editable reminder without a specific stored query)
    m_rem_cancel = (
        re.search(r"\b(?:cancel|delete)\s+(?:my\s+|the\s+)?reminder\s+(?:for\s+|about\s+)?(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\breminder\s+(.+?)\s+(?:ko\s+)?(?:cancel|hata\s+do|hatao)\s*(?:karo|kar\s+do)?$", unquoted, re.IGNORECASE)
    )
    if m_rem_cancel and "reminder_create" not in active_types:
        q = m_rem_cancel.group(1).strip(" .?!'\"")
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=RecordEditPayload(edit_type="reminder_cancel", target_query=q, timezone=tz_name),
            spoken_feedback=f"Cancelling reminder '{q}'.",
        )

    # 4. reminder_reschedule
    m_rem_resched = (
        re.search(r"\breschedule\s+(?:my\s+|the\s+)?reminder\s+(?:for\s+|about\s+)?(.+?)\s+(?:to|for)\s+(.+)$", unquoted, re.IGNORECASE)
        or re.search(r"\bmove\s+(?:my\s+|the\s+)?reminder\s+(?:for\s+|about\s+)?(.+?)\s+to\s+(.+)$", unquoted, re.IGNORECASE)
    )
    if m_rem_resched and "reminder_create" not in active_types:
        q = m_rem_resched.group(1).strip(" .?!'\"")
        dt_expr = m_rem_resched.group(2).strip(" .?!")
        payload = _build_reschedule_payload("reminder_reschedule", q, dt_expr, reference_now_utc, tz_name)
        return RouterResult(
            route_type="record_edit",
            language_detected=lang,  # type: ignore[arg-type]
            record_edit=payload,
            spoken_feedback=f"Rescheduling reminder '{q}' to {dt_expr}.",
        )

    # 5. calendar_reschedule (avoid hijacking active-plan correction on pronoun "it" or active editable event)
    is_active_pronoun = bool(re.search(r"\b(?:reschedule|move|shift)\s+it\b", unquoted, re.IGNORECASE))
    if not (has_active_plan and (is_active_pronoun or "calendar_create_event" in active_types)):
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
            q = m_cal_resched.group(1).strip(" .?!'\"")
            dt_expr = m_cal_resched.group(2).strip(" .?!")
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
    raw = (text or "").strip()
    lang = _detect_language(raw) if raw else "unknown"
    unquoted, _ = _mask_quoted_spans(raw)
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
            unquoted=unquoted,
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
