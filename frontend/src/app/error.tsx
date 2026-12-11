"use client";

import { Button } from "@/components/ui";
import { usePathname } from "next/navigation";
import { isShellExempt } from "@/components/navigation/navigation-config";

export default function ApplicationError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  const Container = isShellExempt(usePathname()) ? "main" : "section";
  return (
    <Container className="app-error-boundary">
      <div role="alert">
        <span className="app-error-mark" aria-hidden="true">
          !
        </span>
        <p className="app-page-eyebrow">APPLICATION ERROR</p>
        <h1>This view could not be rendered</h1>
        <p>
          Try loading this page again. Sensitive error details are not displayed
          in the workspace.
        </p>
      </div>
      <Button variant="secondary" onClick={reset}>
        Retry view
      </Button>
    </Container>
  );
}
