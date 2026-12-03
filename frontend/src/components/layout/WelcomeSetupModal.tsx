import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { ArrowRight, FolderOpen, LayoutDashboard, Mail, RotateCcw, Sparkles } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/common/Button";
import { useAppSettings, useBackendReady } from "@/hooks/useBackend";
import { fetchStorageInventory, updateSettings } from "@/services/api";
import { toast } from "@/stores/toastStore";

type StartDest = "/" | "/documents" | "/automation";

const START_OPTIONS: { value: StartDest; title: string; subtitle: string; icon: typeof LayoutDashboard }[] = [
  {
    value: "/",
    title: "Explore Overview",
    subtitle: "Start on the main dashboard",
    icon: LayoutDashboard,
  },
  {
    value: "/documents",
    title: "Files or Folder on this PC",
    subtitle: "Import files or watch a local folder",
    icon: FolderOpen,
  },
  {
    value: "/automation",
    title: "Email Attachments (Gmail)",
    subtitle: "Set up unattended KPI imports",
    icon: Mail,
  },
];

export function WelcomeSetupModal() {
  const { ready } = useBackendReady();
  const settings = useAppSettings();
  const qc = useQueryClient();
  const navigate = useNavigate();

  const shouldShow = ready && settings.data?.onboarding_completed === false;

  const storage = useQuery({
    queryKey: ["privacy-storage"],
    queryFn: fetchStorageInventory,
    enabled: shouldShow,
    retry: false,
  });

  const [customDir, setCustomDir] = useState<string>("");
  const [startDest, setStartDest] = useState<StartDest>("/");

  const finishMut = useMutation({
    mutationFn: () =>
      updateSettings({
        onboarding_completed: true,
        ...(customDir.trim() ? { reports_output_dir: customDir.trim() } : {}),
      }),
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      void qc.invalidateQueries({ queryKey: ["privacy-storage"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
      toast.success("INTEK-PI is ready", "You can change your reports folder anytime in Settings.");
      if (startDest !== "/") {
        navigate(startDest);
      }
    },
    onError: (e) => toast.error("Could not save setup", e instanceof Error ? e.message : String(e)),
  });

  if (!shouldShow) return null;

  const displayedDir = customDir.trim() || storage.data?.reports_dir || "Desktop\\INTEK-PI Reports";

  async function handleBrowse() {
    try {
      const picked = await openDialog({
        directory: true,
        multiple: false,
        title: "Choose folder for generated INTEK-PI reports",
      });
      if (typeof picked === "string" && picked.trim()) {
        setCustomDir(picked.trim());
      }
    } catch (e) {
      toast.error("Could not open folder picker", e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="welcome-setup-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[2px]"
      data-testid="welcome-setup-modal"
    >
      <div className="w-full max-w-lg rounded-xl border border-border bg-card p-6 shadow-xl">
        <div className="flex items-center gap-2.5">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <Sparkles className="h-4 w-4" aria-hidden />
          </span>
          <div>
            <h2 id="welcome-setup-title" className="text-base font-semibold">
              Welcome to INTEK-PI
            </h2>
            <p className="text-xs text-muted-foreground">
              Local-first employee KPI reporting. Everything stays on your PC.
            </p>
          </div>
        </div>

        <div className="mt-5 space-y-5">
          {/* Step 1: Reports save location */}
          <div className="space-y-2">
            <div className="text-xs font-medium">Where should INTEK-PI save generated reports?</div>
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-muted/30 p-2.5">
              <FolderOpen className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
              <span className="min-w-0 flex-1 truncate font-mono text-xs" title={displayedDir}>
                {displayedDir}
              </span>
              <Button type="button" variant="outline" size="sm" onClick={() => void handleBrowse()}>
                Change folder…
              </Button>
              {customDir.trim() && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  aria-label="Reset to Desktop default"
                  onClick={() => setCustomDir("")}
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </Button>
              )}
            </div>
            <p className="text-[11px] text-muted-foreground">
              Excel, CSV, PDF, and interactive HTML reports will be saved here. Editable anytime in Settings.
            </p>
          </div>

          {/* Step 2: Optional starting point */}
          <div className="space-y-2">
            <div className="text-xs font-medium">How do you want to start?</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {START_OPTIONS.map(({ value, title, subtitle, icon: Icon }) => {
                const active = startDest === value;
                return (
                  <button
                    key={value}
                    type="button"
                    onClick={() => setStartDest(value)}
                    className={`flex flex-col items-start gap-1 rounded-lg border p-3 text-left transition-colors ${
                      active
                        ? "border-primary bg-primary/10 text-foreground"
                        : "border-border bg-background text-muted-foreground hover:bg-muted/40"
                    }`}
                  >
                    <Icon className={`h-4 w-4 ${active ? "text-primary" : "text-muted-foreground"}`} aria-hidden />
                    <span className="text-xs font-medium text-foreground">{title}</span>
                    <span className="text-[11px] leading-snug text-muted-foreground">{subtitle}</span>
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div className="mt-6 flex items-center justify-end gap-2">
          <Button onClick={() => finishMut.mutate()} disabled={finishMut.isPending}>
            Looks good, get started
            <ArrowRight className="h-4 w-4" />
          </Button>
        </div>
      </div>
    </div>
  );
}
