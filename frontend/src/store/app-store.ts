"use client";

import { create } from "zustand";
import {
  dashboardDateDefaults,
  defaultDisplayPreferences,
  displayPreferencesSchema,
  persistDisplayPreferences,
  readDisplayPreferences,
  type DisplayPreferences,
  type PreferenceSave,
} from "@/lib/preferences/display-preferences";

export type ThemePreference = DisplayPreferences["theme"];
export type DashboardCategory =
  | "security"
  | "authorization"
  | "approval"
  | "privacy"
  | "risk"
  | "agent"
  | "service"
  | "research";
export type EventSeverity = "info" | "warning" | "error";
export type TimeRange = "1h" | "24h" | "7d" | "30d";
export type RiskSeverityFilter =
  "all" | "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "UNKNOWN";
export type DashboardRefreshInterval = DisplayPreferences["refreshMs"];

export interface AppNotification {
  id: string;
  title: string;
  message: string;
  tone: "info" | "success" | "warning" | "error";
  createdAt: string;
  source: "api" | "websocket" | "ui";
  scope: string;
  category: "security" | "approval" | "simulation" | "research" | "service";
  href: string;
  read: boolean;
}

export interface DashboardFilters {
  timeRange: TimeRange;
  categories: DashboardCategory[];
  minimumSeverity: EventSeverity;
  search: string;
  startDate: string;
  endDate: string;
  riskSeverity: RiskSeverityFilter;
  refreshIntervalMs: DashboardRefreshInterval;
}

interface AppStore {
  displayPreferences: DisplayPreferences;
  preferencesReady: boolean;
  notifications: AppNotification[];
  dashboardFilters: DashboardFilters;
  hydrateDisplayPreferences(): void;
  saveDisplayPreferences(
    preferences: DisplayPreferences,
    resetDashboard?: boolean,
  ): PreferenceSave;
  setThemePreference(preference: ThemePreference): void;
  addNotification(notification: NotificationInput): void;
  addNotifications(notifications: readonly NotificationInput[]): void;
  markNotifications(ids: readonly string[], read: boolean): void;
  dismissNotification(id: string): void;
  clearNotifications(ids?: readonly string[]): void;
  updateDashboardFilters(patch: Partial<DashboardFilters>): void;
  resetDashboardFilters(): void;
}

type NotificationInput = Omit<AppNotification, "read" | "createdAt"> & {
  createdAt?: string;
};

const defaultDashboardFilters: DashboardFilters = {
  timeRange: "24h",
  categories: [],
  minimumSeverity: "info",
  search: "",
  startDate: "",
  endDate: "",
  riskSeverity: "all",
  refreshIntervalMs: 0,
};

/** Only validated display preferences persist. Authentication and server data stay outside this store. */
export const useAppStore = create<AppStore>((set, get) => ({
  displayPreferences: defaultDisplayPreferences,
  preferencesReady: false,
  notifications: [],
  dashboardFilters: defaultDashboardFilters,
  hydrateDisplayPreferences: () => {
    if (get().preferencesReady) return;
    const preferences = readDisplayPreferences();
    set((state) => ({
      displayPreferences: preferences,
      preferencesReady: true,
      dashboardFilters: {
        ...state.dashboardFilters,
        ...dashboardDateDefaults(preferences.dateRange),
        refreshIntervalMs: preferences.refreshMs,
      },
    }));
  },
  saveDisplayPreferences: (preferences, resetDashboard = false) => {
    const parsed = displayPreferencesSchema.safeParse(preferences);
    if (!parsed.success) return "invalid";
    const value = parsed.data;
    const persisted = persistDisplayPreferences(value);
    set((state) => ({
      displayPreferences: value,
      preferencesReady: true,
      dashboardFilters: {
        ...state.dashboardFilters,
        ...(resetDashboard ||
        value.dateRange !== state.displayPreferences.dateRange
          ? dashboardDateDefaults(value.dateRange)
          : {}),
        ...(resetDashboard ||
        value.refreshMs !== state.displayPreferences.refreshMs
          ? { refreshIntervalMs: value.refreshMs }
          : {}),
      },
    }));
    return persisted ? "saved" : "memory";
  },
  setThemePreference: (theme) => {
    get().hydrateDisplayPreferences();
    get().saveDisplayPreferences({ ...get().displayPreferences, theme });
  },
  addNotification: (input) => get().addNotifications([input]),
  addNotifications: (inputs) =>
    set((state) => {
      const existing = new Set(
        state.notifications.map((row) => JSON.stringify([row.scope, row.id])),
      );
      const added: AppNotification[] = [];
      for (const input of inputs) {
        const key = JSON.stringify([input.scope, input.id]);
        if (existing.has(key)) continue;
        existing.add(key);
        added.push({
          ...input,
          read: false,
          createdAt: input.createdAt ?? new Date().toISOString(),
        });
      }
      return added.length
        ? {
            notifications: added
              .reverse()
              .concat(state.notifications)
              .slice(0, 50),
          }
        : state;
    }),
  markNotifications: (ids, read) =>
    set((state) => ({
      notifications: state.notifications.map((row) =>
        ids.includes(row.id) ? { ...row, read } : row,
      ),
    })),
  dismissNotification: (id) =>
    set((state) => ({
      notifications: state.notifications.filter((item) => item.id !== id),
    })),
  clearNotifications: (ids) =>
    set((state) => ({
      notifications: ids
        ? state.notifications.filter((item) => !ids.includes(item.id))
        : [],
    })),
  updateDashboardFilters: (patch) =>
    set((state) => ({
      dashboardFilters: { ...state.dashboardFilters, ...patch },
    })),
  resetDashboardFilters: () =>
    set((state) => ({
      dashboardFilters: {
        ...defaultDashboardFilters,
        ...dashboardDateDefaults(state.displayPreferences.dateRange),
        refreshIntervalMs: state.displayPreferences.refreshMs,
      },
    })),
}));
