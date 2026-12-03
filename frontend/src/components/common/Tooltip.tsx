import { useId, type ReactNode } from "react";

interface TooltipProps {
  text: string;
  children: ReactNode;
  className?: string;
}

/** Lightweight, accessible hover/focus tooltip (pure Tailwind/CSS, zero external dependencies). */
export function Tooltip({ text, children, className = "" }: TooltipProps) {
  const id = useId();
  return (
    <span className={`group/tip relative inline-flex ${className}`}>
      <span aria-describedby={id} className="inline-flex w-full">
        {children}
      </span>
      <span
        id={id}
        role="tooltip"
        className="pointer-events-none absolute bottom-full left-1/2 z-50 mb-1.5 w-max max-w-[260px] -translate-x-1/2 rounded-md border border-border bg-popover px-2.5 py-1.5 text-[11px] leading-snug text-popover-foreground opacity-0 shadow-md transition-opacity duration-150 group-hover/tip:opacity-100 group-focus-within/tip:opacity-100"
      >
        {text}
      </span>
    </span>
  );
}
