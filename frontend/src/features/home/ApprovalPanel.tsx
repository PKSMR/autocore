import { useState } from "react";
import { CheckCheck, Mic, Play, Square, X, XCircle } from "lucide-react";
import { Alert, Button, Card, Dialog, LoadingState, StatusLabel, TextField } from "../../components/ui";
import { useOptionalPlanWorkflowContext } from "../../context/PlanWorkflowContext";
import type { PendingMutationType, VoiceAuthFeedbackState } from "../../hooks/usePlanWorkflow";
import { formatDateTime } from "../../i18n";
import type { Plan } from "../../types/autocore";
import { useHomeText } from "./homeLabels";
import styles from "./ApprovalPanel.module.css";

export interface ApprovalPanelProps {
  plan: Plan;
  selectedActionIds: string[];
  pendingMutation: PendingMutationType;
  voiceAuthState?: VoiceAuthFeedbackState | null;
  canVoiceConfirmMic?: boolean;
  isVoiceConfirmRecording?: boolean;
  isVoiceConfirmTranscribing?: boolean;
  voiceConfirmTranscript?: string;
  onVoiceConfirmTranscriptChange?: (text: string) => void;
  onStartVoiceConfirmMic?: () => void;
  onStopVoiceConfirmMic?: () => void;
  onCancelVoiceConfirmMic?: () => void;
  onSubmitVoiceConfirm?: (text: string) => void;
  onConfirmProposal?: () => void;
  onCancelProposal?: () => void;
  onRenewProposal?: () => void;
  onApprove: (decision: "approved" | "rejected", actionIds?: string[] | null) => void;
  onExecute: (actionIds?: string[] | null) => void;
}

