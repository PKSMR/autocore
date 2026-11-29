import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiError, autoCoreApi } from "../api/client";
import { AccessibilityProvider } from "../context/AccessibilityContext";
import { CapabilitiesProvider } from "../context/CapabilitiesContext";
import { SettingsView } from "../features/settings/SettingsView";
import type {
  Capabilities,
  ConfirmationProposalResponse,
  ExportBundle,
  Preferences,
  UndoEligibleTargetResponse,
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
  supported_action_types: ["task_create", "calendar_create_event", "reminder_create"],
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

function makeUndoCand(
  overrides: Partial<UndoEligibleTargetResponse> = {},
): UndoEligibleTargetResponse {
  return {
    action_id: "act_milk_1",
    plan_id: "plan_milk_1",
    action_type: "task_create",
    human_title: "Add task: Buy Milk",
    target_type: "task",
    target_id: "tsk_milk_1",
    target_title: "Buy Milk",
    target_description: "Full cream 2L",
    target_status: "pending",
    target_created_at: "2026-11-29T08:00:00Z",
    target_updated_at: "2026-11-29T08:00:00Z",
    target_revision: 1,
    compensation_operation: "cancel_created_task",
    completed_at: "2026-11-29T08:00:00Z",
    ...overrides,
  };
}

function makeUndoProposal(
  overrides: Partial<ConfirmationProposalResponse> = {},
): ConfirmationProposalResponse {
  return {
    id: "prop_undo_fin_1",
    operation_type: "undo",
    decision: "undo",
    plan_id: null,
    plan_version: null,
    target_action_ids: [],
    target_record_id: "act_milk_2",
    cancel_linked_reminders: false,
    summary_en: "Undo 'Buy Milk' (task revision 2: cancel_created_task).",
    summary_hi: "'Buy Milk' (task संशोधन 2) को वापस लें।",
    status: "pending",
    created_at_utc: "2026-11-29T09:00:00Z",
    expires_at_utc: "2026-11-29T09:05:00Z",
    consumed_at_utc: null,
    ...overrides,
  };
}

describe("Operation Finality Undo Disambiguation, Option-Lock & Stale Safety", () => {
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
  });

  it("requires explicit candidate disambiguation and 2-step ConfirmationProposal even with no activePlan", async () => {
    const cand1 = makeUndoCand({
      action_id: "act_milk_1",
      target_id: "tsk_milk_1",
      target_description: "Evening store pickup",
      target_revision: 1,
    });
    const cand2 = makeUndoCand({
      action_id: "act_milk_2",
      target_id: "tsk_milk_2",
      target_description: "Organic tetrapack delivery",
      target_revision: 2,
      completed_at: "2026-11-29T08:15:00Z",
    });

    vi.spyOn(autoCoreApi, "routeAssistant").mockResolvedValueOnce({
      route_type: "undo",
      language_detected: "en",
      is_read_only: true,
      requires_confirmation: false,
      message:
        "Found 2 matching eligible records for your undo request. Select the exact target record before generating a confirmation proposal.",
      spoken_feedback:
        "Found 2 matching eligible records for your undo request.",
      undo: {
        target_type: "task",
        entity_query: "Buy Milk",
        needs_disambiguation: true,
        selection_required: true,
        selection_policy: "explicit_target_selection_required",
      },
      undo_candidates: [cand1, cand2],
      confirmation_proposal: null,
    });

    const proposeSpy = vi
      .spyOn(autoCoreApi, "proposeUndo")
      .mockResolvedValueOnce(makeUndoProposal());
    const cancelSpy = vi
      .spyOn(autoCoreApi, "cancelProposal")
      .mockResolvedValue(makeUndoProposal({ status: "cancelled" }));
    const confirmSpy = vi
      .spyOn(autoCoreApi, "confirmProposal")
      .mockRejectedValueOnce(
        new ApiError({
          status: 409,
          code: "CONFIRMATION_TARGET_CHANGED",
          message: "Record changed since confirmation proposal was created (revision mismatch).",
          recoverable: true,
        }),
      );
    const executeUndoSpy = vi.spyOn(autoCoreApi, "executeUndo");

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled(),
    );

    const box = screen.getByLabelText(/Your instruction/i);
    await user.type(box, "Undo task Buy Milk");
    await user.click(screen.getByRole("button", { name: /Review my plan/i }));

    // Both distinguishing descriptions and revision badges render cleanly without auto-proposing
    expect(await screen.findByText(/Evening store pickup/i)).toBeInTheDocument();
    expect(screen.getByText(/Organic tetrapack delivery/i)).toBeInTheDocument();
    expect(screen.getByText(/Rev 1/i)).toBeInTheDocument();
    expect(screen.getByText(/Rev 2/i)).toBeInTheDocument();
    expect(proposeSpy).not.toHaveBeenCalled();
    expect(executeUndoSpy).not.toHaveBeenCalled();

    // Selecting second candidate invokes POST /undo/propose with expected_target_revision=2
    const reviewButtons = screen.getAllByRole("button", {
      name: /Review & undo this record/i,
    });
    expect(reviewButtons).toHaveLength(2);
    await user.click(reviewButtons[1]);

    expect(proposeSpy).toHaveBeenCalledWith({
      action_id: "act_milk_2",
      expected_target_revision: 2,
      expected_target_updated_at: "2026-11-29T08:00:00Z",
      cancel_linked_reminders: false,
    });

    // 2-step ConfirmationProposal card renders even though activePlan === null
    expect(await screen.findByText(/Selected for confirmation/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Undo 'Buy Milk' \(task revision 2: cancel_created_task\)/i),
    ).toBeInTheDocument();

    // Confirming when target changed rejects cleanly via 409 and clears stale proposal card
    await user.click(screen.getByRole("button", { name: /Confirm decision/i }));
    expect(confirmSpy).toHaveBeenCalledWith("prop_undo_fin_1", {
      cancel_linked_reminders: false,
    });
    expect(
      (await screen.findAllByText(/Record changed since confirmation proposal was created/i))
        .length,
    ).toBeGreaterThanOrEqual(1);
    expect(screen.queryByRole("button", { name: /Confirm decision/i })).not.toBeInTheDocument();
    expect(executeUndoSpy).not.toHaveBeenCalled();
    expect(cancelSpy).not.toHaveBeenCalled();
  });

  it("cancels open undo proposal on option toggle and executes completed undo in Hindi Guided Mode", async () => {
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue({
      ...BASE_PREFS,
      ui_language: "hi",
      assisted_mode: true,
    });

    const calCand = makeUndoCand({
      action_id: "act_cal_1",
      target_type: "calendar_event",
      target_id: "evt_1",
      target_title: "Dentist Checkup",
      target_description: "Clinic visit",
      target_revision: 1,
      linked_summary: "1 linked active reminder",
    });

    const initialProposal = makeUndoProposal({
      id: "prop_cal_1",
      target_record_id: "act_cal_1",
      cancel_linked_reminders: false,
      summary_en: "Undo 'Dentist Checkup' (calendar_event revision 1).",
      summary_hi: "'Dentist Checkup' (calendar_event संशोधन 1) को वापस लें।",
    });
    const refreshedProposal = makeUndoProposal({
      id: "prop_cal_2",
      target_record_id: "act_cal_1",
      cancel_linked_reminders: true,
      summary_en: "Undo 'Dentist Checkup' (calendar_event revision 1).",
      summary_hi: "'Dentist Checkup' (calendar_event संशोधन 1) को वापस लें।",
    });

    vi.spyOn(autoCoreApi, "routeAssistant").mockResolvedValueOnce({
      route_type: "undo",
      language_detected: "hi",
      is_read_only: true,
      requires_confirmation: true,
      message: "एक योग्य रिकॉर्ड मिला ('Dentist Checkup').",
      spoken_feedback: "एक योग्य रिकॉर्ड मिला ('Dentist Checkup').",
      undo_candidates: [calCand],
      confirmation_proposal: initialProposal,
    });

    const cancelSpy = vi
      .spyOn(autoCoreApi, "cancelProposal")
      .mockResolvedValueOnce({ ...initialProposal, status: "cancelled" });
    const proposeSpy = vi
      .spyOn(autoCoreApi, "proposeUndo")
      .mockResolvedValueOnce(refreshedProposal);
    const confirmSpy = vi.spyOn(autoCoreApi, "confirmProposal").mockResolvedValueOnce({
      proposal: { ...refreshedProposal, status: "consumed" },
      plan: null,
      undo_result: {
        status: "completed",
        reversible: true,
        already_reverted: false,
        compensating_action_id: "cmp_cal_fin",
        action_id: "act_cal_1",
        plan_id: "plan_milk_1",
        target_type: "calendar_event",
        target_id: "evt_1",
        summary: "Cancelled calendar event 'Dentist Checkup' and linked reminder.",
      },
      message: "Undo completed.",
    });

    const user = userEvent.setup();
    render(<App />);
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /मेरी योजना देखें/i })).toBeEnabled(),
    );

    const box = screen.getByLabelText(/आपका निर्देश/i);
    await user.type(box, "Dentist Checkup पूर्ववत करें");
    await user.click(screen.getByRole("button", { name: /मेरी योजना देखें/i }));

    expect(
      await screen.findByText(/'Dentist Checkup' \(calendar_event संशोधन 1\) को वापस लें।/i),
    ).toBeInTheDocument();

    // Toggling cancel linked reminders cancels old proposal and asks user to refresh proposal
    await user.click(screen.getByLabelText(/जुड़े हुए रिमाइंडर भी रद्द करें/i));
    await waitFor(() => expect(cancelSpy).toHaveBeenCalledWith("prop_cal_1"));
    expect(await screen.findByText(/पूर्ववत विकल्प बदल गए हैं/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /समीक्षा करें और यह रिकॉर्ड पूर्ववत करें/i }));
    expect(proposeSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        action_id: "act_cal_1",
        cancel_linked_reminders: true,
        expected_target_revision: 1,
      }),
    );

    await user.click(await screen.findByRole("button", { name: /निर्णय की पुष्टि करें/i }));
    expect(confirmSpy).toHaveBeenCalledWith("prop_cal_2", {
      cancel_linked_reminders: true,
    });
    expect(
      await screen.findByText(/Cancelled calendar event 'Dentist Checkup'/i),
    ).toBeInTheDocument();
  });

  it("clears stale SettingsView import preview if replace_existing changes and passes preview_id to applyImport", async () => {
    const bundle: ExportBundle = {
      schema_version: "1.0",
      contacts: [{ name: "Aman" }],
      tasks: [],
      calendar_events: [],
      reminders: [],
      templates: [],
    };

    const previewSpy = vi
      .spyOn(autoCoreApi, "previewImport")
      .mockResolvedValueOnce({
        schema_version: "1.0",
        valid: true,
        preview_id: "imp_prev_1",
        preview_hash: "hash_mode_false",
        replace_existing: false,
        expires_at_utc: "2026-11-29T09:10:00Z",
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
      })
      .mockResolvedValueOnce({
        schema_version: "1.0",
        valid: true,
        preview_id: "imp_prev_2",
        preview_hash: "hash_mode_true",
        replace_existing: true,
        expires_at_utc: "2026-11-29T09:10:00Z",
        counts: {
          contacts: { total: 1, new: 0, duplicates: 1 },
          tasks: { total: 0, new: 0, duplicates: 0 },
          calendar_events: { total: 0, new: 0, duplicates: 0 },
          reminders: { total: 0, new: 0, duplicates: 0 },
          templates: { total: 0, new: 0, duplicates: 0 },
        },
        duplicates: {
          contacts: [{ incoming_name: "Aman" }],
          tasks: [],
          calendar_events: [],
          reminders: [],
          templates: [],
          preferences_conflict: false,
        },
      });
    const applySpy = vi.spyOn(autoCoreApi, "applyImport").mockResolvedValueOnce({
      schema_version: "1.0",
      preview_id: "imp_prev_2",
      preview_hash: "hash_mode_true",
      replace_existing: true,
      created: {},
      updated: { contacts: 1 },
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
      new File([JSON.stringify(bundle)], "backup.json", { type: "application/json" }),
    );

    // 1. Preview with replaceExisting=false
    await user.click(screen.getByRole("button", { name: /Preview import/i }));
    expect(previewSpy).toHaveBeenLastCalledWith(bundle, { replaceExisting: false });
    expect(await screen.findByRole("button", { name: /Apply import/i })).toBeEnabled();

    // 2. Toggle Replace existing -> clears active preview & forces fresh option-locked preview
    await user.click(screen.getByLabelText(/Replace existing matching records/i));
    expect(screen.queryByRole("button", { name: /Apply import/i })).not.toBeInTheDocument();
    expect(
      screen.getByText(/Import mode changed\. Preview the import again/i),
    ).toBeInTheDocument();

    // 3. Re-preview -> applies with new preview_id & hash
    await user.click(screen.getByRole("button", { name: /Preview import/i }));
    expect(previewSpy).toHaveBeenLastCalledWith(bundle, { replaceExisting: true });
    await user.click(await screen.findByRole("button", { name: /Apply import/i }));
    const confirmDialog = await screen.findByRole("dialog", { name: /Apply import/i });
    await user.click(within(confirmDialog).getByRole("button", { name: /^Confirm$/i }));

    expect(applySpy).toHaveBeenCalledWith(bundle, true, {
      expectedPreviewHash: "hash_mode_true",
      previewId: "imp_prev_2",
    });
  });
});
