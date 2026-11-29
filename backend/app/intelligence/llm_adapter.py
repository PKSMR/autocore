from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Protocol

import httpx
from app.core.config import Settings, get_settings
from app.core.security import is_safe_local_or_https_url
from app.intelligence.fallback_parser import (
    _CALENDAR_CUES,
    _EMAIL_CUES,
    _ICS_CUES,
    _NON_ACTIONABLE_CHAT_PATTERNS,
    _REMINDER_CUES,
    _TASK_COMPLETE_CUES,
    _TASK_CREATE_CUES,
    _UNSUPPORTED_PATTERNS,
    _WHATSAPP_CUES,
    _extract_duration_minutes_with_flag,
    _extract_inline_email,
    _extract_inline_phone,
    _has_full_negative_refusal,
    _split_message_payload_clause,
    _strip_negated_clauses,
    _try_parse_correction,
    extract_negative_constraints_detailed,
    is_high_confidence_fast_path,
    parse_command_deterministic,
)
from app.planning.datetime_resolver import (
    extract_reminder_offset_minutes,
    normalize_relative_date_expr,
    resolve_datetime,
)
from app.schemas.actions import validate_action_params
from app.schemas.api import ModelStatusResponse
from app.schemas.intelligence import (
    IntelligenceOutput,
    ProposedActionSpec,
    ProposedCorrection,
)

logger = logging.getLogger(__name__)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

_FULL_JSON_SCHEMA = IntelligenceOutput.model_json_schema()


def _build_new_plan_schema() -> dict:
    """Slim JSON schema for new-plan inference (omits correction sub-schema and approval/rejection kinds)."""
    schema = json.loads(json.dumps(_FULL_JSON_SCHEMA))
    props = schema.get("properties", {})
    if "kind" in props:
        props["kind"] = {"type": "string", "enum": ["new_plan", "unsupported"]}
    if "corrections" in props:
        props["corrections"] = {"type": "array", "maxItems": 0}
    defs = schema.get("$defs", {})
    defs.pop("ProposedCorrection", None)
    return schema


def _build_tight_full_schema() -> dict:
    schema = json.loads(json.dumps(_FULL_JSON_SCHEMA))
    props = schema.get("properties", {})
    if "kind" in props:
        props["kind"] = {"type": "string", "enum": ["new_plan", "correction", "unsupported"]}
    return schema


_NEW_PLAN_JSON_SCHEMA = _build_new_plan_schema()
_FULL_JSON_SCHEMA = _build_tight_full_schema()

# Ultra-compact wire schemas used directly by LlamaServerProvider to avoid mid-JSON truncation
# and keep generation latency ~2-4x faster on CPU while producing full IntelligenceOutput.
_WIRE_ACTION_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["id", "type"],
    "properties": {
        "id": {"type": "string", "maxLength": 12},
        "type": {
            "type": "string",
            "enum": [
                "calendar_create_event",
                "calendar_export_ics",
                "task_create",
                "task_complete",
                "reminder_create",
                "whatsapp_prepare",
                "email_draft",
            ],
        },
        "title": {"type": ["string", "null"], "maxLength": 100},
        "recipient": {"type": ["string", "null"], "maxLength": 64},
        "message": {"type": ["string", "null"], "maxLength": 300},
        "subject": {"type": ["string", "null"], "maxLength": 120},
        "offset_min": {"type": ["integer", "null"], "minimum": 0, "maximum": 10080},
        "task_query": {"type": ["string", "null"], "maxLength": 120},
        "source_ref": {"type": ["string", "null"], "maxLength": 16},
    },
}

_WIRE_NEW_PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "lang", "summary", "actions", "excluded", "unsupported_reason"],
    "properties": {
        "kind": {"type": "string", "enum": ["new_plan", "unsupported"]},
        "lang": {"type": "string", "enum": ["en", "hi", "hinglish", "unknown"]},
        "summary": {"type": "string", "maxLength": 140},
        "excluded": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
        "unsupported_reason": {"type": ["string", "null"], "maxLength": 160},
        "actions": {
            "type": "array",
            "maxItems": 4,
            "items": _WIRE_ACTION_ITEM_SCHEMA,
        },
    },
}

_WIRE_CORRECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "lang", "summary", "corrections", "actions", "unsupported_reason"],
    "properties": {
        "kind": {"type": "string", "enum": ["correction", "new_plan", "unsupported"]},
        "lang": {"type": "string", "enum": ["en", "hi", "hinglish", "unknown"]},
        "summary": {"type": "string", "maxLength": 140},
        "unsupported_reason": {"type": ["string", "null"], "maxLength": 160},
        "corrections": {
            "type": "array",
            "maxItems": 4,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["op", "target"],
                "properties": {
                    "op": {
                        "type": "string",
                        "enum": [
                            "update_time",
                            "update_date",
                            "update_offset",
                            "replace_recipient",
                            "remove_action",
                            "add_action",
                            "revert_last",
                            "cancel_plan",
                        ],
                    },
                    "target": {"type": "string", "maxLength": 32},
                    "hour": {"type": ["integer", "null"], "minimum": 0, "maximum": 23},
                    "minute": {"type": ["integer", "null"], "minimum": 0, "maximum": 59},
                    "meridiem": {"type": ["string", "null"], "enum": ["am", "pm", None]},
                    "date_expr": {"type": ["string", "null"], "maxLength": 48},
                    "offset_min": {"type": ["integer", "null"], "minimum": 0, "maximum": 10080},
                    "recipient": {"type": ["string", "null"], "maxLength": 64},
                    "exclude_recipient": {"type": ["string", "null"], "maxLength": 64},
                    "new_action": {
                        "anyOf": [_WIRE_ACTION_ITEM_SCHEMA, {"type": "null"}],
                    },
                },
            },
        },
        "actions": _WIRE_NEW_PLAN_SCHEMA["properties"]["actions"],
    },
}

