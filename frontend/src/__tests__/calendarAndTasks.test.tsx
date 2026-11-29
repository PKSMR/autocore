import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, autoCoreApi, getCalendarIcsDownloadUrl } from "../api/client";
import { AccessibilityProvider } from "../context/AccessibilityContext";
import { CalendarView } from "../features/routes/CalendarView";
import { TasksView } from "../features/routes/TasksView";
import type { CalendarEvent, Preferences, TaskItem } from "../types/autocore";

const BASE_PREFS: Preferences = {
  timezone: "Asia/Kolkata",
  preferred_language: "auto",
  tts_enabled: false,
  text_scale: "normal",
  reduced_motion: false,
  demo_mode_enabled: true,
};

function makeEvent(overrides: Partial<CalendarEvent> & { id: string; title: string }): CalendarEvent {
  return {
    action_id: null,
    start_at_utc: "2026-11-28T10:00:00Z",
    end_at_utc: "2026-11-28T11:00:00Z",
    timezone: "Asia/Kolkata",
    location: null,
    description: null,
    ics_uid: `${overrides.id}@autocore.local`,
    created_at: "2026-11-27T10:00:00Z",
    ...overrides,
  };
}

function makeTask(overrides: Partial<TaskItem> & { id: string; title: string }): TaskItem {
  return {
    action_id: null,
    plan_id: null,
    description: null,
    due_at_utc: null,
    timezone: "Asia/Kolkata",
    status: "pending",
    completed_at: null,
    created_at: "2026-11-27T10:00:00Z",
    ...overrides,
  };
}

function renderWithPrefs(ui: React.ReactElement, prefs: Preferences = BASE_PREFS) {
  vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(prefs);
  return render(<AccessibilityProvider>{ui}</AccessibilityProvider>);
}

