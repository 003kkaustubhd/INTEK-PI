import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, KeyRound, Link2, LogOut, Mail, Paperclip, Play, Search, ShieldAlert } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { EmptyState, ErrorState, LoadingState, StatusPill } from "@/components/common/States";
import { useBackendReady } from "@/hooks/useBackend";
import {
  connectGmail,
  disconnectGmail,
  downloadGmailAttachments,
  fetchGmailHistory,
  fetchGmailStatus,
  ingestGmailDownload,
  saveGmailClientConfig,
  searchGmail,
  type GmailAttachmentInfo,
  type GmailMessage,
} from "@/services/api";
import { toast } from "@/stores/toastStore";
import { CompanyEmailPanel } from "./CompanyEmailPanel";

function formatSize(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function downloadTone(status: string): "ok" | "warn" | "error" | "neutral" {
  if (status === "imported" || status === "downloaded") return "ok";
  if (status === "failed" || status === "rejected") return "error";
  if (status === "duplicate") return "neutral";
  return "warn";
}

interface SelectedAttachment {
  msg: GmailMessage;
  att: GmailAttachmentInfo;
}

export function EmailManagerPage() {
  const { ready } = useBackendReady();
  const qc = useQueryClient();

  const [providerTab, setProviderTab] = useState<"gmail" | "microsoft365" | "imap">("gmail");
  const [showClientSetup, setShowClientSetup] = useState(false);
  const [clientJson, setClientJson] = useState("");

  // Search form state
  const [sender, setSender] = useState("");
  const [subject, setSubject] = useState("");
  const [keywords, setKeywords] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [filename, setFilename] = useState("");
  const [rawQuery, setRawQuery] = useState("");
  const [hasAttachment, setHasAttachment] = useState(true);
  const [autoIngest, setAutoIngest] = useState(true);

  const [messages, setMessages] = useState<GmailMessage[]>([]);
  const [executedQuery, setExecutedQuery] = useState<string | null>(null);
  const [nextPageToken, setNextPageToken] = useState<string | null>(null);
  const [selected, setSelected] = useState<Record<string, SelectedAttachment>>({});

  const statusQuery = useQuery({
    queryKey: ["gmail-status"],
    queryFn: fetchGmailStatus,
    enabled: ready,
    retry: false,
  });

  const historyQuery = useQuery({
    queryKey: ["gmail-history"],
    queryFn: fetchGmailHistory,
    enabled: ready,
    retry: false,
  });

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["gmail-status"] });
    void qc.invalidateQueries({ queryKey: ["gmail-history"] });
    void qc.invalidateQueries({ queryKey: ["imports"] });
    void qc.invalidateQueries({ queryKey: ["overview"] });
  };

  const saveConfig = useMutation({
    mutationFn: saveGmailClientConfig,
    onSuccess: () => {
      setClientJson("");
      setShowClientSetup(false);
      invalidate();
      toast.success("OAuth client saved", "Stored securely in your OS credential manager.");
    },
    onError: (e) => toast.error("Invalid OAuth client JSON", e instanceof Error ? e.message : String(e)),
  });

  const connect = useMutation({
    mutationFn: connectGmail,
    onSuccess: (st) => {
      invalidate();
      toast.success("Gmail connected (read-only)", st.account_email ?? undefined);
    },
    onError: (e) => toast.error("Could not connect Gmail", e instanceof Error ? e.message : String(e)),
  });

  const disconnect = useMutation({
    mutationFn: () => disconnectGmail(false),
    onSuccess: () => {
      setMessages([]);
      setNextPageToken(null);
      setSelected({});
      invalidate();
      toast.info("Gmail disconnected", "Token revoked and local credentials deleted.");
    },
    onError: (e) => toast.error("Disconnect failed", e instanceof Error ? e.message : String(e)),
  });

  const searchMut = useMutation({
    mutationFn: (pageToken: string | null) =>
      searchGmail({
        sender: sender || undefined,
        subject: subject || undefined,
        keywords: keywords || undefined,
        date_from: dateFrom || undefined,
        date_to: dateTo || undefined,
        filename: filename || undefined,
        raw_query: rawQuery || undefined,
        has_attachment: hasAttachment,
        page_token: pageToken,
      }),
    onSuccess: (res, pageToken) => {
      setExecutedQuery(res.query);
      setNextPageToken(res.next_page_token);
      setMessages((prev) => (pageToken ? [...prev, ...res.messages] : res.messages));
      if (!pageToken) setSelected({});
    },
    onError: (e) => {
      void qc.invalidateQueries({ queryKey: ["gmail-status"] });
      toast.error("Gmail search failed", e instanceof Error ? e.message : String(e));
    },
  });

  const downloadMut = useMutation({
    mutationFn: (items: SelectedAttachment[]) =>
      downloadGmailAttachments({
        items: items.map(({ msg, att }) => ({
          message_id: msg.message_id,
          attachment_id: att.attachment_id,
          filename: att.filename,
          mime_type: att.mime_type,
          size_bytes: att.size_bytes,
          thread_id: msg.thread_id,
          sender: msg.sender,
          subject: msg.subject,
          received_at: msg.received_at,
        })),
        auto_ingest: autoIngest,
      }),
    onSuccess: (rows) => {
      setSelected({});
      invalidate();
      const imported = rows.filter((r) => r.status === "imported" || r.status === "downloaded").length;
      const dups = rows.filter((r) => r.status === "duplicate").length;
      const failed = rows.filter((r) => r.status === "failed" || r.status === "rejected").length;
      toast.success("Attachment download complete", `${imported} saved · ${dups} duplicate · ${failed} failed/rejected`);
    },
    onError: (e) => {
      void qc.invalidateQueries({ queryKey: ["gmail-status"] });
      toast.error("Download failed", e instanceof Error ? e.message : String(e));
    },
  });

  const ingestMut = useMutation({
    mutationFn: ingestGmailDownload,
    onSuccess: (r) => {
      invalidate();
      toast.success(`Ingested ${r.filename}`, `Status: ${r.status}`);
    },
    onError: (e) => toast.error("Ingest failed", e instanceof Error ? e.message : String(e)),
  });

  function onSaveConfig(e: FormEvent) {
    e.preventDefault();
    if (!clientJson.trim()) return;
    saveConfig.mutate(clientJson);
  }

  function onSearchSubmit(e: FormEvent) {
    e.preventDefault();
    searchMut.mutate(null);
  }

  function toggleSelect(msg: GmailMessage, att: GmailAttachmentInfo) {
    const k = `${msg.message_id}::${att.attachment_id}`;
    setSelected((prev) => {
      if (prev[k]) {
        const next = { ...prev };
        delete next[k];
        return next;
      }
      return { ...prev, [k]: { msg, att } };
    });
  }

  if (statusQuery.isLoading) return <LoadingState label="Checking Gmail connection…" />;
  if (statusQuery.isError) {
    return (
      <ErrorState
        title="Could not load Gmail status"
        message={statusQuery.error.message}
        onRetry={() => void statusQuery.refetch()}
      />
    );
  }

  const st = statusQuery.data;
  const isConnected = st?.status === "connected";
  const isOffline = Boolean(st?.offline_mode);
  const selectedList = Object.values(selected);
  const history = historyQuery.data ?? [];

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Pluggable Email Provider Tabs (v1.1) */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-border pb-2" role="tablist" aria-label="Email providers">
        <Button
          role="tab"
          aria-selected={providerTab === "gmail"}
          size="sm"
          variant={providerTab === "gmail" ? "default" : "ghost"}
          onClick={() => setProviderTab("gmail")}
        >
          Gmail / Google Workspace
        </Button>
        <Button
          role="tab"
          aria-selected={providerTab === "microsoft365"}
          size="sm"
          variant={providerTab === "microsoft365" ? "default" : "ghost"}
          onClick={() => setProviderTab("microsoft365")}
        >
          Microsoft 365 / Outlook
        </Button>
        <Button
          role="tab"
          aria-selected={providerTab === "imap"}
          size="sm"
          variant={providerTab === "imap" ? "default" : "ghost"}
          onClick={() => setProviderTab("imap")}
        >
          Other Company Email (IMAP)
        </Button>
      </div>

      {providerTab !== "gmail" ? (
        <CompanyEmailPanel mode={providerTab} />
      ) : (
      <>
      {/* Connection Status & BYO OAuth Client Setup */}
      <Card data-testid="gmail-connection-card">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <Mail className="h-4 w-4 text-muted-foreground" />
              <CardTitle>Gmail Connection (Read-Only)</CardTitle>
              {st?.status === "connected" ? (
                <StatusPill tone="ok">Connected</StatusPill>
              ) : st?.status === "needs_reauth" ? (
                <StatusPill tone="warn">Needs re-auth</StatusPill>
              ) : (
                <StatusPill tone="neutral">Not connected</StatusPill>
              )}
            </div>
            <p className="mt-1 text-xs text-muted-foreground">
              {st?.status === "connected"
                ? `Connected as ${st.account_email ?? "Gmail account"} · Scope: gmail.readonly (inbound read-only, tokens in OS keyring).`
                : st?.status === "needs_reauth"
                  ? (st.reauth_reason ?? "Access expired or was revoked. Reconnect Gmail to continue.")
                  : "Inactive until you connect an account. Uses the official Gmail API with loopback PKCE and OS credential manager."}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setShowClientSetup((v) => !v)}
            >
              <KeyRound className="h-3.5 w-3.5" />
              {st?.has_client_config ? "Advanced: Custom OAuth JSON" : "Configure OAuth client"}
            </Button>
            {!isConnected ? (
              <Button
                type="button"
                size="sm"
                onClick={() => connect.mutate()}
                disabled={!st?.has_client_config || isOffline || connect.isPending}
              >
                <Link2 className="h-3.5 w-3.5" />
                {connect.isPending ? "Waiting for browser…" : st?.status === "needs_reauth" ? "Reconnect Google" : "Sign in with Google"}
              </Button>
            ) : (
              <ConfirmDialog
                trigger={
                  <Button type="button" variant="outline" size="sm">
                    <LogOut className="h-3.5 w-3.5" />
                    Disconnect
                  </Button>
                }
                title="Disconnect Gmail?"
                description="Revokes your OAuth token with Google and deletes stored Gmail tokens from the OS credential manager. Previously downloaded files stay intact."
                confirmLabel="Disconnect"
                onConfirm={() => disconnect.mutate()}
              />
            )}
          </div>
        </div>

        {isOffline && (
          <div className="mt-3 flex items-center gap-2 rounded-md border border-warning/40 bg-warning/10 p-2.5 text-xs">
            <ShieldAlert className="h-4 w-4 shrink-0" />
            <span>
              <strong>Offline mode is ON.</strong> All Gmail network requests are blocked. Turn off Offline mode in Settings to connect or search Gmail.
            </span>
          </div>
        )}

        {(showClientSetup || !st?.has_client_config) && (
          <form onSubmit={onSaveConfig} className="mt-4 space-y-2 rounded-md border border-border bg-muted/20 p-3">
            <p className="text-xs font-medium">Google Cloud Desktop OAuth Client JSON (BYO Client)</p>
            <p className="text-xs text-muted-foreground">
              Paste the JSON downloaded from Google Cloud Console (Credentials &rarr; OAuth 2.0 Client ID &rarr; Desktop app). Stored locally in your OS credential manager and never committed to Git.
            </p>
            <textarea
              aria-label="OAuth client JSON"
              rows={4}
              value={clientJson}
              onChange={(e) => setClientJson(e.target.value)}
              placeholder='{"installed":{"client_id":"...","auth_uri":"https://accounts.google.com/o/oauth2/auth","token_uri":"https://oauth2.googleapis.com/token"}}'
              className="w-full rounded-md border border-border bg-background p-2 font-mono text-xs"
            />
            <div className="flex justify-end gap-2">
              {st?.has_client_config && (
                <Button type="button" variant="ghost" size="sm" onClick={() => setShowClientSetup(false)}>
                  Cancel
                </Button>
              )}
              <Button type="submit" size="sm" disabled={!clientJson.trim() || saveConfig.isPending}>
                {saveConfig.isPending ? "Saving…" : "Save OAuth client"}
              </Button>
            </div>
          </form>
        )}
      </Card>

      {/* Search Form */}
      <Card>
        <CardTitle>Search Gmail for KPI attachments</CardTitle>
        <form onSubmit={onSearchSubmit} className="space-y-3">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="text-xs">
              <span className="text-muted-foreground">Sender</span>
              <input
                aria-label="Sender"
                value={sender}
                onChange={(e) => setSender(e.target.value)}
                placeholder="hr@company.com"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
            <label className="text-xs">
              <span className="text-muted-foreground">Subject</span>
              <input
                aria-label="Subject"
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                placeholder="Monthly KPI Report"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
            <label className="text-xs">
              <span className="text-muted-foreground">Filename filter</span>
              <input
                aria-label="Filename filter"
                value={filename}
                onChange={(e) => setFilename(e.target.value)}
                placeholder="kpi_*.xlsx"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
            <label className="text-xs">
              <span className="text-muted-foreground">Keywords</span>
              <input
                aria-label="Keywords"
                value={keywords}
                onChange={(e) => setKeywords(e.target.value)}
                placeholder="Q1 performance"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
            <label className="text-xs">
              <span className="text-muted-foreground">From date</span>
              <input
                aria-label="From date"
                type="date"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
            <label className="text-xs">
              <span className="text-muted-foreground">To date</span>
              <input
                aria-label="To date"
                type="date"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
              />
            </label>
          </div>

          <div className="flex flex-wrap items-end gap-3">
            <label className="min-w-[240px] flex-1 text-xs">
              <span className="text-muted-foreground">Raw Gmail query (optional)</span>
              <input
                aria-label="Raw Gmail query"
                value={rawQuery}
                onChange={(e) => setRawQuery(e.target.value)}
                placeholder="label:kpi-reports newer_than:30d"
                className="mt-1 h-8 w-full rounded-md border border-border bg-background px-2 font-mono text-xs"
              />
            </label>
            <label className="flex items-center gap-1.5 pb-1.5 text-xs">
              <input
                type="checkbox"
                checked={hasAttachment}
                onChange={(e) => setHasAttachment(e.target.checked)}
              />
              Has attachment
            </label>
            <Button type="submit" size="sm" disabled={!isConnected || isOffline || searchMut.isPending}>
              <Search className="h-3.5 w-3.5" />
              {searchMut.isPending ? "Searching…" : "Search Gmail"}
            </Button>
          </div>
        </form>

        {/* Search Results & Attachment Discovery */}
        {executedQuery !== null && (
          <div className="mt-4 space-y-3 border-t border-border pt-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs text-muted-foreground">
                Query: <code className="rounded bg-muted px-1 py-0.5">{executedQuery || "(all mail)"}</code> · {messages.length} message(s) loaded
              </p>
              <div className="flex items-center gap-3">
                <label className="flex items-center gap-1.5 text-xs">
                  <input
                    type="checkbox"
                    checked={autoIngest}
                    onChange={(e) => setAutoIngest(e.target.checked)}
                  />
                  Auto-ingest into Document Manager
                </label>
                <Button
                  type="button"
                  size="sm"
                  onClick={() => downloadMut.mutate(selectedList)}
                  disabled={selectedList.length === 0 || downloadMut.isPending || isOffline}
                >
                  <Download className="h-3.5 w-3.5" />
                  {downloadMut.isPending ? "Downloading…" : `Download selected (${selectedList.length})`}
                </Button>
              </div>
            </div>

            {messages.length === 0 ? (
              <EmptyState title="No matching messages" description="Try broadening your sender, date range, or filename filters." />
            ) : (
              <ul className="divide-y divide-border text-xs">
                {messages.map((msg) => (
                  <li key={msg.message_id} className="space-y-2 py-3">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <span className="font-medium">{msg.subject}</span>
                      <span className="text-muted-foreground">{msg.received_at}</span>
                    </div>
                    <p className="text-muted-foreground">From: {msg.sender}</p>
                    {msg.attachments.length === 0 ? (
                      <p className="italic text-muted-foreground">No downloadable attachments</p>
                    ) : (
                      <div className="space-y-1 pl-2">
                        {msg.attachments.map((att) => {
                          const key = `${msg.message_id}::${att.attachment_id}`;
                          const checked = Boolean(selected[key]);
                          return (
                            <div
                              key={key}
                              className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-muted/20 px-2.5 py-1.5"
                            >
                              <label className="flex items-center gap-2">
                                <input
                                  type="checkbox"
                                  disabled={!att.supported}
                                  checked={checked}
                                  onChange={() => toggleSelect(msg, att)}
                                  aria-label={`Select ${att.filename}`}
                                />
                                <Paperclip className="h-3.5 w-3.5 text-muted-foreground" />
                                <span className="font-medium">{att.filename}</span>
                                <span className="text-muted-foreground">
                                  {att.mime_type} · {formatSize(att.size_bytes)}
                                </span>
                                {!att.supported && <StatusPill tone="error">Unsupported type</StatusPill>}
                              </label>
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                disabled={!att.supported || downloadMut.isPending || isOffline}
                                onClick={() => downloadMut.mutate([{ msg, att }])}
                                aria-label={`Download ${att.filename}`}
                              >
                                <Download className="h-3 w-3" />
                                Download
                              </Button>
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}

            {nextPageToken && (
              <div className="flex justify-center pt-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => searchMut.mutate(nextPageToken)}
                  disabled={searchMut.isPending}
                >
                  {searchMut.isPending ? "Loading…" : "Load next page"}
                </Button>
              </div>
            )}
          </div>
        )}
      </Card>

      {/* Processing History Table */}
      <Card>
        <CardTitle>Gmail attachment history</CardTitle>
        {historyQuery.isError ? (
          <ErrorState title="Could not load Gmail history" message={historyQuery.error.message} onRetry={() => historyQuery.refetch()} />
        ) : historyQuery.isLoading ? (
          <LoadingState label="Loading download history…" />
        ) : history.length === 0 ? (
          <EmptyState
            title="No Gmail attachments downloaded yet"
            description="Search your mailbox and download KPI attachments above; hashes and statuses are tracked here."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-border text-muted-foreground">
                <tr>
                  <th className="py-2 pr-3">Attachment</th>
                  <th className="py-2 pr-3">Message ID</th>
                  <th className="py-2 pr-3">SHA-256</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">Notes / Error</th>
                  <th className="py-2 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {history.map((h) => (
                  <tr key={h.id}>
                    <td className="py-2 pr-3">
                      <span className="block font-medium">{h.filename}</span>
                      <span className="text-[11px] text-muted-foreground">{formatSize(h.size_bytes)}</span>
                    </td>
                    <td className="py-2 pr-3 font-mono text-[11px] text-muted-foreground">{h.message_id}</td>
                    <td className="py-2 pr-3 font-mono text-[11px] text-muted-foreground">
                      {h.sha256 ? `${h.sha256.slice(0, 12)}…` : "—"}
                    </td>
                    <td className="py-2 pr-3">
                      <StatusPill tone={downloadTone(h.status)}>{h.status}</StatusPill>
                    </td>
                    <td className="py-2 pr-3 text-muted-foreground">{h.error_message ?? "—"}</td>
                    <td className="py-2 text-right">
                      {h.status === "downloaded" && (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => ingestMut.mutate(h.id)}
                          disabled={ingestMut.isPending}
                          aria-label={`Ingest ${h.filename}`}
                        >
                          <Play className="h-3 w-3" />
                          Ingest
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      </>
      )}
    </div>
  );
}
