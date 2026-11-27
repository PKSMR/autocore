import type { Capabilities, Contact, InterpretResponse, Plan } from "../types/autocore";

const BASE = "/api/v1";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (res.status === 204) return undefined as T;
  const body = await res.json();
  if (!res.ok) {
    throw new Error(body?.error?.message ?? `Request failed (${res.status})`);
  }
  return body as T;
}

export const autoCoreApi = {
  getCapabilities: () => request<Capabilities>("/capabilities"),
  interpretCommand: (text: string, sessionId?: string | null, forceNewPlan = false) =>
    request<InterpretResponse>("/commands/interpret", {
      method: "POST",
      body: JSON.stringify({
        text,
        session_id: sessionId ?? null,
        force_new_plan: forceNewPlan,
        input_source: "manual_text",
      }),
    }),
  resolveClarification: (
    planId: string,
    clarificationId: string,
    planVersion: number,
    selectedOptionValue?: string | null,
    freeTextValue?: string | null
  ) =>
    request<Plan>(`/plans/${planId}/clarifications/${clarificationId}/resolve`, {
      method: "POST",
      body: JSON.stringify({
        plan_version: planVersion,
        selected_option_value: selectedOptionValue ?? null,
        free_text_value: freeTextValue ?? null,
      }),
    }),
  approvePlan: (planId: string, planVersion: number, actionIds?: string[] | null, decision: "approved" | "rejected" = "approved") =>
    request<Plan>(`/plans/${planId}/approve`, {
      method: "POST",
      body: JSON.stringify({ plan_version: planVersion, action_ids: actionIds ?? null, decision, approved_via: "ui" }),
    }),
  executePlan: (planId: string, planVersion: number, actionIds?: string[] | null) =>
    request<Plan>(`/plans/${planId}/execute`, {
      method: "POST",
      body: JSON.stringify({ plan_version: planVersion, action_ids: actionIds ?? null }),
    }),
  listContacts: () => request<Contact[]>("/contacts"),
  seedDemoContacts: () => request<Contact[]>("/contacts/seed-demo", { method: "POST" }),
};
