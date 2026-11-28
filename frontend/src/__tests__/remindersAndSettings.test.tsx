import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { ApiError, autoCoreApi } from "../api/client";
import type { Capabilities, Preferences, ReminderItem } from "../types/autocore";

const READY_CAPS: Capabilities = {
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
  supported_action_types: ["reminder_create"],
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

function makeReminder(overrides?: Partial<ReminderItem>): ReminderItem {
  return {
    id: "rem_1",
    action_id: "act_1",
    plan_id: "pln_1",
    linked_event_id: "evt_1",
    linked_task_id: null,
    title: "Take morning medicine",
    remind_at_utc: "2026-11-27T14:30:00Z",
    timezone: "Asia/Kolkata",
    offset_minutes: 30,
    status: "scheduled",
    delivered_at: null,
    created_at: "2026-11-27T10:00:00Z",
    ...overrides,
  };
}

describe("Due Reminders Polling, RemindersView & Settings Synchronization", () => {
  beforeEach(() => {
    window.location.hash = "#/home";
    window.localStorage.clear();
    Object.defineProperty(document, "visibilityState", {
      value: "visible",
      configurable: true,
    });
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(READY_CAPS);
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
    vi.spyOn(autoCoreApi, "updatePreferences").mockImplementation(async (patch) => ({
      timezone: patch.timezone ?? BASE_PREFS.timezone,
      preferred_language: patch.preferred_language ?? BASE_PREFS.preferred_language,
      tts_enabled: patch.tts_enabled ?? BASE_PREFS.tts_enabled,
      text_scale: patch.text_scale ?? BASE_PREFS.text_scale,
      reduced_motion: patch.reduced_motion ?? BASE_PREFS.reduced_motion,
      demo_mode_enabled: patch.demo_mode_enabled ?? BASE_PREFS.demo_mode_enabled,
    }));
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "listReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([]);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("polls due reminders initially, every 30s, on visibility return, deduplicates by id, never auto-acknowledges, and cleans up timers", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const rem1 = makeReminder({ id: "rem_due_1", title: "Take evening medicine" });
    const dueSpy = vi
      .spyOn(autoCoreApi, "listDueReminders")
      .mockResolvedValueOnce([rem1, rem1]) // duplicate in single response
      .mockResolvedValueOnce([rem1]) // 30s poll
      .mockResolvedValueOnce([rem1]); // visibilitychange poll
    const ackSpy = vi.spyOn(autoCoreApi, "acknowledgeReminder");

    const { unmount } = render(<App />);

    await waitFor(() => expect(dueSpy).toHaveBeenCalledTimes(1));
    // Deduplicated to 1 banner item
    expect(await screen.findByText("Take evening medicine")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Acknowledge$/i })).toHaveLength(1);
    expect(ackSpy).not.toHaveBeenCalled();

    // Advance 30s -> triggers second poll
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(dueSpy).toHaveBeenCalledTimes(2);
    expect(ackSpy).not.toHaveBeenCalled();

    // Document becomes visible again -> triggers immediate refresh
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await waitFor(() => expect(dueSpy).toHaveBeenCalledTimes(3));

    // Unmount cleans up timer -> advancing another 30s does not poll
    unmount();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    expect(dueSpy).toHaveBeenCalledTimes(3);
  });

  it("announces newly due reminders at most once per session when tts_enabled is true", async () => {
    const speakMock = vi.fn();
    vi.stubGlobal(
      "SpeechSynthesisUtterance",
      class {
        text: string;
        lang = "";
        constructor(t: string) {
          this.text = t;
        }
      },
    );
    vi.stubGlobal("speechSynthesis", {
      speaking: false,
      cancel: vi.fn(),
      speak: speakMock,
      getVoices: () => [],
    });

    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue({
      ...BASE_PREFS,
      tts_enabled: true,
    });

    const rem1 = makeReminder({ id: "rem_tts_1", title: "Drink water" });
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([rem1]);

    render(<App />);
    await waitFor(() => expect(speakMock).toHaveBeenCalledTimes(1));

    // Trigger visibilitychange poll returning the same reminder ID -> must NOT speak again
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await waitFor(() => expect(autoCoreApi.listDueReminders).toHaveBeenCalledTimes(2));
    expect(speakMock).toHaveBeenCalledTimes(1);
  });

  it("renders RemindersView with due, scheduled, and acknowledged reminders and updates from backend acknowledgement", async () => {
    const dueRem = makeReminder({ id: "rem_due", title: "Medicine due" });
    const upcomingRem = makeReminder({
      id: "rem_up",
      title: "Doctor follow-up",
      remind_at_utc: "2026-11-29T04:30:00Z",
    });
    const deliveredRem = makeReminder({
      id: "rem_done",
      title: "Morning stretch",
      status: "delivered",
      delivered_at: "2026-11-27T04:00:00Z",
    });

    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([dueRem]);
    vi.spyOn(autoCoreApi, "listReminders").mockResolvedValue([dueRem, upcomingRem, deliveredRem]);
    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([
      {
        id: "evt_1",
        action_id: "act_cal",
        title: "Cardiology Visit",
        start_at_utc: "2026-11-29T05:30:00Z",
        end_at_utc: "2026-11-29T06:30:00Z",
        timezone: "Asia/Kolkata",
        location: null,
        description: null,
        ics_uid: "uid1",
        created_at: "2026-11-27T10:00:00Z",
      },
    ]);
    const ackSpy = vi.spyOn(autoCoreApi, "acknowledgeReminder").mockResolvedValueOnce({
      ...dueRem,
      status: "delivered",
      delivered_at: "2026-11-27T16:40:00Z",
    });

    const user = userEvent.setup();
    window.location.hash = "#/reminders";
    render(<App />);

    expect(await screen.findByRole("heading", { level: 1, name: "REMINDERS" })).toBeInTheDocument();
    expect(await screen.findByText("Doctor follow-up")).toBeInTheDocument();
    expect(screen.getAllByText(/Linked event: Cardiology Visit/i).length).toBeGreaterThan(0);

    // Acknowledge from RemindersView list (2nd Acknowledge button; 1st is in global banner)
    const ackButtons = screen.getAllByRole("button", { name: /Acknowledge reminder/i });
    await user.click(ackButtons[0]);

    expect(ackSpy).toHaveBeenCalledWith("rem_due");
    await waitFor(() => expect(screen.queryByText("1 due reminder")).not.toBeInTheDocument());
  });

  it("syncs timezone, language, and demo_mode_enabled on SettingsView and preserves local fallback offline", async () => {
    const user = userEvent.setup();
    window.location.hash = "#/settings";
    render(<App />);

    expect(await screen.findByText(/Preferences synced with AutoCore/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Preferred input language guides speech transcription/i),
    ).toBeInTheDocument();

    const tzSelect = screen.getByLabelText(/Timezone/i);
    await user.selectOptions(tzSelect, "UTC");
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ timezone: "UTC" });

    await user.click(screen.getByRole("button", { name: /^Disabled$/i }));
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ demo_mode_enabled: false });

    // Offline fallback test
    vi.spyOn(autoCoreApi, "updatePreferences").mockRejectedValueOnce(
      new ApiError({ status: 0, code: "NETWORK_ERROR", message: "Offline" }),
    );
    await user.click(screen.getByRole("button", { name: /Extra large \(125%\)/i }));
    expect(document.documentElement.getAttribute("data-text-scale")).toBe("xl");
    expect(await screen.findByText(/Saved locally — backend sync unavailable/i)).toBeInTheDocument();
  });

  it("renders offset-less backend remind_at_utc timestamps in the configured timezone", async () => {
    const naiveUtcRem = makeReminder({
      id: "rem_naive_utc",
      title: "Morning medicine reminder",
      remind_at_utc: "2026-11-28T04:30:00",
      status: "scheduled",
    });
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "listReminders").mockResolvedValue([naiveUtcRem]);
    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([]);

    window.location.hash = "#/reminders";
    render(<App />);

    expect(await screen.findByText("Morning medicine reminder")).toBeInTheDocument();
    expect(screen.getByText(/10:00\s*am/i)).toBeInTheDocument();
  });
});
