import { NavLink } from "react-router-dom";
import { cn } from "@/lib/cn";
import { NAV_ITEMS } from "./nav";

export function Sidebar() {
  return (
    <nav aria-label="Main" className="flex h-full w-56 shrink-0 flex-col border-r border-border bg-sidebar">
      <div className="flex h-14 items-center gap-2 px-4 font-semibold">
        <span className="inline-block h-6 w-6 rounded-md bg-primary" aria-hidden />
        KPI Intelligence
      </div>
      <ul className="flex-1 space-y-0.5 overflow-y-auto px-2 py-2">
        {NAV_ITEMS.map(({ path, label, icon: Icon }) => (
          <li key={path}>
            <NavLink
              to={path}
              end={path === "/"}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors hover:bg-muted",
                  isActive ? "bg-muted font-medium text-foreground" : "text-muted-foreground",
                )
              }
            >
              <Icon className="h-4 w-4" aria-hidden />
              {label}
            </NavLink>
          </li>
        ))}
      </ul>
      <p className="px-4 py-3 text-xs text-muted-foreground">Local-first: your data stays on this PC.</p>
    </nav>
  );
}
