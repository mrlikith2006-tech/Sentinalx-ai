import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { McpSecurityDashboard } from "@/components/mcp-security/mcp-security-dashboard";

export const metadata: Metadata = {
  title: "MCP Security | SentinelAI X",
  description:
    "Review MCP registry availability, tool authorization, and invocation safeguards.",
};

export default async function McpSecurityPage() {
  const preview =
    process.env.NODE_ENV === "development"
      ? (await import("@/components/mcp-security/synthetic-mcp-fixture"))
          .syntheticMcpFixture
      : undefined;
  return (
    <ProtectedRoute allowMockPreview>
      <McpSecurityDashboard preview={preview} />
    </ProtectedRoute>
  );
}
