/// <reference types="node" />
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { autoCoreApi } from "../api/client";
import { AccessibilityProvider, useAccessibility } from "../context/AccessibilityContext";
import { useSpeechFeedback } from "../hooks/useSpeechFeedback";
import {
  checkTranslationParity,
  en,
  formatDateTime,
  formatNumber,
  hi,
  pluralize,
  REQUIRED_TRANSLATION_KEYS,
  translate,
} from "../i18n";
import {
  applySwUpdate,
  promptPwaInstall,
  registerServiceWorker,
  resetPwaStateForTests,
  usePwaInstall,
} from "../swRegister";
import type { PreferencesResponse } from "../types/autocore";

const FRONTEND_ROOT = path.resolve(__dirname, "..", "..");

function readPngDimensions(filePath: string): { validHeader: boolean; width: number; height: number } {
  const buf = fs.readFileSync(filePath);
  const pngMagic = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  const validHeader = buf.length >= 24 && buf.subarray(0, 8).equals(pngMagic);
  const width = buf.readUInt32BE(16);
  const height = buf.readUInt32BE(20);
  return { validHeader, width, height };
}

describe("Stage B i18n, AccessibilityContext, Speech Synthesis & PWA Shell", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.lang = "en";
    document.documentElement.removeAttribute("data-assisted");
    resetPwaStateForTests();
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    resetPwaStateForTests();
  });

  it("maintains 100% key and placeholder parity between English and Hindi catalogs", () => {
    expect(REQUIRED_TRANSLATION_KEYS.length).toBeGreaterThan(100);
    const report = checkTranslationParity();
    expect(report.missingInHi).toEqual([]);
    expect(report.extraInHi).toEqual([]);
    expect(report.emptyInEn).toEqual([]);
    expect(report.emptyInHi).toEqual([]);
    expect(report.placeholderMismatches).toEqual([]);

    for (const key of REQUIRED_TRANSLATION_KEYS) {
      expect(typeof en[key]).toBe("string");
      expect(en[key].trim().length).toBeGreaterThan(0);
      expect(typeof hi[key]).toBe("string");
      expect(hi[key].trim().length).toBeGreaterThan(0);
    }
  });

  it("supports interpolation, English fallback, pluralize, and locale-aware Intl formatting", () => {
    expect(translate("hi", "home.charCount", { count: 42, max: 1000 })).toBe("42 / 1000 अक्षर");
    expect(translate("hi", "app.name")).toBe("AutoCore");
    // Missing key falls back cleanly to English catalog or key name
    expect(translate("hi", "nonexistent.key")).toBe("nonexistent.key");

    expect(
      pluralize("en", 1, { one: "{count} item", other: "{count} items" }),
    ).toBe("1 item");
    expect(
      pluralize("en", 3, { one: "{count} item", other: "{count} items" }),
    ).toBe("3 items");

    const formattedDateEn = formatDateTime("2026-11-28T10:30:00Z", "en", "Asia/Kolkata");
    const formattedDateHi = formatDateTime("2026-11-28T10:30:00Z", "hi", "Asia/Kolkata");
    expect(formattedDateEn.length).toBeGreaterThan(4);
    expect(formattedDateHi.length).toBeGreaterThan(4);
    expect(formatNumber(12345, "en")).toContain("12,345");
  });

  it("updates <html lang>, data-assisted, t(), and syncs extended preferences including resetPreferences", async () => {
    const initialPrefs: PreferencesResponse = {
      timezone: "Asia/Kolkata",
      preferred_language: "auto",
      tts_enabled: true,
      text_scale: "normal",
      reduced_motion: false,
      demo_mode_enabled: true,
      ui_language: "en",
      input_language: "auto",
      assisted_mode: false,
      onboarding_completed: false,
      default_reminder_offset_minutes: 15,
      default_event_duration_minutes: 45,
      briefing_on_startup: true,
    };

    vi.spyOn(autoCoreApi, "getPreferences").mockResolvedValueOnce(initialPrefs);
    vi.spyOn(autoCoreApi, "updatePreferences").mockImplementation(async (patch) => ({
      ...initialPrefs,
      timezone: patch.timezone ?? initialPrefs.timezone,
      preferred_language: patch.preferred_language ?? initialPrefs.preferred_language,
      tts_enabled: patch.tts_enabled ?? initialPrefs.tts_enabled,
      text_scale: patch.text_scale ?? initialPrefs.text_scale,
      reduced_motion: patch.reduced_motion ?? initialPrefs.reduced_motion,
      demo_mode_enabled: patch.demo_mode_enabled ?? initialPrefs.demo_mode_enabled,
      ui_language: patch.ui_language ?? initialPrefs.ui_language,
      input_language: patch.input_language ?? initialPrefs.input_language,
      assisted_mode: patch.assisted_mode ?? initialPrefs.assisted_mode,
      onboarding_completed: patch.onboarding_completed ?? initialPrefs.onboarding_completed,
      default_reminder_offset_minutes:
        "default_reminder_offset_minutes" in patch
          ? (patch.default_reminder_offset_minutes ?? null)
          : initialPrefs.default_reminder_offset_minutes,
      default_event_duration_minutes:
        patch.default_event_duration_minutes ?? initialPrefs.default_event_duration_minutes,
      briefing_on_startup: patch.briefing_on_startup ?? initialPrefs.briefing_on_startup,
    }));
    vi.spyOn(autoCoreApi, "resetPreferences").mockResolvedValueOnce({
      ...initialPrefs,
      ui_language: "en",
      assisted_mode: false,
      default_reminder_offset_minutes: null,
      default_event_duration_minutes: 60,
      briefing_on_startup: false,
    });

    function Probe() {
      const {
        uiLanguage,
        setUiLanguage,
        assistedMode,
        setAssistedMode,
        defaultEventDurationMinutes,
        briefingOnStartup,
        resetPreferences,
        t,
      } = useAccessibility();
      return (
        <div>
          <span data-testid="lang">{uiLanguage}</span>
          <span data-testid="assisted">{String(assistedMode)}</span>
          <span data-testid="duration">{defaultEventDurationMinutes}</span>
          <span data-testid="briefing">{String(briefingOnStartup)}</span>
          <span data-testid="label">{t("nav.home")}</span>
          <button type="button" onClick={() => setUiLanguage("hi")}>
            Switch HI
          </button>
          <button type="button" onClick={() => setAssistedMode(true)}>
            Enable Assisted
          </button>
          <button type="button" onClick={() => void resetPreferences()}>
            Reset Prefs
          </button>
        </div>
      );
    }

    const user = userEvent.setup();
    render(
      <AccessibilityProvider>
        <Probe />
      </AccessibilityProvider>,
    );

    await waitFor(() => expect(screen.getByTestId("duration")).toHaveTextContent("45"));
    expect(document.documentElement.lang).toBe("en");
    expect(document.documentElement.getAttribute("data-assisted")).toBe("false");
    expect(screen.getByTestId("label")).toHaveTextContent("Home");

    await user.click(screen.getByRole("button", { name: "Switch HI" }));
    expect(document.documentElement.lang).toBe("hi");
    expect(screen.getByTestId("label")).toHaveTextContent("होम");

    await user.click(screen.getByRole("button", { name: "Enable Assisted" }));
    expect(document.documentElement.getAttribute("data-assisted")).toBe("true");

    await user.click(screen.getByRole("button", { name: "Reset Prefs" }));
    await waitFor(() => expect(document.documentElement.lang).toBe("en"));
    expect(document.documentElement.getAttribute("data-assisted")).toBe("false");
    expect(screen.getByTestId("duration")).toHaveTextContent("60");
    expect(screen.getByTestId("briefing")).toHaveTextContent("false");
  });

  it("handles async speechSynthesis voiceschanged loading, replay, route/plan cancel, and secret guards", () => {
    const cancelMock = vi.fn();
    const speakMock = vi.fn();
    let voicesChangedCb: (() => void) | null = null;
    let availableVoices: SpeechSynthesisVoice[] = [];

    class MockUtterance {
      text: string;
      lang = "";
      voice: SpeechSynthesisVoice | null = null;
      onstart: (() => void) | null = null;
      onend: (() => void) | null = null;
      onerror: (() => void) | null = null;
      constructor(t: string) {
        this.text = t;
      }
    }

    vi.stubGlobal("SpeechSynthesisUtterance", MockUtterance);
    vi.stubGlobal("speechSynthesis", {
      cancel: cancelMock,
      speak: speakMock,
      getVoices: () => availableVoices,
      addEventListener: (event: string, cb: () => void) => {
        if (event === "voiceschanged") voicesChangedCb = cb;
      },
      removeEventListener: vi.fn(),
    });

    const { result, rerender } = renderHook(
      ({ planKey, uiLanguage }: { planKey: string; uiLanguage: "en" | "hi" }) =>
        useSpeechFeedback({
          enabled: true,
          preferredLanguage: uiLanguage,
          uiLanguage,
          planKey,
          routeKey: "home",
        }),
      { initialProps: { planKey: "p1:v1", uiLanguage: "hi" as "en" | "hi" } },
    );

    // Async voiceschanged populates Hindi voice
    availableVoices = [
      { lang: "en-IN", name: "English India" } as SpeechSynthesisVoice,
      { lang: "hi-IN", name: "Hindi India" } as SpeechSynthesisVoice,
    ];
    act(() => {
      voicesChangedCb?.();
    });

    expect(result.current.voiceAvailable).toBe(true);

    act(() => {
      result.current.speak("आज कोई मीटिंग नहीं है।");
    });
    expect(speakMock).toHaveBeenCalledTimes(1);
    const spokenUtterance = speakMock.mock.calls[0][0] as MockUtterance;
    expect(spokenUtterance.lang).toBe("hi-IN");
    expect(result.current.spokenNotice).toBeNull();

    // Replay repeats last spoken text and cancels obsolete speech first
    act(() => {
      result.current.replay();
    });
    expect(speakMock).toHaveBeenCalledTimes(2);
    expect(cancelMock).toHaveBeenCalled();

    // Plan version change cancels active speech automatically
    const cancelBefore = cancelMock.mock.calls.length;
    rerender({ planKey: "p1:v2", uiLanguage: "hi" });
    expect(cancelMock.mock.calls.length).toBeGreaterThan(cancelBefore);

    // Never speak sensitive tokens
    const speakBeforeSecret = speakMock.mock.calls.length;
    act(() => {
      result.current.speak("Bearer super_secret_token_12345");
    });
    expect(speakMock.mock.calls.length).toBe(speakBeforeSecret);
    expect(result.current.spokenNotice).toMatch(/never read aloud/i);
  });

  it("ships a valid manifest.webmanifest and valid 192x192 + 512x512 PNG and SVG icons", () => {
    const manifestPath = path.join(FRONTEND_ROOT, "public", "manifest.webmanifest");
    const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8")) as {
      id: string;
      name: string;
      short_name: string;
      start_url: string;
      scope: string;
      display: string;
      theme_color: string;
      background_color: string;
      icons: { src: string; sizes: string; type: string }[];
    };

    expect(manifest.id).toBe("/");
    expect(manifest.start_url).toBe("/");
    expect(manifest.scope).toBe("/");
    expect(manifest.display).toBe("standalone");
    expect(manifest.name).toBe("AutoCore");
    expect(manifest.short_name).toBe("AutoCore");
    expect(manifest.theme_color).toBe("#008080");
    expect(manifest.background_color).toBe("#ffffff");

    const icon192 = readPngDimensions(path.join(FRONTEND_ROOT, "public", "icons", "icon-192.png"));
    expect(icon192).toEqual({ validHeader: true, width: 192, height: 192 });

    const icon512 = readPngDimensions(path.join(FRONTEND_ROOT, "public", "icons", "icon-512.png"));
    expect(icon512).toEqual({ validHeader: true, width: 512, height: 512 });

    const svgText = fs.readFileSync(
      path.join(FRONTEND_ROOT, "public", "icons", "icon.svg"),
      "utf8",
    );
    expect(svgText).toContain("<svg");
  });

  it("enforces sw.js skip rules: caches static shell/assets only, preserves unrelated caches, skips redirected responses, and never caches /api/*, .ics, or POST mutations", async () => {
    const swSource = fs.readFileSync(path.join(FRONTEND_ROOT, "public", "sw.js"), "utf8");
    expect(swSource).toContain('const CACHE_PREFIX = "autocore-shell-";');
    expect(swSource).toContain('const CACHE_NAME = "autocore-shell-v2";');
    expect(swSource).toContain("!response.redirected");

    const listeners = new Map<string, (event: unknown) => void>();
    const cachePut = vi.fn(async () => {});
    const cacheAddAll = vi.fn(async () => {});
    const cacheMatch = vi.fn(async () => undefined);
    const cachesDelete = vi.fn(async () => true);

    const sandboxSelf = {
      location: { origin: "http://localhost:5173" },
      skipWaiting: vi.fn(),
      clients: { claim: vi.fn(async () => {}) },
      addEventListener: (type: string, handler: (event: unknown) => void) => {
        listeners.set(type, handler);
      },
    };

    const sandboxCaches = {
      open: vi.fn(async () => ({
        addAll: cacheAddAll,
        match: cacheMatch,
        put: cachePut,
      })),
      keys: vi.fn(async () => [
        "autocore-shell-v0",
        "autocore-shell-v1",
        "autocore-shell-v2",
        "unrelated-origin-cache",
        "workbox-precache-v2",
      ]),
      delete: cachesDelete,
    };

    const sandboxFetch = vi.fn(async (req: { url?: string }) => {
      if (req?.url?.includes("redirected")) {
        return {
          ok: true,
          redirected: true,
          type: "basic",
          clone: () => ({ ok: true }),
        };
      }
      return {
        ok: true,
        redirected: false,
        type: "basic",
        clone: () => ({ ok: true }),
      };
    });

    vm.runInNewContext(swSource, {
      self: sandboxSelf,
      caches: sandboxCaches,
      fetch: sandboxFetch,
      URL,
      Set,
      Promise,
    });

    // Install precaches static shell
    const installPromises: Promise<unknown>[] = [];
    listeners.get("install")?.({
      waitUntil: (p: Promise<unknown>) => installPromises.push(p),
    });
    await Promise.all(installPromises);
    expect(cacheAddAll).toHaveBeenCalledWith(
      expect.arrayContaining(["/", "/index.html", "/manifest.webmanifest", "/icons/icon-192.png"]),
    );

    // Activate deletes ONLY stale autocore-shell-* caches and preserves current + unrelated caches
    const activatePromises: Promise<unknown>[] = [];
    listeners.get("activate")?.({
      waitUntil: (p: Promise<unknown>) => activatePromises.push(p),
    });
    await Promise.all(activatePromises);
    expect(cachesDelete).toHaveBeenCalledWith("autocore-shell-v0");
    expect(cachesDelete).toHaveBeenCalledWith("autocore-shell-v1");
    expect(cachesDelete).not.toHaveBeenCalledWith("autocore-shell-v2");
    expect(cachesDelete).not.toHaveBeenCalledWith("unrelated-origin-cache");
    expect(cachesDelete).not.toHaveBeenCalledWith("workbox-precache-v2");

    const fetchHandler = listeners.get("fetch")!;

    // Must bypass API GET, .ics download, export endpoints, and all mutations
    const bypassUrls = [
      { url: "http://localhost:5173/api/v1/contacts", method: "GET" },
      { url: "http://localhost:5173/api/v1/auth/session", method: "GET" },
      { url: "http://localhost:5173/api/v1/calendar/events/evt_1/ics", method: "GET" },
      { url: "http://localhost:5173/api/v1/export/bundle", method: "GET" },
      { url: "http://localhost:5173/api/v1/commands/interpret", method: "POST" },
      { url: "http://localhost:5173/api/v1/tasks/t1", method: "PATCH" },
      { url: "http://localhost:5173/index.html", method: "POST" },
    ];

    for (const entry of bypassUrls) {
      const respondWith = vi.fn();
      fetchHandler({ request: entry, respondWith });
      expect(respondWith).not.toHaveBeenCalled();
    }

    // Must NOT cache redirected asset responses
    let redirectedAssetPromise: Promise<unknown> | null = null;
    fetchHandler({
      request: { url: "http://localhost:5173/assets/redirected-abc.js", method: "GET" },
      respondWith: (p: Promise<unknown>) => {
        redirectedAssetPromise = p;
      },
    });
    expect(redirectedAssetPromise).not.toBeNull();
    await redirectedAssetPromise;
    expect(cachePut).not.toHaveBeenCalled();

    // Must handle versioned static asset GET
    let assetResponsePromise: Promise<unknown> | null = null;
    fetchHandler({
      request: { url: "http://localhost:5173/assets/index-abc123.js", method: "GET" },
      respondWith: (p: Promise<unknown>) => {
        assetResponsePromise = p;
      },
    });
    expect(assetResponsePromise).not.toBeNull();
    await assetResponsePromise;
    expect(cachePut).toHaveBeenCalledTimes(1);
  });

  it("tracks beforeinstallprompt safely (single-use disposal before awaiting userChoice) and SW updates", async () => {
    const promptFn = vi.fn(async () => {});
    const userChoice = Promise.resolve({ outcome: "accepted" as const, platform: "web" });

    const { result } = renderHook(() => usePwaInstall());
    expect(result.current.canInstall).toBe(false);

    const promptEvent = new Event("beforeinstallprompt", { cancelable: true }) as Event & {
      prompt: () => Promise<void>;
      userChoice: Promise<{ outcome: "accepted" | "dismissed"; platform: string }>;
    };
    promptEvent.prompt = promptFn;
    promptEvent.userChoice = userChoice;

    act(() => {
      window.dispatchEvent(promptEvent);
    });
    expect(result.current.canInstall).toBe(true);

    let outcome: string | undefined;
    await act(async () => {
      outcome = await promptPwaInstall();
    });
    expect(outcome).toBe("accepted");
    expect(promptFn).toHaveBeenCalledTimes(1);
    expect(result.current.isInstalled).toBe(true);
    expect(result.current.canInstall).toBe(false);

    // Calling promptPwaInstall again must not reuse the discarded single-use event
    const secondOutcome = await promptPwaInstall();
    expect(secondOutcome).toBe("unavailable");
    expect(promptFn).toHaveBeenCalledTimes(1);

    // SW update registration and skipWaiting message
    const postMessage = vi.fn();
    const registrationMock = {
      waiting: { postMessage } as unknown as ServiceWorker,
      installing: null,
      addEventListener: vi.fn(),
    } as unknown as ServiceWorkerRegistration;

    Object.defineProperty(navigator, "serviceWorker", {
      value: {
        register: vi.fn(async () => registrationMock),
        controller: {},
      },
      configurable: true,
    });

    await act(async () => {
      await registerServiceWorker({ force: true });
    });
    expect(result.current.swRegistered).toBe(true);
    expect(result.current.updateAvailable).toBe(true);

    act(() => {
      expect(applySwUpdate()).toBe(true);
    });
    expect(postMessage).toHaveBeenCalledWith({ type: "SKIP_WAITING" });
    expect(result.current.updateAvailable).toBe(false);
  });
});
