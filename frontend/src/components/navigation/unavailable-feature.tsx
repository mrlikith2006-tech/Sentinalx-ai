"use client";

import Link from "next/link";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { EmptyState } from "@/components/ui";
import type { AppNavItem } from "@/components/navigation/navigation-config";

export function UnavailableFeature({
  route,
  group,
}: {
  route: Pick<AppNavItem, "title">;
  group: string;
}) {
  return (
    <ProtectedRoute allowMockPreview>
      <div className="app-feature-unavailable" aria-labelledby="feature-title">
        <p className="app-page-eyebrow">{group} · NOT IMPLEMENTED</p>
        <h1 id="feature-title">{route.title}</h1>
        <EmptyState
          title="Feature page unavailable"
          description={`The ${route.title} route is reserved in the application navigation, but its frontend view has not been implemented yet. No data or controls are being simulated.`}
        />
        <Link className="app-context-action" href="/dashboard">
          Return to dashboard
        </Link>
      </div>
    </ProtectedRoute>
  );
}
