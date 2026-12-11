import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { AgentManagementDashboard } from "@/components/agent-management/agent-management-dashboard";

export const metadata: Metadata = {
  title: "Agent Management | SentinelAI X",
  description:
    "Organization-scoped agent reference inventory and contract-backed identity metadata.",
};

export default function AgentManagementPage() {
  return (
    <ProtectedRoute allowMockPreview>
      <AgentManagementDashboard />
    </ProtectedRoute>
  );
}
