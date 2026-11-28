from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, timedelta
from typing import Protocol

import httpx

from app.core.config import Settings, get_settings
from app.core.security import is_safe_local_or_https_url
from app.intelligence.fallback_parser import (
    _NON_ACTIONABLE_CHAT_PATTERNS,
    _UNSUPPORTED_PATTERNS,
    _extract_negative_constraints,
    _split_message_payload_clause,
    _try_parse_correction,
    is_high_confidence_fast_path,
    parse_command_deterministic,
)
from app.planning.datetime_resolver import resolve_datetime
from app.schemas.actions import validate_action_params
from app.schemas.api import ModelStatusResponse
from app.schemas.intelligence import IntelligenceOutput, ProposedActionSpec

logger = logging.getLogger(__name__)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

_FULL_JSON_SCHEMA = IntelligenceOutput.model_json_schema()


def _build_new_plan_schema() -> dict:
    """Slim JSON schema for new-plan inference (omits correction sub-schema to speed grammar compilation)."""
    schema = json.loads(json.dumps(_FULL_JSON_SCHEMA))
    props = schema.get("properties", {})
    if "corrections" in props:
        props["corrections"] = {"type": "array", "maxItems": 0}
    defs = schema.get("$defs", {})
    defs.pop("ProposedCorrection", None)
    return schema