describe("CalendarView", () => {
  beforeEach(() => {
    window.localStorage.clear();
    // Fixed reference "now": 2026-11-28T06:00:00Z (11:30 AM IST)
    vi.spyOn(Date, "now").mockReturnValue(new Date("2026-11-28T06:00:00Z").getTime());
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders events chronologically, groups by local date, and separates upcoming vs previous", async () => {
    const events: CalendarEvent[] = [
      makeEvent({
        id: "evt_late",
        title: "Evening Walk",
        start_at_utc: "2026-11-29T12:30:00Z",
        end_at_utc: "2026-11-29T13:30:00Z",
        location: "Cubbon Park",
      }),
      makeEvent({
        id: "evt_past",
        title: "Morning Physiotherapy",
        start_at_utc: "2026-11-28T02:30:00Z",
        end_at_utc: "2026-11-28T03:30:00Z",
        description: "Bring knee brace",
      }),
      makeEvent({
        id: "evt_soon",
        title: "Doctor Appointment",
        start_at_utc: "2026-11-28T09:00:00Z",
        end_at_utc: "2026-11-28T10:00:00Z",
        location: "City Clinic",
      }),
      makeEvent({
        id: "evt_same_day",
        title: "Pharmacy Pickup",
        start_at_utc: "2026-11-28T11:00:00Z",
        end_at_utc: "2026-11-28T11:30:00Z",
      }),
    ];

    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue(events);

    renderWithPrefs(<CalendarView onBackHome={vi.fn()} />);

    expect(await screen.findByText("Doctor Appointment")).toBeInTheDocument();
    expect(
      screen.getByText(/Events are stored locally in AutoCore and can be exported as \.ics files/i),
    ).toBeInTheDocument();

    const upcomingSection = screen.getByRole("region", { name: /Upcoming events/i });
    const previousSection = screen.getByRole("region", { name: /Previous events/i });

    // Upcoming appears before Previous in the DOM
    expect(
      upcomingSection.compareDocumentPosition(previousSection) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();

    // Upcoming events are chronological: Doctor Appointment -> Pharmacy Pickup -> Evening Walk
    const upcomingHeadings = within(upcomingSection).getAllByRole("heading", { level: 4 });
    expect(upcomingHeadings.map((h) => h.textContent)).toEqual([
      "Doctor Appointment",
      "Pharmacy Pickup",
      "Evening Walk",
    ]);

    // Events on 28 Nov and 29 Nov are grouped under two date headings in Upcoming
    const upcomingDateHeadings = within(upcomingSection).getAllByRole("heading", { level: 3 });
    expect(upcomingDateHeadings).toHaveLength(2);
    expect(upcomingDateHeadings[0].textContent).toMatch(/28 Nov 2026/i);
    expect(upcomingDateHeadings[1].textContent).toMatch(/29 Nov 2026/i);

    // Location & description rendered where present
    expect(within(upcomingSection).getByText("City Clinic")).toBeInTheDocument();
    expect(within(previousSection).getByText("Morning Physiotherapy")).toBeInTheDocument();
    expect(within(previousSection).getByText("Bring knee brace")).toBeInTheDocument();
  });

  it("formats dates and times differently in Asia/Kolkata vs UTC", async () => {
    // 2026-11-28T20:00:00Z -> 29 Nov 2026 1:30 am in Asia/Kolkata, vs 28 Nov 2026 8:00 pm in UTC
    const midnightCrossingEvent = makeEvent({
      id: "evt_tz",
      title: "Late Night Call",
      start_at_utc: "2026-11-28T20:00:00Z",
      end_at_utc: "2026-11-28T21:00:00Z",
      timezone: "UTC",
    });

    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([midnightCrossingEvent]);

    const { unmount } = renderWithPrefs(<CalendarView onBackHome={vi.fn()} />, {
      ...BASE_PREFS,
      timezone: "Asia/Kolkata",
    });

    await waitFor(() => {
      expect(screen.getByText(/Sunday, 29 Nov 2026/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/1:30\s*am\s*–\s*2:30\s*am/i)).toBeInTheDocument();
    expect(screen.getByText("(Asia/Kolkata)")).toBeInTheDocument();

    unmount();

    renderWithPrefs(<CalendarView onBackHome={vi.fn()} />, {
      ...BASE_PREFS,
      timezone: "UTC",
    });

    await waitFor(() => {
      expect(screen.getByText(/Saturday, 28 Nov 2026/i)).toBeInTheDocument();
    });
    expect(screen.getByText(/8:00\s*pm\s*–\s*9:00\s*pm/i)).toBeInTheDocument();
    expect(screen.getByText("(UTC)")).toBeInTheDocument();
  });

  it("treats offset-less backend *_utc timestamps as UTC rather than browser-local time", async () => {
    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([
      makeEvent({
        id: "evt_naive_utc",
        title: "Doctor Appointment",
        start_at_utc: "2026-11-28T05:30:00",
        end_at_utc: "2026-11-28T06:30:00",
        timezone: "Asia/Kolkata",
      }),
    ]);

    renderWithPrefs(<CalendarView onBackHome={vi.fn()} />, {
      ...BASE_PREFS,
      timezone: "Asia/Kolkata",
    });

    expect(await screen.findByText("Doctor Appointment")).toBeInTheDocument();
    expect(screen.getByText(/11:00\s*am\s*–\s*12:00\s*pm/i)).toBeInTheDocument();
  });

  it("provides safe .ics download links and fetches full details in an accessible Dialog", async () => {
    const user = userEvent.setup();
    const summaryEvent = makeEvent({
      id: "evt_detail_1",
      title: "Cardiology Follow-up",
      start_at_utc: "2026-11-28T09:00:00Z",
      end_at_utc: "2026-11-28T10:00:00Z",
      location: "Apex Hospital",
    });
    const fullEvent = makeEvent({
      ...summaryEvent,
      description: "Carry previous ECG report",
      ics_uid: "uid-cardio-001@autocore.local",
    });

    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([summaryEvent]);
    const getDetailSpy = vi
      .spyOn(autoCoreApi, "getCalendarEvent")
      .mockResolvedValue(fullEvent);

    renderWithPrefs(<CalendarView onBackHome={vi.fn()} />);

    const downloadLink = await screen.findByRole("link", {
      name: /Download \.ics: Cardiology Follow-up/i,
    });
    expect(downloadLink).toHaveAttribute("href", getCalendarIcsDownloadUrl("evt_detail_1"));
    expect(downloadLink).toHaveAttribute("download", "autocore-evt_detail_1.ics");

    await user.click(screen.getByRole("button", { name: /View details: Cardiology Follow-up/i }));

    expect(getDetailSpy).toHaveBeenCalledWith("evt_detail_1", expect.any(AbortSignal));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Carry previous ECG report")).toBeInTheDocument();
    expect(within(dialog).getByText(/uid-cardio-001@autocore\.local/i)).toBeInTheDocument();
    const dialogDownload = within(dialog).getByRole("link", {
      name: /Download \.ics file for Cardiology Follow-up/i,
    });
    expect(dialogDownload).toHaveAttribute("href", getCalendarIcsDownloadUrl("evt_detail_1"));
    expect(dialogDownload).toHaveAttribute("download", "autocore-evt_detail_1.ics");

    await user.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("renders empty state and navigates home via Create event on Home", async () => {
    const user = userEvent.setup();
    const onBackHome = vi.fn();
    vi.spyOn(autoCoreApi, "listCalendarEvents").mockResolvedValue([]);

    renderWithPrefs(<CalendarView onBackHome={onBackHome} />);

    expect(await screen.findByText(/No calendar events yet/i)).toBeInTheDocument();
    const createButtons = screen.getAllByRole("button", { name: /Create event on Home/i });
    await user.click(createButtons[createButtons.length - 1]);
    expect(onBackHome).toHaveBeenCalledTimes(1);
  });

  it("renders error state and recovers on Try again", async () => {
    const user = userEvent.setup();
    const listSpy = vi
      .spyOn(autoCoreApi, "listCalendarEvents")
      .mockRejectedValueOnce(
        new ApiError({
          status: 503,
          code: "CALENDAR_UNAVAILABLE",
          message: "Calendar storage is temporarily unavailable.",
          recoveryHint: "Wait a moment and retry.",
        }),
      )
      .mockResolvedValueOnce([
        makeEvent({
          id: "evt_recovered",
          title: "Recovered Checkup",
          start_at_utc: "2026-11-28T09:00:00Z",
          end_at_utc: "2026-11-28T10:00:00Z",
        }),
      ]);

    renderWithPrefs(<CalendarView onBackHome={vi.fn()} />);

    expect(await screen.findByText("Could not load calendar events")).toBeInTheDocument();
    expect(screen.getByText("Calendar storage is temporarily unavailable.")).toBeInTheDocument();
    expect(screen.getByText("Wait a moment and retry.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Try again/i }));
    expect(await screen.findByText("Recovered Checkup")).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledTimes(2);
  });
});

describe("TasksView", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("filters All, Pending, and Completed tasks with accessible aria-pressed states and formatted dates", async () => {
    const user = userEvent.setup();
    const tasks: TaskItem[] = [
      makeTask({
        id: "task_1",
        title: "Buy blood pressure monitor",
        description: "Check Omron model",
        due_at_utc: "2026-11-28T10:00:00Z",
        status: "pending",
      }),
      makeTask({
        id: "task_2",
        title: "Call pharmacy",
        status: "completed",
        completed_at: "2026-11-27T12:00:00Z",
      }),
    ];

    vi.spyOn(autoCoreApi, "listTasks").mockResolvedValue(tasks);

    renderWithPrefs(<TasksView onBackHome={vi.fn()} />, {
      ...BASE_PREFS,
      timezone: "Asia/Kolkata",
    });

    expect(await screen.findByText("Buy blood pressure monitor")).toBeInTheDocument();
    expect(screen.getByText("Call pharmacy")).toBeInTheDocument();
    expect(screen.getByText("Check Omron model")).toBeInTheDocument();
    expect(screen.getByText(/Due:.*Asia\/Kolkata/i)).toBeInTheDocument();
    expect(screen.getByText(/Completed:.*Asia\/Kolkata/i)).toBeInTheDocument();

    const allBtn = screen.getByRole("button", { name: /All\s*\(2\)/i });
    const pendingBtn = screen.getByRole("button", { name: /Pending\s*\(1\)/i });
    const completedBtn = screen.getByRole("button", { name: /Completed\s*\(1\)/i });

    expect(allBtn).toHaveAttribute("aria-pressed", "true");
    expect(pendingBtn).toHaveAttribute("aria-pressed", "false");
    expect(completedBtn).toHaveAttribute("aria-pressed", "false");

    await user.click(pendingBtn);
    expect(pendingBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("Buy blood pressure monitor")).toBeInTheDocument();
    expect(screen.queryByText("Call pharmacy")).not.toBeInTheDocument();

    await user.click(completedBtn);
    expect(completedBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByText("Buy blood pressure monitor")).not.toBeInTheDocument();
    expect(screen.getByText("Call pharmacy")).toBeInTheDocument();

    await user.click(allBtn);
    expect(screen.getByText("Buy blood pressure monitor")).toBeInTheDocument();
    expect(screen.getByText("Call pharmacy")).toBeInTheDocument();
  });

  it("completes a pending task and reopens a completed task via PATCH /tasks/{id}", async () => {
    const user = userEvent.setup();
    const initialTask = makeTask({
      id: "task_toggle",
      title: "Refill prescription",
      status: "pending",
    });
    const completedTask: TaskItem = {
      ...initialTask,
      status: "completed",
      completed_at: "2026-11-28T07:00:00Z",
    };
    const reopenedTask: TaskItem = {
      ...initialTask,
      status: "pending",
      completed_at: null,
    };

    vi.spyOn(autoCoreApi, "listTasks").mockResolvedValue([initialTask]);
    const updateSpy = vi
      .spyOn(autoCoreApi, "updateTask")
      .mockResolvedValueOnce(completedTask)
      .mockResolvedValueOnce(reopenedTask);

    renderWithPrefs(<TasksView onBackHome={vi.fn()} />);

    const markCompleteBtn = await screen.findByRole("button", {
      name: /Mark complete: Refill prescription/i,
    });
    await user.click(markCompleteBtn);

    expect(updateSpy).toHaveBeenNthCalledWith(1, "task_toggle", { status: "completed" });
    const reopenBtn = await screen.findByRole("button", {
      name: /Reopen task: Refill prescription/i,
    });
    expect(screen.getByText(/Completed:/i)).toBeInTheDocument();

    await user.click(reopenBtn);
    expect(updateSpy).toHaveBeenNthCalledWith(2, "task_toggle", { status: "pending" });
    expect(
      await screen.findByRole("button", { name: /Mark complete: Refill prescription/i }),
    ).toBeInTheDocument();
  });

  it("edits task title and description and validates required title", async () => {
    const user = userEvent.setup();
    const initialTask = makeTask({
      id: "task_edit",
      title: "Book lab test",
      description: "Fasting required",
    });
    const updatedTask: TaskItem = {
      ...initialTask,
      title: "Book fasting blood test",
      description: "Morning slot at 8 AM",
    };

    vi.spyOn(autoCoreApi, "listTasks").mockResolvedValue([initialTask]);
    const updateSpy = vi.spyOn(autoCoreApi, "updateTask").mockResolvedValue(updatedTask);

    renderWithPrefs(<TasksView onBackHome={vi.fn()} />);

    await user.click(await screen.findByRole("button", { name: /Edit: Book lab test/i }));

    const dialog = await screen.findByRole("dialog");
    const titleInput = within(dialog).getByLabelText(/Task title/i);
    const descInput = within(dialog).getByLabelText(/Description/i);

    await user.clear(titleInput);
    await user.click(within(dialog).getByRole("button", { name: /Save changes/i }));
    expect(within(dialog).getByText(/Task title cannot be empty\./i)).toBeInTheDocument();
    expect(updateSpy).not.toHaveBeenCalled();

    await user.type(titleInput, "Book fasting blood test");
    await user.clear(descInput);
    await user.type(descInput, "Morning slot at 8 AM");
    await user.click(within(dialog).getByRole("button", { name: /Save changes/i }));

    expect(updateSpy).toHaveBeenCalledWith("task_edit", {
      title: "Book fasting blood test",
      description: "Morning slot at 8 AM",
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(screen.getByText("Book fasting blood test")).toBeInTheDocument();
    expect(screen.getByText("Morning slot at 8 AM")).toBeInTheDocument();
  });

  it("prevents duplicate updates to the same task while a PATCH request is in flight", async () => {
    const user = userEvent.setup();
    const task = makeTask({ id: "task_dup", title: "Submit insurance claim" });

    let resolveUpdate!: (value: TaskItem) => void;
    const pendingPromise = new Promise<TaskItem>((resolve) => {
      resolveUpdate = resolve;
    });

    vi.spyOn(autoCoreApi, "listTasks").mockResolvedValue([task]);
    const updateSpy = vi.spyOn(autoCoreApi, "updateTask").mockReturnValue(pendingPromise);

    renderWithPrefs(<TasksView onBackHome={vi.fn()} />);

    const completeBtn = await screen.findByRole("button", {
      name: /Mark complete: Submit insurance claim/i,
    });
    const editBtn = screen.getByRole("button", {
      name: /Edit: Submit insurance claim/i,
    });

    await user.click(completeBtn);

    expect(completeBtn).toBeDisabled();
    expect(editBtn).toBeDisabled();
    await user.click(completeBtn);
    expect(updateSpy).toHaveBeenCalledTimes(1);

    resolveUpdate({
      ...task,
      status: "completed",
      completed_at: "2026-11-28T08:00:00Z",
    });

    expect(
      await screen.findByRole("button", { name: /Reopen task: Submit insurance claim/i }),
    ).toBeEnabled();
  });

  it("keeps authoritative state and surfaces ApiError when task update fails", async () => {
    const user = userEvent.setup();
    const task = makeTask({ id: "task_fail", title: "Pay electricity bill", status: "pending" });

    vi.spyOn(autoCoreApi, "listTasks").mockResolvedValue([task]);
    vi.spyOn(autoCoreApi, "updateTask").mockRejectedValue(
      new ApiError({
        status: 500,
        code: "TASK_UPDATE_FAILED",
        message: "Database write failed.",
        recoveryHint: "Please retry in a moment.",
      }),
    );

    renderWithPrefs(<TasksView onBackHome={vi.fn()} />);

    const completeBtn = await screen.findByRole("button", {
      name: /Mark complete: Pay electricity bill/i,
    });
    await user.click(completeBtn);

    expect(await screen.findByText("Could not update task")).toBeInTheDocument();
    expect(screen.getByText("Database write failed.")).toBeInTheDocument();
    expect(screen.getByText("Please retry in a moment.")).toBeInTheDocument();

    // Status remains Pending — never falsely marked Completed
    const pendingSection = screen.getByRole("region", { name: /Pending tasks/i });
    expect(within(pendingSection).getByText("Pending")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: /Completed tasks/i })).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Mark complete: Pay electricity bill/i }),
    ).toBeEnabled();
  });

  it("renders empty and error states cleanly and supports Create a task on Home", async () => {
    const user = userEvent.setup();
    const onBackHome = vi.fn();
    const listSpy = vi
      .spyOn(autoCoreApi, "listTasks")
      .mockRejectedValueOnce(
        new ApiError({
          status: 502,
          code: "TASKS_UNAVAILABLE",
          message: "Unable to load saved tasks.",
        }),
      )
      .mockResolvedValueOnce([]);

    renderWithPrefs(<TasksView onBackHome={onBackHome} />);

    expect(await screen.findByText("Could not load tasks")).toBeInTheDocument();
    expect(screen.getByText("Unable to load saved tasks.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Try again/i }));
    expect(await screen.findByText(/No tasks yet/i)).toBeInTheDocument();
    expect(listSpy).toHaveBeenCalledTimes(2);

    const createButtons = screen.getAllByRole("button", { name: /Create a task on Home/i });
    await user.click(createButtons[createButtons.length - 1]);
    expect(onBackHome).toHaveBeenCalledTimes(1);
  });
});
