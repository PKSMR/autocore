import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import styles from "./IconButton.module.css";

export type IconButtonVariant = "default" | "quiet" | "dark";

export interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "aria-label"> {
  "aria-label": string;
  variant?: IconButtonVariant;
  icon: ReactNode;
}

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { variant = "default", icon, className = "", type = "button", ...props },
  ref,
) {
  const classes = [
    styles.iconButton,
    variant === "quiet" ? styles.quiet : "",
    variant === "dark" ? styles.dark : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <button ref={ref} type={type} className={classes} {...props}>
      <span aria-hidden="true">{icon}</span>
    </button>
  );
});