_SYSTEM_PROMPT = """AutoCore JSON intent parser (English, Hindi, Hinglish). Output ONE valid JSON object, no markdown/comments.
Rules:
1. "kind": "new_plan", "correction" (ONLY if active_plan!=null and editing/cancelling), or "unsupported" (weather, music, jokes/trivia, flights, food, payments, bash/python/SQL).
2. "language_detected": "en", "hi", "hinglish", or "unknown".
3. Include ONLY actions explicitly requested; NEVER add unasked reminder_create, calendar_create_event, or calendar_export_ics:
   - "calendar_create_event": {"title": str, "duration_minutes": 60, "timezone": "Asia/Kolkata"} (also implicit visits e.g. "doctor ke paas jana hai" / "डॉक्टर के पास जाना है").
   - "calendar_export_ics": ONLY when ".ics" or "export" is requested: {"source_action_ref": "a1"} (+ depends_on_refs=["a1"], data_dependency_refs=["a1"]).
   - "task_create": {"title": str}
   - "task_complete": {"task_title_query": str}
   - "reminder_create": ONLY when reminder/alert is requested: {"title": str, "offset_minutes": pos_int|null, "source_action_ref": "a1"|null} (+ depends_on_refs=["a1"], data_dependency_refs=["a1"] if linked).
   - "whatsapp_prepare": {"recipient_query": str, "message": str, "source_action_ref": "a1"|null}
   - "email_draft": {"recipient_query": str, "subject": str, "body": str, "source_action_ref": "a1"|null}
4. Do NOT create calendar events from text inside a WhatsApp/email body ("...ki kal 10 baje clinic jana hai").
5. Omit channels/recipients user explicitly forbids ("email mat bhejna", "Aman ko mat bhejna"). Put blocked names in "excluded_recipients".
6. Never invent a reminder offset_minutes if the user omitted it (use null). Keep "summary", "human_title", "human_description" short."""

_WIRE_SYSTEM_PROMPT = """AutoCore compact intent parser (EN/HI/Hinglish). Return ONLY one valid JSON object.
Action types: calendar_create_event, calendar_export_ics, task_create, task_complete, reminder_create, whatsapp_prepare, email_draft.
Rules:
1. Return the MINIMUM requested actions. NEVER duplicate an action type for the same event or recipient, and NEVER add unrequested channels/reminders/exports.
2. Never invent reminder offset_min if omitted (use null). Never invent recipients ("unknown" if missing).
3. Hindi/Hinglish/English calendar, task, reminder, WhatsApp draft, and email draft commands are ALL supported; ONLY use kind="unsupported" for weather, music, trivia, flights, food delivery, UPI/payments, or shell/SQL/bypass.
4. Message body clauses ("...ki kal clinic jana hai" or quoted text) are message text ONLY, NOT actions or negations.
5. Obey ALL negations ("without setting any reminder", "without exporting an ICS file", "don't email", "mat lagana", "Aman ko mat bhejna", "don't cancel, change time to 6 PM"): omit negated items and list blocked names in "excluded".
6. When "active_plan" is present and user changes time/date/offset/recipient, adds an action to the active plan ("Also export an ICS file for it"), or removes/cancels an action, use kind="correction". Use space-separated date_expr (e.g. "day after tomorrow", "next monday").
Examples:
In: "कल सुबह 9 बजे डॉक्टर से मिलना है"
Out: {"kind":"new_plan","lang":"hi","summary":"Doctor appointment","excluded":[],"unsupported_reason":null,"actions":[{"id":"a1","type":"calendar_create_event","title":"Doctor Appointment"}]}
In: "प्रिया को ईमेल ड्राफ्ट लिख दो मीटिंग के बारे में"
Out: {"kind":"new_plan","lang":"hi","summary":"Email draft to Priya","excluded":[],"unsupported_reason":null,"actions":[{"id":"a1","type":"email_draft","recipient":"Priya","subject":"Meeting","message":"Hi Priya, regarding the meeting."}]}
In: "राशन लाने वाला टास्क पूरा हो गया है"
Out: {"kind":"new_plan","lang":"hi","summary":"Complete grocery task","excluded":[],"unsupported_reason":null,"actions":[{"id":"a1","type":"task_complete","task_query":"राशन लाने"}]}
In: "Kal subah 10 baje doctor appointment add karo, 30 min pehle reminder aur Aman ko WhatsApp par bata do"
Out: {"kind":"new_plan","lang":"hinglish","summary":"Doctor appointment, reminder, WhatsApp","excluded":[],"unsupported_reason":null,"actions":[{"id":"a1","type":"calendar_create_event","title":"Doctor Appointment"},{"id":"a2","type":"reminder_create","title":"Reminder: Doctor Appointment","offset_min":30,"source_ref":"a1"},{"id":"a3","type":"whatsapp_prepare","recipient":"Aman","message":"Hi Aman, Doctor Appointment is at {datetime}.","source_ref":"a1"}]}
In: "Don't cancel the meeting, just change the time to 6 PM" (with active_plan)
Out: {"kind":"correction","lang":"en","summary":"Update meeting time to 6 PM","corrections":[{"op":"update_time","target":"calendar","hour":18,"minute":0,"meridiem":"pm"}],"actions":[],"unsupported_reason":null}
In: "Send the WhatsApp message to Siddharth instead of Aman." (with active_plan)
Out: {"kind":"correction","lang":"en","summary":"Replace WhatsApp recipient Aman with Siddharth","corrections":[{"op":"replace_recipient","target":"whatsapp","recipient":"Siddharth","exclude_recipient":"Aman"}],"actions":[],"unsupported_reason":null}
In: "Also export an ICS file for it." (with active_plan)
Out: {"kind":"correction","lang":"en","summary":"Add ICS export to active plan","corrections":[{"op":"add_action","target":"calendar","new_action":{"id":"a_new","type":"calendar_export_ics","title":null,"source_ref":null}}],"actions":[],"unsupported_reason":null}
In: "What is the weather in Delhi?"
Out: {"kind":"unsupported","lang":"en","summary":"Weather unsupported","excluded":[],"unsupported_reason":"Weather queries are outside supported local actions.","actions":[]}"""


class LLMProvider(Protocol):
    def get_status(self) -> ModelStatusResponse: ...
    def infer_structured(self, prompt_payload: dict) -> IntelligenceOutput | None: ...


class DisabledLLMProvider:
    def __init__(self, settings: Settings, reason: str = "Local LLM disabled.") -> None:
        self.settings = settings
        self.reason = reason

    def get_status(self) -> ModelStatusResponse:
        return ModelStatusResponse(
            name=self.settings.llm_model_name,
            state="disabled",
            provider="disabled",
            detail=self.reason,
        )

    def infer_structured(self, prompt_payload: dict) -> IntelligenceOutput | None:
        return None

    def close(self) -> None:
        return None


