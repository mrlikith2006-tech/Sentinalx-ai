import { z } from "zod";

export const displayPreferencesSchema = z.strictObject({
  theme: z.enum(["system", "dark", "light"]),
  motion: z.enum(["system", "reduce"]),
  density: z.enum(["comfortable", "compact"]),
  refreshMs: z.union([
    z.literal(0),
    z.literal(30_000),
    z.literal(60_000),
    z.literal(300_000),
  ]),
  dateRange: z.enum(["all", "7d", "30d", "90d"]),
  notifications: z.enum(["all", "important"]),
  researchView: z.enum(["all", "completed"]),
});

export type DisplayPreferences = z.infer<typeof displayPreferencesSchema>;
export type PreferenceSave = "saved" | "memory" | "invalid";

export const defaultDisplayPreferences: DisplayPreferences = {
  theme: "system",
  motion: "system",
  density: "comfortable",
  refreshMs: 0,
  dateRange: "all",
  notifications: "all",
  researchView: "all",
};

const key = "sentinelai-x.display-preferences.v1";

export function readDisplayPreferences(): DisplayPreferences {
  try {
    const stored = window.localStorage.getItem(key);
    const parsed = displayPreferencesSchema.safeParse(
      stored === null ? defaultDisplayPreferences : JSON.parse(stored),
    );
    return parsed.success ? parsed.data : defaultDisplayPreferences;
  } catch {
    return defaultDisplayPreferences;
  }
}

export function persistDisplayPreferences(value: DisplayPreferences) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

export function dashboardDateDefaults(
  range: DisplayPreferences["dateRange"],
  now = new Date(),
) {
  if (range === "all") return { startDate: "", endDate: "" };
  const days = { "7d": 7, "30d": 30, "90d": 90 }[range];
  const start = new Date(now);
  start.setUTCDate(start.getUTCDate() - days + 1);
  return {
    startDate: start.toISOString().slice(0, 10),
    endDate: now.toISOString().slice(0, 10),
  };
}
