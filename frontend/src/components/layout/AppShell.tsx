import { Outlet } from "react-router-dom";
import { Toaster } from "@/components/common/Toaster";
import { BackendGate } from "./BackendGate";
import { Header } from "./Header";
import { Sidebar } from "./Sidebar";

export function AppShell() {
  return (
    <div className="flex h-full">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <Header />
        <main className="flex-1 overflow-y-auto p-6">
          <BackendGate>
            <Outlet />
          </BackendGate>
        </main>
      </div>
      <Toaster />
    </div>
  );
}
