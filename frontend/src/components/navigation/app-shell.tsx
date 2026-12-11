"use client";

import { maskedEmail } from "@/lib/privacy-presentation";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  lazy,
  Suspense,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Activity,
  ChevronDown,
  ChevronsLeft,
  ChevronsRight,
  ExternalLink,
  LogOut,
  Menu,
  Moon,
  Search,
  Sun,
} from "lucide-react";
import {
  Button,
  Drawer,
  Popover,
  SelectField,
  StatusIndicator,
} from "@/components/ui";
import { useSession } from "@/hooks/use-session";
import { useGatewayReadiness } from "@/hooks/use-gateway-queries";
import { useThemePreference } from "@/hooks/use-theme-preference";
import { useLiveConnection } from "@/hooks/use-live-events";
import type { ArchiveSearch } from "@/services/global-search";
import { NotificationsCenter } from "./notifications-center";
import "./global-interaction.css";
import {
  appNavigation,
  isShellExempt,
  navigationItemForPath,
} from "@/components/navigation/navigation-config";

const GlobalSearch = lazy(() =>
  import("./global-search").then((module) => ({
    default: module.GlobalSearch,
  })),
);

function useOnlineStatus() {
  const [status, setStatus] = useState<"checking" | "online" | "offline">(
    "checking",
  );
  useEffect(() => {
    const update = () => setStatus(navigator.onLine ? "online" : "offline");
    update();
    window.addEventListener("online", update);
    window.addEventListener("offline", update);
    return () => {
      window.removeEventListener("online", update);
      window.removeEventListener("offline", update);
    };
  }, []);
  return status;
}

function titleFromPath(pathname: string) {
  if (pathname === "/workspace") return "Workspace identity";
  return navigationItemForPath(pathname)?.title ?? "SentinelAI X";
}

function initials(name?: string) {
  const parts = name?.trim().split(/\s+/).filter(Boolean) ?? [];
  return parts.length
    ? parts
        .slice(0, 2)
        .map((part) => part[0])
        .join("")
        .toUpperCase()
    : "SX";
}

