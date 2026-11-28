import { useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, Volume2, VolumeX, X } from "lucide-react";
import { Alert, Button, Dialog, StatusLabel } from "../../components/ui";
import type { PlanWorkflowController } from "../../hooks/usePlanWorkflow";
import type { ActionItem, Plan } from "../../types/autocore";
import { ActionCard, pickLocalizedExplanation } from "./ActionCard";
import { ActionEditDialog } from "./ActionEditDialog";
import { ApprovalPanel } from "./ApprovalPanel";
import { ClarificationPanel } from "./ClarificationPanel";
import { ExecutionResults } from "./ExecutionResults";
import { useHomeText } from "./homeLabels";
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
  onReplaySummary: () => void;
  onStartNewCommand: () => void;
  canVoiceConfirmMic?: boolean;
  isVoiceConfirmRecording?: boolean;
  isVoiceConfirmTranscribing?: boolean;
  voiceConfirmTranscript?: string;
  onVoiceConfirmTranscriptChange?: (text: string) => void;
  onStartVoiceConfirmMic?: () => void;
  onStopVoiceConfirmMic?: () => void;
  onCancelVoiceConfirmMic?: () => void;
  onSubmitVoiceConfirm?: (text: string) => void;
  onGuidedBackToComposer?: () => void;
}

export function buildPlanSpokenText(
  plan: Plan,
  fallbackFeedback: string | undefined,
  uiLanguage: "en" | "hi",
): string {
  if (plan.pending_clarifications.length > 0) {
    const first = plan.pending_clarifications[0];
    if (first.options.length > 0) {
      const opts = first.options.map((o) => o.label).join(", ");
      return uiLanguage === "hi"
        ? `${first.question} विकल्प: ${opts}`
        : `${first.question} Options: ${opts}.`;
    }
    return first.question;
  }
  return fallbackFeedback || plan.spoken_summary;
}

function deriveAutoGuidedStep(plan: Plan, understoodConfirmedKey: string | null): 2 | 3 | 4 | 5 | 6 | 7 {
  const planKey = `${plan.id}:${plan.current_version}`;
  const hasResults = plan.actions.some(
    (a) =>
      a.status === "completed" ||
      a.status === "awaiting_user_action" ||
      a.status === "failed" ||
      a.status === "unknown_outcome" ||
      a.status === "blocked" ||
      a.status === "cancelled",
  );
  const hasPendingApproval = plan.actions.some((a) => a.status === "awaiting_approval");
  const hasReady = plan.actions.some((a) => a.status === "ready" || a.status === "approved");

  if (
    hasResults &&
    !hasPendingApproval &&
    !hasReady &&
    plan.pending_clarifications.length === 0
  ) {
    return 7;
  }
  if (understoodConfirmedKey !== planKey) {
    return 2;
  }
  if (plan.pending_clarifications.length > 0 || plan.status === "needs_clarification") {
    return 3;
  }
  if (hasReady && !hasPendingApproval) {
    return 6;
  }
  if (hasPendingApproval) {
    return 5;
  }
  return 4;
}

