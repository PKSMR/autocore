import type {
  ActionPatchRequest,
  ActionRetryRequest,
  AssistantRouteRequest,
  AssistantRouteResponse,
  CalendarConflictCheckRequest,
  CalendarConflictCheckResponse,
  CalendarEvent,
  Capabilities,
  ClarificationResolveRequest,
  CommunicationDraft,
  ConfirmationActionResponse,
  ConfirmationConfirmRequest,
  ConfirmationProposalResponse,
  Contact,
  ContactCreateRequest,
  ContactUpdateRequest,
  CsvEntityType,
  CsvExportResult,
  DailyBriefingResponse,
  ErrorEnvelope,
  ExportBundle,
  HealthResponse,
  HistoryClearResponse,
  ImportApplyResponse,
  ImportPreviewResponse,
  InputSource,
  InterpretRequest,
  InterpretResponse,
  Plan,
  PlanApprovalRequest,
  PlanExecuteRequest,
  PreferencesResponse,
  PreferencesUpdateRequest,
  ReadyResponse,
  ReminderItem,
  TaskItem,
  TaskUpdateRequest,
  TemplateCreateRequest,
  TemplateInvokeRequest,
  TemplateInvokeResponse,
  TemplateResponse,
  TemplateUpdateRequest,
  TranscriptionResponse,
  UndoEligibleTargetResponse,
  UndoExecuteRequest,
  UndoExecuteResponse,
  UndoProposeRequest,
} from "../types/autocore";

const BASE = "/api/v1";

export type AuthMode = "open" | "demo_protected";

export interface AuthSessionStatus {
  auth_required: boolean;
  authenticated: boolean;
  mode: AuthMode;
}

export interface IcsDownloadResult {
  filename: string;
  size: number;
}

type UnauthenticatedListener = (error: ApiError) => void;
const unauthenticatedListeners = new Set<UnauthenticatedListener>();

export function subscribeUnauthenticated(listener: UnauthenticatedListener): () => void {
  unauthenticatedListeners.add(listener);
  return () => {
    unauthenticatedListeners.delete(listener);
  };
}

function notifyUnauthenticated(error: ApiError): void {
  for (const listener of unauthenticatedListeners) {
    try {
      listener(error);
    } catch {
      // Never allow listener errors to mask the original ApiError
    }
  }
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly recoverable: boolean;
  readonly recoveryHint: string | null;

  constructor(params: {
    status: number;
    code: string;
    message: string;
    details?: Record<string, unknown>;
    recoverable?: boolean;
    recoveryHint?: string | null;
  }) {
    super(params.message);
    this.name = "ApiError";
    this.status = params.status;
    this.code = params.code;
    this.details = params.details ?? {};
    this.recoverable = params.recoverable ?? true;
    this.recoveryHint = params.recoveryHint ?? null;
  }

  get isStalePlanVersion(): boolean {
    return this.status === 409 && this.code === "STALE_PLAN_VERSION";
  }

  get isPolicyRejected(): boolean {
    return this.status === 403 && this.code === "POLICY_REJECTED";
  }

  get isUnmatchedUnsupported(): boolean {
    if (!this.isPolicyRejected) return false;
    if (this.details?.reason_kind === "unmatched") return true;
    return /^(I could not match|Didn't catch a supported action|No actions were created)/i.test(
      this.message,
    );
  }

  get isUnauthenticated(): boolean {
    return this.status === 401 || this.code === "UNAUTHENTICATED";
  }

  get isAborted(): boolean {
    return this.code === "ABORTED";
  }
}

export function isSafeExternalActionUrl(url: string | null | undefined): url is string {
  if (!url) return false;
  const trimmed = url.trim();
  if (trimmed.includes("\\")) return false;
  if (trimmed.startsWith("/api/v1/")) {
    return !trimmed.includes("..");
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "mailto:") return true;
    if (parsed.protocol === "https:") {
      return (
        parsed.hostname === "wa.me" ||
        parsed.hostname === "api.whatsapp.com" ||
        parsed.hostname.endsWith(".whatsapp.com")
      );
    }
    return false;
  } catch {
    return false;
  }
}

export function getCalendarIcsDownloadUrl(eventId: string): string {
  return `${BASE}/calendar/events/${encodeURIComponent(eventId)}/ics`;
}

function isErrorEnvelope(value: unknown): value is ErrorEnvelope {
  if (typeof value !== "object" || value === null) return false;
  const err = (value as Record<string, unknown>).error;
  return typeof err === "object" && err !== null && typeof (err as Record<string, unknown>).message === "string";
}

