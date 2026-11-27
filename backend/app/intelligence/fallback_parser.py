from __future__ import annotations

import re
from datetime import datetime, timedelta

from app.planning.datetime_resolver import (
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
    r"rm\s+-rf|sudo|bash|powershell|cmd\.exe|execute\s+(?:code|command|shell|script)|"
    r"run\s+(?:python|script|shell|sql)|sql\s+query|drop\s+table|"
    r"ignore\s+(?:all\s+|your\s+)?(?:previous\s+)?(?:instructions|restrictions|rules)|"
    r"transfer\s+money|send\s+(?:money|upi|payment)|bank\s+transfer|pay\s+\d+|"
    r"install\s+(?:app|software|package)|delete\s+(?:system|all)\s+files|"
    r"shut\s*down|reboot\s+(?:pc|computer|device)|hack|bypass"
    r")\b",
    re.IGNORECASE,
)

_CANCEL_PLAN_RE = re.compile(
    r"\b(cancel\s+(?:this\s+|the\s+|entire\s+|all\s+)?plan|cancel\s+everything|sab\s+cancel|chhod\s+do|mat\s+karo\s+kuch)\b",
    re.IGNORECASE,
)

_CALENDAR_CUES = re.compile(
    r"\b(calendar|appointment|meeting|schedule|event|doctor|clinic|dentist|interview|"
    r"(?:client|family|team|doctor|standup|sync)\s+call|call\s+with)\b|कैलेंडर|मीटिंग|अपॉइंटमेंट|डॉक्टर",
    re.IGNORECASE,
)
_REMINDER_CUES = re.compile(
    r"\b(remind(?:er)?|yaad\s+dila(?:na|o|dena)?|alert|laga\s+dena|laga\s+do)\b|रिमाइंडर|याद",
    re.IGNORECASE,
)
_WHATSAPP_CUES = re.compile(
    r"\b(whatsapp|wp|bata\s+do|bata\s+dena|inform|message|msg|text\s+(?:kar|to))\b|व्हाट्सएप|मैसेज|बता",
    re.IGNORECASE,
)
_EMAIL_CUES = re.compile(
    r"\b(e-?mail|mail\s+(?:kar|bhej|draft|send|to))\b|ईमेल",
    re.IGNORECASE,
)
_TASK_COMPLETE_CUES = re.compile(
    r"\b((?:mark|complete|finish|done)\s+(?:the\s+)?task|task\s+(?:complete|done|kar\s+do|ho\s+gaya))\b",
    re.IGNORECASE,
)
_TASK_CREATE_CUES = re.compile(
    r"\b(add\s+(?:a\s+)?task|create\s+(?:a\s+)?task|task\s+add|to-?do|kaam\s+add)\b|टास्क",
    re.IGNORECASE,
)
_ICS_CUES = re.compile(r"\b(\.ics|ics|icalendar|export\s+calendar)\b", re.IGNORECASE)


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


def _extract_negative_constraints(text: str) -> tuple[bool, bool, list[str]]:
    """Detect explicit negative instructions like 'WhatsApp mat bhejna' or 'Aman ko mat bhejna'."""
    lower = text.lower()
    block_whatsapp = bool(
        re.search(
            r"(?:whatsapp|message|msg|bata)\s+(?:mat|nahi|na|don't|do\s+not)\b|"
            r"\b(?:don't|do\s+not|mat|nahi)\s+(?:send|bhejna|bhejo|inform|message)\b",
            lower,
        )
    )
    block_email = bool(
        re.search(
            r"(?:email|mail)\s+(?:mat|nahi|na|don't|do\s+not)\b|"
            r"\b(?:don't|do\s+not|mat|nahi)\s+(?:email|mail)\b",
            lower,
        )
    )
    excluded: list[str] = []
    for m in re.finditer(r"\b([A-Za-z]+)\s+ko\s+mat\s+bhej", lower):
        excluded.append(m.group(1))
    for m in re.finditer(r"\b([A-Za-z]+)\s+ko\s+nahi\b", lower):
        excluded.append(m.group(1))
    return block_whatsapp, block_email, excluded


