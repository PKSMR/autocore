import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { autoCoreApi } from "../api/client";
import { AccessibilityProvider } from "../context/AccessibilityContext";
import { CapabilitiesProvider } from "../context/CapabilitiesContext";
import { TemplatesPanel } from "../features/home/TemplatesPanel";
import type {
  CalendarCreateActionItem,
  Capabilities,
  DailyBriefingResponse,
  Plan,
  Preferences,
  TemplateResponse,
} from "../types/autocore";

const READY_CAPS: Capabilities = {
  app_name: "AutoCore",
  version: "0.2.0",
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
    state: "ready",
    provider: "llama_server",
    detail: "Local LLM ready",
  },
  deterministic_fallback_available: true,
  wispr_flow_input_supported: true,
  supported_action_types: [
    "calendar_create_event",
    "calendar_export_ics",
    "calendar_reschedule",
    "task_create",
    "task_complete",
    "reminder_create",
    "whatsapp_prepare",
    "email_draft",
  ],
  connectors: {},
};

function makePrefs(overrides: Partial<Preferences> = {}): Preferences {
  return {
    timezone: "Asia/Kolkata",
    preferred_language: "auto",
    tts_enabled: false,
    text_scale: "normal",
    reduced_motion: false,
    demo_mode_enabled: true,
    ui_language: "en",
    input_language: "auto",
    assisted_mode: false,
    onboarding_completed: true,
    default_reminder_offset_minutes: null,
    default_event_duration_minutes: 60,
    briefing_on_startup: false,
    ...overrides,
  };
}

function makePlanWithConflictAndExplanation(overrides: Partial<Plan> = {}): Plan {
  return {
    id: "plan_stage_b",
    session_id: "sess_stage_b",
    current_version: 1,
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    source_transcript: "Tomorrow 10 AM dentist",
    interpretation_mode: "deterministic_fallback",
    summary: "Schedule dentist appointment at 10 AM",
    timezone: "Asia/Kolkata",
    conflicts: [
      {
        action_id: "act_cal_1",
        action_type: "calendar_create_event",
        conflict_warning: "Overlaps with Morning Standup (10:00 AM - 10:30 AM).",
        conflicting_events: [
          {
            event_id: "evt_existing",
            title: "Morning Standup",
            start_at_utc: "2026-11-29T04:30:00Z",
            end_at_utc: "2026-11-29T05:00:00Z",
            timezone: "Asia/Kolkata",
            status: "confirmed",
          },
        ],
      },
    ],
    explanation: {
      understood_summary_en: "Understood 1 action: Add calendar event: Dentist.",
      understood_summary_hi: "1 एक्शन समझा गया: डेंटिस्ट अपॉइंटमेंट जोड़ें।",
      dependencies_summary_en: "All actions are independent.",
      dependencies_summary_hi: "सभी एक्शन स्वतंत्र हैं।",
      handoff_notice_en: "Runs locally in AutoCore only after your explicit approval.",
      handoff_notice_hi: "आपकी स्पष्ट स्वीकृति के बाद केवल AutoCore में लोकल रूप से चलेगा।",
      reversible: true,
      next_step_en: "Review each action and approve explicitly before execution.",
      next_step_hi: "प्रत्येक एक्शन की जांच करें और चलाने से पहले स्वीकृत करें।",
    },
    actions: [
      {
        id: "act_cal_1",
        plan_id: "plan_stage_b",
        plan_version: 1,
        action_type: "calendar_create_event",
        execution_order: 1,
        params: {
          title: "Dentist",
          start_at_utc: "2026-11-29T04:30:00Z",
          end_at_utc: "2026-11-29T05:30:00Z",
          duration_minutes: 60,
          timezone: "Asia/Kolkata",
        },
        params_hash: "hash_1",
        depends_on: [],
        data_dependencies: [],
        required_capability: "local_calendar",
        required_permission: "calendar.write.local",
        requires_confirmation: true,
        risk_level: "low",
        status: "awaiting_approval",
        status_label: "Waiting for your approval",
        idempotency_key: "plan_stage_b:act_cal_1:v1",
        execution_attempts: 0,
        external_ref: null,
        human_title: "Add calendar event: Dentist",
        human_description: "Dentist at 10:00 AM IST",
        result_summary: null,
        result_payload: null,
        error_code: null,
        error_message: null,
        conflict_warning: "Overlaps with Morning Standup (10:00 AM - 10:30 AM).",
        conflicts: [
          {
            event_id: "evt_existing",
            title: "Morning Standup",
            start_at_utc: "2026-11-29T04:30:00Z",
            end_at_utc: "2026-11-29T05:00:00Z",
            timezone: "Asia/Kolkata",
            status: "confirmed",
          },
        ],
        explanation: {
          understood_summary_en: "Dentist at 10:00 AM IST",
          understood_summary_hi: "सुबह 10:00 बजे डेंटिस्ट अपॉइंटमेंट",
          dependencies_summary_en: "No prerequisite dependencies.",
          dependencies_summary_hi: "कोई पूर्व शर्त निर्भरता नहीं है।",
          handoff_notice_en: "Runs locally inside AutoCore only after your explicit approval.",
          handoff_notice_hi: "केवल AutoCore के लोकल डेटाबेस में सहेजा जाएगा।",
          reversible: true,
          next_step_en: "Review details and approve to authorize execution.",
          next_step_hi: "विवरण जांचें और Approve करें।",
        },
        created_at: "2026-11-28T10:00:00Z",
        updated_at: "2026-11-28T10:00:00Z",
      },
    ],
    pending_clarifications: [],
    spoken_summary: "I understood 1 action: Add calendar event: Dentist.",
    created_at: "2026-11-28T10:00:00Z",
    updated_at: "2026-11-28T10:00:00Z",
    ...overrides,
  };
}

