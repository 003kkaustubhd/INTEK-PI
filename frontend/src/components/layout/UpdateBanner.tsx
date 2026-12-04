import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowUpCircle, CheckCircle2, Download, ShieldCheck, X } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/common/Button";
import { useAppSettings, useBackendReady } from "@/hooks/useBackend";
import { checkForUpdates, downloadVerifiedUpdate, type UpdateCheck } from "@/services/api";
import { isTauri, launchVerifiedInstaller } from "@/services/backend";
import { toast } from "@/stores/toastStore";

function fmtMB(bytes: number): string {
  if (!bytes) return "";
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function UpdateModal({ update, onClose }: { update: UpdateCheck; onClose: () => void }) {
  const [downloadedPath, setDownloadedPath] = useState<string | null>(null);
  const [verifiedSha, setVerifiedSha] = useState<string | null>(null);

  const dlMut = useMutation({
    mutationFn: async () => {
      if (!update.asset_name || !update.asset_url || !update.checksums_url) {
        throw new Error("This release does not include a matching installer and checksum file for your OS.");
      }
      const res = await downloadVerifiedUpdate({
        asset_name: update.asset_name,
        asset_url: update.asset_url,
        checksums_url: update.checksums_url,
        version: update.latest_version,
      });
      setDownloadedPath(res.installer_path);
      setVerifiedSha(res.sha256);
      if (isTauri()) {
        await launchVerifiedInstaller(res.installer_path);
      }
      return res;
    },
    onSuccess: (res) => {
      toast.success(
        `Update v${res.version} verified (SHA-256 OK)`,
        isTauri()
          ? "Launching installer — INTEK-PI will close to upgrade in place."
          : `Saved to ${res.installer_path}`,
      );
    },
    onError: (e) => toast.error("Update failed", e instanceof Error ? e.message : String(e)),
  });

  const canInstall = Boolean(update.asset_name && update.asset_url && update.checksums_url);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="update-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4 backdrop-blur-[2px]"
      data-testid="update-modal"
    >
      <div className="w-full max-w-lg rounded-xl border border-border bg-card p-6 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
              <ArrowUpCircle className="h-4 w-4" aria-hidden />
            </span>
            <div>
              <h2 id="update-modal-title" className="text-base font-semibold">
                INTEK-PI v{update.latest_version} Available
              </h2>
              <p className="text-xs text-muted-foreground">
                Current version: v{update.current_version} · Upgrades in place without losing your data or settings.
              </p>
            </div>
          </div>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label="Close update dialog">
            <X className="h-4 w-4" />
          </Button>
        </div>

        <div className="mt-4 space-y-3 text-xs">
          {update.release_notes && (
            <div>
              <div className="mb-1 font-medium text-muted-foreground">What&apos;s new</div>
              <pre className="max-h-44 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted/30 p-3 font-sans text-xs leading-relaxed">
                {update.release_notes}
              </pre>
            </div>
          )}

          {update.asset_name && (
            <div className="flex items-center justify-between rounded-md border border-border bg-muted/20 px-3 py-2">
              <div className="min-w-0">
                <div className="truncate font-mono text-xs font-medium">{update.asset_name}</div>
                <div className="flex items-center gap-1 text-[11px] text-muted-foreground">
                  <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" aria-hidden />
                  SHA-256 checksum verified before installation
                </div>
              </div>
              {update.asset_size_bytes > 0 && (
                <span className="shrink-0 font-mono text-muted-foreground">{fmtMB(update.asset_size_bytes)}</span>
              )}
            </div>
          )}

          {verifiedSha && downloadedPath && (
            <div className="flex items-start gap-2 rounded-md border border-emerald-500/30 bg-emerald-500/10 p-2.5 text-emerald-800 dark:text-emerald-300">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="min-w-0">
                <div className="font-medium">Verified &amp; ready</div>
                <div className="truncate font-mono text-[10px]">SHA-256: {verifiedSha}</div>
              </div>
            </div>
          )}
        </div>

        <div className="mt-5 flex items-center justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose} disabled={dlMut.isPending}>
            Later
          </Button>
          <Button size="sm" onClick={() => dlMut.mutate()} disabled={!canInstall || dlMut.isPending}>
            <Download className="h-3.5 w-3.5" />
            {dlMut.isPending ? "Downloading & verifying SHA-256…" : "Download & Install Update"}
          </Button>
        </div>
      </div>
    </div>
  );
}

export function UpdateBanner() {
  const { ready } = useBackendReady();
  const settings = useAppSettings();
  const [dismissed, setDismissed] = useState(false);
  const [showModal, setShowModal] = useState(false);

  const shouldCheck =
    ready &&
    settings.data !== undefined &&
    settings.data.check_updates_on_launch &&
    !settings.data.offline_mode;

  const updateQ = useQuery({
    queryKey: ["in-app-update-check"],
    queryFn: checkForUpdates,
    enabled: shouldCheck,
    staleTime: Infinity,
    retry: false,
  });

  const upd = updateQ.data;
  if (!upd || !upd.update_available || dismissed) return null;

  return (
    <>
      <div
        className="flex items-center justify-between gap-3 border-b border-primary/20 bg-primary/10 px-6 py-2 text-xs"
        data-testid="update-available-banner"
      >
        <div className="flex items-center gap-2">
          <ArrowUpCircle className="h-4 w-4 text-primary" aria-hidden />
          <span>
            <strong className="font-semibold">INTEK-PI v{upd.latest_version}</strong> is available (you&apos;re on v
            {upd.current_version}).
          </span>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" onClick={() => setShowModal(true)}>
            View &amp; Update
          </Button>
          <button
            type="button"
            onClick={() => setDismissed(true)}
            aria-label="Dismiss update banner"
            className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
      {showModal && <UpdateModal update={upd} onClose={() => setShowModal(false)} />}
    </>
  );
}
