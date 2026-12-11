import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { BehavioralIntelligenceDashboard } from "@/components/behavioral-intelligence/behavioral-intelligence-dashboard";

export const metadata: Metadata = {
  title: "Behavioral Intelligence | SentinelAI X",
  description:
    "Review available behavioral assessment interfaces and organization-scoped agent references.",
};

export default function BehavioralIntelligencePage() {
  return (
    <ProtectedRoute allowMockPreview>
      <BehavioralIntelligenceDashboard />
    </ProtectedRoute>
  );
}