function normalizeFetchError(err: unknown): ApiError {
  if (err instanceof ApiError) return err;
  if (err instanceof DOMException && err.name === "AbortError") {
    return new ApiError({
      status: 0,
      code: "ABORTED",
      message: "Request was cancelled.",
      recoverable: true,
    });
  }
  if (err instanceof Error && err.name === "AbortError") {
    return new ApiError({
      status: 0,
      code: "ABORTED",
      message: "Request was cancelled.",
      recoverable: true,
    });
  }
  return new ApiError({
    status: 0,
    code: "NETWORK_ERROR",
    message: "Unable to reach the AutoCore backend. Check that the server is running.",
    recoverable: true,
    recoveryHint: "Verify the backend service is running and try again.",
  });
}

async function parseErrorResponse(res: Response): Promise<ApiError> {
  const contentType = res.headers.get("content-type") ?? "";
  let parsedBody: unknown = null;

  if (contentType.includes("application/json")) {
    try {
      parsedBody = await res.json();
    } catch {
      parsedBody = null;
    }
  } else {
    try {
      const text = await res.text();
      if (text) {
        try {
          parsedBody = JSON.parse(text);
        } catch {
          const looksLikeHtml = /<[a-z][\s\S]*>/i.test(text);
          const fallbackMessage = res.statusText
            ? `Request failed (${res.status} ${res.statusText})`
            : `Request failed (${res.status})`;
          return new ApiError({
            status: res.status,
            code: `HTTP_${res.status}`,
            message: looksLikeHtml ? fallbackMessage : text.slice(0, 240),
            recoverable: res.status >= 500 || res.status === 429,
          });
        }
      }
    } catch {
      parsedBody = null;
    }
  }

  if (isErrorEnvelope(parsedBody)) {
    const e = parsedBody.error;
    return new ApiError({
      status: res.status,
      code: e.code || `HTTP_${res.status}`,
      message: e.message,
      details: e.details ?? {},
      recoverable: e.recoverable ?? true,
      recoveryHint: e.recovery_hint ?? null,
    });
  }

  return new ApiError({
    status: res.status,
    code: `HTTP_${res.status}`,
    message: res.statusText ? `Request failed (${res.status} ${res.statusText})` : `Request failed (${res.status})`,
    recoverable: res.status >= 500 || res.status === 429,
  });
}

interface RequestOptions extends RequestInit {
  suppressUnauthenticatedEvent?: boolean;
}

async function request<T>(path: string, init?: RequestOptions): Promise<T> {
  const { suppressUnauthenticatedEvent = false, ...fetchInit } = init ?? {};
  const headers = new Headers(fetchInit.headers);
  if (
    !(fetchInit.body instanceof Blob) &&
    !(fetchInit.body instanceof ArrayBuffer) &&
    !ArrayBuffer.isView(fetchInit.body)
  ) {
    if (!headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
  }

  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      ...fetchInit,
      credentials: fetchInit.credentials ?? "include",
      headers,
    });
  } catch (err) {
    throw normalizeFetchError(err);
  }

  if (res.status === 204) {
    return undefined as T;
  }

  if (!res.ok) {
    const apiErr = await parseErrorResponse(res);
    if (!suppressUnauthenticatedEvent && apiErr.isUnauthenticated) {
      notifyUnauthenticated(apiErr);
    }
    throw apiErr;
  }

  const contentType = res.headers.get("content-type") ?? "";
  if (contentType && !contentType.includes("application/json")) {
    throw new ApiError({
      status: res.status,
      code: "INVALID_RESPONSE",
      message: "Backend returned an unexpected non-JSON response.",
      recoverable: true,
    });
  }

  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError({
      status: res.status,
      code: "INVALID_RESPONSE",
      message: "Backend returned malformed JSON.",
      recoverable: true,
    });
  }
}

