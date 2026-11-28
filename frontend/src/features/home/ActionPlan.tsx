import { useEffect, useState } from "react";
import { Alert, Button, Dialog } from "../../components/ui";
import type { PlanWorkflowController } from "../../hooks/usePlanWorkflow";
import type { ActionItem } from "../../types/autocore";
import { ActionCard } from "./ActionCard";
import { ActionEditDialog } from "./ActionEditDialog";
import { ApprovalPanel } from "./ApprovalPanel";
import { ClarificationPanel } from "./ClarificationPanel";
import { ExecutionResults } from "./ExecutionResults";
import { PlanChangeSummary } from "./PlanChangeSummary";
import { PlanStatusBanner } from "./PlanStatusBanner";
import styles from "./ActionPlan.module.css";

export interface ActionPlanProps {
  workflow: PlanWorkflowController;
  isSpeaking: boolean;
  speechSupported: boolean;
  speechNotice: string | null;
  onSpeakSummary: (text: string) => void;
  onStopSpeaking: () => void;
  onStartNewCommand: () => void;
}

export function ActionPlan({
  workflow,
  isSpeaking,
  speechSupported,
  speechNotice,
  onSpeakSummary,
  onStopSpeaking,
  onStartNewCommand,
}: ActionPlanProps) {
  const [editingAction, setEditingAction] = useState<ActionItem | null>(null);
  const [removingAction, setRemovingAction] = useState<ActionItem | null>(null);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);

  const { activePlan, lastInterpretResponse, staleConflictNotice } = workflow;

  // Close open action dialogs automatically on 409 stale plan refresh so updated plan is visible
  useEffect(() => {
    if (staleConflictNotice) {
      setEditingAction(null);
      setRemovingAction(null);
      setConfirmResetOpen(false);
    }
  }, [staleConflictNotice]);

  if (!activePlan && !lastInterpretResponse) {
    return (
      <section className={styles.container} aria-label="Action plan preview">
        <p>
          Submit an instruction above to build a reviewable plan. Nothing runs until you approve
          and run it.
        </p>
      </section>
    );
  }

  if (!activePlan && lastInterpretResponse) {
    return (
      <section className={styles.container} aria-label="Command outcome">
        <Alert
          variant={lastInterpretResponse.outcome === "unsupported" ? "warning" : "info"}
          title={
            lastInterpretResponse.outcome === "unsupported"
              ? "Request not supported"
              : "Plan cancelled"
          }
          actions={
            <Button variant="secondary" onClick={onStartNewCommand}>
              Start a new command
            </Button>
          }
        >
          {lastInterpretResponse.message}
        </Alert>
      </section>
    );
  }

  if (!activePlan) return null;

  const sortedActions = [...activePlan.actions].sort(
    (a, b) => a.execution_order - b.execution_order,
  );
  const titleById = new Map(sortedActions.map((a) => [a.id, a.human_title]));
  const changeByActionId = new Map(
    (workflow.diffSummary?.actionChanges ?? []).map((c) => [c.actionId, c]),
  );
  const spokenText = lastInterpretResponse?.spoken_feedback || activePlan.spoken_summary;

  const dependentActionsOfRemoving = removingAction
    ? sortedActions.filter(
        (a) =>
          a.id !== removingAction.id &&
          a.status !== "cancelled" &&
          (a.depends_on.includes(removingAction.id) ||
            a.data_dependencies.includes(removingAction.id)),
      )
    : [];

  const hasPendingActions = sortedActions.some((a) =>
    a.status === "needs_clarification" ||
    a.status === "awaiting_approval" ||
    a.status === "approved" ||
    a.status === "ready" ||
    a.status === "executing",
  );
  const hasUnsavedDraft = workflow.instructionDraft.trim().length > 0;
  const needsResetConfirm = hasPendingActions || hasUnsavedDraft;
  const hasExecutionResults = sortedActions.some(
    (a) =>
      a.status === "completed" ||
      a.status === "awaiting_user_action" ||
      a.status === "failed" ||
      a.status === "unknown_outcome" ||
      a.status === "blocked",
  );

  const handleRequestNewCommand = () => {
    if (needsResetConfirm) {
      setConfirmResetOpen(true);
    } else {
      onStartNewCommand();
    }
  };

  return (
    <section className={styles.container} aria-labelledby="plan-review-heading">
      <PlanStatusBanner
        plan={activePlan}
        isSpeaking={isSpeaking}
        speechSupported={speechSupported}
        speechNotice={speechNotice}
        spokenText={spokenText}
        isMutating={workflow.isMutating}
        isRefreshing={workflow.pendingMutation === "refreshing"}
        staleConflictNotice={workflow.staleConflictNotice}
        executionUncertaintyNotice={workflow.executionUncertaintyNotice}
        error={workflow.lastErrorOrigin === "interpret" ? null : workflow.error}
        onSpeakSummary={onSpeakSummary}
        onStopSpeaking={onStopSpeaking}
        onRefreshPlan={() => void workflow.refreshActivePlan()}
        onStartNewCommand={handleRequestNewCommand}
        onDismissNotices={workflow.dismissNotices}
      />

      {workflow.diffSummary && <PlanChangeSummary diff={workflow.diffSummary} />}

      <ClarificationPanel
        clarifications={activePlan.pending_clarifications}
        isMutating={workflow.isMutating}
        mutatingClarificationId={
          workflow.pendingMutation === "clarifying" ? workflow.mutationTargetId : null
        }
        onResolve={(clrId, opts) => void workflow.resolveClarification(clrId, opts)}
      />

      {hasExecutionResults && (
        <ExecutionResults
          plan={activePlan}
          isMutating={workflow.isMutating}
          mutatingActionId={
            workflow.pendingMutation === "retrying" ? workflow.mutationTargetId : null
          }
          onRetryAction={(id) => void workflow.retryFailedAction(id)}
        />
      )}

      <ol className={styles.actionList} aria-label="Planned actions">
        {sortedActions.map((action, index) => (
          <li key={action.id}>
            <ActionCard
              action={action}
              index={index}
              timezone={activePlan.timezone}
              titleById={titleById}
              changeInfo={changeByActionId.get(action.id)}
              hasPendingClarifications={activePlan.pending_clarifications.length > 0}
              isSelected={workflow.selectedActionIds.includes(action.id)}
              isMutating={workflow.isMutating}
              isTargetMutating={
                workflow.isMutating &&
                workflow.pendingMutation === "approving" &&
                workflow.mutationTargetId === action.id
              }
              onToggleSelect={workflow.toggleActionSelection}
              onApproveSingle={(id) => void workflow.approveActions("approved", [id])}
              onRejectSingle={(id) => void workflow.approveActions("rejected", [id])}
              onEdit={(act) => {
                workflow.dismissNotices();
                setEditingAction(act);
              }}
              onRemove={(act) => {
                workflow.dismissNotices();
                setRemovingAction(act);
              }}
              onRetry={(id) => void workflow.retryFailedAction(id)}
            />
          </li>
        ))}
      </ol>

      <ApprovalPanel
        plan={activePlan}
        selectedActionIds={workflow.selectedActionIds}
        pendingMutation={workflow.pendingMutation}
        onApprove={(decision, ids) => void workflow.approveActions(decision, ids)}
        onExecute={(ids) => void workflow.executeApprovedActions(ids)}
      />

      {!hasExecutionResults && (
        <ExecutionResults
          plan={activePlan}
          isMutating={workflow.isMutating}
          mutatingActionId={
            workflow.pendingMutation === "retrying" ? workflow.mutationTargetId : null
          }
          onRetryAction={(id) => void workflow.retryFailedAction(id)}
        />
      )}

      <ActionEditDialog
        action={editingAction}
        timezone={activePlan.timezone}
        isSaving={workflow.pendingMutation === "editing"}
        serverError={workflow.error}
        onClose={() => {
          workflow.dismissNotices();
          setEditingAction(null);
        }}
        onSave={async (actionId, params) => {
          const updated = await workflow.editAction(actionId, params);
          if (updated) {
            setEditingAction(null);
          }
        }}
      />

      <Dialog
        open={Boolean(removingAction)}
        onClose={() => {
          workflow.dismissNotices();
          setRemovingAction(null);
        }}
        dismissible={workflow.pendingMutation !== "removing"}
        title="Remove action from plan?"
        returnFocusTo={() => document.getElementById("plan-review-heading")}
        footer={
          <div className={styles.removeDialogActions}>
            <Button
              variant="secondary"
              disabled={workflow.pendingMutation === "removing"}
              onClick={() => {
                workflow.dismissNotices();
                setRemovingAction(null);
              }}
            >
              Keep action
            </Button>
            <Button
              variant="destructive"
              loading={workflow.pendingMutation === "removing"}
              onClick={async () => {
                if (!removingAction) return;
                const targetId = removingAction.id;
                const updated = await workflow.removeAction(targetId);
                if (updated) {
                  setRemovingAction(null);
                }
              }}
            >
              Remove action
            </Button>
          </div>
        }
      >
        {removingAction && (
          <>
            {workflow.error && (
              <Alert variant="error" title="Could not remove action">
                <div>{workflow.error.message}</div>
                {workflow.error.recoveryHint && <div>{workflow.error.recoveryHint}</div>}
              </Alert>
            )}
            <p>
              Remove <strong>{removingAction.human_title}</strong> from this plan?
            </p>
            {dependentActionsOfRemoving.length > 0 && (
              <Alert variant="warning">
                Linked actions ({dependentActionsOfRemoving.map((a) => a.human_title).join(", ")})
                may also be affected or require your approval again.
              </Alert>
            )}
          </>
        )}
      </Dialog>
      <Dialog
        open={confirmResetOpen}
        onClose={() => setConfirmResetOpen(false)}
        title="Start a new command?"
        returnFocusTo={() => document.getElementById("plan-review-heading")}
        footer={
          <div className={styles.removeDialogActions}>
            <Button variant="secondary" onClick={() => setConfirmResetOpen(false)}>
              Keep current plan
            </Button>
            <Button
              variant="destructive"
              onClick={() => {
                setConfirmResetOpen(false);
                onStartNewCommand();
              }}
            >
              Discard and start new
            </Button>
          </div>
        }
      >
        <p>
          You have unexecuted actions or unsaved text in your current plan. Starting a new command
          will clear this workspace.
        </p>
      </Dialog>
    </section>
  );
}