export function ActionPlan({
  workflow,
  isSpeaking,
  speechSupported,
  speechNotice,
  onSpeakSummary,
  onStopSpeaking,
  onReplaySummary,
  onStartNewCommand,
  canVoiceConfirmMic,
  isVoiceConfirmRecording,
  isVoiceConfirmTranscribing,
  voiceConfirmTranscript,
  onVoiceConfirmTranscriptChange,
  onStartVoiceConfirmMic,
  onStopVoiceConfirmMic,
  onCancelVoiceConfirmMic,
  onSubmitVoiceConfirm,
  onGuidedBackToComposer,
}: ActionPlanProps) {
  const { t, tx, uiLanguage, assistedMode } = useHomeText();
  const [editingAction, setEditingAction] = useState<ActionItem | null>(null);
  const [removingAction, setRemovingAction] = useState<ActionItem | null>(null);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);
  const [understoodConfirmedKey, setUnderstoodConfirmedKey] = useState<string | null>(null);
  const [guidedStepOverride, setGuidedStepOverride] = useState<2 | 3 | 4 | 5 | 6 | 7 | null>(null);

  const { activePlan, lastInterpretResponse, staleConflictNotice } = workflow;

  // Close open action dialogs automatically on 409 stale plan refresh so updated plan is visible
  useEffect(() => {
    if (staleConflictNotice) {
      setEditingAction(null);
      setRemovingAction(null);
      setConfirmResetOpen(false);
    }
  }, [staleConflictNotice]);

  useEffect(() => {
    setGuidedStepOverride(null);
  }, [activePlan?.id, activePlan?.current_version, activePlan?.status]);

  if (!activePlan && !lastInterpretResponse) {
    return (
      <section className={styles.container} aria-label={tx("extra.actionPlanPreviewAria")}>
        <p>{tx("extra.emptyPlanHint")}</p>
      </section>
    );
  }

  if (!activePlan && lastInterpretResponse) {
    return (
      <section className={styles.container} aria-label={tx("extra.commandOutcomeAria")}>
        <Alert
          variant={lastInterpretResponse.outcome === "unsupported" ? "warning" : "info"}
          title={
            lastInterpretResponse.outcome === "unsupported"
              ? t("home.unsupportedTitle")
              : tx("extra.planCancelledTitle")
          }
          actions={
            <Button variant="secondary" onClick={onStartNewCommand}>
              {t("plan.startAnotherCommand")}
            </Button>
          }
        >
          {lastInterpretResponse.message}
        </Alert>
      </section>
    );
  }

  if (!activePlan) return null;

  const planKey = `${activePlan.id}:${activePlan.current_version}`;
  const sortedActions = [...activePlan.actions].sort(
    (a, b) => a.execution_order - b.execution_order,
  );
  const titleById = new Map(sortedActions.map((a) => [a.id, a.human_title]));
  const changeByActionId = new Map(
    (workflow.diffSummary?.actionChanges ?? []).map((c) => [c.actionId, c]),
  );
  const spokenText = buildPlanSpokenText(
    activePlan,
    lastInterpretResponse?.spoken_feedback,
    uiLanguage,
  );

  const dependentActionsOfRemoving = removingAction
    ? sortedActions.filter(
        (a) =>
          a.id !== removingAction.id &&
          a.status !== "cancelled" &&
          (a.depends_on.includes(removingAction.id) ||
            a.data_dependencies.includes(removingAction.id)),
      )
    : [];

  const hasPendingActions = sortedActions.some(
    (a) =>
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

  const planConflicts = Array.isArray(activePlan.conflicts) ? activePlan.conflicts : [];
  const planExplanation = pickLocalizedExplanation(activePlan.explanation, uiLanguage);

  const renderDialogs = () => (
    <>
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
        title={tx("extra.removeDialogTitle")}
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
              {tx("extra.keepAction")}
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
              {tx("extra.removeActionBtn")}
            </Button>
          </div>
        }
      >
        {removingAction && (
          <>
            {workflow.error && (
              <Alert variant="error" title={tx("extra.couldNotRemoveAction")}>
                <div>{workflow.error.message}</div>
                {workflow.error.recoveryHint && <div>{workflow.error.recoveryHint}</div>}
              </Alert>
            )}
            <p>
              {tx("extra.removeActionQuestion", { title: removingAction.human_title })}
            </p>
            {dependentActionsOfRemoving.length > 0 && (
              <Alert variant="warning">
                {tx("extra.linkedActionsWarn", {
                  names: dependentActionsOfRemoving.map((a) => a.human_title).join(", "),
                })}
              </Alert>
            )}
          </>
        )}
      </Dialog>

      <Dialog
        open={confirmResetOpen}
        onClose={() => setConfirmResetOpen(false)}
        title={tx("extra.startNewCommandQuestion")}
        returnFocusTo={() => document.getElementById("plan-review-heading")}
        footer={
          <div className={styles.removeDialogActions}>
            <Button variant="secondary" onClick={() => setConfirmResetOpen(false)}>
              {tx("extra.keepCurrentPlan")}
            </Button>
            <Button
              variant="destructive"
              onClick={() => {
                setConfirmResetOpen(false);
                onStartNewCommand();
              }}
            >
              {tx("extra.discardAndStartNew")}
            </Button>
          </div>
        }
      >
        <p>{tx("extra.discardConfirmBody")}</p>
      </Dialog>
    </>
  );

  // Guided (Assisted) Mode 7-step flow
  if (assistedMode) {
    const autoStep = deriveAutoGuidedStep(activePlan, understoodConfirmedKey);
    const currentStep = guidedStepOverride ?? autoStep;

    const guidedSteps = [
      { num: 1, label: tx("extra.guidedStep1") },
      { num: 2, label: tx("extra.guidedStep2") },
      { num: 3, label: tx("extra.guidedStep3") },
      { num: 4, label: tx("extra.guidedStep4") },
      { num: 5, label: tx("extra.guidedStep5") },
      { num: 6, label: tx("extra.guidedStep6") },
      { num: 7, label: tx("extra.guidedStep7") },
    ];

    const stepHints: Record<number, string> = {
      2: tx("extra.guidedStep2Hint"),
      3: tx("extra.guidedStep3Hint"),
      4: tx("extra.guidedStep4Hint"),
      5: tx("extra.guidedStep5Hint"),
      6: tx("extra.guidedStep6Hint"),
      7: tx("extra.guidedStep7Hint"),
    };

    const currentGuidanceSpeech = `${guidedSteps[currentStep - 1]?.label ?? ""}. ${stepHints[currentStep] ?? ""} ${spokenText}`;

    const handleGuidedBack = () => {
      if (currentStep === 2) {
        onGuidedBackToComposer?.();
        return;
      }
      if (currentStep === 3 || currentStep === 4) {
        setGuidedStepOverride(2);
        return;
      }
      if (currentStep === 5) {
        setGuidedStepOverride(4);
        return;
      }
      if (currentStep === 6) {
        setGuidedStepOverride(5);
        return;
      }
      if (currentStep === 7) {
        onStartNewCommand();
      }
    };

    return (
      <section className={styles.container} aria-labelledby="plan-review-heading">
        <div className={styles.guidedCard}>
          <div className={styles.guidedHeader}>
            <div>
              <StatusLabel variant="accent">
                {tx("extra.guidedBannerTitle")} · {tx("extra.guidedStepOf", { step: currentStep })}
              </StatusLabel>
              <h2 id="plan-review-heading" className={styles.guidedTitle}>
                {guidedSteps[currentStep - 1]?.label}
              </h2>
            </div>

            <div className={styles.guidedNavRow}>
              {isSpeaking ? (
                <Button
                  variant="secondary"
                  onClick={onStopSpeaking}
                  leadingIcon={<VolumeX size={18} />}
                >
                  {t("speech.stopSpeaking")}
                </Button>
              ) : (
                <Button
                  variant="secondary"
                  disabled={!speechSupported}
                  onClick={() => onSpeakSummary(currentGuidanceSpeech)}
                  leadingIcon={<Volume2 size={18} />}
                >
                  {tx("extra.guidedRepeatSpeech")}
                </Button>
              )}
              {currentStep < 7 && (
                <Button
                  variant="quiet"
                  onClick={handleRequestNewCommand}
                  leadingIcon={<X size={18} />}
                >
                  {tx("extra.guidedCancel")}
                </Button>
              )}
            </div>
          </div>

          <ol className={styles.guidedSteps} aria-label={tx("extra.workflowStagesAria")}>
            {guidedSteps.map((st) => (
              <li
                key={st.num}
                aria-current={st.num === currentStep ? "step" : undefined}
                className={[
                  styles.guidedStepChip,
                  st.num === currentStep
                    ? styles.guidedStepCurrent
                    : st.num < currentStep
                      ? styles.guidedStepDone
                      : "",
                ]
                  .filter(Boolean)
                  .join(" ")}
              >
                {st.label}
              </li>
            ))}
          </ol>

          <p>{stepHints[currentStep]}</p>

          {speechNotice && (
            <p role="status" aria-live="polite">
              {speechNotice}
            </p>
          )}

          {workflow.staleConflictNotice && (
            <Alert variant="warning" title={tx("extra.planUpdatedTitle")}>
              {workflow.staleConflictNotice}
            </Alert>
          )}

          {workflow.error && workflow.lastErrorOrigin !== "interpret" && (
            <Alert
              variant="warning"
              title={tx("extra.couldNotComplete")}
              actions={
                <Button variant="quiet" onClick={workflow.dismissNotices}>
                  {t("common.dismiss")}
                </Button>
              }
            >
              {workflow.error.message}
            </Alert>
          )}

          {planConflicts.length > 0 && (
            <Alert variant="warning" title={t("plan.conflictTitle")}>
              {planConflicts.map((c) => (
                <div key={c.action_id}>{c.conflict_warning}</div>
              ))}
            </Alert>
          )}

          {currentStep === 2 && (
            <div className={styles.guidedSummaryBox}>
              <strong>{tx("extra.guidedPlainSummary")}:</strong>{" "}
              {planExplanation?.understood || activePlan.summary}
            </div>
          )}

          {currentStep === 3 && (
            <ClarificationPanel
              clarifications={activePlan.pending_clarifications}
              isMutating={workflow.isMutating}
              mutatingClarificationId={
                workflow.pendingMutation === "clarifying" ? workflow.mutationTargetId : null
              }
              onResolve={(clrId, opts) => {
                setUnderstoodConfirmedKey(planKey);
                void workflow.resolveClarification(clrId, opts);
              }}
            />
          )}

          {currentStep === 4 && (
            <ol className={styles.actionList} aria-label={tx("extra.plannedActionsAria")}>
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
          )}

          {(currentStep === 5 || currentStep === 6) && (
            <ApprovalPanel
              plan={activePlan}
              selectedActionIds={workflow.selectedActionIds}
              pendingMutation={workflow.pendingMutation}
              voiceAuthState={workflow.voiceAuthState}
              canVoiceConfirmMic={canVoiceConfirmMic}
              isVoiceConfirmRecording={isVoiceConfirmRecording}
              isVoiceConfirmTranscribing={isVoiceConfirmTranscribing}
              voiceConfirmTranscript={voiceConfirmTranscript}
              onVoiceConfirmTranscriptChange={onVoiceConfirmTranscriptChange}
              onStartVoiceConfirmMic={onStartVoiceConfirmMic}
              onStopVoiceConfirmMic={onStopVoiceConfirmMic}
              onCancelVoiceConfirmMic={onCancelVoiceConfirmMic}
              onSubmitVoiceConfirm={onSubmitVoiceConfirm}
              onApprove={(decision, ids) => void workflow.approveActions(decision, ids)}
              onExecute={(ids) => void workflow.executeApprovedActions(ids)}
            />
          )}

          {currentStep === 7 && (
            <>
              <ExecutionResults
                plan={activePlan}
                isMutating={workflow.isMutating}
                mutatingActionId={
                  workflow.pendingMutation === "retrying" || workflow.pendingMutation === "undoing"
                    ? workflow.mutationTargetId
                    : null
                }
                revertedActionIds={workflow.revertedActionIds}
                undoResultNotice={workflow.undoResultNotice}
                onRetryAction={(id) => void workflow.retryFailedAction(id)}
                onUndoAction={(params) => workflow.performUndo(params)}
              />
              <div className={styles.guidedNavRow}>
                <Button variant="primary" onClick={onStartNewCommand}>
                  {t("plan.startAnotherCommand")}
                </Button>
              </div>
            </>
          )}

          <div className={styles.guidedNavRow}>
            {currentStep < 7 && (
              <Button
                variant="secondary"
                onClick={handleGuidedBack}
                leadingIcon={<ArrowLeft size={16} />}
              >
                {tx("extra.guidedBack")}
              </Button>
            )}
            {currentStep === 2 && (
              <Button
                variant="primary"
                trailingIcon={<ArrowRight size={16} />}
                onClick={() => {
                  setUnderstoodConfirmedKey(planKey);
                  if (activePlan.pending_clarifications.length > 0) {
                    setGuidedStepOverride(3);
                  } else {
                    setGuidedStepOverride(4);
                  }
                }}
              >
                {tx("extra.guidedContinue")}
              </Button>
            )}
            {currentStep === 4 && (
              <Button
                variant="primary"
                trailingIcon={<ArrowRight size={16} />}
                onClick={() => setGuidedStepOverride(5)}
              >
                {tx("extra.guidedContinue")}
              </Button>
            )}
          </div>
        </div>
        {renderDialogs()}
      </section>
    );
  }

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
        onReplaySummary={onReplaySummary}
        onRefreshPlan={() => void workflow.refreshActivePlan()}
        onStartNewCommand={handleRequestNewCommand}
        onDismissNotices={workflow.dismissNotices}
      />

      {planConflicts.length > 0 && (
        <Alert variant="warning" title={t("plan.conflictTitle")}>
          {planConflicts.map((c) => (
            <div key={c.action_id}>{c.conflict_warning}</div>
          ))}
        </Alert>
      )}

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
            workflow.pendingMutation === "retrying" || workflow.pendingMutation === "undoing"
              ? workflow.mutationTargetId
              : null
          }
          revertedActionIds={workflow.revertedActionIds}
          undoResultNotice={workflow.undoResultNotice}
          onRetryAction={(id) => void workflow.retryFailedAction(id)}
          onUndoAction={(params) => workflow.performUndo(params)}
        />
      )}

      <ol className={styles.actionList} aria-label={tx("extra.plannedActionsAria")}>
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
        voiceAuthState={workflow.voiceAuthState}
        canVoiceConfirmMic={canVoiceConfirmMic}
        isVoiceConfirmRecording={isVoiceConfirmRecording}
        isVoiceConfirmTranscribing={isVoiceConfirmTranscribing}
        voiceConfirmTranscript={voiceConfirmTranscript}
        onVoiceConfirmTranscriptChange={onVoiceConfirmTranscriptChange}
        onStartVoiceConfirmMic={onStartVoiceConfirmMic}
        onStopVoiceConfirmMic={onStopVoiceConfirmMic}
        onCancelVoiceConfirmMic={onCancelVoiceConfirmMic}
        onSubmitVoiceConfirm={onSubmitVoiceConfirm}
        onApprove={(decision, ids) => void workflow.approveActions(decision, ids)}
        onExecute={(ids) => void workflow.executeApprovedActions(ids)}
      />

      {!hasExecutionResults && (
        <ExecutionResults
          plan={activePlan}
          isMutating={workflow.isMutating}
          mutatingActionId={
            workflow.pendingMutation === "retrying" || workflow.pendingMutation === "undoing"
              ? workflow.mutationTargetId
              : null
          }
          revertedActionIds={workflow.revertedActionIds}
          undoResultNotice={workflow.undoResultNotice}
          onRetryAction={(id) => void workflow.retryFailedAction(id)}
          onUndoAction={(params) => workflow.performUndo(params)}
        />
      )}

      {renderDialogs()}
    </section>
  );
}
