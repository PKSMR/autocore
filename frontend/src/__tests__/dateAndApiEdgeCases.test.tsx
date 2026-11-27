import { afterEach, describe, expect, it, vi } from "vitest";
import { autoCoreApi, getCalendarIcsDownloadUrl, isSafeExternalActionUrl } from "../api/client";
import {
  computePlanDiff,
  formatLocalDateTime,
  parseUtcDate,
  resolveTimeZone,
  splitChangedSegment,
} from "../utils/planDiff";
import { dateTimeLocalToUtcIso, toDateTimeLocalValue } from "../utils/timezoneInput";
import type { Plan } from "../types/autocore";

describe("date/time utilities & diff helpers", () => {
  it("normalizes offset-less UTC backend timestamps without corrupting explicit offsets", () => {
    expect(parseUtcDate("2026-11-28T05:30:00").toISOString()).toBe("2026-11-28T05:30:00.000Z");
    expect(parseUtcDate("2026-11-28 05:30:00.123456").toISOString()).toBe("2026-11-28T05:30:00.123Z");
    expect(parseUtcDate("2026-11-28T05:30").toISOString()).toBe("2026-11-28T05:30:00.000Z");
    expect(parseUtcDate("2026-11-28T05:30:00Z").toISOString()).toBe("2026-11-28T05:30:00.000Z");
    expect(parseUtcDate("2026-11-28T11:00:00+05:30").toISOString()).toBe("2026-11-28T05:30:00.000Z");
    expect(parseUtcDate("2026-11-27 17:30:00+00:00").toISOString()).toBe("2026-11-27T17:30:00.000Z");
    expect(Number.isNaN(parseUtcDate("").getTime())).toBe(true);
    expect(Number.isNaN(parseUtcDate("not-a-date").getTime())).toBe(true);
  });

  it("falls back invalid IANA timezones to Asia/Kolkata consistently", () => {
    expect(resolveTimeZone("Invalid/Timezone")).toBe("Asia/Kolkata");
    expect(resolveTimeZone("")).toBe("Asia/Kolkata");
    expect(resolveTimeZone("America/New_York")).toBe("America/New_York");

    // 05:30 UTC == 11:00 AM IST even when invalid timezone string is passed
    expect(formatLocalDateTime("2026-11-28T05:30:00", "Invalid/Timezone")).toMatch(/11:00\s*am/i);
    expect(toDateTimeLocalValue("2026-11-28T05:30:00", "Invalid/Timezone")).toBe("2026-11-28T11:00");
    expect(dateTimeLocalToUtcIso("2026-11-28T11:00", "Invalid/Timezone")).toBe(
      "2026-11-28T05:30:00.000Z",
    );
  });

  it("handles midnight crossings, DST transitions, and invalid calendar dates safely", () => {
    // 19:00 UTC on Nov 28 is 00:30 AM next day (Nov 29) in Asia/Kolkata (+05:30)
    expect(toDateTimeLocalValue("2026-11-28T19:00:00", "Asia/Kolkata")).toBe("2026-11-29T00:30");
    expect(dateTimeLocalToUtcIso("2026-11-29T00:15", "Asia/Kolkata")).toBe("2026-11-28T18:45:00.000Z");

    // DST transition in America/New_York (2026-03-08 switches EST -05:00 -> EDT -04:00)
    expect(dateTimeLocalToUtcIso("2026-03-08T10:00", "America/New_York")).toBe(
      "2026-03-08T14:00:00.000Z",
    );
    expect(dateTimeLocalToUtcIso("2026-11-01T10:00", "America/New_York")).toBe(
      "2026-11-01T15:00:00.000Z",
    );

    // Impossible calendar dates must return null rather than overflowing into March
    expect(dateTimeLocalToUtcIso("2026-02-30T10:00", "Asia/Kolkata")).toBeNull();
    expect(dateTimeLocalToUtcIso("2026-13-01T10:00", "Asia/Kolkata")).toBeNull();
    expect(dateTimeLocalToUtcIso("2026-11-28", "Asia/Kolkata")).toBeNull();
  });

  it("extracts minimal inline token diffs cleanly for WhatsApp message changes", () => {
    const seg = splitChangedSegment(
      "Hi Aman, quick update: Doctor Appointment is scheduled for 28 Nov 2026 at 10:00 AM IST.",
      "Hi Aman, quick update: Doctor Appointment is scheduled for 28 Nov 2026 at 11:00 AM IST.",
    );
    expect(seg.prefix).toBe(
      "Hi Aman, quick update: Doctor Appointment is scheduled for 28 Nov 2026 at ",
    );
    expect(seg.removed).toBe("10:00");
    expect(seg.added).toBe("11:00");
    expect(seg.suffix).toBe(" AM IST.");
  });

  it("computes added and removed action diffs between versions of the same plan", () => {
    const basePlan: Plan = {
      id: "pln_diff_1",
      session_id: "ses_1",
      source_transcript: "Test",
      interpretation_mode: "deterministic_fallback",
      summary: "Test",
      spoken_summary: "Test",
      status: "awaiting_approval",
      status_label: "Waiting for your approval",
      timezone: "Asia/Kolkata",
      current_version: 1,
      created_at: "2026-11-27T10:00:00Z",
      updated_at: "2026-11-27T10:00:00Z",
      actions: [
        {
          id: "act_1",
          plan_id: "pln_diff_1",
          plan_version: 1,
          action_type: "task_create",
          human_title: "Add task: Buy milk",
          human_description: "Create task Buy milk",
          execution_order: 1,
          depends_on: [],
          data_dependencies: [],
          required_capability: "local_tasks",
          required_permission: "tasks.write.local",
          requires_confirmation: true,
          risk_level: "low",
          status: "awaiting_approval",
          status_label: "Waiting",
          idempotency_key: "pln_diff_1:act_1:v1",
          execution_attempts: 0,
          external_ref: null,
          params: { title: "Buy milk", due_at_utc: null, description: null, timezone: "Asia/Kolkata" },
          params_hash: "h1",
          result_payload: null,
          result_summary: null,
          error_code: null,
          error_message: null,
          created_at: "2026-11-27T10:00:00Z",
          updated_at: "2026-11-27T10:00:00Z",
        },
      ],
      pending_clarifications: [],
    };
    const nextPlan: Plan = {
      ...basePlan,
      current_version: 2,
      actions: [
        { ...basePlan.actions[0], status: "cancelled", status_label: "Cancelled" },
        { ...basePlan.actions[0], id: "act_2", human_title: "Add task: Call pharmacy", execution_order: 2 },
      ],
    };

    const diff = computePlanDiff(basePlan, nextPlan);
    expect(diff?.actionChanges.map((c) => `${c.actionId}:${c.kind}`)).toEqual([
      "act_1:removed",
      "act_2:added",
    ]);
  });
});

