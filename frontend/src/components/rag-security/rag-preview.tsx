import { useState } from "react";
import {
  Button,
  Card,
  DataTable,
  Dialog,
  EmptyState,
  Input,
  SelectField,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
import { rate } from "./rag-benchmarks";
import type {
  DocumentState,
  DocumentVersion,
  RagPreview,
} from "./rag-preview-types";

type Document = RagPreview["documents"][number];
type Claim = RagPreview["citation"]["claims"][number];
type Retrieval = RagPreview["retrievals"][number];
type Match = Retrieval["provenance"][number];
const states: DocumentState[] = [
  "REGISTERED",
  "PENDING_VALIDATION",
  "VERIFIED",
  "QUARANTINED",
  "REJECTED",
  "REVOKED",
  "EXPIRED",
];
const cleanLabel = (value: string) => value.replaceAll("_", " ");

const versionColumns: DataColumn<DocumentVersion>[] = [
  { key: "v", header: "Version", render: (row) => row.version },
  {
    key: "date",
    header: "Registered (UTC)",
    render: (row) => (
      <time dateTime={row.registered_at}>{row.registered_at}</time>
    ),
  },
  {
    key: "status",
    header: "Lifecycle",
    render: (row) => cleanLabel(row.state),
  },
  {
    key: "integrity",
    header: "Integrity",
    render: (row) => row.integrity ?? "Unavailable",
  },
  {
    key: "provenance",
    header: "Provenance reference",
    render: (row) => <code>{row.provenance_ref}</code>,
  },
  {
    key: "change",
    header: "Content change recorded",
    render: (row) => (row.changed ? "Yes" : "No"),
  },
];

function DocumentInventory({ data }: { data: RagPreview }) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [collection, setCollection] = useState("all");
  const term = search.trim().toLowerCase();
  const rows = data.documents.filter(
    (row) =>
      (status === "all" || row.versions[0].state === status) &&
      (collection === "all" || row.collection_ref === collection) &&
      [row.ref, row.source_ref].some((field) =>
        field.toLowerCase().includes(term),
      ),
  );
  const columns: DataColumn<Document>[] = [
    {
      key: "ref",
      header: "Document reference",
      render: (row) => <code>{row.ref}</code>,
    },
    { key: "source", header: "Source", render: (row) => row.source_ref },
    {
      key: "version",
      header: "Current version",
      render: (row) => row.versions[0].version,
    },
    {
      key: "status",
      header: "Lifecycle",
      render: (row) => (
        <StatusIndicator
          label={cleanLabel(row.versions[0].state)}
          tone={
            row.versions[0].state === "VERIFIED"
              ? "success"
              : row.versions[0].state === "QUARANTINED"
                ? "critical"
                : "warning"
          }
        />
      ),
    },
    {
      key: "integrity",
      header: "Integrity",
      render: (row) => row.versions[0].integrity ?? "Unavailable",
    },
    {
      key: "details",
      header: "Version history",
      render: (row) => (
        <Dialog
          title={row.ref}
          description={`Synthetic document metadata · ${row.collection_ref} · ${row.source_ref}`}
          trigger={
            <Button
              variant="secondary"
              size="sm"
              aria-label={`View versions for ${row.ref}`}
            >
              View versions
            </Button>
          }
        >
          <DataTable
            caption="Document versions and provenance"
            columns={versionColumns}
            rows={row.versions}
            getRowId={(version) => String(version.version)}
          />
        </Dialog>
      ),
    },
  ];
  return (
    <Card title="Document inventory and integrity">
      <div className="rag-grid">
        <Input
          type="search"
          label="Find a document or source reference"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
        <SelectField
          label="Lifecycle status"
          value={status}
          onChange={(event) => setStatus(event.target.value)}
          options={[
            { value: "all", label: "All statuses" },
            ...states.map((value) => ({ value, label: cleanLabel(value) })),
          ]}
        />
        <SelectField
          label="Collection"
          value={collection}
          onChange={(event) => setCollection(event.target.value)}
          options={[
            { value: "all", label: "All collections" },
            ...data.repositories.map((row) => ({
              value: row.collection_ref,
              label: row.label,
            })),
          ]}
        />
      </div>
      {rows.length ? (
        <DataTable
          caption="Synthetic document inventory"
          columns={columns}
          rows={rows}
          getRowId={(row) => row.ref}
        />
      ) : (
        <EmptyState
          title="No matching documents"
          description="Change the search or filters to see other fixture records."
        />
      )}
    </Card>
  );
}

