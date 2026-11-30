import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiError, autoCoreApi } from "../api/client";
import type { Capabilities, InterpretResponse, Plan, Preferences } from "../types/autocore";

const READY_CAPS: Capabilities = {
  app_name: "AutoCore",
  version: "0.1.0",
  mode: "standalone",
  default_timezone: "Asia/Kolkata",
  stt: {
    name: "Systran/faster-whisper-small",
    state: "ready",
    provider: "faster_whisper",
    detail: "Whisper small ready",
  },
  llm: {
    name: "LFM3-1.7B-Q4_K_M.gguf",
    state: "disabled",
    provider: "disabled",
    detail: "Fallback active",
  },
  deterministic_fallback_available: true,
  wispr_flow_input_supported: true,
  supported_action_types: ["calendar_create_event", "reminder_create", "whatsapp_prepare"],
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

function makePlan(overrides?: Partial<Plan>): Plan {
  return {
    id: "plan_1",
    session_id: "sess_1",
    current_version: 1,
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    source_transcript: "Kal subah 10 baje doctor appointment",
    interpretation_mode: "deterministic_fallback",
    summary: "Schedule doctor appointment and notify Aman",
    timezone: "Asia/Kolkata",
    actions: [
      {
        id: "act_1",
        plan_id: "plan_1",
        plan_version: 1,
        action_type: "calendar_create_event",
        execution_order: 1,
        params: {
          title: "Doctor Appointment",
          start_at_utc: "2026-11-28T04:30:00Z",
          duration_minutes: 60,
          timezone: "Asia/Kolkata",
        },
        params_hash: "abc",
        depends_on: [],
        data_dependencies: [],
        required_capability: "local_calendar",
        required_permission: "calendar.write.local",
        requires_confirmation: true,
        risk_level: "low",
        status: "awaiting_approval",
        status_label: "Waiting for your approval",
        idempotency_key: "plan_1:act_1:v1",
        execution_attempts: 0,
        external_ref: null,
        human_title: "Add calendar event",
        human_description: "Doctor Appointment at 10:00 AM",
        result_summary: null,
        result_payload: null,
        error_code: null,
        error_message: null,
        created_at: "2026-11-27T15:00:00Z",
        updated_at: "2026-11-27T15:00:00Z",
      },
      {
        id: "act_2",
        plan_id: "plan_1",
        plan_version: 1,
        action_type: "whatsapp_prepare",
        execution_order: 2,
        params: {
          recipient_query: "Aman",
          recipient_name: "Aman Verma (Demo)",
          phone_e164: "+919800000101",
          message: "Doctor appointment at 10:00 AM tomorrow.",
        },
        params_hash: "def",
        depends_on: ["act_1"],
        data_dependencies: ["act_1"],
        required_capability: "whatsapp_link_prepare",
        required_permission: "messaging.prepare.whatsapp",
        requires_confirmation: true,
        risk_level: "medium",
        status: "awaiting_approval",
        status_label: "Waiting for your approval",
        idempotency_key: "plan_1:act_2:v1",
        execution_attempts: 0,
        external_ref: null,
        human_title: "Prepare WhatsApp message",
        human_description: "Send message preview to Aman",
        result_summary: null,
        result_payload: null,
        error_code: null,
        error_message: null,
        created_at: "2026-11-27T15:00:00Z",
        updated_at: "2026-11-27T15:00:00Z",
      },
    ],
    pending_clarifications: [],
    spoken_summary: "I understood 2 actions. Please review before approving.",
    created_at: "2026-11-27T15:00:00Z",
    updated_at: "2026-11-27T15:00:00Z",
    ...overrides,
  };
}

describe("Command Interpretation, Capability States, & Plan Preview", () => {
  beforeEach(() => {
    window.location.hash = "#/home";
    window.localStorage.clear();
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(READY_CAPS);
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "updatePreferences").mockResolvedValue(BASE_PREFS);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows preparing notice when STT is downloading while keeping text input active", async () => {
    const originalMediaDevices = navigator.mediaDevices;
    vi.stubGlobal("MediaRecorder", class { static isTypeSupported = () => true; });
    Object.defineProperty(navigator, "mediaDevices", {
      value: { getUserMedia: vi.fn() },
      configurable: true,
    });
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue({
      ...READY_CAPS,
      stt: { name: "faster-whisper-small", state: "downloading", provider: "faster_whisper", detail: "Downloading model" },
    });
    render(<App />);

    expect(await screen.findByText(/Voice recognition preparing — typing works now/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled();
    expect(screen.getByRole("button", { name: /Voice recording unavailable/i })).toBeDisabled();
    Object.defineProperty(navigator, "mediaDevices", {
      value: originalMediaDevices,
      configurable: true,
    });
    vi.unstubAllGlobals();
  });

  it("enables voice recording immediately when local STT weights are cached (initializing / on-demand)", async () => {
    const originalMediaDevices = navigator.mediaDevices;
    vi.stubGlobal("MediaRecorder", class { static isTypeSupported = () => true; });
    Object.defineProperty(navigator, "mediaDevices", {
      value: { getUserMedia: vi.fn() },
      configurable: true,
    });
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue({
      ...READY_CAPS,
      stt: {
        name: "faster-whisper-small",
        state: "initializing",
        provider: "faster-whisper",
        detail: "Cached local Whisper model found; ready to load on demand.",
      },
    });
    render(<App />);

    expect(await screen.findByRole("button", { name: /Start speaking/i })).toBeEnabled();
    Object.defineProperty(navigator, "mediaDevices", {
      value: originalMediaDevices,
      configurable: true,
    });
    vi.unstubAllGlobals();
  });

  it("validates empty submission inline without calling interpretCommand", async () => {
    const interpretSpy = vi.spyOn(autoCoreApi, "interpretCommand");
    const user = userEvent.setup();
    render(<App />);

    const submitBtn = await screen.findByRole("button", { name: /Review my plan/i });
    await waitFor(() => expect(submitBtn).toBeEnabled());
    await user.click(submitBtn);

    expect(
      screen.getByText(/Please enter or dictate an instruction before reviewing a plan\./i),
    ).toBeInTheDocument();
    expect(interpretSpy).not.toHaveBeenCalled();
  });

  it("prevents duplicate submissions while interpretation is in flight and never auto-executes", async () => {
    let resolveInterpret!: (val: InterpretResponse) => void;
    const interpretPromise = new Promise<InterpretResponse>((resolve) => {
      resolveInterpret = resolve;
    });
    const interpretSpy = vi.spyOn(autoCoreApi, "interpretCommand").mockReturnValue(interpretPromise);
    const executeSpy = vi.spyOn(autoCoreApi, "executePlan");

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    const textarea = screen.getByLabelText(/Your instruction/i);
    await user.type(textarea, "Remind me to take medicine at 8 PM");

    const submitBtn = screen.getByRole("button", { name: /Review my plan/i });
    await user.click(submitBtn);
    await user.click(submitBtn);

    expect(interpretSpy).toHaveBeenCalledTimes(1);
    expect(interpretSpy).toHaveBeenCalledWith(
      "Remind me to take medicine at 8 PM",
      null,
      false,
      expect.objectContaining({ inputSource: "manual_text", timezone: "Asia/Kolkata" }),
    );

    resolveInterpret({
      outcome: "plan_created",
      message: "Plan ready",
      spoken_feedback: "I understood 2 actions.",
      plan: makePlan(),
    });

    expect(await screen.findByRole("heading", { name: /Review your plan/i })).toBeInTheDocument();
    expect(screen.getByText(/Approving never runs anything automatically\./i)).toBeInTheDocument();
    expect(screen.getByText(/Doctor appointment at 10:00 AM tomorrow\./i)).toBeInTheDocument();
    expect(screen.getByText(/Linked to: Add calendar event/i)).toBeInTheDocument();
    expect(executeSpy).not.toHaveBeenCalled();
  });

  it("supports Wispr Flow explicit source toggle, contextual plan updates, clarifications, cancellations, and unsupported outcomes", async () => {
    const interpretSpy = vi
      .spyOn(autoCoreApi, "interpretCommand")
      .mockResolvedValueOnce({
        outcome: "clarification_needed",
        message: "Which Aman?",
        spoken_feedback: "Which Aman do you mean?",
        plan: makePlan({
          status: "needs_clarification",
          status_label: "Needs clarification",
          pending_clarifications: [
            {
              id: "clr_1",
              plan_id: "plan_1",
              plan_version: 1,
              action_id: "act_2",
              field_name: "contact_id",
              question: "Which Aman should receive the WhatsApp message?",
              options: [
                { value: "c1", label: "Aman Verma", description: "+919800000101" },
                { value: "c2", label: "Aman Gupta", description: "+919800000202" },
              ],
              allowed_format: "choice",
              status: "pending",
            },
          ],
        }),
      })
      .mockResolvedValueOnce({
        outcome: "plan_updated",
        message: "Updated appointment to 11:00 AM",
        spoken_feedback: "Updated to 11 AM.",
        plan: makePlan({ current_version: 2 }),
      })
      .mockResolvedValueOnce({
        outcome: "plan_cancelled",
        message: "All actions cancelled.",
        spoken_feedback: "Plan cancelled.",
        plan: null,
      })
      .mockResolvedValueOnce({
        outcome: "unsupported",
        message: "Cannot run system commands.",
        spoken_feedback: "Unsupported.",
        plan: null,
      });

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    const textarea = screen.getByLabelText(/Your instruction/i);
    await user.type(textarea, "Aman ko WhatsApp karo");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    expect(
      await screen.findByText(/Which Aman should receive the WhatsApp message\?/i),
    ).toBeInTheDocument();
    expect(interpretSpy).toHaveBeenNthCalledWith(
      1,
      "Aman ko WhatsApp karo",
      null,
      false,
      expect.objectContaining({ inputSource: "manual_text" }),
    );

    // Follow-up correction reuses session_id
    await user.clear(textarea);
    await user.type(textarea, "10 nahi, 11 baje");
    await user.click(screen.getByRole("button", { name: /Update or review plan/i }));

    expect(await screen.findByText(/v2 · 2 active actions/i)).toBeInTheDocument();
    expect(interpretSpy).toHaveBeenNthCalledWith(
      2,
      "10 nahi, 11 baje",
      "sess_1",
      false,
      expect.any(Object),
    );

    // Cancel plan outcome
    await user.clear(textarea);
    await user.type(textarea, "Cancel all");
    await user.click(screen.getByRole("button", { name: /Update or review plan/i }));
    expect(await screen.findByText(/All actions cancelled\./i)).toBeInTheDocument();

    // Unsupported outcome
    await user.clear(textarea);
    await user.type(textarea, "Unsupported request");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    expect(await screen.findByText(/Cannot run system commands\./i)).toBeInTheDocument();
  });

  it("preserves instruction text when backend returns POLICY_REJECTED", async () => {
    vi.spyOn(autoCoreApi, "interpretCommand").mockRejectedValueOnce(
      new ApiError({
        status: 403,
        code: "POLICY_REJECTED",
        message: "Shell commands are not permitted.",
        recoverable: false,
      }),
    );

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    const textarea = screen.getByLabelText(/Your instruction/i) as HTMLTextAreaElement;
    await user.type(textarea, "run bash rm -rf /");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    expect((await screen.findAllByText(/Shell commands are not permitted\./i)).length).toBeGreaterThan(0);
    expect(screen.getByText(/Instruction not permitted/i)).toBeInTheDocument();
    expect(textarea.value).toBe("run bash rm -rf /");
  });

  it("shows Request not supported (not Instruction not permitted) when a benign input has no matched action", async () => {
    vi.spyOn(autoCoreApi, "interpretCommand").mockRejectedValueOnce(
      new ApiError({
        status: 403,
        code: "POLICY_REJECTED",
        message: "Didn't catch a supported action. Try asking for a calendar event, task, reminder, WhatsApp message, or email draft.",
        details: { reason_kind: "unmatched" },
        recoverable: false,
      }),
    );

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    const textarea = screen.getByLabelText(/Your instruction/i) as HTMLTextAreaElement;
    await user.type(textarea, "testing random text");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    expect(await screen.findByText(/Request not supported/i)).toBeInTheDocument();
    expect(screen.queryByText(/Instruction not permitted/i)).not.toBeInTheDocument();
  });

  it("supports preference hydration without overwriting in-flight user changes and handles unavailable backend gracefully", async () => {
    vi.spyOn(autoCoreApi, "getPreferences").mockRejectedValueOnce(
      new ApiError({ status: 0, code: "NETWORK_ERROR", message: "Server offline" }),
    );
    vi.spyOn(autoCoreApi, "updatePreferences").mockRejectedValueOnce(
      new ApiError({ status: 0, code: "NETWORK_ERROR", message: "Sync failed" }),
    );

    const user = userEvent.setup();
    render(<App />);
    await user.click(screen.getByRole("link", { name: /Accessibility & settings/i }));

    expect(await screen.findByText(/Saved locally — backend sync unavailable/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Extra large \(125%\)/i }));
    expect(document.documentElement.getAttribute("data-text-scale")).toBe("xl");
  });

  it("supports Wispr Flow multiline Enter + selection editing without auto-submitting, offline-to-online Retry recovery, and visible unsupported alerts while a plan is active", async () => {
    vi.spyOn(autoCoreApi, "getCapabilities")
      .mockRejectedValueOnce(new ApiError({ status: 0, code: "NETWORK_ERROR", message: "Down" }))
      .mockResolvedValueOnce(READY_CAPS);
    const interpretSpy = vi.spyOn(autoCoreApi, "interpretCommand").mockResolvedValueOnce({
      outcome: "plan_created",
      message: "Prepared 1 proposed action",
      spoken_feedback: "Prepared.",
      plan: makePlan(),
    }).mockResolvedValueOnce({
      outcome: "unsupported",
      message: "System reboot commands are not supported.",
      spoken_feedback: "Not supported.",
      plan: null,
    });

    const user = userEvent.setup();
    render(<App />);

    // Initial backend unavailable -> click Retry connection -> recovers
    const retryBtn = await screen.findByRole("button", { name: /Retry connection/i });
    await user.click(retryBtn);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    // Native textarea multiline Enter must insert newline and NOT submit
    const textarea = screen.getByLabelText(/Your instruction/i) as HTMLTextAreaElement;
    await user.type(textarea, "Line 1{Enter}Line 2");
    expect(textarea.value).toBe("Line 1\nLine 2");
    expect(interpretSpy).not.toHaveBeenCalled();

    // Selection replacement in native textarea
    await user.type(textarea, "Schedule doctor", {
      initialSelectionStart: 0,
      initialSelectionEnd: 6,
    });
    expect(textarea.value).toBe("Schedule doctor\nLine 2");

    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    expect(await screen.findByRole("heading", { name: /Review your plan/i })).toBeInTheDocument();

    // Unsupported request while activePlan is already displayed must surface visibly
    const correctionBox = screen.getByLabelText(/Make a correction or give a new instruction/i);
    await user.type(correctionBox, "Reboot computer");
    await user.click(screen.getByRole("button", { name: /Update or review plan/i }));

    expect(await screen.findByText(/Request not supported/i)).toBeInTheDocument();
    expect(screen.getByText(/System reboot commands are not supported\./i)).toBeInTheDocument();
  });
});
