export type DocumentState =
  | "REGISTERED"
  | "PENDING_VALIDATION"
  | "VERIFIED"
  | "QUARANTINED"
  | "REJECTED"
  | "REVOKED"
  | "EXPIRED";
export type CitationState =
  | "SUPPORTED"
  | "PARTIALLY_SUPPORTED"
  | "UNSUPPORTED"
  | "CONTRADICTORY"
  | "UNVERIFIABLE";

/** Read-only demonstration projections. No content refs, text, digests, or embeddings. */
export type DocumentVersion = {
  version: number;
  state: DocumentState;
  provenance_ref: string;
  changed: boolean;
  registered_at: string;
  integrity: string | null;
};

export type RagPreview = {
  repositories: {
    ref: string;
    label: string;
    collection_ref: string;
    backend: string;
    dimension: number;
    health: string;
  }[];
  documents: {
    ref: string;
    collection_ref: string;
    source_ref: string;
    versions: [DocumentVersion, ...DocumentVersion[]];
  }[];
  sources: {
    ref: string;
    verification_status: "unverified" | "verified" | "failed";
    verification_at: string | null;
    score: number | null;
    confidence: number | null;
  }[];
  retrievals: {
    assessment_id: string;
    assessed_at: string;
    status: string;
    permitted: boolean | null;
    similarity_method: string | null;
    provenance: {
      document_ref: string;
      version: number;
      provenance_ref: string;
      relevance: number;
    }[];
  }[];
  citation: {
    assessment_id: string;
    state: CitationState;
    grounding: number | null;
    citation_correctness: number | null;
    evidence_confidence: number | null;
    missing_evidence_warnings: string[];
    claims: {
      index: number;
      state: CitationState;
      confidence: number | null;
      citation_status: string;
    }[];
  };
};
