import { useEffect, useState } from "react";
import type { ApiError } from "../../api/client";
import { Alert, Button, Dialog, TextArea, TextField } from "../../components/ui";
import type { ActionItem } from "../../types/autocore";
import { parseUtcDate } from "../../utils/planDiff";
import { dateTimeLocalToUtcIso, toDateTimeLocalValue } from "../../utils/timezoneInput";
import styles from "./ActionEditDialog.module.css";

export interface ActionEditDialogProps {
  action: ActionItem | null;
  timezone: string;
  isSaving: boolean;
  serverError?: ApiError | null;
  onClose: () => void;
  onSave: (actionId: string, params: Record<string, unknown>) => Promise<void>;
}

interface EditFieldErrors {
  title?: string;
  dateTimeLocal?: string;
  durationMinutes?: string;
  offsetMinutes?: string;
  phone?: string;
  email?: string;
  subject?: string;
  bodyText?: string;
}

const PHONE_E164_RE = /^\+[1-9]\d{6,14}$/;
const PHONE_IN_10_RE = /^[6-9]\d{9}$/;
const EMAIL_LIKE_RE = /^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$/;

function isValidEditablePhone(raw: string): boolean {
  const compact = raw.replace(/[\s\-()]/g, "");
  return PHONE_E164_RE.test(compact) || PHONE_IN_10_RE.test(compact);
}

