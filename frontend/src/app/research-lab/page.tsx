import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { ResearchLab } from "@/components/research-lab/research-lab";
import catalog from "@/components/research-lab/catalog.json";
import "@/components/research-lab/research-lab.css";

export const metadata: Metadata = {
  title: "Research Laboratory | SentinelAI X",
};

export default function ResearchLabPage() {
  const summaries = catalog.experiments.map(
    ({ id, title, owner, domain, status, tags }) => ({
      id,
      title,
      owner,
      domain,
      status,
      tags,
    }),
  );
  return (
    <ProtectedRoute allowMockPreview>
      <ResearchLab
        experiments={summaries}
        questions={catalog.questions}
        questionSource={catalog.question_source}
      />
    </ProtectedRoute>
  );
}
