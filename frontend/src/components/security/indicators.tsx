import {
  CircleCheck,
  CircleHelp,
  CircleMinus,
  CirclePause,
  CircleX,
  Clock3,
  FlaskConical,
  LockKeyhole,
  ShieldAlert,
  ShieldCheck,
  ShieldQuestion,
  Activity,
} from "lucide-react";
import type { ReactNode } from "react";
import {
  ProgressIndicator,
  StatusIndicator,
  type StatusTone,
} from "../ui/primitives";

export type RiskCategory = "low" | "medium" | "high" | "critical" | "unknown";
export function RiskScoreIndicator({
  score,
  category,
  label = "Risk score",
}: {
  score: number | null;
  category?: RiskCategory;
  label?: string;
}) {
  const derived: RiskCategory =
    score === null
      ? "unknown"
      : score >= 0.85
        ? "critical"
        : score >= 0.65
          ? "high"
          : score >= 0.35
            ? "medium"
            : "low";
  const resolved = category ?? derived;
  const tone: Record<RiskCategory, StatusTone> = {
    low: "success",
    medium: "warning",
    high: "critical",
    critical: "critical",
    unknown: "unknown",
  };
  const display =
    score === null
      ? "Not assessed"
      : `${Math.round(Math.max(0, Math.min(1, score)) * 100)} / 100`;
  return (
    <div
      className={`sx-risk-score sx-risk-${resolved}`}
      aria-label={`${label}: ${display}; ${resolved} category`}
    >
      <div>
        <span>{label}</span>
        <strong>{display}</strong>
      </div>
      <StatusIndicator
        label={resolved === "unknown" ? "Risk unknown" : `${resolved} risk`}
        tone={tone[resolved]}
      />
      {score !== null && (
        <ProgressIndicator
          label={`${label} scale`}
          value={Math.max(0, Math.min(1, score)) * 100}
        />
      )}
    </div>
  );
}

export type AgentLifecycle =
  | "registered"
  | "active"
  | "idle"
  | "suspended"
  | "revoked"
  | "expired"
  | "unknown";
const agentStatus: Record<
  AgentLifecycle,
  { label: string; tone: StatusTone; icon: ReactNode }
> = {
  registered: { label: "Registered", tone: "info", icon: <Clock3 size={14} /> },
  active: { label: "Active", tone: "success", icon: <CircleCheck size={14} /> },
  idle: { label: "Idle", tone: "info", icon: <CircleMinus size={14} /> },
  suspended: {
    label: "Suspended",
    tone: "warning",
    icon: <CirclePause size={14} />,
  },
  revoked: { label: "Revoked", tone: "critical", icon: <CircleX size={14} /> },
  expired: { label: "Expired", tone: "warning", icon: <Clock3 size={14} /> },
  unknown: {
    label: "Status unknown",
    tone: "unknown",
    icon: <CircleHelp size={14} />,
  },
};
export function AgentStatusIndicator({ status }: { status: AgentLifecycle }) {
  const item = agentStatus[status];
  return (
    <StatusIndicator label={item.label} tone={item.tone} icon={item.icon} />
  );
}

export type AuthorizationDecision =
  "allowed" | "denied" | "approval_required" | "unknown";
export function AuthorizationDecisionIndicator({
  decision,
}: {
  decision: AuthorizationDecision;
}) {
  const options: Record<
    AuthorizationDecision,
    { label: string; tone: StatusTone; icon: ReactNode }
  > = {
    allowed: {
      label: "Allowed",
      tone: "success",
      icon: <ShieldCheck size={14} />,
    },
    denied: {
      label: "Denied",
      tone: "critical",
      icon: <ShieldAlert size={14} />,
    },
    approval_required: {
      label: "Approval required",
      tone: "warning",
      icon: <LockKeyhole size={14} />,
    },
    unknown: {
      label: "Decision unknown",
      tone: "unknown",
      icon: <ShieldQuestion size={14} />,
    },
  };
  const item = options[decision];
  return (
    <StatusIndicator label={item.label} tone={item.tone} icon={item.icon} />
  );
}

