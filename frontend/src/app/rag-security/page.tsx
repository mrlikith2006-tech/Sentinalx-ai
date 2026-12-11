import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { RagSecurityDashboard } from "@/components/rag-security/rag-security-dashboard";

export const metadata: Metadata = {
  title: "RAG Security | SentinelAI X",
  description:
    "Review knowledge security, retrieval assessments, citation evidence, and research benchmarks.",
};

export default async function RagSecurityPage() {
  const preview =
    process.env.NODE_ENV === "development"
      ? (await import("@/components/rag-security/synthetic-rag-fixture"))
          .syntheticRagFixture
      : undefined;
  return (
    <ProtectedRoute allowMockPreview>
      <RagSecurityDashboard preview={preview} />
    </ProtectedRoute>
  );
}
