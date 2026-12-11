"use client";

import { useAppStore } from "@/store/app-store";

export function useDashboardFilters() {
  return useAppStore((state) => state.dashboardFilters);
}

export function useDashboardFilterActions() {
  return useAppStore((state) => ({
    update: state.updateDashboardFilters,
    reset: state.resetDashboardFilters,
  }));
}
