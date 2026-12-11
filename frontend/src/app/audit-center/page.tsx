import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { AuditCenter } from "@/components/audit-center/audit-center";

export const metadata: Metadata = {
  title: "Audit Center | SentinelAI X",
  description:
    "Review organization audit references, related security events and audit integrity coverage.",
};

export default function AuditCenterPage() {
  return (
    <ProtectedRoute allowMockPreview>
      <AuditCenter />
    </ProtectedRoute>
  );
}