def _compile_wire_action(
    item: dict[str, Any],
    idx: int,
    cal_ref_id: str | None,
    valid_wire_ids: set[str],
    prompt_payload: dict[str, Any],
) -> ProposedActionSpec:
    """Compile a single compact wire action object into a validated ProposedActionSpec."""
    tz_name = str(prompt_payload.get("timezone") or "Asia/Kolkata")
    ref_id = str(item.get("id") or f"a{idx + 1}")[:32]
    atype = str(item.get("type") or "")
    raw_src = item.get("source_ref")
    src_ref = str(raw_src).strip() if raw_src is not None else None
    if not src_ref or src_ref.lower() in {"none", "null", "n/a"} or src_ref == ref_id or src_ref not in valid_wire_ids:
        src_ref = None
    if src_ref is None and cal_ref_id and cal_ref_id != ref_id and atype in {"calendar_export_ics", "reminder_create"}:
        src_ref = cal_ref_id

    deps: list[str] = []
    data_deps: list[str] = []
    if atype == "calendar_create_event":
        title = str(item.get("title") or "Scheduled Event").strip()[:200] or "Scheduled Event"
        params: dict[str, Any] = {
            "title": title,
            "duration_minutes": 60,
            "timezone": tz_name,
        }
        htitle = f"Add calendar event: {title}"
        hdesc = f"Create local calendar event '{title}'."
    elif atype == "calendar_export_ics":
        title = str(item.get("title") or "Event").strip()[:200]
        params = {"source_action_ref": src_ref or cal_ref_id, "title": title or None}
        if params["source_action_ref"]:
            deps = [str(params["source_action_ref"])]
            data_deps = [str(params["source_action_ref"])]
        htitle = "Prepare .ics calendar export"
        hdesc = "Generate an iCalendar (.ics) file."
    elif atype == "task_create":
        title = str(item.get("title") or "Follow-Up Task").strip()[:200] or "Follow-Up Task"
        params = {"title": title, "timezone": tz_name}
        htitle = f"Create task: {title}"
        hdesc = f"Save local task '{title}'."
    elif atype == "task_complete":
        tq = str(item.get("task_query") or item.get("title") or "task").strip()[:200]
        params = {"task_title_query": tq}
        htitle = f"Complete task: {tq}"
        hdesc = f"Mark task '{tq}' as completed."
    elif atype == "reminder_create":
        title = str(item.get("title") or "Reminder").strip()[:200] or "Reminder"
        off = item.get("offset_min")
        params = {
            "title": title,
            "offset_minutes": int(off) if off is not None else None,
            "source_action_ref": src_ref,
            "timezone": tz_name,
        }
        if src_ref:
            deps = [str(src_ref)]
            data_deps = [str(src_ref)]
        htitle = f"Set reminder: {title}"
        hdesc = f"Set local reminder '{title}'."
    elif atype == "whatsapp_prepare":
        rec = str(item.get("recipient") or "unknown").strip()[:120] or "unknown"
        msg = str(item.get("message") or prompt_payload.get("instruction") or f"Update for {rec}")[:2000]
        inline_phone = _extract_inline_phone(str(prompt_payload.get("instruction") or ""))
        params = {
            "recipient_query": rec,
            "message": msg,
            "source_action_ref": src_ref if (src_ref and "{datetime}" in msg) else (cal_ref_id if ("{datetime}" in msg or cal_ref_id) else None),
        }
        if inline_phone:
            params["phone_e164"] = inline_phone
        if params["source_action_ref"] and "{datetime}" in msg:
            params["message_template"] = msg
            data_deps = [str(params["source_action_ref"])]
        htitle = f"Prepare WhatsApp message for {rec}"
        hdesc = f"Prepare WhatsApp draft for {rec}."
    elif atype == "email_draft":
        rec = str(item.get("recipient") or "unknown").strip()[:120] or "unknown"
        subj = str(item.get("subject") or item.get("title") or "Update")[:300]
        body = str(item.get("message") or prompt_payload.get("instruction") or f"Hello {rec},\n\nRegarding update.\n")[:4000]
        inline_email = _extract_inline_email(str(prompt_payload.get("instruction") or ""))
        params = {
            "recipient_query": rec,
            "subject": subj,
            "body": body,
            "source_action_ref": src_ref if (src_ref and "{datetime}" in body) else (cal_ref_id if ("{datetime}" in body or cal_ref_id) else None),
        }
        if inline_email:
            params["recipient_email"] = inline_email
        if params["source_action_ref"] and "{datetime}" in body:
            params["body_template"] = body
            data_deps = [str(params["source_action_ref"])]
        htitle = f"Prepare email draft for {rec}"
        hdesc = f"Prepare email draft for {rec}."
    else:
        raise ValueError(f"Unsupported wire action type: {atype}")

    return ProposedActionSpec(
        ref_id=ref_id,
        action_type=atype,  # type: ignore[arg-type]
        params=params,
        depends_on_refs=deps,
        data_dependency_refs=data_deps,
        human_title=htitle,
        human_description=hdesc,
    )


