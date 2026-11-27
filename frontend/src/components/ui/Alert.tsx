import type { ReactNode } from "react";
import { AlertCircle, AlertTriangle, CheckCircle2, Info } from "lucide-react";
import styles from "./Alert.module.css";

export type AlertVariant = "info" | "success" | "warning" | "error";

export interface AlertProps {
  variant?: AlertVariant;
  title?: string;
  children: ReactNode;
  actions?: ReactNode;
  className?: string;
  role?: "alert" | "status" | "region";
}

const ALERT_ICONS: Record<AlertVariant, ReactNode> = {
  info: <Info size={20} strokeWidth={2} />,
  success: <CheckCircle2 size={20} strokeWidth={2} />,
  warning: <AlertTriangle size={20} strokeWidth={2} />,
  error: <AlertCircle size={20} strokeWidth={2} />,
};

export function Alert({
  variant = "info",
  title,
  children,
  actions,
  className = "",
  role: roleOverride,
}: AlertProps) {
  const role = roleOverride ?? (variant === "error" || variant === "warning" ? "alert" : "status");

  return (
    <div role={role} className={[styles.alert, styles[variant], className].filter(Boolean).join(" ")}>
      <span className={styles.icon} aria-hidden="true">
        {ALERT_ICONS[variant]}
      </span>
      <div className={styles.content}>
        {title && <div className={styles.title}>{title}</div>}
        <div className={styles.body}>{children}</div>
        {actions && <div className={styles.actions}>{actions}</div>}
      </div>
    </div>
  );
}
