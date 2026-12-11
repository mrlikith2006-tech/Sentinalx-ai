import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { DigitalTwinDashboard } from "@/components/digital-twin/digital-twin-dashboard";
import { z } from "zod";

export const metadata: Metadata = {
  title: "Digital Twin | SentinelAI X",
  description:
    "Review isolated simulations, fictional enterprise topology, and reproducible research.",
};

export default async function DigitalTwinPage({
  searchParams,
}: {
  searchParams: Promise<{ simulation?: string }>;
}) {
  const connected = process.env.TWIN_VERIFIED_PROXY_ENABLED === "true";
  const parsed = z.uuid().safeParse((await searchParams).simulation);
  return (
    <ProtectedRoute allowMockPreview>
      <DigitalTwinDashboard
        connected={connected}
        linkedSimulationId={parsed.success ? parsed.data : undefined}
      />
    </ProtectedRoute>
  );
}