describe("apiClient resilience and URL safety", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("rejects HTML error pages without leaking raw markup, handles text/plain ErrorEnvelopes, and catches malformed 200 responses", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response("<html><body><h1>502 Bad Gateway</h1></body></html>", {
        status: 502,
        statusText: "Bad Gateway",
        headers: { "Content-Type": "text/html" },
      }),
    );
    await expect(autoCoreApi.getCapabilities()).rejects.toMatchObject({
      status: 502,
      code: "HTTP_502",
      message: "Request failed (502 Bad Gateway)",
      recoverable: true,
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: "RATE_LIMITED",
            message: "Too many requests.",
            recovery_hint: "Wait a moment.",
            recoverable: true,
          },
        }),
        { status: 429, headers: { "Content-Type": "text/plain" } },
      ),
    );
    await expect(autoCoreApi.getCapabilities()).rejects.toMatchObject({
      status: 429,
      code: "RATE_LIMITED",
      recoveryHint: "Wait a moment.",
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response("<html>unexpected</html>", {
        status: 200,
        headers: { "Content-Type": "text/html" },
      }),
    );
    await expect(autoCoreApi.getCapabilities()).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response("{malformed json", {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    await expect(autoCoreApi.getCapabilities()).rejects.toMatchObject({
      code: "INVALID_RESPONSE",
      message: "Backend returned malformed JSON.",
    });
  });

  it("enforces strict safe URL checks on external action links and .ics URLs", () => {
    expect(isSafeExternalActionUrl("https://wa.me/919800000101?text=Hi")).toBe(true);
    expect(isSafeExternalActionUrl("mailto:test@example.com?subject=Hello")).toBe(true);
    expect(isSafeExternalActionUrl(getCalendarIcsDownloadUrl("evt 1"))).toBe(true);
    expect(isSafeExternalActionUrl("/api/v1/../secrets")).toBe(false);
    expect(isSafeExternalActionUrl("https://evil.example/wa.me")).toBe(false);
    expect(isSafeExternalActionUrl("javascript:alert(1)")).toBe(false);
    expect(isSafeExternalActionUrl("data:text/html,<script>1</script>")).toBe(false);
    expect(isSafeExternalActionUrl("http://wa.me/919800000101")).toBe(false);
  });
});
