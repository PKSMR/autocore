import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ApiError, autoCoreApi } from "../api/client";
import { AccessibilityProvider } from "../context/AccessibilityContext";
import { CapabilitiesProvider } from "../context/CapabilitiesContext";
import { DueRemindersProvider } from "../context/DueRemindersContext";
import { CalendarView } from "../features/routes/CalendarView";
import { ContactsView } from "../features/routes/ContactsView";
import { HistoryView } from "../features/routes/HistoryView";
import { RemindersView } from "../features/routes/RemindersView";
import { TasksView } from "../features/routes/TasksView";
import { SettingsView } from "../features/settings/SettingsView";
import { resetPwaStateForTests } from "../swRegister";
import type {
  CalendarEvent,
  Capabilities,
  Contact,
  ExportBundle,
  Plan,
  Preferences,
  ReminderItem,
  TaskItem,
  UndoEligibleTargetResponse,
} from "../types/autocore";

const BASE_CAPS: Capabilities = {
  app_name: "AutoCore",
  version: "0.2.0",
  mode: "standalone",
  default_timezone: "Asia/Kolkata",
  stt: { name: "whisper-small", state: "not_installed", provider: "faster_whisper", detail: "Off" },
  llm: { name: "disabled", state: "disabled", provider: "disabled", detail: "Fallback" },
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
  ui_language: "en",
  input_language: "auto",
  assisted_mode: false,
  onboarding_completed: true,
  default_reminder_offset_minutes: 15,
  default_event_duration_minutes: 45,
  briefing_on_startup: false,
};

function makeUndoTarget(
  overrides: Partial<UndoEligibleTargetResponse>,
): UndoEligibleTargetResponse {
  return {
    action_id: "act_undo_1",
    plan_id: "plan_1",
    action_type: "task_create",
    human_title: "Create task",
    target_type: "task",
    target_id: "task_1",
    target_title: "Buy medicine",
    target_updated_at: "2026-11-28T06:00:00Z",
    completed_at: "2026-11-28T06:00:00Z",
    ...overrides,
  };
}

