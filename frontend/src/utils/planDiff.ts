import type { ActionItem, Plan } from "../types/autocore";

export interface FieldChange {
  field: string;
  label: string;
  before: string;
  after: string;
}

export interface ActionChangeItem {
  actionId: string;
  actionTitle: string;
  kind: "changed" | "added" | "removed";
  fieldChanges: FieldChange[];
  approvalInvalidated: boolean;
}

export interface PlanDiffSummary {
  planId: string;
  fromVersion: number;
  toVersion: number;
  actionChanges: ActionChangeItem[];
  anyApprovalInvalidated: boolean;
}

const OFFSET_LESS_ISO_DATETIME_RE =
  /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/;
const SPACE_BETWEEN_DATE_TIME_RE = /^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}.*)$/;

export function resolveTimeZone(timezone?: string | null): string {
  const candidate = timezone?.trim() || "Asia/Kolkata";
  try {
    new Intl.DateTimeFormat("en-IN", { timeZone: candidate }).format(new Date(0));
    return candidate;
  } catch {
    return "Asia/Kolkata";
  }
}

/**
 * Parse a backend ISO timestamp treating offset-less date-time strings as UTC.
 * SQLite/SQLAlchemy may emit naive UTC timestamps without a trailing "Z".
 */
export function parseUtcDate(iso: string): Date {
  const trimmed = iso.trim();
  if (!trimmed) return new Date(Number.NaN);
  const normalizedSpace = SPACE_BETWEEN_DATE_TIME_RE.test(trimmed)
    ? trimmed.replace(SPACE_BETWEEN_DATE_TIME_RE, "$1T$2")
    : trimmed;
  const normalized = OFFSET_LESS_ISO_DATETIME_RE.test(normalizedSpace)
    ? `${normalizedSpace}Z`
    : normalizedSpace;
  return new Date(normalized);
}

/**
 * Split two strings into common prefix/suffix and only the changed middle spans,
 * avoiding full-sentence strikethrough when only a timestamp or name changed.
 */
export function splitChangedSegment(
  before: string,
  after: string,
): { prefix: string; removed: string; added: string; suffix: string } {
  if (before === after) {
    return { prefix: before, removed: "", added: "", suffix: "" };
  }
  const minLen = Math.min(before.length, after.length);
  let prefixLen = 0;
  while (prefixLen < minLen && before[prefixLen] === after[prefixLen]) {
    prefixLen += 1;
  }
  // Snap prefix back to word boundary if mid-token
  while (prefixLen > 0 && /[\w:]/.test(before[prefixLen - 1]) && /[\w:]/.test(before[prefixLen] ?? "")) {
    prefixLen -= 1;
  }

  let suffixLen = 0;
  while (
    suffixLen < minLen - prefixLen &&
    before[before.length - 1 - suffixLen] === after[after.length - 1 - suffixLen]
  ) {
    suffixLen += 1;
  }
  while (
    suffixLen > 0 &&
    /[\w:]/.test(before[before.length - suffixLen] ?? "") &&
    /[\w:]/.test(before[before.length - 1 - suffixLen] ?? "")
  ) {
    suffixLen -= 1;
  }

  return {
    prefix: before.slice(0, prefixLen),
    removed: before.slice(prefixLen, before.length - suffixLen),
    added: after.slice(prefixLen, after.length - suffixLen),
    suffix: suffixLen > 0 ? before.slice(before.length - suffixLen) : "",
  };
}

export function formatLocalDateTime(iso: string | null | undefined, timezone: string): string {
  if (!iso) return "Not set";
  const safeTz = resolveTimeZone(timezone);
  try {
    const dt = parseUtcDate(iso);
    if (Number.isNaN(dt.getTime())) return iso;
    return new Intl.DateTimeFormat("en-IN", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: safeTz,
    }).format(dt);
  } catch {
    return iso;
  }
}

