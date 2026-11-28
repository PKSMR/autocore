import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import {
  CalendarClock,
  CheckCircle2,
  CheckSquare,
  Globe,
  Pencil,
  RefreshCw,
  RotateCcw,
} from "lucide-react";
import { ApiError, autoCoreApi } from "../../api/client";
import {
  Alert,
  Button,
  Card,
  Dialog,
  EmptyState,
  LoadingState,
  StatusLabel,
  TextArea,
  TextField,
} from "../../components/ui";
import { useAccessibility } from "../../context/AccessibilityContext";
import { formatDateTime } from "../../i18n";
import type {
  TaskItem,
  UndoEligibleTargetResponse,
  UndoExecuteResponse,
} from "../../types/autocore";
import { parseUtcDate, resolveTimeZone } from "../../utils/planDiff";
import { pickLocale, UndoConfirmDialog } from "./UndoConfirmDialog";
import routeStyles from "./RoutePage.module.css";
import styles from "./TasksView.module.css";

type TaskFilter = "all" | "pending" | "completed" | "cancelled";

function toApiError(err: unknown, fallbackMessage: string): ApiError {
  if (err instanceof ApiError) return err;
  return new ApiError({
    status: 0,
    code: "NETWORK_ERROR",
    message: err instanceof Error && err.message ? err.message : fallbackMessage,
    recoverable: true,
  });
}

