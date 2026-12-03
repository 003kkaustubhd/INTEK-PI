import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Cloud, ExternalLink, HardDrive, KeyRound, Link2, LogOut, Plus, ShieldCheck, Trash2, XCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { EmptyState, LoadingState, StatusPill } from "@/components/common/States";
import { useAppSettings, useBackendReady } from "@/hooks/useBackend";
import {
  approveExportRequest,
  connectGoogleExport,
  createExportProfile,
  deleteExportProfile,
  disconnectGoogleExport,
  fetchExportApprovals,
  fetchExportAudit,
  fetchExportDestinations,
  fetchExportProfiles,
  fetchGoogleExportStatus,
  rejectExportRequest,
  saveGoogleExportClientConfig,
  unpublishExportProfile,
  updateSettings,
} from "@/services/api";
import { openExternalUrl } from "@/services/backend";
import { toast } from "@/stores/toastStore";

export function IntegrationsPage() {
  const { ready } = useBackendReady();
  const appSettingsQ = useAppSettings();
  const qc = useQueryClient();

  const [showGoogleSetup, setShowGoogleSetup] = useState(false);
  const [clientJson, setClientJson] = useState("");
  const [lookerTplDraft, setLookerTplDraft] = useState<string | null>(null);
  const [pName, setPName] = useState("");
  const [pDest, setPDest] = useState("looker_studio");
  const [pTarget, setPTarget] = useState("");
  const [pBqProject, setPBqProject] = useState("");
  const [pBqDataset, setPBqDataset] = useState("");
  const [pAnon, setPAnon] = useState<"none" | "pseudonymize" | "anonymize">("none");

  const destsQ = useQuery({ queryKey: ["export-destinations"], queryFn: fetchExportDestinations, enabled: ready, retry: false });
  const gStatusQ = useQuery({ queryKey: ["export-google-status"], queryFn: fetchGoogleExportStatus, enabled: ready, retry: false });
  const profilesQ = useQuery({ queryKey: ["export-profiles"], queryFn: fetchExportProfiles, enabled: ready, retry: false });
  const approvalsQ = useQuery({ queryKey: ["export-approvals"], queryFn: () => fetchExportApprovals("awaiting_approval"), enabled: ready, retry: false });
  const auditQ = useQuery({ queryKey: ["export-audit"], queryFn: fetchExportAudit, enabled: ready, retry: false });

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["export-destinations"] });
    void qc.invalidateQueries({ queryKey: ["export-google-status"] });
    void qc.invalidateQueries({ queryKey: ["export-profiles"] });
    void qc.invalidateQueries({ queryKey: ["export-approvals"] });
    void qc.invalidateQueries({ queryKey: ["export-audit"] });
  };

  const saveLookerTpl = useMutation({
    mutationFn: (tplId: string) => updateSettings({ looker_template_id: tplId.trim() }),
    onSuccess: (data) => {
      qc.setQueryData(["settings"], data);
      setLookerTplDraft(null);
      toast.success("Looker Studio template ID saved");
    },
    onError: (e) => toast.error("Could not save template ID", e instanceof Error ? e.message : String(e)),
  });

  const saveGoogleCfg = useMutation({
    mutationFn: saveGoogleExportClientConfig,
    onSuccess: () => {
      setClientJson("");
      setShowGoogleSetup(false);
      invalidate();
      toast.success("Google Export OAuth client saved", "Stored separately from Gmail in your OS credential manager.");
    },
    onError: (e) => toast.error("Invalid OAuth JSON", e instanceof Error ? e.message : String(e)),
  });

  const connectGoogle = useMutation({
    mutationFn: connectGoogleExport,
    onSuccess: () => {
      invalidate();
      toast.success("Connected Google Exports", "Looker Studio, Google Sheets, and BigQuery are now ready.");
    },
    onError: (e) => toast.error("Connect failed", e instanceof Error ? e.message : String(e)),
  });

  const disconnectGoogle = useMutation({
    mutationFn: disconnectGoogleExport,
    onSuccess: () => {
      invalidate();
      toast.info("Disconnected Google Exports", "Token revoked and local credentials deleted.");
    },
  });

  const addProfile = useMutation({
    mutationFn: createExportProfile,
    onSuccess: (p) => {
      setPName("");
      setPTarget("");
      invalidate();
      toast.success(`Saved export profile "${p.name}"`);
    },
    onError: (e) => toast.error("Could not save profile", e instanceof Error ? e.message : String(e)),
  });

  const delProfile = useMutation({
    mutationFn: deleteExportProfile,
    onSuccess: () => {
      invalidate();
      toast.info("Export profile deleted");
    },
  });

  const unpubProfile = useMutation({
    mutationFn: unpublishExportProfile,
    onSuccess: (res) => {
      invalidate();
      toast.info("Unpublished remote resource", res.message);
    },
    onError: (e) => toast.error("Unpublish failed", e instanceof Error ? e.message : String(e)),
  });

  const approveMut = useMutation({
    mutationFn: approveExportRequest,
    onSuccess: (a) => {
      invalidate();
      toast.success(`Published "${a.profile_name}"`, a.looker_url ? "Ready to open in Looker Studio." : undefined);
    },
    onError: (e) => toast.error("Publish failed", e instanceof Error ? e.message : String(e)),
  });

  const rejectMut = useMutation({
    mutationFn: rejectExportRequest,
    onSuccess: () => {
      invalidate();
      toast.info("Export request rejected");
    },
  });

  function onAddProfile(e: FormEvent) {
    e.preventDefault();
    if (!pName.trim()) return;
    const bqProject = pBqProject.trim();
    const bqDataset = pBqDataset.trim();
    if (pDest === "bigquery" && (!bqProject || !bqDataset)) {
      toast.error("Missing BigQuery target", "Enter both your Google Cloud Project ID and Dataset ID.");
      return;
    }
    const config: Record<string, unknown> =
      pDest === "local_files"
        ? { folder_path: pTarget.trim() }
        : pDest === "local_sqlite"
          ? { db_path: pTarget.trim() }
          : pDest === "bigquery"
            ? { project_id: bqProject, dataset_id: bqDataset }
            : { spreadsheet_title: pTarget.trim() || pName.trim(), backend: "sheets" };
    addProfile.mutate({
      name: pName.trim(),
      destination_id: pDest,
      config,
      anonymize_mode: pAnon,
      auto_approve: false,
    });
  }

  const dests = destsQ.data ?? [];
  const gStatus = gStatusQ.data;
  const profiles = profilesQ.data ?? [];
  const approvals = approvalsQ.data ?? [];
  const audit = auditQ.data ?? [];

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-lg font-semibold">Integrations &amp; Export Destinations</h1>
        <p className="text-xs text-muted-foreground">
          Local BI handoff (no internet) and Cloud publishing (Looker Studio, Google Sheets, BigQuery — explicit approval required per publish).
        </p>
      </div>

      {/* Awaiting Approval Queue */}
      <Card data-testid="awaiting-approval-card">
        <div className="mb-2 flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-primary" />
          <CardTitle>Awaiting approval ({approvals.length})</CardTitle>
        </div>
        {approvals.length === 0 ? (
          <EmptyState
            title="No cloud exports awaiting approval"
            description="Scheduled cloud exports pause here with a full preview until you approve with one click."
          />
        ) : (
          <ul className="divide-y divide-border text-xs">
            {approvals.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-semibold">{a.profile_name}</span>
                    <StatusPill tone="warn">Awaiting approval</StatusPill>
                    <span className="text-muted-foreground">{a.preview.total_rows} row(s)</span>
                  </div>
                  <p className="mt-0.5 text-muted-foreground">
                    Target: {a.preview.target_summary} · Fields: {a.preview.fields_included.join(", ")} · Anonymize:{" "}
                    {a.preview.anonymize_mode}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    onClick={() => approveMut.mutate(a.id)}
                    disabled={approveMut.isPending}
                    aria-label={`Approve ${a.profile_name}`}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Approve &amp; Publish
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => rejectMut.mutate(a.id)}
                    aria-label={`Reject ${a.profile_name}`}
                  >
                    <XCircle className="h-3.5 w-3.5" />
                    Reject
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {/* Google Export Connection (Separate from Gmail) */}
      <Card data-testid="google-export-auth-card">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Cloud className="h-4 w-4 text-muted-foreground" />
              <CardTitle>Google Cloud Exports (Looker Studio · Sheets · BigQuery)</CardTitle>
              <StatusPill tone={gStatus?.connected ? "ok" : "neutral"}>
                {gStatus?.connected ? "Connected" : "Not connected"}
              </StatusPill>
            </div>
            <p className="mt-0.5 text-xs text-muted-foreground">
              Separate OAuth authorization from Gmail. Tokens live in your OS credential manager; blocked whenever Offline mode is ON.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => setShowGoogleSetup((v) => !v)}>
              <KeyRound className="h-3.5 w-3.5" />
              {gStatus?.has_client_config ? "Advanced: Custom OAuth JSON" : "Configure OAuth client"}
            </Button>
            {!gStatus?.connected ? (
              <Button
                size="sm"
                onClick={() => connectGoogle.mutate()}
                disabled={!gStatus?.has_client_config || gStatus?.offline_mode || connectGoogle.isPending}
              >
                <Link2 className="h-3.5 w-3.5" />
                Sign in with Google
              </Button>
            ) : (
              <ConfirmDialog
                trigger={
                  <Button variant="outline" size="sm">
                    <LogOut className="h-3.5 w-3.5" />
                    Disconnect
                  </Button>
                }
                title="Disconnect Google Exports?"
                description="Revokes your Google export OAuth token and deletes it from the OS credential manager. Your Gmail connection is unaffected."
                confirmLabel="Disconnect"
                onConfirm={() => disconnectGoogle.mutate()}
              />
            )}
          </div>
        </div>

        {showGoogleSetup && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (clientJson.trim()) saveGoogleCfg.mutate(clientJson);
            }}
            className="mt-3 space-y-2 rounded border border-border bg-muted/20 p-3"
          >
            <textarea
              aria-label="Google Export OAuth client JSON"
              rows={3}
              value={clientJson}
              onChange={(e) => setClientJson(e.target.value)}
              placeholder='{"installed":{"client_id":"...","auth_uri":"https://accounts.google.com/o/oauth2/auth","token_uri":"https://oauth2.googleapis.com/token"}}'
              className="w-full rounded border border-border bg-background p-2 font-mono text-xs"
            />
            <div className="flex justify-end">
              <Button type="submit" size="sm" disabled={!clientJson.trim() || saveGoogleCfg.isPending}>
                Save OAuth client
              </Button>
            </div>
          </form>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-border pt-3 text-xs">
          <span className="font-medium text-muted-foreground">Master Looker Studio Template ID (optional):</span>
          <input
            aria-label="Master Looker Studio Template ID"
            value={lookerTplDraft ?? appSettingsQ.data?.looker_template_id ?? ""}
            onChange={(e) => setLookerTplDraft(e.target.value)}
            placeholder="Paste c.reportId UUID for 1-click styled reports"
            className="h-7 min-w-[240px] flex-1 rounded border border-border bg-background px-2 font-mono text-xs"
          />
          <Button
            size="sm"
            variant="outline"
            disabled={lookerTplDraft === null || saveLookerTpl.isPending}
            onClick={() => saveLookerTpl.mutate(lookerTplDraft ?? "")}
          >
            Save template ID
          </Button>
        </div>
      </Card>

      {/* Registered Destinations */}
      <Card>
        <CardTitle>Available destinations</CardTitle>
        {destsQ.isLoading ? (
          <LoadingState />
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            {dests.map((d) => (
              <div key={d.id} className="rounded-md border border-border p-3 text-xs">
                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1.5 font-semibold">
                    {d.group === "cloud" ? <Cloud className="h-3.5 w-3.5" /> : <HardDrive className="h-3.5 w-3.5" />}
                    {d.name}
                  </span>
                  <StatusPill tone={d.status.available ? "ok" : "neutral"}>
                    {d.status.available ? "Ready" : "Unavailable"}
                  </StatusPill>
                </div>
                <p className="mt-1 text-muted-foreground">{d.description}</p>
                {d.status.reason && <p className="mt-1 text-warning">{d.status.reason}</p>}
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* Saved Export Profiles */}
      <Card>
        <CardTitle>Saved export profiles</CardTitle>
        <form onSubmit={onAddProfile} className="mb-4 grid grid-cols-1 gap-2 rounded border border-border bg-muted/20 p-3 text-xs sm:grid-cols-5">
          <input
            aria-label="Profile name"
            value={pName}
            onChange={(e) => setPName(e.target.value)}
            placeholder="Profile name"
            className="h-8 rounded border border-border bg-background px-2"
          />
          <select
            aria-label="Profile destination"
            value={pDest}
            onChange={(e) => setPDest(e.target.value)}
            className="h-8 rounded border border-border bg-background px-2"
          >
            {dests.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
          {pDest === "bigquery" ? (
            <div className="flex gap-1.5">
              <input
                aria-label="BigQuery Project ID"
                value={pBqProject}
                onChange={(e) => setPBqProject(e.target.value)}
                placeholder="GCP Project ID (e.g. my-gcp-project)"
                required
                className="h-8 w-1/2 rounded border border-border bg-background px-2"
              />
              <input
                aria-label="BigQuery Dataset ID"
                value={pBqDataset}
                onChange={(e) => setPBqDataset(e.target.value)}
                placeholder="Dataset ID (e.g. intek_pi_kpi)"
                required
                className="h-8 w-1/2 rounded border border-border bg-background px-2"
              />
            </div>
          ) : (
            <input
              aria-label="Destination target"
              value={pTarget}
              onChange={(e) => setPTarget(e.target.value)}
              placeholder={pDest.startsWith("local") ? "Optional local path" : "Sheet title"}
              className="h-8 rounded border border-border bg-background px-2"
            />
          )}
          <select
            aria-label="Profile anonymization"
            value={pAnon}
            onChange={(e) => setPAnon(e.target.value as "none" | "pseudonymize" | "anonymize")}
            className="h-8 rounded border border-border bg-background px-2"
          >
            <option value="none">Identifiers: As-is</option>
            <option value="pseudonymize">Pseudonymize</option>
            <option value="anonymize">Anonymize (strip)</option>
          </select>
          <Button
            type="submit"
            size="sm"
            disabled={!pName.trim() || (pDest === "bigquery" && (!pBqProject.trim() || !pBqDataset.trim())) || addProfile.isPending}
          >
            <Plus className="h-3.5 w-3.5" />
            Save profile
          </Button>
        </form>

        {profiles.length === 0 ? (
          <EmptyState title="No export profiles saved" description="Save a profile to attach it to scheduled recipes or reuse privacy settings." />
        ) : (
          <ul className="divide-y divide-border text-xs">
            {profiles.map((p) => (
              <li key={p.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5">
                <div>
                  <span className="font-semibold">{p.name}</span>{" "}
                  <span className="text-muted-foreground">
                    · {p.destination_id} · anonymize: {p.anonymize_mode}
                  </span>
                  {p.last_remote_url && (
                    <button
                      type="button"
                      onClick={() =>
                        void openExternalUrl(p.last_remote_url!).catch((e: Error) =>
                          toast.error("Could not open browser", e.message),
                        )
                      }
                      className="ml-2 inline-flex items-center gap-0.5 text-primary underline"
                    >
                      <ExternalLink className="h-3 w-3" /> Open remote
                    </button>
                  )}
                </div>
                <div className="flex items-center gap-1.5">
                  {p.last_remote_id && (
                    <Button size="sm" variant="outline" onClick={() => unpubProfile.mutate(p.id)}>
                      Unpublish
                    </Button>
                  )}
                  <Button size="icon" variant="ghost" onClick={() => delProfile.mutate(p.id)} aria-label={`Delete profile ${p.name}`}>
                    <Trash2 className="h-3.5 w-3.5" />
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Card>

      {/* Export Audit Log */}
      <Card>
        <CardTitle>Export audit log</CardTitle>
        {audit.length === 0 ? (
          <EmptyState title="No export activity yet" description="Every export, approval, rejection, unpublish, and disconnect is logged here without storing row data." />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-muted-foreground">
                <tr>
                  <th className="py-1.5 pr-3">Time</th>
                  <th className="py-1.5 pr-3">Action</th>
                  <th className="py-1.5 pr-3">Profile / Destination</th>
                  <th className="py-1.5 pr-3 text-right">Rows</th>
                  <th className="py-1.5 pr-3">Status</th>
                  <th className="py-1.5">Hash</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {audit.map((a) => (
                  <tr key={a.id}>
                    <td className="py-1.5 pr-3 text-muted-foreground">{new Date(a.ts).toLocaleString()}</td>
                    <td className="py-1.5 pr-3">{a.action}</td>
                    <td className="py-1.5 pr-3">
                      {a.profile_name} <span className="text-muted-foreground">({a.destination_id})</span>
                    </td>
                    <td className="py-1.5 pr-3 text-right tabular-nums">{a.row_count}</td>
                    <td className="py-1.5 pr-3">
                      <StatusPill tone={a.status === "published" || a.status === "exported" ? "ok" : a.status === "failed" ? "error" : "neutral"}>
                        {a.status}
                      </StatusPill>
                    </td>
                    <td className="py-1.5 font-mono text-[11px] text-muted-foreground">
                      {a.payload_hash ? `${a.payload_hash.slice(0, 12)}…` : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}