export function ApprovalPanel({
  plan,
  selectedActionIds,
  pendingMutation,
  voiceAuthState = null,
  canVoiceConfirmMic = false,
  isVoiceConfirmRecording = false,
  isVoiceConfirmTranscribing = false,
  voiceConfirmTranscript = "",
  onVoiceConfirmTranscriptChange,
  onStartVoiceConfirmMic,
  onStopVoiceConfirmMic,
  onCancelVoiceConfirmMic,
  onSubmitVoiceConfirm,
  onConfirmProposal,
  onCancelProposal,
  onRenewProposal,
  onApprove,
  onExecute,
}: ApprovalPanelProps) {
  const { t, tx, uiLanguage } = useHomeText();
  const optionalWorkflow = useOptionalPlanWorkflowContext();
  const [confirmRejectAllOpen, setConfirmRejectAllOpen] = useState(false);
  const [voiceConfirmOpen, setVoiceConfirmOpen] = useState(false);

  const handleConfirmProposal =
    onConfirmProposal ??
    (optionalWorkflow ? () => void optionalWorkflow.confirmPendingProposal() : undefined);
  const handleCancelProposal =
    onCancelProposal ??
    (optionalWorkflow ? () => void optionalWorkflow.cancelPendingProposal() : undefined);
  const handleRenewProposal =
    onRenewProposal ??
    (optionalWorkflow ? () => void optionalWorkflow.renewPendingProposal() : undefined);

  const isMutating = pendingMutation !== null;
  const isApproving = pendingMutation === "approving";
  const isRejecting = pendingMutation === "rejecting";
  const isExecuting = pendingMutation === "executing";
  const isVoiceConfirming = pendingMutation === "voice_confirming";
  const isConfirmingProposal = pendingMutation === "confirming_proposal";
  const isCancellingProposal = pendingMutation === "cancelling_proposal";
  const isRenewingProposal = pendingMutation === "renewing_proposal";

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

  const planVoiceAuthState =
    voiceAuthState?.pendingProposal?.operation_type === "undo" ? null : voiceAuthState;

  // If no pending actions and no ready actions remain (e.g. plan already finished or all cancelled), hide approval/execute bar unless voiceAuthState is visible
  if (
    awaitingApprovalActions.length === 0 &&
    readyActions.length === 0 &&
    !hasClarifications &&
    !isExecuting &&
    !planVoiceAuthState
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
      <h2 className={styles.sectionTitle}>{tx("extra.approvalSectionTitle")}</h2>

      <div className={styles.summaryGrid} aria-label={tx("extra.approvalSummaryAria")}>
        {awaitingApprovalActions.length > 0 && (
          <StatusLabel variant="accent">
            {tx("extra.waitingApprovalCount", { count: awaitingApprovalActions.length })}
          </StatusLabel>
        )}
        {readyActions.length > 0 && (
          <StatusLabel variant="success">
            {tx("extra.approvedReadyCount", { count: readyActions.length })}
          </StatusLabel>
        )}
        {hasClarifications && (
          <StatusLabel variant="warning">
            {tx("extra.questionsRemaining", {
              count: plan.pending_clarifications.length,
              plural: plan.pending_clarifications.length === 1 ? "" : "s",
            })}
          </StatusLabel>
        )}
        {blockedActions.length > 0 && (
          <StatusLabel variant="error">
            {tx("extra.blockedCount", { count: blockedActions.length })}
          </StatusLabel>
        )}
        {cancelledActions.length > 0 && (
          <StatusLabel variant="neutral">
            {tx("extra.cancelledCount", { count: cancelledActions.length })}
          </StatusLabel>
        )}
      </div>

      {hasClarifications && (
        <p className={styles.explanation}>
          {tx("extra.clarificationBlocksApproval")}
        </p>
      )}

      {/* Approval controls */}
      {awaitingApprovalActions.length > 0 && (
        <>
          <p className={styles.explanation}>
            {tx("extra.approvalNeverAutoRuns")}
          </p>
          <div className={styles.controlsRow}>
            <Button
              variant={readyActions.length === 0 ? "primary" : "secondary"}
              disabled={hasClarifications || isMutating}
              loading={isApproving}
              leadingIcon={<CheckCheck size={18} />}
              onClick={() => onApprove("approved", null)}
            >
              {tx("extra.approveAllPending", { count: awaitingApprovalActions.length })}
            </Button>

            {selectedAwaitingIds.length > 0 &&
              selectedAwaitingIds.length < awaitingApprovalActions.length && (
                <Button
                  variant="secondary"
                  disabled={hasClarifications || isMutating}
                  loading={isApproving}
                  onClick={() => onApprove("approved", selectedAwaitingIds)}
                >
                  {tx("extra.approveSelectedCount", { count: selectedAwaitingIds.length })}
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
                {tx("extra.rejectSelectedCount", { count: selectedAwaitingIds.length })}
              </Button>
            )}

            <Button
              variant="quiet"
              disabled={isMutating}
              onClick={() => setConfirmRejectAllOpen(true)}
            >
              {tx("extra.rejectPlan")}
            </Button>

            {onSubmitVoiceConfirm && (
              <Button
                variant="secondary"
                disabled={hasClarifications || isMutating}
                aria-expanded={voiceConfirmOpen}
                leadingIcon={<Mic size={16} />}
                onClick={() => setVoiceConfirmOpen((prev) => !prev)}
              >
                {tx("extra.voiceConfirmBtn")}
              </Button>
            )}
          </div>
        </>
      )}

      {/* Voice-guided confirmation (explicit_confirmation_context: true) */}
      {(onSubmitVoiceConfirm || Boolean(planVoiceAuthState)) &&
        !hasClarifications &&
        (voiceConfirmOpen || Boolean(planVoiceAuthState)) && (
          <div className={styles.voiceConfirmBox}>
            <div className={styles.voiceConfirmHeader}>
              <h3 className={styles.voiceConfirmTitle}>{tx("extra.voiceConfirmTitle")}</h3>
              {voiceConfirmOpen && (
                <Button
                  variant="quiet"
                  onClick={() => setVoiceConfirmOpen(false)}
                  leadingIcon={<X size={16} />}
                >
                  {t("common.close")}
                </Button>
              )}
            </div>
            <p className={styles.explanation}>{tx("extra.voiceConfirmHelp")}</p>

            {onStartVoiceConfirmMic && (
              <div className={styles.controlsRow}>
                {isVoiceConfirmRecording ? (
                  <>
                    <Button
                      variant="destructive"
                      onClick={onStopVoiceConfirmMic}
                      leadingIcon={<Square size={16} />}
                    >
                      {t("voice.stopRecording")}
                    </Button>
                    <Button
                      variant="quiet"
                      onClick={onCancelVoiceConfirmMic}
                      leadingIcon={<X size={16} />}
                    >
                      {t("common.cancel")}
                    </Button>
                  </>
                ) : (
                  <Button
                    variant="secondary"
                    disabled={!canVoiceConfirmMic || isVoiceConfirmTranscribing || isMutating}
                    onClick={onStartVoiceConfirmMic}
                    leadingIcon={<Mic size={16} />}
                  >
                    {tx("extra.voiceConfirmRecordBtn")}
                  </Button>
                )}
              </div>
            )}

            {isVoiceConfirmTranscribing && <LoadingState label={t("voice.transcribing")} />}

            {onSubmitVoiceConfirm && (
              <form
                className={styles.panel}
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!voiceConfirmTranscript.trim() || isMutating) return;
                  onSubmitVoiceConfirm(voiceConfirmTranscript.trim());
                }}
              >
                <TextField
                  label={tx("extra.voiceConfirmTranscriptLabel")}
                  value={voiceConfirmTranscript}
                  placeholder={tx("extra.voiceConfirmTranscriptPlaceholder")}
                  disabled={isMutating}
                  onChange={(e) => onVoiceConfirmTranscriptChange?.(e.target.value)}
                />
                <div className={styles.controlsRow}>
                  <Button
                    type="submit"
                    variant="primary"
                    loading={isVoiceConfirming}
                    disabled={isMutating || !voiceConfirmTranscript.trim()}
                  >
                    {tx("extra.voiceConfirmSubmitBtn")}
                  </Button>
                </div>
              </form>
            )}

            {planVoiceAuthState && (
              <Alert
                variant={
                  planVoiceAuthState.rejectedReason ||
                  planVoiceAuthState.pendingProposal?.status === "expired"
                    ? "warning"
                    : "info"
                }
                title={
                  planVoiceAuthState.rejectedReason
                    ? t("route.voiceAuthRejected")
                    : planVoiceAuthState.pendingProposal
                      ? t("voiceConfirm.proposalTitle")
                      : tx("extra.voiceConfirmTitle")
                }
              >
                <div className={styles.proposalBody}>
                  <div>
                    <strong>{t("voiceConfirm.transcriptLabel")}:</strong>{" "}
                    <span>{planVoiceAuthState.transcript}</span>
                  </div>
                  <div>
                    {planVoiceAuthState.rejectedReason ||
                      (planVoiceAuthState.pendingProposal
                        ? uiLanguage === "hi"
                          ? planVoiceAuthState.pendingProposal.summary_hi ||
                            planVoiceAuthState.pendingProposal.summary_en ||
                            planVoiceAuthState.message
                          : planVoiceAuthState.pendingProposal.summary_en ||
                            planVoiceAuthState.pendingProposal.summary_hi ||
                            planVoiceAuthState.message
                        : planVoiceAuthState.message)}
                  </div>

                  {planVoiceAuthState.pendingProposal && (
                    <div className={styles.proposalCard}>
                      <div className={styles.proposalMetaRow}>
                        <StatusLabel
                          variant={
                            planVoiceAuthState.pendingProposal.status === "expired"
                              ? "warning"
                              : "accent"
                          }
                        >
                          {planVoiceAuthState.pendingProposal.status === "expired"
                            ? t("voiceConfirm.statusExpired")
                            : t("voiceConfirm.statusPending")}
                        </StatusLabel>
                        <span className={styles.proposalMetaText}>
                          {t("voiceConfirm.boundPlanMeta", {
                            planId: planVoiceAuthState.pendingProposal.plan_id ?? plan.id,
                            version:
                              planVoiceAuthState.pendingProposal.plan_version ?? plan.current_version,
                          })}
                        </span>
                        <span className={styles.proposalMetaText}>
                          {t("voiceConfirm.expiresAt", {
                            time: formatDateTime(
                              planVoiceAuthState.pendingProposal.expires_at_utc,
                              uiLanguage,
                              plan.timezone,
                            ),
                          })}
                        </span>
                      </div>

                      <p className={styles.explanation}>
                        {planVoiceAuthState.pendingProposal.status === "expired"
                          ? t("voiceConfirm.expiredNotice")
                          : t("voiceConfirm.neverAutoExecutes")}
                      </p>

                      <div className={styles.controlsRow}>
                        {handleConfirmProposal && (
                          <Button
                            variant="primary"
                            loading={isConfirmingProposal}
                            disabled={
                              isMutating || planVoiceAuthState.pendingProposal.status === "expired"
                            }
                            onClick={handleConfirmProposal}
                          >
                            {t("voiceConfirm.confirmProposalBtn")}
                          </Button>
                        )}
                        {handleRenewProposal && (
                          <Button
                            variant="secondary"
                            loading={isRenewingProposal}
                            disabled={isMutating}
                            onClick={handleRenewProposal}
                          >
                            {t("voiceConfirm.renewProposalBtn")}
                          </Button>
                        )}
                        {handleCancelProposal && (
                          <Button
                            variant="quiet"
                            loading={isCancellingProposal}
                            disabled={isMutating}
                            onClick={handleCancelProposal}
                          >
                            {t("voiceConfirm.cancelProposalBtn")}
                          </Button>
                        )}
                      </div>
                    </div>
                  )}

                  {planVoiceAuthState.payload?.needs_disambiguation &&
                    planVoiceAuthState.payload.candidates.length > 0 && (
                      <div>
                        <p className={styles.explanation}>{tx("extra.voiceConfirmDisambiguate")}</p>
                        <div className={styles.candidatesRow}>
                          {planVoiceAuthState.payload.candidates.map((cand) => (
                            <Button
                              key={cand.action_id}
                              variant="secondary"
                              disabled={isMutating}
                              onClick={() =>
                                onApprove(
                                  planVoiceAuthState.payload?.decision === "reject_action"
                                    ? "rejected"
                                    : "approved",
                                  [cand.action_id],
                                )
                              }
                            >
                              {cand.title}
                            </Button>
                          ))}
                        </div>
                      </div>
                    )}
                </div>
              </Alert>
            )}
          </div>
        )}

      {/* Separate Execution controls */}
      {readyActions.length > 0 && (
        <>
          {awaitingApprovalActions.length > 0 && <hr className={styles.divider} />}

          <div>
            <p className={styles.explanation}>
              <strong>{tx("extra.readyToRunPrefix")}</strong>{" "}
              {tx("extra.readyToRunSummary", {
                count: actionsToRunPreview.length,
                plural: actionsToRunPreview.length === 1 ? "" : "s",
              })}
            </p>
            <ul className={styles.runList}>
              {actionsToRunPreview.map((act) => (
                <li key={act.id}>{act.human_title}</li>
              ))}
            </ul>
          </div>

          {isExecuting && <LoadingState label={tx("extra.runningApproved")} />}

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
                ? tx("extra.runSelectedApproved", { count: selectedReadyIds.length })
                : tx("extra.runApprovedActions", { count: readyActions.length })}
            </Button>

            {awaitingApprovalActions.length === 0 && (
              <>
                <Button
                  variant="quiet"
                  disabled={isMutating}
                  onClick={() => setConfirmRejectAllOpen(true)}
                >
                  {tx("extra.cancelApprovedActions")}
                </Button>
                {onSubmitVoiceConfirm && (
                  <Button
                    variant="secondary"
                    disabled={isMutating}
                    aria-expanded={voiceConfirmOpen}
                    leadingIcon={<Mic size={16} />}
                    onClick={() => setVoiceConfirmOpen((prev) => !prev)}
                  >
                    {tx("extra.voiceConfirmBtn")}
                  </Button>
                )}
              </>
            )}
          </div>
        </>
      )}

      <Dialog
        open={confirmRejectAllOpen}
        onClose={() => setConfirmRejectAllOpen(false)}
        dismissible={!isMutating}
        title={tx("extra.rejectDialogTitle")}
        footer={
          <>
            <Button variant="secondary" onClick={() => setConfirmRejectAllOpen(false)}>
              {tx("extra.keepPlan")}
            </Button>
            <Button
              variant="destructive"
              loading={isRejecting}
              onClick={() => {
                setConfirmRejectAllOpen(false);
                onApprove("rejected", null);
              }}
            >
              {tx("extra.rejectPendingActions")}
            </Button>
          </>
        }
      >
        <Alert variant="warning">
          {tx("extra.rejectDialogWarn")}
        </Alert>
      </Dialog>
    </Card>
  );
}