const SAMPLE_BRIEFING: DailyBriefingResponse = {
  date_local: "2026-11-28",
  timezone: "Asia/Kolkata",
  language: "en",
  appointments_today: [
    {
      id: "ev_1",
      title: "Physio Session",
      start_at_utc: "2026-11-28T05:30:00Z",
      end_at_utc: "2026-11-28T06:30:00Z",
      local_time: "11:00 AM",
      location: "Clinic",
      status: "confirmed",
    },
  ],
  next_upcoming_event: {
    id: "ev_1",
    title: "Physio Session",
    start_at_utc: "2026-11-28T05:30:00Z",
    end_at_utc: "2026-11-28T06:30:00Z",
    local_time: "11:00 AM",
  },
  due_tasks: [
    {
      id: "t_1",
      title: "Buy vitamins",
      due_at_utc: "2026-11-28T04:00:00Z",
      is_overdue: true,
      status: "pending",
    },
  ],
  overdue_tasks: [],
  reminders: [],
  overdue_reminders: [],
  counts: { appointments_today: 1, due_tasks: 1, overdue_tasks: 1, reminders: 0, overdue_reminders: 0 },
  summary_en: "Daily briefing: 1 appointment today, 1 due task (1 overdue).",
  summary_hi: "दैनिक ब्रीफिंग: आज 1 कार्यक्रम, 1 कार्य (1 बकाया)।",
  summary: "Daily briefing: 1 appointment today, 1 due task (1 overdue).",
};