function getComparableFields(action: ActionItem, timezone: string): { key: string; label: string; value: string }[] {
  switch (action.action_type) {
    case "calendar_create_event":
      return [
        { key: "title", label: "Title", value: action.params.title },
        {
          key: "start_at_utc",
          label: "Start time",
          value: formatLocalDateTime(action.params.start_at_utc, action.params.timezone ?? timezone),
        },
        {
          key: "duration_minutes",
          label: "Duration",
          value: `${action.params.duration_minutes ?? 60} min`,
        },
        { key: "location", label: "Location", value: action.params.location || "None" },
      ];
    case "calendar_export_ics":
      return [{ key: "title", label: "Title", value: action.params.title || "Calendar export" }];
    case "task_create":
      return [
        { key: "title", label: "Task", value: action.params.title },
        {
          key: "due_at_utc",
          label: "Due time",
          value: action.params.due_at_utc
            ? formatLocalDateTime(action.params.due_at_utc, action.params.timezone ?? timezone)
            : "None",
        },
      ];
    case "task_complete":
      return [
        {
          key: "task_title_query",
          label: "Task",
          value: action.params.task_title_query || action.params.task_id || "Task",
        },
      ];
    case "reminder_create":
      return [
        { key: "title", label: "Reminder", value: action.params.title },
        {
          key: "remind_at_utc",
          label: "Reminder time",
          value: formatLocalDateTime(action.params.remind_at_utc, action.params.timezone ?? timezone),
        },
        {
          key: "offset_minutes",
          label: "Offset",
          value:
            action.params.offset_minutes !== null && action.params.offset_minutes !== undefined
              ? `${action.params.offset_minutes} min before`
              : "Fixed time",
        },
      ];
    case "whatsapp_prepare":
      return [
        {
          key: "recipient",
          label: "Recipient",
          value: action.params.recipient_name || action.params.recipient_query,
        },
        { key: "message", label: "Message", value: action.params.message },
      ];
    case "email_draft":
      return [
        {
          key: "recipient",
          label: "Recipient",
          value: action.params.recipient_name || action.params.recipient_query,
        },
        { key: "subject", label: "Subject", value: action.params.subject },
        { key: "body", label: "Body", value: action.params.body },
      ];
  }
}

function wasApproved(status: string): boolean {
  return status === "ready" || status === "approved";
}

function needsReapproval(status: string): boolean {
  return status === "awaiting_approval" || status === "needs_clarification";
}

export function computePlanDiff(prev: Plan | null, next: Plan): PlanDiffSummary | null {
  if (!prev || prev.id !== next.id || next.current_version <= prev.current_version) {
    return null;
  }

  const prevById = new Map(prev.actions.map((a) => [a.id, a]));
  const nextById = new Map(next.actions.map((a) => [a.id, a]));
  const actionChanges: ActionChangeItem[] = [];
  let anyApprovalInvalidated = false;

  for (const nextAct of next.actions) {
    const prevAct = prevById.get(nextAct.id);
    if (!prevAct) {
      if (nextAct.status !== "cancelled") {
        actionChanges.push({
          actionId: nextAct.id,
          actionTitle: nextAct.human_title,
          kind: "added",
          fieldChanges: [],
          approvalInvalidated: false,
        });
      }
      continue;
    }

    if (prevAct.status !== "cancelled" && nextAct.status === "cancelled") {
      actionChanges.push({
        actionId: nextAct.id,
        actionTitle: nextAct.human_title,
        kind: "removed",
        fieldChanges: [],
        approvalInvalidated: false,
      });
      continue;
    }

    const prevFields = getComparableFields(prevAct, prev.timezone);
    const nextFields = getComparableFields(nextAct, next.timezone);
    const prevMap = new Map(prevFields.map((f) => [f.key, f]));
    const fieldChanges: FieldChange[] = [];

    for (const nf of nextFields) {
      const pf = prevMap.get(nf.key);
      if (pf && pf.value !== nf.value) {
        fieldChanges.push({
          field: nf.key,
          label: nf.label,
          before: pf.value,
          after: nf.value,
        });
      }
    }

    const approvalInvalidated = wasApproved(prevAct.status) && needsReapproval(nextAct.status);
    if (approvalInvalidated) {
      anyApprovalInvalidated = true;
    }

    if (fieldChanges.length > 0 || approvalInvalidated) {
      actionChanges.push({
        actionId: nextAct.id,
        actionTitle: nextAct.human_title,
        kind: "changed",
        fieldChanges,
        approvalInvalidated,
      });
    }
  }

  for (const prevAct of prev.actions) {
    if (!nextById.has(prevAct.id) && prevAct.status !== "cancelled") {
      actionChanges.push({
        actionId: prevAct.id,
        actionTitle: prevAct.human_title,
        kind: "removed",
        fieldChanges: [],
        approvalInvalidated: false,
      });
    }
  }

  if (actionChanges.length === 0) {
    return null;
  }

  return {
    planId: next.id,
    fromVersion: prev.current_version,
    toVersion: next.current_version,
    actionChanges,
    anyApprovalInvalidated,
  };
}
