// Authoritative backend schemas: backend/app/schemas/api.py, actions.py, errors.py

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

export interface ConnectorCapability {
  available: boolean;
  mode: string;
  detail: string;
  supported_actions: string[];
}

export interface HealthResponse {
  status: string;
  app: string;
  version: string;
}

export interface ReadyResponse {
  status: string;
  database: string;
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
  supported_action_types: ActionType[];
  connectors: Record<string, ConnectorCapability>;
}

// --- Speech ---

export type TranscriptionStatus =
  | "transcription_successful"
  | "no_speech_detected"
  | "model_loading"
  | "model_unavailable"
  | "transcription_failed";

export interface TranscriptionResponse {
  status: TranscriptionStatus;
  text: string;
  language: string | null;
  duration_seconds: number | null;
  requires_review: boolean;
  message: string;
}

// --- Actions, Plans, Clarifications ---

export type ActionType =
  | "calendar_create_event"
  | "calendar_export_ics"
  | "task_create"
  | "task_complete"
  | "reminder_create"
  | "whatsapp_prepare"
  | "email_draft";

export type ActionStatus =
  | "draft"
  | "needs_clarification"
  | "awaiting_approval"
  | "approved"
  | "ready"
  | "executing"
  | "completed"
  | "awaiting_user_action"
  | "failed"
  | "unknown_outcome"
  | "cancelled"
  | "blocked";

export type PlanStatus =
  | "draft"
  | "needs_clarification"
  | "awaiting_approval"
  | "ready"
  | "executing"
  | "completed"
  | "partially_completed"
  | "awaiting_user_action"
  | "failed"
  | "cancelled";

export type RiskLevel = "low" | "medium" | "high" | (string & {});

export type InputSource = "voice_stt" | "wispr_flow" | "manual_text";

export type InterpretationMode = "local_llm" | "deterministic_fallback" | (string & {});

export interface CalendarCreateParams {
  action_type?: "calendar_create_event";
  title: string;
  start_at_utc?: string | null;
  end_at_utc?: string | null;
  duration_minutes?: number;
  timezone?: string;
  location?: string | null;
  description?: string | null;
  date_missing?: boolean;
  time_ambiguous?: boolean;
  ambiguity_note?: string | null;
}

export interface CalendarExportParams {
  action_type?: "calendar_export_ics";
  event_id?: string | null;
  source_action_ref?: string | null;
  title?: string | null;
}

export interface TaskCreateParams {
  action_type?: "task_create";
  title: string;
  description?: string | null;
  due_at_utc?: string | null;
  timezone?: string;
}

export interface TaskCompleteParams {
  action_type?: "task_complete";
  task_id?: string | null;
  task_title_query?: string | null;
}

export interface ReminderCreateParams {
  action_type?: "reminder_create";
  title: string;
  remind_at_utc?: string | null;
  offset_minutes?: number | null;
  source_action_ref?: string | null;
  linked_event_id?: string | null;
  linked_task_id?: string | null;
  timezone?: string;
  time_ambiguous?: boolean;
}

export interface WhatsAppPrepareParams {
  action_type?: "whatsapp_prepare";
  recipient_query: string;
  contact_id?: string | null;
  recipient_name?: string | null;
  phone_e164?: string | null;
  message: string;
  source_action_ref?: string | null;
  message_template?: string | null;
}

export interface EmailDraftParams {
  action_type?: "email_draft";
  recipient_query: string;
  contact_id?: string | null;
  recipient_name?: string | null;
  recipient_email?: string | null;
  subject: string;
  body: string;
  source_action_ref?: string | null;
  body_template?: string | null;
}

export type ActionParams =
  | CalendarCreateParams
  | CalendarExportParams
  | TaskCreateParams
  | TaskCompleteParams
  | ReminderCreateParams
  | WhatsAppPrepareParams
  | EmailDraftParams;

export interface CalendarCreateResultPayload {
  event_id?: string;
  ics_uid?: string;
  start_at_utc?: string;
  end_at_utc?: string;
  timezone?: string;
  storage?: string;
  ics_export_url?: string;
}

export interface CalendarExportResultPayload {
  event_id?: string;
  ics_filename?: string;
  ics_content?: string;
  ics_download_url?: string;
  classification?: string;
}

export interface WhatsAppPrepareResultPayload {
  draft_id?: string;
  channel?: "whatsapp";
  recipient_name?: string;
  recipient_phone?: string;
  message?: string;
  whatsapp_url?: string | null;
  classification?: string;
}

