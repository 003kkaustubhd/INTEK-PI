import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Link2, LogOut, Mail, Search } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/common/Button";
import { Card, CardTitle } from "@/components/common/Card";
import { EmptyState, StatusPill } from "@/components/common/States";
import { useBackendReady } from "@/hooks/useBackend";
import {
  connectImapSource,
  connectMicrosoftSource,
  disconnectImapSource,
  disconnectMicrosoftSource,
  downloadImapAttachments,
  downloadMicrosoftAttachments,
  fetchEmailSourcesStatus,
  saveMicrosoftConfig,
  searchImapSource,
  searchMicrosoftSource,
  type GenericEmailSearch,
} from "@/services/api";
import { toast } from "@/stores/toastStore";

export function CompanyEmailPanel({ mode }: { mode: "microsoft365" | "imap" }) {
  const { ready } = useBackendReady();
  const qc = useQueryClient();

  const statusQ = useQuery({
    queryKey: ["email-sources-status"],
    queryFn: fetchEmailSourcesStatus,
    enabled: ready,
    retry: false,
  });

  // Microsoft 365 config state
  const [msClientId, setMsClientId] = useState("");
  const [msTenantId, setMsTenantId] = useState("common");

  // IMAP connection state
  const [imapHost, setImapHost] = useState("");
  const [imapPort, setImapPort] = useState(993);
  const [imapEmail, setImapEmail] = useState("");
  const [imapPass, setImapPass] = useState("");
  const [imapMailbox, setImapMailbox] = useState("INBOX");

  // Shared search state
  const [sender, setSender] = useState("");
  const [subject, setSubject] = useState("");
  const [results, setResults] = useState<GenericEmailSearch | null>(null);

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["email-sources-status"] });
    void qc.invalidateQueries({ queryKey: ["imports"] });
    void qc.invalidateQueries({ queryKey: ["overview"] });
  };

  const saveMsCfg = useMutation({
    mutationFn: () => saveMicrosoftConfig({ client_id: msClientId.trim(), tenant_id: msTenantId.trim() || "common" }),
    onSuccess: () => {
      setMsClientId("");
      invalidate();
      toast.success("Microsoft 365 app config saved");
    },
    onError: (e) => toast.error("Could not save config", e instanceof Error ? e.message : String(e)),
  });

  const connectMs = useMutation({
    mutationFn: connectMicrosoftSource,
    onSuccess: () => {
      invalidate();
      toast.success("Microsoft 365 connected (read-only Mail.Read)");
    },
    onError: (e) => toast.error("Sign-in failed", e instanceof Error ? e.message : String(e)),
  });

  const disconnectMs = useMutation({
    mutationFn: disconnectMicrosoftSource,
    onSuccess: () => {
      setResults(null);
      invalidate();
      toast.info("Microsoft 365 disconnected");
    },
  });

  const connectImap = useMutation({
    mutationFn: () =>
      connectImapSource({
        host: imapHost.trim(),
        port: imapPort,
        email: imapEmail.trim(),
        app_password: imapPass,
        mailbox: imapMailbox.trim() || "INBOX",
      }),
    onSuccess: () => {
      setImapPass("");
      invalidate();
      toast.success("Read-only IMAP connected", "Credentials stored securely in your OS credential manager.");
    },
    onError: (e) => toast.error("IMAP connection failed", e instanceof Error ? e.message : String(e)),
  });

  const disconnectImap = useMutation({
    mutationFn: disconnectImapSource,
    onSuccess: () => {
      setResults(null);
      invalidate();
      toast.info("IMAP account disconnected");
    },
  });

  const searchMut = useMutation({
    mutationFn: () =>
      mode === "microsoft365"
        ? searchMicrosoftSource({ sender: sender.trim() || undefined, subject: subject.trim() || undefined })
        : searchImapSource({ sender: sender.trim() || undefined, subject: subject.trim() || undefined }),
    onSuccess: (res) => setResults(res),
    onError: (e) => toast.error("Search failed", e instanceof Error ? e.message : String(e)),
  });

  const dlMut = useMutation({
    mutationFn: (targets: Record<string, string>[]) =>
      mode === "microsoft365"
        ? downloadMicrosoftAttachments({ targets, auto_ingest: true })
        : downloadImapAttachments({ targets, auto_ingest: true }),
    onSuccess: (res) => {
      invalidate();
      toast.success("Attachment imported", `Processed ${res.length} attachment(s) locally.`);
    },
    onError: (e) => toast.error("Download failed", e instanceof Error ? e.message : String(e)),
  });

  const st = statusQ.data;
  const offline = st?.offline_mode ?? false;
  const isConnected = mode === "microsoft365" ? Boolean(st?.microsoft365.connected) : Boolean(st?.imap.connected);

  function onSearch(e: FormEvent) {
    e.preventDefault();
    searchMut.mutate();
  }

  return (
    <div className="space-y-5">
      {mode === "microsoft365" ? (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 text-muted-foreground" />
                <CardTitle>Microsoft 365 / Outlook (Read-Only Graph API)</CardTitle>
                <StatusPill tone={isConnected ? "ok" : "neutral"}>
                  {isConnected ? `Connected (${st?.microsoft365.account_email ?? "account"})` : "Not connected"}
                </StatusPill>
              </div>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Uses OAuth 2.0 + PKCE with read-only <code className="font-mono">Mail.Read</code> scope. Tokens live in your OS credential manager.
              </p>
            </div>
            <div className="flex items-center gap-2">
              {!isConnected ? (
                <Button
                  size="sm"
                  onClick={() => connectMs.mutate()}
                  disabled={!st?.microsoft365.has_client_config || offline || connectMs.isPending}
                >
                  <Link2 className="h-3.5 w-3.5" />
                  Sign in with Microsoft
                </Button>
              ) : (
                <Button variant="outline" size="sm" onClick={() => disconnectMs.mutate()} disabled={disconnectMs.isPending}>
                  <LogOut className="h-3.5 w-3.5" />
                  Disconnect
                </Button>
              )}
            </div>
          </div>

          {!isConnected && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (msClientId.trim()) saveMsCfg.mutate();
              }}
              className="mt-3 grid grid-cols-1 gap-2 rounded-md border border-border bg-muted/20 p-3 text-xs sm:grid-cols-3"
            >
              <input
                aria-label="Microsoft Entra Client ID"
                value={msClientId}
                onChange={(e) => setMsClientId(e.target.value)}
                placeholder="Microsoft Entra Application (client) ID"
                className="h-8 rounded border border-border bg-background px-2 font-mono"
              />
              <input
                aria-label="Microsoft Tenant ID"
                value={msTenantId}
                onChange={(e) => setMsTenantId(e.target.value)}
                placeholder="Tenant ID (default: common)"
                className="h-8 rounded border border-border bg-background px-2 font-mono"
              />
              <Button type="submit" size="sm" variant="outline" disabled={!msClientId.trim() || saveMsCfg.isPending}>
                Save Microsoft App ID
              </Button>
            </form>
          )}
        </Card>
      ) : (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 text-muted-foreground" />
                <CardTitle>Other Company Email (Read-Only IMAP over TLS)</CardTitle>
                <StatusPill tone={isConnected ? "ok" : "neutral"}>
                  {isConnected ? `Connected (${st?.imap.account_email} · ${st?.imap.host})` : "Not connected"}
                </StatusPill>
              </div>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Universal fallback for Zoho, Fastmail, Yahoo, cPanel, or private company mail servers. Opens folders in strict read-only{" "}
                <code className="font-mono">EXAMINE</code> mode — never modifies or marks mail as read.
              </p>
            </div>
            {isConnected && (
              <Button variant="outline" size="sm" onClick={() => disconnectImap.mutate()} disabled={disconnectImap.isPending}>
                <LogOut className="h-3.5 w-3.5" />
                Disconnect
              </Button>
            )}
          </div>

          {!isConnected && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                connectImap.mutate();
              }}
              className="mt-3 grid grid-cols-1 gap-2 rounded-md border border-border bg-muted/20 p-3 text-xs sm:grid-cols-3"
            >
              <input
                aria-label="IMAP host"
                value={imapHost}
                onChange={(e) => setImapHost(e.target.value)}
                placeholder="IMAP server (e.g. imap.zoho.com)"
                required
                className="h-8 rounded border border-border bg-background px-2 font-mono"
              />
              <input
                aria-label="IMAP port"
                type="number"
                value={imapPort}
                onChange={(e) => setImapPort(Number(e.target.value) || 993)}
                placeholder="993"
                className="h-8 rounded border border-border bg-background px-2 font-mono"
              />
              <input
                aria-label="IMAP mailbox"
                value={imapMailbox}
                onChange={(e) => setImapMailbox(e.target.value)}
                placeholder="INBOX"
                className="h-8 rounded border border-border bg-background px-2"
              />
              <input
                aria-label="Company email address"
                type="email"
                value={imapEmail}
                onChange={(e) => setImapEmail(e.target.value)}
                placeholder="you@company.com"
                required
                className="h-8 rounded border border-border bg-background px-2"
              />
              <input
                aria-label="IMAP app password"
                type="password"
                value={imapPass}
                onChange={(e) => setImapPass(e.target.value)}
                placeholder="App password (stored in OS keyring)"
                required
                className="h-8 rounded border border-border bg-background px-2"
              />
              <Button type="submit" size="sm" disabled={offline || connectImap.isPending}>
                <Link2 className="h-3.5 w-3.5" />
                {connectImap.isPending ? "Testing TLS…" : "Connect (Read-Only)"}
              </Button>
            </form>
          )}
        </Card>
      )}

      {isConnected && (
        <Card>
          <CardTitle>Search attachments</CardTitle>
          <form onSubmit={onSearch} className="mb-4 flex flex-wrap gap-2 text-xs">
            <input
              aria-label="Sender filter"
              value={sender}
              onChange={(e) => setSender(e.target.value)}
              placeholder="Sender email (optional)"
              className="h-8 min-w-[180px] flex-1 rounded border border-border bg-background px-2"
            />
            <input
              aria-label="Subject filter"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              placeholder="Subject keyword (optional)"
              className="h-8 min-w-[180px] flex-1 rounded border border-border bg-background px-2"
            />
            <Button type="submit" size="sm" disabled={offline || searchMut.isPending}>
              <Search className="h-3.5 w-3.5" />
              {searchMut.isPending ? "Searching…" : "Search"}
            </Button>
          </form>

          {!results ? (
            <EmptyState title="Search your mailbox" description="Enter an optional sender or subject filter to find KPI attachments." />
          ) : results.messages.length === 0 ? (
            <EmptyState title="No matching attachments" description="Try broadening your sender or subject filter." />
          ) : (
            <ul className="divide-y divide-border text-xs">
              {results.messages.map((m) => (
                <li key={m.message_id} className="py-2.5">
                  <div className="font-medium">{m.subject || "(No subject)"}</div>
                  <div className="text-muted-foreground">
                    From: {m.sender} · {m.received_at}
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-2">
                    {m.attachments.map((att) => (
                      <div key={att.attachment_id} className="flex items-center gap-2 rounded border border-border px-2 py-1">
                        <span className="font-mono">{att.filename}</span>
                        <span className="text-muted-foreground">({Math.max(1, Math.round(att.size_bytes / 1024))} KB)</span>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={!att.supported || offline || dlMut.isPending}
                          onClick={() =>
                            dlMut.mutate([
                              {
                                message_id: m.message_id,
                                attachment_id: att.attachment_id,
                                filename: att.filename,
                                sender: m.sender,
                                subject: m.subject,
                                received_at: m.received_at,
                              },
                            ])
                          }
                        >
                          <Download className="h-3 w-3" />
                          Import
                        </Button>
                      </div>
                    ))}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
    </div>
  );
}
