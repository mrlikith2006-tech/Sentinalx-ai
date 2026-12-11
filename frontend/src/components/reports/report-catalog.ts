export const templates = [
  {
    id: "security",
    title: "Security operations summary",
    group: "Operations",
    mode: "live",
    path: "/dashboard",
    note: "Counts of Gateway security events on one authorized page.",
  },
  {
    id: "agents",
    title: "AI agent inventory",
    group: "Operations",
    mode: "live",
    path: "/agent-management",
    note: "Agent references and registration metadata.",
  },
  {
    id: "authorization",
    title: "Authorization assessment",
    group: "Security",
    mode: "live",
    path: "/zero-trust",
    note: "Recorded allowed, denied and approval-request event counts.",
  },
  {
    id: "policy",
    title: "Zero Trust policy",
    group: "Security",
    mode: "live",
    path: "/zero-trust",
    note: "Policy references and published versions.",
  },
  {
    id: "behavioral",
    title: "Behavioral intelligence",
    group: "AI intelligence",
    mode: "archive",
    path: "/behavioral-intelligence",
    note: "DeepSeek’s recorded synthetic behavior study. Organization assessment history is unpublished.",
  },
  {
    id: "graph",
    title: "Graph intelligence",
    group: "AI intelligence",
    mode: "archive",
    path: "/graph-intelligence",
    note: "Recorded graph versus non-graph research. Organization graph results are unpublished.",
  },
  {
    id: "risk",
    title: "Risk assessment",
    group: "Security",
    mode: "live",
    path: "/risk-analysis",
    note: "Aggregate risk classifications from stored assessments.",
  },
  {
    id: "xai",
    title: "Explainable AI",
    group: "AI intelligence",
    mode: "archive",
    path: "/explainable-ai",
    note: "DeepSeek’s recorded explanation-method study.",
  },
  {
    id: "mcp",
    title: "MCP security",
    group: "Security",
    mode: "unavailable",
    path: "/mcp-security",
    note: "The Gateway publishes MCP review receipts only. It has no MCP event or registry report source.",
  },
  {
    id: "rag",
    title: "RAG security",
    group: "Security",
    mode: "archive",
    path: "/rag-security",
    note: "Qwen’s recorded retrieval and citation benchmarks. Organization result history is unpublished.",
  },
  {
    id: "privacy",
    title: "Privacy assessment",
    group: "Security",
    mode: "live",
    path: "/privacy-center",
    note: "Privacy event counts. No entity values or detailed assessment content.",
  },
  {
    id: "twin",
    title: "Digital Twin simulation",
    group: "Research",
    mode: "archive",
    path: "/digital-twin",
    note: "Cline’s committed synthetic experiment results. Live run reports are available only in the connected Twin interface.",
  },
  {
    id: "infrastructure",
    title: "Infrastructure health",
    group: "Operations",
    mode: "live",
    path: "/settings#infrastructure-health",
    note: "Point-in-time Gateway readiness. Per-service telemetry stays in authorized monitoring tools.",
  },
  {
    id: "research",
    title: "Research experiment",
    group: "Research",
    mode: "archive",
    path: "/research-lab",
    note: "Recorded experiment metrics and limitations.",
  },
  {
    id: "models",
    title: "Model comparison",
    group: "Research",
    mode: "archive",
    path: "/research-lab",
    note: "Model comparisons within a recorded study.",
  },
  {
    id: "benchmark",
    title: "Performance benchmark",
    group: "Research",
    mode: "archive",
    path: "/research-lab",
    note: "Published component measurements and simulated recovery, kept separate by study.",
  },
  {
    id: "ablation",
    title: "Ablation study",
    group: "Research",
    mode: "archive",
    path: "/research-lab",
    note: "Reported contrasts and uncertainty within an ablation study.",
  },
  {
    id: "audit",
    title: "Audit summary",
    group: "Security",
    mode: "live",
    path: "/audit-center",
    note: "Aggregate count of authorized audit references. No raw history, chain verification or audit export.",
  },
] as const;

export type ReportTemplate = (typeof templates)[number];
export type ReportId = ReportTemplate["id"];
export type Cell = string | number | null;
export type ReportChart = {
  title: string;
  unit: string;
  points: { label: string; value: number; condition?: string }[];
};
export type ReportContent = {
  subtitle: string;
  source: string;
  designation: string;
  coverage: string;
  columns: string[];
  rows: Cell[][];
  limitations: string[];
  period?: string;
  modelVersion?: string;
  datasetVersion?: string;
  recordedAt?: string;
  chart?: ReportChart;
};
export type ReportSnapshot = ReportContent & {
  templateId: ReportId;
  title: string;
  generatedAt: string;
  organization: { id: string; name: string } | null;
  reportingPeriod: string;
  freshness: string;
};
export type ArchiveOption = ReportContent & { id: string; label: string };
export type ArchiveIndex = Partial<Record<ReportId, ArchiveOption[]>>;
