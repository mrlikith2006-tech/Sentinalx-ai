import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { ZeroTrustDashboard } from "@/components/zero-trust/zero-trust-dashboard";

export const metadata: Metadata = {
  title: "Zero Trust | SentinelAI X",
  description:
    "Verified identity context, authorization event records, policy references and approval metadata.",
};

export default function ZeroTrustPage() {
  return (
    <ProtectedRoute allowMockPreview>
      <ZeroTrustDashboard />
    </ProtectedRoute>
  );
}
