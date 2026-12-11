import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { SettingsOverview } from "@/components/observability/settings-overview";
import { version } from "../../../package.json";

export const metadata: Metadata = {
  title: "Settings | SentinelAI X",
  description:
    "Browser preferences, verified account metadata, and read-only service configuration.",
};

export default function SettingsPage() {
  const references = {
    grafana: process.env.OBSERVABILITY_GRAFANA_ENABLED === "true",
    mlflow: process.env.OBSERVABILITY_MLFLOW_ENABLED === "true",
  };
  const label = process.env.NEXT_PUBLIC_APP_ENV?.trim();
  const environment =
    label && /^[a-z0-9][a-z0-9 ._-]{0,39}$/i.test(label)
      ? label
      : process.env.NODE_ENV === "development"
        ? "Development"
        : "Not configured";
  return (
    <ProtectedRoute allowMockPreview>
      <SettingsOverview
        references={references}
        version={version}
        environment={environment}
        twinConfigured={process.env.TWIN_VERIFIED_PROXY_ENABLED === "true"}
      />
    </ProtectedRoute>
  );
}
