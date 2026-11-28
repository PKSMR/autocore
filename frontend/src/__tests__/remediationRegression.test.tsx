import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ApiError, autoCoreApi } from "../api/client";
import { ErrorBoundary } from "../components/ErrorBoundary";
import type { Capabilities, Plan, Preferences, ReminderItem } from "../types/autocore";

function makeCaps(): Capabilities {
  return {
    app_name: "AutoCore",
    version: "0.1.0",
    mode: "standalone",
    default_timezone: "Asia/Kolkata",
    stt: { name: "whisper-small", state: "ready", provider: "faster_whisper", detail: "Ready" },
    llm: { name: "LFM3", state: "ready", provider: "llama_server", detail: "Ready" },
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
    connectors: {
      local_calendar: {
        available: true,
        mode: "local",
        detail: "Local SQLite calendar ready.",
        supported_actions: ["calendar_create_event"],
      },
    },
  };
}

function makePrefs(overrides: Partial<Preferences> = {}): Preferences {
  return {
    timezone: "Asia/Kolkata",
    preferred_language: "auto",
    tts_enabled: false,
    text_scale: "normal",
    reduced_motion: false,
    demo_mode_enabled: true,
    ...overrides,
  };
}

function makePlan(overrides: Partial<Plan> = {}): Plan {
  return {
    id: "plan_reg",
    session_id: "sess_reg",
    current_version: 1,
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    source_transcript: "Tomorrow 10 AM meeting",
    interpretation_mode: "deterministic_fallback",
    summary: "Prepared 1 action",
    timezone: "Asia/Kolkata",
    actions: [
      {
        id: "act_wa_1",
        plan_id: "plan_reg",
        plan_version: 1,
        action_type: "whatsapp_prepare",
        execution_order: 0,
        params: {
          recipient_query: "Aman",
          contact_id: "cnt_1",
          recipient_name: "Aman Verma",
          phone_e164: "+919800000101",
          message: "Meeting scheduled for {datetime}.",
        },
        params_hash: "h_1",
        depends_on: [],
        data_dependencies: [],
        required_capability: "whatsapp_link_prepare",
        required_permission: "messaging.prepare.whatsapp",
        requires_confirmation: true,
        risk_level: "medium",
        status: "awaiting_approval",
        status_label: "Waiting for your approval",
        idempotency_key: "k_1",
        execution_attempts: 0,
        external_ref: null,
        human_title: "Prepare WhatsApp message for Aman Verma",
        human_description: "Draft scheduled for {datetime}.",
        result_summary: null,
        result_payload: null,
        error_code: null,
        error_message: null,
        created_at: "2026-11-28T05:00:00Z",
        updated_at: "2026-11-28T05:00:00Z",
      },
    ],
    pending_clarifications: [],
    spoken_summary: "1 action pending.",
    created_at: "2026-11-28T05:00:00Z",
    updated_at: "2026-11-28T05:00:00Z",
    ...overrides,
  };
}