export function ActionEditDialog({
  action,
  timezone,
  isSaving,
  serverError = null,
  onClose,
  onSave,
}: ActionEditDialogProps) {
  const [title, setTitle] = useState("");
  const [dateTimeLocal, setDateTimeLocal] = useState("");
  const [durationMinutes, setDurationMinutes] = useState("60");
  const [location, setLocation] = useState("");
  const [description, setDescription] = useState("");
  const [offsetMinutes, setOffsetMinutes] = useState("");
  const [recipientName, setRecipientName] = useState("");
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [subject, setSubject] = useState("");
  const [bodyText, setBodyText] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<EditFieldErrors>({});

  useEffect(() => {
    if (!action) return;
    setValidationError(null);
    setFieldErrors({});

    switch (action.action_type) {
      case "calendar_create_event":
        setTitle(action.params.title);
        setDateTimeLocal(
          toDateTimeLocalValue(action.params.start_at_utc, action.params.timezone ?? timezone),
        );
        setDurationMinutes(String(action.params.duration_minutes ?? 60));
        setLocation(action.params.location ?? "");
        setDescription(action.params.description ?? "");
        break;
      case "calendar_export_ics":
        setTitle(action.params.title ?? "");
        break;
      case "task_create":
        setTitle(action.params.title);
        setDateTimeLocal(
          toDateTimeLocalValue(action.params.due_at_utc, action.params.timezone ?? timezone),
        );
        setDescription(action.params.description ?? "");
        break;
      case "task_complete":
        setTitle(action.params.task_title_query ?? "");
        break;
      case "reminder_create":
        setTitle(action.params.title);
        setDateTimeLocal(
          toDateTimeLocalValue(action.params.remind_at_utc, action.params.timezone ?? timezone),
        );
        setOffsetMinutes(
          action.params.offset_minutes !== null && action.params.offset_minutes !== undefined
            ? String(action.params.offset_minutes)
            : "",
        );
        break;
      case "whatsapp_prepare":
        setRecipientName(action.params.recipient_name ?? action.params.recipient_query);
        setPhone(action.params.phone_e164 ?? "");
        setBodyText(action.params.message);
        break;
      case "email_draft":
        setRecipientName(action.params.recipient_name ?? action.params.recipient_query);
        setEmail(action.params.recipient_email ?? "");
        setSubject(action.params.subject);
        setBodyText(action.params.body);
        break;
    }
  }, [action, timezone]);

  if (!action) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setFieldErrors({});

    const failField = (field: keyof EditFieldErrors, msg: string) => {
      setFieldErrors({ [field]: msg });
      setValidationError(msg);
    };

    let patchParams: Record<string, unknown> = {};

    switch (action.action_type) {
      case "calendar_create_event": {
        if (!title.trim()) {
          failField("title", "Event title is required.");
          return;
        }
        const dur = Number(durationMinutes);
        if (!Number.isInteger(dur) || dur < 5 || dur > 1440) {
          failField("durationMinutes", "Duration must be between 5 and 1440 minutes.");
          return;
        }
        let startIso: string | null = action.params.start_at_utc ?? null;
        let endIso: string | null = action.params.end_at_utc ?? null;
        if (dateTimeLocal) {
          const converted = dateTimeLocalToUtcIso(
            dateTimeLocal,
            action.params.timezone ?? timezone,
          );
          if (!converted) {
            failField("dateTimeLocal", "Enter a valid date and time.");
            return;
          }
          startIso = converted;
          endIso = new Date(parseUtcDate(converted).getTime() + dur * 60_000).toISOString();
        } else if (startIso) {
          const startMs = parseUtcDate(startIso).getTime();
          if (Number.isNaN(startMs)) {
            failField("dateTimeLocal", "Enter a valid date and time.");
            return;
          }
          endIso = new Date(startMs + dur * 60_000).toISOString();
        }

        patchParams = {
          title: title.trim(),
          start_at_utc: startIso,
          end_at_utc: endIso,
          duration_minutes: dur,
          location: location.trim() || null,
          description: description.trim() || null,
          ...(startIso ? { date_missing: false, time_ambiguous: false } : {}),
        };
        break;
      }

      case "calendar_export_ics":
        patchParams = { title: title.trim() || null };
        break;

      case "task_create": {
        if (!title.trim()) {
          failField("title", "Task title is required.");
          return;
        }
        let dueIso: string | null = null;
        if (dateTimeLocal) {
          dueIso = dateTimeLocalToUtcIso(dateTimeLocal, action.params.timezone ?? timezone);
          if (!dueIso) {
            failField("dateTimeLocal", "Enter a valid due date and time.");
            return;
          }
        }
        patchParams = {
          title: title.trim(),
          due_at_utc: dueIso,
          description: description.trim() || null,
        };
        break;
      }

      case "task_complete":
        if (!title.trim() && !action.params.task_id) {
          failField("title", "Task name is required.");
          return;
        }
        patchParams = { task_title_query: title.trim() || null };
        break;

      case "reminder_create": {
        if (!title.trim()) {
          failField("title", "Reminder title is required.");
          return;
        }
        const isLinked = Boolean(action.params.source_action_ref);
        if (isLinked) {
          if (offsetMinutes.trim() === "") {
            failField("offsetMinutes", "Enter minutes before the linked event (0–10080).");
            return;
          }
          const off = Number(offsetMinutes);
          if (!Number.isInteger(off) || off < 0 || off > 10080) {
            failField("offsetMinutes", "Reminder offset must be between 0 and 10080 minutes.");
            return;
          }
          patchParams = {
            title: title.trim(),
            offset_minutes: off,
            remind_at_utc: null,
            time_ambiguous: false,
          };
        } else {
          if (!dateTimeLocal) {
            failField("dateTimeLocal", "Please choose a reminder date and time.");
            return;
          }
          const remIso = dateTimeLocalToUtcIso(
            dateTimeLocal,
            action.params.timezone ?? timezone,
          );
          if (!remIso) {
            failField("dateTimeLocal", "Enter a valid reminder date and time.");
            return;
          }
          patchParams = {
            title: title.trim(),
            remind_at_utc: remIso,
            offset_minutes: null,
            time_ambiguous: false,
          };
        }
        break;
      }

      case "whatsapp_prepare": {
        if (!bodyText.trim()) {
          failField("bodyText", "WhatsApp message text cannot be empty.");
          return;
        }
        if (phone.trim() && !isValidEditablePhone(phone.trim())) {
          failField("phone", "Enter a valid international number (e.g. +919800000101) or 10-digit Indian mobile.");
          return;
        }
        patchParams = {
          recipient_name: recipientName.trim() || null,
          phone_e164: phone.trim() || null,
          message: bodyText.trim(),
          message_template: null,
        };
        break;
      }

      case "email_draft": {
        if (!subject.trim()) {
          failField("subject", "Email subject cannot be empty.");
          return;
        }
        if (!bodyText.trim()) {
          failField("bodyText", "Email body cannot be empty.");
          return;
        }
        if (email.trim() && !EMAIL_LIKE_RE.test(email.trim())) {
          failField("email", "Enter a valid email address.");
          return;
        }
        patchParams = {
          recipient_name: recipientName.trim() || null,
          recipient_email: email.trim() || null,
          subject: subject.trim(),
          body: bodyText.trim(),
          body_template: null,
        };
        break;
      }
    }

    await onSave(action.id, patchParams);
  };

  return (
    <Dialog
      open={Boolean(action)}
      onClose={onClose}
      dismissible={!isSaving}
      title={`Edit: ${action.human_title}`}
    >
      <form className={styles.form} onSubmit={(e) => void handleSubmit(e)} noValidate>
        <Alert variant="info">
          Saving edits updates the plan version and clears previous approval for this action (and
          any linked actions).
        </Alert>

        {serverError && (
          <Alert variant="error" title="Could not save changes">
            <div>{serverError.message}</div>
            {serverError.recoveryHint && <div>{serverError.recoveryHint}</div>}
          </Alert>
        )}

        {action.action_type === "calendar_create_event" && (
          <>
            <TextField
              label="Event title"
              value={title}
              maxLength={200}
              required
              error={fieldErrors.title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <div className={styles.row}>
              <TextField
                label={`Start date & time (${action.params.timezone ?? timezone})`}
                type="datetime-local"
                value={dateTimeLocal}
                error={fieldErrors.dateTimeLocal}
                onChange={(e) => setDateTimeLocal(e.target.value)}
              />
              <TextField
                label="Duration (minutes)"
                type="number"
                min={5}
                max={1440}
                value={durationMinutes}
                error={fieldErrors.durationMinutes}
                onChange={(e) => setDurationMinutes(e.target.value)}
              />
            </div>
            <TextField
              label="Location (optional)"
              value={location}
              maxLength={200}
              onChange={(e) => setLocation(e.target.value)}
            />
            <TextArea
              label="Notes (optional)"
              rows={3}
              value={description}
              maxLength={2000}
              onChange={(e) => setDescription(e.target.value)}
            />
          </>
        )}

        {action.action_type === "calendar_export_ics" && (
          <TextField
            label="Calendar export title"
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
          />
        )}

        {action.action_type === "task_create" && (
          <>
            <TextField
              label="Task title"
              value={title}
              maxLength={200}
              required
              error={fieldErrors.title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <TextField
              label={`Due date & time (optional, ${action.params.timezone ?? timezone})`}
              type="datetime-local"
              value={dateTimeLocal}
              error={fieldErrors.dateTimeLocal}
              onChange={(e) => setDateTimeLocal(e.target.value)}
            />
            <TextArea
              label="Description (optional)"
              rows={3}
              value={description}
              maxLength={2000}
              onChange={(e) => setDescription(e.target.value)}
            />
          </>
        )}

        {action.action_type === "task_complete" && (
          <TextField
            label="Task name to complete"
            value={title}
            maxLength={200}
            error={fieldErrors.title}
            onChange={(e) => setTitle(e.target.value)}
          />
        )}

        {action.action_type === "reminder_create" && (
          <>
            <TextField
              label="Reminder title"
              value={title}
              maxLength={200}
              required
              error={fieldErrors.title}
              onChange={(e) => setTitle(e.target.value)}
            />
            {action.params.source_action_ref ? (
              <TextField
                label="Minutes before linked event (0–10080)"
                type="number"
                min={0}
                max={10080}
                value={offsetMinutes}
                error={fieldErrors.offsetMinutes}
                helpText="Leave set to keep this reminder linked to the appointment time."
                onChange={(e) => setOffsetMinutes(e.target.value)}
              />
            ) : (
              <TextField
                label={`Reminder date & time (${action.params.timezone ?? timezone})`}
                type="datetime-local"
                value={dateTimeLocal}
                error={fieldErrors.dateTimeLocal}
                onChange={(e) => setDateTimeLocal(e.target.value)}
              />
            )}
          </>
        )}

        {action.action_type === "whatsapp_prepare" && (
          <>
            <div className={styles.row}>
              <TextField
                label="Recipient name"
                value={recipientName}
                maxLength={120}
                onChange={(e) => setRecipientName(e.target.value)}
              />
              <TextField
                label="Phone number"
                value={phone}
                maxLength={32}
                error={fieldErrors.phone}
                placeholder="+919800000101"
                onChange={(e) => setPhone(e.target.value)}
              />
            </div>
            <TextArea
              label="WhatsApp message"
              rows={4}
              value={bodyText}
              maxLength={2000}
              required
              error={fieldErrors.bodyText}
              onChange={(e) => setBodyText(e.target.value)}
            />
          </>
        )}

        {action.action_type === "email_draft" && (
          <>
            <div className={styles.row}>
              <TextField
                label="Recipient name"
                value={recipientName}
                maxLength={120}
                onChange={(e) => setRecipientName(e.target.value)}
              />
              <TextField
                label="Email address"
                type="email"
                value={email}
                maxLength={254}
                error={fieldErrors.email}
                placeholder="name@example.com"
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <TextField
              label="Subject"
              value={subject}
              maxLength={300}
              required
              error={fieldErrors.subject}
              onChange={(e) => setSubject(e.target.value)}
            />
            <TextArea
              label="Email body"
              rows={5}
              value={bodyText}
              maxLength={4000}
              required
              error={fieldErrors.bodyText}
              onChange={(e) => setBodyText(e.target.value)}
            />
          </>
        )}

        {validationError && (
          <div className={styles.errorBox} role="alert">
            {validationError}
          </div>
        )}

        <div className={styles.actions}>
          <Button variant="secondary" disabled={isSaving} onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={isSaving}>
            Save changes
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
