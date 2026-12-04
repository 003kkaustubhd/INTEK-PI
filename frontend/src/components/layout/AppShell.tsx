import { Outlet } from "react-router-dom";
import { ErrorBoundary } from "@/components/common/ErrorBoundary";
import { Toaster } from "@/components/common/Toaster";
import { BackendGate } from "./BackendGate";
import { Header } from "./Header";
import { Sidebar } from "./Sidebar";
import { UpdateBanner } from "./UpdateBanner";
import { WelcomeSetupModal } from "./WelcomeSetupModal";

export function AppShell() {
  return (
    <ErrorBoundary>
      <div className="flex h-full">
        <Sidebar />
        <div className="flex min-w-0 flex-1 flex-col">
          <Header />
          <UpdateBanner />
          <main className="flex-1 overflow-y-auto p-6">
            <BackendGate>
              <Outlet />
            </BackendGate>
          </main>
        </div>
        <WelcomeSetupModal />
        <Toaster />
      </div>
    </ErrorBoundary>
  );
}
