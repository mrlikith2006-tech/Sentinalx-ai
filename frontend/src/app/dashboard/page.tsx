import { ProtectedRoute } from "@/components/auth/protected-route";
import { SecurityDashboard } from "@/components/dashboard/security-dashboard";

export const metadata = {
  title: "Security Dashboard",
  description:
    "Organization-scoped security intelligence from the SentinelAI X Gateway.",
};

export default function DashboardPage() {
  return (
    <ProtectedRoute allowMockPreview>
      <SecurityDashboard />
    </ProtectedRoute>
  );
}
