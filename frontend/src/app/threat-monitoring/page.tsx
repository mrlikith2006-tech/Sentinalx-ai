import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { ThreatMonitoringDashboard } from "@/components/threat-monitoring/threat-monitoring-dashboard";
import { z } from "zod";

export const metadata: Metadata = {
  title: "Threat Monitoring | SentinelAI X",
  description: "Organization-scoped defensive security event monitoring.",
};

export default async function ThreatMonitoringPage({
  searchParams,
}: {
  searchParams: Promise<{ event?: string }>;
}) {
  const parsed = z.uuid().safeParse((await searchParams).event);
  return (
    <ProtectedRoute allowMockPreview>
      <ThreatMonitoringDashboard
        linkedEventId={parsed.success ? parsed.data : undefined}
      />
    </ProtectedRoute>
  );
}
