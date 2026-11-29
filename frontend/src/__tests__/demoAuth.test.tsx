import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { autoCoreApi } from "../api/client";
import type { CalendarEvent, Capabilities, Preferences } from "../types/autocore";

const READY_CAPS: Capabilities = {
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
    detail: "Fallback active",
  },
  deterministic_fallback_available: true,
  wispr_flow_input_supported: true,
  supported_action_types: ["calendar_create_event", "calendar_export_ics", "reminder_create"],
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

const SAMPLE_EVENT: CalendarEvent = {
  id: "evt_protected_1",
  action_id: "act_1",
  title: "Protected Demo Checkup",
  start_at_utc: "2026-11-29T05:30:00Z",
  end_at_utc: "2026-11-29T06:30:00Z",
  timezone: "Asia/Kolkata",
  location: "City Clinic",
  description: null,
  ics_uid: "uid-protected-1@autocore.local",
  created_at: "2026-11-28T10:00:00Z",
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Protected Demo Mode Authentication & ICS Blob Downloads", () => {
  const originalCreateObjectURL = URL.createObjectURL;
  const originalRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    window.location.hash = "#/home";
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    URL.createObjectURL = originalCreateObjectURL;
    URL.revokeObjectURL = originalRevokeObjectURL;
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("handles auth-required -> failed 401 -> unlock -> capabilities reload -> protected ICS blob download -> logout", async () => {
    let authenticated = false;
    let capabilitiesLoadCount = 0;

    const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url === "/api/v1/auth/session" && method === "GET") {
        return jsonResponse({
          auth_required: true,
          authenticated,
          mode: "demo_protected",
        });
      }

      if (url === "/api/v1/auth/session" && method === "POST") {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as { token?: string };
        if (parsed.token !== "demo-secret-token") {
          return jsonResponse(
            {
              error: {
                code: "UNAUTHENTICATED",
                message: "Invalid demo access token.",
                details: {},
                recoverable: true,
              },
            },
            401,
          );
        }
        authenticated = true;
        return jsonResponse({
          auth_required: true,
          authenticated: true,
          mode: "demo_protected",
        });
      }

      if (url === "/api/v1/auth/logout" && method === "POST") {
        authenticated = false;
        return jsonResponse({
          auth_required: true,
          authenticated: false,
          mode: "demo_protected",
        });
      }

      if (!authenticated) {
        return jsonResponse(
          {
            error: {
              code: "UNAUTHENTICATED",
              message: "Valid demo access token required in protected demo mode.",
              details: {},
              recoverable: true,
            },
          },
          401,
        );
      }

      if (url === "/api/v1/capabilities") {
        capabilitiesLoadCount += 1;
        return jsonResponse(READY_CAPS);
      }
      if (url === "/api/v1/preferences") {
        return jsonResponse(BASE_PREFS);
      }
      if (url === "/api/v1/reminders/due") {
        return jsonResponse([]);
      }
      if (url.startsWith("/api/v1/calendar/events?")) {
        return jsonResponse([SAMPLE_EVENT]);
      }
      if (url === "/api/v1/calendar/events/evt_protected_1/ics") {
        return new Response("BEGIN:VCALENDAR\r\nSUMMARY:Protected Demo Checkup\r\nEND:VCALENDAR\r\n", {
          status: 200,
          headers: {
            "Content-Type": "text/calendar; charset=utf-8",
            "Content-Disposition": 'attachment; filename="protected-checkup.ics"',
          },
        });
      }

      return jsonResponse({}, 404);
    });

    vi.stubGlobal("fetch", fetchMock);
    const createObjectUrlSpy = vi.fn(() => "blob:http://localhost/protected-ics");
    URL.createObjectURL = createObjectUrlSpy;
    URL.revokeObjectURL = vi.fn();
    const anchorClickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    const user = userEvent.setup();
    render(<App />);

    // 1. Auth-required state opens accessible unlock dialog & blocks capabilities
    const dialog = await screen.findByRole("dialog", { name: /Demo access required/i });
    expect(dialog).toBeInTheDocument();
    expect(capabilitiesLoadCount).toBe(0);
    expect(screen.queryByText(/Demo access locked/i)).not.toBeInTheDocument();

    const tokenInput = within(dialog).getByLabelText(/Demo access token/i) as HTMLInputElement;
    expect(tokenInput.type).toBe("password");

    // 2. Wrong token -> 401 inline error, stays locked, no raw token in storage/URL
    await user.type(tokenInput, "wrong-token");
    await user.click(within(dialog).getByRole("button", { name: /Unlock AutoCore/i }));
    expect(await within(dialog).findByText(/Invalid demo access token\./i)).toBeInTheDocument();
    expect(window.localStorage.length).toBeLessThanOrEqual(2);
    expect(JSON.stringify(window.localStorage)).not.toContain("wrong-token");

    // 3. Successful unlock -> capabilities reload & dialog closes
    await user.clear(tokenInput);
    await user.type(tokenInput, "demo-secret-token");
    await user.click(within(dialog).getByRole("button", { name: /Unlock AutoCore/i }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog", { name: /Demo access required/i })).not.toBeInTheDocument();
    });
    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());
    expect(screen.queryByText(/Technical model details/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Typing & dictation ready/i)).not.toBeInTheDocument();
    expect(capabilitiesLoadCount).toBe(1);
    expect(JSON.stringify(window.localStorage)).not.toContain("demo-secret-token");
    expect(window.location.href).not.toContain("demo-secret-token");

    // 4. Protected ICS blob download works with credentials: "include"
    await user.click(screen.getByRole("link", { name: "Calendar" }));
    expect(await screen.findByText("Protected Demo Checkup")).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: /Download \.ics: Protected Demo Checkup/i }));

    await waitFor(() => expect(createObjectUrlSpy).toHaveBeenCalledTimes(1));
    expect(anchorClickSpy).toHaveBeenCalledTimes(1);
    anchorClickSpy.mockRestore();
    const icsCall = fetchMock.mock.calls.find(([u]) =>
      String(u).includes("/api/v1/calendar/events/evt_protected_1/ics"),
    );
    expect(icsCall).toBeDefined();
    expect(icsCall?.[1]?.credentials).toBe("include");

    // 5. Sign out button locks UI again and reopens unlock dialog
    const signOutBtn = screen.getByRole("button", { name: /Sign out/i });
    await user.click(signOutBtn);

    const relockedDialog = await screen.findByRole("dialog", { name: /Demo access required/i });
    expect(relockedDialog).toBeInTheDocument();
    expect(within(relockedDialog).getByText(/You have signed out of protected demo mode\./i)).toBeInTheDocument();
  });

  it("bypasses unlock dialog and hides Sign out in localhost open mode (auth_required: false)", async () => {
    vi.spyOn(autoCoreApi, "getAuthSession").mockResolvedValue({
      auth_required: false,
      authenticated: true,
      mode: "open",
    });
    vi.spyOn(autoCoreApi, "getCapabilities").mockResolvedValue(READY_CAPS);
    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValue(BASE_PREFS);
    vi.spyOn(autoCoreApi, "listDueReminders").mockResolvedValue([]);

    render(<App />);

    await waitFor(() => expect(screen.getByRole("button", { name: /Review my plan/i })).toBeEnabled());
    expect(screen.queryByText(/Technical model details/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Typing & dictation ready/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: /Demo access required/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Sign out/i })).not.toBeInTheDocument();
  });
});
