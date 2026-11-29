import { useCallback, useEffect, useId, useState } from "react";
import { Pencil, Play, Plus, Trash2 } from "lucide-react";
import { ApiError, autoCoreApi } from "../../api/client";
import { Alert, Button, Card, Dialog, StatusLabel, TextArea, TextField } from "../../components/ui";
import { useCapabilities } from "../../context/CapabilitiesContext";
import type {
  PreferredLanguage,
  TemplateRecurrenceRule,
  TemplateResponse,
} from "../../types/autocore";
import { useHomeText } from "./homeLabels";
import styles from "./TemplatesPanel.module.css";

export interface TemplatesPanelProps {
  canInvoke: boolean;
  isMutating: boolean;
  invokingTemplateId: string | null;
  onInvokeTemplate: (templateId: string) => void;
}

export function TemplatesPanel({
  canInvoke,
  isMutating,
  invokingTemplateId,
  onInvokeTemplate,
}: TemplatesPanelProps) {
  const { backendStatus, needsUnlock } = useCapabilities();
  const { t, tx } = useHomeText();

  const [templates, setTemplates] = useState<TemplateResponse[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [editingTemplate, setEditingTemplate] = useState<TemplateResponse | null>(null);
  const [deletingTemplate, setDeletingTemplate] = useState<TemplateResponse | null>(null);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [commandText, setCommandText] = useState("");
  const [description, setDescription] = useState("");
  const [preferredLang, setPreferredLang] = useState<PreferredLanguage>("auto");
  const [recurrenceRule, setRecurrenceRule] = useState<TemplateRecurrenceRule>("none");
  const [recurrenceInterval, setRecurrenceInterval] = useState("1");
  const [recurrenceCount, setRecurrenceCount] = useState("");

  const langSelectId = useId();
  const recSelectId = useId();

  const fetchTemplates = useCallback(async (signal?: AbortSignal) => {
    try {
      const list = await autoCoreApi.getTemplates(100, 0, signal);
      if (signal?.aborted) return;
      setTemplates(Array.isArray(list) ? list : []);
      setLoadError(null);
    } catch (err) {
      if (signal?.aborted) return;
      if (err instanceof ApiError && err.status >= 400) {
        setLoadError(err.message);
      }
    }
  }, []);

  useEffect(() => {
    if (backendStatus !== "available" || needsUnlock) return;
    const controller = new AbortController();
    void fetchTemplates(controller.signal);
    return () => controller.abort();
  }, [backendStatus, fetchTemplates, needsUnlock]);

  const openCreateForm = () => {
    setEditingTemplate(null);
    setName("");
    setCommandText("");
    setDescription("");
    setPreferredLang("auto");
    setRecurrenceRule("none");
    setRecurrenceInterval("1");
    setRecurrenceCount("");
    setFormError(null);
    setFormOpen(true);
  };

  const openEditForm = (tpl: TemplateResponse) => {
    setEditingTemplate(tpl);
    setName(tpl.name);
    setCommandText(tpl.command_text);
    setDescription(tpl.description ?? "");
    setPreferredLang(
      (tpl.preferred_language as PreferredLanguage) || "auto",
    );
    setRecurrenceRule((tpl.recurrence_rule as TemplateRecurrenceRule) || "none");
    setRecurrenceInterval(String(tpl.recurrence_interval || 1));
    setRecurrenceCount(tpl.recurrence_count ? String(tpl.recurrence_count) : "");
    setFormError(null);
    setFormOpen(true);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !commandText.trim()) {
      setFormError(t("templates.validationRequired"));
      return;
    }

    const parsedInterval = Math.max(1, Math.min(365, Number.parseInt(recurrenceInterval, 10) || 1));
    const parsedCount =
      recurrenceCount.trim() === ""
        ? null
        : Math.max(1, Math.min(365, Number.parseInt(recurrenceCount, 10) || 1));

    setSaving(true);
    setFormError(null);
    try {
      if (editingTemplate) {
        const updated = await autoCoreApi.updateTemplate(editingTemplate.id, {
          name: name.trim(),
          command_text: commandText.trim(),
          description: description.trim() || null,
          preferred_language: preferredLang,
          recurrence_rule: recurrenceRule,
          recurrence_interval: parsedInterval,
          recurrence_count: parsedCount,
        });
        setTemplates((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      } else {
        const created = await autoCoreApi.createTemplate({
          name: name.trim(),
          command_text: commandText.trim(),
          description: description.trim() || null,
          preferred_language: preferredLang,
          recurrence_rule: recurrenceRule,
          recurrence_interval: parsedInterval,
          recurrence_count: parsedCount,
        });
        setTemplates((prev) => [created, ...prev]);
      }
      setFormOpen(false);
    } catch (err) {
      setFormError(err instanceof ApiError ? err.message : t("common.errorGeneric"));
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deletingTemplate || deleting) return;
    setDeleting(true);
    try {
      await autoCoreApi.deleteTemplate(deletingTemplate.id);
      setTemplates((prev) => prev.filter((item) => item.id !== deletingTemplate.id));
      setDeletingTemplate(null);
    } catch (err) {
      setLoadError(err instanceof ApiError ? err.message : t("common.errorGeneric"));
      setDeletingTemplate(null);
    } finally {
      setDeleting(false);
    }
  };

  const getRecurrenceLabel = (rule: string) => {
    if (rule === "daily") return t("templates.recurrence.daily");
    if (rule === "weekly") return t("templates.recurrence.weekly");
    return t("templates.recurrence.none");
  };

  return (
    <section className={styles.section} aria-labelledby="home-templates-heading">
      <div className={styles.header}>
        <div className={styles.titleGroup}>
          <h2 id="home-templates-heading" className={styles.heading}>
            {t("templates.title")}
          </h2>
          <p className={styles.subtitle}>{t("templates.subtitle")}</p>
        </div>
        <Button
          variant="secondary"
          disabled={backendStatus !== "available" || needsUnlock}
          onClick={openCreateForm}
          leadingIcon={<Plus size={16} />}
        >
          {t("templates.createButton")}
        </Button>
      </div>

      {loadError && (
        <Alert variant="warning" title={t("templates.title")}>
          {loadError}
        </Alert>
      )}

      {templates.length === 0 ? (
        <Card>
          <p className={styles.subtitle}>{t("templates.empty")}</p>
        </Card>
      ) : (
        <ul className={styles.list}>
          {templates.map((tpl) => (
            <li key={tpl.id}>
              <Card className={styles.itemCard}>
                <div className={styles.itemTop}>
                  <h3 className={styles.itemName}>{tpl.name}</h3>
                  <StatusLabel variant="neutral">
                    {getRecurrenceLabel(tpl.recurrence_rule)}
                  </StatusLabel>
                </div>
                <p className={styles.commandText}>{tpl.command_text}</p>
                {tpl.description && <p className={styles.subtitle}>{tpl.description}</p>}
                <div className={styles.actionsRow}>
                  <Button
                    variant="primary"
                    disabled={!canInvoke || isMutating}
                    loading={invokingTemplateId === tpl.id}
                    onClick={() => onInvokeTemplate(tpl.id)}
                    leadingIcon={<Play size={16} />}
                  >
                    {t("templates.runButton")}
                  </Button>
                  <Button
                    variant="secondary"
                    disabled={isMutating}
                    onClick={() => openEditForm(tpl)}
                    leadingIcon={<Pencil size={16} />}
                  >
                    {t("templates.editButton")}
                  </Button>
                  <Button
                    variant="quiet"
                    disabled={isMutating}
                    onClick={() => setDeletingTemplate(tpl)}
                    leadingIcon={<Trash2 size={16} />}
                  >
                    {t("templates.deleteButton")}
                  </Button>
                </div>
              </Card>
            </li>
          ))}
        </ul>
      )}

      <Dialog
        open={formOpen}
        onClose={() => !saving && setFormOpen(false)}
        dismissible={!saving}
        title={editingTemplate ? t("templates.editButton") : t("templates.createButton")}
      >
        <form className={styles.form} onSubmit={(e) => void handleSave(e)} noValidate>
          <TextField
            label={t("templates.nameLabel")}
            placeholder={t("templates.namePlaceholder")}
            value={name}
            required
            onChange={(e) => setName(e.target.value)}
          />
          <TextArea
            label={t("templates.commandLabel")}
            placeholder={t("templates.commandPlaceholder")}
            rows={3}
            value={commandText}
            required
            onChange={(e) => setCommandText(e.target.value)}
          />
          <TextField
            label={t("templates.descriptionLabel")}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
          />
          <div className={styles.formRow}>
            <div className={styles.selectField}>
              <label htmlFor={langSelectId} className={styles.selectLabel}>
                {t("templates.languageLabel")}
              </label>
              <select
                id={langSelectId}
                className={styles.select}
                value={preferredLang}
                onChange={(e) => setPreferredLang(e.target.value as PreferredLanguage)}
              >
                <option value="auto">{t("settings.langAuto")}</option>
                <option value="en">{t("settings.langEn")}</option>
                <option value="hi">{t("settings.langHi")}</option>
                <option value="hinglish">{t("settings.langHinglish")}</option>
              </select>
            </div>
            <div className={styles.selectField}>
              <label htmlFor={recSelectId} className={styles.selectLabel}>
                {t("templates.recurrenceLabel")}
              </label>
              <select
                id={recSelectId}
                className={styles.select}
                value={recurrenceRule}
                onChange={(e) => setRecurrenceRule(e.target.value as TemplateRecurrenceRule)}
              >
                <option value="none">{t("templates.recurrence.none")}</option>
                <option value="daily">{t("templates.recurrence.daily")}</option>
                <option value="weekly">{t("templates.recurrence.weekly")}</option>
              </select>
            </div>
          </div>
          {recurrenceRule !== "none" && (
            <div className={styles.formRow}>
              <TextField
                label={`${t("templates.intervalLabel")} (${tx("extra.templateIntervalUnit")})`}
                type="number"
                min={1}
                max={365}
                value={recurrenceInterval}
                onChange={(e) => setRecurrenceInterval(e.target.value)}
              />
              <TextField
                label={t("templates.countLabel")}
                type="number"
                min={1}
                max={365}
                value={recurrenceCount}
                onChange={(e) => setRecurrenceCount(e.target.value)}
              />
            </div>
          )}

          {formError && <Alert variant="error">{formError}</Alert>}

          <div className={styles.dialogFooter}>
            <Button
              variant="secondary"
              disabled={saving}
              onClick={() => setFormOpen(false)}
            >
              {t("common.cancel")}
            </Button>
            <Button type="submit" variant="primary" loading={saving}>
              {t("common.save")}
            </Button>
          </div>
        </form>
      </Dialog>

      <Dialog
        open={Boolean(deletingTemplate)}
        onClose={() => !deleting && setDeletingTemplate(null)}
        dismissible={!deleting}
        title={t("templates.deleteButton")}
        footer={
          <div className={styles.dialogFooter}>
            <Button
              variant="secondary"
              disabled={deleting}
              onClick={() => setDeletingTemplate(null)}
            >
              {t("common.cancel")}
            </Button>
            <Button
              variant="destructive"
              loading={deleting}
              onClick={() => void handleConfirmDelete()}
            >
              {t("common.delete")}
            </Button>
          </div>
        }
      >
        <p>{t("templates.deleteConfirm", { name: deletingTemplate?.name ?? "" })}</p>
      </Dialog>
    </section>
  );
}