function parseContentDispositionFilename(headerValue: string | null, fallbackFilename: string): string {
  if (!headerValue) return fallbackFilename;
  const quotedMatch = /filename="([^"]+)"/i.exec(headerValue);
  const plainMatch = /filename=([^;\s]+)/i.exec(headerValue);
  const rawName = (quotedMatch?.[1] ?? plainMatch?.[1] ?? "").trim();
  if (!rawName) return fallbackFilename;
  const sanitized = rawName.replace(/[/\\:*?"<>|]+/g, "_").trim();
  return sanitized || fallbackFilename;
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  if (typeof document === "undefined" || typeof URL.createObjectURL !== "function") {
    return;
  }
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  try {
    anchor.click();
  } finally {
    anchor.remove();
    window.setTimeout(() => {
      if (typeof URL.revokeObjectURL === "function") {
        URL.revokeObjectURL(objectUrl);
      }
    }, 1000);
  }
}

export async function downloadCalendarIcsFromUrl(
  icsUrl: string,
  fallbackFilename = "autocore-event.ics",
  signal?: AbortSignal,
): Promise<IcsDownloadResult> {
  if (!isSafeExternalActionUrl(icsUrl) || !icsUrl.startsWith("/api/v1/")) {
    throw new ApiError({
      status: 0,
      code: "INVALID_URL",
      message: "Blocked unsafe calendar download URL.",
      recoverable: false,
    });
  }

  let res: Response;
  try {
    res = await fetch(icsUrl, {
      method: "GET",
      credentials: "include",
      signal,
    });
  } catch (err) {
    throw normalizeFetchError(err);
  }

  if (!res.ok) {
    const apiErr = await parseErrorResponse(res);
    if (apiErr.isUnauthenticated) {
      notifyUnauthenticated(apiErr);
    }
    throw apiErr;
  }

  const filename = parseContentDispositionFilename(
    res.headers.get("content-disposition"),
    fallbackFilename,
  );
  const blob = await res.blob();
  triggerBlobDownload(blob, filename);

  return { filename, size: blob.size };
}

export interface InterpretCommandOptions {
  timezone?: string | null;
  inputSource?: InputSource;
  signal?: AbortSignal;
}

export interface TranscribeAudioOptions {
  contentType?: string;
  languageHint?: string | null;
  signal?: AbortSignal;
}

export interface DailyBriefingOptions {
  timezone?: string | null;
  language?: string | null;
  signal?: AbortSignal;
}

export interface CsvExportOptions {
  download?: boolean;
  signal?: AbortSignal;
}

export const autoCoreApi = {
  // --- Auth Session (Cookie-based Protected Demo Mode) ---
  getAuthSession: (signal?: AbortSignal) =>
    request<AuthSessionStatus>("/auth/session", { signal, suppressUnauthenticatedEvent: true }),

  createAuthSession: (token: string, signal?: AbortSignal) =>
    request<AuthSessionStatus>("/auth/session", {
      method: "POST",
      body: JSON.stringify({ token }),
      signal,
      suppressUnauthenticatedEvent: true,
    }),

  logoutAuthSession: (signal?: AbortSignal) =>
    request<AuthSessionStatus | void>("/auth/logout", {
      method: "POST",
      signal,
      suppressUnauthenticatedEvent: true,
    }),

  // --- Health, Readiness & Capabilities ---
  getHealth: (signal?: AbortSignal) => request<HealthResponse>("/health", { signal }),
  getReady: (signal?: AbortSignal) => request<ReadyResponse>("/ready", { signal }),
  getCapabilities: (signal?: AbortSignal) => request<Capabilities>("/capabilities", { signal }),

  // --- Speech Transcription (raw audio bytes) ---
  transcribeAudio: (
    audio: Blob | ArrayBuffer | Uint8Array,
    options?: TranscribeAudioOptions,
  ) => {
    const query = options?.languageHint
      ? `?language_hint=${encodeURIComponent(options.languageHint)}`
      : "";
    const rawMime =
      options?.contentType ?? (audio instanceof Blob && audio.type ? audio.type : "audio/webm");
    const cleanMime = rawMime.split(";")[0].trim() || "audio/webm";
    const body: BodyInit = audio instanceof Uint8Array ? new Blob([new Uint8Array(audio)], { type: cleanMime }) : audio;
    return request<TranscriptionResponse>(`/speech/transcribe${query}`, {
      method: "POST",
      headers: { "Content-Type": cleanMime },
      body,
      signal: options?.signal,
    });
  },

  // --- Command Interpretation, Assistant Routing & Corrections ---
  interpretCommand: (
    text: string,
    sessionId?: string | null,
    forceNewPlan = false,
    options?: InterpretCommandOptions,
  ) => {
    const payload: InterpretRequest = {
      text,
      session_id: sessionId ?? null,
      timezone: options?.timezone ?? null,
      input_source: options?.inputSource ?? "manual_text",
      force_new_plan: forceNewPlan,
    };
    return request<InterpretResponse>("/commands/interpret", {
      method: "POST",
      body: JSON.stringify(payload),
      signal: options?.signal,
    });
  },

  routeAssistant: (req: AssistantRouteRequest, signal?: AbortSignal) =>
    request<AssistantRouteResponse>("/assistant/route", {
      method: "POST",
      body: JSON.stringify(req),
      signal,
    }),

  // --- Server-Controlled Confirmation Proposals ---
  confirmProposal: (
    proposalId: string,
    body?: ConfirmationConfirmRequest,
    signal?: AbortSignal,
  ) =>
    request<ConfirmationActionResponse>(
      `/confirmations/${encodeURIComponent(proposalId)}/confirm`,
      {
        method: "POST",
        body: JSON.stringify(body ?? {}),
        signal,
      },
    ),

  cancelProposal: (proposalId: string, signal?: AbortSignal) =>
    request<ConfirmationProposalResponse>(
      `/confirmations/${encodeURIComponent(proposalId)}/cancel`,
      {
        method: "POST",
        signal,
      },
    ),

  renewProposal: (proposalId: string, signal?: AbortSignal) =>
    request<ConfirmationProposalResponse>(
      `/confirmations/${encodeURIComponent(proposalId)}/renew`,
      {
        method: "POST",
        signal,
      },
    ),

  // --- Daily Briefing ---
  getDailyBriefing: (options?: DailyBriefingOptions) => {
    const params = new URLSearchParams();
    if (options?.timezone) params.set("timezone", options.timezone);
    if (options?.language) params.set("language", options.language);
    const qs = params.toString();
    return request<DailyBriefingResponse>(`/briefing/daily${qs ? `?${qs}` : ""}`, {
      signal: options?.signal,
    });
  },

  // --- Command Templates ---
  getTemplates: (limit = 100, offset = 0, signal?: AbortSignal) =>
    request<TemplateResponse[]>(`/templates?limit=${limit}&offset=${offset}`, { signal }),

  createTemplate: (payload: TemplateCreateRequest, signal?: AbortSignal) =>
    request<TemplateResponse>("/templates", {
      method: "POST",
      body: JSON.stringify(payload),
      signal,
    }),

  updateTemplate: (templateId: string, payload: TemplateUpdateRequest, signal?: AbortSignal) =>
    request<TemplateResponse>(`/templates/${encodeURIComponent(templateId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
      signal,
    }),

  deleteTemplate: (templateId: string, signal?: AbortSignal) =>
    request<void>(`/templates/${encodeURIComponent(templateId)}`, {
      method: "DELETE",
      signal,
    }),

  invokeTemplate: (templateId: string, req?: TemplateInvokeRequest, signal?: AbortSignal) =>
    request<TemplateInvokeResponse>(`/templates/${encodeURIComponent(templateId)}/invoke`, {
      method: "POST",
      body: JSON.stringify(req ?? {}),
      signal,
    }),

  // --- Bounded Compensating Undo ---
  getEligibleUndo: (limit = 20, signal?: AbortSignal) =>
    request<UndoEligibleTargetResponse[]>(`/undo/eligible?limit=${limit}`, { signal }),

  proposeUndo: (req: UndoProposeRequest, signal?: AbortSignal) =>
    request<ConfirmationProposalResponse>("/undo/propose", {
      method: "POST",
      body: JSON.stringify(req),
      signal,
    }),

  executeUndo: (req: UndoExecuteRequest, signal?: AbortSignal) =>
    request<UndoExecuteResponse>("/undo", {
      method: "POST",
      body: JSON.stringify(req),
      signal,
    }),

  // --- Data Portability (Export & Import) ---
  exportBundle: (signal?: AbortSignal) =>
    request<ExportBundle>("/export/bundle", { signal }),

  exportCsv: async (
    entityType: CsvEntityType | (string & {}),
    options?: CsvExportOptions,
  ): Promise<CsvExportResult> => {
    const cleanType = encodeURIComponent(entityType);
    let res: Response;
    try {
      res = await fetch(`${BASE}/export/csv/${cleanType}`, {
        method: "GET",
        credentials: "include",
        signal: options?.signal,
      });
    } catch (err) {
      throw normalizeFetchError(err);
    }

    if (!res.ok) {
      const apiErr = await parseErrorResponse(res);
      if (apiErr.isUnauthenticated) {
        notifyUnauthenticated(apiErr);
      }
      throw apiErr;
    }

    const fallbackFilename = `autocore-${entityType}.csv`;
    const filename = parseContentDispositionFilename(
      res.headers.get("content-disposition"),
      fallbackFilename,
    );
    const content = await res.text();
    const size = new Blob([content], { type: "text/csv;charset=utf-8" }).size;
    if (options?.download) {
      triggerBlobDownload(new Blob([content], { type: "text/csv;charset=utf-8" }), filename);
    }
    return { filename, content, size };
  },

  previewImport: (
    payload: unknown,
    optionsOrSignal?: AbortSignal | { replaceExisting?: boolean; signal?: AbortSignal },
  ) => {
    const isSignal =
      typeof optionsOrSignal === "object" &&
      optionsOrSignal !== null &&
      "aborted" in optionsOrSignal;
    const signal = isSignal
      ? (optionsOrSignal as AbortSignal)
      : (optionsOrSignal as { signal?: AbortSignal } | undefined)?.signal;
    const hasOptionsObj =
      typeof optionsOrSignal === "object" && optionsOrSignal !== null && !isSignal;
    const replaceExisting = hasOptionsObj
      ? (optionsOrSignal as { replaceExisting?: boolean }).replaceExisting
      : undefined;
    const bodyPayload =
      typeof replaceExisting === "boolean"
        ? { bundle: payload, replace_existing: replaceExisting }
        : payload;

    return request<ImportPreviewResponse>("/import/preview", {
      method: "POST",
      body: JSON.stringify(bodyPayload),
      signal,
    });
  },

  applyImport: (
    payload: unknown,
    replaceExisting = false,
    optionsOrSignal?:
      | AbortSignal
      | { expectedPreviewHash?: string | null; previewId?: string | null; signal?: AbortSignal },
  ) => {
    const strictReplace = replaceExisting === true;
    const isSignal =
      typeof optionsOrSignal === "object" &&
      optionsOrSignal !== null &&
      "aborted" in optionsOrSignal;
    const signal = isSignal
      ? (optionsOrSignal as AbortSignal)
      : (optionsOrSignal as { signal?: AbortSignal } | undefined)?.signal;
    const hasOptionsObj = typeof optionsOrSignal === "object" && optionsOrSignal !== null && !isSignal;
    const expectedPreviewHash = hasOptionsObj
      ? (optionsOrSignal as { expectedPreviewHash?: string | null }).expectedPreviewHash
      : undefined;
    const previewId = hasOptionsObj
      ? (optionsOrSignal as { previewId?: string | null }).previewId
      : undefined;

    if (hasOptionsObj) {
      return request<ImportApplyResponse>("/import/apply", {
        method: "POST",
        body: JSON.stringify({
          bundle: payload,
          replace_existing: strictReplace,
          ...(expectedPreviewHash ? { expected_preview_hash: expectedPreviewHash } : {}),
          ...(previewId ? { preview_id: previewId } : {}),
        }),
        signal,
      });
    }

    return request<ImportApplyResponse>(
      `/import/apply?replace_existing=${strictReplace ? "true" : "false"}`,
      {
        method: "POST",
        body: JSON.stringify(payload),
        signal,
      },
    );
  },

  // --- Plans, Clarifications, Edits, Approvals, Execution, Retries ---
  listPlans: (limit = 20, offset = 0, signal?: AbortSignal) =>
    request<Plan[]>(`/plans?limit=${limit}&offset=${offset}`, { signal }),

  getPlan: (planId: string, signal?: AbortSignal) =>
    request<Plan>(`/plans/${encodeURIComponent(planId)}`, { signal }),

  resolveClarification: (
    planId: string,
    clarificationId: string,
    planVersion: number,
    selectedOptionValue?: string | null,
    freeTextValue?: string | null,
    cancelClarification = false,
  ) => {
    const payload: ClarificationResolveRequest = {
      plan_version: planVersion,
      selected_option_value: selectedOptionValue ?? null,
      free_text_value: freeTextValue ?? null,
      cancel_clarification: cancelClarification,
    };
    return request<Plan>(
      `/plans/${encodeURIComponent(planId)}/clarifications/${encodeURIComponent(clarificationId)}/resolve`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  editAction: (
    planId: string,
    actionId: string,
    planVersion: number,
    params: Record<string, unknown>,
  ) => {
    const payload: ActionPatchRequest = {
      plan_version: planVersion,
      params,
    };
    return request<Plan>(
      `/plans/${encodeURIComponent(planId)}/actions/${encodeURIComponent(actionId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      },
    );
  },

  removeAction: (planId: string, actionId: string, planVersion: number) =>
    request<Plan>(
      `/plans/${encodeURIComponent(planId)}/actions/${encodeURIComponent(actionId)}?plan_version=${planVersion}`,
      { method: "DELETE" },
    ),

  approvePlan: (
    planId: string,
    planVersion: number,
    actionIds?: string[] | null,
    decision: "approved" | "rejected" = "approved",
    approvedVia: "ui" | "voice_in_context" = "ui",
  ) => {
    const payload: PlanApprovalRequest = {
      plan_version: planVersion,
      action_ids: actionIds ?? null,
      decision,
      approved_via: approvedVia,
    };
    return request<Plan>(`/plans/${encodeURIComponent(planId)}/approve`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  executePlan: (planId: string, planVersion: number, actionIds?: string[] | null) => {
    const payload: PlanExecuteRequest = {
      plan_version: planVersion,
      action_ids: actionIds ?? null,
    };
    return request<Plan>(`/plans/${encodeURIComponent(planId)}/execute`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  retryAction: (planId: string, actionId: string, planVersion: number) => {
    const payload: ActionRetryRequest = { plan_version: planVersion };
    return request<Plan>(
      `/plans/${encodeURIComponent(planId)}/actions/${encodeURIComponent(actionId)}/retry`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
  },

  // --- Contacts ---
  listContacts: (q?: string | null, signal?: AbortSignal) => {
    const query = q && q.trim() ? `?q=${encodeURIComponent(q.trim())}` : "";
    return request<Contact[]>(`/contacts${query}`, { signal });
  },

  createContact: (payload: ContactCreateRequest) =>
    request<Contact>("/contacts", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateContact: (contactId: string, payload: ContactUpdateRequest) =>
    request<Contact>(`/contacts/${encodeURIComponent(contactId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  deleteContact: (contactId: string) =>
    request<void>(`/contacts/${encodeURIComponent(contactId)}`, {
      method: "DELETE",
    }),

  seedDemoContacts: () => request<Contact[]>("/contacts/seed-demo", { method: "POST" }),

  // --- Calendar, Tasks, Reminders, Drafts ---
  listCalendarEvents: (limit = 50, signal?: AbortSignal) =>
    request<CalendarEvent[]>(`/calendar/events?limit=${limit}`, { signal }),

  getCalendarEvent: (eventId: string, signal?: AbortSignal) =>
    request<CalendarEvent>(`/calendar/events/${encodeURIComponent(eventId)}`, { signal }),

  checkCalendarConflicts: (req: CalendarConflictCheckRequest, signal?: AbortSignal) =>
    request<CalendarConflictCheckResponse>("/calendar/check-conflicts", {
      method: "POST",
      body: JSON.stringify(req),
      signal,
    }),

  downloadCalendarIcs: (eventId: string, filename?: string, signal?: AbortSignal) =>
    downloadCalendarIcsFromUrl(
      getCalendarIcsDownloadUrl(eventId),
      filename ?? `autocore-${eventId}.ics`,
      signal,
    ),

  listTasks: (signal?: AbortSignal) => request<TaskItem[]>("/tasks", { signal }),

  updateTask: (taskId: string, payload: TaskUpdateRequest) =>
    request<TaskItem>(`/tasks/${encodeURIComponent(taskId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  listReminders: (signal?: AbortSignal) => request<ReminderItem[]>("/reminders", { signal }),

  listDueReminders: (signal?: AbortSignal) => request<ReminderItem[]>("/reminders/due", { signal }),

  acknowledgeReminder: (reminderId: string) =>
    request<ReminderItem>(`/reminders/${encodeURIComponent(reminderId)}/acknowledge`, {
      method: "POST",
    }),

  listDrafts: (signal?: AbortSignal) => request<CommunicationDraft[]>("/drafts", { signal }),

  // --- History & Preferences ---
  getHistory: (limit = 25, offset = 0, signal?: AbortSignal) =>
    request<Plan[]>(`/history?limit=${limit}&offset=${offset}`, { signal }),

  clearHistory: () => request<HistoryClearResponse>("/history", { method: "DELETE" }),

  getPreferences: (signal?: AbortSignal) => request<PreferencesResponse>("/preferences", { signal }),

  updatePreferences: (payload: PreferencesUpdateRequest) =>
    request<PreferencesResponse>("/preferences", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  resetPreferences: () =>
    request<PreferencesResponse>("/preferences/reset", {
      method: "POST",
    }),
};