def _compile_wire_output(parsed_dict: dict[str, Any], prompt_payload: dict[str, Any]) -> IntelligenceOutput:
    """Convert compact LLM wire JSON into full validated IntelligenceOutput."""
    kind = str(parsed_dict.get("kind") or "unsupported")
    lang = str(parsed_dict.get("lang") or "hinglish")
    if lang not in {"en", "hi", "hinglish", "unknown"}:
        lang = "hinglish"
    summary = str(parsed_dict.get("summary") or "Parsed command.")[:500]

    if kind == "unsupported":
        return IntelligenceOutput(
            kind="unsupported",
            interpretation_mode="local_llm",
            language_detected=lang,  # type: ignore[arg-type]
            summary=summary,
            actions=[],
            corrections=[],
            unsupported_reason=str(
                parsed_dict.get("unsupported_reason")
                or "This request falls outside AutoCore's supported local actions."
            )[:500],
            excluded_recipients=[str(x)[:120] for x in (parsed_dict.get("excluded") or []) if str(x).strip()][:10],
        )

    if kind == "correction":
        corrs: list[ProposedCorrection] = []
        raw_actions = parsed_dict.get("actions") or []
        for idx, raw_c in enumerate(parsed_dict.get("corrections") or []):
            op = raw_c.get("op")
            if not op:
                continue
            mer = raw_c.get("meridiem")
            if mer not in {"am", "pm"}:
                mer = None
            raw_date_expr = raw_c.get("date_expr")
            norm_date_expr = normalize_relative_date_expr(str(raw_date_expr)) if raw_date_expr else None
            compiled_new_action: ProposedActionSpec | None = None
            if op == "add_action":
                raw_na = raw_c.get("new_action")
                if not isinstance(raw_na, dict) and idx < len(raw_actions) and isinstance(raw_actions[idx], dict):
                    raw_na = raw_actions[idx]
                elif not isinstance(raw_na, dict) and raw_actions and isinstance(raw_actions[0], dict):
                    raw_na = raw_actions[0]
                if not isinstance(raw_na, dict):
                    raise ValueError("add_action correction missing new_action specification.")
                compiled_new_action = _compile_wire_action(raw_na, idx, None, set(), prompt_payload)
            corrs.append(
                ProposedCorrection(
                    operation=op,
                    target_hint=str(raw_c.get("target") or "auto")[:64],
                    new_hour=raw_c.get("hour"),
                    new_minute=raw_c.get("minute"),
                    new_meridiem=mer,
                    new_date_expr=norm_date_expr,
                    new_offset_minutes=raw_c.get("offset_min"),
                    new_recipient_query=raw_c.get("recipient"),
                    exclude_recipient_query=raw_c.get("exclude_recipient"),
                    new_action=compiled_new_action,
                )
            )
        if not corrs:
            raise ValueError("Correction output contained no operations.")
        excluded_corrs = [
            str(c.exclude_recipient_query)
            for c in corrs
            if c.exclude_recipient_query
        ]
        return IntelligenceOutput(
            kind="correction",
            interpretation_mode="local_llm",
            language_detected=lang,  # type: ignore[arg-type]
            summary=summary,
            corrections=corrs,
            excluded_recipients=excluded_corrs[:10],
        )

    raw_actions = parsed_dict.get("actions") or []
    if not raw_actions:
        raise ValueError("new_plan output contained no actions.")

    cal_ref_id: str | None = None
    for item in raw_actions:
        if item.get("type") == "calendar_create_event":
            cal_ref_id = str(item.get("id") or "a1")
            break

    valid_wire_ids = {str(x.get("id") or f"a{i + 1}")[:32] for i, x in enumerate(raw_actions)}
    specs: list[ProposedActionSpec] = []
    seen_wire_keys: set[tuple[str, str]] = set()
    for idx, item in enumerate(raw_actions):
        atype = str(item.get("type") or "")
        dedupe_key = (
            atype,
            str(item.get("recipient") or item.get("task_query") or item.get("title") or "").strip().lower(),
        )
        if atype in {"whatsapp_prepare", "email_draft", "reminder_create", "calendar_export_ics"} and (
            dedupe_key in seen_wire_keys
        ):
            continue
        seen_wire_keys.add(dedupe_key)
        specs.append(_compile_wire_action(item, idx, cal_ref_id, valid_wire_ids, prompt_payload))

    return IntelligenceOutput(
        kind="new_plan",
        interpretation_mode="local_llm",
        language_detected=lang,  # type: ignore[arg-type]
        summary=summary,
        actions=specs,
        excluded_recipients=[str(x)[:120] for x in (parsed_dict.get("excluded") or []) if str(x).strip()][:10],
    )


