import type { ReactNode } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info, MinusCircle } from "lucide-react";
import styles from "./StatusLabel.module.css";

export type StatusVariant = "success" | "warning" | "error" | "neutral" | "accent";

export interface StatusLabelProps {
  variant?: StatusVariant;
  icon?: ReactNode;
  children: ReactNode;
  className?: string;
}

const DEFAULT_ICONS: Record<StatusVariant, ReactNode> = {
  success: <CheckCircle2 size={16} strokeWidth={2.2} />,
  warning: <AlertTriangle size={16} strokeWidth={2.2} />,
  error: <AlertCircle size={16} strokeWidth={2.2} />,
  neutral: <MinusCircle size={16} strokeWidth={2.2} />,
  accent: <Info size={16} strokeWidth={2.2} />,
};

export function StatusLabel({
  variant = "neutral",
  icon,
  children,
  className = "",
}: StatusLabelProps) {
  return (
    <span className={[styles.statusLabel, styles[variant], className].filter(Boolean).join(" ")}>
      <span className={styles.icon} aria-hidden="true">
        {icon ?? DEFAULT_ICONS[variant]}
      </span>
      <span>{children}</span>
    </span>
  );
}
