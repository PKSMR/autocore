import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, autoCoreApi } from "../api/client";
import { AccessibilityProvider } from "../context/AccessibilityContext";
import { HistoryView } from "../features/routes/HistoryView";
import type { CommunicationDraft, Plan, Preferences } from "../types/autocore";

const BASE_PREFS: Preferences = {
  timezone: "Asia/Kolkata",
  preferred_language: "auto",
  tts_enabled: false,
  text_scale: "normal",
  reduced_motion: false,
  demo_mode_enabled: true,
};

function makePlan(index: number, overrides?: Partial<Plan>): Plan {
  const id = `plan_${index}`;
  return {
    id,
    session_id: `sess_${index}`,
    current_version: 1,
    status: "awaiting_user_action",
    status_label: "Prepared — awaiting your action",
    source_transcript: `Instruction ${index}: Kal 10 baje meeting aur Aman ko WhatsApp`,
    interpretation_mode: "deterministic_fallback",
    summary: `Plan summary ${index}`,
    timezone: "Asia/Kolkata",
    actions: [
      {
        id: `act_${index}_1`,
        plan_id: id,
        plan_version: 1,
        action_type: "calendar_create_event",
        execution_order: 1,
        params: {
          title: `Meeting ${index}`,
          start_at_utc: "2026-11-28T04:30:00Z",
          duration_minutes: 60,
          timezone: "Asia/Kolkata",
        },
        params_hash: `hash_${index}_1`,
        depends_on: [],
        data_dependencies: [],
        required_capability: "local_calendar",
        required_permission: "calendar.write.local",
        requires_confirmation: true,
        risk_level: "low",
        status: "completed",
        status_label: "Saved locally",
        idempotency_key: `${id}:act_${index}_1:v1`,
        execution_attempts: 1,
        external_ref: `evt_${index}`,
        human_title: "Add calendar event",
        human_description: `Meeting ${index} at 10:00 AM`,
        result_summary: `Saved Meeting ${index} in local calendar.`,
        result_payload: {
          event_id: `evt_${index}`,
          start_at_utc: "2026-11-28T04:30:00Z",
          ics_export_url: `/api/v1/calendar/events/evt_${index}/ics`,
        },
        error_code: null,
        error_message: null,
        created_at: "2026-11-27T10:00:00Z",
        updated_at: "2026-11-27T10:05:00Z",
      },
      {
        id: `act_${index}_2`,
        plan_id: id,
        plan_version: 1,
        action_type: "whatsapp_prepare",
        execution_order: 2,
        params: {
          recipient_query: "Aman",
          recipient_name: "Aman Verma (Demo)",
          phone_e164: "+919800000101",
          message: `Meeting ${index} is set for 10:00 AM.`,
        },
        params_hash: `hash_${index}_2`,
        depends_on: [`act_${index}_1`],
        data_dependencies: [`act_${index}_1`],
        required_capability: "whatsapp_link_prepare",
        required_permission: "messaging.prepare.whatsapp",
        requires_confirmation: true,
        risk_level: "medium",
        status: "awaiting_user_action",
        status_label: "Prepared — awaiting your action",
        idempotency_key: `${id}:act_${index}_2:v1`,
        execution_attempts: 1,
        external_ref: `draft_wa_${index}`,
        human_title: "Prepare WhatsApp message",
        human_description: "Send message preview to Aman Verma (Demo)",
        result_summary: "WhatsApp message prepared. Open WhatsApp to send.",
        result_payload: {
          draft_id: `draft_wa_${index}`,
          channel: "whatsapp",
          recipient_name: "Aman Verma (Demo)",
          recipient_phone: "+919800000101",
          message: `Meeting ${index} is set for 10:00 AM.`,
          whatsapp_url: "https://wa.me/919800000101?text=Meeting",
        },
        error_code: null,
        error_message: null,
        created_at: "2026-11-27T10:00:00Z",
        updated_at: "2026-11-27T10:05:00Z",
      },
      {
        id: `act_${index}_cancelled`,
        plan_id: id,
        plan_version: 1,
        action_type: "reminder_create",
        execution_order: 3,
        params: {
          title: "Cancelled reminder",
          remind_at_utc: "2026-11-28T03:30:00Z",
          timezone: "Asia/Kolkata",
        },
        params_hash: `hash_${index}_3`,
        depends_on: [],
        data_dependencies: [],
        required_capability: "local_reminders",
        required_permission: "reminders.write.local",
        requires_confirmation: true,
        risk_level: "low",
        status: "cancelled",
        status_label: "Removed",
        idempotency_key: `${id}:act_${index}_cancelled:v1`,
        execution_attempts: 0,
        external_ref: null,
        human_title: "Removed reminder",
        human_description: "Removed before approval",
        result_summary: null,
        result_payload: null,
        error_code: null,
        error_message: null,
        created_at: "2026-11-27T10:00:00Z",
        updated_at: "2026-11-27T10:05:00Z",
      },
    ],
    pending_clarifications: [],
    spoken_summary: `Plan ${index} ready.`,
    created_at: "2026-11-27T10:00:00Z",
    updated_at: "2026-11-27T10:05:00Z",
    ...overrides,
  };
}

