import { X } from "lucide-react";
import { useToastStore } from "@/stores/toastStore";
import { cn } from "@/lib/cn";

export function Toaster() {
  const { toasts, dismiss } = useToastStore();
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-80 flex-col gap-2" aria-live="polite">
      {toasts.map((t) => (
        <div
          key={t.id}
          role="status"
          className={cn(
            "pointer-events-auto flex items-start justify-between gap-3 rounded-md border bg-card p-3 text-sm shadow-md",
            t.variant === "error" && "border-destructive/50",
            t.variant === "success" && "border-success/50",
          )}
        >
          <div>
            <p className="font-medium">{t.title}</p>
            {t.description && <p className="text-muted-foreground">{t.description}</p>}
          </div>
          <button aria-label="Dismiss" onClick={() => dismiss(t.id)} className="text-muted-foreground hover:text-foreground">
            <X className="h-4 w-4" />
          </button>
        </div>
      ))}
    </div>
  );
}
