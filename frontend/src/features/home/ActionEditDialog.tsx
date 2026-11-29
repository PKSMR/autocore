import { useEffect, useState } from "react";
import type { ApiError } from "../../api/client";
import { Alert, Button, Dialog, TextArea, TextField } from "../../components/ui";
import type { ActionItem, ExtendedActionItem } from "../../types/autocore";
import { parseUtcDate } from "../../utils/planDiff";
import { dateTimeLocalToUtcIso, toDateTimeLocalValue } from "../../utils/timezoneInput";
import { useHomeText } from "./homeLabels";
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
  const { t, tx } = useHomeText();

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
    const ext = action as ExtendedActionItem;

    switch (ext.action_type) {
      case "calendar_create_event":
        setTitle(ext.params.title);
        setDateTimeLocal(
          toDateTimeLocalValue(ext.params.start_at_utc, ext.params.timezone ?? timezone),
        );
        setDurationMinutes(String(ext.params.duration_minutes ?? 60));
        setLocation(ext.params.location ?? "");
        setDescription(ext.params.description ?? "");
        break;
      case "calendar_reschedule":
        setTitle(ext.params.event_title_query ?? "");
        setDateTimeLocal(
          toDateTimeLocalValue(ext.params.new_start_at_utc, ext.params.timezone ?? timezone),
        );
        setDurationMinutes(String(ext.params.duration_minutes ?? 60));
        break;
      case "calendar_export_ics":
        setTitle(ext.params.title ?? "");
        break;
      case "task_create":
        setTitle(ext.params.title);
        setDateTimeLocal(
          toDateTimeLocalValue(ext.params.due_at_utc, ext.params.timezone ?? timezone),
        );
        setDescription(ext.params.description ?? "");
        break;
      case "task_complete":
      case "task_reopen":
        setTitle(ext.params.task_title_query ?? "");
        break;
      case "task_rename":
        setTitle(ext.params.new_title ?? "");
        break;
      case "reminder_create":
        setTitle(ext.params.title);
        setDateTimeLocal(
          toDateTimeLocalValue(ext.params.remind_at_utc, ext.params.timezone ?? timezone),
        );
        setOffsetMinutes(
          ext.params.offset_minutes !== null && ext.params.offset_minutes !== undefined
            ? String(ext.params.offset_minutes)
            : "",
        );
        break;
      case "reminder_reschedule":
        setTitle(ext.params.reminder_title_query ?? "");
        setDateTimeLocal(
          toDateTimeLocalValue(ext.params.new_remind_at_utc, ext.params.timezone ?? timezone),
        );
        break;
      case "reminder_cancel":
        setTitle(ext.params.reminder_title_query ?? "");
        break;
      case "whatsapp_prepare":
        setRecipientName(ext.params.recipient_name ?? ext.params.recipient_query);
        setPhone(ext.params.phone_e164 ?? "");
        setBodyText(ext.params.message);
        break;
      case "email_draft":
        setRecipientName(ext.params.recipient_name ?? ext.params.recipient_query);
        setEmail(ext.params.recipient_email ?? "");
        setSubject(ext.params.subject);
        setBodyText(ext.params.body);
        break;
    }
  }, [action, timezone]);

  if (!action) return null;
  const ext = action as ExtendedActionItem;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setValidationError(null);
    setFieldErrors({});

    const failField = (field: keyof EditFieldErrors, msg: string) => {
      setFieldErrors({ [field]: msg });
      setValidationError(msg);
    };

    let patchParams: Record<string, unknown> = {};

    switch (ext.action_type) {
      case "calendar_create_event": {
        if (!title.trim()) {
          failField("title", tx("extra.valEventTitle"));
          return;
        }
        const dur = Number(durationMinutes);
        if (!Number.isInteger(dur) || dur < 5 || dur > 1440) {
          failField("durationMinutes", tx("extra.valDuration"));
          return;
        }
        let startIso: string | null = ext.params.start_at_utc ?? null;
        let endIso: string | null = ext.params.end_at_utc ?? null;
        if (dateTimeLocal) {
          const converted = dateTimeLocalToUtcIso(
            dateTimeLocal,
            ext.params.timezone ?? timezone,
          );
          if (!converted) {
            failField("dateTimeLocal", tx("extra.valValidDateTime"));
            return;
          }
          startIso = converted;
          endIso = new Date(parseUtcDate(converted).getTime() + dur * 60_000).toISOString();
        } else if (startIso) {
          const startMs = parseUtcDate(startIso).getTime();
          if (Number.isNaN(startMs)) {
            failField("dateTimeLocal", tx("extra.valValidDateTime"));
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

      case "calendar_reschedule": {
        const dur = Number(durationMinutes);
        if (!Number.isInteger(dur) || dur < 5 || dur > 1440) {
          failField("durationMinutes", tx("extra.valDuration"));
          return;
        }
        let startIso: string | null = ext.params.new_start_at_utc ?? null;
        let endIso: string | null = ext.params.new_end_at_utc ?? null;
        if (dateTimeLocal) {
          const converted = dateTimeLocalToUtcIso(
            dateTimeLocal,
            ext.params.timezone ?? timezone,
          );
          if (!converted) {
            failField("dateTimeLocal", tx("extra.valValidDateTime"));
            return;
          }
          startIso = converted;
          endIso = new Date(parseUtcDate(converted).getTime() + dur * 60_000).toISOString();
        }
        patchParams = {
          event_title_query: title.trim() || null,
          new_start_at_utc: startIso,
          new_end_at_utc: endIso,
          duration_minutes: dur,
        };
        break;
      }

      case "calendar_export_ics":
        patchParams = { title: title.trim() || null };
        break;

      case "task_create": {
        if (!title.trim()) {
          failField("title", tx("extra.valTaskTitle"));
          return;
        }
        let dueIso: string | null = null;
        if (dateTimeLocal) {
          dueIso = dateTimeLocalToUtcIso(dateTimeLocal, ext.params.timezone ?? timezone);
          if (!dueIso) {
            failField("dateTimeLocal", tx("extra.valValidDueDate"));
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
      case "task_reopen":
        if (!title.trim() && !ext.params.task_id) {
          failField("title", tx("extra.valTaskName"));
          return;
        }
        patchParams = { task_title_query: title.trim() || null };
        break;

      case "task_rename":
        if (!title.trim()) {
          failField("title", tx("extra.valTaskTitle"));
          return;
        }
        patchParams = { new_title: title.trim() };
        break;

      case "reminder_create": {
        if (!title.trim()) {
          failField("title", tx("extra.valReminderTitle"));
          return;
        }
        const isLinked = Boolean(ext.params.source_action_ref);
        if (isLinked) {
          if (offsetMinutes.trim() === "") {
            failField("offsetMinutes", tx("extra.valOffsetEmpty"));
            return;
          }
          const off = Number(offsetMinutes);
          if (!Number.isInteger(off) || off < 0 || off > 10080) {
            failField("offsetMinutes", tx("extra.valOffsetRange"));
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
            failField("dateTimeLocal", tx("extra.valChooseReminderTime"));
            return;
          }
          const remIso = dateTimeLocalToUtcIso(
            dateTimeLocal,
            ext.params.timezone ?? timezone,
          );
          if (!remIso) {
            failField("dateTimeLocal", tx("extra.valValidReminderTime"));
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

      case "reminder_reschedule": {
        if (!dateTimeLocal) {
          failField("dateTimeLocal", tx("extra.valChooseReminderTime"));
          return;
        }
        const remIso = dateTimeLocalToUtcIso(
          dateTimeLocal,
          ext.params.timezone ?? timezone,
        );
        if (!remIso) {
          failField("dateTimeLocal", tx("extra.valValidReminderTime"));
          return;
        }
        patchParams = {
          reminder_title_query: title.trim() || null,
          new_remind_at_utc: remIso,
        };
        break;
      }

      case "reminder_cancel":
        patchParams = { reminder_title_query: title.trim() || null };
        break;

      case "whatsapp_prepare": {
        if (!bodyText.trim()) {
          failField("bodyText", tx("extra.valWaEmpty"));
          return;
        }
        if (phone.trim() && !isValidEditablePhone(phone.trim())) {
          failField("phone", tx("extra.valPhoneInvalid"));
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
          failField("subject", tx("extra.valEmailSubject"));
          return;
        }
        if (!bodyText.trim()) {
          failField("bodyText", tx("extra.valEmailBody"));
          return;
        }
        if (email.trim() && !EMAIL_LIKE_RE.test(email.trim())) {
          failField("email", tx("extra.valEmailAddress"));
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
      title={tx("extra.editDialogTitle", { title: action.human_title })}
    >
      <form className={styles.form} onSubmit={(e) => void handleSubmit(e)} noValidate>
        <Alert variant="info">
          {tx("extra.editDialogWarning")}
        </Alert>

        {serverError && (
          <Alert variant="error" title={tx("extra.couldNotSaveChanges")}>
            <div>{serverError.message}</div>
            {serverError.recoveryHint && <div>{serverError.recoveryHint}</div>}
          </Alert>
        )}

        {ext.action_type === "calendar_create_event" && (
          <>
            <TextField
              label={tx("extra.eventTitleLabel")}
              value={title}
              maxLength={200}
              required
              error={fieldErrors.title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <div className={styles.row}>
              <TextField
                label={tx("extra.startDateTimeLabel", {
                  timezone: ext.params.timezone ?? timezone,
                })}
                type="datetime-local"
                value={dateTimeLocal}
                error={fieldErrors.dateTimeLocal}
                onChange={(e) => setDateTimeLocal(e.target.value)}
              />
              <TextField
                label={tx("extra.durationMinutesLabel")}
                type="number"
                min={5}
                max={1440}
                value={durationMinutes}
                error={fieldErrors.durationMinutes}
                onChange={(e) => setDurationMinutes(e.target.value)}
              />
            </div>
            <TextField
              label={tx("extra.locationOptionalLabel")}
              value={location}
              maxLength={200}
              onChange={(e) => setLocation(e.target.value)}
            />
            <TextArea
              label={tx("extra.notesOptionalLabel")}
              rows={3}
              value={description}
              maxLength={2000}
              onChange={(e) => setDescription(e.target.value)}
            />
          </>
        )}

        {ext.action_type === "calendar_reschedule" && (
          <>
            <TextField
              label={tx("extra.eventTitleLabel")}
              value={title}
              maxLength={200}
              onChange={(e) => setTitle(e.target.value)}
            />
            <div className={styles.row}>
              <TextField
                label={tx("extra.startDateTimeLabel", {
                  timezone: ext.params.timezone ?? timezone,
                })}
                type="datetime-local"
                value={dateTimeLocal}
                error={fieldErrors.dateTimeLocal}
                onChange={(e) => setDateTimeLocal(e.target.value)}
              />
              <TextField
                label={tx("extra.durationMinutesLabel")}
                type="number"
                min={5}
                max={1440}
                value={durationMinutes}
                error={fieldErrors.durationMinutes}
                onChange={(e) => setDurationMinutes(e.target.value)}
              />
            </div>
          </>
        )}

        {ext.action_type === "calendar_export_ics" && (
          <TextField
            label={tx("extra.calendarExportTitleLabel")}
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
          />
        )}

        {ext.action_type === "task_create" && (
          <>
            <TextField
              label={tx("extra.taskTitleLabel")}
              value={title}
              maxLength={200}
              required
              error={fieldErrors.title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <TextField
              label={tx("extra.dueDateTimeLabel", {
                timezone: ext.params.timezone ?? timezone,
              })}
              type="datetime-local"
              value={dateTimeLocal}
              error={fieldErrors.dateTimeLocal}
              onChange={(e) => setDateTimeLocal(e.target.value)}
            />
            <TextArea
              label={tx("extra.descriptionOptionalLabel")}
              rows={3}
              value={description}
              maxLength={2000}
              onChange={(e) => setDescription(e.target.value)}
            />
          </>
        )}

        {(ext.action_type === "task_complete" ||
          ext.action_type === "task_reopen" ||
          ext.action_type === "task_rename") && (
          <TextField
            label={
              ext.action_type === "task_rename"
                ? tx("extra.taskTitleLabel")
                : tx("extra.taskNameCompleteLabel")
            }
            value={title}
            maxLength={200}
            error={fieldErrors.title}
            onChange={(e) => setTitle(e.target.value)}
          />
        )}

        {ext.action_type === "reminder_create" && (
          <>
            <TextField
              label={tx("extra.reminderTitleLabel")}
              value={title}
              maxLength={200}
              required
              error={fieldErrors.title}
              onChange={(e) => setTitle(e.target.value)}
            />
            {ext.params.source_action_ref ? (
              <TextField
                label={tx("extra.minutesBeforeLinkedLabel")}
                type="number"
                min={0}
                max={10080}
                value={offsetMinutes}
                error={fieldErrors.offsetMinutes}
                helpText={tx("extra.minutesBeforeHelp")}
                onChange={(e) => setOffsetMinutes(e.target.value)}
              />
            ) : (
              <TextField
                label={tx("extra.reminderDateTimeLabel", {
                  timezone: ext.params.timezone ?? timezone,
                })}
                type="datetime-local"
                value={dateTimeLocal}
                error={fieldErrors.dateTimeLocal}
                onChange={(e) => setDateTimeLocal(e.target.value)}
              />
            )}
          </>
        )}

        {(ext.action_type === "reminder_reschedule" ||
          ext.action_type === "reminder_cancel") && (
          <>
            <TextField
              label={tx("extra.reminderTitleLabel")}
              value={title}
              maxLength={200}
              onChange={(e) => setTitle(e.target.value)}
            />
            {ext.action_type === "reminder_reschedule" && (
              <TextField
                label={tx("extra.reminderDateTimeLabel", {
                  timezone: ext.params.timezone ?? timezone,
                })}
                type="datetime-local"
                value={dateTimeLocal}
                error={fieldErrors.dateTimeLocal}
                onChange={(e) => setDateTimeLocal(e.target.value)}
              />
            )}
          </>
        )}

        {ext.action_type === "whatsapp_prepare" && (
          <>
            <div className={styles.row}>
              <TextField
                label={tx("extra.recipientNameLabel")}
                value={recipientName}
                maxLength={120}
                onChange={(e) => setRecipientName(e.target.value)}
              />
              <TextField
                label={tx("extra.phoneNumberLabel")}
                value={phone}
                maxLength={32}
                error={fieldErrors.phone}
                placeholder="+919800000101"
                onChange={(e) => setPhone(e.target.value)}
              />
            </div>
            <TextArea
              label={tx("extra.whatsappMessageLabel")}
              rows={4}
              value={bodyText}
              maxLength={2000}
              required
              error={fieldErrors.bodyText}
              onChange={(e) => setBodyText(e.target.value)}
            />
          </>
        )}

        {ext.action_type === "email_draft" && (
          <>
            <div className={styles.row}>
              <TextField
                label={tx("extra.recipientNameLabel")}
                value={recipientName}
                maxLength={120}
                onChange={(e) => setRecipientName(e.target.value)}
              />
              <TextField
                label={tx("extra.emailAddressLabel")}
                type="email"
                value={email}
                maxLength={254}
                error={fieldErrors.email}
                placeholder="name@example.com"
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>
            <TextField
              label={tx("extra.subjectLabel")}
              value={subject}
              maxLength={300}
              required
              error={fieldErrors.subject}
              onChange={(e) => setSubject(e.target.value)}
            />
            <TextArea
              label={tx("extra.emailBodyLabel")}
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
            {t("common.cancel")}
          </Button>
          <Button type="submit" variant="primary" loading={isSaving}>
            {tx("extra.saveChangesBtn")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