function makeDrafts(): CommunicationDraft[] {
  return [
    {
      id: "draft_wa_1",
      action_id: "act_1_2",
      channel: "whatsapp",
      contact_id: "contact_1",
      recipient_name: "Aman Verma (Demo)",
      recipient_address: "+919800000101",
      subject: null,
      body: "Hi Aman, our doctor visit is scheduled for 11:00 AM.",
      action_url: "https://wa.me/919800000101?text=Hi%20Aman",
      status: "prepared",
      created_at: "2026-11-27T11:00:00Z",
    },
    {
      id: "draft_email_1",
      action_id: "act_2_2",
      channel: "email",
      contact_id: "contact_2",
      recipient_name: "Dr. Priya Sharma (Demo)",
      recipient_address: "priya.sharma@example.test",
      subject: "Appointment confirmation",
      body: "Confirming tomorrow's checkup at 11:00 AM.",
      action_url: "mailto:priya.sharma@example.test?subject=Appointment%20confirmation",
      status: "prepared",
      created_at: "2026-11-27T11:30:00Z",
    },
    {
      id: "draft_unsafe_1",
      action_id: "act_3_2",
      channel: "whatsapp",
      contact_id: null,
      recipient_name: "Unsafe Link Contact",
      recipient_address: "+919800000199",
      subject: null,
      body: "Fallback copy body when URL is unsafe.",
      action_url: "javascript:alert(1)",
      status: "prepared",
      created_at: "2026-11-27T12:00:00Z",
    },
  ];
}

function renderHistory(props?: {
  onBackHome?: () => void;
  hasActivePlan?: boolean;
  onHistoryCleared?: () => void;
}) {
  const onBackHome = props?.onBackHome ?? vi.fn();
  return {
    onBackHome,
    ...render(
      <AccessibilityProvider>
        <HistoryView
          onBackHome={onBackHome}
          hasActivePlan={props?.hasActivePlan}
          onHistoryCleared={props?.onHistoryCleared}
        />
      </AccessibilityProvider>,
    ),
  };
}

