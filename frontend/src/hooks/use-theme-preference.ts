"use client";

import { useEffect, useState } from "react";
import { useAppStore } from "@/store/app-store";

export function useThemePreference() {
  const preference = useAppStore((state) => state.displayPreferences.theme);
  const motion = useAppStore((state) => state.displayPreferences.motion);
  const density = useAppStore((state) => state.displayPreferences.density);
  const hydrate = useAppStore((state) => state.hydrateDisplayPreferences);
  const setPreference = useAppStore((state) => state.setThemePreference);
  const [resolvedTheme, setResolvedTheme] = useState<"dark" | "light">("dark");

  useEffect(() => hydrate(), [hydrate]);
  useEffect(() => {
    document.documentElement.dataset.motion = motion;
    document.documentElement.dataset.tableDensity = density;
  }, [motion, density]);

  useEffect(() => {
    const media = window.matchMedia("(prefers-color-scheme: light)");
    const applyTheme = () => {
      const resolved =
        preference === "system"
          ? media.matches
            ? "light"
            : "dark"
          : preference;
      document.documentElement.dataset.theme = resolved;
      document.documentElement.style.colorScheme = resolved;
      document
        .querySelector('meta[name="theme-color"]')
        ?.setAttribute("content", resolved === "dark" ? "#0b1120" : "#f2f6fa");
      setResolvedTheme(resolved);
    };
    applyTheme();
    if (preference !== "system") return;
    media.addEventListener("change", applyTheme);
    return () => media.removeEventListener("change", applyTheme);
  }, [preference]);

  return { preference, resolvedTheme, setPreference };
}