function AppSidebar({
  collapsed,
  mobile,
  onToggleCollapse,
  onCloseMobile,
  onNavigate,
}: {
  collapsed: boolean;
  mobile?: boolean;
  onToggleCollapse?(): void;
  onCloseMobile?(): void;
  onNavigate(path: string): void;
}) {
  const pathname = usePathname();
  function navigate(path: string) {
    onCloseMobile?.();
    onNavigate(path);
  }
  return (
    <aside
      className={
        mobile
          ? "app-mobile-sidebar"
          : `app-sidebar${collapsed ? " is-collapsed" : ""}`
      }
      aria-label="Application navigation"
    >
      <Link
        className="app-brand"
        href="/dashboard"
        onClick={() => navigate("/dashboard")}
        aria-label={collapsed ? "SentinelAI X dashboard" : undefined}
      >
        <span className="app-brand-mark" aria-hidden="true">
          <svg viewBox="0 0 40 40" fill="none">
            <path d="M20 3.5 34 9v10.2c0 8.2-5.7 14.2-14 17.3C11.7 33.4 6 27.4 6 19.2V9l14-5.5Z" />
            <path d="m11.5 20 5.2 5.1L28.8 13" />
          </svg>
        </span>
        <span className="app-brand-copy">
          <strong>
            SentinelAI <b>X</b>
          </strong>
          <small>SECURITY INTELLIGENCE</small>
        </span>
      </Link>
      <nav className="app-nav" aria-label="Primary">
        {appNavigation.map((group) => (
          <section className="app-nav-group" key={group.title}>
            <h2>{group.title}</h2>
            <ul>
              {group.items.map((item) => {
                const active =
                  pathname === item.href ||
                  pathname.startsWith(`${item.href}/`);
                const Icon = item.icon;
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      prefetch={
                        pathname === "/threat-monitoring" &&
                        item.href === "/graph-intelligence"
                          ? undefined
                          : false
                      }
                      className={`app-nav-link${active ? " is-active" : ""}`}
                      aria-label={collapsed ? item.title : undefined}
                      aria-current={active ? "page" : undefined}
                      title={
                        collapsed
                          ? `${item.title}${item.available ? "" : " (feature unavailable)"}`
                          : undefined
                      }
                      onClick={() => navigate(item.href)}
                    >
                      <Icon size={17} aria-hidden="true" />
                      <span>{item.title}</span>
                      {!item.available && (
                        <i aria-label="Feature unavailable">Soon</i>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </section>
        ))}
      </nav>
      {!mobile && (
        <footer className="app-sidebar-footer">
          <span>
            <i className="app-sidebar-dot" /> PHASE 06 · FRONTEND
          </span>
          <Button
            className="app-collapse-button"
            variant="ghost"
            size="sm"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={onToggleCollapse}
          >
            {collapsed ? (
              <ChevronsRight size={16} />
            ) : (
              <ChevronsLeft size={16} />
            )}
            <span>{collapsed ? "Expand" : "Collapse"}</span>
          </Button>
        </footer>
      )}
    </aside>
  );
}

export function ApplicationShell({
  children,
  twinSearchEnabled,
  researchSearch,
}: {
  children: ReactNode;
  twinSearchEnabled: boolean;
  researchSearch: ArchiveSearch;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const { state, selectOrganization, logout, providerMode } = useSession();
  const { resolvedTheme, setPreference } = useThemePreference();
  const readiness = useGatewayReadiness();
  const online = useOnlineStatus();
  const live = useLiveConnection();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const searchTrigger = useRef<HTMLButtonElement>(null);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchRequested, setSearchRequested] = useState(false);
  const [isNavigating, setIsNavigating] = useState(false);
  const [shellError, setShellError] = useState("");
  const logoutUnconfirmed = state.logoutUnconfirmed === true;
  const session = state.session;
  const isServerSession =
    state.status === "authenticated" && session?.source === "server";
  const title = titleFromPath(pathname);
  const navItem = navigationItemForPath(pathname);
  const envName =
    process.env.NEXT_PUBLIC_APP_ENV ||
    (process.env.NODE_ENV === "development" ? "Development" : "Env not set");
  const organizationOptions = (session?.organizations ?? []).map((org) => ({
    value: org.organizationId,
    label: org.displayName,
  }));
  const beginNavigation = (path: string) => setIsNavigating(path !== pathname);
  const changeOrganization = (organizationId: string) => {
    if (!organizationId || organizationId === session?.activeOrganizationId)
      return;
    setShellError("");
    void selectOrganization(organizationId).catch(() =>
      setShellError(
        "Organization selection was not confirmed. Verify your session before accessing protected data.",
      ),
    );
  };

  useEffect(() => {
    setIsNavigating(false);
  }, [pathname]);
  useEffect(() => {
    const mobileViewport = window.matchMedia("(max-width: 780px)");
    const closeOnDesktop = () => {
      if (!mobileViewport.matches) setMobileOpen(false);
    };
    mobileViewport.addEventListener("change", closeOnDesktop);
    return () => mobileViewport.removeEventListener("change", closeOnDesktop);
  }, []);
  useEffect(() => {
    if (isShellExempt(pathname)) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (!event.defaultPrevented && event.key === "Escape" && searchOpen)
        setSearchOpen(false);
      const target = event.target;
      const editing =
        target instanceof HTMLElement &&
        (target.isContentEditable ||
          ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName));
      if (
        !event.defaultPrevented &&
        !editing &&
        !mobileOpen &&
        event.key.toLowerCase() === "k" &&
        (event.ctrlKey || event.metaKey)
      ) {
        event.preventDefault();
        setSearchRequested(true);
        setSearchOpen(true);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileOpen, pathname, searchOpen]);

  if (isShellExempt(pathname)) return <>{children}</>;

  const contextHref =
    pathname === "/dashboard" ? "/threat-monitoring" : "/dashboard";
  const contextLabel =
    pathname === "/dashboard"
      ? "Open threat monitoring"
      : pathname === "/threat-monitoring"
        ? "Open security overview"
        : "Return to dashboard";
  const currentReadiness =
    !readiness.isError &&
    !readiness.isStale &&
    readiness.data?.source === "live";
  const gatewayReady =
    currentReadiness && readiness.data?.data.status === "ready";
  const readinessTone =
    gatewayReady && isServerSession
      ? "success"
      : isServerSession && readiness.isError
        ? "warning"
        : "unknown";
  const readinessLabel = !isServerSession
    ? "Gateway status not checked"
    : readiness.isFetching
      ? "Checking service"
      : gatewayReady
        ? "Gateway ready"
        : "Gateway readiness unconfirmed";

  return (
    <div
      className={`application-shell${collapsed ? " sidebar-collapsed" : ""}`}
    >
      <a href="#app-main" className="app-skip-link">
        Skip to application content
      </a>
      <AppSidebar
        collapsed={collapsed}
        onToggleCollapse={() => setCollapsed((value) => !value)}
        onNavigate={beginNavigation}
      />
      <div className="app-main-column">
        {isNavigating && (
          <div
            className="app-route-progress"
            role="progressbar"
            aria-label="Loading page"
          />
        )}
        <header className="app-topbar">
          <Drawer
            className="app-mobile-navigation"
            title="Application navigation"
            open={mobileOpen}
            onOpenChange={setMobileOpen}
            trigger={
              <Button
                className="app-mobile-menu"
                variant="ghost"
                size="sm"
                aria-label="Open navigation"
              >
                <Menu size={18} aria-hidden="true" />
              </Button>
            }
          >
            <AppSidebar
              collapsed={false}
              mobile
              onCloseMobile={() => setMobileOpen(false)}
              onNavigate={beginNavigation}
            />
          </Drawer>
          <nav className="app-breadcrumbs" aria-label="Breadcrumb">
            <Link
              href="/dashboard"
              onClick={() => beginNavigation("/dashboard")}
            >
              SentinelAI X
            </Link>
            <span aria-hidden="true">/</span>
            {navItem && (
              <>
                <span>{navItem.group}</span>
                <span aria-hidden="true">/</span>
              </>
            )}
            <span aria-current="page">{title}</span>
          </nav>
          <div className="app-topbar-organization">
            <SelectField
              label="Organization"
              value={session?.activeOrganizationId ?? ""}
              onChange={(event) => changeOrganization(event.target.value)}
              options={organizationOptions}
              disabled={!isServerSession || organizationOptions.length < 2}
            />
          </div>
          <div className="app-topbar-actions">
            <Button
              ref={searchTrigger}
              aria-label="Search SentinelAI X"
              aria-keyshortcuts="Control+K Meta+K"
              title="Search SentinelAI X (Ctrl or Command + K)"
              variant="secondary"
              size="sm"
              leadingIcon={<Search size={15} />}
              className="app-search-trigger"
              onClick={() => {
                setSearchRequested(true);
                setSearchOpen(true);
              }}
            >
              <span>Search</span>
            </Button>
            <Popover
              label="Service readiness"
              trigger={
                <Button
                  variant="ghost"
                  size="sm"
                  className="app-health-trigger"
                  leadingIcon={
                    <Activity
                      size={16}
                      className="app-health-icon"
                      aria-hidden="true"
                    />
                  }
                  aria-label={readinessLabel}
                  title={readinessLabel}
                >
                  <StatusIndicator
                    label={readinessLabel}
                    tone={readinessTone}
                  />
                  <ChevronDown size={13} aria-hidden="true" />
                </Button>
              }
            >
              <div className="app-health-panel">
                <strong>Service readiness</strong>
                <p>
                  {!isServerSession
                    ? "A verified server session is required."
                    : gatewayReady
                      ? "The Gateway readiness endpoint reports ready."
                      : readiness.isFetching
                        ? "Checking the Gateway readiness endpoint…"
                        : "No current verified readiness result is available."}
                </p>
                <p>
                  Live events:{" "}
                  {live.connection === "idle"
                    ? "not connected"
                    : live.connection}
                  .
                </p>
                {isServerSession && live.staleDataMayRemain && (
                  <p>Live updates are paused. REST history may be stale.</p>
                )}
                {isServerSession &&
                  process.env.NEXT_PUBLIC_EVENTS_WS_PATH &&
                  ["closed", "denied", "unavailable"].includes(
                    live.connection,
                  ) && (
                    <Button
                      size="sm"
                      variant="secondary"
                      onClick={live.reconnect}
                    >
                      Reconnect live feed
                    </Button>
                  )}
                <Link href="/settings#infrastructure-health">
                  View infrastructure health
                </Link>
              </div>
            </Popover>
            <StatusIndicator
              label={
                online === "checking"
                  ? "Network checking"
                  : online === "online"
                    ? "Online"
                    : "Offline"
              }
              tone={
                online === "online"
                  ? "success"
                  : online === "offline"
                    ? "warning"
                    : "unknown"
              }
            />
            <span
              className="app-environment"
              title="Environment name from public app configuration"
            >
              {envName}
            </span>
            <Button
              variant="ghost"
              size="sm"
              className="app-theme-button"
              onClick={() =>
                setPreference(resolvedTheme === "dark" ? "light" : "dark")
              }
              aria-label={`Switch to ${resolvedTheme === "dark" ? "light" : "dark"} theme`}
            >
              {resolvedTheme === "dark" ? (
                <Sun size={16} />
              ) : (
                <Moon size={16} />
              )}
              <span>{resolvedTheme === "dark" ? "Light" : "Dark"}</span>
            </Button>
            <NotificationsCenter />
            <Popover
              label="User profile"
              align="end"
              trigger={
                <Button
                  variant="ghost"
                  size="sm"
                  className="app-profile-trigger"
                >
                  <span className="app-avatar" aria-hidden="true">
                    {initials(session?.user.displayName)}
                  </span>
                  <span className="app-profile-copy">
                    <strong>
                      {session?.user.displayName ?? "Identity unavailable"}
                    </strong>
                    <small>
                      {session?.roles.join(", ") ||
                        (isServerSession ? "No role claim" : state.status)}
                    </small>
                  </span>
                  <span className="sr-only">User profile menu</span>
                  <ChevronDown size={14} aria-hidden="true" />
                </Button>
              }
            >
              <div className="app-profile-panel">
                <div className="app-profile-identity">
                  <span className="app-avatar">
                    {initials(session?.user.displayName)}
                  </span>
                  <div>
                    <strong>
                      {session?.user.displayName ?? "Identity unavailable"}
                    </strong>
                    <span>{maskedEmail(session?.user.email)}</span>
                  </div>
                </div>
                <div className="app-profile-mobile-org">
                  <SelectField
                    label="Organization"
                    value={session?.activeOrganizationId ?? ""}
                    onChange={(event) => changeOrganization(event.target.value)}
                    options={organizationOptions}
                    disabled={
                      !isServerSession || organizationOptions.length < 2
                    }
                  />
                </div>
                <div className="app-profile-claims">
                  <strong>Session claims · display only</strong>
                  <p>Roles: {session?.roles.join(", ") || "Not provided"}</p>
                  <p>
                    Permissions:{" "}
                    {session?.permissions.join(", ") || "Not provided"}
                  </p>
                  <small>Backend authorization remains authoritative.</small>
                </div>
                <Link
                  className="app-profile-link"
                  href="/workspace"
                  onClick={() => setIsNavigating(true)}
                >
                  Workspace identity
                </Link>
                <Button
                  variant="danger"
                  size="sm"
                  leadingIcon={<LogOut size={14} />}
                  loading={state.status === "signing-out"}
                  disabled={
                    !session &&
                    !(logoutUnconfirmed && providerMode !== "unavailable")
                  }
                  onClick={() => {
                    void logout()
                      .then(() => {
                        router.replace("/login");
                      })
                      .catch(() => {
                        setShellError(
                          "Sign out could not be confirmed. Retry sign-out before continuing.",
                        );
                      });
                  }}
                >
                  {logoutUnconfirmed
                    ? "Retry sign-out"
                    : state.status === "signing-out"
                      ? "Signing out"
                      : "Sign out"}
                </Button>
              </div>
            </Popover>
          </div>
        </header>
        <main id="app-main" className="app-content" tabIndex={-1}>
          <div className="app-page-context">
            <p className="app-page-eyebrow">
              {navItem?.group ?? "APPLICATION"}
              {navItem && !navItem.available ? " · FEATURE UNAVAILABLE" : ""}
            </p>
            <Link
              className="app-context-action"
              href={contextHref}
              onClick={() => setIsNavigating(contextHref !== pathname)}
            >
              {contextLabel}
              <ExternalLink size={14} aria-hidden="true" />
            </Link>
          </div>
          {(shellError ||
            (state.status === "authenticated" ? state.error?.message : "")) && (
            <p className="app-shell-error" role="alert">
              {shellError || state.error?.message}
            </p>
          )}
          {children}
        </main>
      </div>
      {searchRequested && (
        <Suspense
          fallback={
            <span className="sr-only" role="status">
              Loading workspace search
            </span>
          }
        >
          <GlobalSearch
            open={searchOpen}
            onOpenChange={setSearchOpen}
            restoreFocus={() => searchTrigger.current?.focus()}
            twinEnabled={twinSearchEnabled}
            archive={researchSearch}
            onNavigate={(path) => {
              beginNavigation(new URL(path, window.location.origin).pathname);
              router.push(path);
            }}
          />
        </Suspense>
      )}
    </div>
  );
}
