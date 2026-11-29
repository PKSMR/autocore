import { act, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiError, autoCoreApi } from "../api/client";
import { AccessibilityProvider } from "../context/AccessibilityContext";
import { CapabilitiesProvider, useCapabilities } from "../context/CapabilitiesContext";
import { PlanWorkflowProvider, usePlanWorkflowContext } from "../context/PlanWorkflowContext";
import { SettingsView } from "../features/settings/SettingsView";
import { usePlanWorkflow } from "../hooks/usePlanWorkflow";
import type {
  Capabilities,
  ConfirmationProposalResponse,
  ExportBundle,
  Plan,
  Preferences,
  TaskCreateActionItem,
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
    detail: "Whisper ready",
  },
  llm: {
    name: "disabled",
    state: "disabled",
    provider: "disabled",
    detail: "Deterministic fallback",
  },
  deterministic_fallback_available: true,
  wispr_flow_input_supported: true,
  supported_action_types: ["task_create", "calendar_create_event"],
  connectors: {},
};

const BASE_PREFS: Preferences = {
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
};

function makeTaskPlan(overrides: Partial<Plan> = {}): Plan {
  const action: TaskCreateActionItem = {
    id: "act_task_aegis",
    plan_id: "plan_aegis_1",
    plan_version: 1,
    action_type: "task_create",
    execution_order: 1,
    params: { title: "Check medication", timezone: "Asia/Kolkata" },
    params_hash: "hash_task_1",
    depends_on: [],
    data_dependencies: [],
    required_capability: "local_tasks",
    required_permission: "tasks.write.local",
    requires_confirmation: true,
    risk_level: "low",
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    idempotency_key: "plan_aegis_1:act_task_aegis:v1",
    execution_attempts: 0,
    external_ref: null,
    human_title: "Add task: Check medication",
    human_description: "Add local task Check medication",
    result_summary: null,
    result_payload: null,
    error_code: null,
    error_message: null,
    created_at: "2026-11-28T10:00:00Z",
    updated_at: "2026-11-28T10:00:00Z",
  };
  return {
    id: "plan_aegis_1",
    session_id: "sess_aegis_1",
    current_version: 1,
    status: "awaiting_approval",
    status_label: "Waiting for your approval",
    source_transcript: "Add task check medication",
    interpretation_mode: "deterministic_fallback",
    summary: "Add task Check medication",
    timezone: "Asia/Kolkata",
    actions: [action],
    pending_clarifications: [],
    spoken_summary: "I understood 1 action: Add task Check medication.",
    created_at: "2026-11-28T10:00:00Z",
    updated_at: "2026-11-28T10:00:00Z",
    ...overrides,
  };
}

function makeProposal(overrides: Partial<ConfirmationProposalResponse> = {}): ConfirmationProposalResponse {
  return {
    id: "prop_aegis_1",
    operation_type: "approve_all",
    decision: "approved",
    plan_id: "plan_aegis_1",
    plan_version: 1,
    target_action_ids: ["act_task_aegis"],
    target_record_id: null,
    cancel_linked_reminders: false,
    summary_en: "Approve all eligible actions in this plan.",
    summary_hi: "इस योजना की सभी योग्य कार्रवाइयों को मंज़ूरी दें।",
    status: "pending",
    created_at_utc: "2026-11-28T10:00:00Z",
    expires_at_utc: "2026-11-28T10:05:00Z",
    consumed_at_utc: null,
    ...overrides,
  };
}

