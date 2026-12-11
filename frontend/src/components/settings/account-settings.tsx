import { maskedEmail } from "@/lib/privacy-presentation";
import { useState } from "react";
import { Card, SelectField, StatusIndicator } from "@/components/ui";
import { useSession } from "@/hooks/use-session";

const utc = (value: string) => (
  <time dateTime={value}>{new Date(value).toISOString()}</time>
);

export function AccountSettings() {
  const { state, selectOrganization } = useSession();
  const [switching, setSwitching] = useState(false);
  const [error, setError] = useState(false);
  const session = state.session;
  const verified =
    state.status === "authenticated" && session?.source === "server";
  const org = session?.organizations.find(
    (row) => row.organizationId === session.activeOrganizationId,
  );

  async function changeOrganization(id: string) {
    if (!verified || switching || id === session?.activeOrganizationId) return;
    setSwitching(true);
    setError(false);
    try {
      await selectOrganization(id);
    } catch {
      setError(true);
    } finally {
      setSwitching(false);
    }
  }

  return (
    <section
      className="settings-stack"
      id="account-settings"
      aria-labelledby="account-heading"
    >
      <header>
        <h2 id="account-heading">Profile, organization and session</h2>
        <p>
          Identity and access information comes from the authentication service.
        </p>
      </header>
      <div className="settings-grid">
        <Card
          title="User profile"
          action={
            <StatusIndicator
              label={verified ? "Verified identity" : "Preview only"}
              tone={verified ? "success" : "synthetic"}
            />
          }
        >
          <dl className="settings-facts">
            <div>
              <dt>Name</dt>
              <dd>{session?.user.displayName ?? "Unavailable"}</dd>
            </div>
            {verified && (
              <div>
                <dt>Email</dt>
                <dd>{maskedEmail(session?.user.email)}</dd>
              </div>
            )}
            <div>
              <dt>Roles</dt>
              <dd>
                {verified
                  ? session?.roles.join(", ") || "None supplied"
                  : "Verified roles unavailable"}
              </dd>
            </div>
            <div>
              <dt>Permissions</dt>
              <dd>
                {verified
                  ? session?.permissions.join(", ") || "None supplied"
                  : "Verified permissions unavailable"}
              </dd>
            </div>
          </dl>
          <p>
            These are session claims. The backend independently authorizes each
            protected operation.
          </p>
        </Card>
        <Card title="Organization preferences">
          <SelectField
            label="Active organization"
            value={session?.activeOrganizationId ?? ""}
            disabled={
              !verified || switching || (session?.organizations.length ?? 0) < 2
            }
            description="The session service verifies and applies organization changes."
            options={
              session?.organizations.map((row) => ({
                value: row.organizationId,
                label: row.displayName,
              })) ?? []
            }
            onChange={(event) => void changeOrganization(event.target.value)}
          />
          <dl className="settings-facts">
            <div>
              <dt>Organization name</dt>
              <dd>{org?.displayName ?? "Unavailable"}</dd>
            </div>
            <div>
              <dt>Organization reference</dt>
              <dd>
                {verified
                  ? (org?.organizationId ?? "Unavailable")
                  : "Unverified"}
              </dd>
            </div>
          </dl>
          {switching && (
            <p role="status">
              Waiting for the session service to confirm the organization.
            </p>
          )}
          {error && (
            <p role="alert">
              The server did not confirm the organization change.
            </p>
          )}
          <p>
            Organization-wide preferences have no published settings operation.
          </p>
        </Card>
        <Card
          title="Session information"
          action={
            <StatusIndicator
              label={verified ? "Authenticated" : "Development preview"}
              tone={verified ? "success" : "synthetic"}
            />
          }
        >
          <dl className="settings-facts">
            <div>
              <dt>Session status</dt>
              <dd>{verified ? state.status : "No verified server session"}</dd>
            </div>
            <div>
              <dt>Authenticated at (UTC)</dt>
              <dd>
                {verified && session
                  ? utc(session.authenticatedAt)
                  : "Unavailable"}
              </dd>
            </div>
            <div>
              <dt>Expires at (UTC)</dt>
              <dd>
                {verified && session ? utc(session.expiresAt) : "Unavailable"}
              </dd>
            </div>
          </dl>
          {state.notice && <p role="status">{state.notice.message}</p>}
        </Card>
      </div>
    </section>
  );
}