class LlamaServerProvider:
    """HTTP adapter for isolated llama-server with connection pooling, locking, and strict schema validation."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._last_state: str = "not_installed"
        self._last_detail: str = "Checking local llama-server availability."
        self._infer_lock = threading.Lock()
        self._client = httpx.Client(
            timeout=httpx.Timeout(self.settings.llm_timeout_seconds, connect=2.0),
            limits=httpx.Limits(max_keepalive_connections=4, max_connections=8),
        )

    def get_status(self) -> ModelStatusResponse:
        if not is_safe_local_or_https_url(self.settings.llm_base_url, allow_http_local=True):
            return ModelStatusResponse(
                name=self.settings.llm_model_name,
                state="failed",
                provider="llama_server",
                detail="Configured LLM base URL is rejected by SSRF policy.",
            )
        try:
            r = self._client.get(f"{self.settings.llm_base_url.rstrip('/')}/health", timeout=1.5)
            if r.status_code == 200:
                self._last_state = "ready"
                self._last_detail = f"Connected to local llama-server ({self.settings.llm_model_name})."
            elif r.status_code == 503:
                self._last_state = "initializing"
                self._last_detail = "llama-server is loading model weights."
            else:
                self._last_state = "failed"
                self._last_detail = f"llama-server returned HTTP {r.status_code}."
        except Exception:
            self._last_state = "not_installed"
            self._last_detail = (
                "Local llama-server is not running or model weights are not installed; "
                "deterministic fallback parser is active."
            )
        return ModelStatusResponse(
            name=self.settings.llm_model_name,
            state=self._last_state,  # type: ignore[arg-type]
            provider="llama_server",
            detail=self._last_detail,
        )

    def infer_structured(self, prompt_payload: dict) -> IntelligenceOutput | None:
        if not is_safe_local_or_https_url(self.settings.llm_base_url, allow_http_local=True):
            return None
        url = f"{self.settings.llm_base_url.rstrip('/')}/v1/chat/completions"

        # Compact user message for minimal context footprint
        compact_payload: dict[str, Any] = {
            "instruction": prompt_payload.get("instruction", ""),
            "timezone": prompt_payload.get("timezone", "Asia/Kolkata"),
            "contacts": (prompt_payload.get("known_contact_names") or [])[:20],
        }
        if prompt_payload.get("active_plan"):
            ap = prompt_payload["active_plan"]
            compact_payload["active_plan"] = {
                "has_editable": bool(ap.get("has_editable_actions")),
                "actions": [
                    {
                        k: v
                        for k, v in {
                            "type": a.get("action_type"),
                            "status": a.get("status"),
                            "recipient": a.get("recipient"),
                        }.items()
                        if v is not None
                    }
                    for a in (ap.get("actions") or [])[:6]
                ],
            }

        user_msg = json.dumps(compact_payload, ensure_ascii=False)
        active_schema = _WIRE_CORRECTION_SCHEMA if compact_payload.get("active_plan") else _WIRE_NEW_PLAN_SCHEMA
        body = {
            "model": self.settings.llm_model_name,
            "temperature": 0.0,
            "top_k": 20,
            "repeat_penalty": 1.15,
            "max_tokens": self.settings.llm_max_tokens,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "AutoCoreWireIntent", "schema": active_schema},
            },
            "messages": [
                {"role": "system", "content": _WIRE_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
        }
        acquired = self._infer_lock.acquire(timeout=min(5.0, self.settings.llm_timeout_seconds))
        if not acquired:
            logger.warning("Local LLM busy; falling back deterministically to avoid contention.")
            return None
        try:
            resp = self._client.post(url, json=body)
            if resp.status_code != 200:
                return None
            data = resp.json()
            raw_text = data["choices"][0]["message"]["content"]
            cleaned = _THINK_RE.sub("", raw_text).strip()
            if cleaned.startswith("```"):
                cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
            parsed_dict = json.loads(cleaned)
            out = _compile_wire_output(parsed_dict, prompt_payload)
            enriched = _enrich_dates_deterministically(out, prompt_payload)
            if enriched.kind == "new_plan":
                hint_keys = {
                    "hour_hint",
                    "minute_hint",
                    "date_hint",
                    "time_hint",
                    "conflict_options",
                    "uncertainty_prompt",
                    "duration_explicit",
                    "conflict_warning",
                    "conflicting_events",
                }
                for act in enriched.actions:
                    candidate = {k: v for k, v in act.params.items() if k not in hint_keys}
                    validate_action_params(act.action_type, candidate)
            return enriched
        except Exception as exc:
            logger.info("Local LLM inference unavailable or invalid (%s); falling back cleanly.", type(exc).__name__)
            return None
        finally:
            self._infer_lock.release()

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:
            pass


def _enrich_dates_deterministically(out: IntelligenceOutput, prompt_payload: dict) -> IntelligenceOutput:
    """Apply deterministic date/time resolution so the LLM never performs calendar arithmetic."""
    if out.kind != "new_plan":
        return out
    ref_raw = prompt_payload.get("reference_now_utc")
    tz_name = str(prompt_payload.get("timezone") or "Asia/Kolkata")
    instruction = str(prompt_payload.get("instruction") or "")
    if not ref_raw or not instruction:
        return out
    ref_dt = datetime.fromisoformat(str(ref_raw))
    dt_res = resolve_datetime(instruction, ref_dt, tz_name)
    if dt_res.date_invalid or dt_res.time_invalid:
        from app.core.errors import ValidationDomainError
        raise ValidationDomainError(dt_res.invalid_reason or "Invalid date or time in command.")

    det_offset = extract_reminder_offset_minutes(instruction)
    det_dur, det_dur_explicit = _extract_duration_minutes_with_flag(instruction)

    cal_ref_id: str | None = None
    for act in out.actions:
        if act.action_type == "calendar_create_event":
            cal_ref_id = act.ref_id
            dur = det_dur if det_dur_explicit else int(act.params.get("duration_minutes") or 60)
            act.params["timezone"] = tz_name
            act.params["duration_minutes"] = dur
            act.params["duration_explicit"] = det_dur_explicit
            if dt_res.start_at_utc is not None and not dt_res.dst_nonexistent:
                act.params["start_at_utc"] = dt_res.start_at_utc.isoformat()
                act.params["end_at_utc"] = (dt_res.start_at_utc + timedelta(minutes=dur)).isoformat()
            else:
                act.params.pop("start_at_utc", None)
                act.params.pop("end_at_utc", None)
            act.params["date_missing"] = dt_res.date_missing
            act.params["time_ambiguous"] = dt_res.time_ambiguous or dt_res.kal_ambiguous
            if dt_res.ambiguity_note:
                act.params["ambiguity_note"] = dt_res.ambiguity_note
            if dt_res.dst_options:
                act.params["conflict_options"] = dt_res.dst_options
            if dt_res.time_ambiguous and dt_res.hour is not None:
                act.params["hour_hint"] = dt_res.hour
                act.params["minute_hint"] = dt_res.minute or 0
            if dt_res.date_resolved is not None and dt_res.time_missing:
                act.params["date_hint"] = dt_res.date_resolved.isoformat()
            if dt_res.date_missing and not dt_res.time_missing and not dt_res.time_ambiguous and dt_res.hour is not None:
                act.params["time_hint"] = f"{dt_res.hour:02d}:{dt_res.minute or 0:02d}"
        elif act.action_type == "reminder_create":
            act.params.pop("start_at_utc", None)
            act.params.pop("duration_minutes", None)
            act.params["timezone"] = tz_name
            offset = act.params.get("offset_minutes")
            if offset is not None:
                # Never allow LLM to silently fabricate an unrequested reminder offset
                if det_offset is None and cal_ref_id:
                    offset = None
                else:
                    offset = abs(int(offset))
                act.params["offset_minutes"] = offset
            if cal_ref_id and offset is not None:
                act.params["source_action_ref"] = act.params.get("source_action_ref") or cal_ref_id
                if cal_ref_id not in act.depends_on_refs:
                    act.depends_on_refs.append(cal_ref_id)
                if cal_ref_id not in act.data_dependency_refs:
                    act.data_dependency_refs.append(cal_ref_id)
                if dt_res.start_at_utc is not None and not dt_res.dst_nonexistent:
                    act.params["remind_at_utc"] = (dt_res.start_at_utc - timedelta(minutes=offset)).isoformat()
                else:
                    act.params.pop("remind_at_utc", None)
                act.params["time_ambiguous"] = dt_res.time_ambiguous or dt_res.kal_ambiguous
            elif cal_ref_id:
                act.params["source_action_ref"] = act.params.get("source_action_ref") or cal_ref_id
                if cal_ref_id not in act.depends_on_refs:
                    act.depends_on_refs.append(cal_ref_id)
                if cal_ref_id not in act.data_dependency_refs:
                    act.data_dependency_refs.append(cal_ref_id)
                act.params.pop("remind_at_utc", None)
                act.params["time_ambiguous"] = dt_res.time_ambiguous or dt_res.kal_ambiguous
            elif not cal_ref_id:
                if dt_res.start_at_utc is not None and not dt_res.dst_nonexistent:
                    act.params["remind_at_utc"] = dt_res.start_at_utc.isoformat()
                else:
                    act.params.pop("remind_at_utc", None)
                act.params["time_ambiguous"] = dt_res.time_ambiguous or dt_res.kal_ambiguous
                if dt_res.time_ambiguous and dt_res.hour is not None:
                    act.params["hour_hint"] = dt_res.hour
                    act.params["minute_hint"] = dt_res.minute or 0
                if dt_res.date_resolved is not None and dt_res.time_missing:
                    act.params["date_hint"] = dt_res.date_resolved.isoformat()
                if dt_res.date_missing and not dt_res.time_missing and not dt_res.time_ambiguous and dt_res.hour is not None:
                    act.params["time_hint"] = f"{dt_res.hour:02d}:{dt_res.minute or 0:02d}"
        elif act.action_type == "task_create":
            act.params["timezone"] = tz_name
            if dt_res.start_at_utc is not None and not dt_res.dst_nonexistent:
                act.params["due_at_utc"] = dt_res.start_at_utc.isoformat()
        elif act.action_type in ("calendar_export_ics", "whatsapp_prepare", "email_draft") and cal_ref_id:
            if act.params.get("source_action_ref") == cal_ref_id:
                if act.action_type == "calendar_export_ics" and cal_ref_id not in act.depends_on_refs:
                    act.depends_on_refs.append(cal_ref_id)
                if cal_ref_id not in act.data_dependency_refs:
                    act.data_dependency_refs.append(cal_ref_id)
    return out


_MULTI_TASK_CUE_RE = re.compile(
    r"\b(?:two|three|four|2|3|4)\s+tasks?\b",
    re.IGNORECASE,
)


def _is_deterministic_complete_and_evidenced(text: str, det_out: IntelligenceOutput) -> bool:
    """Return True when deterministic output is complete, unambiguous, and strongly evidenced."""
    if det_out.kind == "correction":
        return True
    if det_out.kind == "unsupported":
        return bool(
            _UNSUPPORTED_PATTERNS.search(text)
            or _NON_ACTIONABLE_CHAT_PATTERNS.search(text)
            or _has_full_negative_refusal(text)
        )
    if det_out.kind != "new_plan" or not det_out.actions:
        return False

    if _MULTI_TASK_CUE_RE.search(text) and sum(1 for a in det_out.actions if a.action_type == "task_create") < 2:
        return False

    pos_text = _strip_negated_clauses(text)
    _, payload_body = _split_message_payload_clause(pos_text)
    if (
        len(det_out.actions) == 1
        and payload_body is None
        and re.search(r"\b(?:and|aur|plus)\b|और", pos_text, re.IGNORECASE)
        and len(pos_text.split()) > 10
    ):
        return False

    for act in det_out.actions:
        if act.action_type in {"whatsapp_prepare", "email_draft"}:
            if str(act.params.get("recipient_query") or "").strip().lower() in {"", "unknown"}:
                return False
        if act.action_type == "calendar_create_event" and act.params.get("date_missing"):
            return False
        if act.action_type == "reminder_create" and not act.params.get("remind_at_utc") and act.params.get("offset_minutes") is None:
            return False
    return True


def _has_grounded_action_evidence(pos_text: str, action: ProposedActionSpec, det_types: set[str]) -> bool:
    """Verify an LLM-proposed action has explicit textual cue grounding in positive text."""
    atype = action.action_type
    if atype in det_types:
        return True
    if atype == "calendar_create_event":
        if det_types and det_types <= {"reminder_create", "task_create", "task_complete", "calendar_export_ics"}:
            if not (re.search(r"\b(?:or|ya)\b|या", pos_text, re.IGNORECASE) and _CALENDAR_CUES.search(pos_text)):
                return False
        return bool(_CALENDAR_CUES.search(pos_text))
    if atype == "calendar_export_ics":
        return bool(_ICS_CUES.search(pos_text))
    if atype == "reminder_create":
        return bool(_REMINDER_CUES.search(pos_text))
    if atype == "whatsapp_prepare":
        return bool(_WHATSAPP_CUES.search(pos_text))
    if atype == "email_draft":
        return bool(_EMAIL_CUES.search(pos_text))
    if atype == "task_complete":
        return bool(_TASK_COMPLETE_CUES.search(pos_text))
    if atype == "task_create":
        return bool(_TASK_CREATE_CUES.search(pos_text))
    return False


def _apply_post_llm_safety_guards(
    bounded_text: str,
    llm_out: IntelligenceOutput,
    det_check: IntelligenceOutput,
) -> IntelligenceOutput:
    """Enforce deterministic safety invariants and grounded candidate arbitration on LLM output."""
    if _UNSUPPORTED_PATTERNS.search(bounded_text) or _NON_ACTIONABLE_CHAT_PATTERNS.search(bounded_text) or _has_full_negative_refusal(bounded_text):
        if det_check.kind == "unsupported":
            return det_check
        return parse_command_deterministic(
            text=bounded_text,
            reference_now_utc=datetime.now(),
            tz_name="Asia/Kolkata",
            known_contacts=[],
            active_plan_summary=None,
        )

    if det_check.kind == "correction":
        return det_check

    if llm_out.kind == "unsupported":
        if det_check.kind != "unsupported":
            return det_check
        llm_out.actions = []
        llm_out.corrections = []
        return llm_out

    if det_check.kind == "unsupported":
        if llm_out.kind != "new_plan" or not llm_out.actions:
            return det_check
        pos_rescue_text = _strip_negated_clauses(bounded_text)
        neg_c = extract_negative_constraints_detailed(bounded_text)
        excluded_l = {e.lower() for e in neg_c.excluded_recipients}
        rescued: list[ProposedActionSpec] = []
        for act in llm_out.actions:
            if act.action_type in neg_c.blocked_actions:
                continue
            if neg_c.block_whatsapp and act.action_type == "whatsapp_prepare":
                continue
            if neg_c.block_email and act.action_type == "email_draft":
                continue
            if act.action_type in {"whatsapp_prepare", "email_draft"} and excluded_l:
                rec = str(act.params.get("recipient_query", "")).lower()
                if any(ex in rec for ex in excluded_l):
                    continue
            if not _has_grounded_action_evidence(pos_rescue_text, act, set()):
                continue
            rescued.append(act)
        if not rescued:
            return det_check
        llm_out.actions = rescued
        return llm_out

    if llm_out.kind == "new_plan":
        neg_c = extract_negative_constraints_detailed(bounded_text)
        block_wa, block_email, excluded = neg_c.block_whatsapp, neg_c.block_email, neg_c.excluded_recipients
        blocked_actions = neg_c.blocked_actions
        pos_bounded_text = _strip_negated_clauses(bounded_text)
        excluded_l = {e.lower() for e in excluded}
        det_types = {a.action_type for a in det_check.actions} if det_check.kind == "new_plan" else set()
        det_offset = extract_reminder_offset_minutes(pos_bounded_text)
        allow_multi_comm = bool(re.search(r"\b(?:and|aur)\b|,", pos_bounded_text, re.IGNORECASE)) and (
            sum(1 for a in det_check.actions if a.action_type in {"whatsapp_prepare", "email_draft"}) > 1
        )

        filtered: list[ProposedActionSpec] = []
        seen_guard_keys: set[tuple[str, str]] = set()
        seen_single_comm_channels: set[str] = set()
        for act in llm_out.actions:
            if act.action_type in blocked_actions:
                continue
            if block_wa and act.action_type == "whatsapp_prepare":
                continue
            if block_email and act.action_type == "email_draft":
                continue
            if not _has_grounded_action_evidence(pos_bounded_text, act, det_types):
                continue
            if act.action_type in {"whatsapp_prepare", "email_draft"} and excluded_l:
                rec = str(act.params.get("recipient_query", "")).lower()
                if any(ex in rec for ex in excluded_l):
                    continue
            if act.action_type == "reminder_create" and det_offset is None and act.params.get("source_action_ref"):
                # Strip ungrounded LLM-invented offset
                act.params["offset_minutes"] = None
                act.params.pop("remind_at_utc", None)
            if not allow_multi_comm and act.action_type in {"whatsapp_prepare", "email_draft"}:
                if act.action_type in seen_single_comm_channels:
                    continue
                seen_single_comm_channels.add(act.action_type)
            # Prevent degenerate duplicate actions (e.g. 4x repeated whatsapp_prepare/reminder_create)
            gkey = (
                act.action_type,
                str(act.params.get("recipient_query") or act.params.get("task_title_query") or act.params.get("title") or "").strip().lower(),
            )
            if act.action_type in {"whatsapp_prepare", "email_draft", "reminder_create", "calendar_export_ics"} and gkey in seen_guard_keys:
                continue
            seen_guard_keys.add(gkey)
            filtered.append(act)

        _, payload_body = _split_message_payload_clause(pos_bounded_text)
        if payload_body is not None and det_check.kind == "new_plan":
            if det_types <= {"whatsapp_prepare", "email_draft"}:
                filtered = [a for a in filtered if a.action_type in det_types]

        if not filtered:
            return det_check

        # Deduplicate spurious multiple calendar_create_event proposals
        llm_cal = [a for a in filtered if a.action_type == "calendar_create_event"]
        det_cal_count = sum(1 for a in det_check.actions if a.action_type == "calendar_create_event")
        if len(llm_cal) > max(det_cal_count, 1):
            has_past_clause = bool(
                re.search(
                    r"\b(yesterday|visited|went\s+to|last\s+(?:week|night|month)|already\s+(?:saw|met|visited)|kal\s+(?:gaya|gayi))\b",
                    pos_bounded_text,
                    re.IGNORECASE,
                )
            )
            if has_past_clause and det_cal_count <= 1:
                return det_check
            unique_slots = {a.params.get("start_at_utc") for a in llm_cal}
            if len(unique_slots) <= 1:
                seen_cal = False
                deduped: list[ProposedActionSpec] = []
                for a in filtered:
                    if a.action_type == "calendar_create_event":
                        if seen_cal:
                            continue
                        seen_cal = True
                    deduped.append(a)
                filtered = deduped

        # Candidate arbitration (never blindly merge conflicting/corrupted LLM proposals into strong deterministic plans)
        det_counts = Counter(a.action_type for a in det_check.actions)
        llm_counts = Counter(a.action_type for a in filtered)
        det_complete = _is_deterministic_complete_and_evidenced(bounded_text, det_check)

        if det_counts == llm_counts:
            if det_complete:
                # Deterministic parsing already extracted complete actions, dependencies, and recipients;
                # LLM agreed on action types, so preserve deterministic fields with local_llm attribution.
                return det_check.model_copy(update={"interpretation_mode": llm_out.interpretation_mode})
            det_by_type_list: dict[str, list[ProposedActionSpec]] = {}
            for da in det_check.actions:
                det_by_type_list.setdefault(da.action_type, []).append(da)
            pronoun_recs = {"", "unknown", "him", "her", "them", "usko", "unko", "use"}
            for act in filtered:
                matches = det_by_type_list.get(act.action_type) or []
                det_match = matches.pop(0) if matches else None
                if det_match is None:
                    continue
                if det_match.depends_on_refs and not act.depends_on_refs:
                    act.depends_on_refs = list(det_match.depends_on_refs)
                if det_match.data_dependency_refs and not act.data_dependency_refs:
                    act.data_dependency_refs = list(det_match.data_dependency_refs)
                for flag_key in (
                    "time_ambiguous",
                    "date_missing",
                    "hour_hint",
                    "minute_hint",
                    "date_hint",
                    "time_hint",
                    "ambiguity_note",
                    "uncertainty_prompt",
                    "conflict_options",
                    "source_action_ref",
                    "message_template",
                    "body_template",
                ):
                    if flag_key in det_match.params and det_match.params[flag_key] is not None:
                        if flag_key in {"time_ambiguous", "date_missing", "uncertainty_prompt", "conflict_options", "ambiguity_note"}:
                            act.params[flag_key] = det_match.params[flag_key]
                        elif act.params.get(flag_key) is None:
                            act.params[flag_key] = det_match.params[flag_key]
                if act.action_type in {"whatsapp_prepare", "email_draft"}:
                    llm_rec = str(act.params.get("recipient_query") or "").strip().lower()
                    det_rec = str(det_match.params.get("recipient_query") or "").strip()
                    if det_rec and det_rec.lower() not in pronoun_recs:
                        if llm_rec in pronoun_recs or det_rec.lower() in bounded_text.lower():
                            act.params["recipient_query"] = det_rec
                    elif det_rec.lower() in pronoun_recs:
                        llm_tokens = [tok for tok in re.findall(r"[a-z0-9@.+]+", llm_rec) if len(tok) >= 2]
                        text_l = bounded_text.lower()
                        if not llm_tokens or not any(tok in text_l for tok in llm_tokens):
                            act.params["recipient_query"] = det_rec or "unknown"
                if act.action_type == "reminder_create":
                    if act.params.get("offset_minutes") is None and det_match.params.get("offset_minutes") is not None:
                        act.params["offset_minutes"] = det_match.params["offset_minutes"]
                        if det_match.params.get("remind_at_utc"):
                            act.params["remind_at_utc"] = det_match.params["remind_at_utc"]
        elif det_complete:
            # Deterministic parsing is complete & strongly evidenced: never let weaker/hallucinated LLM output drop or corrupt it.
            return det_check
        else:
            # Deterministic was incomplete: allow genuine LLM completion if it is a valid superset or fills missing entities;
            # preserve dangling-pronoun communication clarifications instead of masking them with intent_confirmation;
            # on material disagreement (neither is a superset of the other), clarify rather than blindly merging.
            is_superset = all(llm_counts[k] >= det_counts[k] for k in det_counts)
            if not is_superset:
                has_unresolved_comm_recipient = any(
                    a.action_type in {"whatsapp_prepare", "email_draft"}
                    and str(a.params.get("recipient_query") or "").strip().lower()
                    in {"", "unknown", "him", "her", "them", "usko", "unko", "use"}
                    for a in det_check.actions
                )
                if has_unresolved_comm_recipient:
                    return det_check
                if "uncertainty_prompt" not in det_check.actions[0].params:
                    det_labels = ", ".join(sorted(det_types))
                    llm_labels = ", ".join(sorted(llm_counts.keys()))
                    det_check.actions[0].params["uncertainty_prompt"] = {
                        "field_name": "intent_confirmation",
                        "question": f"I noticed two possible interpretations ({det_labels} vs {llm_labels}). Please confirm whether to proceed with {det_labels}.",
                        "options": [
                            {"value": "proceed", "label": f"Proceed with {det_labels}"},
                            {"value": "cancel", "label": "Cancel and rephrase"},
                        ],
                        "allowed_format": "choice",
                    }
                return det_check
            pronoun_recs = {"", "unknown", "him", "her", "them", "usko", "unko", "use"}
            text_l = bounded_text.lower()
            has_det_unresolved = any(
                da.action_type in {"whatsapp_prepare", "email_draft"}
                and str(da.params.get("recipient_query") or "").strip().lower() in pronoun_recs
                for da in det_check.actions
            )
            if has_det_unresolved:
                for act in filtered:
                    if act.action_type in {"whatsapp_prepare", "email_draft"}:
                        llm_rec = str(act.params.get("recipient_query") or "").strip().lower()
                        llm_tokens = [tok for tok in re.findall(r"[a-z0-9@.+]+", llm_rec) if len(tok) >= 2]
                        if not llm_tokens or not any(tok in text_l for tok in llm_tokens):
                            act.params["recipient_query"] = "unknown"

        # Guarantee referential integrity across all retained action refs after arbitration
        valid_ids = {a.ref_id for a in filtered}
        cal_ref_final = next((a.ref_id for a in filtered if a.action_type == "calendar_create_event"), None)
        for act in filtered:
            act.depends_on_refs = [r for r in act.depends_on_refs if r in valid_ids and r != act.ref_id]
            act.data_dependency_refs = [r for r in act.data_dependency_refs if r in valid_ids and r != act.ref_id]
            src = act.params.get("source_action_ref")
            if src is not None and src not in valid_ids:
                if cal_ref_final and act.action_type in {"reminder_create", "calendar_export_ics", "whatsapp_prepare", "email_draft"}:
                    act.params["source_action_ref"] = cal_ref_final
                    if cal_ref_final not in act.data_dependency_refs:
                        act.data_dependency_refs.append(cal_ref_final)
                    if act.action_type in {"reminder_create", "calendar_export_ics"} and cal_ref_final not in act.depends_on_refs:
                        act.depends_on_refs.append(cal_ref_final)
                else:
                    act.params["source_action_ref"] = None

        llm_out.actions = filtered
        if excluded:
            merged_ex = list(dict.fromkeys([*llm_out.excluded_recipients, *excluded]))
            llm_out.excluded_recipients = merged_ex[:10]

    return llm_out


class IntelligenceService:
    """Coordinates local LLM inference and deterministic fallback through one schema contract."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if self.settings.llm_provider == "disabled":
            self.provider: LLMProvider = DisabledLLMProvider(self.settings)
        else:
            self.provider = LlamaServerProvider(self.settings)

    def get_status(self) -> ModelStatusResponse:
        return self.provider.get_status()

    def close(self) -> None:
        close_fn = getattr(self.provider, "close", None)
        if callable(close_fn):
            close_fn()

    def route(
        self,
        text: str,
        *,
        has_active_plan: bool = False,
        active_plan_id: str | None = None,
        active_plan_summary: dict | None = None,
        explicit_confirmation_context: bool = False,
        reference_now_utc: datetime | None = None,
        tz_name: str = "Asia/Kolkata",
    ):
        from app.intelligence.router_service import route_utterance

        return route_utterance(
            text=text,
            has_active_plan=has_active_plan,
            active_plan_id=active_plan_id,
            active_plan_summary=active_plan_summary,
            explicit_confirmation_context=explicit_confirmation_context,
            reference_now_utc=reference_now_utc,
            tz_name=tz_name,
        )

    def interpret(
        self,
        text: str,
        reference_now_utc: datetime,
        tz_name: str,
        known_contact_names: list[str],
        active_plan_summary: dict | None = None,
    ) -> IntelligenceOutput:
        bounded_text = text[: self.settings.max_command_chars]

        # Fast Path 1: Safety / unsupported / non-actionable chat patterns
        if _UNSUPPORTED_PATTERNS.search(bounded_text) or _NON_ACTIONABLE_CHAT_PATTERNS.search(bounded_text):
            return parse_command_deterministic(
                text=bounded_text,
                reference_now_utc=reference_now_utc,
                tz_name=tz_name,
                known_contacts=known_contact_names,
                active_plan_summary=active_plan_summary,
            )

        # Fast Path 2: Contextual follow-up corrections
        det_corr = _try_parse_correction(bounded_text, active_plan_summary, known_contact_names, tz_name=tz_name)
        if det_corr is not None:
            return det_corr

        det_check = parse_command_deterministic(
            text=bounded_text,
            reference_now_utc=reference_now_utc,
            tz_name=tz_name,
            known_contacts=known_contact_names,
            active_plan_summary=active_plan_summary,
        )

        # Fast Path 3: Conflicting / uncertain intentions or Stage B record edits stay deterministic
        if det_check.kind == "new_plan" and any(
            "conflict_options" in a.params
            or "uncertainty_prompt" in a.params
            or a.action_type in {"task_reopen", "task_rename", "calendar_reschedule", "reminder_reschedule", "reminder_cancel"}
            for a in det_check.actions
        ):
            return det_check

        # Fast Path 4: Reliably structured high-confidence commands bypass LLM inference overhead
        if self.settings.enable_deterministic_fast_path and is_high_confidence_fast_path(bounded_text, det_check):
            return det_check

        status = self.provider.get_status()
        if status.state == "ready":
            prompt_payload = {
                "instruction": bounded_text,
                "reference_now_utc": reference_now_utc.isoformat(),
                "timezone": tz_name,
                "known_contact_names": known_contact_names[:30],
                "active_plan": active_plan_summary,
            }
            llm_out = self.provider.infer_structured(prompt_payload)
            if llm_out is not None:
                return _apply_post_llm_safety_guards(bounded_text, llm_out, det_check)

        return det_check


_intelligence_service: IntelligenceService | None = None


def get_intelligence_service() -> IntelligenceService:
    global _intelligence_service
    if _intelligence_service is None:
        _intelligence_service = IntelligenceService()
    return _intelligence_service
