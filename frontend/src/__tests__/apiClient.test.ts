import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ApiError,
  autoCoreApi,
  downloadCalendarIcsFromUrl,
  getCalendarIcsDownloadUrl,
  isSafeExternalActionUrl,
  subscribeUnauthenticated,
} from "../api/client";

describe("autoCoreApi client", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockReset();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("constructs interpretCommand requests with input_source, timezone, session_id, and force_new_plan", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          outcome: "plan_created",
          message: "Created plan",
          spoken_feedback: "Created plan",
          plan: null,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const res = await autoCoreApi.interpretCommand("Kal 10 baje meeting", "sess_1", true, {
      timezone: "Asia/Kolkata",
      inputSource: "wispr_flow",
    });

    expect(res.outcome).toBe("plan_created");
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/commands/interpret");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      text: "Kal 10 baje meeting",
      session_id: "sess_1",
      timezone: "Asia/Kolkata",
      input_source: "wispr_flow",
      force_new_plan: true,
    });
  });

  it("sends raw audio bytes with clean Content-Type and language_hint for transcribeAudio", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: "model_unavailable",
          text: "",
          language: null,
          duration_seconds: null,
          requires_review: true,
          message: "Whisper not installed",
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    const blob = new Blob([new Uint8Array([1, 2, 3])], { type: "audio/webm;codecs=opus" });
    const res = await autoCoreApi.transcribeAudio(blob, { languageHint: "hi" });

    expect(res.status).toBe("model_unavailable");
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/speech/transcribe?language_hint=hi");
    expect(init?.method).toBe("POST");
    expect((init?.headers as Headers).get("Content-Type")).toBe("audio/webm");
  });

  it("handles 204 No Content responses cleanly", async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }));
    await expect(autoCoreApi.deleteContact("c_123")).resolves.toBeUndefined();
  });

  it("preserves structured ApiError fields for STALE_PLAN_VERSION (409) and POLICY_REJECTED (403)", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: "STALE_PLAN_VERSION",
            message: "Plan updated on server.",
            details: { expected_version: 1, current_version: 2 },
            recoverable: true,
            recovery_hint: "Reload the current plan.",
          },
        }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(autoCoreApi.approvePlan("p1", 1)).rejects.toMatchObject({
      name: "ApiError",
      status: 409,
      code: "STALE_PLAN_VERSION",
      recoverable: true,
      recoveryHint: "Reload the current plan.",
      isStalePlanVersion: true,
    });

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: "POLICY_REJECTED",
            message: "Unsafe request rejected.",
            details: {},
            recoverable: false,
          },
        }),
        { status: 403, headers: { "Content-Type": "application/json" } },
      ),
    );

    try {
      await autoCoreApi.interpretCommand("rm -rf /");
      throw new Error("Expected throw");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.status).toBe(403);
      expect(apiErr.isPolicyRejected).toBe(true);
      expect(apiErr.recoverable).toBe(false);
    }
  });

  it("handles rate limits, non-JSON error responses, network failures, and aborts without auto-retrying", async () => {
    fetchMock.mockResolvedValueOnce(
      new Response("Too Many Requests", { status: 429, headers: { "Content-Type": "text/plain" } }),
    );
    await expect(autoCoreApi.listContacts()).rejects.toMatchObject({
      status: 429,
      code: "HTTP_429",
      message: "Too Many Requests",
      recoverable: true,
    });

    fetchMock.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    await expect(autoCoreApi.interpretCommand("test")).rejects.toMatchObject({
      status: 0,
      code: "NETWORK_ERROR",
      recoverable: true,
    });
    // Mutation must not be retried automatically
    expect(fetchMock).toHaveBeenCalledTimes(2);

    fetchMock.mockRejectedValueOnce(new DOMException("Aborted", "AbortError"));
    await expect(autoCoreApi.getCapabilities()).rejects.toMatchObject({
      status: 0,
      code: "ABORTED",
      isAborted: true,
    });
  });

  it("validates safe external URLs and builds safe .ics URLs", () => {
    expect(isSafeExternalActionUrl("https://wa.me/919800000101?text=Hi")).toBe(true);
    expect(isSafeExternalActionUrl("mailto:aman@example.com?subject=Hi")).toBe(true);
    expect(isSafeExternalActionUrl("/api/v1/calendar/events/ev_1/ics")).toBe(true);
    expect(isSafeExternalActionUrl("javascript:alert(1)")).toBe(false);
    expect(isSafeExternalActionUrl("http://evil.example/phish")).toBe(false);
    expect(getCalendarIcsDownloadUrl("ev/1")).toBe("/api/v1/calendar/events/ev%2F1/ics");
  });

  it("includes credentials on all requests and handles auth session endpoints, 401 listener, and ICS blob downloads", async () => {
    const listener = vi.fn();
    const unsubscribe = subscribeUnauthenticated(listener);

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({ auth_required: true, authenticated: false, mode: "demo_protected" }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    const session = await autoCoreApi.getAuthSession();
    expect(session).toEqual({ auth_required: true, authenticated: false, mode: "demo_protected" });
    expect(fetchMock.mock.calls[0][1]?.credentials).toBe("include");

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: "UNAUTHENTICATED",
            message: "Invalid demo token.",
            details: {},
            recoverable: true,
          },
        }),
        { status: 401, headers: { "Content-Type": "application/json" } },
      ),
    );
    await expect(autoCoreApi.createAuthSession("wrong")).rejects.toMatchObject({
      status: 401,
      code: "UNAUTHENTICATED",
      isUnauthenticated: true,
    });
    // Login form failure must NOT broadcast global unauthenticated reset
    expect(listener).not.toHaveBeenCalled();

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({ auth_required: true, authenticated: true, mode: "demo_protected" }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    await expect(autoCoreApi.createAuthSession("secret")).resolves.toMatchObject({
      authenticated: true,
    });

    // Protected ICS download with Blob and Content-Disposition filename
    const createObjectUrlSpy = vi.fn(() => "blob:http://localhost/ics-1");
    const revokeObjectUrlSpy = vi.fn();
    const anchorClickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    vi.stubGlobal("URL", {
      ...URL,
      createObjectURL: createObjectUrlSpy,
      revokeObjectURL: revokeObjectUrlSpy,
    });

    fetchMock.mockResolvedValueOnce(
      new Response("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n", {
        status: 200,
        headers: {
          "Content-Type": "text/calendar; charset=utf-8",
          "Content-Disposition": 'attachment; filename="doctor.ics"',
        },
      }),
    );
    const dl = await autoCoreApi.downloadCalendarIcs("evt_1");
    expect(dl.filename).toBe("doctor.ics");
    expect(dl.size).toBeGreaterThan(0);
    expect(fetchMock.mock.calls[3][0]).toBe("/api/v1/calendar/events/evt_1/ics");
    expect(fetchMock.mock.calls[3][1]?.credentials).toBe("include");
    expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    expect(anchorClickSpy).toHaveBeenCalledTimes(1);
    anchorClickSpy.mockRestore();

    // 401 on non-auth endpoint notifies global unauthenticated listener
    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: "UNAUTHENTICATED",
            message: "Session expired.",
            details: {},
            recoverable: true,
          },
        }),
        { status: 401, headers: { "Content-Type": "application/json" } },
      ),
    );
    await expect(downloadCalendarIcsFromUrl("/api/v1/calendar/events/evt_1/ics")).rejects.toMatchObject({
      status: 401,
      isUnauthenticated: true,
    });
    expect(listener).toHaveBeenCalledTimes(1);

    fetchMock.mockResolvedValueOnce(
      new Response(
        JSON.stringify({ auth_required: true, authenticated: false, mode: "demo_protected" }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    await expect(autoCoreApi.logoutAuthSession()).resolves.toMatchObject({
      authenticated: false,
    });

    unsubscribe();
  });
});
