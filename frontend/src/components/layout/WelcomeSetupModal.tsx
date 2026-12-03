import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { ArrowRight, FolderOpen, FolderPlus, LayoutDashboard, Mail, RotateCcw, Sparkles, X } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Button } from "@/components/common/Button";
import { Tooltip } from "@/components/common/Tooltip";
import { useAppSettings, useBackendReady } from "@/hooks/useBackend";
import { createWatchedFolder, fetchStorageInventory, updateSettings } from "@/services/api";
import { toast } from "@/stores/toastStore";

type StartDest = "/" | "/documents" | "/automation";

const START_OPTIONS: {
  value: StartDest;
  title: string;
  subtitle: string;
  tooltip: string;
  icon: typeof LayoutDashboard;
}[] = [
  {
    value: "/",
    title: "Explore Overview",
    subtitle: "Start on the main dashboard",
    tooltip: "Open the main summary screen showing your files, reports, and recent activity.",
    icon: LayoutDashboard,
  },
  {
    value: "/documents",
    title: "Files or Folder on this PC",
    subtitle: "Import files or watch a local folder",
    tooltip: "Go straight to Document Manager to import spreadsheets or manage watched folders.",
    icon: FolderOpen,
  },
  {
    value: "/automation",
    title: "Email Attachments",
    subtitle: "Set up unattended KPI imports",
    tooltip: "Open the Automation Setup Wizard to import KPI attachments automatically from email.",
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
  const [watchDir, setWatchDir] = useState<string>("");
  const [watchNewOnly, setWatchNewOnly] = useState<boolean>(true);
  const [watchKeyword, setWatchKeyword] = useState<string>("");
  const [startDest, setStartDest] = useState<StartDest>("/");

  const finishMut = useMutation({
    mutationFn: async () => {
      if (watchDir.trim()) {
        const kw = watchKeyword.trim();
        const patterns = kw ? [kw.includes("*") ? kw : `*${kw}*`] : [];
        try {
          await createWatchedFolder({
            path: watchDir.trim(),
            recursive: true,
            watch_new_only: watchNewOnly,
            include_patterns: patterns,
          });
        } catch (err) {
          // Ignore 409 conflict if the user picked a folder that is already watched
          if (!(err instanceof Error && err.message.includes("already being watched"))) {
            throw err;
          }
        }
      }
      return updateSettings({
        onboarding_completed: true,
        ...(customDir.trim() ? { reports_output_dir: customDir.trim() } : {}),
      });
    },
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      void qc.invalidateQueries({ queryKey: ["privacy-storage"] });
      void qc.invalidateQueries({ queryKey: ["watched-folders"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
      toast.success("INTEK-PI is ready", "You can change your reports or watched folders anytime.");
      if (startDest !== "/") {
        navigate(startDest);
      }
    },
    onError: (e) => toast.error("Could not save setup", e instanceof Error ? e.message : String(e)),
  });

  if (!shouldShow) return null;

  const displayedDir = customDir.trim() || storage.data?.reports_dir || "Desktop\\INTEK-PI Reports";

  async function handleBrowseReports() {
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

  async function handleBrowseWatchFolder() {
    try {
      const picked = await openDialog({
        directory: true,
        multiple: false,
        title: "Choose any folder on this PC to watch for KPI files",
      });
      if (typeof picked === "string" && picked.trim()) {
        setWatchDir(picked.trim());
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
      <div className="w-full max-w-xl rounded-xl border border-border bg-card p-6 shadow-xl">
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
          <div className="space-y-1.5">
            <div className="text-xs font-medium">1. Where should INTEK-PI save generated reports?</div>
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-muted/30 p-2.5">
              <FolderOpen className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
              <span className="min-w-0 flex-1 truncate font-mono text-xs" title={displayedDir}>
                {displayedDir}
              </span>
              <Tooltip text="Pick any folder on your PC where Excel, PDF, CSV, and HTML reports will be saved.">
                <Button type="button" variant="outline" size="sm" onClick={() => void handleBrowseReports()}>
                  Change folder…
                </Button>
              </Tooltip>
              {customDir.trim() && (
                <Tooltip text="Switch back to the default Desktop\INTEK-PI Reports folder.">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    aria-label="Reset to Desktop default"
                    onClick={() => setCustomDir("")}
                  >
                    <RotateCcw className="h-3.5 w-3.5" />
                  </Button>
                </Tooltip>
              )}
            </div>
          </div>

          {/* Step 2: Optional auto-watched folder */}
          <div className="space-y-2">
            <div className="text-xs font-medium">2. Auto-watch a folder for KPI files (optional)</div>
            <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-muted/30 p-2.5">
              <FolderPlus className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
              <span
                className={`min-w-0 flex-1 truncate text-xs ${watchDir ? "font-mono text-foreground" : "text-muted-foreground"}`}
                title={watchDir || undefined}
              >
                {watchDir || "None selected (import manually or add one later)"}
              </span>
              <Tooltip text="Pick any folder on your PC to monitor automatically whenever new KPI files are added.">
                <Button type="button" variant="outline" size="sm" onClick={() => void handleBrowseWatchFolder()}>
                  Choose folder…
                </Button>
              </Tooltip>
              {watchDir && (
                <Tooltip text="Skip folder watching for now — you can always set it up later in Document Manager.">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    aria-label="Clear watched folder"
                    onClick={() => {
                      setWatchDir("");
                      setWatchKeyword("");
                    }}
                  >
                    <X className="h-3.5 w-3.5" />
                  </Button>
                </Tooltip>
              )}
            </div>
            {watchDir && (
              <div className="flex flex-wrap items-center gap-4 pl-1 text-xs">
                <Tooltip text="Ignores older files already in that folder and only imports new files added from now on.">
                  <label className="flex cursor-pointer items-center gap-1.5">
                    <input
                      type="checkbox"
                      checked={watchNewOnly}
                      onChange={(e) => setWatchNewOnly(e.target.checked)}
                      className="h-3.5 w-3.5 accent-[var(--primary)]"
                    />
                    <span>Watch new files only</span>
                  </label>
                </Tooltip>
                <Tooltip text="Optional filter — e.g. type 'kpi' to only import files with 'kpi' in their name.">
                  <label className="flex items-center gap-1.5">
                    <span className="text-muted-foreground">Filename contains:</span>
                    <input
                      aria-label="Watched folder filename keyword"
                      value={watchKeyword}
                      onChange={(e) => setWatchKeyword(e.target.value)}
                      placeholder="e.g. kpi (optional)"
                      className="h-7 w-36 rounded border border-border bg-background px-2 text-xs"
                    />
                  </label>
                </Tooltip>
              </div>
            )}
          </div>

          {/* Step 3: Optional starting point */}
          <div className="space-y-2">
            <div className="text-xs font-medium">3. How do you want to start?</div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {START_OPTIONS.map(({ value, title, subtitle, tooltip, icon: Icon }) => {
                const active = startDest === value;
                return (
                  <Tooltip key={value} text={tooltip} className="w-full">
                    <button
                      type="button"
                      onClick={() => setStartDest(value)}
                      className={`flex w-full flex-col items-start gap-1 rounded-lg border p-3 text-left transition-colors ${
                        active
                          ? "border-primary bg-primary/10 text-foreground"
                          : "border-border bg-background text-muted-foreground hover:bg-muted/40"
                      }`}
                    >
                      <Icon className={`h-4 w-4 ${active ? "text-primary" : "text-muted-foreground"}`} aria-hidden />
                      <span className="text-xs font-medium text-foreground">{title}</span>
                      <span className="text-[11px] leading-snug text-muted-foreground">{subtitle}</span>
                    </button>
                  </Tooltip>
                );
              })}
            </div>
          </div>
        </div>

        <div className="mt-6 flex items-center justify-end gap-2">
          <Tooltip text="Save these choices and open INTEK-PI. You can change any setting later in Settings.">
            <Button onClick={() => finishMut.mutate()} disabled={finishMut.isPending}>
              Looks good, get started
              <ArrowRight className="h-4 w-4" />
            </Button>
          </Tooltip>
        </div>
      </div>
    </div>
  );
}
