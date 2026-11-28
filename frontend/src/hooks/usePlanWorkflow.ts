import { useCallback, useMemo, useRef, useState } from "react";
import { ApiError, autoCoreApi } from "../api/client";
import type { InputSource, InterpretResponse, Plan } from "../types/autocore";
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
  | "refreshing";

export interface PlanWorkflowState {
  activePlan: Plan | null;
  previousPlanSnapshot: Plan | null;
  lastInterpretResponse: InterpretResponse | null;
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

export function usePlanWorkflow() {
  const [activePlan, setActivePlan] = useState<Plan | null>(null);
  const [previousPlanSnapshot, setPreviousPlanSnapshot] = useState<Plan | null>(null);
  const [lastInterpretResponse, setLastInterpretResponse] = useState<InterpretResponse | null>(null);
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
  const activePlanRef = useRef<Plan | null>(null);
  activePlanRef.current = activePlan;

  const applyAuthoritativePlan = useCallback((nextPlan: Plan) => {
    const prev = activePlanRef.current;
    if (prev && prev.id === nextPlan.id && nextPlan.current_version > prev.current_version) {
      setPreviousPlanSnapshot(prev);
    } else if (!prev || prev.id !== nextPlan.id) {
      setPreviousPlanSnapshot(null);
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
        params.inputSourceOverride ?? (textOrigin === "voice_stt" ? "voice_stt" : usingWisprFlow ? "wispr_flow" : textOrigin);
      const sessionToSend = forceNewPlan ? null : (activePlan?.session_id ?? null);

      return runSerializedMutation("interpreting", null, async (seq) => {
        try {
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
    [activePlan?.session_id, applyAuthoritativePlan, runSerializedMutation, textOrigin, usingWisprFlow],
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
            "ui",
          );
          if (seq !== seqRef.current) return null;
          setLastInterpretResponse(null);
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
  }, []);

  const resetWorkflow = useCallback(() => {
    seqRef.current += 1;
    lockRef.current = false;
    lastSpokenKeyRef.current = null;
    setActivePlan(null);
    setPreviousPlanSnapshot(null);
    setLastInterpretResponse(null);
    setSelectedActionIds([]);
    setPendingMutation(null);
    setMutationTargetId(null);
    setError(null);
    setLastErrorOrigin(null);
    setStaleConflictNotice(null);
    setExecutionUncertaintyNotice(null);
    setInstructionDraft("");
    setTextOrigin("manual_text");
  }, []);

  const diffSummary = useMemo(
    () => (activePlan ? computePlanDiff(previousPlanSnapshot, activePlan) : null),
    [previousPlanSnapshot, activePlan],
  );

  return {
    activePlan,
    previousPlanSnapshot,
    lastInterpretResponse,
    sessionId: activePlan?.session_id ?? null,
    selectedActionIds,
    pendingMutation,
    mutationTargetId,
    isMutating: pendingMutation !== null,
    error,
    lastErrorOrigin,
    lastSpokenKeyRef,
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
    resetWorkflow,
  };
}

export type PlanWorkflowController = ReturnType<typeof usePlanWorkflow>;
