import { createContext, useContext, type ReactNode } from "react";
import { usePlanWorkflow, type PlanWorkflowController } from "../hooks/usePlanWorkflow";

const PlanWorkflowContext = createContext<PlanWorkflowController | null>(null);

export function PlanWorkflowProvider({ children }: { children: ReactNode }) {
  const workflow = usePlanWorkflow();
  return <PlanWorkflowContext.Provider value={workflow}>{children}</PlanWorkflowContext.Provider>;
}

export function usePlanWorkflowContext(): PlanWorkflowController {
  const ctx = useContext(PlanWorkflowContext);
  if (!ctx) {
    throw new Error("usePlanWorkflowContext must be used within PlanWorkflowProvider");
  }
  return ctx;
}
