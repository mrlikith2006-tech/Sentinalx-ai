import { ProtectedRoute } from "@/components/auth/protected-route";
import { IdentitySummary } from "@/components/auth/identity-summary";

export const metadata = {
  title: "Workspace",
  description: "Verified identity context for the SentinelAI X workspace.",
};

export default function WorkspacePage() {
  return (
    <ProtectedRoute allowMockPreview>
      <main className="workspace-auth-page">
        <header className="workspace-auth-header">
          <a className="workspace-auth-brand" href="/">
            <span className="workspace-auth-mark" aria-hidden="true">
              S<span>X</span>
            </span>
            <span>
              SentinelAI <b>X</b>
            </span>
          </a>
          <span className="workspace-auth-caption">
            VERIFIED IDENTITY CONTEXT
          </span>
        </header>
        <section className="workspace-auth-content">
          <div className="workspace-auth-intro">
            <p className="auth-eyebrow">
              <span className="auth-eyebrow-dot" /> SESSION ACTIVE
            </p>
            <h1>Workspace identity</h1>
            <p>
              Review the identity and organization claims supplied by the
              session service. These display values are not authorization
              decisions.
            </p>
          </div>
          <IdentitySummary />
        </section>
      </main>
    </ProtectedRoute>
  );
}
