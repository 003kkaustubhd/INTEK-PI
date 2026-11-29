import { Route, Routes } from "react-router-dom";
import { AppShell } from "@/components/layout/AppShell";
import { NAV_ITEMS } from "@/components/layout/nav";
import { DocumentManagerPage } from "@/pages/DocumentManagerPage";
import { ComingSoonPage } from "@/pages/ComingSoonPage";
import { OverviewPage } from "@/pages/OverviewPage";
import { SettingsPage } from "@/pages/SettingsPage";

export function App() {
  return (
    <Routes>
      <Route element={<AppShell />}>
        <Route index element={<OverviewPage />} />
        <Route path="documents" element={<DocumentManagerPage />} />
        <Route path="settings" element={<SettingsPage />} />
        {NAV_ITEMS.filter((n) => n.milestone).map((n) => (
          <Route key={n.path} path={n.path.slice(1)} element={<ComingSoonPage item={n} />} />
        ))}
        <Route path="*" element={<OverviewPage />} />
      </Route>
    </Routes>
  );
}
