import type { Metadata } from "next";
import { ProtectedRoute } from "@/components/auth/protected-route";
import { PrivacyCenter } from "@/components/privacy-center/privacy-center";

export const metadata: Metadata = {
  title: "Privacy Center | SentinelAI X",
  description:
    "Review privacy evidence, redaction quality, governance availability, and measured research.",
};

export default async function PrivacyCenterPage() {
  const preview =
    process.env.NODE_ENV === "development"
      ? (await import("@/components/privacy-center/synthetic-privacy-fixture"))
          .syntheticPrivacyFixture
      : undefined;
  return (
    <ProtectedRoute allowMockPreview>
      <PrivacyCenter preview={preview} />
    </ProtectedRoute>
  );
}