export interface EmailDraftResultPayload {
  draft_id?: string;
  channel?: "email";
  recipient_name?: string;
  recipient_email?: string;
  subject?: string;
  body?: string;
  mailto_url?: string | null;
  copy_required?: boolean;
  classification?: string;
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

interface ActionItemBase {
  id: string;
  plan_id: string;
  plan_version: number;
  execution_order: number;
  params_hash: string;
  depends_on: string[];
  data_dependencies: string[];
  required_capability: string;
  required_permission: string;
  requires_confirmation: boolean;
  risk_level: RiskLevel;
  status: ActionStatus;
  status_label: string;
  idempotency_key: string;
  execution_attempts: number;
  external_ref: string | null;
  human_title: string;
  human_description: string;
  result_summary: string | null;
  error_code: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface CalendarCreateActionItem extends ActionItemBase {
  action_type: "calendar_create_event";
  params: CalendarCreateParams;
  result_payload: CalendarCreateResultPayload | null;
}

export interface CalendarExportActionItem extends ActionItemBase {
  action_type: "calendar_export_ics";
  params: CalendarExportParams;
  result_payload: CalendarExportResultPayload | null;
}

export interface TaskCreateActionItem extends ActionItemBase {
  action_type: "task_create";
  params: TaskCreateParams;
  result_payload: Record<string, unknown> | null;
}

export interface TaskCompleteActionItem extends ActionItemBase {
  action_type: "task_complete";
  params: TaskCompleteParams;
  result_payload: Record<string, unknown> | null;
}

export interface ReminderCreateActionItem extends ActionItemBase {
  action_type: "reminder_create";
  params: ReminderCreateParams;
  result_payload: Record<string, unknown> | null;
}

export interface WhatsAppPrepareActionItem extends ActionItemBase {
  action_type: "whatsapp_prepare";
  params: WhatsAppPrepareParams;
  result_payload: WhatsAppPrepareResultPayload | null;
}

export interface EmailDraftActionItem extends ActionItemBase {
  action_type: "email_draft";
  params: EmailDraftParams;
  result_payload: EmailDraftResultPayload | null;
}

export type ActionItem =
  | CalendarCreateActionItem
  | CalendarExportActionItem
  | TaskCreateActionItem
  | TaskCompleteActionItem
  | ReminderCreateActionItem
  | WhatsAppPrepareActionItem
  | EmailDraftActionItem;

export interface Plan {
  id: string;
  session_id: string;
  current_version: number;
  status: PlanStatus;
  status_label: string;
  source_transcript: string;
  interpretation_mode: InterpretationMode;
  summary: string;
  timezone: string;
  actions: ActionItem[];
  pending_clarifications: ClarificationItem[];
  spoken_summary: string;
  created_at: string;
  updated_at: string;
}

export type InterpretOutcome =
  | "plan_created"
  | "plan_updated"
  | "clarification_needed"
  | "approval_recorded"
  | "plan_cancelled"
  | "unsupported";

export interface InterpretRequest {
  text: string;
  session_id?: string | null;
  timezone?: string | null;
  input_source?: InputSource;
  force_new_plan?: boolean;
}

export interface InterpretResponse {
  outcome: InterpretOutcome;
  message: string;
  spoken_feedback: string;
  plan: Plan | null;
}

export interface ClarificationResolveRequest {
  plan_version: number;
  selected_option_value?: string | null;
  free_text_value?: string | null;
  cancel_clarification?: boolean;
}

export interface ActionPatchRequest {
  plan_version: number;
  params: Record<string, unknown>;
}

export interface PlanApprovalRequest {
  plan_version: number;
  action_ids?: string[] | null;
  decision?: "approved" | "rejected";
  approved_via?: "ui" | "voice_in_context";
}

export interface PlanExecuteRequest {
  plan_version: number;
  action_ids?: string[] | null;
}

export interface ActionRetryRequest {
  plan_version: number;
}

// --- Contacts & Local Domain Resources ---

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

export interface ContactCreateRequest {
  name: string;
  phone?: string | null;
  email?: string | null;
  relationship_label?: string | null;
  aliases?: string[];
  is_demo?: boolean;
}

export interface ContactUpdateRequest {
  name?: string | null;
  phone?: string | null;
  email?: string | null;
  relationship_label?: string | null;
  aliases?: string[] | null;
}

export interface CalendarEvent {
  id: string;
  action_id: string | null;
  title: string;
  start_at_utc: string;
  end_at_utc: string;
  timezone: string;
  location: string | null;
  description: string | null;
  ics_uid: string;
  created_at: string;
}

export interface TaskItem {
  id: string;
  action_id: string | null;
  plan_id: string | null;
  title: string;
  description: string | null;
  due_at_utc: string | null;
  timezone: string;
  status: "pending" | "completed" | (string & {});
  completed_at: string | null;
  created_at: string;
}

export interface TaskUpdateRequest {
  status?: "pending" | "completed" | null;
  title?: string | null;
  description?: string | null;
}

export interface ReminderItem {
  id: string;
  action_id: string | null;
  plan_id: string | null;
  linked_event_id: string | null;
  linked_task_id: string | null;
  title: string;
  remind_at_utc: string;
  timezone: string;
  offset_minutes: number | null;
  status: "scheduled" | "delivered" | (string & {});
  delivered_at: string | null;
  created_at: string;
}

export interface CommunicationDraft {
  id: string;
  action_id: string | null;
  channel: "whatsapp" | "email" | (string & {});
  contact_id: string | null;
  recipient_name: string;
  recipient_address: string;
  subject: string | null;
  body: string;
  action_url: string | null;
  status: string;
  created_at: string;
}

export interface HistoryClearResponse {
  deleted_plans: number;
  notice: string;
}

export type PreferredLanguage = "auto" | "en" | "hi" | "hinglish";
export type TextScale = "normal" | "large" | "xl";

export interface Preferences {
  timezone: string;
  preferred_language: PreferredLanguage | (string & {});
  tts_enabled: boolean;
  text_scale: TextScale | (string & {});
  reduced_motion: boolean;
  demo_mode_enabled: boolean;
}

export interface PreferencesUpdateRequest {
  timezone?: string | null;
  preferred_language?: PreferredLanguage | null;
  tts_enabled?: boolean | null;
  text_scale?: TextScale | null;
  reduced_motion?: boolean | null;
  demo_mode_enabled?: boolean | null;
}

// --- Structured Error Envelope ---

export interface BackendErrorDetail {
  code: string;
  message: string;
  details: Record<string, unknown>;
  recoverable: boolean;
  recovery_hint?: string | null;
}

export interface ErrorEnvelope {
  error: BackendErrorDetail;
}
