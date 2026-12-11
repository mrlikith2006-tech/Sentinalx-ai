import { notFound } from "next/navigation";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { ExperimentDetail } from "@/components/research-lab/experiment-detail";
import type { Experiment } from "@/components/research-lab/research-types";
import catalog from "@/components/research-lab/catalog.json";
import "@/components/research-lab/research-lab.css";

export function generateStaticParams() {
  return catalog.experiments.map((experiment) => ({
    experimentId: experiment.id,
  }));
}

export default async function ResearchExperimentPage({
  params,
}: {
  params: Promise<{ experimentId: string }>;
}) {
  const { experimentId } = await params;
  const experiment: Experiment | undefined = catalog.experiments.find(
    (item) => item.id === experimentId,
  );
  if (!experiment) notFound();
  return (
    <ProtectedRoute allowMockPreview>
      <ExperimentDetail experiment={experiment} />
    </ProtectedRoute>
  );
}
