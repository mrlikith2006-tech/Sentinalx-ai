import type { PrivacyPreview } from "./privacy-preview-types";

export const syntheticPrivacyFixture: PrivacyPreview = {
  policy: {
    version: "retention-v1 (reference defaults)",
    auditDays: 365,
    noticeHours: 48,
    days: {
      PUBLIC: null,
      INTERNAL: 90,
      CONFIDENTIAL: 30,
      RESTRICTED: 7,
      UNKNOWN: 7,
    },
  },
  assessments: [
    {
      id: "fixture-privacy-02",
      assessed_at: "2026-01-08T11:05:00Z",
      outcome: "HUMAN_REVIEW_REQUIRED",
      classification: "RESTRICTED",
      config_version: "fixture-policy-v1",
      risk: 0.74,
      counts_by_type: { EMAIL: 1, AUTH_CREDENTIAL: 1 },
      review_reasons: [
        "Confirm that the declared purpose permits this classification.",
      ],
      explanation:
        "Two synthetic entity categories raised the handling classification. Review is required before any further processing.",
    },
    {
      id: "fixture-privacy-01",
      assessed_at: "2026-01-07T10:00:00Z",
      outcome: "UNKNOWN",
      classification: "UNKNOWN",
      config_version: "fixture-policy-v1",
      risk: null,
      counts_by_type: {},
      review_reasons: ["Detection evidence is unavailable."],
      explanation:
        "The fixture supplies no usable detection evidence for this record.",
    },
  ],
  redaction: {
    beforeMasked: "Route the demo note to [MASKED CONTACT FIELD].",
    afterMasked: "Route the demo note to [CONTACT REMOVED].",
    policy_version: "fixture-redaction-v1",
    detector_version: "fixture-detector-v1",
    language: "en",
    status: "completed",
    counts_by_method: { REMOVE: 1 },
    residual_count: 0,
  },
  records: [
    {
      id: "fixture-retention-01",
      classification: "RESTRICTED",
      purpose: "Training fixture",
      expires_at: "2026-01-08T10:00:00Z",
      state: "expired",
    },
    {
      id: "fixture-retention-02",
      classification: "PUBLIC",
      purpose: "Public demonstration",
      expires_at: null,
      state: "active",
    },
  ],
  incidents: [
    {
      id: "fixture-incident-01",
      kind: "retention_breach",
      severity: "medium",
      date: "2026-01-09T11:00:00Z",
      records: 1,
      code: "fixture_expiration_review",
    },
  ],
};
