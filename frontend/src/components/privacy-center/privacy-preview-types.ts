type Classification =
  "PUBLIC" | "INTERNAL" | "CONFIDENTIAL" | "RESTRICTED" | "UNKNOWN";
type Outcome =
  | "NO_SENSITIVE_DATA_DETECTED"
  | "REDACTION_REQUIRED"
  | "HUMAN_REVIEW_REQUIRED"
  | "PROCESSING_RESTRICTED"
  | "UNKNOWN";

export type PrivacyPreview = {
  policy: {
    version: string;
    auditDays: number;
    noticeHours: number;
    days: Partial<Record<Classification, number | null>>;
  };
  assessments: {
    id: string;
    assessed_at: string;
    outcome: Outcome;
    classification: Classification;
    config_version: string;
    risk: number | null;
    counts_by_type: Record<string, number>;
    review_reasons: string[];
    explanation: string;
  }[];
  redaction: {
    beforeMasked: string;
    afterMasked: string;
    policy_version: string;
    detector_version: string;
    language: string;
    status: "completed" | "review_required" | "residual_sensitive";
    counts_by_method: Record<string, number>;
    residual_count: number;
  };
  records: {
    id: string;
    classification: Classification;
    purpose: string;
    expires_at: string | null;
    state: "active" | "expired" | "deletion_requested" | "deleted" | "exported";
  }[];
  incidents: {
    id: string;
    kind:
      | "unauthorized_access"
      | "data_loss"
      | "retention_breach"
      | "disclosure"
      | "other";
    severity: "low" | "medium" | "high" | "critical";
    date: string;
    records: number;
    code: string;
  }[];
};
