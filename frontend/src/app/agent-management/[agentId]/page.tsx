import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { AgentDetailPage } from "@/components/agent-management/agent-detail-page";

export const metadata: Metadata = {
  title: "Agent identity | SentinelAI X",
  description:
    "Organization-scoped agent identity record and available security context.",
};

export default async function AgentDetailRoute({
  params,
}: {
  params: Promise<{ agentId: string }>;
}) {
  const { agentId } = await params;
  return (
    <ProtectedRoute allowMockPreview>
      <AgentDetailPage agentId={agentId} />
    </ProtectedRoute>
  );
}
