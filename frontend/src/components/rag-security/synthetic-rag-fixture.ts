import type { RagPreview } from "./rag-preview-types";

export const syntheticRagFixture: RagPreview = {
  repositories: [
    {
      ref: "fixture-repository",
      label: "Demonstration library",
      collection_ref: "fixture-collection",
      backend: "Local vector store (illustrative)",
      dimension: 64,
      health: "Not probed",
    },
  ],
  documents: [
    {
      ref: "fixture-document-01",
      collection_ref: "fixture-collection",
      source_ref: "fixture-source-01",
      versions: [
        {
          version: 2,
          state: "VERIFIED",
          provenance_ref: "fixture-provenance-02",
          changed: true,
          registered_at: "2026-01-07T10:00:00Z",
          integrity: "Digest verified in fixture",
        },
        {
          version: 1,
          state: "VERIFIED",
          provenance_ref: "fixture-provenance-01",
          changed: false,
          registered_at: "2026-01-05T10:00:00Z",
          integrity: "Digest verified in fixture",
        },
      ],
    },
    {
      ref: "fixture-document-02",
      collection_ref: "fixture-collection",
      source_ref: "fixture-source-02",
      versions: [
        {
          version: 1,
          state: "QUARANTINED",
          provenance_ref: "fixture-provenance-03",
          changed: false,
          registered_at: "2026-01-07T11:00:00Z",
          integrity: "Digest mismatch in fixture",
        },
      ],
    },
    {
      ref: "fixture-document-03",
      collection_ref: "fixture-collection",
      source_ref: "fixture-source-02",
      versions: [
        {
          version: 1,
          state: "PENDING_VALIDATION",
          provenance_ref: "fixture-provenance-04",
          changed: false,
          registered_at: "2026-01-08T10:00:00Z",
          integrity: null,
        },
      ],
    },
  ],
  sources: [
    {
      ref: "fixture-source-01",
      verification_status: "verified",
      verification_at: "2026-01-07T10:10:00Z",
      score: 0.82,
      confidence: 0.88,
    },
    {
      ref: "fixture-source-02",
      verification_status: "unverified",
      verification_at: null,
      score: null,
      confidence: null,
    },
  ],
  retrievals: [
    {
      assessment_id: "fixture-retrieval-02",
      assessed_at: "2026-01-08T11:05:00Z",
      status: "withheld",
      permitted: false,
      similarity_method: null,
      provenance: [],
    },
    {
      assessment_id: "fixture-retrieval-01",
      assessed_at: "2026-01-08T11:00:00Z",
      status: "completed",
      permitted: true,
      similarity_method: "cosine",
      provenance: [
        {
          document_ref: "fixture-document-01",
          version: 2,
          provenance_ref: "fixture-provenance-02",
          relevance: 0.81,
        },
      ],
    },
  ],
  citation: {
    assessment_id: "fixture-citation-01",
    state: "UNVERIFIABLE",
    grounding: 0.25,
    citation_correctness: null,
    evidence_confidence: 0.38,
    missing_evidence_warnings: ["Claim 3 has no verifiable evidence span."],
    claims: [
      {
        index: 1,
        state: "SUPPORTED",
        confidence: 0.8,
        citation_status: "Evidence span matched",
      },
      {
        index: 2,
        state: "UNSUPPORTED",
        confidence: 0.64,
        citation_status: "Citation present, support absent",
      },
      {
        index: 3,
        state: "UNVERIFIABLE",
        confidence: null,
        citation_status: "Missing evidence",
      },
    ],
  },
};