export function ModelConfidenceIndicator({
  confidence,
  label = "Model confidence",
}: {
  confidence: number | null;
  label?: string;
}) {
  const valid =
    confidence !== null &&
    Number.isFinite(confidence) &&
    confidence >= 0 &&
    confidence <= 1;
  if (!valid)
    return (
      <StatusIndicator
        label="Confidence unavailable"
        tone="unknown"
        icon={<CircleHelp size={14} />}
      />
    );
  const percent = Math.round(confidence * 100);
  const tone: StatusTone =
    confidence >= 0.8 ? "success" : confidence >= 0.55 ? "warning" : "critical";
  return (
    <div className="sx-confidence">
      <StatusIndicator label={`${label}: ${percent}%`} tone={tone} />
      <span className="sx-confidence-note">
        Confidence is not a calibrated probability unless model metadata
        confirms calibration.
      </span>
    </div>
  );
}

export type PrivacyOutcome =
  "clear" | "redacted" | "restricted" | "review_required" | "unknown";
export function PrivacyAssessmentIndicator({
  outcome,
}: {
  outcome: PrivacyOutcome;
}) {
  const state: Record<PrivacyOutcome, [string, StatusTone]> = {
    clear: ["Clear", "success"],
    redacted: ["Redacted", "info"],
    restricted: ["Restricted", "critical"],
    review_required: ["Review required", "warning"],
    unknown: ["Privacy outcome unknown", "unknown"],
  };
  const [label, tone] = state[outcome];
  return (
    <StatusIndicator
      label={label}
      tone={tone}
      icon={<LockKeyhole size={14} />}
    />
  );
}

export type ServiceHealth =
  "available" | "degraded" | "unavailable" | "unknown";
export function ServiceHealthIndicator({ status }: { status: ServiceHealth }) {
  const states: Record<ServiceHealth, [string, StatusTone]> = {
    available: ["Available", "success"],
    degraded: ["Degraded", "warning"],
    unavailable: ["Unavailable", "critical"],
    unknown: ["Health unknown", "unknown"],
  };
  const [label, tone] = states[status];
  return (
    <StatusIndicator label={label} tone={tone} icon={<Activity size={14} />} />
  );
}

export type DocumentIntegrity =
  "verified" | "modified" | "unverified" | "unknown";
export function DocumentIntegrityIndicator({
  status,
}: {
  status: DocumentIntegrity;
}) {
  const states: Record<DocumentIntegrity, [string, StatusTone]> = {
    verified: ["Integrity verified", "success"],
    modified: ["Integrity mismatch", "critical"],
    unverified: ["Not verified", "warning"],
    unknown: ["Integrity unknown", "unknown"],
  };
  const [label, tone] = states[status];
  return (
    <StatusIndicator
      label={label}
      tone={tone}
      icon={
        status === "verified" ? (
          <ShieldCheck size={14} />
        ) : (
          <ShieldQuestion size={14} />
        )
      }
    />
  );
}

export type SimulationStatus =
  | "pending"
  | "running"
  | "paused"
  | "completed"
  | "failed"
  | "cancelled"
  | "unknown";
export function SimulationStatusIndicator({
  status,
}: {
  status: SimulationStatus;
}) {
  const states: Record<SimulationStatus, [string, StatusTone]> = {
    pending: ["Pending", "neutral"],
    running: ["Running", "info"],
    paused: ["Paused", "warning"],
    completed: ["Completed", "success"],
    failed: ["Failed", "critical"],
    cancelled: ["Cancelled", "neutral"],
    unknown: ["State unknown", "unknown"],
  };
  const [label, tone] = states[status];
  return (
    <StatusIndicator
      label={label}
      tone={tone}
      icon={
        status === "running" ? (
          <Activity size={14} />
        ) : status === "pending" ? (
          <Clock3 size={14} />
        ) : (
          <CircleHelp size={14} />
        )
      }
    />
  );
}

export type ExperimentStatus =
  "queued" | "running" | "completed" | "failed" | "cancelled" | "unknown";
export function ResearchExperimentStatusIndicator({
  status,
}: {
  status: ExperimentStatus;
}) {
  const states: Record<ExperimentStatus, [string, StatusTone]> = {
    queued: ["Queued", "neutral"],
    running: ["Running", "info"],
    completed: ["Completed", "success"],
    failed: ["Failed", "critical"],
    cancelled: ["Cancelled", "neutral"],
    unknown: ["State unknown", "unknown"],
  };
  const [label, tone] = states[status];
  return (
    <StatusIndicator
      label={label}
      tone={tone}
      icon={<FlaskConical size={14} />}
    />
  );
}
