import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from "react";
import { Loader2, type LucideIcon } from "lucide-react";
import { Tooltip } from "./primitives";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger" | "danger-soft";
export type ButtonSize = "sm" | "md" | "lg";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  icon?: LucideIcon;
  iconRight?: LucideIcon;
  /** Shows a spinner, keeps the button's size, blocks repeat clicks (prevents duplicate submissions). */
  loading?: boolean;
  loadingText?: string;
  children?: ReactNode;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = "primary", size = "md", icon: Icon, iconRight: IconRight, loading = false, loadingText, children, className = "", disabled, type = "button", onClick, ...rest },
  ref,
) {
  const sz = size === "sm" ? "btn-sm" : size === "lg" ? "btn-lg" : "";
  const iconCls = size === "sm" ? "h-3.5 w-3.5" : "h-4 w-4";
  return (
    <button ref={ref} type={type} {...rest}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      onClick={loading ? undefined : onClick}
      className={`btn btn-${variant} ${sz} ${className}`}>
      {loading ? <Loader2 className={`${iconCls} animate-spin`} aria-hidden /> : Icon && <Icon className={iconCls} aria-hidden />}
      {loading && loadingText ? loadingText : children}
      {!loading && IconRight && <IconRight className={iconCls} aria-hidden />}
    </button>
  );
});

/** Icon-only button: always has an accessible label and a tooltip. */
export function IconButton({ icon: Icon, label, variant = "ghost", size = "md", className = "", tooltip = true, ...rest }:
  Omit<ButtonProps, "icon" | "children"> & { icon: LucideIcon; label: string; tooltip?: boolean }) {
  const btn = (
    <Button variant={variant} size={size} aria-label={label} className={`btn-icon ${className}`} {...rest}>
      <Icon className={size === "sm" ? "h-4 w-4" : "h-[18px] w-[18px]"} aria-hidden />
    </Button>
  );
  return tooltip ? <Tooltip content={label}>{btn}</Tooltip> : btn;
}
