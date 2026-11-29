import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";

export interface DashboardFiltersState {
  period: string;
  department: string;
  employee: string;
  kpiName: string;
  drilldownEmployeeKey: string | null;
  setPeriod: (period: string) => void;
  setDepartment: (department: string) => void;
  setEmployee: (employee: string) => void;
  setKpiName: (kpiName: string) => void;
  setDrilldownEmployeeKey: (key: string | null) => void;
  resetFilters: () => void;
}

export const useDashboardFilterStore = create<DashboardFiltersState>()(
  persist(
    (set) => ({
      period: "",
      department: "",
      employee: "",
      kpiName: "",
      drilldownEmployeeKey: null,
      setPeriod: (period) => set({ period }),
      setDepartment: (department) => set({ department }),
      setEmployee: (employee) => set({ employee }),
      setKpiName: (kpiName) => set({ kpiName }),
      setDrilldownEmployeeKey: (drilldownEmployeeKey) => set({ drilldownEmployeeKey }),
      resetFilters: () => set({ period: "", department: "", employee: "", kpiName: "", drilldownEmployeeKey: null }),
    }),
    {
      name: "kpi-dashboard-filters-session",
      storage: createJSONStorage(() => sessionStorage),
    },
  ),
);