describe("Stage B Home Features: Routing, Guided Mode, Voice Auth, Briefing, Conflicts, Undo, Templates & Onboarding", () => {
  const originalMediaDevices = navigator.mediaDevices;

  beforeEach(() => {
    window.localStorage.clear();
    window.location.hash = "#/home";
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(READY_CAPS);
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(makePrefs());
    vi.spyOn(autoCoreApi, "updatePreferences").mockImplementation(async (patch) =>
      makePrefs(patch as Partial<Preferences>),
    );
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "getTemplates").mockResolvedValue([]);
  });

  afterEach(() => {
    Object.defineProperty(navigator, "mediaDevices", {
      value: originalMediaDevices,
      configurable: true,
    });
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("routes navigate, retrieve, briefing, and undo commands via routeAssistant cleanly without unintended plan mutations", async () => {
    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([]);
    const routeSpy = vi
      .spyOn(autoCoreApi, "routeAssistant")
      .mockResolvedValueOnce({
        route_type: "retrieve",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: false,
        message: "Found 1 calendar event for today.",
        spoken_feedback: "Found 1 calendar event for today.",
        retrieval: {
          query_type: "calendar",
          date_scope: "today",
          items: [
            {
              id: "evt_ret_1",
              type: "calendar_event",
              title: "Eye Checkup",
              start_at_utc: "2026-11-28T06:00:00Z",
              timezone: "Asia/Kolkata",
              status: "confirmed",
              ics_url: "/api/v1/calendar/events/evt_ret_1/ics",
            },
          ],
          total_count: 1,
          summary_en: "Found 1 calendar event for today: Eye Checkup.",
          summary_hi: "आज 1 कैलेंडर कार्यक्रम मिला: Eye Checkup।",
        },
        undo_candidates: [],
      })
      .mockResolvedValueOnce({
        route_type: "briefing",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: false,
        message: SAMPLE_BRIEFING.summary_en,
        spoken_feedback: SAMPLE_BRIEFING.summary_en,
        briefing: SAMPLE_BRIEFING,
        undo_candidates: [],
      })
      .mockResolvedValueOnce({
        route_type: "undo",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: true,
        message: "Found 1 eligible action to undo.",
        spoken_feedback: "Confirm undo.",
        undo_candidates: [
          {
            action_id: "act_u_1",
            plan_id: "plan_u_1",
            action_type: "task_create",
            human_title: "Create task: Order refills",
            target_type: "task",
            target_id: "tsk_1",
            target_title: "Order refills",
            target_updated_at: "2026-11-28T08:00:00Z",
            completed_at: "2026-11-28T08:00:00Z",
          },
        ],
      })
      .mockResolvedValueOnce({
        route_type: "navigate",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: false,
        message: "Opening calendar.",
        spoken_feedback: "Opening calendar.",
        navigate: { target: "calendar" },
        undo_candidates: [],
      });

    const undoExecSpy = vi.spyOn(autoCoreApi, "executeUndo").mockResolvedValueOnce({
      status: "completed",
      reversible: true,
      already_reverted: false,
      compensating_action_id: "cmp_1",
      action_id: "act_u_1",
      plan_id: "plan_u_1",
      target_type: "task",
      target_id: "tsk_1",
      summary: "Cancelled task 'Order refills'.",
    });

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    const box = screen.getByLabelText(/Your instruction/i);

    // 1. Retrieve
    await user.type(box, "Show my calendar today");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    expect(await screen.findByText("Eye Checkup")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open Calendar/i })).toHaveAttribute(
      "href",
      "#/calendar",
    );

    // 2. Briefing via route
    await user.clear(box);
    await user.type(box, "Daily briefing");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    expect((await screen.findAllByText(/Physio Session/i)).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Buy vitamins/i)).toBeInTheDocument();

    // 3. Undo prompt + explicit confirmation
    await user.clear(box);
    await user.type(box, "Undo last task");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    expect(await screen.findByText("Order refills")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Undo action/i }));
    expect(undoExecSpy).toHaveBeenCalledWith({
      action_id: "act_u_1",
      expected_target_updated_at: "2026-11-28T08:00:00Z",
      cancel_linked_reminders: false,
    });

    // 4. Navigate
    await user.clear(box);
    await user.type(box, "Open calendar");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    await waitFor(() => expect(window.location.hash).toBe("#/calendar"));
    expect(routeSpy).toHaveBeenCalledTimes(4);
  });

  it("displays calendar conflict warnings without blocking approval, explainable execution, and bounded Undo in ExecutionResults", async () => {
    const plan = makePlanWithConflictAndExplanation();
    const calAct = plan.actions[0] as CalendarCreateActionItem;
    const approvedPlan: Plan = {
      ...plan,
      status: "ready",
      status_label: "Ready to run",
      actions: [{ ...calAct, status: "ready", status_label: "Ready to run" }],
    };
    const executedPlan: Plan = {
      ...approvedPlan,
      status: "completed",
      status_label: "Completed",
      actions: [
        {
          ...calAct,
          status: "completed",
          status_label: "Completed",
          result_summary: "Event Dentist created locally.",
          result_payload: { event_id: "evt_new_1" },
        },
      ],
    };

    vi.spyOn(autoCoreApi, "routeAssistant").mockResolvedValueOnce({
      route_type: "plan_or_correction",
      language_detected: "en",
      is_read_only: false,
      requires_confirmation: true,
      message: "Plan ready",
      spoken_feedback: "Plan ready",
      undo_candidates: [],
      plan,
    });
    vi.spyOn(autoCoreApi, "approvePlan").mockResolvedValueOnce(approvedPlan);
    vi.spyOn(autoCoreApi, "executePlan").mockResolvedValueOnce(executedPlan);
    vi.spyOn(autoCoreApi, "getEligibleUndo").mockResolvedValue([
      {
        action_id: "act_cal_1",
        plan_id: "plan_stage_b",
        action_type: "calendar_create_event",
        human_title: "Add calendar event: Dentist",
        target_type: "calendar_event",
        target_id: "evt_new_1",
        target_title: "Dentist",
        target_updated_at: "2026-11-28T10:05:00Z",
        completed_at: "2026-11-28T10:05:00Z",
      },
    ]);
    const undoSpy = vi.spyOn(autoCoreApi, "executeUndo").mockResolvedValueOnce({
      status: "completed",
      reversible: true,
      already_reverted: false,
      compensating_action_id: "cmp_cal_1",
      action_id: "act_cal_1",
      plan_id: "plan_stage_b",
      target_type: "calendar_event",
      target_id: "evt_new_1",
      summary: "Cancelled calendar event 'Dentist'.",
    });
    vi.spyOn(autoCoreApi, "getPlan").mockResolvedValueOnce(executedPlan);

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    await user.type(screen.getByLabelText(/Your instruction/i), "Dentist tomorrow 10 AM");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    // Conflict warning shown without disabling approval
    expect(
      (await screen.findAllByText(/Overlaps with Morning Standup/i)).length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Why AutoCore proposed this/i)).toBeInTheDocument();
    expect(screen.getByText(/Reversible via bounded undo/i)).toBeInTheDocument();

    const approveBtn = screen.getByRole("button", { name: /Approve all pending/i });
    expect(approveBtn).toBeEnabled();
    await user.click(approveBtn);

    await user.click(await screen.findByRole("button", { name: /Run approved actions/i }));
    const undoBtn = await screen.findByRole("button", { name: /^Undo$/i });
    await user.click(undoBtn);

    const dialog = screen.getByRole("dialog", { name: /Confirm undo/i });
    await user.click(within(dialog).getByLabelText(/Also cancel linked reminders/i));
    await user.click(within(dialog).getByRole("button", { name: /Undo action/i }));

    expect(undoSpy).toHaveBeenCalledWith({
      action_id: "act_cal_1",
      expected_target_updated_at: "2026-11-28T10:05:00Z",
      cancel_linked_reminders: true,
    });
    expect(await screen.findByText(/Cancelled calendar event 'Dentist'\./i)).toBeInTheDocument();
  });

  it("supports Voice Confirm with explicit_confirmation_context, multi-candidate disambiguation, TTS echo avoidance, and spoken clarifications", async () => {
    const cancelSpy = vi.fn();
    const speakSpy = vi.fn();
    vi.stubGlobal(
      "SpeechSynthesisUtterance",
      class {
        text: string;
        lang = "";
        voice: SpeechSynthesisVoice | null = null;
        constructor(t: string) {
          this.text = t;
        }
      },
    );
    vi.stubGlobal("speechSynthesis", {
      speaking: false,
      pending: false,
      cancel: cancelSpy,
      speak: speakSpy,
      getVoices: () => [{ lang: "en-IN", name: "English India" } as SpeechSynthesisVoice],
    });
    const stream = { getTracks: () => [{ stop: vi.fn(), onended: null }], getAudioTracks: () => [] };
    vi.stubGlobal(
      "MediaRecorder",
      class {
        static isTypeSupported = () => true;
        state = "inactive";
        mimeType = "audio/webm";
        start() {
          this.state = "recording";
        }
        stop() {
          this.state = "inactive";
        }
      },
    );
    Object.defineProperty(navigator, "mediaDevices", {
      value: { getUserMedia: vi.fn().mockResolvedValue(stream) },
      configurable: true,
    });

    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(
      makePrefs({ tts_enabled: true }),
    );

    const clarPlan = makePlanWithConflictAndExplanation({
      status: "needs_clarification",
      status_label: "Needs clarification",
      conflicts: [],
      pending_clarifications: [
        {
          id: "clr_time",
          plan_id: "plan_stage_b",
          plan_version: 1,
          action_id: "act_cal_1",
          field_name: "start_at_utc",
          question: "Did you mean 10 AM or 10 PM?",
          options: [
            { value: "10:00", label: "10:00 AM" },
            { value: "22:00", label: "10:00 PM" },
          ],
          allowed_format: "choice",
          status: "pending",
        },
      ],
    });
    const resolvedPlan = makePlanWithConflictAndExplanation({
      current_version: 2,
      conflicts: [],
      pending_clarifications: [],
    });
    const approvedPlan = makePlanWithConflictAndExplanation({
      current_version: 2,
      status: "ready",
      status_label: "Ready to run",
      conflicts: [],
      actions: [{ ...resolvedPlan.actions[0], status: "ready", status_label: "Ready to run" }],
    });

    const routeSpy = vi
      .spyOn(autoCoreApi, "routeAssistant")
      .mockResolvedValueOnce({
        route_type: "plan_or_correction",
        language_detected: "en",
        is_read_only: false,
        requires_confirmation: true,
        message: "Clarification needed",
        spoken_feedback: "Did you mean 10 AM or 10 PM?",
        undo_candidates: [],
        plan: clarPlan,
      })
      .mockResolvedValueOnce({
        route_type: "voice_auth",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: true,
        message: "Multiple actions match. Please choose one.",
        spoken_feedback: "Multiple actions match.",
        voice_auth: {
          decision: "approve_action",
          plan_id: "plan_stage_b",
          target_action_ids: [],
          needs_disambiguation: true,
          clarification_question: "Which action would you like to approve?",
          candidates: [
            {
              action_id: "act_cal_1",
              action_type: "calendar_create_event",
              title: "Add calendar event: Dentist",
            },
          ],
          approve_execute_separated: true,
        },
        undo_candidates: [],
        plan: resolvedPlan,
      });

    vi.spyOn(autoCoreApi, "resolveClarification").mockResolvedValueOnce(resolvedPlan);
    const approveSpy = vi.spyOn(autoCoreApi, "approvePlan").mockResolvedValueOnce(approvedPlan);
    const execSpy = vi.spyOn(autoCoreApi, "executePlan");

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    // Starting mic cancels TTS first
    const cancelCountBeforeMic = cancelSpy.mock.calls.length;
    await user.click(screen.getByRole("button", { name: /^Start speaking$/i }));
    expect(cancelSpy.mock.calls.length).toBeGreaterThan(cancelCountBeforeMic);
    await user.click(screen.getByRole("button", { name: /^Cancel$/i }));

    // Submit plan with clarification -> speaks question AND options
    await user.type(screen.getByLabelText(/Your instruction/i), "Dentist at 10");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    await waitFor(() => expect(speakSpy).toHaveBeenCalled());
    const spokenArg = speakSpy.mock.calls[speakSpy.mock.calls.length - 1][0].text as string;
    expect(spokenArg).toContain("Did you mean 10 AM or 10 PM?");
    expect(spokenArg).toContain("10:00 AM");
    expect(spokenArg).toContain("10:00 PM");

    await user.click(screen.getByRole("button", { name: "10:00 AM" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Voice Confirm/i })).toBeEnabled(),
    );

    // Open Voice Confirm and submit recognized transcript
    await user.click(screen.getByRole("button", { name: /Voice Confirm/i }));
    await user.type(
      screen.getByLabelText(/Recognized confirmation transcript/i),
      "Approve the action",
    );
    await user.click(screen.getByRole("button", { name: /Submit voice decision/i }));

    expect(routeSpy).toHaveBeenLastCalledWith(
      expect.objectContaining({
        text: "Approve the action",
        active_plan_id: "plan_stage_b",
        active_plan_version: 2,
        explicit_confirmation_context: true,
      }),
    );

    // Multi-candidate disambiguation button approves cleanly without auto-executing
    const candBtn = await screen.findByRole("button", { name: "Add calendar event: Dentist" });
    await user.click(candBtn);
    expect(approveSpy).toHaveBeenCalledWith("plan_stage_b", 2, ["act_cal_1"], "approved", "ui");
    expect(execSpy).not.toHaveBeenCalled();
  });

  it("renders complete 7-step Guided Mode flow with Back/Cancel and Repeat Spoken Guidance when assisted_mode is true", async () => {
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(
      makePrefs({ assisted_mode: true, tts_enabled: false }),
    );
    const plan = makePlanWithConflictAndExplanation({ conflicts: [] });
    const approved = makePlanWithConflictAndExplanation({
      conflicts: [],
      status: "ready",
      status_label: "Ready to run",
      actions: [{ ...plan.actions[0], status: "ready", status_label: "Ready to run" }],
    });
    const executed = makePlanWithConflictAndExplanation({
      conflicts: [],
      status: "completed",
      status_label: "Completed",
      actions: [
        {
          ...plan.actions[0],
          status: "completed",
          status_label: "Completed",
          result_summary: "Done.",
        },
      ],
    });

    vi.spyOn(autoCoreApi, "routeAssistant").mockResolvedValueOnce({
      route_type: "plan_or_correction",
      language_detected: "en",
      is_read_only: false,
      requires_confirmation: true,
      message: "Plan ready",
      spoken_feedback: "Plan ready",
      undo_candidates: [],
      plan,
    });
    vi.spyOn(autoCoreApi, "approvePlan").mockResolvedValueOnce(approved);
    const execSpy = vi.spyOn(autoCoreApi, "executePlan").mockResolvedValueOnce(executed);

    const user = userEvent.setup();
    render(<App />);
    expect(await screen.findByText(/1\. Tell AutoCore/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/Your instruction/i), "Dentist tomorrow 10 AM");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    // Step 2: Review understood
    expect(await screen.findByText(/Step 2 of 7/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Repeat spoken guidance/i })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Continue/i }));

    // Step 4: Review final actions (skipped Step 3 since no clarifications)
    expect(await screen.findByText(/Step 4 of 7/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Continue/i }));

    // Step 5: Approve/Reject (does NOT execute automatically)
    expect(await screen.findByText(/Step 5 of 7/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Approve all pending/i }));
    expect(execSpy).not.toHaveBeenCalled();

    // Step 6: Execute
    expect(await screen.findByText(/Step 6 of 7/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Run approved actions/i }));

    // Step 7: Result
    expect(await screen.findByText(/Step 7 of 7/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /^Results$/i })).toBeInTheDocument();
  });

  it("supports Daily Briefing on-demand & startup, OnboardingGuide EN/HI, and full Hindi Home UI", async () => {
    let currentPrefs = makePrefs({
      ui_language: "hi",
      onboarding_completed: false,
      briefing_on_startup: true,
    });
    vi.spyOn(autoCoreApi, "getPreferences").mockImplementation(async () => currentPrefs);
    vi.spyOn(autoCoreApi, "updatePreferences").mockImplementation(async (patch) => {
      currentPrefs = {
        ...currentPrefs,
        ...(patch as Partial<Preferences>),
      };
      return currentPrefs;
    });
    const briefingSpy = vi
      .spyOn(autoCoreApi, "getDailyBriefing")
      .mockResolvedValue(SAMPLE_BRIEFING);

    const user = userEvent.setup();
    render(<App />);

    // Hindi UI + OnboardingGuide + Startup DailyBriefingCard
    expect(
      await screen.findByRole("heading", { level: 1, name: /आपकी आवाज़। आपका नियंत्रण।/i }),
    ).toBeInTheDocument();
    expect(await screen.findByText(/दैनिक ब्रीफिंग: आज 1 कार्यक्रम/i)).toBeInTheDocument();
    expect(screen.getByText(/AutoCore में आपका स्वागत है/i)).toBeInTheDocument();

    // Startup briefing only triggered once even if navigating away and back
    await user.click(screen.getByRole("link", { name: /Contacts|संपर्क/i }));
    await user.click(screen.getByRole("link", { name: /Home|होम/i }));
    expect(briefingSpy).toHaveBeenCalledTimes(1);

    // Dismiss onboarding persists onboarding_completed: true
    await user.click(screen.getByRole("button", { name: /AutoCore का उपयोग शुरू करें/i }));
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ onboarding_completed: true });

    // Replay onboarding via Welcome guide button and dismiss with Escape
    await user.click(screen.getByRole("button", { name: /स्वागत मार्गदर्शिका/i }));
    expect(await screen.findByText(/AutoCore में आपका स्वागत है/i)).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByText(/AutoCore में आपका स्वागत है/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/सहेजे गए निर्देश टेम्पलेट/i)).not.toBeInTheDocument();
  });

  it("supports TemplatesPanel CRUD + invoke into reviewable plan without auto-execution", async () => {
    const tpl: TemplateResponse = {
      id: "tpl_1",
      name: "Evening Medicine",
      description: "Daily reminder",
      command_text: "Remind me to take medicine at 8 PM",
      preferred_language: "en",
      recurrence_rule: "daily",
      recurrence_interval: 1,
      recurrence_count: null,
      created_at: "2026-11-28T00:00:00Z",
      updated_at: "2026-11-28T00:00:00Z",
    };

    const tplCreated: TemplateResponse = {
      id: "tpl_2",
      name: "Morning Walk",
      description: null,
      command_text: "Add task morning walk",
      preferred_language: "hi",
      recurrence_rule: "daily",
      recurrence_interval: 1,
      recurrence_count: null,
      created_at: "2026-11-28T00:00:00Z",
      updated_at: "2026-11-28T00:00:00Z",
    };

    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(makePrefs({ ui_language: "hi" }));
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(READY_CAPS);
    vi.spyOn(autoCoreApi, "getTemplates").mockResolvedValue([tpl]);
    const createTplSpy = vi.spyOn(autoCoreApi, "createTemplate").mockResolvedValueOnce(tplCreated);
    const deleteTplSpy = vi.spyOn(autoCoreApi, "deleteTemplate").mockResolvedValueOnce(undefined);
    const onInvokeTemplate = vi.fn();

    const user = userEvent.setup();
    render(
      <AccessibilityProvider>
        <CapabilitiesProvider>
          <TemplatesPanel
            canInvoke={true}
            isMutating={false}
            invokingTemplateId={null}
            onInvokeTemplate={onInvokeTemplate}
          />
        </CapabilitiesProvider>
      </AccessibilityProvider>,
    );

    expect(await screen.findByText("Evening Medicine")).toBeInTheDocument();

    // Create & delete a template
    await user.click(screen.getByRole("button", { name: /नया टेम्पलेट/i }));
    await user.type(screen.getByLabelText(/टेम्पलेट का नाम/i), "Morning Walk");
    await user.type(screen.getByLabelText(/निर्देश पाठ/i), "Add task morning walk");
    await user.click(screen.getByRole("button", { name: /^सहेजें$/i }));
    expect(createTplSpy).toHaveBeenCalled();
    expect(await screen.findByText("Morning Walk")).toBeInTheDocument();

    const deleteBtns = screen.getAllByRole("button", { name: /टेम्पलेट हटाएं/i });
    await user.click(deleteBtns[0]);
    const delDialog = screen.getByRole("dialog");
    await user.click(within(delDialog).getByRole("button", { name: /^हटाएं$/i }));
    expect(deleteTplSpy).toHaveBeenCalledWith("tpl_2");

    // Invoke template triggers callback without auto-executing
    await user.click(screen.getByRole("button", { name: /समीक्षा करें और चलाएं/i }));
    expect(onInvokeTemplate).toHaveBeenCalledWith("tpl_1");
  });

  it("displays 2-step ConfirmationProposal controls for affirmative Voice Confirm without auto-approving or auto-executing", async () => {
    const plan = makePlanWithConflictAndExplanation({ conflicts: [] });
    const approvedPlan: Plan = {
      ...plan,
      status: "ready",
      status_label: "Ready to run",
      actions: [{ ...plan.actions[0], status: "ready", status_label: "Ready to run" }],
    };

    const proposal = {
      id: "prop_stage_b_1",
      operation_type: "approve_all" as const,
      decision: "approved",
      plan_id: plan.id,
      plan_version: 1,
      target_action_ids: ["act_cal_1"],
      target_record_id: null,
      cancel_linked_reminders: false,
      summary_en: "Approve all eligible actions in this plan.",
      summary_hi: "इस योजना की सभी योग्य कार्रवाइयों को मंज़ूरी दें।",
      status: "pending" as const,
      created_at_utc: "2026-11-28T10:00:00Z",
      expires_at_utc: "2026-11-28T10:05:00Z",
      consumed_at_utc: null,
    };

    vi.spyOn(autoCoreApi, "routeAssistant")
      .mockResolvedValueOnce({
        route_type: "plan_or_correction",
        language_detected: "en",
        is_read_only: false,
        requires_confirmation: true,
        message: "Plan ready",
        spoken_feedback: "Plan ready",
        undo_candidates: [],
        plan,
      })
      .mockResolvedValueOnce({
        route_type: "voice_auth",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: true,
        message: "Approve all eligible actions in this plan.",
        spoken_feedback: "Please confirm approval.",
        voice_auth: {
          decision: "approve_all",
          plan_id: plan.id,
          target_action_ids: [],
          needs_disambiguation: false,
          candidates: [],
          approve_execute_separated: true,
        },
        undo_candidates: [],
        plan,
        confirmation_proposal: proposal,
      });

    const confirmSpy = vi.spyOn(autoCoreApi, "confirmProposal").mockResolvedValueOnce({
      proposal: { ...proposal, status: "consumed", consumed_at_utc: "2026-11-28T10:01:00Z" },
      plan: approvedPlan,
      undo_result: null,
      message: "Approved",
    });
    const approveSpy = vi.spyOn(autoCoreApi, "approvePlan");
    const execSpy = vi.spyOn(autoCoreApi, "executePlan");

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    await user.type(screen.getByLabelText(/Your instruction/i), "Dentist tomorrow 10 AM");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    await user.click(await screen.findByRole("button", { name: /Voice Confirm/i }));
    await user.type(
      screen.getByLabelText(/Recognized confirmation transcript/i),
      "Yes approve all",
    );
    await user.click(screen.getByRole("button", { name: /Submit voice decision/i }));

    expect(await screen.findByText(/Confirm pending voice decision/i)).toBeInTheDocument();
    expect(screen.getByText("Yes approve all")).toBeInTheDocument();
    expect(screen.getByText(/Bound to plan plan_stage_b \(v1\)/i)).toBeInTheDocument();
    expect(screen.getByText(/Expires at/i)).toBeInTheDocument();
    expect(confirmSpy).not.toHaveBeenCalled();
    expect(approveSpy).not.toHaveBeenCalled();
    expect(execSpy).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Confirm decision/i }));
    expect(confirmSpy).toHaveBeenCalledWith("prop_stage_b_1", undefined);
    expect(await screen.findByRole("button", { name: /Run approved actions/i })).toBeEnabled();
    expect(execSpy).not.toHaveBeenCalled();
  });
});
