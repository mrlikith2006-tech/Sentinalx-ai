import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import { SessionNotice } from "@/components/auth/session-notice";
import { SessionProvider } from "@/components/auth/session-provider";
import { QueryProvider } from "@/components/providers/query-provider";
import { ApplicationShell } from "@/components/navigation/app-shell";
import { LiveEventsProvider } from "@/hooks/use-live-events";
import researchCatalog from "@/components/research-lab/catalog.json";
import "../styles/globals.css";

export const metadata: Metadata = {
  title: { default: "SentinelAI X", template: "%s · SentinelAI X" },
  description: "Security intelligence for human-led AI operations.",
  icons: { icon: "/favicon.svg", shortcut: "/favicon.svg" },
  applicationName: "SentinelAI X",
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  themeColor: "#0b1120",
};

export default function RootLayout({
  children,
}: Readonly<{ children: ReactNode }>) {
  const researchSearch = researchCatalog.experiments.map(({ id, title }) => ({
    id,
    title,
  }));
  return (
    <html lang="en" data-theme="dark">
      <body>
        <SessionProvider>
          <QueryProvider>
            <LiveEventsProvider>
              <SessionNotice />
              <ApplicationShell
                twinSearchEnabled={
                  process.env.TWIN_VERIFIED_PROXY_ENABLED === "true"
                }
                researchSearch={researchSearch}
              >
                {children}
              </ApplicationShell>
            </LiveEventsProvider>
          </QueryProvider>
        </SessionProvider>
      </body>
    </html>
  );
}
