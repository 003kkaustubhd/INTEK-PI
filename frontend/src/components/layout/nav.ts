import {
  Clock,
  FileSpreadsheet,
  FileText,
  LayoutDashboard,
  Mail,
  PieChart,
  Plug,
  Settings,
  TrendingUp,
  Workflow,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  path: string;
  label: string;
  icon: LucideIcon;
  /** Milestone that delivers the page; used in the empty state. */
  milestone?: string;
  blurb?: string;
}

// The ten sections required by GEMINI.md, in order.
export const NAV_ITEMS: NavItem[] = [
  { path: "/", label: "Overview", icon: LayoutDashboard },
  { path: "/email", label: "Email Manager", icon: Mail, milestone: "M6B", blurb: "Connect Gmail and import report attachments." },
  { path: "/documents", label: "Document Manager", icon: FileText, milestone: "M2", blurb: "Import and inspect CSV, Excel, Word, PDF and other files." },
  { path: "/processing", label: "Data Processing", icon: Workflow, milestone: "M3", blurb: "Map columns, clean, validate and consolidate data." },
  { path: "/analytics", label: "KPI Analytics", icon: TrendingUp, milestone: "M3", blurb: "Calculate and explore employee KPIs." },
  { path: "/reports", label: "Reports", icon: FileSpreadsheet, milestone: "M4", blurb: "Generate Excel, CSV and PDF reports." },
  { path: "/dashboards", label: "Dashboards", icon: PieChart, milestone: "M5", blurb: "Offline interactive dashboards." },
  { path: "/automation", label: "Automation", icon: Clock, milestone: "M7", blurb: "Recipes, schedules and triggers." },
  { path: "/integrations", label: "Integrations", icon: Plug, milestone: "M8A", blurb: "Export destinations such as Looker Studio." },
  { path: "/settings", label: "Settings", icon: Settings },
];
