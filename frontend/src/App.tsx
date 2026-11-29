import { Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { NAV_ITEMS } from "@/components/layout/nav";
import { AutomationPage } from "@/pages/AutomationPage";
import { DashboardsPage } from "@/pages/DashboardsPage";
import { DataProcessingPage } from "@/pages/DataProcessingPage";
import { DocumentManagerPage } from "@/pages/DocumentManagerPage";
import { EmailManagerPage } from "@/pages/EmailManagerPage";
import { IntegrationsPage } from "@/pages/IntegrationsPage";
import { KpiAnalyticsPage } from "@/pages/KpiAnalyticsPage";
import { ReportsPage } from "@/pages/ReportsPage";
import { ComingSoonPage } from "@/pages/ComingSoonPage";
import { OverviewPage } from "@/pages/OverviewPage";
import { SettingsPage } from "@/pages/SettingsPage";

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<OverviewPage />} />
        <Route path="email" element={<EmailManagerPage />} />
        <Route path="documents" element={<DocumentManagerPage />} />
        <Route path="processing" element={<DataProcessingPage />} />
        <Route path="analytics" element={<KpiAnalyticsPage />} />
        <Route path="reports" element={<ReportsPage />} />
        <Route path="dashboards" element={<DashboardsPage />} />
        <Route path="automation" element={<AutomationPage />} />
        <Route path="integrations" element={<IntegrationsPage />} />
        <Route path="settings" element={<SettingsPage />} />
        {NAV_ITEMS.filter((n) => n.milestone).map((n) => (
          <Route key={n.path} path={n.path.slice(1)} element={<ComingSoonPage item={n} />} />
        ))}
        <Route path="*" element={<OverviewPage />} />
      </Route>
    </Routes>
  );
}
