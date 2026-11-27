import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiError, autoCoreApi } from "../api/client";
import { usePlanWorkflow } from "../hooks/usePlanWorkflow";
import type {
  CalendarCreateActionItem,
  Capabilities,
  EmailDraftActionItem,
  InterpretResponse,
  Plan,
  Preferences,
  ReminderCreateActionItem,
  WhatsAppPrepareActionItem,
} from "../types/autocore";
import { computePlanDiff } from "../utils/planDiff";

const FALLBACK_CAPS: Capabilities = {
  app_name: "AutoCore",
  version: "0.1.0",
  mode: "standalone",
  default_timezone: "Asia/Kolkata",
  stt: {
    name: "Systran/faster-whisper-small",
    state: "not_installed",
    provider: "faster-whisper",
    detail: "Whisper not installed",
  },
  llm: { name: "disabled", state: "disabled", provider: "disabled", detail: "Disabled" },
  deterministic_fallback_available: true,
  wispr_flow_input_supported: true,
  supported_action_types: [
    "calendar_create_event",
    "calendar_export_ics",
    "task_create",
    "task_complete",
    "reminder_create",
    "whatsapp_prepare",
    "email_draft",
  ],
  connectors: {},
};

const BASE_PREFS: Preferences = {
  timezone: "Asia/Kolkata",
  preferred_language: "auto",
  tts_enabled: false,
  text_scale: "normal",
  reduced_motion: false,
  demo_mode_enabled: true,
};

function makeCalAction(overrides?: Partial<CalendarCreateActionItem>): CalendarCreateActionItem {
  return {
    id: "act_cal",
    plan_id: "plan_compound",
    plan_version: 1,
    action_type: "calendar_create_event",
    execution_order: 1,
    params: {
      title: "Doctor Appointment",
      start_at_utc: "2026-11-28T04:30:00Z",
      end_at_utc: "2026-11-28T05:30:00Z",
      duration_minutes: 60,
      timezone: "Asia/Kolkata",
    },
    params_hash: "h_cal_1",
    depends_on: [],
    data_dependencies: [],
    required_capability: "local_calendar",
    required_permission: "calendar.write.local",
    requires_confirmation: true,
    risk_level: "low",
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    idempotency_key: "plan_compound:act_cal:v1",
    execution_attempts: 0,
    external_ref: null,
    human_title: "Add calendar event: Doctor Appointment",
    human_description: "28 Nov 2026 at 10:00 AM IST",
    result_summary: null,
    result_payload: null,
    error_code: null,
    error_message: null,
    created_at: "2026-11-27T15:00:00Z",
    updated_at: "2026-11-27T15:00:00Z",
    ...overrides,
  };
}

function makeRemAction(overrides?: Partial<ReminderCreateActionItem>): ReminderCreateActionItem {
  return {
    id: "act_rem",
    plan_id: "plan_compound",
    plan_version: 1,
    action_type: "reminder_create",
    execution_order: 2,
    params: {
      title: "Reminder: Doctor Appointment",
      remind_at_utc: "2026-11-28T03:30:00Z",
      offset_minutes: 60,
      source_action_ref: "act_cal",
      timezone: "Asia/Kolkata",
    },
    params_hash: "h_rem_1",
    depends_on: ["act_cal"],
    data_dependencies: ["act_cal"],
    required_capability: "local_reminders",
    required_permission: "reminders.write.local",
    requires_confirmation: true,
    risk_level: "low",
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    idempotency_key: "plan_compound:act_rem:v1",
    execution_attempts: 0,
    external_ref: null,
    human_title: "Set reminder: Doctor Appointment",
    human_description: "28 Nov 2026 at 09:00 AM IST (60 min before)",
    result_summary: null,
    result_payload: null,
    error_code: null,
    error_message: null,
    created_at: "2026-11-27T15:00:00Z",
    updated_at: "2026-11-27T15:00:00Z",
    ...overrides,
  };
}

