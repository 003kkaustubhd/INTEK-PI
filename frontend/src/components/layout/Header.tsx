import { Moon, Sun } from "lucide-react";
import { useLocation } from "react-router-dom";
import { Button } from "@/components/common/Button";
import { StatusPill } from "@/components/common/States";
import { useBackendStatus, useHealth } from "@/hooks/useBackend";
import { resolveDark, useThemeStore } from "@/stores/themeStore";
import { NAV_ITEMS } from "./nav";

function BackendBadge() {
  const status = useBackendStatus();
  const health = useHealth();
  const s = status.data?.state;
  if (s === "failed" || status.isError) return <StatusPill tone="error">Backend: stopped</StatusPill>;
  if (s !== "ready") return <StatusPill tone="neutral">Backend: starting…</StatusPill>;
  if (health.isError) return <StatusPill tone="error">Backend: unreachable</StatusPill>;
  if (health.data?.status === "degraded") return <StatusPill tone="warn">Backend: degraded</StatusPill>;
  if (health.data) return <StatusPill tone="ok">Backend: healthy</StatusPill>;
  return <StatusPill tone="neutral">Backend: checking…</StatusPill>;
}

export function Header() {
  const { pathname } = useLocation();
  const title = NAV_ITEMS.find((n) => (n.path === "/" ? pathname === "/" : pathname.startsWith(n.path)))?.label ?? "";
  const { mode, setMode } = useThemeStore();
  const dark = resolveDark(mode);
  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-border px-6">
      <h1 className="text-base font-semibold">{title}</h1>
      <div className="flex items-center gap-3">
        <BackendBadge />
        <Button
          variant="ghost"
          size="icon"
          aria-label={dark ? "Switch to light mode" : "Switch to dark mode"}
          onClick={() => setMode(dark ? "light" : "dark")}
        >
          {dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
        </Button>
      </div>
    </header>
  );
}
