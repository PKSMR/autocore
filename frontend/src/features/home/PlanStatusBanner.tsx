import { RefreshCw, RotateCcw, Volume2, VolumeX } from "lucide-react";
import { Alert, Button, StatusLabel, type StatusVariant } from "../../components/ui";
import type { ApiError } from "../../api/client";
import type { Plan } from "../../types/autocore";
import { useHomeText } from "./homeLabels";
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
  onReplaySummary?: () => void;
  onRefreshPlan: () => void;
  onStartNewCommand: () => void;
  onDismissNotices: () => void;
}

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
  onReplaySummary,
  onRefreshPlan,
  onStartNewCommand,
  onDismissNotices,
}: PlanStatusBannerProps) {
  const { t, tx } = useHomeText();
  const activeStage = getActiveStageIndex(plan);
  const activeActionsCount = plan.actions.filter((a) => a.status !== "cancelled").length;

  const workflowStages = [
    tx("extra.stage1"),
    tx("extra.stage2"),
    tx("extra.stage3"),
    tx("extra.stage4"),
    tx("extra.stage5"),
    tx("extra.stage6"),
  ];

  const localizedStatusLabel = t(`plan.status.${plan.status}`);
  const statusDisplay =
    localizedStatusLabel !== `plan.status.${plan.status}` && plan.status_label === plan.status
      ? localizedStatusLabel
      : plan.status_label;

  return (
    <div className={styles.banner}>
      <ol className={styles.steps} aria-label={tx("extra.workflowStagesAria")}>
        {workflowStages.map((label, index) => {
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
            {tx("extra.reviewYourPlan")}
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
            {statusDisplay}
          </StatusLabel>
          <span className={styles.metaText}>
            {tx("extra.activeActionsMeta", {
              version: plan.current_version,
              count: activeActionsCount,
              plural: activeActionsCount === 1 ? "" : "s",
              timezone: plan.timezone,
              mode:
                plan.interpretation_mode === "local_llm"
                  ? tx("extra.modeLlmShort")
                  : tx("extra.modeFallbackShort"),
            })}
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
              {tx("extra.stopReadingAloud")}
            </Button>
          ) : (
            <Button
              variant="secondary"
              disabled={!speechSupported}
              onClick={() => onSpeakSummary(spokenText)}
              leadingIcon={<Volume2 size={18} />}
            >
              {tx("extra.readSummaryAloud")}
            </Button>
          ))}

        {spokenText && onReplaySummary && speechSupported && (
          <Button
            variant="quiet"
            onClick={onReplaySummary}
            leadingIcon={<Volume2 size={16} />}
          >
            {t("speech.replaySpeaking")}
          </Button>
        )}

        <Button
          variant="secondary"
          disabled={isMutating && !isRefreshing}
          loading={isRefreshing}
          onClick={onRefreshPlan}
          leadingIcon={<RefreshCw size={16} />}
        >
          {tx("extra.refreshPlan")}
        </Button>

        <Button
          variant="quiet"
          disabled={isMutating}
          onClick={onStartNewCommand}
          leadingIcon={<RotateCcw size={16} />}
        >
          {tx("extra.startNewCommand")}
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
          title={tx("extra.planUpdatedTitle")}
          actions={
            <Button variant="quiet" onClick={onDismissNotices}>
              {t("common.dismiss")}
            </Button>
          }
        >
          {staleConflictNotice}
        </Alert>
      )}

      {executionUncertaintyNotice && (
        <Alert
          variant="warning"
          title={tx("extra.connectionInterruptedTitle")}
          actions={
            <Button variant="secondary" onClick={onRefreshPlan}>
              {tx("extra.checkLatestStatus")}
            </Button>
          }
        >
          {executionUncertaintyNotice}
        </Alert>
      )}

      {error && (
        <Alert
          variant={error.isPolicyRejected && !error.isUnmatchedUnsupported ? "error" : "warning"}
          title={
            error.isUnmatchedUnsupported
              ? t("home.unsupportedTitle")
              : error.isPolicyRejected
                ? t("home.policyRejectedTitle")
                : tx("extra.couldNotComplete")
          }
          actions={
            <Button variant="quiet" onClick={onDismissNotices}>
              {t("common.dismiss")}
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
