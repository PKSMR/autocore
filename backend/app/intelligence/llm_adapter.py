from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta
from typing import Protocol

import httpx

from app.core.config import Settings, get_settings
from app.core.security import is_safe_local_or_https_url
from app.intelligence.fallback_parser import (
    _UNSUPPORTED_PATTERNS,
    _try_parse_correction,
    parse_command_deterministic,
)
from app.planning.datetime_resolver import resolve_datetime
from app.schemas.api import ModelStatusResponse
from app.schemas.intelligence import IntelligenceOutput

logger = logging.getLogger(__name__)

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)

_LLM_JSON_SCHEMA = IntelligenceOutput.model_json_schema()

_SYSTEM_PROMPT = """You are AutoCore JSON intent parser for English, Hindi, and Hinglish.
Output ONE concise, valid JSON object matching the schema (no markdown, no explanation, no <think> tags).
Rules:
1. "kind": MUST be "new_plan", "correction", or "unsupported".
   - If "active_plan" is NOT null and the user modifies time/date/offset/recipient, removes an action, or says cancel -> set "kind": "correction" with items in "corrections" (and "actions": []).
   - Only set "kind": "unsupported" for requests outside the 7 allowed actions (weather, music, flights, food ordering, UPI/bank payments, shell/bash/python/SQL code).
   - "whatsapp_prepare" and "email_draft" ARE supported local draft actions.
2. "language_detected": MUST be "en", "hi", "hinglish", or "unknown".
3. Allowed action_type values in "actions":
   - "calendar_create_event": params {"title": str, "duration_minutes": 60, "timezone": "Asia/Kolkata"}
   - "calendar_export_ics": params {"source_action_ref": "a1"}; set depends_on_refs=["a1"], data_dependency_refs=["a1"]
   - "task_create": params {"title": str}
   - "task_complete": params {"task_title_query": str}
   - "reminder_create": params {"title": str, "offset_minutes": positive int or null, "source_action_ref": "a1" or null}; ("ek ghante pehle" -> 60, "30 min before" -> 30). If linked to calendar a1, set depends_on_refs=["a1"], data_dependency_refs=["a1"].
   - "whatsapp_prepare": params {"recipient_query": str, "message": str, "source_action_ref": "a1" or null}; if linked to a1, use "{event_time}" in message and set depends_on_refs=["a1"], data_dependency_refs=["a1"].
   - "email_draft": params {"recipient_query": str, "subject": str, "body": str, "source_action_ref": "a1" or null}; if linked to a1, set depends_on_refs=["a1"], data_dependency_refs=["a1"].
4. If the user says NOT to message someone (e.g., "Aman ko mat bhejna"), include them in "excluded_recipients" and omit their message action.
5. Keep "summary", "human_title", and "human_description" concise."""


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
    """HTTP adapter for isolated llama.cpp server (`llama-server`) with strict timeouts & schema validation."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._last_state: str = "not_installed"
        self._last_detail: str = "Checking local llama-server availability."

    def get_status(self) -> ModelStatusResponse:
        if not is_safe_local_or_https_url(self.settings.llm_base_url, allow_http_local=True):
            return ModelStatusResponse(
                name=self.settings.llm_model_name,
                state="failed",
                provider="llama_server",
                detail="Configured LLM base URL is rejected by SSRF policy.",
            )
        try:
            with httpx.Client(timeout=1.5) as client:
                r = client.get(f"{self.settings.llm_base_url.rstrip('/')}/health")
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
        body = {
            "model": self.settings.llm_model_name,
            "temperature": 0.1,
            "top_k": 50,
            "repeat_penalty": 1.1,
            "max_tokens": self.settings.llm_max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "IntelligenceOutput", "schema": _LLM_JSON_SCHEMA},
            },
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
        }
        try:
            with httpx.Client(timeout=self.settings.llm_timeout_seconds) as client:
                resp = client.post(url, json=body)
                if resp.status_code != 200:
                    return None
                data = resp.json()
                raw_text = data["choices"][0]["message"]["content"]
                cleaned = _THINK_RE.sub("", raw_text).strip()
                if cleaned.startswith("```"):
                    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.DOTALL).strip()
                parsed_dict = json.loads(cleaned)
                parsed_dict["interpretation_mode"] = "local_llm"
                out = IntelligenceOutput.model_validate(parsed_dict)
                return _enrich_dates_deterministically(out, prompt_payload)
        except Exception as exc:
            logger.info("Local LLM inference unavailable or invalid (%s); falling back cleanly.", type(exc).__name__)
            return None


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
        elif act.action_type == "reminder_create":
            act.params.pop("start_at_utc", None)
            act.params.pop("duration_minutes", None)
            act.params["timezone"] = tz_name
            offset = act.params.get("offset_minutes")
            if offset is not None:
                offset = abs(int(offset))
                act.params["offset_minutes"] = offset
            if cal_ref_id and offset is not None and dt_res.start_at_utc is not None:
                act.params["source_action_ref"] = act.params.get("source_action_ref") or cal_ref_id
                if cal_ref_id not in act.depends_on_refs:
                    act.depends_on_refs.append(cal_ref_id)
                if cal_ref_id not in act.data_dependency_refs:
                    act.data_dependency_refs.append(cal_ref_id)
                act.params["remind_at_utc"] = (dt_res.start_at_utc - timedelta(minutes=offset)).isoformat()
                act.params["time_ambiguous"] = dt_res.time_ambiguous or dt_res.kal_ambiguous
            elif not cal_ref_id and dt_res.start_at_utc is not None:
                act.params["remind_at_utc"] = dt_res.start_at_utc.isoformat()
                act.params["time_ambiguous"] = dt_res.time_ambiguous or dt_res.kal_ambiguous
        elif act.action_type in ("calendar_export_ics", "whatsapp_prepare", "email_draft") and cal_ref_id:
            if act.params.get("source_action_ref") == cal_ref_id:
                if cal_ref_id not in act.depends_on_refs:
                    act.depends_on_refs.append(cal_ref_id)
                if cal_ref_id not in act.data_dependency_refs:
                    act.data_dependency_refs.append(cal_ref_id)
    return out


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
        # Always bound input size and avoid leaking sensitive details (no phones/emails/secrets in LLM prompt)
        bounded_text = text[: self.settings.max_command_chars]

        # Deterministic safety & explicit correction pre-checks
        if _UNSUPPORTED_PATTERNS.search(bounded_text):
            return parse_command_deterministic(
                text=bounded_text,
                reference_now_utc=reference_now_utc,
                tz_name=tz_name,
                known_contacts=known_contact_names,
                active_plan_summary=active_plan_summary,
            )

        det_corr = _try_parse_correction(bounded_text, active_plan_summary, known_contact_names)
        if det_corr is not None:
            return det_corr

        # Try local LLM only when explicitly ready, otherwise use deterministic fallback immediately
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
                det_check = parse_command_deterministic(
                    text=bounded_text,
                    reference_now_utc=reference_now_utc,
                    tz_name=tz_name,
                    known_contacts=known_contact_names,
                    active_plan_summary=active_plan_summary,
                )
                if llm_out.kind == "unsupported" and det_check.kind != "unsupported":
                    return det_check
                if llm_out.kind == "new_plan" and det_check.kind == "new_plan":
                    llm_types = {a.action_type for a in llm_out.actions}
                    det_types = {a.action_type for a in det_check.actions}
                    if det_types - llm_types:
                        return det_check
                return llm_out

        return parse_command_deterministic(
            text=bounded_text,
            reference_now_utc=reference_now_utc,
            tz_name=tz_name,
            known_contacts=known_contact_names,
            active_plan_summary=active_plan_summary,
        )


_intelligence_service: IntelligenceService | None = None


def get_intelligence_service() -> IntelligenceService:
    global _intelligence_service
    if _intelligence_service is None:
        _intelligence_service = IntelligenceService()
    return _intelligence_service
