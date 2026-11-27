export type ModelReadinessState =
  | "not_installed"
  | "downloading"
  | "initializing"
  | "ready"
  | "failed"
  | "disabled";

export interface ModelStatus {
  name: string;
  state: ModelReadinessState;
  provider: string;
  detail: string;
}

export interface Capabilities {
  app_name: string;
  version: string;
  mode: "standalone" | "connected";
  default_timezone: string;
  stt: ModelStatus;
  llm: ModelStatus;
  deterministic_fallback_available: boolean;
  wispr_flow_input_supported: boolean;
  supported_action_types: string[];
  connectors: Record<string, { available: boolean; mode: string; detail: string; supported_actions: string[] }>;
}

export interface ClarificationOption {
  value: string;
  label: string;
  description?: string | null;
}

export interface ClarificationItem {
  id: string;
  plan_id: string;
  plan_version: number;
  action_id: string | null;
  field_name: string;
  question: string;
  options: ClarificationOption[];
  allowed_format: string;
  status: string;
}

export interface ActionItem {
  id: string;
  plan_id: string;
  plan_version: number;
  action_type:
    | "calendar_create_event"
    | "calendar_export_ics"
    | "task_create"
    | "task_complete"
    | "reminder_create"
    | "whatsapp_prepare"
    | "email_draft";
  execution_order: number;
  params: Record<string, unknown>;
  params_hash: string;
  depends_on: string[];
  data_dependencies: string[];
  required_capability: string;
  required_permission: string;
  requires_confirmation: boolean;
  risk_level: string;
  status: string;
  status_label: string;
  idempotency_key: string;
  execution_attempts: number;
  external_ref: string | null;
  human_title: string;
  human_description: string;
  result_summary: string | null;
  result_payload: Record<string, unknown> | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface Plan {
  id: string;
  session_id: string;
  current_version: number;
  status: string;
  status_label: string;
  source_transcript: string;
  interpretation_mode: "local_llm" | "deterministic_fallback";
  summary: string;
  timezone: string;
  actions: ActionItem[];
  pending_clarifications: ClarificationItem[];
  spoken_summary: string;
  created_at: string;
  updated_at: string;
}

export interface InterpretResponse {
  outcome:
    | "plan_created"
    | "plan_updated"
    | "clarification_needed"
    | "approval_recorded"
    | "plan_cancelled"
    | "unsupported";
  message: string;
  spoken_feedback: string;
  plan: Plan | null;
}

export interface Contact {
  id: string;
  name: string;
  phone_e164: string | null;
  email: string | null;
  relationship_label: string | null;
  aliases: string[];
  is_demo: boolean;
  created_at: string;
  updated_at: string;
}