export function TasksView({ onBackHome }: { onBackHome: () => void }) {
  const { timezone, uiLanguage, t } = useAccessibility();
  const displayTimezone = resolveTimeZone(timezone);

  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [eligibleUndo, setEligibleUndo] = useState<UndoEligibleTargetResponse[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<ApiError | null>(null);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [filter, setFilter] = useState<TaskFilter>("all");
  const [updatingIds, setUpdatingIds] = useState<Set<string>>(() => new Set());

  const [editingTask, setEditingTask] = useState<TaskItem | null>(null);
  const [editTitle, setEditTitle] = useState<string>("");
  const [editDescription, setEditDescription] = useState<string>("");
  const [editTitleError, setEditTitleError] = useState<string | null>(null);
  const [editDescError, setEditDescError] = useState<string | null>(null);
  const [editSubmitError, setEditSubmitError] = useState<ApiError | null>(null);

  const [undoTarget, setUndoTarget] = useState<UndoEligibleTargetResponse | null>(null);
  const [undoNotice, setUndoNotice] = useState<{
    variant: "success" | "info" | "warning";
    message: string;
  } | null>(null);

  const listControllerRef = useRef<AbortController | null>(null);
  const updatingIdsRef = useRef<Set<string>>(new Set());
  const mutationGenRef = useRef<number>(0);

  const markUpdating = useCallback((taskId: string, active: boolean) => {
    if (active) {
      updatingIdsRef.current.add(taskId);
    } else {
      updatingIdsRef.current.delete(taskId);
    }
    setUpdatingIds(new Set(updatingIdsRef.current));
  }, []);

  const loadTasks = useCallback(async () => {
    listControllerRef.current?.abort();
    const controller = new AbortController();
    const loadGen = mutationGenRef.current;
    listControllerRef.current = controller;
    setLoading(true);
    setError(null);

    try {
      const [data, undoList] = await Promise.all([
        autoCoreApi.listTasks(controller.signal),
        autoCoreApi.getEligibleUndo(50, controller.signal).catch(() => [] as UndoEligibleTargetResponse[]),
      ]);
      if (controller.signal.aborted || loadGen !== mutationGenRef.current) return;
      setTasks(data);
      setEligibleUndo(undoList);
      setError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(
        err,
        pickLocale(uiLanguage, "Unable to load tasks.", "कार्य लोड नहीं हो सके।"),
      );
      if (!apiErr.isAborted) {
        setError(apiErr);
      }
    } finally {
      if (listControllerRef.current === controller) {
        setLoading(false);
      }
    }
  }, [uiLanguage]);

  useEffect(() => {
    void loadTasks();
    return () => {
      listControllerRef.current?.abort();
    };
  }, [loadTasks]);

  const handleToggleStatus = useCallback(
    async (task: TaskItem) => {
      if (updatingIdsRef.current.has(task.id) || task.status === "cancelled") return;

      const nextStatus: "pending" | "completed" =
        task.status === "completed" ? "pending" : "completed";

      markUpdating(task.id, true);
      setActionError(null);

      try {
        const updated = await autoCoreApi.updateTask(task.id, { status: nextStatus });
        mutationGenRef.current += 1;
        setTasks((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      } catch (err) {
        const apiErr = toApiError(
          err,
          pickLocale(uiLanguage, "Unable to update task status.", "कार्य स्थिति अपडेट नहीं हो सकी।"),
        );
        if (!apiErr.isAborted) {
          setActionError(apiErr);
        }
      } finally {
        markUpdating(task.id, false);
      }
    },
    [markUpdating, uiLanguage],
  );

  const openEditDialog = useCallback((task: TaskItem) => {
    if (updatingIdsRef.current.has(task.id) || task.status === "cancelled") return;
    setEditingTask(task);
    setEditTitle(task.title);
    setEditDescription(task.description ?? "");
    setEditTitleError(null);
    setEditDescError(null);
    setEditSubmitError(null);
  }, []);

  const closeEditDialog = useCallback(() => {
    if (editingTask && updatingIdsRef.current.has(editingTask.id)) {
      return;
    }
    setEditingTask(null);
    setEditTitleError(null);
    setEditDescError(null);
    setEditSubmitError(null);
  }, [editingTask]);

  const handleEditSubmit = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      if (!editingTask || updatingIdsRef.current.has(editingTask.id)) return;

      const trimmedTitle = editTitle.trim();
      const trimmedDescription = editDescription.trim();

      let valid = true;
      if (trimmedTitle.length < 1) {
        setEditTitleError(t("tasks.validationTitleRequired"));
        valid = false;
      } else if (trimmedTitle.length > 200) {
        setEditTitleError(
          pickLocale(
            uiLanguage,
            "Task title must be 200 characters or fewer.",
            "कार्य शीर्षक 200 अक्षरों या उससे कम होना चाहिए।",
          ),
        );
        valid = false;
      } else {
        setEditTitleError(null);
      }

      if (trimmedDescription.length > 2000) {
        setEditDescError(
          pickLocale(
            uiLanguage,
            "Description must be 2000 characters or fewer.",
            "विवरण 2000 अक्षरों या उससे कम होना चाहिए।",
          ),
        );
        valid = false;
      } else {
        setEditDescError(null);
      }

      if (!valid) return;

      const targetId = editingTask.id;
      markUpdating(targetId, true);
      setEditSubmitError(null);
      setActionError(null);

      try {
        const updated = await autoCoreApi.updateTask(targetId, {
          title: trimmedTitle,
          description: trimmedDescription,
        });
        mutationGenRef.current += 1;
        setTasks((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
        setEditingTask(null);
      } catch (err) {
        const apiErr = toApiError(
          err,
          pickLocale(uiLanguage, "Unable to save task changes.", "कार्य बदलाव सहेजे नहीं जा सके।"),
        );
        if (!apiErr.isAborted) {
          setEditSubmitError(apiErr);
        }
      } finally {
        markUpdating(targetId, false);
      }
    },
    [editingTask, editTitle, editDescription, markUpdating, t, uiLanguage],
  );

  const eligibleByTaskId = useMemo(() => {
    const map = new Map<string, UndoEligibleTargetResponse>();
    for (const item of eligibleUndo) {
      if (item.target_type === "task" || item.target_type === "task_completion") {
        map.set(item.target_id, item);
      }
    }
    return map;
  }, [eligibleUndo]);

  const handleUndoResult = useCallback(
    (res: UndoExecuteResponse, target: UndoEligibleTargetResponse) => {
      if (res.status === "completed") {
        mutationGenRef.current += 1;
        setTasks((prev) =>
          prev.map((task) => {
            if (task.id !== target.target_id && task.action_id !== target.action_id) {
              return task;
            }
            if (target.target_type === "task_completion") {
              return { ...task, status: "pending", completed_at: null };
            }
            return { ...task, status: "cancelled" };
          }),
        );
        setEligibleUndo((prev) => prev.filter((item) => item.action_id !== target.action_id));
        setUndoNotice({
          variant: "success",
          message: t("undo.completedNotice", {
            summary: res.summary || target.target_title || target.human_title,
          }),
        });
      } else if (res.status === "already_reverted") {
        setEligibleUndo((prev) => prev.filter((item) => item.action_id !== target.action_id));
        setUndoNotice({
          variant: "info",
          message: t("undo.alreadyRevertedNotice"),
        });
      } else {
        setUndoNotice({
          variant: "warning",
          message: t("undo.rejectedNotice", {
            reason: res.explanation || res.reason_code || t("common.errorGeneric"),
          }),
        });
      }
    },
    [t],
  );

  const { pendingTasks, completedTasks, cancelledTasks } = useMemo(() => {
    const pending: TaskItem[] = [];
    const completed: TaskItem[] = [];
    const cancelled: TaskItem[] = [];
    for (const task of tasks) {
      if (task.status === "completed") {
        completed.push(task);
      } else if (task.status === "cancelled") {
        cancelled.push(task);
      } else {
        pending.push(task);
      }
    }
    return { pendingTasks: pending, completedTasks: completed, cancelledTasks: cancelled };
  }, [tasks]);

  const renderTaskCard = (task: TaskItem) => {
    const isCompleted = task.status === "completed";
    const isCancelled = task.status === "cancelled";
    const isUpdating = updatingIds.has(task.id);
    const hasDescription = Boolean(task.description && task.description.trim());
    const undoCandidate = !isCancelled
      ? eligibleByTaskId.get(task.id) ??
        (task.action_id
          ? eligibleUndo.find((item) => item.action_id === task.action_id)
          : undefined)
      : undefined;

    return (
      <li key={task.id}>
        <Card
          variant={isCompleted || isCancelled ? "quiet" : "strong"}
          className={[styles.taskCard, isCompleted || isCancelled ? styles.completedCard : ""]
            .filter(Boolean)
            .join(" ")}
        >
          <div className={styles.taskHeader}>
            <div className={styles.taskTitleBlock}>
              <h3 className={styles.taskTitle}>{task.title}</h3>
            </div>
            <StatusLabel variant={isCompleted ? "success" : "neutral"}>
              {isCancelled
                ? t("calendar.cancelledBadge")
                : isCompleted
                  ? pickLocale(uiLanguage, "Completed", "पूर्ण")
                  : pickLocale(uiLanguage, "Pending", "लंबित")}
            </StatusLabel>
          </div>

          {hasDescription && <p className={styles.taskDescription}>{task.description}</p>}

          {(task.due_at_utc || (isCompleted && task.completed_at)) && (
            <div className={styles.taskMetaRow}>
              {task.due_at_utc && (
                <p className={styles.taskMetaItem}>
                  <CalendarClock size={16} aria-hidden="true" />
                  <span>
                    {t("tasks.dueLabel")}:{" "}
                    {formatDateTime(parseUtcDate(task.due_at_utc), uiLanguage, displayTimezone)} (
                    {displayTimezone})
                  </span>
                </p>
              )}
              {isCompleted && task.completed_at && (
                <p className={styles.taskMetaItem}>
                  <CheckCircle2 size={16} aria-hidden="true" />
                  <span>
                    {pickLocale(uiLanguage, "Completed", "पूर्ण")}:{" "}
                    {formatDateTime(parseUtcDate(task.completed_at), uiLanguage, displayTimezone)}{" "}
                    ({displayTimezone})
                  </span>
                </p>
              )}
            </div>
          )}

          {!isCancelled && (
            <div className={styles.taskActions}>
              <Button
                variant={isCompleted ? "secondary" : "primary"}
                loading={isUpdating}
                disabled={isUpdating}
                leadingIcon={
                  isCompleted ? <RotateCcw size={16} /> : <CheckCircle2 size={16} />
                }
                aria-label={
                  isCompleted
                    ? `${t("tasks.reopen")}: ${task.title}`
                    : `${t("tasks.markComplete")}: ${task.title}`
                }
                onClick={() => void handleToggleStatus(task)}
              >
                {isCompleted ? t("tasks.reopen") : t("tasks.markComplete")}
              </Button>

              <Button
                variant="secondary"
                disabled={isUpdating}
                leadingIcon={<Pencil size={16} />}
                aria-label={`${t("common.edit")}: ${task.title}`}
                onClick={() => openEditDialog(task)}
              >
                {t("common.edit")}
              </Button>

              {undoCandidate && (
                <Button
                  variant="secondary"
                  disabled={isUpdating}
                  leadingIcon={<RotateCcw size={16} />}
                  aria-label={`${t("common.undo")}: ${task.title}`}
                  onClick={() => setUndoTarget(undoCandidate)}
                >
                  {t("common.undo")}
                </Button>
              )}
            </div>
          )}
        </Card>
      </li>
    );
  };

  const renderTaskSection = (headingId: string, title: string, items: TaskItem[]) => (
    <section aria-labelledby={headingId} className={styles.taskSection}>
      <div className={styles.sectionHeader}>
        <h2 id={headingId} className={styles.sectionHeading}>
          {title}
        </h2>
        <span className={styles.sectionCount}>{items.length}</span>
      </div>
      <ul className={styles.taskList}>{items.map(renderTaskCard)}</ul>
    </section>
  );

  const isEditingUpdating = editingTask ? updatingIds.has(editingTask.id) : false;

  const filterButtons: { key: TaskFilter; label: string; count: number }[] = [
    { key: "all", label: pickLocale(uiLanguage, "All", "सभी"), count: tasks.length },
    {
      key: "pending",
      label: pickLocale(uiLanguage, "Pending", "लंबित"),
      count: pendingTasks.length,
    },
    {
      key: "completed",
      label: pickLocale(uiLanguage, "Completed", "पूर्ण"),
      count: completedTasks.length,
    },
    ...(cancelledTasks.length > 0
      ? [
          {
            key: "cancelled" as const,
            label: t("calendar.cancelledBadge"),
            count: cancelledTasks.length,
          },
        ]
      : []),
  ];

  const showPendingSection =
    (filter === "all" || filter === "pending") && pendingTasks.length > 0;
  const showCompletedSection =
    (filter === "all" || filter === "completed") && completedTasks.length > 0;
  const showCancelledSection =
    (filter === "all" || filter === "cancelled") && cancelledTasks.length > 0;

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.topBar}>
        <div className={routeStyles.header}>
          <h1 className={`display-section ${routeStyles.title}`}>{t("tasks.title")}</h1>
          <p className={routeStyles.subtitle}>{t("tasks.subtitle")}</p>
        </div>

        <div className={routeStyles.headerActions}>
          <Button variant="primary" onClick={onBackHome}>
            {pickLocale(uiLanguage, "Create a task on Home", "होम पर कार्य बनाएं")}
          </Button>
          <Button
            variant="secondary"
            loading={loading}
            leadingIcon={<RefreshCw size={16} />}
            onClick={() => void loadTasks()}
          >
            {t("common.refresh")}
          </Button>
        </div>
      </header>

      <div className={styles.controlsBar}>
        <div
          className={styles.filterGroup}
          role="group"
          aria-label={pickLocale(uiLanguage, "Filter tasks", "कार्य फ़िल्टर करें")}
        >
          {filterButtons.map((btn) => {
            const active = filter === btn.key;
            return (
              <button
                key={btn.key}
                type="button"
                aria-pressed={active}
                className={[
                  styles.filterButton,
                  active ? styles.filterButtonActive : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                onClick={() => setFilter(btn.key)}
              >
                <span>{btn.label}</span>
                <span>({btn.count})</span>
              </button>
            );
          })}
        </div>

        <span className={styles.timezoneLabel}>
          <Globe size={16} aria-hidden="true" />
          <span>
            {pickLocale(uiLanguage, "Times shown in", "समय प्रदर्शित क्षेत्र")}{" "}
            <strong>{displayTimezone}</strong>
          </span>
        </span>
      </div>

      {undoNotice && (
        <Alert
          variant={undoNotice.variant}
          title={t("undo.title")}
          actions={
            <Button variant="quiet" onClick={() => setUndoNotice(null)}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {undoNotice.message}
        </Alert>
      )}

      {actionError && (
        <Alert
          variant="error"
          title={pickLocale(uiLanguage, "Could not update task", "कार्य अपडेट नहीं हो सका")}
          actions={
            <Button variant="quiet" onClick={() => setActionError(null)}>
              {t("common.dismiss")}
            </Button>
          }
        >
          <p>{actionError.message}</p>
          {actionError.recoveryHint && <p>{actionError.recoveryHint}</p>}
        </Alert>
      )}

      {loading && tasks.length === 0 ? (
        <LoadingState label={pickLocale(uiLanguage, "Loading tasks…", "कार्य लोड हो रहे हैं…")} />
      ) : error && tasks.length === 0 ? (
        <Alert
          variant="error"
          title={pickLocale(uiLanguage, "Could not load tasks", "कार्य लोड नहीं हो सके")}
          actions={
            <>
              <Button variant="secondary" onClick={() => void loadTasks()}>
                {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
              </Button>
              <Button variant="quiet" onClick={onBackHome}>
                {t("common.backHome")}
              </Button>
            </>
          }
        >
          <p>{error.message}</p>
          {error.recoveryHint && <p>{error.recoveryHint}</p>}
        </Alert>
      ) : (
        <>
          {error && (
            <Alert
              variant="error"
              title={pickLocale(uiLanguage, "Could not refresh tasks", "कार्य ताज़ा नहीं हो सके")}
              actions={
                <Button variant="secondary" onClick={() => void loadTasks()}>
                  {pickLocale(uiLanguage, "Try again", "पुनः प्रयास करें")}
                </Button>
              }
            >
              {error.message}
            </Alert>
          )}

          {tasks.length === 0 ? (
            <EmptyState
              icon={<CheckSquare size={22} />}
              title={t("tasks.empty")}
              description={pickLocale(
                uiLanguage,
                "Tasks created from your instructions on Home will appear here so you can edit details or mark them complete.",
                "होम पर आपके निर्देशों से बने कार्य यहां दिखाई देंगे ताकि आप विवरण संपादित कर सकें या उन्हें पूर्ण चिह्नित कर सकें।",
              )}
              actions={
                <Button variant="primary" onClick={onBackHome}>
                  {pickLocale(uiLanguage, "Create a task on Home", "होम पर कार्य बनाएं")}
                </Button>
              }
            />
          ) : !showPendingSection && !showCompletedSection && !showCancelledSection ? (
            <EmptyState
              icon={<CheckSquare size={22} />}
              title={
                filter === "pending"
                  ? pickLocale(uiLanguage, "No pending tasks", "कोई लंबित कार्य नहीं")
                  : filter === "cancelled"
                    ? pickLocale(uiLanguage, "No cancelled tasks", "कोई रद्द कार्य नहीं")
                    : pickLocale(uiLanguage, "No completed tasks yet", "अभी कोई पूर्ण कार्य नहीं")
              }
              description={
                filter === "pending"
                  ? pickLocale(
                      uiLanguage,
                      "All saved tasks are currently marked completed.",
                      "सभी सहेजे गए कार्य अभी पूर्ण चिह्नित हैं।",
                    )
                  : pickLocale(
                      uiLanguage,
                      "Tasks you mark complete will appear here.",
                      "आपके द्वारा पूर्ण चिह्नित कार्य यहां दिखाई देंगे।",
                    )
              }
              actions={
                <>
                  <Button variant="secondary" onClick={() => setFilter("all")}>
                    {pickLocale(uiLanguage, "Show all tasks", "सभी कार्य दिखाएं")}
                  </Button>
                  <Button variant="primary" onClick={onBackHome}>
                    {pickLocale(uiLanguage, "Create a task on Home", "होम पर कार्य बनाएं")}
                  </Button>
                </>
              }
            />
          ) : (
            <div className={styles.sections}>
              {showPendingSection &&
                renderTaskSection("tasks-pending-heading", t("tasks.pendingHeading"), pendingTasks)}
              {showCompletedSection &&
                renderTaskSection(
                  "tasks-completed-heading",
                  t("tasks.completedHeading"),
                  completedTasks,
                )}
              {showCancelledSection &&
                renderTaskSection(
                  "tasks-cancelled-heading",
                  pickLocale(uiLanguage, "Cancelled tasks", "रद्द किए गए कार्य"),
                  cancelledTasks,
                )}
            </div>
          )}
        </>
      )}

      <Dialog
        open={editingTask !== null}
        onClose={closeEditDialog}
        dismissible={!isEditingUpdating}
        title={t("tasks.editTitle")}
      >
        <form className={styles.editForm} onSubmit={(e) => void handleEditSubmit(e)} noValidate>
          {editSubmitError && (
            <Alert
              variant="error"
              title={pickLocale(
                uiLanguage,
                "Could not save task changes",
                "कार्य बदलाव सहेजे नहीं जा सके",
              )}
            >
              <p>{editSubmitError.message}</p>
              {editSubmitError.recoveryHint && <p>{editSubmitError.recoveryHint}</p>}
            </Alert>
          )}

          <TextField
            label={t("tasks.titleLabel")}
            required
            maxLength={200}
            value={editTitle}
            onChange={(e) => {
              setEditTitle(e.target.value);
              if (editTitleError) setEditTitleError(null);
            }}
            error={editTitleError ?? undefined}
            helpText={pickLocale(
              uiLanguage,
              "Required, up to 200 characters.",
              "आवश्यक, अधिकतम 200 अक्षर।",
            )}
            disabled={isEditingUpdating}
          />

          <TextArea
            label={t("tasks.descriptionLabel")}
            maxLength={2000}
            rows={4}
            value={editDescription}
            onChange={(e) => {
              setEditDescription(e.target.value);
              if (editDescError) setEditDescError(null);
            }}
            error={editDescError ?? undefined}
            helpText={pickLocale(
              uiLanguage,
              "Optional notes, up to 2000 characters.",
              "वैकल्पिक टिप्पणियां, अधिकतम 2000 अक्षर।",
            )}
            disabled={isEditingUpdating}
          />

          <div className={styles.dialogFooterActions}>
            <Button
              variant="secondary"
              onClick={closeEditDialog}
              disabled={isEditingUpdating}
            >
              {t("common.cancel")}
            </Button>
            <Button
              type="submit"
              variant="primary"
              loading={isEditingUpdating}
              disabled={isEditingUpdating}
            >
              {pickLocale(uiLanguage, "Save changes", "बदलाव सहेजें")}
            </Button>
          </div>
        </form>
      </Dialog>

      <UndoConfirmDialog
        target={undoTarget}
        onClose={() => setUndoTarget(null)}
        onResult={handleUndoResult}
      />
    </div>
  );
}
