import { Suspense } from "react";
import { LoginForm } from "@/components/auth/login-form";

export const metadata = {
  title: "Sign in",
  description:
    "Sign in to SentinelAI X through your organization’s identity provider.",
};

export default function LoginPage() {
  return (
    <Suspense
      fallback={
        <main className="auth-page">
          <div className="auth-status-panel" role="status">
            Loading sign-in…
          </div>
        </main>
      }
    >
      <LoginForm />
    </Suspense>
  );
}
