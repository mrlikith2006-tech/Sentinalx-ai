import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { buildReportArchive } from "@/components/reports/report-archive";
import { ReportsCenter } from "@/components/reports/reports-center";
import { templates } from "@/components/reports/report-catalog";

export const metadata: Metadata = {
  title: "Reports | SentinelAI X",
  description:
    "Preview and export authorized metadata and documented research reports.",
};

export default async function ReportsPage({
  searchParams,
}: {
  searchParams: Promise<{ template?: string }>;
}) {
  const requested = (await searchParams).template;
  const initialTemplate = templates.find((item) => item.id === requested)?.id;
  return (
    <ProtectedRoute allowMockPreview>
      <ReportsCenter
        archive={buildReportArchive()}
        initialTemplate={initialTemplate}
      />
    </ProtectedRoute>
  );
}