describe("Frontend remediation regressions", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.location.hash = "#/home";
    vi.restoreAllMocks();
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(makeCaps());
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(makePrefs());
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "updatePreferences").mockResolvedValue(makePrefs());
  });

  it("renders accessible ErrorBoundary fallback and recovers cleanly on Return to Home", async () => {
    let shouldThrow = true;
    function CrashOnce() {
      if (shouldThrow) throw new Error("Simulated render crash");
      return <div>Recovered workspace</div>;
    }

    const spyErr = vi.spyOn(console, "error").mockImplementation(() => {});
    const user = userEvent.setup();
    render(
      <ErrorBoundary
        onResetHome={() => {
          shouldThrow = false;
        }}
      >
        <CrashOnce />
      </ErrorBoundary>,
    );

    expect(await screen.findByText(/AutoCore ran into a display error/i)).toBeInTheDocument();
    expect(screen.getByText(/Simulated render crash/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Return to Home/i }));
    expect(await screen.findByText("Recovered workspace")).toBeInTheDocument();
    spyErr.mockRestore();
  });

  it("replaces unresolved {datetime} tokens cleanly, shows 403 composer errors above fold with active plan, and prompts before discarding pending plan", async () => {
    vi.spyOn(autoCoreApi, "interpretCommand")
      .mockResolvedValueOnce({
        outcome: "plan_created",
        message: "Prepared 1 action",
        spoken_feedback: "Prepared 1 action",
        plan: makePlan(),
      })
      .mockRejectedValueOnce(
        new ApiError({
          status: 403,
          code: "POLICY_REJECTED",
          message: "Restricted command blocked by policy.",
        }),
      );

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    const box = screen.getByLabelText(/Your instruction/i);
    await user.type(box, "Tomorrow morning meeting and message Aman");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    expect(await screen.findAllByText(/\[date & time — pending clarification\]/i)).not.toHaveLength(0);
    expect(screen.queryByText(/\{datetime\}/)).not.toBeInTheDocument();

    // Submit rejected command while active plan is present -> visible alert right under composer
    await user.type(screen.getByLabelText(/Make a correction/i), "run bash rm -rf /");
    await user.click(screen.getByRole("button", { name: /Update or review plan/i }));
    expect(await screen.findByText(/Instruction not permitted/i)).toBeInTheDocument();
    expect(screen.getByText(/Restricted command blocked by policy\./i)).toBeInTheDocument();

    // Clicking Start new command on pending plan asks confirmation instead of silent loss
    await user.click(screen.getByRole("button", { name: /Start new command/i }));
    expect(await screen.findByRole("dialog", { name: /Start a new command\?/i })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Discard and start new/i }));
    expect(screen.queryByRole("heading", { name: /Review your plan/i })).not.toBeInTheDocument();
  });

  it("pushes offline local preference edits instead of overwriting them when Sync preferences is clicked", async () => {
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(makePrefs({ text_scale: "normal" }));
    const updateSpy = vi
      .spyOn(autoCoreApi, "updatePreferences")
      .mockRejectedValueOnce(
        new ApiError({ status: 0, code: "NETWORK_ERROR", message: "Backend offline" }),
      )
      .mockResolvedValueOnce(makePrefs({ text_scale: "xl" }));

    window.location.hash = "#/settings";
    const user = userEvent.setup();
    render(<App />);

    const xlBtn = await screen.findByRole("button", { name: /Extra large \(125%\)/i });
    await user.click(xlBtn);

    expect(await screen.findByText(/Local edits pending sync/i)).toBeInTheDocument();
    const pushBtn = screen.getByRole("button", { name: /Push local changes/i });
    await user.click(pushBtn);

    await waitFor(() => {
      expect(updateSpy).toHaveBeenLastCalledWith({ text_scale: "xl" });
    });
    expect(await screen.findByText(/Preferences synced with AutoCore/i)).toBeInTheDocument();
  });

  it("keeps role=status separate from interactive buttons in DueReminderBanner and validates phone strictly in ActionEditDialog", async () => {
    const dueItem: ReminderItem = {
      id: "rem_1",
      action_id: null,
      plan_id: null,
      linked_event_id: null,
      linked_task_id: null,
      title: "Take BP tablet",
      remind_at_utc: "2026-11-28T05:00:00Z",
      timezone: "Asia/Kolkata",
      offset_minutes: null,
      status: "scheduled",
      delivered_at: null,
      created_at: "2026-11-28T04:00:00Z",
    };
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([dueItem]);
    vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValue({
      outcome: "plan_created",
      message: "Prepared",
      spoken_feedback: "Prepared",
      plan: makePlan(),
    });

    const user = userEvent.setup();
    render(<App />);

    const ackBtn = await screen.findByRole("button", { name: "Acknowledge" });
    expect(ackBtn.closest('[role="status"]')).toBeNull();
    expect(
      screen
        .getAllByRole("status", { hidden: true })
        .some((el) => /1 due reminder:\s*Take BP tablet/i.test(el.textContent ?? "")),
    ).toBe(true);

    // Open ActionEditDialog on whatsapp_prepare -> invalid phone rejected cleanly
    await user.type(screen.getByLabelText(/Your instruction/i), "Message Aman");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    await user.click(await screen.findByRole("button", { name: /^Edit$/i }));

    const phoneInput = await screen.findByLabelText(/Phone number/i);
    await user.clear(phoneInput);
    await user.type(phoneInput, "12345678");
    await user.click(screen.getByRole("button", { name: /Save changes/i }));
    expect((await screen.findAllByText(/Enter a valid international number/i)).length).toBeGreaterThanOrEqual(1);
    expect(document.getElementById("autocore-app-shell")?.inert).toBe(true);
  });
});