describe("HistoryView", () => {
  beforeEach(() => {
    window.localStorage.clear();
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders chronological plans, active action counts, and paginates with Load more", async () => {
    const user = userEvent.setup();
    const firstPage = Array.from({ length: 10 }, (_, idx) => makePlan(idx + 1));
    const secondPage = [makePlan(11), makePlan(12)];

    const getHistorySpy = vi
      .spyOn(autoCoreApi, "getHistory")
      .mockResolvedValueOnce(firstPage)
      .mockResolvedValueOnce(secondPage);
    vi.spyOn(autoCoreApi, "listDrafts").mockResolvedValue([]);

    renderHistory();

    expect(await screen.findByText("Plan summary 1")).toBeInTheDocument();
    expect(screen.getByText("Plan summary 10")).toBeInTheDocument();
    expect(screen.getByText("Instruction 1: Kal 10 baje meeting aur Aman ko WhatsApp")).toBeInTheDocument();
    // 2 active actions per plan (the 3rd action is cancelled and excluded)
    expect(screen.getAllByText("2 active actions")).toHaveLength(10);

    expect(getHistorySpy).toHaveBeenCalledWith(10, 0, expect.any(AbortSignal));

    const loadMoreBtn = screen.getByRole("button", { name: "Load more" });
    await user.click(loadMoreBtn);

    expect(await screen.findByText("Plan summary 11")).toBeInTheDocument();
    expect(screen.getByText("Plan summary 12")).toBeInTheDocument();
    expect(getHistorySpy).toHaveBeenLastCalledWith(10, 10, expect.any(AbortSignal));

    // Second page had < 10 items, so Load more should now be hidden
    await waitFor(() => {
      expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
    });
  });

  it("refreshes plan history and prepared drafts when Refresh is clicked", async () => {
    const user = userEvent.setup();
    const getHistorySpy = vi
      .spyOn(autoCoreApi, "getHistory")
      .mockResolvedValueOnce([makePlan(1)])
      .mockResolvedValueOnce([makePlan(2), makePlan(1)]);
    const listDraftsSpy = vi
      .spyOn(autoCoreApi, "listDrafts")
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce(makeDrafts());

    renderHistory();

    expect(await screen.findByText("Plan summary 1")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Refresh" }));

    expect(await screen.findByText("Plan summary 2")).toBeInTheDocument();
    expect(await screen.findByText("Aman Verma (Demo)")).toBeInTheDocument();
    expect(getHistorySpy).toHaveBeenCalledTimes(2);
    expect(listDraftsSpy).toHaveBeenCalledTimes(2);
  });

  it("inspects plan details in read-only mode without mutation buttons and enforces truthful draft/link rendering", async () => {
    const user = userEvent.setup();
    const detailedPlan = makePlan(1, {
      actions: [
        ...makePlan(1).actions,
        {
          id: "act_1_email",
          plan_id: "plan_1",
          plan_version: 1,
          action_type: "email_draft",
          execution_order: 4,
          params: {
            recipient_query: "Priya",
            recipient_name: "Dr. Priya Sharma (Demo)",
            recipient_email: "priya@example.test",
            subject: "Reschedule request",
            body: "Could we move the appointment to 11 AM?",
          },
          params_hash: "hash_email",
          depends_on: [],
          data_dependencies: [],
          required_capability: "email_draft_prepare",
          required_permission: "messaging.prepare.email",
          requires_confirmation: true,
          risk_level: "medium",
          status: "awaiting_user_action",
          status_label: "Prepared — awaiting your action",
          idempotency_key: "plan_1:act_1_email:v1",
          execution_attempts: 1,
          external_ref: "draft_email_1",
          human_title: "Prepare email draft",
          human_description: "Email Dr. Priya Sharma (Demo)",
          result_summary: "Email draft prepared locally.",
          result_payload: {
            draft_id: "draft_email_1",
            channel: "email",
            recipient_name: "Dr. Priya Sharma (Demo)",
            recipient_email: "priya@example.test",
            subject: "Reschedule request",
            body: "Could we move the appointment to 11 AM?",
            mailto_url: "mailto:priya@example.test?subject=Reschedule%20request",
            copy_required: false,
          },
          error_code: null,
          error_message: null,
          created_at: "2026-11-27T10:00:00Z",
          updated_at: "2026-11-27T10:05:00Z",
        },
        {
          id: "act_1_failed",
          plan_id: "plan_1",
          plan_version: 1,
          action_type: "task_create",
          execution_order: 5,
          params: { title: "Buy medicine" },
          params_hash: "hash_fail",
          depends_on: [],
          data_dependencies: [],
          required_capability: "local_tasks",
          required_permission: "tasks.write.local",
          requires_confirmation: true,
          risk_level: "low",
          status: "failed",
          status_label: "Failed",
          idempotency_key: "plan_1:act_1_failed:v1",
          execution_attempts: 1,
          external_ref: null,
          human_title: "Add task",
          human_description: "Buy medicine",
          result_summary: "Could not save task.",
          result_payload: null,
          error_code: "TASK_ERROR",
          error_message: "Database busy",
          created_at: "2026-11-27T10:00:00Z",
          updated_at: "2026-11-27T10:05:00Z",
        },
      ],
    });

    vi.spyOn(autoCoreApi, "getHistory").mockResolvedValue([makePlan(1)]);
    vi.spyOn(autoCoreApi, "listDrafts").mockResolvedValue([]);
    const getPlanSpy = vi.spyOn(autoCoreApi, "getPlan").mockResolvedValue(detailedPlan);

    renderHistory();

    await screen.findByText("Plan summary 1");
    await user.click(screen.getByRole("button", { name: "Inspect details" }));

    expect(getPlanSpy).toHaveBeenCalledWith("plan_1", expect.any(AbortSignal));

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Add calendar event")).toBeInTheDocument();
    expect(within(dialog).getByText("Saved Meeting 1 in local calendar.")).toBeInTheDocument();

    const icsLink = within(dialog).getByRole("link", { name: /Download \.ics calendar file/i });
    expect(icsLink).toHaveAttribute("href", "/api/v1/calendar/events/evt_1/ics");

    expect(within(dialog).getByText(/sent this WhatsApp message/i)).toBeInTheDocument();
    expect(within(dialog).getByText(/sent this email/i)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: /Open WhatsApp/i })).toHaveAttribute(
      "href",
      "https://wa.me/919800000101?text=Meeting",
    );
    expect(within(dialog).getByRole("link", { name: /Open email draft/i })).toHaveAttribute(
      "href",
      "mailto:priya@example.test?subject=Reschedule%20request",
    );
    expect(within(dialog).getByText("Database busy")).toBeInTheDocument();

    // Strictly read-only: no Approve, Execute, Edit, Remove, or Retry controls anywhere
    for (const forbidden of [/approve/i, /execute/i, /\bedit\b/i, /\bremove\b/i, /retry/i]) {
      expect(screen.queryByRole("button", { name: forbidden })).not.toBeInTheDocument();
    }

    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("lists prepared communication drafts, filters unsafe URLs, and handles clipboard copy + fallback", async () => {
    const user = userEvent.setup();
    vi.spyOn(autoCoreApi, "getHistory").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "listDrafts").mockResolvedValue(makeDrafts());

    const writeTextMock = vi
      .fn()
      .mockResolvedValueOnce(undefined)
      .mockRejectedValueOnce(new Error("Clipboard permission denied"));
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    renderHistory();

    expect(
      await screen.findByRole("heading", { name: "Prepared communication drafts" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Aman Verma (Demo)")).toBeInTheDocument();
    expect(screen.getByText("+919800000101")).toBeInTheDocument();
    expect(screen.getByText("Dr. Priya Sharma (Demo)")).toBeInTheDocument();
    expect(screen.getByText(/Appointment confirmation/)).toBeInTheDocument();

    // Never claim Sent; always Prepared — awaiting your action
    expect(screen.getAllByText("Prepared — awaiting your action")).toHaveLength(3);
    expect(screen.queryByText(/^Sent$/i)).not.toBeInTheDocument();

    // Safe external links present; unsafe javascript: URL filtered out
    const whatsappLinks = screen.getAllByRole("link", { name: /Open WhatsApp/i });
    expect(whatsappLinks).toHaveLength(1);
    expect(whatsappLinks[0]).toHaveAttribute(
      "href",
      "https://wa.me/919800000101?text=Hi%20Aman",
    );

    const emailLink = screen.getByRole("link", { name: /Open email draft/i });
    expect(emailLink).toHaveAttribute(
      "href",
      "mailto:priya.sharma@example.test?subject=Appointment%20confirmation",
    );

    const copyButtons = screen.getAllByRole("button", { name: "Copy text" });
    await user.click(copyButtons[0]);
    expect(writeTextMock).toHaveBeenCalledWith(
      "Hi Aman, our doctor visit is scheduled for 11:00 AM.",
    );
    expect(await screen.findByText("Copied")).toBeInTheDocument();

    // Second click rejects -> graceful fallback notice
    await user.click(copyButtons[1]);
    expect(writeTextMock).toHaveBeenCalledWith(
      "Subject: Appointment confirmation\n\nConfirming tomorrow's checkup at 11:00 AM.",
    );
    expect(
      await screen.findByText(/Could not copy automatically — select and copy the text above/i),
    ).toBeInTheDocument();
  });

  it("opens clear local history confirmation, warns about active Home plan when true, and reconciles on confirm", async () => {
    const user = userEvent.setup();
    const onHistoryCleared = vi.fn();

    vi.spyOn(autoCoreApi, "getHistory").mockResolvedValue([makePlan(1)]);
    vi.spyOn(autoCoreApi, "listDrafts").mockResolvedValue([]);
    const clearSpy = vi.spyOn(autoCoreApi, "clearHistory").mockResolvedValue({
      deleted_plans: 1,
      notice: "Deleted 1 local plan. Calendar events, reminders, tasks, and drafts were kept.",
    });

    renderHistory({ hasActivePlan: true, onHistoryCleared });

    await screen.findByText("Plan summary 1");
    await user.click(screen.getByRole("button", { name: "Clear local history" }));

    const dialog = await screen.findByRole("dialog", { name: /Clear all local plan history\?/i });
    expect(
      within(dialog).getByText(/saved calendar events, reminders, tasks, and prepared communication drafts are not deleted/i),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText(/previously executed actions cannot be reversed or unsent/i),
    ).toBeInTheDocument();
    expect(within(dialog).getByText(/Active Home plan will also be cleared/i)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "Confirm clear history" }));

    expect(clearSpy).toHaveBeenCalledTimes(1);
    expect(
      await screen.findByText(
        "Deleted 1 local plan. Calendar events, reminders, tasks, and drafts were kept.",
      ),
    ).toBeInTheDocument();
    expect(onHistoryCleared).toHaveBeenCalledTimes(1);
    expect(screen.queryByText("Plan summary 1")).not.toBeInTheDocument();
    expect(screen.getByText("No local plan history yet")).toBeInTheDocument();
  });

  it("does not show active-plan warning when hasActivePlan is false", async () => {
    const user = userEvent.setup();
    vi.spyOn(autoCoreApi, "getHistory").mockResolvedValue([makePlan(1)]);
    vi.spyOn(autoCoreApi, "listDrafts").mockResolvedValue([]);

    renderHistory({ hasActivePlan: false });

    await screen.findByText("Plan summary 1");
    await user.click(screen.getByRole("button", { name: "Clear local history" }));

    const dialog = await screen.findByRole("dialog", { name: /Clear all local plan history\?/i });
    expect(within(dialog).queryByText(/Active Home plan will also be cleared/i)).not.toBeInTheDocument();
  });

  it("handles empty and error states cleanly with retry recovery", async () => {
    const user = userEvent.setup();
    const onBackHome = vi.fn();

    const getHistorySpy = vi
      .spyOn(autoCoreApi, "getHistory")
      .mockRejectedValueOnce(
        new ApiError({
          status: 500,
          code: "HISTORY_ERROR",
          message: "Database read failed.",
          recoveryHint: "Try again in a moment.",
        }),
      )
      .mockResolvedValueOnce([]);

    const listDraftsSpy = vi
      .spyOn(autoCoreApi, "listDrafts")
      .mockRejectedValueOnce(
        new ApiError({
          status: 503,
          code: "DRAFTS_UNAVAILABLE",
          message: "Draft store temporarily unavailable.",
        }),
      )
      .mockResolvedValueOnce([]);

    renderHistory({ onBackHome });

    expect(await screen.findByText("Database read failed.")).toBeInTheDocument();
    expect(screen.getByText("Try again in a moment.")).toBeInTheDocument();
    expect(screen.getByText("Draft store temporarily unavailable.")).toBeInTheDocument();

    const retryButtons = screen.getAllByRole("button", { name: "Try again" });
    await user.click(retryButtons[0]);
    await user.click(retryButtons[1]);

    expect(await screen.findByText("No local plan history yet")).toBeInTheDocument();
    expect(await screen.findByText("No prepared drafts yet")).toBeInTheDocument();
    expect(getHistorySpy).toHaveBeenCalledTimes(2);
    expect(listDraftsSpy).toHaveBeenCalledTimes(2);

    await user.click(screen.getByRole("button", { name: "Return to Home" }));
    expect(onBackHome).toHaveBeenCalledTimes(1);
  });
});