_NEW_PLAN_JSON_SCHEMA = _build_new_plan_schema()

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
6. Keep "summary", "human_title", "human_description" short."""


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
        user_msg = json.dumps(prompt_payload, ensure_ascii=False)
        active_schema = _FULL_JSON_SCHEMA if prompt_payload.get("active_plan") else _NEW_PLAN_JSON_SCHEMA
        body = {
            "model": self.settings.llm_model_name,
            "temperature": 0.1,
            "top_k": 50,
            "repeat_penalty": 1.1,
            "max_tokens": self.settings.llm_max_tokens,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "IntelligenceOutput", "schema": active_schema},
            },
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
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
            parsed_dict["interpretation_mode"] = "local_llm"
            if parsed_dict.get("kind") == "unsupported":
                parsed_dict["actions"] = []
                parsed_dict["corrections"] = []
            out = IntelligenceOutput.model_validate(parsed_dict)
            enriched = _enrich_dates_deterministically(out, prompt_payload)
            if enriched.kind == "new_plan":
                hint_keys = {
                    "hour_hint",
                    "minute_hint",
                    "date_hint",
                    "time_hint",
                    "conflict_options",
                    "uncertainty_prompt",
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

    cal_ref_id: str | None = None
    for act in out.actions:
        if act.action_type == "calendar_create_event":
            cal_ref_id = act.ref_id
            dur = int(act.params.get("duration_minutes") or 60)
            act.params["timezone"] = tz_name
            act.params["duration_minutes"] = dur
            if dt_res.start_at_utc is not None:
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
                offset = abs(int(offset))
                act.params["offset_minutes"] = offset
            if cal_ref_id and offset is not None:
                act.params["source_action_ref"] = act.params.get("source_action_ref") or cal_ref_id
                if cal_ref_id not in act.depends_on_refs:
                    act.depends_on_refs.append(cal_ref_id)
                if cal_ref_id not in act.data_dependency_refs:
                    act.data_dependency_refs.append(cal_ref_id)
                if dt_res.start_at_utc is not None:
                    act.params["remind_at_utc"] = (dt_res.start_at_utc - timedelta(minutes=offset)).isoformat()
                else:
                    act.params.pop("remind_at_utc", None)
                act.params["time_ambiguous"] = dt_res.time_ambiguous or dt_res.kal_ambiguous
            elif not cal_ref_id:
                if dt_res.start_at_utc is not None:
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
        elif act.action_type in ("calendar_export_ics", "whatsapp_prepare", "email_draft") and cal_ref_id:
            if act.params.get("source_action_ref") == cal_ref_id:
                if act.action_type == "calendar_export_ics" and cal_ref_id not in act.depends_on_refs:
                    act.depends_on_refs.append(cal_ref_id)
                if cal_ref_id not in act.data_dependency_refs:
                    act.data_dependency_refs.append(cal_ref_id)
    return out


def _apply_post_llm_safety_guards(bounded_text: str, llm_out: IntelligenceOutput, det_check: IntelligenceOutput) -> IntelligenceOutput:
    """Enforce deterministic negative constraints, message-body boundaries, and hallucination checks on raw LLM output."""
    if llm_out.kind == "unsupported":
        if det_check.kind != "unsupported":
            return det_check
        llm_out.actions = []
        llm_out.corrections = []
        return llm_out

    if llm_out.kind == "new_plan":
        # Guard 1: Prevent casual chitchat/unsupported queries from turning into hallucinated tasks/events
        if det_check.kind == "unsupported":
            return det_check

        # Guard 2: Strip any action explicitly forbidden by negative constraints (or unrequested .ics export)
        block_wa, block_email, excluded = _extract_negative_constraints(bounded_text)
        excluded_l = {e.lower() for e in excluded}
        det_types = {a.action_type for a in det_check.actions} if det_check.kind == "new_plan" else set()
        filtered: list[ProposedActionSpec] = []
        for act in llm_out.actions:
            if block_wa and act.action_type == "whatsapp_prepare":
                continue
            if block_email and act.action_type == "email_draft":
                continue
            if act.action_type == "calendar_export_ics" and "calendar_export_ics" not in det_types:
                continue
            if act.action_type == "reminder_create" and "reminder_create" not in det_types:
                continue
            if act.action_type == "calendar_create_event" and det_types and det_types <= {"reminder_create", "task_create", "task_complete"}:
                continue
            if act.action_type in {"whatsapp_prepare", "email_draft"} and excluded_l:
                rec = str(act.params.get("recipient_query", "")).lower()
                if any(ex in rec for ex in excluded_l):
                    continue
            filtered.append(act)

        # Guard 3: Distinguish message body from executable instructions ("...ki kal 10 baje clinic jana hai")
        _, payload_body = _split_message_payload_clause(bounded_text)
        if payload_body is not None and det_check.kind == "new_plan":
            det_types = {a.action_type for a in det_check.actions}
            if det_types <= {"whatsapp_prepare", "email_draft"}:
                filtered = [a for a in filtered if a.action_type in det_types]

        if not filtered:
            return det_check

        llm_out.actions = filtered
        if excluded:
            merged_ex = list(dict.fromkeys([*llm_out.excluded_recipients, *excluded]))
            llm_out.excluded_recipients = merged_ex[:10]

        # Guard 4: Reconcile omitted sub-intents (e.g. dropped reminder or implicit calendar event)
        if det_check.kind == "new_plan":
            llm_types = {a.action_type for a in llm_out.actions}
            det_types = {a.action_type for a in det_check.actions}
            if det_types - llm_types:
                return det_check
            # Guard 4b: Prevent LLM from emitting redundant duplicate calendar_create_event actions
            # (e.g., past-tense background clause or splitting a negative constraint alongside one event).
            llm_cal = [a for a in llm_out.actions if a.action_type == "calendar_create_event"]
            det_cal_count = sum(1 for a in det_check.actions if a.action_type == "calendar_create_event")
            if len(llm_cal) > det_cal_count and det_cal_count == 1:
                unique_slots = {a.params.get("start_at_utc") for a in llm_cal}
                has_past_clause = bool(
                    re.search(
                        r"\b(yesterday|visited|went\s+to|last\s+(?:week|night|month)|already\s+(?:saw|met|visited)|kal\s+(?:gaya|gayi))\b",
                        bounded_text,
                        re.IGNORECASE,
                    )
                )
                if has_past_clause or len(unique_slots) <= 1:
                    if has_past_clause:
                        return det_check
                    seen_cal = False
                    deduped: list[ProposedActionSpec] = []
                    for act in llm_out.actions:
                        if act.action_type == "calendar_create_event":
                            if seen_cal:
                                continue
                            seen_cal = True
                        deduped.append(act)
                    llm_out.actions = deduped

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
        det_corr = _try_parse_correction(bounded_text, active_plan_summary, known_contact_names)
        if det_corr is not None:
            return det_corr

        det_check = parse_command_deterministic(
            text=bounded_text,
            reference_now_utc=reference_now_utc,
            tz_name=tz_name,
            known_contacts=known_contact_names,
            active_plan_summary=active_plan_summary,
        )

        # Fast Path 3: Conflicting / uncertain intentions must always trigger clarification immediately
        if det_check.kind == "new_plan" and any(
            "conflict_options" in a.params or "uncertainty_prompt" in a.params for a in det_check.actions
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