describe("Operation Aegis Frontend Safety Invariants", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.location.hash = "#/home";
    vi.spyOn(autoCoreApi, "getAuthSession").mockResolvedValue({
      auth_required: false,
      authenticated: true,
      mode: "open",
    });
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(READY_CAPS);
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "getTemplates").mockResolvedValue([]);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("enforces 2-step ConfirmationProposal confirm, renew, expiry recovery, and cancel without auto-approving or auto-executing", async () => {
    const cancelSpeechSpy = vi.fn();
    vi.stubGlobal("speechSynthesis", {
      speaking: true,
      pending: false,
      cancel: cancelSpeechSpy,
      speak: vi.fn(),
      getVoices: () => [],
    });

    const plan = makeTaskPlan();
    const readyPlan = makeTaskPlan({
      status: "ready",
      status_label: "Ready to run",
      actions: [{ ...plan.actions[0], status: "ready", status_label: "Ready to run" }],
    });
    const prop1 = makeProposal({ id: "prop_cancel_me" });
    const prop2 = makeProposal({ id: "prop_renew_confirm", expires_at_utc: "2026-11-28T10:05:00Z" });
    const renewedProp2 = makeProposal({ id: "prop_renew_confirm", expires_at_utc: "2026-11-28T10:15:00Z" });

    vi.spyOn(autoCoreApi, "routeAssistant")
      .mockResolvedValueOnce({
        route_type: "plan_or_correction",
        language_detected: "en",
        is_read_only: false,
        requires_confirmation: true,
        message: "Plan created",
        spoken_feedback: "Plan created",
        undo_candidates: [],
        plan,
      })
      .mockResolvedValueOnce({
        route_type: "voice_auth",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: true,
        message: "Approve all eligible actions in this plan.",
        spoken_feedback: "Confirm approval",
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
        confirmation_proposal: prop1,
      })
      .mockResolvedValueOnce({
        route_type: "voice_auth",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: true,
        message: "Approve all eligible actions in this plan.",
        spoken_feedback: "Confirm approval",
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
        confirmation_proposal: prop2,
      });

    const cancelPropSpy = vi.spyOn(autoCoreApi, "cancelProposal").mockResolvedValueOnce({
      ...prop1,
      status: "cancelled",
    });
    const confirmPropSpy = vi
      .spyOn(autoCoreApi, "confirmProposal")
      .mockRejectedValueOnce(
        new ApiError({
          status: 409,
          code: "CONFIRMATION_EXPIRED",
          message: "Confirmation proposal has expired.",
          recoverable: true,
        }),
      )
      .mockResolvedValueOnce({
        proposal: { ...renewedProp2, status: "consumed", consumed_at_utc: "2026-11-28T10:11:00Z" },
        plan: readyPlan,
        undo_result: null,
        message: "Approved",
      });
    const renewPropSpy = vi.spyOn(autoCoreApi, "renewProposal").mockResolvedValueOnce(renewedProp2);
    const approvePlanSpy = vi.spyOn(autoCoreApi, "approvePlan");
    const executePlanSpy = vi.spyOn(autoCoreApi, "executePlan");

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    // 1. Create plan
    await user.type(screen.getByLabelText(/Your instruction/i), "Add task check medication");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));
    expect(await screen.findByRole("button", { name: /Approve all pending/i })).toBeEnabled();

    // 2. Typing a transcript into Voice Confirm does NOT auto-submit or auto-approve
    await user.click(screen.getByRole("button", { name: /Voice Confirm/i }));
    const transcriptInput = screen.getByLabelText(/Recognized confirmation transcript/i);
    await user.type(transcriptInput, "Approve all");
    expect(confirmPropSpy).not.toHaveBeenCalled();
    expect(approvePlanSpy).not.toHaveBeenCalled();
    expect(executePlanSpy).not.toHaveBeenCalled();

    // 3. Explicit Voice Confirm submission stops TTS first and shows bound proposal (plan NOT mutated yet)
    const cancelsBefore = cancelSpeechSpy.mock.calls.length;
    await user.click(screen.getByRole("button", { name: /Submit voice decision/i }));
    expect(cancelSpeechSpy.mock.calls.length).toBeGreaterThan(cancelsBefore);

    expect(await screen.findByText(/Confirm pending voice decision/i)).toBeInTheDocument();
    expect(screen.getByText(/Bound to plan plan_aegis_1 \(v1\)/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Approve all pending/i })).toBeEnabled();
    expect(confirmPropSpy).not.toHaveBeenCalled();

    // 4. Cancel proposal leaves plan awaiting approval
    await user.click(screen.getByRole("button", { name: /Cancel proposal/i }));
    expect(cancelPropSpy).toHaveBeenCalledWith("prop_cancel_me");
    await waitFor(() =>
      expect(screen.queryByText(/Confirm pending voice decision/i)).not.toBeInTheDocument(),
    );
    expect(screen.getByRole("button", { name: /Approve all pending/i })).toBeEnabled();

    // 5. Submit again -> server reports CONFIRMATION_EXPIRED -> Renew -> Confirm -> Ready (not executed)
    await user.type(screen.getByLabelText(/Recognized confirmation transcript/i), "Approve all");
    await user.click(screen.getByRole("button", { name: /Submit voice decision/i }));
    expect(await screen.findByText(/Confirm pending voice decision/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Confirm decision/i }));
    expect(await screen.findByText(/This confirmation prompt has expired/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Confirm decision/i })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /Renew timer/i }));
    expect(renewPropSpy).toHaveBeenCalledWith("prop_renew_confirm");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Confirm decision/i })).toBeEnabled(),
    );

    await user.click(screen.getByRole("button", { name: /Confirm decision/i }));
    expect(confirmPropSpy).toHaveBeenCalledTimes(2);
    expect(await screen.findByRole("button", { name: /Run approved actions/i })).toBeEnabled();
    expect(executePlanSpy).not.toHaveBeenCalled();
  });

  it("handles rejected voice-auth without creating a proposal or mutating the plan", async () => {
    const plan = makeTaskPlan();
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
        requires_confirmation: false,
        message: "Explicit confirmation context is required.",
        spoken_feedback: "Voice authorization rejected.",
        rejection_reason: "Explicit confirmation context is required.",
        voice_auth: {
          decision: "rejected",
          plan_id: plan.id,
          target_action_ids: [],
          needs_disambiguation: false,
          candidates: [],
          rejected_reason: "Explicit confirmation context is required.",
          approve_execute_separated: true,
        },
        undo_candidates: [],
        plan,
        confirmation_proposal: null,
      });

    const confirmSpy = vi.spyOn(autoCoreApi, "confirmProposal");
    const approveSpy = vi.spyOn(autoCoreApi, "approvePlan");
    const execSpy = vi.spyOn(autoCoreApi, "executePlan");

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    await user.type(screen.getByLabelText(/Your instruction/i), "Add task check medication");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    await user.click(await screen.findByRole("button", { name: /Voice Confirm/i }));
    await user.type(screen.getByLabelText(/Recognized confirmation transcript/i), "okay sure");
    await user.click(screen.getByRole("button", { name: /Submit voice decision/i }));

    expect(
      await screen.findByText(/Voice authorization rejected for safety/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Explicit confirmation context is required/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm decision/i })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Approve all pending/i })).toBeEnabled();
    expect(confirmSpy).not.toHaveBeenCalled();
    expect(approveSpy).not.toHaveBeenCalled();
    expect(execSpy).not.toHaveBeenCalled();
  });

  it("clears pendingProposal and voiceAuthState on plan edit, new plan version, and workflow reset", async () => {
    const planV1 = makeTaskPlan({ current_version: 1 });
    const planV2 = makeTaskPlan({ current_version: 2 });
    const otherPlan = makeTaskPlan({ id: "plan_aegis_2", session_id: "sess_2", current_version: 1 });
    const prop = makeProposal();

    vi.spyOn(autoCoreApi, "routeAssistant")
      .mockResolvedValueOnce({
        route_type: "plan_or_correction",
        language_detected: "en",
        is_read_only: false,
        requires_confirmation: true,
        message: "Plan ready",
        spoken_feedback: "Plan ready",
        undo_candidates: [],
        plan: planV1,
      })
      .mockResolvedValueOnce({
        route_type: "voice_auth",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: true,
        message: "Confirm approval",
        spoken_feedback: "Confirm approval",
        voice_auth: {
          decision: "approve_all",
          plan_id: planV1.id,
          target_action_ids: [],
          needs_disambiguation: false,
          candidates: [],
          approve_execute_separated: true,
        },
        undo_candidates: [],
        plan: planV1,
        confirmation_proposal: prop,
      })
      .mockResolvedValueOnce({
        route_type: "voice_auth",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: true,
        message: "Confirm approval",
        spoken_feedback: "Confirm approval",
        voice_auth: {
          decision: "approve_all",
          plan_id: planV2.id,
          target_action_ids: [],
          needs_disambiguation: false,
          candidates: [],
          approve_execute_separated: true,
        },
        undo_candidates: [],
        plan: planV2,
        confirmation_proposal: { ...prop, id: "prop_v2", plan_version: 2 },
      })
      .mockResolvedValueOnce({
        route_type: "plan_or_correction",
        language_detected: "en",
        is_read_only: false,
        requires_confirmation: true,
        message: "New plan ready",
        spoken_feedback: "New plan ready",
        undo_candidates: [],
        plan: otherPlan,
      });

    vi.spyOn(autoCoreApi, "editAction").mockResolvedValueOnce(planV2);

    const { result } = renderHook(() => usePlanWorkflow());

    await act(async () => {
      await result.current.interpret({ text: "Add task check medication", timezone: "Asia/Kolkata" });
    });
    await act(async () => {
      await result.current.submitVoiceConfirmation({ text: "Approve all", timezone: "Asia/Kolkata" });
    });
    expect(result.current.voiceAuthState?.pendingProposal?.id).toBe("prop_aegis_1");

    // Editing an action bumps plan version and invalidates pending proposal
    await act(async () => {
      await result.current.editAction("act_task_aegis", { title: "Check BP" });
    });
    expect(result.current.activePlan?.current_version).toBe(2);
    expect(result.current.voiceAuthState).toBeNull();

    // Switching to a different plan clears pending proposal
    await act(async () => {
      await result.current.submitVoiceConfirmation({ text: "Approve all", timezone: "Asia/Kolkata" });
    });
    expect(result.current.voiceAuthState?.pendingProposal?.id).toBe("prop_v2");

    await act(async () => {
      await result.current.interpret({
        text: "Another task",
        timezone: "Asia/Kolkata",
        forceNewPlan: true,
      });
    });
    expect(result.current.activePlan?.id).toBe("plan_aegis_2");
    expect(result.current.voiceAuthState).toBeNull();

    // Reset workflow clears plan and voiceAuthState
    act(() => {
      result.current.resetWorkflow();
    });
    expect(result.current.activePlan).toBeNull();
    expect(result.current.voiceAuthState).toBeNull();
  });

  it("clears in-memory activePlan, pendingProposal, draft, and sensitive state on logout and 401 auth lock", async () => {
    let authenticated = true;
    vi.spyOn(autoCoreApi, "getAuthSession").mockImplementation(async () => ({
      auth_required: true,
      authenticated,
      mode: "demo_protected",
    }));
    vi.spyOn(autoCoreApi, "logoutAuthSession").mockImplementation(async () => {
      authenticated = false;
      return { auth_required: true, authenticated: false, mode: "demo_protected" };
    });

    const plan = makeTaskPlan();
    const prop = makeProposal();
    vi.spyOn(autoCoreApi, "routeAssistant")
      .mockResolvedValueOnce({
        route_type: "plan_or_correction",
        language_detected: "en",
        is_read_only: false,
        requires_confirmation: true,
        message: "Plan created",
        spoken_feedback: "Plan created",
        undo_candidates: [],
        plan,
      })
      .mockResolvedValueOnce({
        route_type: "voice_auth",
        language_detected: "en",
        is_read_only: true,
        requires_confirmation: true,
        message: "Approve all",
        spoken_feedback: "Confirm",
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
        confirmation_proposal: prop,
      });

    function Probe() {
      const caps = useCapabilities();
      const wf = usePlanWorkflowContext();
      return (
        <div>
          <span data-testid="needs-unlock">{String(caps.needsUnlock)}</span>
          <span data-testid="plan-id">{wf.activePlan?.id ?? "none"}</span>
          <span data-testid="proposal-id">{wf.voiceAuthState?.pendingProposal?.id ?? "none"}</span>
          <span data-testid="draft">{wf.instructionDraft || "empty"}</span>
          <button
            type="button"
            onClick={() => {
              wf.setInstructionDraft("secret note");
              void wf.interpret({ text: "Add task", timezone: "Asia/Kolkata" });
            }}
          >
            LoadPlan
          </button>
          <button
            type="button"
            onClick={() =>
              void wf.submitVoiceConfirmation({ text: "Approve all", timezone: "Asia/Kolkata" })
            }
          >
            LoadProposal
          </button>
          <button type="button" onClick={() => void caps.logoutDemoSession()}>
            Logout
          </button>
        </div>
      );
    }

    const user = userEvent.setup();
    render(
      <CapabilitiesProvider>
        <PlanWorkflowProvider>
          <Probe />
        </PlanWorkflowProvider>
      </CapabilitiesProvider>,
    );

    await waitFor(() => expect(screen.getByTestId("needs-unlock")).toHaveTextContent("false"));

    await user.click(screen.getByRole("button", { name: "LoadPlan" }));
    await waitFor(() => expect(screen.getByTestId("plan-id")).toHaveTextContent("plan_aegis_1"));
    expect(screen.getByTestId("draft")).toHaveTextContent("secret note");

    await user.click(screen.getByRole("button", { name: "LoadProposal" }));
    await waitFor(() => expect(screen.getByTestId("proposal-id")).toHaveTextContent("prop_aegis_1"));

    // Sign out clears all in-memory plan, proposal, and draft state immediately
    await user.click(screen.getByRole("button", { name: "Logout" }));
    await waitFor(() => expect(screen.getByTestId("needs-unlock")).toHaveTextContent("true"));
    expect(screen.getByTestId("plan-id")).toHaveTextContent("none");
    expect(screen.getByTestId("proposal-id")).toHaveTextContent("none");
    expect(screen.getByTestId("draft")).toHaveTextContent("empty");
  });

  it("passes expected_preview_hash and strict boolean replace_existing on JSON import", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/import/apply")) {
        return new Response(
          JSON.stringify({
            schema_version: "1.0",
            preview_hash: "sha256_strict_hash",
            replace_existing: true,
            created: { contacts: 1 },
            updated: {},
            skipped: {},
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const bundle: ExportBundle = {
      schema_version: "1.0",
      contacts: [{ name: "Aman" }],
      tasks: [],
      calendar_events: [],
      reminders: [],
      templates: [],
    };

    await autoCoreApi.applyImport(bundle, true, { expectedPreviewHash: "sha256_strict_hash" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [reqUrl, reqInit] = fetchMock.mock.calls[0];
    expect(reqUrl).toBe("/api/v1/import/apply");
    const sentBody = JSON.parse(String(reqInit?.body)) as {
      bundle: ExportBundle;
      replace_existing: unknown;
      expected_preview_hash: unknown;
    };
    expect(sentBody.bundle).toEqual(bundle);
    expect(sentBody.replace_existing).toBe(true);
    expect(typeof sentBody.replace_existing).toBe("boolean");
    expect(sentBody.expected_preview_hash).toBe("sha256_strict_hash");

    // Verify SettingsView passes preview_hash from previewImport to applyImport
    vi.unstubAllGlobals();
    vi.spyOn(autoCoreApi, "previewImport").mockResolvedValueOnce({
      schema_version: "1.0",
      valid: true,
      preview_hash: "preview_hash_from_server",
      counts: {
        contacts: { total: 1, new: 1, duplicates: 0 },
        tasks: { total: 0, new: 0, duplicates: 0 },
        calendar_events: { total: 0, new: 0, duplicates: 0 },
        reminders: { total: 0, new: 0, duplicates: 0 },
        templates: { total: 0, new: 0, duplicates: 0 },
      },
      duplicates: {
        contacts: [],
        tasks: [],
        calendar_events: [],
        reminders: [],
        templates: [],
        preferences_conflict: false,
      },
    });
    const applySpy = vi.spyOn(autoCoreApi, "applyImport").mockResolvedValueOnce({
      schema_version: "1.0",
      preview_hash: "preview_hash_from_server",
      replace_existing: false,
      created: { contacts: 1 },
      updated: {},
      skipped: {},
    });

    const user = userEvent.setup();
    render(
      <CapabilitiesProvider>
        <AccessibilityProvider>
          <SettingsView onBackHome={vi.fn()} />
        </AccessibilityProvider>
      </CapabilitiesProvider>,
    );

    const fileInput = await screen.findByLabelText(/Import JSON backup/i);
    await user.upload(
      fileInput,
      new File([JSON.stringify(bundle)], "export.json", { type: "application/json" }),
    );
    await user.click(screen.getByRole("button", { name: /Preview import/i }));
    await user.click(await screen.findByRole("button", { name: /Apply import/i }));
    const confirmDialog = await screen.findByRole("dialog", { name: /Apply import/i });
    await user.click(within(confirmDialog).getByRole("button", { name: /^Confirm$/i }));

    expect(applySpy).toHaveBeenCalledWith(bundle, false, {
      expectedPreviewHash: "preview_hash_from_server",
    });
  });
});