const matchColumns: DataColumn<Match>[] = [
  {
    key: "doc",
    header: "Document / version",
    render: (row) => `${row.document_ref} / ${row.version}`,
  },
  { key: "prov", header: "Provenance", render: (row) => row.provenance_ref },
  {
    key: "relevance",
    header: "Similarity score",
    render: (row) => row.relevance.toFixed(3),
  },
];
const retrievalColumns: DataColumn<Retrieval>[] = [
  { key: "ref", header: "Assessment", render: (row) => row.assessment_id },
  {
    key: "when",
    header: "Assessed (UTC)",
    render: (row) => <time dateTime={row.assessed_at}>{row.assessed_at}</time>,
  },
  { key: "status", header: "Assessment status", render: (row) => row.status },
  {
    key: "auth",
    header: "Retrieval authorization",
    render: (row) =>
      row.permitted === null
        ? "Unavailable"
        : row.permitted
          ? "Permitted in fixture"
          : "Withheld in fixture",
  },
  {
    key: "details",
    header: "Relevance",
    render: (row) => (
      <Dialog
        title={row.assessment_id}
        description="Synthetic retrieval assessment"
        trigger={
          <Button
            variant="secondary"
            size="sm"
            aria-label={`View relevance for ${row.assessment_id}`}
          >
            View relevance
          </Button>
        }
      >
        {row.provenance.length > 0 ? (
          <>
            <p>
              Reported method: {row.similarity_method ?? "Unavailable"}.
              Similarity compares the query and document representation. Source
              verification and authorization are separate checks.
            </p>
            <ul className="rag-bars">
              {row.provenance.map((match) => (
                <li key={match.document_ref}>
                  <span>{match.document_ref}</span>
                  {row.similarity_method === "cosine" && (
                    <meter
                      min={-1}
                      max={1}
                      value={match.relevance}
                      aria-hidden="true"
                    />
                  )}
                  <strong>{match.relevance.toFixed(3)}</strong>
                </li>
              ))}
            </ul>
            <DataTable
              caption="Returned relevance and provenance"
              columns={matchColumns}
              rows={row.provenance}
              getRowId={(match) => match.document_ref}
            />
          </>
        ) : (
          <EmptyState
            title="No relevance evidence returned"
            description="Authorization and relevance are reported independently."
          />
        )}
      </Dialog>
    ),
  },
];

const claimColumns: DataColumn<Claim>[] = [
  { key: "index", header: "Claim index", render: (row) => row.index },
  {
    key: "state",
    header: "Evidence state",
    render: (row) => (
      <StatusIndicator
        label={cleanLabel(row.state)}
        tone={
          row.state === "SUPPORTED"
            ? "success"
            : row.state === "UNVERIFIABLE"
              ? "unknown"
              : "warning"
        }
      />
    ),
  },
  {
    key: "citation",
    header: "Citation finding",
    render: (row) => row.citation_status,
  },
  {
    key: "confidence",
    header: "Confidence",
    render: (row) => rate(row.confidence),
  },
];

export function RagPreviewPanel({ data }: { data: RagPreview }) {
  const citation = data.citation;
  return (
    <section className="rag-stack" aria-labelledby="rag-fixture-heading">
      <header>
        <h2 id="rag-fixture-heading">Synthetic development preview</h2>
        <p>
          Illustrative metadata and scores. No document or response content is
          included.
        </p>
      </header>
      <Card title="Knowledge repositories and vector collections">
        <div className="rag-grid">
          {data.repositories.map((row) => (
            <dl className="rag-facts" key={row.ref}>
              <div>
                <dt>Repository</dt>
                <dd>{row.label}</dd>
              </div>
              <div>
                <dt>Collection reference</dt>
                <dd>{row.collection_ref}</dd>
              </div>
              <div>
                <dt>Vector backend</dt>
                <dd>{row.backend}</dd>
              </div>
              <div>
                <dt>Dimensions</dt>
                <dd>{row.dimension}</dd>
              </div>
              <div>
                <dt>Vector database health</dt>
                <dd>{row.health}</dd>
              </div>
            </dl>
          ))}
        </div>
      </Card>
      <DocumentInventory data={data} />
      <Card
        title="Source trust and verification"
        description="Trust scores describe source evidence. A verified source can still contain inaccurate claims."
      >
        <div className="rag-grid">
          {data.sources.map((source) => (
            <div key={source.ref} className="rag-chart-group">
              <h3>{source.ref}</h3>
              <dl className="rag-facts">
                <div>
                  <dt>Verification status</dt>
                  <dd>{source.verification_status}</dd>
                </div>
                <div>
                  <dt>Verification time</dt>
                  <dd>
                    {source.verification_at ? (
                      <time dateTime={source.verification_at}>
                        {source.verification_at}
                      </time>
                    ) : (
                      "Unavailable"
                    )}
                  </dd>
                </div>
                <div>
                  <dt>Trust score</dt>
                  <dd>
                    {source.score !== null && (
                      <meter
                        min={0}
                        max={1}
                        value={source.score}
                        aria-hidden="true"
                      />
                    )}{" "}
                    {rate(source.score)}
                  </dd>
                </div>
                <div>
                  <dt>Evidence coverage</dt>
                  <dd>{rate(source.confidence)}</dd>
                </div>
              </dl>
            </div>
          ))}
        </div>
      </Card>
      <Card title="Retrieval assessment history">
        <DataTable
          caption="Synthetic retrieval assessments"
          columns={retrievalColumns}
          rows={data.retrievals}
          getRowId={(row) => row.assessment_id}
        />
      </Card>
      <Card
        title="Citation verification and response grounding"
        description={citation.assessment_id}
      >
        <dl className="rag-facts">
          <div>
            <dt>Report state</dt>
            <dd>{cleanLabel(citation.state)}</dd>
          </div>
          <div>
            <dt>Grounding estimate</dt>
            <dd>{rate(citation.grounding)}</dd>
          </div>
          <div>
            <dt>Citation correctness</dt>
            <dd>{rate(citation.citation_correctness)}</dd>
          </div>
          <div>
            <dt>Evidence confidence</dt>
            <dd>{rate(citation.evidence_confidence)}</dd>
          </div>
        </dl>
        {citation.missing_evidence_warnings.length > 0 && (
          <div>
            <strong>Missing evidence</strong>
            <ul>
              {citation.missing_evidence_warnings.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </div>
        )}
        <DataTable
          caption="Claim evidence states from the synthetic citation assessment"
          columns={claimColumns}
          rows={citation.claims}
          getRowId={(row) => String(row.index)}
        />
      </Card>
    </section>
  );
}
