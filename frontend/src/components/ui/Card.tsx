import type { HTMLAttributes, ReactNode } from "react";
import styles from "./Card.module.css";

export type CardVariant = "default" | "strong" | "quiet";

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  variant?: CardVariant;
  compact?: boolean;
  children: ReactNode;
}

export function Card({
  variant = "default",
  compact = false,
  className = "",
  children,
  ...props
}: CardProps) {
  const classes = [
    styles.card,
    variant === "strong" ? styles.strong : "",
    variant === "quiet" ? styles.quiet : "",
    compact ? styles.compact : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={classes} {...props}>
      {children}
    </div>
  );
}