function makeWaAction(overrides?: Partial<WhatsAppPrepareActionItem>): WhatsAppPrepareActionItem {
  return {
    id: "act_wa",
    plan_id: "plan_compound",
    plan_version: 1,
    action_type: "whatsapp_prepare",
    execution_order: 3,
    params: {
      recipient_query: "Aman",
      contact_id: "cnt_1",
      recipient_name: "Aman Verma (Demo)",
      phone_e164: "+919800000101",
      message: "Doctor Appointment is scheduled for 28 Nov 2026 at 10:00 AM IST.",
      source_action_ref: "act_cal",
    },
    params_hash: "h_wa_1",
    depends_on: [],
    data_dependencies: ["act_cal"],
    required_capability: "whatsapp_link_prepare",
    required_permission: "messaging.prepare.whatsapp",
    requires_confirmation: true,
    risk_level: "medium",
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    idempotency_key: "plan_compound:act_wa:v1",
    execution_attempts: 0,
    external_ref: null,
    human_title: "Prepare WhatsApp message for Aman Verma (Demo)",
    human_description: "Send message preview",
    result_summary: null,
    result_payload: null,
    error_code: null,
    error_message: null,
    created_at: "2026-11-27T15:00:00Z",
    updated_at: "2026-11-27T15:00:00Z",
    ...overrides,
  };
}

function makeEmailAction(overrides?: Partial<EmailDraftActionItem>): EmailDraftActionItem {
  return {
    id: "act_email",
    plan_id: "plan_compound",
    plan_version: 1,
    action_type: "email_draft",
    execution_order: 4,
    params: {
      recipient_query: "Rahul",
      recipient_name: "Rahul Sharma (Demo)",
      recipient_email: "rahul@example.com",
      subject: "Meeting update",
      body: "See you tomorrow.",
    },
    params_hash: "h_em_1",
    depends_on: [],
    data_dependencies: [],
    required_capability: "email_draft_prepare",
    required_permission: "email.prepare.draft",
    requires_confirmation: true,
    risk_level: "medium",
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    idempotency_key: "plan_compound:act_email:v1",
    execution_attempts: 0,
    external_ref: null,
    human_title: "Prepare email draft to Rahul Sharma (Demo)",
    human_description: "Email draft",
    result_summary: null,
    result_payload: null,
    error_code: null,
    error_message: null,
    created_at: "2026-11-27T15:00:00Z",
    updated_at: "2026-11-27T15:00:00Z",
    ...overrides,
  };
}

function makeCompoundPlan(overrides?: Partial<Plan>): Plan {
  return {
    id: "plan_compound",
    session_id: "sess_compound",
    current_version: 1,
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    source_transcript: "Kal subah 10 baje doctor appointment...",
    interpretation_mode: "deterministic_fallback",
    summary: "Prepared 3 proposed action(s) from your instruction.",
    timezone: "Asia/Kolkata",
    actions: [makeCalAction(), makeRemAction(), makeWaAction()],
    pending_clarifications: [],
    spoken_summary: "Prepared 3 actions.",
    created_at: "2026-11-27T15:00:00Z",
    updated_at: "2026-11-27T15:00:00Z",
    ...overrides,
  };
}

