import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { GraphIntelligenceDashboard } from "@/components/graph-intelligence/graph-intelligence-dashboard";

export const metadata: Metadata = {
  title: "Graph Intelligence | SentinelAI X",
  description:
    "Explore a clearly labeled synthetic security graph and the available advisory assessment interface.",
};

export default function GraphIntelligencePage() {
  return (
    <ProtectedRoute allowMockPreview>
      <GraphIntelligenceDashboard />
    </ProtectedRoute>
  );
}
