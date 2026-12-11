import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { RiskAnalysisDashboard } from "@/components/risk-analysis/risk-analysis-dashboard";

export const metadata: Metadata = {
  title: "Risk Analysis | SentinelAI X",
  description:
    "Review organization-scoped risk assessments, factor attribution, signal coverage and uncertainty.",
};

export default function RiskAnalysisPage() {
  return (
    <ProtectedRoute allowMockPreview>
      <RiskAnalysisDashboard />
    </ProtectedRoute>
  );
}