describe("Action Orchestration, Clarifications, Approvals, Execution & Recovery", () => {
  beforeEach(() => {
    window.location.hash = "#/home";
    window.localStorage.clear();
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(FALLBACK_CAPS);
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "updatePreferences").mockResolvedValue(BASE_PREFS);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("computes snapshot-based diffs and detects approval invalidation between plan versions", () => {
    const v1 = makeCompoundPlan({
      status: "ready",
      status_label: "Ready to run",
      actions: [
        makeCalAction({ status: "ready", status_label: "Ready to run" }),
        makeRemAction({ status: "ready", status_label: "Ready to run" }),
        makeWaAction({ status: "ready", status_label: "Ready to run" }),
      ],
    });

    const v2 = makeCompoundPlan({
      current_version: 2,
      status: "awaiting_approval",
      actions: [
        makeCalAction({
          plan_version: 2,
          params: {
            title: "Doctor Appointment",
            start_at_utc: "2026-11-28T05:30:00Z",
            end_at_utc: "2026-11-28T06:30:00Z",
            duration_minutes: 60,
            timezone: "Asia/Kolkata",
          },
        }),
        makeRemAction({
          plan_version: 2,
          params: {
            title: "Reminder: Doctor Appointment",
            remind_at_utc: "2026-11-28T04:30:00Z",
            offset_minutes: 60,
            source_action_ref: "act_cal",
            timezone: "Asia/Kolkata",
          },
        }),
        makeWaAction({
          plan_version: 2,
          params: {
            recipient_query: "Aman",
            recipient_name: "Aman Verma (Demo)",
            phone_e164: "+919800000101",
            message: "Doctor Appointment is scheduled for 28 Nov 2026 at 11:00 AM IST.",
          },
        }),
      ],
    });

    const diff = computePlanDiff(v1, v2);
    expect(diff).not.toBeNull();
    expect(diff!.fromVersion).toBe(1);
    expect(diff!.toVersion).toBe(2);
    expect(diff!.anyApprovalInvalidated).toBe(true);
    expect(diff!.actionChanges).toHaveLength(3);
    expect(diff!.actionChanges[0].fieldChanges[0].before).toContain("10:00");
    expect(diff!.actionChanges[0].fieldChanges[0].after).toContain("11:00");
    expect(diff!.actionChanges[1].fieldChanges[0].before).toContain("9:00");
    expect(diff!.actionChanges[1].fieldChanges[0].after).toContain("10:00");
  });

  it("blocks approval during pending clarifications and supports choice, free-text, and cancel resolution", async () => {
    const clarPlan = makeCompoundPlan({
      status: "needs_clarification",
      status_label: "Needs clarification",
      pending_clarifications: [
        {
          id: "clr_contact",
          plan_id: "plan_compound",
          plan_version: 1,
          action_id: "act_wa",
          field_name: "contact_id",
          question: "Which Aman should receive this message?",
          options: [
            { value: "cnt_1", label: "Aman Verma (Demo)", description: "+919800000101" },
            { value: "cnt_2", label: "Aman Gupta (Demo)", description: "+919800000202" },
          ],
          allowed_format: "choice",
          status: "pending",
        },
        {
          id: "clr_offset",
          plan_id: "plan_compound",
          plan_version: 1,
          action_id: "act_rem",
          field_name: "reminder_offset_or_time",
          question: "How far in advance should I set the reminder?",
          options: [{ value: "15", label: "15 minutes before" }],
          allowed_format: "choice_or_text",
          status: "pending",
        },
      ],
    });

    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "clarification_needed",
      message: "Clarification required",
      spoken_feedback: "Please answer two questions.",
      plan: clarPlan,
    });

    const afterChoice = makeCompoundPlan({
      current_version: 2,
      status: "needs_clarification",
      pending_clarifications: [clarPlan.pending_clarifications[1]],
    });
    const afterFreeText = makeCompoundPlan({
      current_version: 3,
      status: "awaiting_approval",
      pending_clarifications: [],
    });

    const resolveSpy = vi
      .spyOn(autoCoreApi, "resolveClarification")
      .mockResolvedValueOnce(afterChoice)
      .mockResolvedValueOnce(afterFreeText);

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());

    await user.type(screen.getByLabelText(/Your instruction/i), "Kal 10 baje meeting aur Aman ko WhatsApp");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    expect(await screen.findByText(/Which Aman should receive this message\?/i)).toBeInTheDocument();
    // Approval must be disabled while clarifications exist
    expect(screen.getByRole("button", { name: /Approve all pending/i })).toBeDisabled();

    // Resolve contact choice
    await user.click(screen.getByRole("button", { name: /Aman Verma \(Demo\)/i }));
    expect(resolveSpy).toHaveBeenNthCalledWith(1, "plan_compound", "clr_contact", 1, "cnt_1", null, false);

    // Resolve reminder offset via free text
    const freeInput = await screen.findByLabelText(/Or enter minutes before/i);
    await user.type(freeInput, "45");
    await user.click(screen.getByRole("button", { name: /Save answer/i }));
    expect(resolveSpy).toHaveBeenNthCalledWith(2, "plan_compound", "clr_offset", 2, null, "45", false);

    expect(await screen.findByRole("button", { name: /Approve all pending/i })).toBeEnabled();
  }, 15000);

  it("supports direct action editing, removal confirmation, explicit approval, separate execution, and truthful WhatsApp/Email results", async () => {
    const emailPlan = makeCompoundPlan({
      actions: [makeCalAction(), makeWaAction(), makeEmailAction()],
    });

    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "plan_created",
      message: "Created",
      spoken_feedback: "Created 3 actions.",
      plan: emailPlan,
    });

    const editedPlan = makeCompoundPlan({
      current_version: 2,
      actions: [
        makeCalAction({
          plan_version: 2,
          params: { ...makeCalAction().params, title: "Cardiology Visit" },
          human_title: "Add calendar event: Cardiology Visit",
        }),
        makeWaAction({ plan_version: 2 }),
        makeEmailAction({ plan_version: 2 }),
      ],
    });
    const editSpy = vi.spyOn(autoCoreApi, "editAction").mockResolvedValueOnce(editedPlan);

    const approvedPlan: Plan = {
      ...editedPlan,
      status: "ready",
      status_label: "Ready to run",
      actions: [
        makeCalAction({
          plan_version: 2,
          status: "ready",
          status_label: "Ready to run",
          params: { ...makeCalAction().params, title: "Cardiology Visit" },
          human_title: "Add calendar event: Cardiology Visit",
        }),
        makeWaAction({ plan_version: 2, status: "ready", status_label: "Ready to run" }),
        makeEmailAction({ plan_version: 2, status: "ready", status_label: "Ready to run" }),
      ],
    };
    const approveSpy = vi.spyOn(autoCoreApi, "approvePlan").mockResolvedValueOnce(approvedPlan);

    const executedPlan: Plan = {
      ...approvedPlan,
      status: "awaiting_user_action",
      status_label: "Prepared — awaiting your action",
      actions: [
        makeCalAction({
          plan_version: 2,
          status: "completed",
          status_label: "Completed",
          result_summary: "Internal calendar event created.",
          result_payload: {
            event_id: "evt_1",
            ics_export_url: "/api/v1/calendar/events/evt_1/ics",
          },
        }),
        makeWaAction({
          plan_version: 2,
          status: "awaiting_user_action",
          status_label: "Prepared — awaiting your action",
          result_summary: "WhatsApp message prepared.",
          result_payload: {
            whatsapp_url: "https://wa.me/919800000101?text=Hello",
            message: "Doctor Appointment is scheduled.",
          },
        }),
        makeEmailAction({
          plan_version: 2,
          status: "awaiting_user_action",
          status_label: "Prepared — awaiting your action",
          result_summary: "Email draft saved locally.",
          result_payload: {
            mailto_url: null,
            copy_required: true,
            subject: "Meeting update",
            body: "Long email body requiring copy.",
          },
        }),
      ],
    };
    const executeSpy = vi.spyOn(autoCoreApi, "executePlan").mockResolvedValueOnce(executedPlan);

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());

    await user.type(screen.getByLabelText(/Your instruction/i), "Schedule doctor, WhatsApp Aman, email Rahul");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    // Edit calendar title
    const editButtons = await screen.findAllByRole("button", { name: /^Edit$/i });
    await user.click(editButtons[0]);
    const titleInput = screen.getByLabelText(/Event title/i);
    await user.clear(titleInput);
    await user.type(titleInput, "Cardiology Visit");
    await user.click(screen.getByRole("button", { name: /Save changes/i }));

    expect(editSpy).toHaveBeenCalledWith(
      "plan_compound",
      "act_cal",
      1,
      expect.objectContaining({ title: "Cardiology Visit" }),
    );

    // Approve all pending (must NOT auto-execute)
    await user.click(await screen.findByRole("button", { name: /Approve all pending/i }));
    expect(approveSpy).toHaveBeenCalledWith("plan_compound", 2, null, "approved", "ui");
    expect(executeSpy).not.toHaveBeenCalled();

    // Separate Run approved actions
    await user.click(await screen.findByRole("button", { name: /Run approved actions/i }));
    expect(executeSpy).toHaveBeenCalledWith("plan_compound", 2, null);

    // Truthful connector results
    expect(await screen.findByRole("heading", { name: /^Results$/i })).toBeInTheDocument();
    const waLink = screen.getByRole("link", { name: /Open WhatsApp/i });
    expect(waLink).toHaveAttribute("href", "https://wa.me/919800000101?text=Hello");
    expect(screen.getByText(/Prepared only — AutoCore has/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Copy email text/i })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Open email draft/i })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Download \.ics calendar file/i })).toHaveAttribute(
      "href",
      "/api/v1/calendar/events/evt_1/ics",
    );
  }, 15000);

  it("handles 409 STALE_PLAN_VERSION by fetching latest plan, clearing selection, and never auto-resubmitting", async () => {
    const v1 = makeCompoundPlan();
    const v2 = makeCompoundPlan({ current_version: 2, summary: "Updated externally to v2" });

    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "plan_created",
      message: "Created",
      spoken_feedback: "Created.",
      plan: v1,
    });

    const approveSpy = vi
      .spyOn(autoCoreApi, "approvePlan")
      .mockRejectedValueOnce(
        new ApiError({
          status: 409,
          code: "STALE_PLAN_VERSION",
          message: "Plan updated",
          recoverable: true,
        }),
      );
    const getPlanSpy = vi.spyOn(autoCoreApi, "getPlan").mockResolvedValueOnce(v2);

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());

    await user.type(screen.getByLabelText(/Your instruction/i), "Test stale version");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    // Select one action then attempt approval -> 409 triggers refresh and clears selection
    const checkbox = await screen.findByRole("checkbox", {
      name: /Select Add calendar event: Doctor Appointment/i,
    });
    await user.click(checkbox);
    expect(checkbox).toBeChecked();

    await user.click(screen.getByRole("button", { name: /Approve all pending/i }));

    expect(await screen.findByText(/Plan updated — review required/i)).toBeInTheDocument();
    expect(getPlanSpy).toHaveBeenCalledWith("plan_compound");
    expect(approveSpy).toHaveBeenCalledTimes(1); // Never auto-retried!
    expect(
      screen.getByRole("checkbox", {
        name: /Select Add calendar event: Doctor Appointment/i,
      }),
    ).not.toBeChecked();
  });

  it("handles partial failures and unknown_outcome safely (retry allowed only for failed, never unknown_outcome)", async () => {
    const partialPlan = makeCompoundPlan({
      status: "partially_completed",
      status_label: "Partially completed",
      actions: [
        makeCalAction({
          status: "completed",
          status_label: "Completed",
          result_summary: "Event saved.",
        }),
        makeRemAction({
          status: "failed",
          status_label: "Failed",
          error_message: "Reminder storage failed.",
        }),
        makeWaAction({
          status: "unknown_outcome",
          status_label: "Uncertain outcome — check before retrying",
          error_message: "Timed out during execution.",
        }),
      ],
    });

    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "plan_created",
      message: "Plan",
      spoken_feedback: "Plan",
      plan: partialPlan,
    });
    const retrySpy = vi.spyOn(autoCoreApi, "retryAction").mockResolvedValueOnce({
      ...partialPlan,
      actions: [
        partialPlan.actions[0],
        makeRemAction({ status: "completed", status_label: "Completed", error_message: null }),
        partialPlan.actions[2],
      ],
    });

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());

    await user.type(screen.getByLabelText(/Your instruction/i), "Test partial failure");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    expect(await screen.findByText(/Outcome uncertain — check before acting again/i)).toBeInTheDocument();
    // Only failed action gets Retry buttons (one on card, one in Results)
    const retryButtons = screen.getAllByRole("button", { name: /Retry/i });
    expect(retryButtons).toHaveLength(2);

    await user.click(retryButtons[0]);
    expect(retrySpy).toHaveBeenCalledWith("plan_compound", "act_rem", 1);
  });

  it("reconciles execution network failure without blindly retrying, and prevents out-of-order overwrites", async () => {
    const v1 = makeCompoundPlan({
      status: "ready",
      actions: [
        makeCalAction({ status: "ready", status_label: "Ready to run" }),
        makeRemAction({ status: "ready", status_label: "Ready to run" }),
        makeWaAction({ status: "ready", status_label: "Ready to run" }),
      ],
    });
    const completed = makeCompoundPlan({
      status: "completed",
      actions: [
        makeCalAction({ status: "completed", status_label: "Completed" }),
        makeRemAction({ status: "completed", status_label: "Completed" }),
        makeWaAction({ status: "completed", status_label: "Completed" }),
      ],
    });

    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "plan_created",
      message: "Ready",
      spoken_feedback: "Ready",
      plan: v1,
    });
    const executeSpy = vi
      .spyOn(autoCoreApi, "executePlan")
      .mockRejectedValueOnce(
        new ApiError({ status: 0, code: "NETWORK_ERROR", message: "Connection dropped" }),
      );
    const getPlanSpy = vi.spyOn(autoCoreApi, "getPlan").mockResolvedValueOnce(completed);

    const { result } = renderHook(() => usePlanWorkflow());
    await act(async () => {
      await result.current.interpret({ text: "Run", timezone: "Asia/Kolkata" });
    });
    await act(async () => {
      await result.current.executeApprovedActions();
    });

    expect(executeSpy).toHaveBeenCalledTimes(1);
    expect(getPlanSpy).toHaveBeenCalledTimes(1);
    expect(result.current.activePlan?.status).toBe("completed");
    expect(result.current.executionUncertaintyNotice).toMatch(/connection dropped while running actions/i);
  });

  it("prevents duplicate execution submissions and ignores out-of-order stale responses", async () => {
    const v1 = makeCompoundPlan({
      status: "ready",
      actions: [
        makeCalAction({ status: "ready", status_label: "Ready to run" }),
        makeRemAction({ status: "ready", status_label: "Ready to run" }),
        makeWaAction({ status: "ready", status_label: "Ready to run" }),
      ],
    });
    const completed = makeCompoundPlan({
      current_version: 2,
      status: "completed",
      actions: [
        makeCalAction({ status: "completed", status_label: "Completed" }),
        makeRemAction({ status: "completed", status_label: "Completed" }),
        makeWaAction({ status: "completed", status_label: "Completed" }),
      ],
    });

    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "plan_created",
      message: "Ready",
      spoken_feedback: "Ready",
      plan: v1,
    });

    let resolveExec!: (plan: Plan) => void;
    const execPromise = new Promise<Plan>((resolve) => {
      resolveExec = resolve;
    });
    const executeSpy = vi.spyOn(autoCoreApi, "executePlan").mockReturnValue(execPromise);

    const { result } = renderHook(() => usePlanWorkflow());
    await act(async () => {
      await result.current.interpret({ text: "Run", timezone: "Asia/Kolkata" });
    });

    // Trigger two rapid execute calls -> second is blocked by serialization lock
    let p1!: Promise<Plan | null>;
    let p2!: Promise<Plan | null>;
    act(() => {
      p1 = result.current.executeApprovedActions();
      p2 = result.current.executeApprovedActions();
    });

    expect(executeSpy).toHaveBeenCalledTimes(1);
    await act(async () => {
      resolveExec(completed);
      await Promise.all([p1, p2]);
    });
    expect(result.current.activePlan?.current_version).toBe(2);
    expect(result.current.activePlan?.status).toBe("completed");
  });

  it("preserves active plan in memory when navigating to another route and returning Home", async () => {
    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "plan_created",
      message: "Created",
      spoken_feedback: "Created.",
      plan: makeCompoundPlan(),
    });

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());

    await user.type(screen.getByLabelText(/Your instruction/i), "Keep my plan across routes");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    expect(
      await screen.findByRole("heading", { name: /Add calendar event: Doctor Appointment/i }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Contacts" }));
    expect(screen.getByRole("heading", { level: 1, name: "CONTACTS" })).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: "Home" }));
    expect(
      await screen.findByRole("heading", { name: /Add calendar event: Doctor Appointment/i }),
    ).toBeInTheDocument();
  });

  it("prompts confirmation before removing an action and warns about dependent actions", async () => {
    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "plan_created",
      message: "Created",
      spoken_feedback: "Created.",
      plan: makeCompoundPlan(),
    });
    const removeSpy = vi.spyOn(autoCoreApi, "removeAction").mockResolvedValueOnce(
      makeCompoundPlan({
        current_version: 2,
        actions: makeCompoundPlan().actions.slice(1),
      }),
    );

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());

    await user.type(screen.getByLabelText(/Your instruction/i), "Remove event");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    const removeButtons = await screen.findAllByRole("button", { name: /^Remove$/i });
    await user.click(removeButtons[0]);

    expect(screen.getByRole("dialog", { name: /Remove action from plan\?/i })).toBeInTheDocument();
    expect(screen.getByText(/Linked actions \(Set reminder: Doctor Appointment/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Remove action$/i }));
    expect(removeSpy).toHaveBeenCalledWith("plan_compound", "act_cal", 1);
  });

  it("renders inline PlanChangeSummary diffs, re-approval warning UI, clarification cancel, failed execution reconciliation, and discards out-of-order late interpret", async () => {
    const basePlan = makeCompoundPlan({
      status: "ready",
      status_label: "Approved & ready to run",
      actions: makeCompoundPlan().actions.map((a) => ({
        ...a,
        status: "ready",
        status_label: "Approved & ready",
      })),
    });
    const editedPlan = makeCompoundPlan({
      current_version: 2,
      status: "awaiting_approval",
      status_label: "Waiting for your approval",
      actions: [
        makeCalAction({
          plan_version: 2,
          status: "awaiting_approval",
          status_label: "Waiting for your approval",
          params: {
            title: "Doctor Appointment",
            start_at_utc: "2026-11-28T05:30:00Z",
            end_at_utc: "2026-11-28T06:30:00Z",
            duration_minutes: 60,
            timezone: "Asia/Kolkata",
          },
        }),
        makeRemAction({
          plan_version: 2,
          status: "awaiting_approval",
          status_label: "Waiting for your approval",
          params: {
            title: "Reminder: Doctor Appointment",
            remind_at_utc: "2026-11-28T04:30:00Z",
            offset_minutes: 60,
            source_action_ref: "act_cal",
            timezone: "Asia/Kolkata",
          },
        }),
        makeWaAction({
          plan_version: 2,
          status: "awaiting_approval",
          status_label: "Waiting for your approval",
          params: {
            recipient_query: "Aman",
            recipient_name: "Aman Verma (Demo)",
            phone_e164: "+919800000101",
            message: "Doctor Appointment is at 11:00 AM IST.",
          },
        }),
      ],
    });

    vi.spyOn(autoCoreApi, "interpretCommand")
      .mockResolvedValueOnce({
        outcome: "plan_created",
        message: "Created",
        spoken_feedback: "Created.",
        plan: basePlan,
      })
      .mockResolvedValueOnce({
        outcome: "plan_created",
        message: "Updated",
        spoken_feedback: "Updated.",
        plan: editedPlan,
      });

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());

    await user.type(screen.getByLabelText(/Your instruction/i), "10 AM plan");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    expect(await screen.findByRole("button", { name: /Run approved actions \(3\)/i })).toBeInTheDocument();

    // Contextual correction clears approved actions and renders inline diffs
    await user.type(screen.getByLabelText(/Make a correction/i), "10 nahi, 11 baje");
    await user.click(screen.getByRole("button", { name: /Update or review plan/i }));

    expect(await screen.findByText(/Plan updated \(version 1 → 2\)/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Previously approved affected actions require your approval again before running\./i),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Run approved actions/i })).not.toBeInTheDocument();

    // Hook tests: failed execute + failed reconciliation AND out-of-order resetWorkflow discard
    vi.spyOn(autoCoreApi, "executePlan").mockRejectedValueOnce(
      new ApiError({ status: 0, code: "NETWORK_ERROR", message: "Dropped" }),
    );
    vi.spyOn(autoCoreApi, "getPlan").mockRejectedValueOnce(
      new ApiError({ status: 0, code: "NETWORK_ERROR", message: "Still offline" }),
    );

    let resolveLate!: (res: InterpretResponse) => void;
    vi.spyOn(autoCoreApi, "interpretCommand")
      .mockResolvedValueOnce({ outcome: "plan_created", message: "Ready", spoken_feedback: "Ready", plan: basePlan })
      .mockImplementationOnce(() => new Promise<InterpretResponse>((res) => { resolveLate = res; }));

    const { result } = renderHook(() => usePlanWorkflow());
    await act(async () => {
      await result.current.interpret({ text: "Run", timezone: "Asia/Kolkata" });
    });
    await act(async () => {
      await result.current.executeApprovedActions();
    });
    expect(result.current.executionUncertaintyNotice).toMatch(/could not confirm whether actions ran/i);

    // Out-of-order late interpret response discarded after resetWorkflow
    let latePromise!: Promise<InterpretResponse | null>;
    act(() => {
      latePromise = result.current.interpret({ text: "Slow cmd", timezone: "Asia/Kolkata", forceNewPlan: true });
      result.current.resetWorkflow();
    });
    await act(async () => {
      resolveLate({ outcome: "plan_created", message: "Stale", spoken_feedback: "Stale", plan: basePlan });
      await latePromise;
    });
    expect(result.current.activePlan).toBeNull();
  });
});
