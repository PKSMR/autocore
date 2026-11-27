import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { CalendarClock, CheckCircle2, CheckSquare, Globe, Pencil, RefreshCw, RotateCcw } from "lucide-react";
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
import type { TaskItem } from "../../types/autocore";
import { formatLocalDateTime, resolveTimeZone } from "../../utils/planDiff";
import routeStyles from "./RoutePage.module.css";
import styles from "./TasksView.module.css";

type TaskFilter = "all" | "pending" | "completed";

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
  const { timezone } = useAccessibility();
  const displayTimezone = resolveTimeZone(timezone);

  const [tasks, setTasks] = useState<TaskItem[]>([]);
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
      const data = await autoCoreApi.listTasks(controller.signal);
      if (controller.signal.aborted || loadGen !== mutationGenRef.current) return;
      setTasks(data);
      setError(null);
    } catch (err) {
      if (controller.signal.aborted) return;
      const apiErr = toApiError(err, "Unable to load tasks.");
      if (!apiErr.isAborted) {
        setError(apiErr);
      }
    } finally {
      if (listControllerRef.current === controller) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    void loadTasks();
    return () => {
      listControllerRef.current?.abort();
    };
  }, [loadTasks]);

  const handleToggleStatus = useCallback(
    async (task: TaskItem) => {
      if (updatingIdsRef.current.has(task.id)) return;

      const nextStatus: "pending" | "completed" =
        task.status === "completed" ? "pending" : "completed";

      markUpdating(task.id, true);
      setActionError(null);

      try {
        const updated = await autoCoreApi.updateTask(task.id, { status: nextStatus });
        mutationGenRef.current += 1;
        setTasks((prev) => prev.map((item) => (item.id === updated.id ? updated : item)));
      } catch (err) {
        const apiErr = toApiError(err, "Unable to update task status.");
        if (!apiErr.isAborted) {
          setActionError(apiErr);
        }
      } finally {
        markUpdating(task.id, false);
      }
    },
    [markUpdating],
  );

  const openEditDialog = useCallback((task: TaskItem) => {
    if (updatingIdsRef.current.has(task.id)) return;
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
        setEditTitleError("Task title is required.");
        valid = false;
      } else if (trimmedTitle.length > 200) {
        setEditTitleError("Task title must be 200 characters or fewer.");
        valid = false;
      } else {
        setEditTitleError(null);
      }

      if (trimmedDescription.length > 2000) {
        setEditDescError("Description must be 2000 characters or fewer.");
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
        const apiErr = toApiError(err, "Unable to save task changes.");
        if (!apiErr.isAborted) {
          setEditSubmitError(apiErr);
        }
      } finally {
        markUpdating(targetId, false);
      }
    },
    [editingTask, editTitle, editDescription, markUpdating],
  );

  const { pendingTasks, completedTasks } = useMemo(() => {
    const pending: TaskItem[] = [];
    const completed: TaskItem[] = [];
    for (const task of tasks) {
      if (task.status === "completed") {
        completed.push(task);
      } else {
        pending.push(task);
      }
    }
    return { pendingTasks: pending, completedTasks: completed };
  }, [tasks]);

  const renderTaskCard = (task: TaskItem) => {
    const isCompleted = task.status === "completed";
    const isUpdating = updatingIds.has(task.id);
    const hasDescription = Boolean(task.description && task.description.trim());

    return (
      <li key={task.id}>
        <Card
          variant={isCompleted ? "quiet" : "strong"}
          className={[styles.taskCard, isCompleted ? styles.completedCard : ""]
            .filter(Boolean)
            .join(" ")}
        >
          <div className={styles.taskHeader}>
            <div className={styles.taskTitleBlock}>
              <h3 className={styles.taskTitle}>{task.title}</h3>
            </div>
            <StatusLabel variant={isCompleted ? "success" : "neutral"}>
              {isCompleted ? "Completed" : "Pending"}
            </StatusLabel>
          </div>

          {hasDescription && <p className={styles.taskDescription}>{task.description}</p>}

          {(task.due_at_utc || (isCompleted && task.completed_at)) && (
            <div className={styles.taskMetaRow}>
              {task.due_at_utc && (
                <p className={styles.taskMetaItem}>
                  <CalendarClock size={16} aria-hidden="true" />
                  <span>
                    Due: {formatLocalDateTime(task.due_at_utc, displayTimezone)} ({displayTimezone})
                  </span>
                </p>
              )}
              {isCompleted && task.completed_at && (
                <p className={styles.taskMetaItem}>
                  <CheckCircle2 size={16} aria-hidden="true" />
                  <span>
                    Completed: {formatLocalDateTime(task.completed_at, displayTimezone)} (
                    {displayTimezone})
                  </span>
                </p>
              )}
            </div>
          )}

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
                  ? `Reopen task: ${task.title}`
                  : `Mark complete: ${task.title}`
              }
              onClick={() => void handleToggleStatus(task)}
            >
              {isCompleted ? "Reopen task" : "Mark complete"}
            </Button>

            <Button
              variant="secondary"
              disabled={isUpdating}
              leadingIcon={<Pencil size={16} />}
              aria-label={`Edit: ${task.title}`}
              onClick={() => openEditDialog(task)}
            >
              Edit
            </Button>
          </div>
        </Card>
      </li>
    );
  };

  const renderTaskSection = (
    headingId: string,
    title: string,
    items: TaskItem[],
  ) => (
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
    { key: "all", label: "All", count: tasks.length },
    { key: "pending", label: "Pending", count: pendingTasks.length },
    { key: "completed", label: "Completed", count: completedTasks.length },
  ];

  const showPendingSection =
    (filter === "all" || filter === "pending") && pendingTasks.length > 0;
  const showCompletedSection =
    (filter === "all" || filter === "completed") && completedTasks.length > 0;

  return (
    <div className={routeStyles.page}>
      <header className={routeStyles.topBar}>
        <div className={routeStyles.header}>
          <h1 className={`display-section ${routeStyles.title}`}>TASKS</h1>
          <p className={routeStyles.subtitle}>
            Track, edit, and complete tasks created from your instructions in AutoCore.
          </p>
        </div>

        <div className={routeStyles.headerActions}>
          <Button variant="primary" onClick={onBackHome}>
            Create a task on Home
          </Button>
          <Button
            variant="secondary"
            loading={loading}
            leadingIcon={<RefreshCw size={16} />}
            onClick={() => void loadTasks()}
          >
            Refresh
          </Button>
        </div>
      </header>

      <div className={styles.controlsBar}>
        <div className={styles.filterGroup} role="group" aria-label="Filter tasks">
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
            Times shown in <strong>{displayTimezone}</strong>
          </span>
        </span>
      </div>

      {actionError && (
        <Alert
          variant="error"
          title="Could not update task"
          actions={
            <Button variant="quiet" onClick={() => setActionError(null)}>
              Dismiss
            </Button>
          }
        >
          <p>{actionError.message}</p>
          {actionError.recoveryHint && <p>{actionError.recoveryHint}</p>}
        </Alert>
      )}

      {loading && tasks.length === 0 ? (
        <LoadingState label="Loading tasks…" />
      ) : error && tasks.length === 0 ? (
        <Alert
          variant="error"
          title="Could not load tasks"
          actions={
            <>
              <Button variant="secondary" onClick={() => void loadTasks()}>
                Try again
              </Button>
              <Button variant="quiet" onClick={onBackHome}>
                Return to Home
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
              title="Could not refresh tasks"
              actions={
                <Button variant="secondary" onClick={() => void loadTasks()}>
                  Try again
                </Button>
              }
            >
              {error.message}
            </Alert>
          )}

          {tasks.length === 0 ? (
            <EmptyState
              icon={<CheckSquare size={22} />}
              title="No tasks yet"
              description="Tasks created from your instructions on Home will appear here so you can edit details or mark them complete."
              actions={
                <Button variant="primary" onClick={onBackHome}>
                  Create a task on Home
                </Button>
              }
            />
          ) : !showPendingSection && !showCompletedSection ? (
            <EmptyState
              icon={<CheckSquare size={22} />}
              title={
                filter === "pending" ? "No pending tasks" : "No completed tasks yet"
              }
              description={
                filter === "pending"
                  ? "All saved tasks are currently marked completed."
                  : "Tasks you mark complete will appear here."
              }
              actions={
                <>
                  <Button variant="secondary" onClick={() => setFilter("all")}>
                    Show all tasks
                  </Button>
                  <Button variant="primary" onClick={onBackHome}>
                    Create a task on Home
                  </Button>
                </>
              }
            />
          ) : (
            <div className={styles.sections}>
              {showPendingSection &&
                renderTaskSection("tasks-pending-heading", "Pending tasks", pendingTasks)}
              {showCompletedSection &&
                renderTaskSection("tasks-completed-heading", "Completed tasks", completedTasks)}
            </div>
          )}
        </>
      )}

      <Dialog
        open={editingTask !== null}
        onClose={closeEditDialog}
        dismissible={!isEditingUpdating}
        title="Edit task"
      >
        <form className={styles.editForm} onSubmit={(e) => void handleEditSubmit(e)} noValidate>
          {editSubmitError && (
            <Alert variant="error" title="Could not save task changes">
              <p>{editSubmitError.message}</p>
              {editSubmitError.recoveryHint && <p>{editSubmitError.recoveryHint}</p>}
            </Alert>
          )}

          <TextField
            label="Task title"
            required
            maxLength={200}
            value={editTitle}
            onChange={(e) => {
              setEditTitle(e.target.value);
              if (editTitleError) setEditTitleError(null);
            }}
            error={editTitleError ?? undefined}
            helpText="Required, up to 200 characters."
            disabled={isEditingUpdating}
          />

          <TextArea
            label="Description (optional)"
            maxLength={2000}
            rows={4}
            value={editDescription}
            onChange={(e) => {
              setEditDescription(e.target.value);
              if (editDescError) setEditDescError(null);
            }}
            error={editDescError ?? undefined}
            helpText="Optional notes, up to 2000 characters."
            disabled={isEditingUpdating}
          />

          <div className={styles.dialogFooterActions}>
            <Button
              variant="secondary"
              onClick={closeEditDialog}
              disabled={isEditingUpdating}
            >
              Cancel
            </Button>
            <Button
              type="submit"
              variant="primary"
              loading={isEditingUpdating}
              disabled={isEditingUpdating}
            >
              Save changes
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  );
}
