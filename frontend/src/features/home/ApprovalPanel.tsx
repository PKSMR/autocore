import { useState } from "react";
import { CheckCheck, Play, XCircle } from "lucide-react";
import { Alert, Button, Card, Dialog, LoadingState, StatusLabel } from "../../components/ui";
import type { PendingMutationType } from "../../hooks/usePlanWorkflow";
import type { Plan } from "../../types/autocore";
import styles from "./ApprovalPanel.module.css";

export interface ApprovalPanelProps {
  plan: Plan;
  selectedActionIds: string[];
  pendingMutation: PendingMutationType;
  onApprove: (decision: "approved" | "rejected", actionIds?: string[] | null) => void;
  onExecute: (actionIds?: string[] | null) => void;
}

export function ApprovalPanel({
  plan,
  selectedActionIds,
  pendingMutation,
  onApprove,
  onExecute,
}: ApprovalPanelProps) {
  const [confirmRejectAllOpen, setConfirmRejectAllOpen] = useState(false);

  const isMutating = pendingMutation !== null;
  const isApproving = pendingMutation === "approving";
  const isRejecting = pendingMutation === "rejecting";
  const isExecuting = pendingMutation === "executing";

  const hasClarifications = plan.pending_clarifications.length > 0;

  const awaitingApprovalActions = plan.actions.filter((a) => a.status === "awaiting_approval");
  const readyActions = plan.actions.filter((a) => a.status === "ready" || a.status === "approved");
  const blockedActions = plan.actions.filter((a) => a.status === "blocked");
  const cancelledActions = plan.actions.filter((a) => a.status === "cancelled");

  const selectedAwaitingIds = awaitingApprovalActions
    .filter((a) => selectedActionIds.includes(a.id))
    .map((a) => a.id);
  const selectedReadyIds = readyActions
    .filter((a) => selectedActionIds.includes(a.id))
    .map((a) => a.id);

  // If no pending actions and no ready actions remain (e.g. plan already finished or all cancelled), hide approval/execute bar
  if (
    awaitingApprovalActions.length === 0 &&
    readyActions.length === 0 &&
    !hasClarifications &&
    !isExecuting
  ) {
    return null;
  }

  const actionsToRunPreview =
    selectedReadyIds.length > 0
      ? readyActions.filter((a) => selectedReadyIds.includes(a.id))
      : readyActions;

  const canRunApproved = readyActions.length > 0 && !hasClarifications && !isMutating;

  return (
    <Card variant="strong" className={styles.panel}>
      <h2 className={styles.sectionTitle}>Approval &amp; execution</h2>

      <div className={styles.summaryGrid} aria-label="Plan approval status summary">
        {awaitingApprovalActions.length > 0 && (
          <StatusLabel variant="accent">
            {awaitingApprovalActions.length} waiting for approval
          </StatusLabel>
        )}
        {readyActions.length > 0 && (
          <StatusLabel variant="success">
            {readyActions.length} approved &amp; ready to run
          </StatusLabel>
        )}
        {hasClarifications && (
          <StatusLabel variant="warning">
            {plan.pending_clarifications.length} question
            {plan.pending_clarifications.length === 1 ? "" : "s"} remaining
          </StatusLabel>
        )}
        {blockedActions.length > 0 && (
          <StatusLabel variant="error">{blockedActions.length} blocked</StatusLabel>
        )}
        {cancelledActions.length > 0 && (
          <StatusLabel variant="neutral">{cancelledActions.length} cancelled</StatusLabel>
        )}
      </div>

      {hasClarifications && (
        <p className={styles.explanation}>
          Answer the open question(s) above first. Approval and execution stay disabled until
          every blocking question is resolved.
        </p>
      )}

      {/* Approval controls */}
      {awaitingApprovalActions.length > 0 && (
        <>
          <p className={styles.explanation}>
            Approving confirms the plan details above. Approving never runs anything automatically.
          </p>
          <div className={styles.controlsRow}>
            <Button
              variant={readyActions.length === 0 ? "primary" : "secondary"}
              disabled={hasClarifications || isMutating}
              loading={isApproving}
              leadingIcon={<CheckCheck size={18} />}
              onClick={() => onApprove("approved", null)}
            >
              Approve all pending ({awaitingApprovalActions.length})
            </Button>

            {selectedAwaitingIds.length > 0 &&
              selectedAwaitingIds.length < awaitingApprovalActions.length && (
                <Button
                  variant="secondary"
                  disabled={hasClarifications || isMutating}
                  loading={isApproving}
                  onClick={() => onApprove("approved", selectedAwaitingIds)}
                >
                  Approve selected ({selectedAwaitingIds.length})
                </Button>
              )}

            {selectedAwaitingIds.length > 0 && (
              <Button
                variant="destructive"
                disabled={isMutating}
                loading={isRejecting}
                leadingIcon={<XCircle size={18} />}
                onClick={() => onApprove("rejected", selectedAwaitingIds)}
              >
                Reject selected ({selectedAwaitingIds.length})
              </Button>
            )}

            <Button
              variant="quiet"
              disabled={isMutating}
              onClick={() => setConfirmRejectAllOpen(true)}
            >
              Reject plan
            </Button>
          </div>
        </>
      )}

      {/* Separate Execution controls */}
      {readyActions.length > 0 && (
        <>
          {awaitingApprovalActions.length > 0 && <hr className={styles.divider} />}

          <div>
            <p className={styles.explanation}>
              <strong>Ready to run:</strong> Running will carry out{" "}
              {actionsToRunPreview.length} approved action
              {actionsToRunPreview.length === 1 ? "" : "s"}:
            </p>
            <ul className={styles.runList}>
              {actionsToRunPreview.map((act) => (
                <li key={act.id}>{act.human_title}</li>
              ))}
            </ul>
          </div>

          {isExecuting && <LoadingState label="Carrying out your approved actions..." />}

          <div className={styles.controlsRow}>
            <Button
              variant="primary"
              disabled={!canRunApproved}
              loading={isExecuting}
              leadingIcon={<Play size={18} />}
              onClick={() =>
                onExecute(selectedReadyIds.length > 0 ? selectedReadyIds : null)
              }
            >
              {selectedReadyIds.length > 0
                ? `Run selected approved (${selectedReadyIds.length})`
                : `Run approved actions (${readyActions.length})`}
            </Button>

            {awaitingApprovalActions.length === 0 && (
              <Button
                variant="quiet"
                disabled={isMutating}
                onClick={() => setConfirmRejectAllOpen(true)}
              >
                Cancel approved actions
              </Button>
            )}
          </div>
        </>
      )}

      <Dialog
        open={confirmRejectAllOpen}
        onClose={() => setConfirmRejectAllOpen(false)}
        dismissible={!isMutating}
        title="Reject pending actions in this plan?"
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmRejectAllOpen(false)}>
              Keep plan
            </Button>
            <Button
              variant="destructive"
              loading={isRejecting}
              onClick={() => {
                setConfirmRejectAllOpen(false);
                onApprove("rejected", null);
              }}
            >
              Reject pending actions
            </Button>
          </>
        }
      >
        <Alert variant="warning">
          This marks all unexecuted pending or approved actions in this plan as cancelled. Already
          completed actions will not be undone.
        </Alert>
      </Dialog>
    </Card>
  );
}
