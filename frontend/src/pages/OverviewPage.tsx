import { Link } from "react-router-dom";
import { Card, CardTitle } from "@/components/common/Card";
import { ErrorState, LoadingState, StatusPill } from "@/components/common/States";
import { useHealth, useOverview } from "@/hooks/useBackend";

function formatUptime(s: number) {
  if (s < 60) return `${Math.round(s)} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

export function OverviewPage() {
  const overview = useOverview();
  const health = useHealth();

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <section aria-label="Totals">
        {overview.isError ? (
          <ErrorState title="Could not load the overview" message={String(overview.error)} onRetry={() => overview.refetch()} />
        ) : !overview.data ? (
          <LoadingState />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
              {(
                [
                  ["Emails imported", overview.data.counters.emails_imported],
                  ["Files imported", overview.data.counters.files_imported],
                  ["Documents processed", overview.data.counters.documents_processed],
                  ["Reports generated", overview.data.counters.reports_generated],
                  ["Scheduled jobs", overview.data.counters.scheduled_jobs],
                ] as const
              ).map(([label, value]) => (
                <Card key={label}>
                  <p className="text-sm text-muted-foreground">{label}</p>
                  <p className="mt-1 text-3xl font-semibold tabular-nums">{value}</p>
                </Card>
              ))}
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              Live counts from your local SQLite database.
            </p>
          </>
        )}
      </section>

      <section aria-label="System status" className="grid gap-4 md:grid-cols-3">
        <Card>
          <CardTitle>Backend health</CardTitle>
          {health.isError ? (
            <StatusPill tone="error">Unreachable</StatusPill>
          ) : !health.data ? (
            <LoadingState label="Checking…" />
          ) : (
            <div className="space-y-1 text-sm">
              <StatusPill tone={health.data.status === "ok" ? "ok" : "warn"}>
                {health.data.status === "ok" ? "Healthy" : "Degraded"}
              </StatusPill>
              <p className="pt-2 text-muted-foreground">Version {health.data.version}</p>
              <p className="text-muted-foreground">Up {formatUptime(health.data.uptime_seconds)}</p>
            </div>
          )}
        </Card>

        <Card>
          <CardTitle>Database</CardTitle>
          {!health.data ? (
            health.isError ? <StatusPill tone="error">Unavailable</StatusPill> : <LoadingState label="Checking…" />
          ) : (
            <div className="space-y-1 text-sm">
              <StatusPill tone={health.data.database.ok ? "ok" : "error"}>
                {health.data.database.ok ? "Initialized" : "Problem"}
              </StatusPill>
              <p className="pt-2 text-muted-foreground">Journal mode: {health.data.database.journal_mode.toUpperCase()}</p>
              <p className="text-muted-foreground">Schema version {health.data.database.schema_version}</p>
            </div>
          )}
        </Card>

        <Card>
          <CardTitle>Gmail connection</CardTitle>
          {overview.data?.gmail.status === "connected" ? (
            <>
              <StatusPill tone="ok">Connected</StatusPill>
              <p className="pt-2 text-sm text-muted-foreground">
                Read-only Gmail API connected. Manage search and attachments in{" "}
                <Link to="/email" className="underline">
                  Email Manager
                </Link>
                .
              </p>
            </>
          ) : overview.data?.gmail.status === "needs_reauth" ? (
            <>
              <StatusPill tone="warn">Needs re-auth</StatusPill>
              <p className="pt-2 text-sm text-muted-foreground">
                Gmail access expired or was revoked. Reconnect in{" "}
                <Link to="/email" className="underline">
                  Email Manager
                </Link>
                .
              </p>
            </>
          ) : (
            <>
              <StatusPill tone="neutral">Not configured</StatusPill>
              <p className="pt-2 text-sm text-muted-foreground">
                Nothing contacts the internet until you connect an account in{" "}
                <Link to="/email" className="underline">
                  Email Manager
                </Link>
                .
              </p>
            </>
          )}
          {overview.data?.offline_mode && <p className="pt-2 text-sm font-medium">Offline mode is ON.</p>}
        </Card>
      </section>

      <section aria-label="Recent activity">
        <Card>
          <CardTitle>Recent activity</CardTitle>
          {!overview.data ? (
            <LoadingState />
          ) : overview.data.recent_activity.length === 0 ? (
            <p className="text-sm text-muted-foreground">No activity yet.</p>
          ) : (
            <ul className="divide-y divide-border text-sm">
              {overview.data.recent_activity.map((a, i) => (
                <li key={`${a.ts}-${i}`} className="flex justify-between gap-4 py-2">
                  <span>{a.message}</span>
                  <time className="shrink-0 text-muted-foreground" dateTime={a.ts}>
                    {new Date(a.ts).toLocaleString()}
                  </time>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </section>
    </div>
  );
}
