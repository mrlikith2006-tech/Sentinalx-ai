import {
  Activity,
  Bot,
  ChartNoAxesCombined,
  FileBarChart,
  FlaskConical,
  Gauge,
  GitFork,
  Home,
  KeyRound,
  Network,
  ScrollText,
  Settings,
  Shield,
  ShieldAlert,
  Workflow,
  type LucideIcon,
} from "lucide-react";

export interface AppNavItem {
  title: string;
  href: string;
  icon: LucideIcon;
  available: boolean;
}
export interface AppNavGroup {
  title: string;
  items: readonly AppNavItem[];
}

export const appNavigation: readonly AppNavGroup[] = [
  {
    title: "Overview",
    items: [
      { title: "Dashboard", href: "/dashboard", icon: Home, available: true },
      {
        title: "Threat Monitoring",
        href: "/threat-monitoring",
        icon: ShieldAlert,
        available: true,
      },
    ],
  },
  {
    title: "AI Intelligence",
    items: [
      {
        title: "Agent Management",
        href: "/agent-management",
        icon: Bot,
        available: true,
      },
      {
        title: "Behavioral Intelligence",
        href: "/behavioral-intelligence",
        icon: Activity,
        available: true,
      },
      {
        title: "Graph Intelligence",
        href: "/graph-intelligence",
        icon: Network,
        available: true,
      },
      {
        title: "Risk Analysis",
        href: "/risk-analysis",
        icon: Gauge,
        available: true,
      },
      {
        title: "Explainable AI",
        href: "/explainable-ai",
        icon: ChartNoAxesCombined,
        available: true,
      },
    ],
  },
  {
    title: "Security",
    items: [
      {
        title: "Zero Trust",
        href: "/zero-trust",
        icon: KeyRound,
        available: true,
      },
      {
        title: "MCP Security",
        href: "/mcp-security",
        icon: Workflow,
        available: true,
      },
      {
        title: "RAG Security",
        href: "/rag-security",
        icon: Shield,
        available: true,
      },
      {
        title: "Privacy Center",
        href: "/privacy-center",
        icon: Shield,
        available: true,
      },
      {
        title: "Audit Center",
        href: "/audit-center",
        icon: ScrollText,
        available: true,
      },
    ],
  },
  {
    title: "Research",
    items: [
      {
        title: "Digital Twin",
        href: "/digital-twin",
        icon: GitFork,
        available: true,
      },
      {
        title: "Research Laboratory",
        href: "/research-lab",
        icon: FlaskConical,
        available: true,
      },
      {
        title: "Reports",
        href: "/reports",
        icon: FileBarChart,
        available: true,
      },
    ],
  },
  {
    title: "Administration",
    items: [
      { title: "Settings", href: "/settings", icon: Settings, available: true },
    ],
  },
];

export const allNavigationItems = appNavigation.flatMap((group) =>
  group.items.map((item) => ({ ...item, group: group.title })),
);

export function navigationItemForPath(pathname: string) {
  return allNavigationItems.find(
    (item) => pathname === item.href || pathname.startsWith(`${item.href}/`),
  );
}

export function isShellExempt(pathname: string) {
  return (
    pathname === "/" ||
    pathname === "/login" ||
    pathname === "/access-denied" ||
    pathname === "/components" ||
    pathname === "/workspace"
  );
}
