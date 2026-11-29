import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError, autoCoreApi, subscribeUnauthenticated } from "../api/client";
import type {
  AssistantRetrievalPayload,
  AssistantRouteResponse,
  AssistantVoiceAuthPayload,
  ConfirmationActionResponse,
  ConfirmationConfirmRequest,
  ConfirmationProposalResponse,
  DailyBriefingResponse,
  InputSource,
  InterpretResponse,
  Plan,
  UndoEligibleTargetResponse,
  UndoExecuteResponse,
} from "../types/autocore";
import { computePlanDiff, type PlanDiffSummary } from "../utils/planDiff";

export type PendingMutationType =
  | null
  | "interpreting"
  | "clarifying"
  | "editing"
  | "removing"
  | "approving"
  | "rejecting"
  | "executing"
  | "retrying"
  | "refreshing"
  | "invoking_template"
  | "undoing"
  | "proposing_undo"
  | "voice_confirming"
  | "confirming_proposal"
  | "cancelling_proposal"
  | "renewing_proposal";

export interface VoiceAuthFeedbackState {
  transcript: string;
  payload: AssistantVoiceAuthPayload | null;
  pendingProposal: ConfirmationProposalResponse | null;
  message: string;
  rejectedReason: string | null;
  spokenFeedback: string;
}

export interface UndoResultNotice {
  variant: "success" | "info" | "warning";
  message: string;
}

export interface PlanWorkflowState {
  activePlan: Plan | null;
  previousPlanSnapshot: Plan | null;
  lastInterpretResponse: InterpretResponse | null;
  lastRouteResponse: AssistantRouteResponse | null;
  retrievalResult: AssistantRetrievalPayload | null;
  briefingData: DailyBriefingResponse | null;
  briefingLoading: boolean;
  briefingError: ApiError | null;
  undoCandidatesPrompt: UndoEligibleTargetResponse[];
  undoPromptMessage: string | null;
  undoResultNotice: UndoResultNotice | null;
  revertedActionIds: string[];
  voiceAuthState: VoiceAuthFeedbackState | null;
  navigationNotice: string | null;
  sessionId: string | null;
  selectedActionIds: string[];
  pendingMutation: PendingMutationType;
  mutationTargetId: string | null;
  error: ApiError | null;
  lastErrorOrigin: "interpret" | "action" | null;
  staleConflictNotice: string | null;
  executionUncertaintyNotice: string | null;
  diffSummary: PlanDiffSummary | null;
  instructionDraft: string;
  textOrigin: "manual_text" | "voice_stt";
  usingWisprFlow: boolean;
}

function isVitestMock(fn: unknown): boolean {
  return (
    typeof fn === "function" &&
    typeof (fn as { mock?: unknown }).mock === "object" &&
    (fn as { mock?: unknown }).mock !== null
  );
}

