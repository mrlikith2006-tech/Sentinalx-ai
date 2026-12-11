import Link from "next/link";

export const metadata = {
  title: "Access denied",
  description: "Information about a denied SentinelAI X workspace request.",
};

export default function AccessDeniedPage() {
  return (
    <main className="auth-page auth-denied-page">
      <section
        className="auth-card auth-denied-card"
        aria-labelledby="denied-heading"
      >
        <div className="auth-brand-row">
          <span className="denied-mark" aria-hidden="true">
            ×
          </span>
          <span className="auth-brand-name">
            SentinelAI <b>X</b>
          </span>
        </div>
        <p className="auth-eyebrow auth-eyebrow-denied">
          REQUEST NOT AUTHORIZED
        </p>
        <h1 id="denied-heading">Access denied</h1>
        <p className="auth-lede">
          The server did not authorize this request. Your current identity and
          organization context may not include the required access.
        </p>
        <div className="denied-detail" role="note">
          <strong>No permission was granted by this page.</strong>
          <span>
            Ask your organization administrator to review access through its
            approved process. Do not share session credentials.
          </span>
        </div>
        <div className="auth-denied-actions">
          <Link className="auth-primary-button auth-link-button" href="/login">
            Return to sign in
          </Link>
          <Link href="/" className="auth-secondary-link">
            Back to SentinelAI X
          </Link>
        </div>
        <footer className="auth-footer">
          <span>HTTP 403 · Authorization is server controlled</span>
        </footer>
      </section>
    </main>
  );
}