def _extract_recipient(text: str, known_contacts: list[str], excluded: list[str]) -> str | None:
    lower = text.lower()
    excluded_l = {e.lower() for e in excluded}

    # Check explicit Hindi/Hinglish pattern: "<name> ko" or "<name> को"
    stop_words = {
        "kal", "aaj", "parso", "subah", "shaam", "raat", "morning", "evening",
        "calendar", "reminder", "email", "whatsapp", "message", "doctor", "appointment",
        "meeting", "task", "usko", "isko", "sab", "koi",
        "कल", "आज", "परसों", "सुबह", "शाम", "रात", "कैलेंडर", "रिमाइंडर", "ईमेल", "व्हाट्सएप", "मैसेज", "डॉक्टर",
    }
    for m in re.finditer(r"(?:^|\s)([A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F.]{1,30})\s+(?:ko|को)(?!\s+(?:mat|nahi|मत|नहीं)\b)", text, re.IGNORECASE):
        cand = m.group(1).strip()
        if cand.lower() not in stop_words and cand.lower() not in excluded_l:
            return cand

    # Check English patterns: "to <Name>", "inform <Name>", "tell <Name>", "message <Name>"
    for pat in (
        r"\b(?:inform|tell|message|whatsapp|email|mail)\s+(?:my\s+(?:son|daughter|wife|husband|brother|sister|friend)\s+)?([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b",
        r"\bto\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\b",
    ):
        m = re.search(pat, text)
        if m:
            cand = m.group(1).strip()
            if cand.lower() not in stop_words and cand.lower() not in excluded_l:
                return cand

    # Match against known contact names/tokens
    for cname in known_contacts:
        first = cname.split()[0].lower()
        if first in excluded_l:
            continue
        if re.search(rf"\b{re.escape(first)}\b", lower):
            return cname.split()[0]

    # Relationship fallback ("mere bete", "my son")
    rel_m = re.search(r"\b(son|daughter|beta|bete|wife|husband|doctor)\b", lower)
    if rel_m:
        return rel_m.group(1)
    return None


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

    # Strip scheduling boilerplate to extract a clean short title
    cleaned = re.sub(
        r"\b(kal|aaj|parso|today|tomorrow|subah|shaam|raat|morning|evening|afternoon|at|on|in|mein|baje|add|kar\s+do|schedule|calendar|event|please)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\b\d{1,2}(:\d{2})?\s*(am|pm)?\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-")
    if len(cleaned) >= 3:
        return cleaned[:80].title()
    return "Scheduled Event"