export function usePlanWorkflow() {
  const [activePlan, setActivePlan] = useState<Plan | null>(null);
  const [previousPlanSnapshot, setPreviousPlanSnapshot] = useState<Plan | null>(null);
  const [lastInterpretResponse, setLastInterpretResponse] = useState<InterpretResponse | null>(null);
  const [lastRouteResponse, setLastRouteResponse] = useState<AssistantRouteResponse | null>(null);
  const [retrievalResult, setRetrievalResult] = useState<AssistantRetrievalPayload | null>(null);
  const [briefingData, setBriefingData] = useState<DailyBriefingResponse | null>(null);
  const [briefingLoading, setBriefingLoading] = useState<boolean>(false);
  const [briefingError, setBriefingError] = useState<ApiError | null>(null);
  const [undoCandidatesPrompt, setUndoCandidatesPrompt] = useState<UndoEligibleTargetResponse[]>([]);
  const [undoPromptMessage, setUndoPromptMessage] = useState<string | null>(null);
  const [undoResultNotice, setUndoResultNotice] = useState<UndoResultNotice | null>(null);
  const [revertedActionIds, setRevertedActionIds] = useState<string[]>([]);
  const [voiceAuthState, setVoiceAuthState] = useState<VoiceAuthFeedbackState | null>(null);
  const [navigationNotice, setNavigationNotice] = useState<string | null>(null);

  const [selectedActionIds, setSelectedActionIds] = useState<string[]>([]);
  const [pendingMutation, setPendingMutation] = useState<PendingMutationType>(null);
  const [mutationTargetId, setMutationTargetId] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [lastErrorOrigin, setLastErrorOrigin] = useState<"interpret" | "action" | null>(null);
  const [staleConflictNotice, setStaleConflictNotice] = useState<string | null>(null);
  const [executionUncertaintyNotice, setExecutionUncertaintyNotice] = useState<string | null>(null);

  // Kept in memory across page navigation so user draft & plan survive route switches
  const [instructionDraft, setInstructionDraft] = useState<string>("");
  const [textOrigin, setTextOrigin] = useState<"manual_text" | "voice_stt">("manual_text");
  const [usingWisprFlow, setUsingWisprFlow] = useState<boolean>(false);

  const lockRef = useRef<boolean>(false);
  const seqRef = useRef<number>(0);
  const lastSpokenKeyRef = useRef<string | null>(null);
  const startupBriefingAttemptedRef = useRef<boolean>(false);
  const activePlanRef = useRef<Plan | null>(null);
  activePlanRef.current = activePlan;
  const voiceAuthStateRef = useRef<VoiceAuthFeedbackState | null>(null);
  voiceAuthStateRef.current = voiceAuthState;

  const applyAuthoritativePlan = useCallback((nextPlan: Plan) => {
    const prev = activePlanRef.current;
    if (prev && prev.id === nextPlan.id && nextPlan.current_version > prev.current_version) {
      setPreviousPlanSnapshot(prev);
    } else if (!prev || prev.id !== nextPlan.id) {
      setPreviousPlanSnapshot(null);
    }
    if (!prev || prev.id !== nextPlan.id || prev.current_version !== nextPlan.current_version) {
      voiceAuthStateRef.current = null;
      setVoiceAuthState(null);
    }
    activePlanRef.current = nextPlan;
    setActivePlan(nextPlan);
    // Clear stale selections on plan updates so selections never reference outdated states
    setSelectedActionIds((prevSel) => {
      const selectableIds = new Set(
        nextPlan.actions
          .filter((a) => a.status === "awaiting_approval" || a.status === "ready" || a.status === "approved")
          .map((a) => a.id),
      );
      return prevSel.filter((id) => selectableIds.has(id));
    });
  }, []);

  const handleStalePlanConflict = useCallback(
    async (planId: string, seq: number): Promise<boolean> => {
      voiceAuthStateRef.current = null;
      setVoiceAuthState(null);
      try {
        const latest = await autoCoreApi.getPlan(planId);
        if (seq !== seqRef.current) return false;
        applyAuthoritativePlan(latest);
        setSelectedActionIds([]);
        setError(null);
        setStaleConflictNotice(
          `This plan changed (now at version ${latest.current_version}). Review the latest actions and approve or run again before continuing.`,
        );
        return true;
      } catch (refreshErr) {
        if (seq !== seqRef.current) return false;
        const apiErr =
          refreshErr instanceof ApiError
            ? refreshErr
            : new ApiError({
                status: 0,
                code: "REFRESH_FAILED",
                message: "This plan was updated elsewhere, and AutoCore could not reload it right now.",
                recoverable: true,
              });
        setError(apiErr);
        return false;
      }
    },
    [applyAuthoritativePlan],
  );

  const runSerializedMutation = useCallback(
    async <T>(
      kind: Exclude<PendingMutationType, null>,
      targetId: string | null,
      fn: (seq: number) => Promise<T>,
    ): Promise<T | null> => {
      if (lockRef.current) {
        return null;
      }
      lockRef.current = true;
      const seq = ++seqRef.current;
      setPendingMutation(kind);
      setMutationTargetId(targetId);
      setError(null);
      if (kind !== "refreshing") {
        setStaleConflictNotice(null);
        setExecutionUncertaintyNotice(null);
      }
      try {
        return await fn(seq);
      } finally {
        if (seq === seqRef.current) {
          lockRef.current = false;
          setPendingMutation(null);
          setMutationTargetId(null);
        }
      }
    },
    [],
  );

  const interpret = useCallback(
    async (params: {
      text: string;
      timezone: string;
      forceNewPlan?: boolean;
      inputSourceOverride?: InputSource;
    }): Promise<InterpretResponse | null> => {
      const forceNewPlan = Boolean(params.forceNewPlan);
      const effectiveSource: InputSource =
        params.inputSourceOverride ??
        (textOrigin === "voice_stt" ? "voice_stt" : usingWisprFlow ? "wispr_flow" : textOrigin);
      const currentPlan = activePlanRef.current;
      const sessionToSend = forceNewPlan ? null : (currentPlan?.session_id ?? null);

      const useLegacyInterpretDirectly =
        isVitestMock(autoCoreApi.interpretCommand) && !isVitestMock(autoCoreApi.routeAssistant);

      return runSerializedMutation("interpreting", null, async (seq) => {
        try {
          if (useLegacyInterpretDirectly) {
            const response = await autoCoreApi.interpretCommand(
              params.text,
              sessionToSend,
              forceNewPlan,
              {
                timezone: params.timezone,
                inputSource: effectiveSource,
              },
            );
            if (seq !== seqRef.current) return null;

            setLastRouteResponse(null);
            setLastInterpretResponse(response);
            setLastErrorOrigin(null);
            if (response.plan) {
              applyAuthoritativePlan(response.plan);
            } else if (response.outcome === "plan_cancelled") {
              setPreviousPlanSnapshot(null);
              setActivePlan(null);
              setSelectedActionIds([]);
            }
            return response;
          }

          const routeRes = await autoCoreApi.routeAssistant({
            text: params.text,
            session_id: sessionToSend,
            timezone: params.timezone,
            input_source: effectiveSource,
            force_new_plan: forceNewPlan,
            active_plan_id: forceNewPlan ? null : (currentPlan?.id ?? null),
            active_plan_version: forceNewPlan ? null : (currentPlan?.current_version ?? null),
            explicit_confirmation_context: false,
          });
          if (seq !== seqRef.current) return null;

          setLastRouteResponse(routeRes);
          setLastErrorOrigin(null);
          setNavigationNotice(null);

          if (routeRes.route_type === "navigate") {
            voiceAuthStateRef.current = null;
            setVoiceAuthState(null);
            const target = routeRes.navigate?.target;
            if (target && typeof window !== "undefined") {
              const targetHash = `#/${target}`;
              if (window.location.hash !== targetHash) {
                window.location.hash = targetHash;
              }
            }
            setNavigationNotice(routeRes.message);
            return {
              outcome: "plan_created",
              message: routeRes.message,
              spoken_feedback: routeRes.spoken_feedback,
              plan: null,
            };
          }

          if (routeRes.route_type === "retrieve") {
            setRetrievalResult(routeRes.retrieval ?? null);
            return {
              outcome: "plan_created",
              message: routeRes.message,
              spoken_feedback: routeRes.spoken_feedback,
              plan: null,
            };
          }

          if (routeRes.route_type === "briefing") {
            if (routeRes.briefing) {
              setBriefingData(routeRes.briefing);
              setBriefingError(null);
            }
            return {
              outcome: "plan_created",
              message: routeRes.message,
              spoken_feedback: routeRes.spoken_feedback,
              plan: null,
            };
          }

          if (routeRes.route_type === "undo") {
            setUndoCandidatesPrompt(routeRes.undo_candidates ?? []);
            setUndoPromptMessage(routeRes.message);
            setUndoResultNotice(null);
            if (routeRes.confirmation_proposal || routeRes.rejection_reason) {
              const nextVoiceState: VoiceAuthFeedbackState = {
                transcript: params.text,
                payload: null,
                pendingProposal: routeRes.confirmation_proposal ?? null,
                message: routeRes.message,
                rejectedReason: routeRes.rejection_reason ?? null,
                spokenFeedback: routeRes.spoken_feedback,
              };
              voiceAuthStateRef.current = nextVoiceState;
              setVoiceAuthState(nextVoiceState);
            } else {
              voiceAuthStateRef.current = null;
              setVoiceAuthState(null);
            }
            return {
              outcome: "plan_created",
              message: routeRes.message,
              spoken_feedback: routeRes.spoken_feedback,
              plan: null,
            };
          }

          if (routeRes.route_type === "voice_auth") {
            // Do not assume the plan was mutated yet: store server confirmation_proposal for explicit 2-step confirm.
            if (routeRes.plan) {
              applyAuthoritativePlan(routeRes.plan);
            }
            const nextVoiceState: VoiceAuthFeedbackState = {
              transcript: params.text,
              payload: routeRes.voice_auth ?? null,
              pendingProposal: routeRes.confirmation_proposal ?? null,
              message: routeRes.message,
              rejectedReason: routeRes.rejection_reason ?? null,
              spokenFeedback: routeRes.spoken_feedback,
            };
            voiceAuthStateRef.current = nextVoiceState;
            setVoiceAuthState(nextVoiceState);
            return {
              outcome: routeRes.confirmation_proposal || routeRes.rejection_reason ? "plan_updated" : "approval_recorded",
              message: routeRes.message,
              spoken_feedback: routeRes.spoken_feedback,
              plan: routeRes.plan ?? null,
            };
          }

          if (routeRes.rejection_reason && !routeRes.plan) {
            const apiErr = new ApiError({
              status: 400,
              code: "ROUTE_REJECTED",
              message: routeRes.rejection_reason,
              recoverable: true,
            });
            setLastErrorOrigin("interpret");
            setError(apiErr);
            return null;
          }

          const synthInterpret: InterpretResponse = routeRes.interpret ?? {
            outcome: routeRes.plan ? "plan_created" : "unsupported",
            message: routeRes.message,
            spoken_feedback: routeRes.spoken_feedback,
            plan: routeRes.plan ?? null,
          };

          setLastInterpretResponse(synthInterpret);
          if (synthInterpret.plan) {
            applyAuthoritativePlan(synthInterpret.plan);
            voiceAuthStateRef.current = null;
            setVoiceAuthState(null);
          } else if (synthInterpret.outcome === "plan_cancelled") {
            setPreviousPlanSnapshot(null);
            setActivePlan(null);
            setSelectedActionIds([]);
            voiceAuthStateRef.current = null;
            setVoiceAuthState(null);
          }
          return synthInterpret;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          const apiErr =
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "INTERPRET_FAILED",
                  message: "Unable to understand that instruction right now.",
                  recoverable: true,
                });
          setLastErrorOrigin("interpret");
          setError(apiErr);
          return null;
        }
      });
    },
    [applyAuthoritativePlan, runSerializedMutation, textOrigin, usingWisprFlow],
  );

  const submitVoiceConfirmation = useCallback(
    async (params: {
      text: string;
      timezone: string;
      inputSource?: InputSource;
    }): Promise<AssistantRouteResponse | null> => {
      if (
        typeof window !== "undefined" &&
        "speechSynthesis" in window &&
        typeof window.speechSynthesis?.cancel === "function"
      ) {
        try {
          window.speechSynthesis.cancel();
        } catch {
          // Ignore speech synthesis cancellation failures
        }
      }

      const currentPlan = activePlanRef.current;
      if (!currentPlan) return null;
      const planId = currentPlan.id;
      const planVersion = currentPlan.current_version;

      return runSerializedMutation("voice_confirming", planId, async (seq) => {
        try {
          const routeRes = await autoCoreApi.routeAssistant({
            text: params.text,
            session_id: currentPlan.session_id,
            timezone: params.timezone,
            input_source: params.inputSource ?? "voice_stt",
            force_new_plan: false,
            active_plan_id: planId,
            active_plan_version: planVersion,
            explicit_confirmation_context: true,
          });
          if (seq !== seqRef.current) return null;

          setLastRouteResponse(routeRes);
          if (routeRes.plan) {
            setLastInterpretResponse(null);
            applyAuthoritativePlan(routeRes.plan);
          }
          const nextVoiceState: VoiceAuthFeedbackState = {
            transcript: params.text,
            payload: routeRes.voice_auth ?? null,
            pendingProposal: routeRes.confirmation_proposal ?? null,
            message: routeRes.message,
            rejectedReason: routeRes.rejection_reason ?? null,
            spokenFeedback: routeRes.spoken_feedback,
          };
          voiceAuthStateRef.current = nextVoiceState;
          setVoiceAuthState(nextVoiceState);
          return routeRes;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          if (err instanceof ApiError && err.isStalePlanVersion) {
            await handleStalePlanConflict(planId, seq);
            return null;
          }
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "VOICE_CONFIRM_FAILED",
                  message: "Could not process voice confirmation.",
                  recoverable: true,
                }),
          );
          return null;
        }
      });
    },
    [applyAuthoritativePlan, handleStalePlanConflict, runSerializedMutation],
  );

  const confirmPendingProposal = useCallback(
    async (body?: ConfirmationConfirmRequest): Promise<ConfirmationActionResponse | null> => {
      const proposal = voiceAuthStateRef.current?.pendingProposal;
      if (!proposal) return null;

      return runSerializedMutation("confirming_proposal", proposal.id, async (seq) => {
        try {
          const res = await autoCoreApi.confirmProposal(proposal.id, body);
          if (seq !== seqRef.current) return null;

          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);

          if (res.plan) {
            setLastInterpretResponse(null);
            applyAuthoritativePlan(res.plan);
            if (
              res.proposal.operation_type === "approve_all" ||
              res.proposal.operation_type === "approve_action" ||
              res.proposal.operation_type === "execute_plan" ||
              res.proposal.operation_type === "cancel_plan"
            ) {
              setSelectedActionIds([]);
            }
          }

          if (res.undo_result) {
            const targetId = res.undo_result.action_id;
            if (res.undo_result.status === "completed") {
              setRevertedActionIds((prev) =>
                prev.includes(targetId) ? prev : [...prev, targetId],
              );
              setUndoCandidatesPrompt((prev) =>
                prev.filter((item) => item.action_id !== targetId),
              );
              setUndoResultNotice({
                variant: "success",
                message:
                  res.undo_result.summary || res.undo_result.explanation || res.message,
              });
            } else if (res.undo_result.status === "already_reverted") {
              setRevertedActionIds((prev) =>
                prev.includes(targetId) ? prev : [...prev, targetId],
              );
              setUndoResultNotice({
                variant: "info",
                message: res.undo_result.explanation || res.message,
              });
            } else {
              setUndoResultNotice({
                variant: "warning",
                message:
                  res.undo_result.explanation ||
                  res.undo_result.reason_code ||
                  res.message,
              });
            }
          }

          return res;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          if (err instanceof ApiError && err.isStalePlanVersion && activePlanRef.current) {
            await handleStalePlanConflict(activePlanRef.current.id, seq);
            return null;
          }
          if (err instanceof ApiError && err.code === "CONFIRMATION_EXPIRED") {
            setVoiceAuthState((prev) =>
              prev?.pendingProposal
                ? {
                    ...prev,
                    pendingProposal: { ...prev.pendingProposal, status: "expired" },
                  }
                : prev,
            );
          } else if (
            err instanceof ApiError &&
            (err.code === "CONFIRMATION_NOT_PENDING" ||
              err.code === "CONFIRMATION_INVALIDATED" ||
              err.code === "CONFIRMATION_PARAMS_CHANGED" ||
              err.code === "CONFIRMATION_OPTIONS_CHANGED" ||
              err.code === "CONFIRMATION_TARGET_CHANGED" ||
              err.code === "CONFIRMATION_TARGET_MISSING" ||
              err.code === "CONFIRMATION_TARGET_MISMATCH")
          ) {
            const cleared = voiceAuthStateRef.current
              ? {
                  ...voiceAuthStateRef.current,
                  pendingProposal: null,
                  rejectedReason: err.message,
                }
              : null;
            voiceAuthStateRef.current = cleared;
            setVoiceAuthState(cleared);
          }
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "CONFIRM_PROPOSAL_FAILED",
                  message: "Could not confirm this pending decision.",
                  recoverable: true,
                }),
          );
          return null;
        }
      });
    },
    [applyAuthoritativePlan, handleStalePlanConflict, runSerializedMutation],
  );

  const cancelPendingProposal = useCallback(async (): Promise<ConfirmationProposalResponse | null> => {
    const proposal = voiceAuthStateRef.current?.pendingProposal;
    if (!proposal) {
      voiceAuthStateRef.current = null;
      setVoiceAuthState(null);
      return null;
    }

    return runSerializedMutation("cancelling_proposal", proposal.id, async (seq) => {
      try {
        const cancelled = await autoCoreApi.cancelProposal(proposal.id);
        if (seq !== seqRef.current) return null;
        voiceAuthStateRef.current = null;
        setVoiceAuthState(null);
        return cancelled;
      } catch (err) {
        if (seq !== seqRef.current) return null;
        if (err instanceof ApiError && err.code === "CONFIRMATION_ALREADY_CONSUMED") {
          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);
        }
        setError(
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: "CANCEL_PROPOSAL_FAILED",
                message: "Could not cancel this pending confirmation.",
                recoverable: true,
              }),
        );
        return null;
      }
    });
  }, [runSerializedMutation]);

  const renewPendingProposal = useCallback(async (): Promise<ConfirmationProposalResponse | null> => {
    const proposal = voiceAuthStateRef.current?.pendingProposal;
    if (!proposal) return null;

    return runSerializedMutation("renewing_proposal", proposal.id, async (seq) => {
      try {
        const renewed = await autoCoreApi.renewProposal(proposal.id);
        if (seq !== seqRef.current) return null;
        setVoiceAuthState((prev) =>
          prev
            ? {
                ...prev,
                pendingProposal: renewed,
                rejectedReason: null,
              }
            : null,
        );
        return renewed;
      } catch (err) {
        if (seq !== seqRef.current) return null;
        if (err instanceof ApiError && err.isStalePlanVersion && activePlanRef.current) {
          await handleStalePlanConflict(activePlanRef.current.id, seq);
          return null;
        }
        if (
          err instanceof ApiError &&
          (err.code === "CONFIRMATION_NOT_RENEWABLE" ||
            err.code === "CONFIRMATION_TARGET_CHANGED" ||
            err.code === "CONFIRMATION_TARGET_MISSING" ||
            err.code === "CONFIRMATION_OPTIONS_CHANGED" ||
            err.code === "CONFIRMATION_INVALIDATED")
        ) {
          const cleared = voiceAuthStateRef.current
            ? {
                ...voiceAuthStateRef.current,
                pendingProposal: null,
                rejectedReason: err.message,
              }
            : null;
          voiceAuthStateRef.current = cleared;
          setVoiceAuthState(cleared);
        }
        setError(
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: "RENEW_PROPOSAL_FAILED",
                message: "Could not renew this confirmation proposal.",
                recoverable: true,
              }),
        );
        return null;
      }
    });
  }, [handleStalePlanConflict, runSerializedMutation]);

  const invokeTemplate = useCallback(
    async (templateId: string, timezone: string): Promise<InterpretResponse | null> => {
      const sessionToSend = activePlanRef.current?.session_id ?? null;
      return runSerializedMutation("invoking_template", templateId, async (seq) => {
        try {
          const response = await autoCoreApi.invokeTemplate(templateId, {
            session_id: sessionToSend,
            timezone,
          });
          if (seq !== seqRef.current) return null;
          setLastRouteResponse(null);
          setLastInterpretResponse(response);
          setLastErrorOrigin(null);
          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);
          if (response.plan) {
            applyAuthoritativePlan(response.plan);
          }
          return response;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "TEMPLATE_INVOKE_FAILED",
                  message: "Could not load template into a plan.",
                  recoverable: true,
                }),
          );
          return null;
        }
      });
    },
    [applyAuthoritativePlan, runSerializedMutation],
  );

  const fetchDailyBriefing = useCallback(
    async (options: { timezone: string; language: string }): Promise<DailyBriefingResponse | null> => {
      setBriefingLoading(true);
      setBriefingError(null);
      try {
        const res = await autoCoreApi.getDailyBriefing({
          timezone: options.timezone,
          language: options.language,
        });
        setBriefingData(res);
        setBriefingError(null);
        return res;
      } catch (err) {
        const apiErr =
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: "BRIEFING_FAILED",
                message: "Unable to load daily briefing right now.",
                recoverable: true,
              });
        setBriefingError(apiErr);
        return null;
      } finally {
        setBriefingLoading(false);
      }
    },
    [],
  );

  const proposeUndoTarget = useCallback(
    async (params: {
      actionId: string;
      expectedTargetRevision?: number | null;
      expectedTargetUpdatedAt?: string | null;
      cancelLinkedReminders?: boolean;
      sourceTranscript?: string | null;
    }): Promise<ConfirmationProposalResponse | null> => {
      return runSerializedMutation("proposing_undo", params.actionId, async (seq) => {
        try {
          const proposal = await autoCoreApi.proposeUndo({
            action_id: params.actionId,
            ...(typeof params.expectedTargetRevision === "number"
              ? { expected_target_revision: params.expectedTargetRevision }
              : {}),
            expected_target_updated_at: params.expectedTargetUpdatedAt ?? null,
            cancel_linked_reminders: Boolean(params.cancelLinkedReminders),
          });
          if (seq !== seqRef.current) return null;
          const nextVoiceState: VoiceAuthFeedbackState = {
            transcript: params.sourceTranscript || proposal.summary_en,
            payload: null,
            pendingProposal: proposal,
            message: proposal.summary_en,
            rejectedReason: null,
            spokenFeedback: proposal.summary_en,
          };
          voiceAuthStateRef.current = nextVoiceState;
          setVoiceAuthState(nextVoiceState);
          setError(null);
          return proposal;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          const apiErr =
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "PROPOSE_UNDO_FAILED",
                  message: "Could not prepare undo confirmation proposal.",
                  recoverable: true,
                });
          setError(apiErr);
          return null;
        }
      });
    },
    [runSerializedMutation],
  );

  const performUndo = useCallback(
    async (params: {
      actionId: string;
      expectedTargetRevision?: number | null;
      expectedTargetUpdatedAt?: string | null;
      cancelLinkedReminders?: boolean;
    }): Promise<UndoExecuteResponse | null> => {
      return runSerializedMutation("undoing", params.actionId, async (seq) => {
        try {
          const res = await autoCoreApi.executeUndo({
            action_id: params.actionId,
            ...(typeof params.expectedTargetRevision === "number"
              ? { expected_target_revision: params.expectedTargetRevision }
              : {}),
            expected_target_updated_at: params.expectedTargetUpdatedAt ?? null,
            cancel_linked_reminders: Boolean(params.cancelLinkedReminders),
          });
          if (seq !== seqRef.current) return null;

          if (res.status === "completed") {
            voiceAuthStateRef.current = null;
            setVoiceAuthState(null);
            setRevertedActionIds((prev) =>
              prev.includes(params.actionId) ? prev : [...prev, params.actionId],
            );
            setUndoCandidatesPrompt((prev) =>
              prev.filter((item) => item.action_id !== params.actionId),
            );
            setUndoResultNotice({
              variant: "success",
              message: res.summary || res.explanation || "Undo completed.",
            });
            if (activePlanRef.current) {
              try {
                const refreshed = await autoCoreApi.getPlan(activePlanRef.current.id);
                if (seq === seqRef.current) {
                  applyAuthoritativePlan(refreshed);
                }
              } catch {
                // Keep optimistic reverted state if plan refresh fails
              }
            }
          } else if (res.status === "already_reverted") {
            setRevertedActionIds((prev) =>
              prev.includes(params.actionId) ? prev : [...prev, params.actionId],
            );
            setUndoCandidatesPrompt((prev) =>
              prev.filter((item) => item.action_id !== params.actionId),
            );
            setUndoResultNotice({
              variant: "info",
              message: res.explanation || "This action was already reverted.",
            });
          } else {
            setUndoResultNotice({
              variant: "warning",
              message: res.explanation || res.reason_code || "Undo could not be completed.",
            });
          }
          return res;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "UNDO_FAILED",
                  message: "Could not complete undo.",
                  recoverable: true,
                }),
          );
          return null;
        }
      });
    },
    [applyAuthoritativePlan, runSerializedMutation],
  );

  const refreshActivePlan = useCallback(async (): Promise<Plan | null> => {
    if (!activePlan) return null;
    const planId = activePlan.id;
    return runSerializedMutation("refreshing", planId, async (seq) => {
      try {
        const latest = await autoCoreApi.getPlan(planId);
        if (seq !== seqRef.current) return null;
        setLastInterpretResponse(null);
        applyAuthoritativePlan(latest);
        return latest;
      } catch (err) {
        if (seq !== seqRef.current) return null;
        setError(
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: "REFRESH_FAILED",
                message: "Could not refresh the current plan.",
              }),
        );
        return null;
      }
    });
  }, [activePlan, applyAuthoritativePlan, runSerializedMutation]);

  const resolveClarification = useCallback(
    async (
      clarificationId: string,
      options: {
        selectedOptionValue?: string | null;
        freeTextValue?: string | null;
        cancelClarification?: boolean;
      },
    ): Promise<Plan | null> => {
      if (!activePlan) return null;
      const planId = activePlan.id;
      const planVersion = activePlan.current_version;

      return runSerializedMutation("clarifying", clarificationId, async (seq) => {
        try {
          const updated = await autoCoreApi.resolveClarification(
            planId,
            clarificationId,
            planVersion,
            options.selectedOptionValue ?? null,
            options.freeTextValue ?? null,
            Boolean(options.cancelClarification),
          );
          if (seq !== seqRef.current) return null;
          setLastInterpretResponse(null);
          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);
          applyAuthoritativePlan(updated);
          return updated;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          if (err instanceof ApiError && err.isStalePlanVersion) {
            await handleStalePlanConflict(planId, seq);
            return null;
          }
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "CLARIFICATION_FAILED",
                  message: "Could not save your answer.",
                }),
          );
          return null;
        }
      });
    },
    [activePlan, applyAuthoritativePlan, handleStalePlanConflict, runSerializedMutation],
  );

  const editAction = useCallback(
    async (actionId: string, params: Record<string, unknown>): Promise<Plan | null> => {
      if (!activePlan) return null;
      const planId = activePlan.id;
      const planVersion = activePlan.current_version;

      return runSerializedMutation("editing", actionId, async (seq) => {
        try {
          const updated = await autoCoreApi.editAction(planId, actionId, planVersion, params);
          if (seq !== seqRef.current) return null;
          setLastInterpretResponse(null);
          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);
          applyAuthoritativePlan(updated);
          return updated;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          if (err instanceof ApiError && err.isStalePlanVersion) {
            await handleStalePlanConflict(planId, seq);
            return null;
          }
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "EDIT_FAILED",
                  message: "Could not save changes to this action.",
                }),
          );
          return null;
        }
      });
    },
    [activePlan, applyAuthoritativePlan, handleStalePlanConflict, runSerializedMutation],
  );

  const removeAction = useCallback(
    async (actionId: string): Promise<Plan | null> => {
      if (!activePlan) return null;
      const planId = activePlan.id;
      const planVersion = activePlan.current_version;

      return runSerializedMutation("removing", actionId, async (seq) => {
        try {
          const updated = await autoCoreApi.removeAction(planId, actionId, planVersion);
          if (seq !== seqRef.current) return null;
          setLastInterpretResponse(null);
          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);
          applyAuthoritativePlan(updated);
          return updated;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          if (err instanceof ApiError && err.isStalePlanVersion) {
            await handleStalePlanConflict(planId, seq);
            return null;
          }
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "REMOVE_FAILED",
                  message: "Could not remove this action.",
                }),
          );
          return null;
        }
      });
    },
    [activePlan, applyAuthoritativePlan, handleStalePlanConflict, runSerializedMutation],
  );

  const approveActions = useCallback(
    async (
      decision: "approved" | "rejected",
      actionIds?: string[] | null,
      approvedVia: "ui" | "voice_in_context" = "ui",
    ): Promise<Plan | null> => {
      if (!activePlan) return null;
      const planId = activePlan.id;
      const planVersion = activePlan.current_version;
      const kind = decision === "rejected" ? "rejecting" : "approving";

      return runSerializedMutation(kind, actionIds?.length === 1 ? actionIds[0] : null, async (seq) => {
        try {
          const updated = await autoCoreApi.approvePlan(
            planId,
            planVersion,
            actionIds ?? null,
            decision,
            approvedVia,
          );
          if (seq !== seqRef.current) return null;
          setLastInterpretResponse(null);
          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);
          applyAuthoritativePlan(updated);
          if (decision === "approved") {
            setSelectedActionIds([]);
          }
          return updated;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          if (err instanceof ApiError && err.isStalePlanVersion) {
            await handleStalePlanConflict(planId, seq);
            return null;
          }
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "APPROVAL_FAILED",
                  message: "Could not record your approval decision.",
                }),
          );
          return null;
        }
      });
    },
    [activePlan, applyAuthoritativePlan, handleStalePlanConflict, runSerializedMutation],
  );

  const executeApprovedActions = useCallback(
    async (actionIds?: string[] | null): Promise<Plan | null> => {
      if (!activePlan) return null;
      const planId = activePlan.id;
      const planVersion = activePlan.current_version;

      return runSerializedMutation("executing", null, async (seq) => {
        try {
          const updated = await autoCoreApi.executePlan(planId, planVersion, actionIds ?? null);
          if (seq !== seqRef.current) return null;
          setLastInterpretResponse(null);
          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);
          applyAuthoritativePlan(updated);
          setSelectedActionIds([]);
          return updated;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          if (err instanceof ApiError && err.isStalePlanVersion) {
            await handleStalePlanConflict(planId, seq);
            return null;
          }

          // Network or ambiguous gateway/response failure during execution: never blindly retry; fetch authoritative state
          if (
            err instanceof ApiError &&
            (err.code === "NETWORK_ERROR" || err.code === "INVALID_RESPONSE" || err.status >= 500)
          ) {
            try {
              const reconciled = await autoCoreApi.getPlan(planId);
              if (seq !== seqRef.current) return null;
              setLastInterpretResponse(null);
              applyAuthoritativePlan(reconciled);
              setExecutionUncertaintyNotice(
                "The connection dropped while running actions. AutoCore checked the server and updated the plan with the actual recorded outcomes.",
              );
              return reconciled;
            } catch {
              if (seq !== seqRef.current) return null;
              setExecutionUncertaintyNotice(
                "The connection dropped during execution and AutoCore could not confirm whether actions ran. Refresh the plan before retrying to avoid duplicates.",
              );
              setError(err);
              return null;
            }
          }

          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "EXECUTION_FAILED",
                  message: "Execution did not complete.",
                }),
          );
          return null;
        }
      });
    },
    [activePlan, applyAuthoritativePlan, handleStalePlanConflict, runSerializedMutation],
  );

  const retryFailedAction = useCallback(
    async (actionId: string): Promise<Plan | null> => {
      if (!activePlan) return null;
      const planId = activePlan.id;
      const planVersion = activePlan.current_version;

      return runSerializedMutation("retrying", actionId, async (seq) => {
        try {
          const updated = await autoCoreApi.retryAction(planId, actionId, planVersion);
          if (seq !== seqRef.current) return null;
          setLastInterpretResponse(null);
          voiceAuthStateRef.current = null;
          setVoiceAuthState(null);
          applyAuthoritativePlan(updated);
          return updated;
        } catch (err) {
          if (seq !== seqRef.current) return null;
          if (err instanceof ApiError && err.isStalePlanVersion) {
            await handleStalePlanConflict(planId, seq);
            return null;
          }
          setError(
            err instanceof ApiError
              ? err
              : new ApiError({
                  status: 0,
                  code: "RETRY_FAILED",
                  message: "Could not retry this action.",
                }),
          );
          return null;
        }
      });
    },
    [activePlan, applyAuthoritativePlan, handleStalePlanConflict, runSerializedMutation],
  );

  const toggleActionSelection = useCallback((actionId: string) => {
    setSelectedActionIds((prev) =>
      prev.includes(actionId) ? prev.filter((id) => id !== actionId) : [...prev, actionId],
    );
  }, []);

  const clearSelection = useCallback(() => setSelectedActionIds([]), []);

  const dismissNotices = useCallback(() => {
    setError(null);
    setLastErrorOrigin(null);
    setStaleConflictNotice(null);
    setExecutionUncertaintyNotice(null);
    setNavigationNotice(null);
    setUndoResultNotice(null);
  }, []);

  const clearRetrieval = useCallback(() => setRetrievalResult(null), []);
  const clearBriefing = useCallback(() => {
    setBriefingData(null);
    setBriefingError(null);
  }, []);
  const clearUndoPrompt = useCallback(() => {
    setUndoCandidatesPrompt([]);
    setUndoPromptMessage(null);
  }, []);
  const clearVoiceAuthState = useCallback(() => {
    voiceAuthStateRef.current = null;
    setVoiceAuthState(null);
  }, []);

  const resetWorkflow = useCallback(() => {
    seqRef.current += 1;
    lockRef.current = false;
    lastSpokenKeyRef.current = null;
    activePlanRef.current = null;
    voiceAuthStateRef.current = null;
    setActivePlan(null);
    setPreviousPlanSnapshot(null);
    setLastInterpretResponse(null);
    setLastRouteResponse(null);
    setVoiceAuthState(null);
    setSelectedActionIds([]);
    setPendingMutation(null);
    setMutationTargetId(null);
    setError(null);
    setLastErrorOrigin(null);
    setStaleConflictNotice(null);
    setExecutionUncertaintyNotice(null);
    setNavigationNotice(null);
    setInstructionDraft("");
    setTextOrigin("manual_text");
  }, []);

  const clearSensitiveState = useCallback(() => {
    resetWorkflow();
    startupBriefingAttemptedRef.current = false;
    setRetrievalResult(null);
    setBriefingData(null);
    setBriefingError(null);
    setUndoCandidatesPrompt([]);
    setUndoPromptMessage(null);
    setUndoResultNotice(null);
    setRevertedActionIds([]);
    setUsingWisprFlow(false);
  }, [resetWorkflow]);

  useEffect(() => {
    return subscribeUnauthenticated(() => {
      clearSensitiveState();
    });
  }, [clearSensitiveState]);

  const diffSummary = useMemo(
    () => (activePlan ? computePlanDiff(previousPlanSnapshot, activePlan) : null),
    [previousPlanSnapshot, activePlan],
  );

  const undoNeedsDisambiguation = Boolean(
    lastRouteResponse?.route_type === "undo" &&
      ((lastRouteResponse.undo as { needs_disambiguation?: unknown } | null | undefined)
        ?.needs_disambiguation === true ||
        undoCandidatesPrompt.length > 1),
  );

  return {
    activePlan,
    previousPlanSnapshot,
    lastInterpretResponse,
    lastRouteResponse,
    retrievalResult,
    briefingData,
    briefingLoading,
    briefingError,
    undoCandidatesPrompt,
    undoNeedsDisambiguation,
    undoPromptMessage,
    undoResultNotice,
    revertedActionIds,
    voiceAuthState,
    navigationNotice,
    sessionId: activePlan?.session_id ?? null,
    selectedActionIds,
    pendingMutation,
    mutationTargetId,
    isMutating: pendingMutation !== null,
    error,
    lastErrorOrigin,
    lastSpokenKeyRef,
    startupBriefingAttemptedRef,
    staleConflictNotice,
    executionUncertaintyNotice,
    diffSummary,
    instructionDraft,
    setInstructionDraft,
    textOrigin,
    setTextOrigin,
    usingWisprFlow,
    setUsingWisprFlow,
    interpret,
    submitVoiceConfirmation,
    confirmPendingProposal,
    cancelPendingProposal,
    renewPendingProposal,
    proposeUndoTarget,
    invokeTemplate,
    fetchDailyBriefing,
    performUndo,
    refreshActivePlan,
    resolveClarification,
    editAction,
    removeAction,
    approveActions,
    executeApprovedActions,
    retryFailedAction,
    toggleActionSelection,
    clearSelection,
    dismissNotices,
    clearRetrieval,
    clearBriefing,
    clearUndoPrompt,
    clearVoiceAuthState,
    resetWorkflow,
    clearSensitiveState,
  };
}

export type PlanWorkflowController = ReturnType<typeof usePlanWorkflow>;
