"use client";

import { maskedEmail } from "@/lib/privacy-presentation";
import { useState } from "react";
import { useSession } from "@/components/auth/session-provider";

export function IdentitySummary() {
  const { state, selectOrganization, logout } = useSession();
  const session = state.session;
  const [organizationPending, setOrganizationPending] = useState(false);
  const [logoutPending, setLogoutPending] = useState(false);
  if (!session) return null;

  async function changeOrganization(organizationId: string) {
    setOrganizationPending(true);
    try {
      await selectOrganization(organizationId);
    } catch {
      // The session provider exposes the sanitized organization error below.
    } finally {
      setOrganizationPending(false);
    }
  }

  async function signOut() {
    setLogoutPending(true);
    try {
      await logout();
      window.location.assign("/login");
    } catch {
      // ProtectedRoute displays the authentication service failure and retry path.
    } finally {
      setLogoutPending(false);
    }
  }

  const currentOrganization = session.organizations.find(
    (organization) =>
      organization.organizationId === session.activeOrganizationId,
  );

  return (
    <section
      className="identity-summary"
      aria-label="Signed-in identity and session"
    >
      <div className="identity-person">
        <span className="identity-avatar" aria-hidden="true">
          {session.user.displayName.slice(0, 1).toUpperCase()}
        </span>
        <span className="identity-name-block">
          <strong>{session.user.displayName}</strong>
          <small>{maskedEmail(session.user.email)}</small>
        </span>
        {session.source === "development-mock" && (
          <span className="mock-identity-badge">MOCK</span>
        )}
      </div>
      <label
        className="identity-organization-label"
        htmlFor="active-organization"
      >
        Organization
      </label>
      <select
        id="active-organization"
        className="identity-organization-select"
        value={session.activeOrganizationId}
        onChange={(event) => void changeOrganization(event.target.value)}
        disabled={organizationPending || session.organizations.length < 2}
        aria-describedby="organization-context-help"
      >
        {session.organizations.map((organization) => (
          <option
            key={organization.organizationId}
            value={organization.organizationId}
          >
            {organization.displayName}
          </option>
        ))}
      </select>
      <span id="organization-context-help" className="sr-only">
        Organization context is changed by the authenticated session service.
        The displayed selection does not grant access.
      </span>
      <div className="identity-claims">
        <p className="identity-claims-title">Identity claims · informational</p>
        <div className="identity-claim-row">
          <span>Role</span>
          <span>
            {session.roles.length ? session.roles.join(", ") : "Not supplied"}
          </span>
        </div>
        <div className="identity-claim-row">
          <span>Permissions</span>
          <span>
            {session.permissions.length
              ? session.permissions.join(", ")
              : "None supplied"}
          </span>
        </div>
      </div>
      {state.error && (
        <p className="auth-inline-error" role="status">
          {state.error.message}
        </p>
      )}
      {currentOrganization && (
        <p className="identity-context-note">
          Context verified by the session service:{" "}
          {currentOrganization.displayName}
        </p>
      )}
      <button
        type="button"
        className="identity-logout"
        onClick={() => void signOut()}
        disabled={logoutPending || state.status === "signing-out"}
      >
        {logoutPending || state.status === "signing-out"
          ? "Signing out…"
          : "Sign out"}
      </button>
    </section>
  );
}
