// Authoritative backend schemas: backend/app/schemas/api.py, actions.py, intelligence.py, errors.py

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

// --- Actions, Plans, Clarifications, Conflicts, Explanations ---

export type ActionType =
  | "calendar_create_event"
  | "calendar_export_ics"
  | "calendar_reschedule"
  | "task_create"
  | "task_complete"
  | "task_reopen"
  | "task_rename"
  | "reminder_create"
  | "reminder_reschedule"
  | "reminder_cancel"
  | "whatsapp_prepare"
  | "email_draft"
  | (string & {});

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

export interface CalendarRescheduleParams {
  action_type?: "calendar_reschedule";
  event_id?: string | null;
  event_title_query?: string | null;
  new_start_at_utc?: string | null;
  new_end_at_utc?: string | null;
  duration_minutes?: number | null;
  timezone?: string;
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

export interface TaskReopenParams {
  action_type?: "task_reopen";
  task_id?: string | null;
  task_title_query?: string | null;
}

export interface TaskRenameParams {
  action_type?: "task_rename";
  task_id?: string | null;
  task_title_query?: string | null;
  new_title: string;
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

export interface ReminderRescheduleParams {
  action_type?: "reminder_reschedule";
  reminder_id?: string | null;
  reminder_title_query?: string | null;
  new_remind_at_utc?: string | null;
  offset_minutes?: number | null;
  timezone?: string;
}

export interface ReminderCancelParams {
  action_type?: "reminder_cancel";
  reminder_id?: string | null;
  reminder_title_query?: string | null;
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
  | CalendarRescheduleParams
  | TaskCreateParams
  | TaskCompleteParams
  | TaskReopenParams
  | TaskRenameParams
  | ReminderCreateParams
  | ReminderRescheduleParams
  | ReminderCancelParams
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

export interface ActionExplanation {
  understood_summary?: string;
  understood_summary_en?: string;
  understood_summary_hi?: string;
  dependencies_summary?: string;
  dependencies_summary_en?: string;
  dependencies_summary_hi?: string;
  handoff_notice?: string;
  handoff_notice_en?: string;
  handoff_notice_hi?: string;
  reversible?: boolean;
  next_step?: string;
  next_step_en?: string;
  next_step_hi?: string;
  conflict_warning?: string | null;
  [key: string]: unknown;
}

export interface PlanExplanation extends ActionExplanation {
  conflict_warnings?: string[];
  actions?: Record<string, ActionExplanation>;
}

export interface CalendarConflictItem {
  event_id: string;
  title: string;
  start_at_utc: string;
  end_at_utc: string;
  timezone: string;
  status: string;
}

export interface PlanConflictItem {
  action_id: string;
  action_type: string;
  conflict_warning: string;
  conflicting_events: CalendarConflictItem[];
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
  conflicts?: Record<string, unknown>[];
  conflict_warning?: string | null;
  explanation?: ActionExplanation | null;
  metadata?: Record<string, unknown>;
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

export interface CalendarRescheduleActionItem extends ActionItemBase {
  action_type: "calendar_reschedule";
  params: CalendarRescheduleParams;
  result_payload: Record<string, unknown> | null;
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

export interface TaskReopenActionItem extends ActionItemBase {
  action_type: "task_reopen";
  params: TaskReopenParams;
  result_payload: Record<string, unknown> | null;
}

export interface TaskRenameActionItem extends ActionItemBase {
  action_type: "task_rename";
  params: TaskRenameParams;
  result_payload: Record<string, unknown> | null;
}

export interface ReminderCreateActionItem extends ActionItemBase {
  action_type: "reminder_create";
  params: ReminderCreateParams;
  result_payload: Record<string, unknown> | null;
}

export interface ReminderRescheduleActionItem extends ActionItemBase {
  action_type: "reminder_reschedule";
  params: ReminderRescheduleParams;
  result_payload: Record<string, unknown> | null;
}

export interface ReminderCancelActionItem extends ActionItemBase {
  action_type: "reminder_cancel";
  params: ReminderCancelParams;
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

export type RecordEditActionItem =
  | CalendarRescheduleActionItem
  | TaskReopenActionItem
  | TaskRenameActionItem
  | ReminderRescheduleActionItem
  | ReminderCancelActionItem;

export type ExtendedActionItem = ActionItem | RecordEditActionItem;

export type ActionResponseItem = ActionItem;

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
  conflicts?: PlanConflictItem[];
  explanation?: PlanExplanation | null;
  created_at: string;
  updated_at: string;
}

export type PlanResponse = Plan;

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
  pronunciation_hint?: string | null;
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
  pronunciation_hint?: string | null;
  allow_duplicate_aliases?: boolean;
  is_demo?: boolean;
}

export interface ContactUpdateRequest {
  name?: string | null;
  phone?: string | null;
  email?: string | null;
  relationship_label?: string | null;
  aliases?: string[] | null;
  pronunciation_hint?: string | null;
  allow_duplicate_aliases?: boolean;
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
  status?: string;
  created_at: string;
}

export interface CalendarConflictCheckRequest {
  start_at_utc: string;
  end_at_utc?: string | null;
  duration_minutes?: number | null;
  exclude_event_id?: string | null;
  timezone?: string;
}

export interface CalendarConflictCheckResponse {
  has_conflict: boolean;
  conflict_warning: string | null;
  conflicts: CalendarConflictItem[];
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
export type UiLanguageSetting = "en" | "hi" | "hinglish";
export type TextScale = "normal" | "large" | "xl";

export interface Preferences {
  timezone: string;
  preferred_language: PreferredLanguage | (string & {});
  tts_enabled: boolean;
  text_scale: TextScale | (string & {});
  reduced_motion: boolean;
  demo_mode_enabled: boolean;
  ui_language?: UiLanguageSetting | (string & {});
  input_language?: PreferredLanguage | (string & {});
  assisted_mode?: boolean;
  onboarding_completed?: boolean;
  default_reminder_offset_minutes?: number | null;
  default_event_duration_minutes?: number;
  briefing_on_startup?: boolean;
}

export type PreferencesResponse = Preferences;

export interface PreferencesUpdateRequest {
  timezone?: string | null;
  preferred_language?: PreferredLanguage | null;
  tts_enabled?: boolean | null;
  text_scale?: TextScale | null;
  reduced_motion?: boolean | null;
  demo_mode_enabled?: boolean | null;
  ui_language?: UiLanguageSetting | null;
  input_language?: PreferredLanguage | null;
  assisted_mode?: boolean | null;
  onboarding_completed?: boolean | null;
  default_reminder_offset_minutes?: number | null;
  default_event_duration_minutes?: number | null;
  briefing_on_startup?: boolean | null;
}

// --- Stage B Assistant Routing, Briefing, Templates, Undo, Portability ---

export type AssistantRouteType =
  | "navigate"
  | "voice_auth"
  | "retrieve"
  | "briefing"
  | "undo"
  | "record_edit"
  | "plan_or_correction";

export type NavigationTarget =
  | "home"
  | "history"
  | "contacts"
  | "calendar"
  | "tasks"
  | "reminders"
  | "settings";

export interface AssistantRouteRequest {
  text: string;
  session_id?: string | null;
  timezone?: string | null;
  input_source?: InputSource;
  force_new_plan?: boolean;
  active_plan_id?: string | null;
  active_plan_version?: number | null;
  explicit_confirmation_context?: boolean;
}

export interface AssistantNavigatePayload {
  target: NavigationTarget;
  matched_phrase?: string | null;
}

export interface AssistantVoiceAuthCandidate {
  action_id: string;
  action_type: string;
  title: string;
}

export interface AssistantVoiceAuthPayload {
  decision:
    | "approve_all"
    | "approve_action"
    | "reject_action"
    | "cancel_plan"
    | "execute_plan"
    | "defer_execute"
    | "read_again"
    | "rejected";
  plan_id?: string | null;
  target_action_type?: string | null;
  target_action_ids: string[];
  needs_disambiguation: boolean;
  clarification_question?: string | null;
  candidates: AssistantVoiceAuthCandidate[];
  rejected_reason?: string | null;
  approve_execute_separated: boolean;
}

export interface AssistantRetrievalItem {
  id: string;
  type: string;
  title?: string;
  summary?: string;
  status?: string;
  link?: string;
  ics_url?: string;
  [key: string]: unknown;
}

export interface AssistantRetrievalPayload {
  query_type: string;
  date_scope: string;
  items: AssistantRetrievalItem[];
  total_count: number;
  summary_en: string;
  summary_hi: string;
  [key: string]: unknown;
}

export type ConfirmationOperationType =
  | "approve_all"
  | "approve_action"
  | "reject_action"
  | "cancel_plan"
  | "execute_plan"
  | "undo";

export interface ConfirmationProposalResponse {
  id: string;
  operation_type: ConfirmationOperationType;
  decision: string;
  plan_id?: string | null;
  plan_version?: number | null;
  target_action_ids: string[];
  target_record_id?: string | null;
  cancel_linked_reminders: boolean;
  summary_en: string;
  summary_hi: string;
  status: "pending" | "consumed" | "cancelled" | "expired" | "invalidated" | (string & {});
  created_at_utc: string;
  expires_at_utc: string;
  consumed_at_utc?: string | null;
}

export interface ConfirmationConfirmRequest {
  action_ids?: string[] | null;
  cancel_linked_reminders?: boolean | null;
}

export interface ConfirmationActionResponse {
  proposal: ConfirmationProposalResponse;
  plan?: PlanResponse | null;
  undo_result?: UndoExecuteResponse | null;
  message: string;
}

export interface AssistantRouteResponse {
  route_type: AssistantRouteType;
  language_detected: string;
  is_read_only: boolean;
  requires_confirmation: boolean;
  message: string;
  spoken_feedback: string;
  rejection_reason?: string | null;
  navigate?: AssistantNavigatePayload | null;
  voice_auth?: AssistantVoiceAuthPayload | null;
  retrieval?: AssistantRetrievalPayload | null;
  briefing?: DailyBriefingResponse | null;
  undo?: Record<string, unknown> | null;
  undo_candidates: UndoEligibleTargetResponse[];
  record_edit?: Record<string, unknown> | null;
  interpret?: InterpretResponse | null;
  plan?: PlanResponse | null;
  confirmation_proposal?: ConfirmationProposalResponse | null;
}

export interface BriefingAppointmentItem {
  id: string;
  title: string;
  start_at_utc: string;
  end_at_utc: string;
  local_time: string;
  location?: string | null;
  status?: string;
  link?: string;
}

export interface BriefingTaskItem {
  id: string;
  title: string;
  due_at_utc: string;
  is_overdue: boolean;
  status: string;
  link?: string;
}

export interface BriefingReminderItem {
  id: string;
  title: string;
  remind_at_utc: string;
  local_time: string;
  is_overdue: boolean;
  status: string;
  link?: string;
}

export interface DailyBriefingResponse {
  date_local: string;
  timezone: string;
  language: string;
  appointments_today: BriefingAppointmentItem[];
  next_upcoming_event: BriefingAppointmentItem | null;
  due_tasks: BriefingTaskItem[];
  overdue_tasks: BriefingTaskItem[];
  reminders: BriefingReminderItem[];
  overdue_reminders: BriefingReminderItem[];
  counts: Record<string, number>;
  summary_en: string;
  summary_hi: string;
  summary: string;
}

export type TemplateRecurrenceRule = "none" | "daily" | "weekly";

export interface TemplateCreateRequest {
  name: string;
  command_text: string;
  description?: string | null;
  preferred_language?: PreferredLanguage;
  recurrence_rule?: TemplateRecurrenceRule;
  recurrence_interval?: number;
  recurrence_count?: number | null;
}

export interface TemplateUpdateRequest {
  name?: string | null;
  command_text?: string | null;
  description?: string | null;
  preferred_language?: PreferredLanguage | null;
  recurrence_rule?: TemplateRecurrenceRule | null;
  recurrence_interval?: number | null;
  recurrence_count?: number | null;
}

export interface TemplateInvokeRequest {
  session_id?: string | null;
  timezone?: string | null;
}

export interface TemplateResponse {
  id: string;
  name: string;
  description: string | null;
  command_text: string;
  preferred_language: string;
  recurrence_rule: string;
  recurrence_interval: number;
  recurrence_count: number | null;
  created_at: string;
  updated_at: string;
}

export interface TemplateInvokeResponse extends InterpretResponse {
  template_id: string;
}

export interface UndoEligibleTargetResponse {
  action_id: string;
  plan_id: string;
  action_type: string;
  human_title: string;
  target_type: string;
  target_id: string;
  target_title?: string | null;
  target_description?: string | null;
  target_status?: string | null;
  target_scheduled_at_utc?: string | null;
  target_timezone?: string | null;
  target_created_at?: string | null;
  target_updated_at?: string | null;
  target_revision?: number | null;
  compensation_operation?: string | null;
  linked_summary?: string | null;
  completed_at: string;
}

export interface UndoExecuteRequest {
  action_id: string;
  expected_target_revision?: number | null;
  expected_target_updated_at?: string | null;
  cancel_linked_reminders?: boolean;
}

export interface UndoProposeRequest {
  action_id: string;
  expected_target_revision?: number | null;
  expected_target_updated_at?: string | null;
  cancel_linked_reminders?: boolean;
}

export interface UndoExecuteResponse {
  status: "completed" | "already_reverted" | "rejected";
  reversible: boolean;
  already_reverted: boolean;
  compensating_action_id: string;
  action_id: string;
  plan_id: string;
  target_type: string;
  target_id: string;
  summary?: string | null;
  reason_code?: string | null;
  explanation?: string | null;
}

export type CsvEntityType =
  | "contacts"
  | "tasks"
  | "calendar_events"
  | "reminders"
  | "templates";

export interface ExportBundle {
  schema_version: string;
  exported_at_utc?: string;
  preferences?: PreferencesResponse | null;
  contacts?: Record<string, unknown>[];
  tasks?: Record<string, unknown>[];
  calendar_events?: Record<string, unknown>[];
  reminders?: Record<string, unknown>[];
  templates?: Record<string, unknown>[];
  [key: string]: unknown;
}

export interface CsvExportResult {
  filename: string;
  content: string;
  size: number;
}

export interface ImportPreviewResponse {
  schema_version: string;
  valid: boolean;
  preview_id?: string | null;
  preview_hash?: string | null;
  replace_existing?: boolean;
  expires_at_utc?: string | null;
  counts: Record<string, unknown>;
  duplicates: Record<string, unknown>;
}

export interface ImportApplyResponse {
  schema_version: string;
  preview_id?: string | null;
  preview_hash?: string | null;
  replace_existing: boolean;
  created: Record<string, number>;
  updated: Record<string, number>;
  skipped: Record<string, number>;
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