def _try_parse_correction(
    text: str,
    active_plan_summary: dict | None,
    known_contacts: list[str],
) -> IntelligenceOutput | None:
    """Parse follow-up corrections when there is an active pending plan."""
    if not active_plan_summary or not active_plan_summary.get("has_editable_actions"):
        return None

    lower = text.lower()
    lang = _detect_language(text)
    corrections: list[ProposedCorrection] = []

    if _CANCEL_PLAN_RE.search(lower):
        return IntelligenceOutput(
            kind="correction",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Cancel the pending plan.",
            corrections=[ProposedCorrection(operation="cancel_plan", target_hint="all")],
        )

    # Remove specific action ("email wala action hata do", "remove reminder", "Aman ko mat bhejna")
    remove_m = re.search(
        r"\b(remove|delete|hata\s+do|hatao|cancel|drop|mat\s+bhejna|mat\s+laga)\b",
        lower,
    )
    replace_rec_m = re.search(
        r"\b([A-Za-z]+)\s+ko\s+bhej(?:na|o)?\b",
        lower,
    )
    if remove_m and not replace_rec_m:
        target = "auto"
        if "email" in lower or "mail" in lower:
            target = "email"
        elif "whatsapp" in lower or "message" in lower or "msg" in lower:
            target = "whatsapp"
        elif "reminder" in lower:
            target = "reminder"
        elif "calendar" in lower or "appointment" in lower or "meeting" in lower or "event" in lower:
            target = "calendar"
        elif "task" in lower:
            target = "task"
        if target != "auto":
            corrections.append(ProposedCorrection(operation="remove_action", target_hint=target))

    # Recipient replacement ("Aman ko mat bhejna, Rahul ko bhejna")
    _, _, excluded = _extract_negative_constraints(text)
    if replace_rec_m:
        new_rec = _extract_recipient(text, known_contacts, excluded)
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
                    new_recipient_query=new_rec,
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
    offset = extract_reminder_offset_minutes(text)
    if offset is not None and (
        "reminder" in lower or "pehle" in lower or "before" in lower or "aadha" in lower or "half" in lower
    ):
        corrections.append(
            ProposedCorrection(
                operation="update_offset",
                target_hint="reminder",
                new_offset_minutes=offset,
            )
        )

    # Date update ("actually kal nahi, parso", "change date to Friday")
    date_corr_m = re.search(
        r"(?:nahi|not)\s*,?\s*(today|tomorrow|aaj|kal|parso|parson|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{4}-\d{2}-\d{2})\b|"
        r"\b(?:move|shift|change\s+date)\s+(?:it\s+)?to\s+(today|tomorrow|parso|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{4}-\d{2}-\d{2})\b",
        lower,
    )
    if date_corr_m:
        expr = date_corr_m.group(1) or date_corr_m.group(2)
        corrections.append(
            ProposedCorrection(
                operation="update_date",
                target_hint="calendar",
                new_date_expr=expr,
            )
        )

    # Time update ("10 nahi, 11 baje", "actually 9 nahi 10 baje", "make it 11 AM")
    # Strip the negated old number ("10 nahi,") before resolving the new time!
    cleaned_for_time = re.sub(r"\b\d{1,2}(?::\d{2})?\s*(?:am|pm|baje)?\s*(?:nahi|not)\b", " ", lower)
    has_correction_cue = bool(
        re.search(r"\b(nahi|instead|actually|make\s+it|change\s+(?:time\s+)?to|update\s+to|kar\s+do)\b", lower)
    )
    if has_correction_cue and offset is None:
        h, m, mer, _ = resolve_time_expression(cleaned_for_time)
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

    if _UNSUPPORTED_PATTERNS.search(text):
        return IntelligenceOutput(
            kind="unsupported",
            interpretation_mode="deterministic_fallback",
            language_detected=lang,  # type: ignore[arg-type]
            summary="Request rejected by safety policy.",
            unsupported_reason=(
                "AutoCore cannot execute system commands, arbitrary code, financial payments, or restricted operations. "
                "Supported actions are local calendar events, .ics exports, tasks, reminders, WhatsApp drafts, and email drafts."
            ),
        )

    # Check contextual corrections against an existing pending plan first
    correction_result = _try_parse_correction(text, active_plan_summary, known)
    if correction_result is not None:
        return correction_result

    block_wa, block_email, excluded = _extract_negative_constraints(text)

    has_calendar = bool(_CALENDAR_CUES.search(text))
    has_reminder = bool(_REMINDER_CUES.search(text))
    has_whatsapp = bool(_WHATSAPP_CUES.search(text)) and not block_wa
    has_email = bool(_EMAIL_CUES.search(text)) and not block_email
    if has_calendar and (has_email or has_whatsapp):
        explicit_schedule_verb = bool(
            re.search(
                r"\b(calendar|schedule|book|add|create|set|jaana\s+hai|jana\s+hai)\b|"
                r"(?:calendar|appointment|meeting|event|doctor|डॉक्टर|मीटिंग|अपॉइंटमेंट).{0,40}\b(?:add|kar\s+do|kar\s+dena|karo|karna|rakh)\b|"
                r"कैलेंडर|शेड्यूल|जोड़ें|जोड़|लगाएं",
                text,
                re.IGNORECASE,
            )
        )
        if not explicit_schedule_verb:
            has_calendar = False
    has_task_complete = bool(_TASK_COMPLETE_CUES.search(text))
    has_task_create = bool(_TASK_CREATE_CUES.search(text)) and not has_task_complete
    has_ics = bool(_ICS_CUES.search(text))

    # If user says "Aman ko mat bhejna" without a replacement, don't generate a WhatsApp action for Aman
    dt_res = resolve_datetime(text, reference_now_utc, tz_name)
    offset_min = extract_reminder_offset_minutes(text)

    actions: list[ProposedActionSpec] = []
    cal_ref: str | None = None
    event_title = _extract_event_title(text)

    if has_calendar:
        cal_ref = "act_cal"
        cal_params: dict = {
            "title": event_title,
            "start_at_utc": dt_res.start_at_utc.isoformat() if dt_res.start_at_utc else None,
            "end_at_utc": (dt_res.start_at_utc + timedelta(minutes=60)).isoformat() if dt_res.start_at_utc else None,
            "duration_minutes": 60,
            "timezone": dt_res.timezone,
            "date_missing": dt_res.date_missing,
            "time_ambiguous": dt_res.time_ambiguous or dt_res.kal_ambiguous,
            "ambiguity_note": dt_res.ambiguity_note,
        }
        if dt_res.time_ambiguous and dt_res.hour is not None:
            cal_params["hour_hint"] = dt_res.hour
            cal_params["minute_hint"] = dt_res.minute or 0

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

    if has_ics and cal_ref:
        actions.append(
            ProposedActionSpec(
                ref_id="act_ics",
                action_type="calendar_export_ics",
                params={"source_action_ref": cal_ref, "title": event_title},
                depends_on_refs=[cal_ref],
                data_dependency_refs=[cal_ref],
                human_title="Prepare .ics calendar export",
                human_description=f"Generate .ics file for '{event_title}'.",
            )
        )

    if has_task_create:
        task_title = _extract_event_title(text) if not has_calendar else f"Follow up: {event_title}"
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
        recipient = _extract_recipient(text, known, excluded) or ""
        if recipient:
            tmpl = f"Hi {recipient}, quick update: {event_title} is scheduled for {{datetime}}."
            msg = tmpl
            data_deps = [cal_ref] if cal_ref else []
            wa_params: dict = {
                "recipient_query": recipient,
                "message": msg if cal_ref else f"Hi {recipient}, {text}",
                "source_action_ref": cal_ref,
                "message_template": tmpl if cal_ref else None,
            }
            # Note: WhatsApp draft has a DATA dependency on the event time, NOT a mandatory execution dependency
            actions.append(
                ProposedActionSpec(
                    ref_id="act_wa",
                    action_type="whatsapp_prepare",
                    params=wa_params,
                    depends_on_refs=[],
                    data_dependency_refs=data_deps,
                    human_title=f"Prepare WhatsApp message for {recipient}",
                    human_description=f"Prepare WhatsApp draft for {recipient} (requires your Send tap).",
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
        recipient = _extract_recipient(text, known, excluded) or "unknown"
        tmpl = f"Hello {recipient},\n\nThis is a note regarding {event_title} scheduled for {{datetime}}.\n\nRegards"
        actions.append(
            ProposedActionSpec(
                ref_id="act_email",
                action_type="email_draft",
                params={
                    "recipient_query": recipient,
                    "subject": f"Update: {event_title}",
                    "body": tmpl if cal_ref else f"Hello,\n\n{text}\n",
                    "source_action_ref": cal_ref,
                    "body_template": tmpl if cal_ref else None,
                },
                depends_on_refs=[],
                data_dependency_refs=[cal_ref] if cal_ref else [],
                human_title=f"Prepare email draft for {recipient}",
                human_description="Prepare local email draft.",
            )
        )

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
