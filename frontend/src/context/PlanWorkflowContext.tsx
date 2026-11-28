import { createContext, useContext, useEffect, useRef, type ReactNode } from "react";
import { usePlanWorkflow, type PlanWorkflowController } from "../hooks/usePlanWorkflow";
import { useOptionalCapabilities } from "./CapabilitiesContext";

const PlanWorkflowContext = createContext<PlanWorkflowController | null>(null);

export function PlanWorkflowProvider({ children }: { children: ReactNode }) {
  const workflow = usePlanWorkflow();
  const capabilities = useOptionalCapabilities();
  const clearSensitiveState = workflow.clearSensitiveState;
  const wasUnlockedRef = useRef<boolean>(
    capabilities ? !capabilities.needsUnlock && capabilities.authenticated : true,
  );

  useEffect(() => {
    if (!capabilities) return;
    const isUnlocked = !capabilities.needsUnlock && capabilities.authenticated;
    if (!isUnlocked && (wasUnlockedRef.current || capabilities.needsUnlock)) {
      clearSensitiveState();
    }
    wasUnlockedRef.current = isUnlocked;
  }, [capabilities, clearSensitiveState]);

  return <PlanWorkflowContext.Provider value={workflow}>{children}</PlanWorkflowContext.Provider>;
}

export function useOptionalPlanWorkflowContext(): PlanWorkflowController | null {
  return useContext(PlanWorkflowContext);
}

export function usePlanWorkflowContext(): PlanWorkflowController {
  const ctx = useContext(PlanWorkflowContext);
  if (!ctx) {
    throw new Error("usePlanWorkflowContext must be used within PlanWorkflowProvider");
  }
  return ctx;
}
