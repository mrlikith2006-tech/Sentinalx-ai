import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { ExplainableAiDashboard } from "@/components/explainable-ai/explainable-ai-dashboard";
import { ExplanationViewSchema } from "@/components/explainable-ai/explanation-contract";

export const metadata: Metadata = {
  title: "Explainable AI | SentinelAI X",
  description:
    "Review advisory model attribution, missing evidence, and explanation research measurements.",
};

export default async function ExplainableAiPage() {
  const development = process.env.NODE_ENV === "development";
  const fixture = development
    ? (await import("@/components/explainable-ai/explanation-preview.json"))
        .default
    : undefined;
  const preview = development
    ? ExplanationViewSchema.array().safeParse(fixture)
    : undefined;
  return (
    <ProtectedRoute allowMockPreview>
      <ExplainableAiDashboard
        previewRecords={preview?.success ? preview.data : undefined}
        previewInvalid={preview?.success === false}
      />
    </ProtectedRoute>
  );
}
