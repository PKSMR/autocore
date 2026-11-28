import { RefreshCw, RotateCcw, Volume2, VolumeX } from "lucide-react";
import { Alert, Button, StatusLabel, type StatusVariant } from "../../components/ui";
import type { ApiError } from "../../api/client";
import type { Plan } from "../../types/autocore";
import styles from "./PlanStatusBanner.module.css";

const DEVANAGARI_RE = /[\u0900-\u097F]/;

export interface PlanStatusBannerProps {
  plan: Plan;
  isSpeaking: boolean;
  speechSupported: boolean;
  speechNotice: string | null;
  spokenText: string;
  isMutating: boolean;
  isRefreshing: boolean;
  staleConflictNotice: string | null;
  executionUncertaintyNotice: string | null;
  error: ApiError | null;
  onSpeakSummary: (text: string) => void;
  onStopSpeaking: () => void;
  onRefreshPlan: () => void;
  onStartNewCommand: () => void;
  onDismissNotices: () => void;
}

const WORKFLOW_STAGES = [
  "1. Your instruction",
  "2. Review your plan",
  "3. Resolve questions",
  "4. Approve actions",
  "5. Run approved actions",
  "6. Review results",
] as const;

function getActiveStageIndex(plan: Plan): number {
  if (plan.pending_clarifications.length > 0 || plan.status === "needs_clarification") {
    return 2;
  }
  if (
    plan.status === "completed" ||
    plan.status === "partially_completed" ||
    plan.status === "awaiting_user_action" ||
    plan.status === "failed" ||
    plan.status === "cancelled"
  ) {
    return 5;
  }
  if (plan.status === "executing" || plan.status === "ready") {
    return 4;
  }
  if (plan.status === "awaiting_approval" || plan.status === "draft") {
    return 3;
  }
  return 1;
}

export function getPlanStatusVariant(status: string): StatusVariant {
  switch (status) {
    case "completed":
    case "ready":
      return "success";
    case "needs_clarification":
    case "awaiting_user_action":
    case "partially_completed":
      return "warning";
    case "failed":
      return "error";
    case "awaiting_approval":
      return "accent";
    default:
      return "neutral";
  }
}

export function PlanStatusBanner({
  plan,
  isSpeaking,
  speechSupported,
  speechNotice,
  spokenText,
  isMutating,
  isRefreshing,
  staleConflictNotice,
  executionUncertaintyNotice,
  error,
  onSpeakSummary,
  onStopSpeaking,
  onRefreshPlan,
  onStartNewCommand,
  onDismissNotices,
}: PlanStatusBannerProps) {
  const activeStage = getActiveStageIndex(plan);
  const activeActionsCount = plan.actions.filter((a) => a.status !== "cancelled").length;

  return (
    <div className={styles.banner}>
      <ol className={styles.steps} aria-label="Workflow stages">
        {WORKFLOW_STAGES.map((label, index) => {
          const isActive = index === activeStage;
          const isDone = index < activeStage;
          return (
            <li
              key={label}
              aria-current={isActive ? "step" : undefined}
              className={[
                styles.stepItem,
                isActive ? styles.stepActive : isDone ? styles.stepDone : "",
              ]
                .filter(Boolean)
                .join(" ")}
            >
              {label}
            </li>
          );
        })}
      </ol>

      <div className={styles.headerRow}>
        <div className={styles.titleGroup}>
          <h2 id="plan-review-heading" className={styles.heading}>
            Review your plan
          </h2>
          <p
            className={styles.summary}
            lang={DEVANAGARI_RE.test(plan.summary) ? "hi" : undefined}
          >
            {plan.summary}
          </p>
        </div>

        <div className={styles.metaRow}>
          <StatusLabel variant={getPlanStatusVariant(plan.status)}>
            {plan.status_label}
          </StatusLabel>
          <span className={styles.metaText}>
            v{plan.current_version} · {activeActionsCount} active action
            {activeActionsCount === 1 ? "" : "s"} · {plan.timezone} ·{" "}
            {plan.interpretation_mode === "local_llm" ? "Local AI" : "Built-in rules"}
          </span>
        </div>
      </div>

      <div className={styles.controlsRow}>
        {spokenText &&
          (isSpeaking ? (
            <Button
              variant="secondary"
              onClick={onStopSpeaking}
              leadingIcon={<VolumeX size={18} />}
            >
              Stop reading aloud
            </Button>
          ) : (
            <Button
              variant="secondary"
              disabled={!speechSupported}
              onClick={() => onSpeakSummary(spokenText)}
              leadingIcon={<Volume2 size={18} />}
            >
              Read summary aloud
            </Button>
          ))}

        <Button
          variant="secondary"
          disabled={isMutating && !isRefreshing}
          loading={isRefreshing}
          onClick={onRefreshPlan}
          leadingIcon={<RefreshCw size={16} />}
        >
          Refresh plan
        </Button>

        <Button
          variant="quiet"
          disabled={isMutating}
          onClick={onStartNewCommand}
          leadingIcon={<RotateCcw size={16} />}
        >
          Start new command
        </Button>

        {speechNotice && (
          <p className={styles.speechNotice} role="status" aria-live="polite">
            {speechNotice}
          </p>
        )}
      </div>

      {staleConflictNotice && (
        <Alert
          variant="warning"
          title="Plan updated — review required"
          actions={
            <Button variant="quiet" onClick={onDismissNotices}>
              Dismiss
            </Button>
          }
        >
          {staleConflictNotice}
        </Alert>
      )}

      {executionUncertaintyNotice && (
        <Alert
          variant="warning"
          title="Connection interrupted during execution"
          actions={
            <Button variant="secondary" onClick={onRefreshPlan}>
              Check latest plan status
            </Button>
          }
        >
          {executionUncertaintyNotice}
        </Alert>
      )}

      {error && (
        <Alert
          variant={error.isPolicyRejected ? "error" : "warning"}
          title={error.isPolicyRejected ? "Action not permitted" : "Could not complete request"}
          actions={
            <Button variant="quiet" onClick={onDismissNotices}>
              Dismiss
            </Button>
          }
        >
          <div>{error.message}</div>
          {error.recoveryHint && <div>{error.recoveryHint}</div>}
        </Alert>
      )}
    </div>
  );
}
