"use client";

import Image from "next/image";
import { useEffect, useState, type FormEvent } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useSession } from "@/components/auth/session-provider";
import { SessionLoading } from "@/components/auth/session-notice";
import { safeReturnPath } from "@/services/authentication";

export function LoginForm() {
  const { state, login, providerMode } = useSession();
  const [emailHint, setEmailHint] = useState("");
  const router = useRouter();
  const searchParams = useSearchParams();
  const returnTo = safeReturnPath(searchParams.get("returnTo") ?? "/workspace");

  useEffect(() => {
    if (state.status === "authenticated") router.replace(returnTo);
  }, [returnTo, router, state.status]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await login({
      returnTo,
      ...(emailHint.trim() ? { loginHint: emailHint.trim() } : {}),
    });
  }

  async function enterMockPreview() {
    await login({ returnTo: "/workspace" });
  }

  if (state.status === "initializing")
    return <SessionLoading label="Checking for an existing session" />;
  if (state.status === "authenticated")
    return <SessionLoading label="Opening your workspace" />;

  const error = state.error;

  return (
    <main className="auth-page">
      <div className="auth-backdrop-grid" aria-hidden="true" />
      <section className="auth-card" aria-labelledby="login-heading">
        <div className="auth-brand-row">
          <Image src="/favicon.svg" alt="" width={42} height={42} priority />
          <span className="auth-brand-name">
            SentinelAI <b>X</b>
          </span>
          <span className="auth-brand-edition">SECURITY INTELLIGENCE</span>
        </div>
        <div className="auth-card-rule" />
        <p className="auth-eyebrow">
          <span className="auth-eyebrow-dot" /> IDENTITY GATEWAY
        </p>
        <h1 id="login-heading">Sign in to your workspace</h1>
        <p className="auth-lede">
          Continue through your organization’s identity provider. SentinelAI X
          never asks for or stores your identity-provider password.
        </p>

        {error && (
          <div className="auth-form-error" role="alert" aria-live="assertive">
            <span aria-hidden="true">!</span>
            <div>
              <strong>
                {error.code === "not-configured"
                  ? "Sign-in is not connected"
                  : error.code === "access-denied"
                    ? "Access denied"
                    : error.code === "service-unavailable"
                      ? "Identity service unavailable"
                      : error.code === "session-expired"
                        ? "Session expired"
                        : "Unable to sign in"}
              </strong>
              <p>{error.message}</p>
            </div>
          </div>
        )}

        {state.status === "denied" && (
          <a className="auth-secondary-link" href="/access-denied">
            Review access information
          </a>
        )}

        <form className="auth-form" onSubmit={(event) => void submit(event)}>
          <label htmlFor="login-email">
            Work email <span>(optional)</span>
          </label>
          <input
            id="login-email"
            name="email"
            type="email"
            autoComplete="username"
            inputMode="email"
            placeholder="name@organization.com"
            value={emailHint}
            onChange={(event) => setEmailHint(event.target.value)}
            aria-describedby="login-email-help"
            disabled={providerMode !== "cookie-session"}
          />
          <p id="login-email-help" className="auth-field-help">
            Used only as a sign-in hint for your organization’s identity
            provider.
          </p>
          <button
            className="auth-primary-button"
            type="submit"
            disabled={
              state.status === "signing-in" || providerMode !== "cookie-session"
            }
            aria-busy={state.status === "signing-in" || undefined}
          >
            {state.status === "signing-in" ? (
              <>
                <span className="auth-spinner" aria-hidden="true" /> Connecting
                securely…
              </>
            ) : providerMode === "development-mock" ? (
              "Organization sign-in disabled in mock mode"
            ) : providerMode === "unavailable" ? (
              "Sign-in unavailable"
            ) : (
              <>
                Continue with organization SSO <span aria-hidden="true">→</span>
              </>
            )}
          </button>
          {providerMode === "unavailable" && (
            <p className="auth-service-note" role="status">
              No sign-in request can be sent until a same-origin identity
              provider route is configured.
            </p>
          )}
        </form>

        {providerMode === "development-mock" && (
          <div className="auth-mock-section">
            <div className="auth-separator">
              <span>DEVELOPMENT ONLY</span>
            </div>
            <p>
              Open a local UI preview with synthetic identity details. This mock
              has no permissions and cannot access protected backend resources.
            </p>
            <button
              className="auth-mock-button"
              type="button"
              onClick={() => void enterMockPreview()}
              disabled={state.status === "signing-in"}
              aria-busy={state.status === "signing-in" || undefined}
            >
              {state.status === "signing-in"
                ? "Opening isolated preview…"
                : "Enter isolated preview"}
            </button>
          </div>
        )}

        <div className="auth-assurance">
          <span aria-hidden="true">▣</span>
          <p>
            Session state is checked by the server. Workspace access and every
            protected request remain subject to backend authorization.
          </p>
        </div>
        <footer className="auth-footer">
          <span>SentinelAI X · Research and operations</span>
          <a href="/access-denied">Access help</a>
        </footer>
      </section>
      <aside className="auth-side-note" aria-label="Platform purpose">
        <span className="auth-side-index">TRUST BOUNDARY / 01</span>
        <p>
          Identity establishes context.
          <br />
          <strong>Server policy decides access.</strong>
        </p>
        <span className="auth-side-line" />
        <span className="auth-side-caption">
          ZERO TRUST · VERIFIED SESSION · CONTINUOUS REVIEW
        </span>
      </aside>
    </main>
  );
}