describe("Stage B Routes, Localization, Undo, Aliases & Data Portability", () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    window.localStorage.clear();
    window.location.hash = "#/home";
    document.documentElement.lang = "en";
    document.documentElement.removeAttribute("data-assisted");
    resetPwaStateForTests();
    vi.spyOn(autoCoreApi, "getAuthSession").mockResolvedValue({
      auth_required: false,
      authenticated: true,
      mode: "open",
    });
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(BASE_CAPS);
    let currentPrefs: Preferences = { ...BASE_PREFS };
    vi.spyOn(autoCoreApi, "getPreferences").mockImplementation(async () => currentPrefs);
    vi.spyOn(autoCoreApi, "updatePreferences").mockImplementation(async (patch) => {
      currentPrefs = {
        ...currentPrefs,
        timezone: patch.timezone ?? currentPrefs.timezone,
        preferred_language: patch.preferred_language ?? currentPrefs.preferred_language,
        tts_enabled: patch.tts_enabled ?? currentPrefs.tts_enabled,
        text_scale: patch.text_scale ?? currentPrefs.text_scale,
        reduced_motion: patch.reduced_motion ?? currentPrefs.reduced_motion,
        demo_mode_enabled: patch.demo_mode_enabled ?? currentPrefs.demo_mode_enabled,
        ui_language: patch.ui_language ?? currentPrefs.ui_language,
        input_language: patch.input_language ?? currentPrefs.input_language,
        assisted_mode: patch.assisted_mode ?? currentPrefs.assisted_mode,
        onboarding_completed: patch.onboarding_completed ?? currentPrefs.onboarding_completed,
        default_reminder_offset_minutes:
          "default_reminder_offset_minutes" in patch
            ? (patch.default_reminder_offset_minutes ?? null)
            : currentPrefs.default_reminder_offset_minutes,
        default_event_duration_minutes:
          patch.default_event_duration_minutes ?? currentPrefs.default_event_duration_minutes,
        briefing_on_startup: patch.briefing_on_startup ?? currentPrefs.briefing_on_startup,
      };
      return currentPrefs;
    });
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
  });

  afterEach(() => {
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    resetPwaStateForTests();
  });

  it("switches UI to Hindi (<html lang='hi'>), toggles Guided Mode, updates document.title, focuses #main-content, announces transitions, and handles PWA install/offline", async () => {
    const user = userEvent.setup();
    const promptFn = vi.fn(async () => {});
    const promptEvent = new Event("beforeinstallprompt", { cancelable: true }) as Event & {
      prompt: () => Promise<void>;
      userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
    };
    promptEvent.prompt = promptFn;
    promptEvent.userChoice = Promise.resolve({ outcome: "accepted", platform: "web" });

    render(<App />);

    await waitFor(() => expect(document.title).toBe("Home | AutoCore"));
    expect(document.documentElement.lang).toBe("en");
    expect(screen.queryByRole("button", { name: /Install AutoCore app/i })).not.toBeInTheDocument();

    // Dispatch beforeinstallprompt -> Install button appears
    act(() => {
      window.dispatchEvent(promptEvent);
    });
    const installBtn = await screen.findByRole("button", { name: /Install AutoCore app/i });
    expect(installBtn).toBeInTheDocument();

    await user.click(installBtn);
    await waitFor(() => expect(promptFn).toHaveBeenCalledTimes(1));

    // Toggle EN / हिं
    const hiBtn = screen.getByRole("button", { name: /हिंदी/i });
    await user.click(hiBtn);

    expect(document.documentElement.lang).toBe("hi");
    expect(document.title).toBe("होम | AutoCore");
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ ui_language: "hi" });

    // Toggle Guided Mode
    const guidedBtn = screen.getByRole("button", { name: /मार्गदर्शित मोड/i });
    await user.click(guidedBtn);
    expect(document.documentElement.getAttribute("data-assisted")).toBe("true");
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ assisted_mode: true });

    // Offline notice
    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    expect(await screen.findByText(/आप ऑफ़लाइन हैं/i)).toBeInTheDocument();

    // Navigate to Contacts -> updates title, focuses #main-content, announces outside shell
    vi.spyOn(autoCoreApi, "listContacts").mockResolvedValue([]);
    await user.click(screen.getByRole("link", { name: "संपर्क" }));

    await waitFor(() => expect(document.title).toBe("संपर्क | AutoCore"));
    await waitFor(() =>
      expect(document.activeElement).toBe(document.getElementById("main-content")),
    );
    const liveStatuses = screen.getAllByRole("status", { hidden: true });
    const routeAnnouncer = liveStatuses.find(
      (el) =>
        el.closest("#autocore-app-shell") === null &&
        /संपर्क खोला जा रहा है/.test(el.textContent ?? ""),
    );
    expect(routeAnnouncer).toBeDefined();
  });

  it("localizes DemoAuthPrompt in Hindi when ui_language is hi", async () => {
    window.localStorage.setItem("autocore.uiLanguage", "hi");
    vi.spyOn(autoCoreApi, "getAuthSession").mockResolvedValue({
      auth_required: true,
      authenticated: false,
      mode: "demo_protected",
    });
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue({
      ...BASE_PREFS,
      ui_language: "hi",
    });

    const user = userEvent.setup();
    render(<App />);

    const dialog = await screen.findByRole("dialog", { name: /डेमो प्रवेश आवश्यक है/i });
    expect(within(dialog).getByLabelText(/डेमो एक्सेस टोकन/i)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: /AutoCore अनलॉक करें/i }));
    expect(
      await within(dialog).findByText(/कृपया डेमो एक्सेस टोकन दर्ज करें/i),
    ).toBeInTheDocument();
  });

  it("supports Settings personal context controls, onboarding replay, reset confirmation, and Data Portability export & import", async () => {
    const user = userEvent.setup();
    const createObjectUrlSpy = vi.fn(() => "blob:http://localhost/export");
    URL.createObjectURL = createObjectUrlSpy;
    URL.revokeObjectURL = vi.fn();
    const anchorClickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const resetSpy = vi.spyOn(autoCoreApi, "resetPreferences").mockResolvedValue({
      ...BASE_PREFS,
      ui_language: "en",
      assisted_mode: false,
      default_reminder_offset_minutes: null,
      default_event_duration_minutes: 60,
      briefing_on_startup: false,
    });

    const bundleData: ExportBundle = {
      schema_version: "1.0",
      contacts: [{ name: "Aman" }],
      tasks: [],
      calendar_events: [],
      reminders: [],
      templates: [],
    };
    const exportBundleSpy = vi
      .spyOn(autoCoreApi, "exportBundle")
      .mockResolvedValue(bundleData);
    const exportCsvSpy = vi
      .spyOn(autoCoreApi, "exportCsv")
      .mockResolvedValue({ filename: "autocore-contacts.csv", content: "id,name\n1,Aman", size: 15 });
    const previewImportSpy = vi.spyOn(autoCoreApi, "previewImport").mockResolvedValue({
      schema_version: "1.0",
      valid: true,
      preview_hash: "preview_hash_stage_b",
      counts: {
        contacts: { total: 2, new: 1, duplicates: 1 },
        tasks: { total: 1, new: 1, duplicates: 0 },
        calendar_events: { total: 0, new: 0, duplicates: 0 },
        reminders: { total: 0, new: 0, duplicates: 0 },
        templates: { total: 0, new: 0, duplicates: 0 },
      },
      duplicates: {
        contacts: [{ incoming_name: "Aman", existing_id: "c1", existing_name: "Aman" }],
        tasks: [],
        calendar_events: [],
        reminders: [],
        templates: [],
        preferences_conflict: false,
      },
    });
    const applyImportSpy = vi.spyOn(autoCoreApi, "applyImport").mockResolvedValue({
      schema_version: "1.0",
      replace_existing: true,
      created: { contacts: 1, tasks: 1 },
      updated: { contacts: 1 },
      skipped: {},
    });

    render(
      <CapabilitiesProvider>
        <AccessibilityProvider>
          <SettingsView onBackHome={vi.fn()} />
        </AccessibilityProvider>
      </CapabilitiesProvider>,
    );

    // Wait for prefs load
    await waitFor(() =>
      expect(screen.getByLabelText(/Default event duration/i)).toHaveValue(45),
    );

    // Update input language & startup briefing
    await user.click(screen.getByRole("button", { name: "Hinglish" }));
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({
      input_language: "hinglish",
      preferred_language: "hinglish",
    });

    await user.click(screen.getByLabelText(/Show daily briefing on startup/i));
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ briefing_on_startup: true });

    // Clear reminder offset & save duration
    const durationField = screen.getByLabelText(/Default event duration/i);
    await user.clear(durationField);
    await user.type(durationField, "30");
    await user.click(screen.getByRole("button", { name: /^Clear$/i }));
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({
      default_reminder_offset_minutes: null,
    });
    await user.click(screen.getByRole("button", { name: /^Save$/i }));
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({
      default_event_duration_minutes: 30,
      default_reminder_offset_minutes: null,
    });

    // Replay onboarding guide
    await user.click(screen.getByRole("button", { name: /Open welcome guide/i }));
    const onboardingDialog = await screen.findByRole("dialog", { name: /Welcome to AutoCore/i });
    await user.click(within(onboardingDialog).getByRole("button", { name: /Start using AutoCore/i }));
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ onboarding_completed: true });

    // Reset preferences with confirmation
    await user.click(screen.getByRole("button", { name: /Reset to defaults/i }));
    const resetDialog = await screen.findByRole("dialog", { name: /Reset preferences/i });
    await user.click(within(resetDialog).getByRole("button", { name: /^Confirm$/i }));
    expect(resetSpy).toHaveBeenCalledTimes(1);

    // Data Portability: JSON & CSV exports
    await user.click(screen.getByRole("button", { name: /Export full JSON bundle/i }));
    await waitFor(() => expect(exportBundleSpy).toHaveBeenCalledTimes(1));
    expect(createObjectUrlSpy).toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /^Contacts$/i }));
    await waitFor(() =>
      expect(exportCsvSpy).toHaveBeenCalledWith("contacts", { download: true }),
    );
    await user.click(screen.getByRole("button", { name: /^Calendar$/i }));
    await waitFor(() =>
      expect(exportCsvSpy).toHaveBeenCalledWith("calendar_events", { download: true }),
    );

    // Data Portability: JSON import option binding + preview + duplicate warning + explicit confirm + apply
    const fileInput = screen.getByLabelText(/Import JSON backup/i);
    const importFile = new File([JSON.stringify(bundleData)], "backup.json", {
      type: "application/json",
    });
    await user.upload(fileInput, importFile);

    await user.click(screen.getByLabelText(/Replace existing matching records/i));
    const previewBtn = screen.getByRole("button", { name: /Preview import/i });
    await waitFor(() => expect(previewBtn).toBeEnabled());
    await user.click(previewBtn);
    expect(previewImportSpy).toHaveBeenCalledWith(bundleData, { replaceExisting: true });
    expect(
      await screen.findByText(/Ready to import: 2 contacts, 1 tasks, 0 events/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Contacts: 1 matching existing record/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Apply import/i }));

    const confirmImportDialog = await screen.findByRole("dialog", { name: /Apply import/i });
    await user.click(within(confirmImportDialog).getByRole("button", { name: /^Confirm$/i }));

    expect(applyImportSpy).toHaveBeenCalledWith(bundleData, true, {
      expectedPreviewHash: "preview_hash_stage_b",
    });
    expect(await screen.findByText(/Import completed successfully/i)).toBeInTheDocument();

    anchorClickSpy.mockRestore();
  }, 15000);

  it("manages Contact pronunciation_hint, aliases, and displays duplicate alias conflicts cleanly", async () => {
    const user = userEvent.setup();
    const initialContact: Contact = {
      id: "c_1",
      name: "Dr. Meera",
      phone_e164: "+919800000102",
      email: "meera@clinic.test",
      relationship_label: "doctor",
      aliases: ["doctor", "meera"],
      pronunciation_hint: "Doc-tor Mee-ra",
      is_demo: false,
      created_at: "2026-11-28T05:00:00Z",
      updated_at: "2026-11-28T05:00:00Z",
    };

    vi.spyOn(autoCoreApi, "listContacts").mockResolvedValue([initialContact]);
    const updateSpy = vi
      .spyOn(autoCoreApi, "updateContact")
      .mockRejectedValueOnce(
        new ApiError({
          status: 422,
          code: "VALIDATION_ERROR",
          message: "Alias 'beta' is already used by another contact (Aman Verma).",
          details: {
            conflicts: [
              {
                alias: "beta",
                conflicting_contact_id: "c_2",
                conflicting_contact_name: "Aman Verma",
              },
            ],
          },
        }),
      )
      .mockResolvedValueOnce({
        ...initialContact,
        aliases: ["doctor", "beta"],
        pronunciation_hint: "Mee-ra Ji",
      });

    render(
      <AccessibilityProvider>
        <ContactsView onBackHome={vi.fn()} />
      </AccessibilityProvider>,
    );

    expect(await screen.findByText("Doc-tor Mee-ra")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Edit Dr\. Meera/i }));
    const dialog = await screen.findByRole("dialog", { name: /Edit contact/i });

    const aliasesInput = within(dialog).getByLabelText(/Aliases \/ nicknames/i);
    const hintInput = within(dialog).getByLabelText(/Pronunciation hint/i);

    await user.clear(aliasesInput);
    await user.type(aliasesInput, "doctor, beta");
    await user.clear(hintInput);
    await user.type(hintInput, "Mee-ra Ji");

    await user.click(within(dialog).getByRole("button", { name: /Save changes/i }));

    expect(
      await within(dialog).findByText(/Duplicate alias "beta" conflicts with Aman Verma/i),
    ).toBeInTheDocument();

    await user.click(within(dialog).getByLabelText(/Allow duplicate aliases across contacts/i));
    await user.click(within(dialog).getByRole("button", { name: /Save changes/i }));

    expect(updateSpy).toHaveBeenLastCalledWith("c_1", {
      name: "Dr. Meera",
      phone: "+919800000102",
      email: "meera@clinic.test",
      relationship_label: "doctor",
      aliases: ["doctor", "beta"],
      pronunciation_hint: "Mee-ra Ji",
      allow_duplicate_aliases: true,
    });
    expect(await screen.findByText("Mee-ra Ji")).toBeInTheDocument();
  });

  it("handles Undo confirmation, cancelled/reverted status, history preservation, and honest non-reversible external draft notices", async () => {
    const user = userEvent.setup();

    // 1. TasksView: cancelled task status + Undo completion
    const pendingTask: TaskItem = {
      id: "task_1",
      action_id: "act_task_1",
      plan_id: "plan_1",
      title: "Buy BP strips",
      description: null,
      due_at_utc: null,
      timezone: "Asia/Kolkata",
      status: "pending",
      completed_at: null,
      created_at: "2026-11-28T05:00:00Z",
    };
    const cancelledTask: TaskItem = {
      ...pendingTask,
      id: "task_cancelled",
      action_id: null,
      title: "Old cancelled task",
      status: "cancelled",
    };

    vi.spyOn(autoCoreApi, "listTasks").mockResolvedValue([pendingTask, cancelledTask]);
    vi.spyOn(autoCoreApi, "getEligibleUndo").mockResolvedValue([
      makeUndoTarget({
        action_id: "act_task_1",
        target_type: "task",
        target_id: "task_1",
        target_title: "Buy BP strips",
      }),
    ]);
    const executeUndoSpy = vi.spyOn(autoCoreApi, "executeUndo").mockResolvedValue({
      status: "completed",
      reversible: true,
      already_reverted: false,
      compensating_action_id: "comp_1",
      action_id: "act_task_1",
      plan_id: "plan_1",
      target_type: "task",
      target_id: "task_1",
      summary: "Undid task creation: marked task 'Buy BP strips' as cancelled.",
    });

    const { unmount: unmountTasks } = render(
      <AccessibilityProvider>
        <TasksView onBackHome={vi.fn()} />
      </AccessibilityProvider>,
    );

    expect(await screen.findByText("Old cancelled task")).toBeInTheDocument();
    const cancelledSection = screen.getByRole("region", { name: /Cancelled tasks/i });
    expect(within(cancelledSection).getByText("Cancelled")).toBeInTheDocument();
    expect(
      within(cancelledSection).queryByRole("button", { name: /Mark complete/i }),
    ).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Undo: Buy BP strips/i }));
    const undoDialog = await screen.findByRole("dialog", { name: /Confirm undo/i });
    await user.click(within(undoDialog).getByRole("button", { name: /^Confirm$/i }));

    expect(executeUndoSpy).toHaveBeenCalledWith({
      action_id: "act_task_1",
      expected_target_updated_at: "2026-11-28T06:00:00Z",
      cancel_linked_reminders: undefined,
    });
    expect(await screen.findByText(/Undo completed:/i)).toBeInTheDocument();
    unmountTasks();

    // 2. RemindersView: cancelled reminder badge + Undo
    const schedRem: ReminderItem = {
      id: "rem_1",
      action_id: "act_rem_1",
      plan_id: "plan_2",
      linked_event_id: null,
      linked_task_id: null,
      title: "Evening walk reminder",
      remind_at_utc: "2026-11-29T12:00:00Z",
      timezone: "Asia/Kolkata",
      offset_minutes: null,
      status: "scheduled",
      delivered_at: null,
      created_at: "2026-11-28T05:00:00Z",
    };
    const cancelledRem: ReminderItem = {
      ...schedRem,
      id: "rem_2",
      action_id: null,
      title: "Cancelled morning pill",
      status: "cancelled",
    };
    vi.spyOn(autoCoreApi, "listReminders").mockResolvedValue([schedRem, cancelledRem]);
    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "getEligibleUndo").mockResolvedValue([
      makeUndoTarget({
        action_id: "act_rem_1",
        target_type: "reminder",
        target_id: "rem_1",
        target_title: "Evening walk reminder",
      }),
    ]);
    executeUndoSpy.mockResolvedValueOnce({
      status: "completed",
      reversible: true,
      already_reverted: false,
      compensating_action_id: "comp_2",
      action_id: "act_rem_1",
      plan_id: "plan_2",
      target_type: "reminder",
      target_id: "rem_1",
      summary: "Undid reminder creation.",
    });

    const { unmount: unmountRems } = render(
      <CapabilitiesProvider>
        <AccessibilityProvider>
          <DueRemindersProvider>
            <RemindersView onBackHome={vi.fn()} />
          </DueRemindersProvider>
        </AccessibilityProvider>
      </CapabilitiesProvider>,
    );

    expect(await screen.findByText("Cancelled morning pill")).toBeInTheDocument();
    expect(screen.getAllByText("Cancelled").length).toBeGreaterThanOrEqual(1);

    await user.click(screen.getByRole("button", { name: /Undo: Evening walk reminder/i }));
    const remUndoDialog = await screen.findByRole("dialog", { name: /Confirm undo/i });
    await user.click(within(remUndoDialog).getByRole("button", { name: /^Confirm$/i }));
    expect(await screen.findByText(/Undo completed:/i)).toBeInTheDocument();
    unmountRems();

    // 3. CalendarView: Undo with cancel_linked_reminders checkbox
    const calEvt: CalendarEvent = {
      id: "evt_1",
      action_id: "act_cal_1",
      title: "Dental checkup",
      start_at_utc: "2026-11-29T05:00:00Z",
      end_at_utc: "2026-11-29T06:00:00Z",
      timezone: "Asia/Kolkata",
      location: null,
      description: null,
      ics_uid: "uid_1@autocore.local",
      status: "confirmed",
      created_at: "2026-11-28T05:00:00Z",
    };
    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([calEvt]);
    vi.spyOn(autoCoreApi, "getEligibleUndo").mockResolvedValue([
      makeUndoTarget({
        action_id: "act_cal_1",
        target_type: "calendar_event",
        target_id: "evt_1",
        target_title: "Dental checkup",
      }),
    ]);
    executeUndoSpy.mockResolvedValueOnce({
      status: "completed",
      reversible: true,
      already_reverted: false,
      compensating_action_id: "comp_3",
      action_id: "act_cal_1",
      plan_id: "plan_3",
      target_type: "calendar_event",
      target_id: "evt_1",
      summary: "Undid calendar event creation.",
    });

    const { unmount: unmountCal } = render(
      <AccessibilityProvider>
        <CalendarView onBackHome={vi.fn()} />
      </AccessibilityProvider>,
    );

    await user.click(await screen.findByRole("button", { name: /Undo: Dental checkup/i }));
    const calUndoDialog = await screen.findByRole("dialog", { name: /Confirm undo/i });
    await user.click(within(calUndoDialog).getByLabelText(/Also cancel linked reminders/i));
    await user.click(within(calUndoDialog).getByRole("button", { name: /^Confirm$/i }));
    expect(executeUndoSpy).toHaveBeenLastCalledWith({
      action_id: "act_cal_1",
      expected_target_updated_at: "2026-11-28T06:00:00Z",
      cancel_linked_reminders: true,
    });
    expect(await screen.findByText("Cancelled")).toBeInTheDocument();
    unmountCal();

    // 4. HistoryView: preserves plan history after Undo + shows honest refusal on external drafts/ICS
    const planWithDraft: Plan = {
      id: "plan_hist_1",
      session_id: "sess_1",
      current_version: 1,
      status: "completed",
      status_label: "Completed",
      source_transcript: "Create task and prepare WhatsApp",
      interpretation_mode: "deterministic_fallback",
      summary: "Task and WhatsApp plan",
      timezone: "Asia/Kolkata",
      actions: [
        {
          id: "act_hist_task",
          plan_id: "plan_hist_1",
          plan_version: 1,
          action_type: "task_create",
          execution_order: 1,
          params: { title: "Call clinic" },
          params_hash: "h1",
          depends_on: [],
          data_dependencies: [],
          required_capability: "local_tasks",
          required_permission: "tasks.write.local",
          requires_confirmation: true,
          risk_level: "low",
          status: "completed",
          status_label: "Completed",
          idempotency_key: "k1",
          execution_attempts: 1,
          external_ref: "t_hist",
          human_title: "Create task Call clinic",
          human_description: "Create local task",
          result_summary: "Task created",
          result_payload: {},
          error_code: null,
          error_message: null,
          created_at: "2026-11-28T05:00:00Z",
          updated_at: "2026-11-28T05:00:00Z",
        },
        {
          id: "act_hist_wa",
          plan_id: "plan_hist_1",
          plan_version: 1,
          action_type: "whatsapp_prepare",
          execution_order: 2,
          params: { recipient_query: "Aman", message: "Hello" },
          params_hash: "h2",
          depends_on: [],
          data_dependencies: [],
          required_capability: "whatsapp_link_prepare",
          required_permission: "messaging.prepare.whatsapp",
          requires_confirmation: true,
          risk_level: "medium",
          status: "awaiting_user_action",
          status_label: "Prepared",
          idempotency_key: "k2",
          execution_attempts: 1,
          external_ref: "d_wa",
          human_title: "Prepare WhatsApp for Aman",
          human_description: "WhatsApp draft",
          result_summary: "Draft prepared",
          result_payload: { message: "Hello", whatsapp_url: "https://wa.me/919800000101?text=Hello" },
          error_code: null,
          error_message: null,
          created_at: "2026-11-28T05:00:00Z",
          updated_at: "2026-11-28T05:00:00Z",
        },
      ],
      pending_clarifications: [],
      spoken_summary: "Done",
      created_at: "2026-11-28T05:00:00Z",
      updated_at: "2026-11-28T05:00:00Z",
    };

    vi.spyOn(autoCoreApi, "getHistory").mockResolvedValue([planWithDraft]);
    vi.spyOn(autoCoreApi, "getPlan").mockResolvedValue(planWithDraft);
    vi.spyOn(autoCoreApi, "listDrafts").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "getEligibleUndo").mockResolvedValue([
      makeUndoTarget({
        action_id: "act_hist_task",
        plan_id: "plan_hist_1",
        target_type: "task",
        target_id: "t_hist",
        target_title: "Call clinic",
      }),
    ]);
    executeUndoSpy.mockResolvedValueOnce({
      status: "completed",
      reversible: true,
      already_reverted: false,
      compensating_action_id: "comp_4",
      action_id: "act_hist_task",
      plan_id: "plan_hist_1",
      target_type: "task",
      target_id: "t_hist",
      summary: "Undid task creation.",
    });

    render(
      <AccessibilityProvider>
        <HistoryView onBackHome={vi.fn()} />
      </AccessibilityProvider>,
    );

    expect(await screen.findByText("Task and WhatsApp plan")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Inspect details/i }));

    const histDialog = await screen.findByRole("dialog", { name: /Task and WhatsApp plan/i });
    expect(
      within(histDialog).getByText(
        /Cannot be undone — prepared external drafts and exported \.ics files cannot be recalled/i,
      ),
    ).toBeInTheDocument();

    await user.click(within(histDialog).getByRole("button", { name: /Undo action/i }));
    const confirmHistUndo = await screen.findByRole("dialog", { name: /Confirm undo/i });
    await user.click(within(confirmHistUndo).getByRole("button", { name: /^Confirm$/i }));

    expect(await screen.findByText(/Undo completed:/i)).toBeInTheDocument();
    // Close inspect dialog and verify plan history record is preserved after undo
    await user.click(within(histDialog).getByRole("button", { name: /^Close$/i }));
    expect(screen.getByText("Task and WhatsApp plan")).toBeInTheDocument();
  }, 15000);
});
