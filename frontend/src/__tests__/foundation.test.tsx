import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { autoCoreApi } from "../api/client";
import { Dialog } from "../components/ui";
import type { Capabilities, Preferences } from "../types/autocore";

const BASE_PREFS: Preferences = {
  timezone: "Asia/Kolkata",
  preferred_language: "auto",
  tts_enabled: false,
  text_scale: "normal",
  reduced_motion: false,
  demo_mode_enabled: true,
};

const FALLBACK_CAPS: Capabilities = {
  app_name: "AutoCore",
  version: "0.1.0",
  mode: "standalone",
  default_timezone: "Asia/Kolkata",
  stt: {
    name: "Systran/faster-whisper-small",
    state: "not_installed",
    provider: "faster_whisper",
    detail: "Whisper not installed",
  },
  llm: {
    name: "LFM3-1.7B-Q4_K_M.gguf",
    state: "disabled",
    provider: "disabled",
    detail: "LLM disabled",
  },
  deterministic_fallback_available: true,
  wispr_flow_input_supported: true,
  supported_action_types: ["calendar_create_event", "reminder_create", "whatsapp_prepare"],
  connectors: {},
};

describe("AutoCore Frontend Foundation & Shell", () => {
  beforeEach(() => {
    window.location.hash = "#/home";
    window.localStorage.clear();
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(FALLBACK_CAPS);
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);
    vi.spyOn(autoCoreApi, "updatePreferences").mockImplementation(async (patch) => ({
      timezone: patch.timezone ?? BASE_PREFS.timezone,
      preferred_language: patch.preferred_language ?? BASE_PREFS.preferred_language,
      tts_enabled: patch.tts_enabled ?? BASE_PREFS.tts_enabled,
      text_scale: patch.text_scale ?? BASE_PREFS.text_scale,
      reduced_motion: patch.reduced_motion ?? BASE_PREFS.reduced_motion,
      demo_mode_enabled: patch.demo_mode_enabled ?? BASE_PREFS.demo_mode_enabled,
    }));
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders truthful fallback readiness when Whisper is unavailable and keeps mic disabled", async () => {
    render(<App />);

    expect(
      screen.getByRole("heading", { level: 1, name: /YOUR VOICE\. YOUR CONTROL\./i }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Skip to main content/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Your instruction/i)).toBeInTheDocument();

    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());
    expect(screen.queryByText(/Technical model details/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Typing & dictation ready/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Voice-first command workspace/i)).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Voice recording unavailable|Microphone recording unsupported/i }),
    ).toBeDisabled();
  });

  it("disables command submission honestly when backend is unavailable", async () => {
    vi.spyOn(autoCoreApi, "getCapabilities").mockRejectedValue(new Error("Offline"));
    render(<App />);

    expect((await screen.findAllByText(/Backend unavailable/i)).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Review my plan/i })).toBeDisabled();
  });

  it("populates the instruction textarea when an example is clicked without submitting", async () => {
    const interpretSpy = vi.spyOn(autoCoreApi, "interpretCommand");
    const user = userEvent.setup();
    render(<App />);

    const exampleBtn = screen.getByRole("button", {
      name: /Schedule a doctor appointment tomorrow at 11 AM\./i,
    });
    await user.click(exampleBtn);

    const textarea = screen.getByLabelText(/Your instruction/i) as HTMLTextAreaElement;
    expect(textarea.value).toBe("Schedule a doctor appointment tomorrow at 11 AM.");
    expect(document.activeElement).toBe(textarea);
    expect(interpretSpy).not.toHaveBeenCalled();

    await user.type(textarea, " Also add a reminder.");
    expect(textarea.value).toBe(
      "Schedule a doctor appointment tomorrow at 11 AM. Also add a reminder.",
    );
  });

  it("supports hash-based navigation across routes and updates aria-current", async () => {
    const user = userEvent.setup();
    render(<App />);

    const contactsLink = screen.getByRole("link", { name: "Contacts" });
    await user.click(contactsLink);

    expect(window.location.hash).toBe("#/contacts");
    expect(screen.getByRole("heading", { level: 1, name: "CONTACTS" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Contacts" })).toHaveAttribute("aria-current", "page");

    act(() => {
      window.location.hash = "#/history";
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    });
    expect(await screen.findByRole("heading", { level: 1, name: "HISTORY" })).toBeInTheDocument();
  });

  it("opens and closes the accessible mobile navigation drawer with Escape", async () => {
    const user = userEvent.setup();
    render(<App />);

    const menuButton = screen.getByRole("button", { name: /Menu/i });
    await user.click(menuButton);

    const drawer = screen.getByRole("dialog", { name: /Navigation menu/i });
    expect(drawer).toBeInTheDocument();
    expect(within(drawer).getByRole("link", { name: "Tasks" })).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: /Navigation menu/i })).not.toBeInTheDocument();
    expect(document.activeElement).toBe(menuButton);
  });

  it("syncs text scale and reduced motion preferences without overwriting server data before initial load", async () => {
    const user = userEvent.setup();
    render(<App />);

    await waitFor(() => expect(autoCoreApi.getPreferences).toHaveBeenCalledTimes(1));

    await user.click(screen.getByRole("link", { name: /Accessibility & settings/i }));
    await user.click(screen.getByRole("button", { name: /Large \(112\.5%\)/i }));
    expect(document.documentElement.getAttribute("data-text-scale")).toBe("large");
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ text_scale: "large" });

    await user.click(screen.getByRole("button", { name: /Reduced motion/i }));
    expect(document.documentElement.getAttribute("data-reduced-motion")).toBe("true");
    expect(autoCoreApi.updatePreferences).toHaveBeenCalledWith({ reduced_motion: true });
  });

  it("manages Dialog focus and closes on Escape", async () => {
    const user = userEvent.setup();
    let closed = false;
    render(
      <Dialog open={true} onClose={() => { closed = true; }} title="Confirm action">
        <p>Review details carefully.</p>
      </Dialog>,
    );

    expect(screen.getByRole("dialog", { name: "Confirm action" })).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(closed).toBe(true);
  });

  it("moves focus via skip-to-content link from non-home routes without redirecting to Home, and keeps Dialog focus stable across parent re-renders", async () => {
    const user = userEvent.setup();
    window.location.hash = "#/contacts";
    const { rerender } = render(<App />);

    expect(await screen.findByRole("heading", { level: 1, name: "CONTACTS" })).toBeInTheDocument();
    const skipLink = screen.getByRole("link", { name: /Skip to main content/i });
    await user.click(skipLink);

    expect(window.location.hash).toBe("#/contacts");
    expect(document.activeElement).toBe(document.getElementById("main-content"));

    const trigger = document.createElement("button");
    document.body.appendChild(trigger);
    trigger.focus();

    const firstClose = vi.fn();
    rerender(
      <Dialog open={true} onClose={firstClose} title="Stable focus dialog">
        <button type="button">First</button>
        <button type="button">Second</button>
      </Dialog>,
    );
    const secondBtn = screen.getByRole("button", { name: "Second" });
    secondBtn.focus();
    expect(document.activeElement).toBe(secondBtn);

    // Passing a new inline onClose on re-render must NOT steal focus away from Second
    rerender(
      <Dialog open={true} onClose={vi.fn()} title="Stable focus dialog">
        <button type="button">First</button>
        <button type="button">Second</button>
      </Dialog>,
    );
    expect(document.activeElement).toBe(secondBtn);
    trigger.remove();
  });

  it("renders utility header titles without subtitles or backend status badges across all seven routes in EN and HI while keeping header controls", async () => {
    const user = userEvent.setup();
    render(<App />);

    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());
    expect(screen.queryByText(/Technical model details/i)).not.toBeInTheDocument();

    // Language selector and Guided mode controls remain in the utility header
    const enBtn = screen.getByRole("button", { name: "EN (English)" });
    const hiBtn = screen.getByRole("button", { name: /हिं \(हिंदी\)/ });
    const guidedBtn = screen.getByRole("button", { name: /^Guided mode$/i });
    expect(enBtn).toHaveAttribute("aria-pressed", "true");
    expect(hiBtn).toHaveAttribute("aria-pressed", "false");
    expect(guidedBtn).toHaveAttribute("aria-pressed", "false");

    const routesEn = [
      { hash: "#/home", title: "Home", desc: "Voice-first command workspace" },
      { hash: "#/history", title: "History", desc: "Recent plans and execution records" },
      { hash: "#/contacts", title: "Contacts", desc: "Manage recipients for messages and emails" },
      { hash: "#/calendar", title: "Calendar", desc: "Local agenda and iCalendar exports" },
      { hash: "#/tasks", title: "Tasks", desc: "Pending and completed tasks" },
      { hash: "#/reminders", title: "Reminders", desc: "Due and upcoming reminders" },
      { hash: "#/settings", title: "Accessibility & settings", desc: "Language, guided mode, text size, and data controls" },
    ];

    for (const r of routesEn) {
      act(() => {
        window.location.hash = r.hash;
        window.dispatchEvent(new HashChangeEvent("hashchange"));
      });
      await waitFor(() => {
        expect(screen.queryByText(r.desc)).not.toBeInTheDocument();
      });
      expect(screen.getAllByText(r.title).length).toBeGreaterThanOrEqual(1);
      expect(screen.queryByText(/Typing & dictation ready/i)).not.toBeInTheDocument();
      expect(screen.queryByText(/Checking backend/i)).not.toBeInTheDocument();
    }

    await user.click(hiBtn);
    await waitFor(() => {
      expect(document.documentElement.lang).toBe("hi");
    });

    const routesHi = [
      { hash: "#/home", title: "होम", desc: "आवाज़-आधारित निर्देश कार्यक्षेत्र" },
      { hash: "#/history", title: "इतिहास", desc: "हाल की योजनाएं और निष्पादन रिकॉर्ड" },
      { hash: "#/contacts", title: "संपर्क", desc: "संदेश और ईमेल प्राप्तकर्ताओं को प्रबंधित करें" },
      { hash: "#/calendar", title: "कैलेंडर", desc: "स्थानीय समय-सारणी और iCalendar निर्यात" },
      { hash: "#/tasks", title: "कार्य", desc: "लंबित और पूर्ण कार्य" },
      { hash: "#/reminders", title: "रिमाइंडर", desc: "देय और आगामी रिमाइंडर" },
      { hash: "#/settings", title: "सुलभता और सेटिंग्स", desc: "भाषा, मार्गदर्शित मोड, अक्षर आकार और डेटा नियंत्रण" },
    ];

    for (const r of routesHi) {
      act(() => {
        window.location.hash = r.hash;
        window.dispatchEvent(new HashChangeEvent("hashchange"));
      });
      await waitFor(() => {
        expect(screen.queryByText(r.desc)).not.toBeInTheDocument();
      });
      expect(screen.getAllByText(r.title).length).toBeGreaterThanOrEqual(1);
      expect(screen.queryByText(/टाइपिंग और डिक्टेशन तैयार हैं/i)).not.toBeInTheDocument();
    }
  });
});
