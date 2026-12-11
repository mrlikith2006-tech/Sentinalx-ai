"use client";

import {
  lazy,
  Suspense,
  useCallback,
  useDeferredValue,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
} from "react";
import type { Core } from "cytoscape";
import { useMutation } from "@tanstack/react-query";
import {
  Activity,
  AlertTriangle,
  Download,
  Expand,
  Focus,
  GitBranch,
  Info,
  RefreshCw,
  ScanSearch,
  ShieldAlert,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useSession } from "@/hooks/use-session";
import { gatewayServices } from "@/services/gateway-api";
import { ApiError } from "@/lib/api/api-error";
import { GraphRequestSchema } from "@/lib/api/schemas";
import {
  EDGE_LABELS,
  EDGE_TYPES,
  NODE_LABELS,
  NODE_TYPES,
  SyntheticGraphFixtureSchema,
  type GraphEdge,
  type GraphNode,
  type GraphVisualization,
  type SyntheticGraphFixture,
} from "@/components/graph-intelligence/types";
import {
  Button,
  Card,
  DataTable,
  EmptyState,
  ErrorState,
  Input,
  LoadingSkeleton,
  MetricCard,
  NotificationMessage,
  Pagination,
  StatusIndicator,
  type DataColumn,
} from "@/components/ui";
const GraphCanvas = lazy(() =>
  import("./graph-canvas").then((module) => ({ default: module.GraphCanvas })),
);

type LayoutName = "cose" | "circle" | "grid" | "breadthfirst" | "concentric";
type GraphSelection = { kind: "node" | "edge"; id: string };
const PAGE_SIZE = 12;
const CANVAS_NODE_LIMIT = 500;
const CANVAS_EDGE_LIMIT = 1500;
function compareIds(current: Iterable<string>, previous: Iterable<string>) {
  const a = new Set(current);
  const b = new Set(previous);
  let added = 0;
  let removed = 0;
  for (const id of a) if (!b.has(id)) added++;
  for (const id of b) if (!a.has(id)) removed++;
  return { added, removed };
}
const TYPE_COLORS: Record<(typeof NODE_TYPES)[number], string> = {
  ai_agent: "#55b4d8",
  tool: "#77c5a7",
  service: "#a69be6",
  session: "#e0b55c",
  resource: "#d98e9b",
  security_event: "#e27678",
  policy: "#96a8bb",
};

function shortId(value: string): string {
  return value.split(":").at(-1) ?? value;
}
function percent(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}
function formatTime(value: string): string {
  return new Date(value)
    .toISOString()
    .replace("T", " ")
    .replace(".000Z", " UTC");
}

function AssessmentRequest({ serverSession }: { serverSession: boolean }) {
  const [graphRef, setGraphRef] = useState("");
  const [evidenceRef, setEvidenceRef] = useState("");
  const [validation, setValidation] = useState("");
  const mutation = useMutation({
    mutationFn: (body: { graph_ref: string; evidence_ref: string }) =>
      gatewayServices.graphIntelligence.analyze(body),
    retry: false,
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setValidation("");
    if (!serverSession) {
      setValidation(
        "A server-verified session is required. The demo graph is not an authorized Gateway graph reference.",
      );
      return;
    }
    const parsed = GraphRequestSchema.safeParse({
      graph_ref: graphRef.trim(),
      evidence_ref: evidenceRef.trim(),
    });
    if (!parsed.success) {
      setValidation(
        "Both authorized graph_ref and evidence_ref values must be valid UUIDs.",
      );
      return;
    }
    mutation.mutate(parsed.data);
  }
  return (
    <Card
      title="Request graph assessment"
      description="POST /api/v1/graph · opaque references only"
    >
      <p className="gi-muted">
        Submit references already authorized for your organization. The response
        confirms queue acceptance only; it does not include graph data, node
        risk, confidence, or a completed result.
      </p>
      <form className="gi-assessment-form" onSubmit={submit}>
        <Input
          label="Graph reference UUID"
          value={graphRef}
          onChange={(event) => setGraphRef(event.target.value)}
          placeholder="Authorized graph_ref"
          autoComplete="off"
          disabled={!serverSession}
          required
        />
        <Input
          label="Evidence reference UUID"
          value={evidenceRef}
          onChange={(event) => setEvidenceRef(event.target.value)}
          placeholder="Authorized evidence_ref"
          autoComplete="off"
          disabled={!serverSession}
          required
        />
        <p className="gi-form-help">
          Do not use the synthetic preview snapshot ID. The endpoint accepts
          UUID references only and backend authorization remains authoritative.
        </p>
        {!serverSession && (
          <p className="gi-form-help" role="status">
            Assessment submission is disabled without a server-verified session.
          </p>
        )}
        {validation && (
          <p className="gi-form-error" role="alert">
            {validation}
          </p>
        )}
        {mutation.isError && (
          <ErrorState
            title="Graph operation was not accepted"
            description={`${mutation.error instanceof ApiError ? mutation.error.userMessage : "The request could not be completed."}${mutation.error instanceof ApiError ? ` Error: ${mutation.error.code}.${mutation.error.requestId ? ` Request ID: ${mutation.error.requestId}.` : ""}` : ""} The request was not retried.`}
          />
        )}
        {mutation.data && (
          <NotificationMessage
            title="Graph operation accepted · results unavailable"
            tone="info"
          >
            Operation ID <code>{mutation.data.data.operation_id}</code>. No
            result polling route is published.
          </NotificationMessage>
        )}
        <Button
          type="submit"
          disabled={!serverSession || mutation.isPending}
          loading={mutation.isPending}
          leadingIcon={<Activity size={15} aria-hidden="true" />}
        >
          Submit graph assessment
        </Button>
      </form>
    </Card>
  );
}

function DetailPanel({
  selection,
  graph,
}: {
  selection?: GraphSelection;
  graph: GraphVisualization;
}) {
  if (!selection)
    return (
      <Card title="Selection details">
        <EmptyState
          title="Select a graph element"
          description="Choose a node or relationship on the canvas, or use the accessible data tables below."
        />
      </Card>
    );
  if (selection.kind === "node") {
    const node = graph.nodes.find((item) => item.node_id === selection.id);
    if (!node) return null;
    return (
      <Card title={NODE_LABELS[node.node_type]} description={node.display_name}>
        <dl className="gi-detail-grid">
          <div>
            <dt>Node ID</dt>
            <dd>
              <code>{node.node_id}</code>
            </dd>
          </div>
          <div>
            <dt>Observed</dt>
            <dd>
              <time dateTime={node.observed_at}>
                {formatTime(node.observed_at)}
              </time>
            </dd>
          </div>
          <div>
            <dt>Advisory risk</dt>
            <dd>
              {node.risk_score === null
                ? "Not assessed in this preview"
                : `${percent(node.risk_score)} · ${node.risk_label ?? "label unavailable"}`}
            </dd>
          </div>
          <div>
            <dt>Assessment confidence</dt>
            <dd>Unavailable · no assessment result is attached</dd>
          </div>
        </dl>
        <div className="gi-attributes">
          <h3>Schema attributes</h3>
          {Object.keys(node.attributes).length ? (
            <dl>
              {Object.entries(node.attributes).map(([key, value]) => (
                <div key={key}>
                  <dt>{key.replaceAll("_", " ")}</dt>
                  <dd>
                    {typeof value === "boolean"
                      ? value
                        ? "True"
                        : "False"
                      : String(value)}
                  </dd>
                </div>
              ))}
            </dl>
          ) : (
            <p>No attributes are present.</p>
          )}
        </div>
      </Card>
    );
  }
  const edge = graph.edges.find((item) => item.edge_id === selection.id);
  if (!edge) return null;
  return (
    <Card
      title={EDGE_LABELS[edge.edge_type]}
      description="Observed relationship in the generated synthetic snapshot"
    >
      <dl className="gi-detail-grid">
        <div>
          <dt>Relationship ID</dt>
          <dd>
            <code>{edge.edge_id}</code>
          </dd>
        </div>
        <div>
          <dt>Source</dt>
          <dd>
            <code>{edge.source_id}</code>
          </dd>
        </div>
        <div>
          <dt>Target</dt>
          <dd>
            <code>{edge.target_id}</code>
          </dd>
        </div>
        <div>
          <dt>Observed</dt>
          <dd>
            <time dateTime={edge.observed_at}>
              {formatTime(edge.observed_at)}
            </time>
          </dd>
        </div>
        <div>
          <dt>Advisory risk</dt>
          <dd>
            {edge.risk_score === null
              ? "Not assessed in this preview"
              : `${percent(edge.risk_score)} · ${edge.risk_label ?? "label unavailable"}`}
          </dd>
        </div>
      </dl>
      <p className="gi-correlation-note">
        <Info size={14} aria-hidden="true" />A graph association records a
        modeled relationship in synthetic data. It does not establish that one
        node caused an event or outcome.
      </p>
      <div className="gi-attributes">
        <h3>Relationship attributes</h3>
        <dl>
          {Object.entries(edge.attributes).map(([key, value]) => (
            <div key={key}>
              <dt>{key.replaceAll("_", " ")}</dt>
              <dd>
                {typeof value === "boolean"
                  ? value
                    ? "True"
                    : "False"
                  : String(value)}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </Card>
  );
}

function GraphLegend() {
  return (
    <Card
      title="Graph legend"
      description="Node shapes and relationship types follow graph schema v1.0.0."
    >
      <div className="gi-legend-grid">
        <div>
          <h3>Node types</h3>
          <ul>
            {NODE_TYPES.map((type) => (
              <li key={type}>
                <span
                  className="gi-legend-dot"
                  style={{ backgroundColor: TYPE_COLORS[type] }}
                  aria-hidden="true"
                />
                <span>{NODE_LABELS[type]}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h3>Relationship types</h3>
          <ul>
            {EDGE_TYPES.map((type) => (
              <li key={type}>
                <span className="gi-legend-line" aria-hidden="true" />
                <span>{EDGE_LABELS[type]}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <p className="gi-legend-note">
        Risk colors are omitted because this demo fixture contains no model
        scores or risk categories.
      </p>
    </Card>
  );
}

export function GraphIntelligenceDashboard() {
  const { state } = useSession();
  const serverSession =
    state.status === "authenticated" && state.session?.source === "server";
  const [fixture, setFixture] = useState<SyntheticGraphFixture>();
  const [loadError, setLoadError] = useState("");
  const [fixtureAttempt, retryFixture] = useState(0);
  const [organizationId, setOrganizationId] = useState("");
  const [snapshotIndex, setSnapshotIndex] = useState(0);
  const [compareIndex, setCompareIndex] = useState(1);
  const [layout, setLayout] = useState<LayoutName>("cose");
  const [search, setSearch] = useState("");
  const deferredSearch = useDeferredValue(search);
  const [nodeTypes, setNodeTypes] = useState<Set<string>>(
    () => new Set(NODE_TYPES),
  );
  const [edgeTypes, setEdgeTypes] = useState<Set<string>>(
    () => new Set(EDGE_TYPES),
  );
  const [riskFilter, setRiskFilter] = useState("all");
  const [selection, setSelection] = useState<GraphSelection>();
  const [nodeOffset, setNodeOffset] = useState(0);
  const [edgeOffset, setEdgeOffset] = useState(0);
  const graphRef = useRef<Core | null>(null);
  const [canvasReady, setCanvasReady] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    void fetch("/fixtures/graph-synthetic-demo.json", {
      signal: controller.signal,
      cache: "force-cache",
    })
      .then((response) => {
        if (!response.ok)
          throw new Error(`Fixture request returned ${response.status}.`);
        return response.json() as Promise<unknown>;
      })
      .then((payload) => {
        const parsed = SyntheticGraphFixtureSchema.safeParse(payload);
        if (!parsed.success)
          throw new Error(
            "The synthetic graph fixture does not match its published visualization schema.",
          );
        setFixture(parsed.data);
        setOrganizationId(parsed.data.organizations[0]?.organization_id ?? "");
      })
      .catch(() => {
        if (!controller.signal.aborted)
          setLoadError("Graph fixture could not be loaded.");
      });
    return () => controller.abort();
  }, [fixtureAttempt]);

  const organization = fixture?.organizations.find(
    (item) => item.organization_id === organizationId,
  );
  const snapshot = organization?.snapshots[snapshotIndex];
  const compareSnapshot = organization?.snapshots[compareIndex];
  const graph = snapshot?.graph;

  const filteredNodes = useMemo(() => {
    if (!graph) return [];
    const query = deferredSearch.trim().toLowerCase();
    return graph.nodes.filter((node) => {
      if (!nodeTypes.has(node.node_type)) return false;
      if (riskFilter === "unscored" && node.risk_score !== null) return false;
      if (riskFilter === "scored" && node.risk_score === null) return false;
      if (
        ["BENIGN", "SUSPICIOUS", "HIGH_RISK", "UNKNOWN"].includes(riskFilter) &&
        node.risk_label !== riskFilter
      )
        return false;
      return (
        !query ||
        `${node.display_name} ${node.node_id} ${node.node_type}`
          .toLowerCase()
          .includes(query)
      );
    });
  }, [graph, nodeTypes, riskFilter, deferredSearch]);
  const nodeIds = useMemo(
    () => new Set(filteredNodes.map((node) => node.node_id)),
    [filteredNodes],
  );
  const filteredEdges = useMemo(
    () =>
      graph?.edges.filter(
        (edge) =>
          edgeTypes.has(edge.edge_type) &&
          nodeIds.has(edge.source_id) &&
          nodeIds.has(edge.target_id),
      ) ?? [],
    [edgeTypes, graph, nodeIds],
  );
  const canvasData = useMemo(() => {
    const nodes =
      filteredNodes.length <= CANVAS_NODE_LIMIT
        ? filteredNodes
        : filteredNodes.slice(0, CANVAS_NODE_LIMIT);
    const ids =
      nodes === filteredNodes
        ? nodeIds
        : new Set(nodes.map((node) => node.node_id));
    const edges =
      nodes === filteredNodes && filteredEdges.length <= CANVAS_EDGE_LIMIT
        ? filteredEdges
        : filteredEdges
            .filter(
              (edge) => ids.has(edge.source_id) && ids.has(edge.target_id),
            )
            .slice(0, CANVAS_EDGE_LIMIT);
    return { nodes, edges };
  }, [filteredNodes, filteredEdges, nodeIds]);
  const visibleSelection =
    selection &&
    (selection.kind === "node"
      ? nodeIds.has(selection.id)
      : filteredEdges.some((edge) => edge.edge_id === selection.id))
      ? selection
      : undefined;

  const nodePage = filteredNodes.slice(nodeOffset, nodeOffset + PAGE_SIZE);
  const edgePage = filteredEdges.slice(edgeOffset, edgeOffset + PAGE_SIZE);
  const nodeColumns: readonly DataColumn<GraphNode>[] = [
    {
      key: "node_id",
      header: "Node",
      render: (node) => (
        <button
          type="button"
          className="gi-table-select"
          aria-pressed={visibleSelection?.id === node.node_id}
          onClick={() => selectElement({ kind: "node", id: node.node_id })}
        >
          <span
            className="gi-type-dot"
            style={{ backgroundColor: TYPE_COLORS[node.node_type] }}
            aria-hidden="true"
          />
          {shortId(node.node_id)}
          <small>{NODE_LABELS[node.node_type]}</small>
        </button>
      ),
    },
    {
      key: "risk",
      header: "Model assessment",
      render: (node) => (
        <span>
          {node.risk_score === null
            ? "Not scored"
            : `${percent(node.risk_score)} · ${node.risk_label ?? "Unlabeled"}`}
        </span>
      ),
    },
    {
      key: "observed_at",
      header: "Observed at",
      render: (node) => (
        <time dateTime={node.observed_at}>{formatTime(node.observed_at)}</time>
      ),
    },
  ];
  const edgeColumns: readonly DataColumn<GraphEdge>[] = [
    {
      key: "edge_id",
      header: "Relationship",
      render: (edge) => (
        <button
          type="button"
          className="gi-table-select"
          aria-pressed={visibleSelection?.id === edge.edge_id}
          onClick={() => selectElement({ kind: "edge", id: edge.edge_id })}
        >
          <span>{EDGE_LABELS[edge.edge_type]}</span>
          <small>
            {shortId(edge.source_id)} → {shortId(edge.target_id)}
          </small>
        </button>
      ),
    },
    {
      key: "risk",
      header: "Model assessment",
      render: (edge) => (
        <span>
          {edge.risk_score === null
            ? "Not scored"
            : `${percent(edge.risk_score)} · ${edge.risk_label ?? "Unlabeled"}`}
        </span>
      ),
    },
  ];

  function selectElement(next?: GraphSelection) {
    setSelection(next);
    if (!next || !graphRef.current) return;
    const element = graphRef.current.getElementById(next.id);
    if (element.empty()) return;
    element.select();
    graphRef.current.center(element);
    graphRef.current.zoom(Math.max(graphRef.current.zoom(), 1));
  }

  function toggle(
    setter: (value: Set<string>) => void,
    current: Set<string>,
    value: string,
  ) {
    const updated = new Set(current);
    if (updated.has(value)) updated.delete(value);
    else updated.add(value);
    setter(updated);
    setNodeOffset(0);
    setEdgeOffset(0);
  }

  function exportVisibleGraph() {
    if (!graph || !fixture || deferredSearch !== search) return;
    const payload = {
      schema_version: graph.schema_version,
      source: fixture.source,
      synthetic: true,
      advisory_only: true,
      authorization_effect: "none",
      snapshot: {
        organization_id: graph.organization_id,
        snapshot_id: graph.snapshot_id,
        cutoff: graph.cutoff,
      },
      filters: {
        node_types: [...nodeTypes],
        edge_types: [...edgeTypes],
        risk_filter: riskFilter,
        search,
      },
      nodes: filteredNodes,
      edges: filteredEdges,
      ground_truth_labels_included: false,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `sentinelai-synthetic-graph-${graph.snapshot_id.replaceAll(":", "-")}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  const onGraphReady = useCallback((instance: Core | null) => {
    graphRef.current = instance;
    setCanvasReady(Boolean(instance));
  }, []);
  const onGraphSelect = useCallback((id?: string) => {
    if (!id) {
      setSelection(undefined);
      return;
    }
    const kind = graphRef.current?.getElementById(id).isNode()
      ? "node"
      : "edge";
    setSelection({ kind, id });
  }, []);

  const stats = snapshot?.statistics;
  const { added: addedNodes, removed: removedNodes } = useMemo(
    () =>
      compareIds(
        graph?.nodes.map((node) => node.node_id) ?? [],
        compareSnapshot?.graph.nodes.map((node) => node.node_id) ?? [],
      ),
    [graph, compareSnapshot],
  );
  const { added: addedEdges, removed: removedEdges } = useMemo(
    () =>
      compareIds(
        graph?.edges.map((edge) => edge.edge_id) ?? [],
        compareSnapshot?.graph.edges.map((edge) => edge.edge_id) ?? [],
      ),
    [graph, compareSnapshot],
  );
  const loadedCount = stats ? stats.node_count + stats.edge_count : 0;

  return (
    <div className="graph-intelligence" id="graph-intelligence-main">
      <header className="gi-header">
        <div>
          <p className="gi-eyebrow">
            <GitBranch size={14} aria-hidden="true" /> ML INTELLIGENCE / GRAPH
            ANALYSIS
          </p>
          <h1>Graph intelligence</h1>
          <p>
            Explore typed agent, tool, service, session, resource, event and
            policy relationships. Graph associations are statistical context,
            not evidence of causation or authorization decisions.
          </p>
        </div>
        <StatusIndicator
          label="Synthetic demonstration · advisory"
          tone="synthetic"
          icon={<ShieldAlert size={13} />}
        />
      </header>

      <div className="gi-synthetic-banner" role="status">
        <AlertTriangle size={16} aria-hidden="true" />
        <div>
          <strong>Synthetic graph preview</strong>
          <p>
            Generated deterministically from the existing graph schema. It is
            not a live organization graph and contains no model scores or
            ground-truth labels. The Gateway and Digital Twin contracts do not
            currently expose graph snapshot reads or exports.
          </p>
        </div>
      </div>
      {state.session?.source === "development-mock" && (
        <div className="gi-mock-banner" role="status">
          DEVELOPMENT MOCK IDENTITY · assessment operations are disabled;
          synthetic preview remains local demonstration data.
        </div>
      )}
      {!serverSession && state.session?.source !== "development-mock" && (
        <div className="gi-mock-banner" role="status">
          A verified server session is required for organization-scoped
          assessment operations. The synthetic preview does not grant access to
          protected graphs.
        </div>
      )}

      <section
        className="gi-metrics"
        aria-label="Current synthetic graph snapshot statistics"
      >
        <MetricCard
          label="Nodes"
          value={stats?.node_count ?? "Loading"}
          detail="Current generated snapshot"
          icon={<GitBranch size={16} />}
        />
        <MetricCard
          label="Relationships"
          value={stats?.edge_count ?? "Loading"}
          detail="Typed edges in this snapshot"
          icon={<Activity size={16} />}
        />
        <MetricCard
          label="Components"
          value={stats?.weak_components ?? "Loading"}
          detail="Weakly connected components"
          icon={<Expand size={16} />}
        />
        <MetricCard
          label="Risk assessment"
          value="Unavailable"
          detail="No model output is bundled in the demo."
          icon={<ShieldAlert size={16} />}
        />
        <MetricCard
          label="Assessment confidence"
          value="Unavailable"
          detail="No assessment response is attached."
          icon={<Info size={16} />}
        />
      </section>

      {loadError ? (
        <ErrorState
          title="Graph demonstration unavailable"
          description={loadError}
          retry={() => {
            setLoadError("");
            retryFixture((value) => value + 1);
          }}
        />
      ) : !fixture || !graph ? (
        <Card className="gi-explorer-loading" title="Graph explorer">
          <LoadingSkeleton lines={5} />
        </Card>
      ) : (
        <>
          <Card
            title="Graph explorer"
            description={`${graph.nodes.length} generated nodes · ${graph.edges.length} generated relationships · rendering limited to one snapshot and 500 nodes maximum`}
            className="gi-explorer-card"
            action={
              <Button
                variant="secondary"
                size="sm"
                leadingIcon={<Download size={14} />}
                onClick={exportVisibleGraph}
                disabled={search !== deferredSearch}
              >
                Export visible JSON
              </Button>
            }
          >
            <div className="gi-filter-grid">
              <label className="gi-control">
                <span>Organization (synthetic)</span>
                <select
                  value={organizationId}
                  onChange={(event) => {
                    setOrganizationId(event.target.value);
                    setSnapshotIndex(0);
                    setCompareIndex(1);
                    setSelection(undefined);
                  }}
                  aria-label="Filter synthetic organization"
                >
                  {fixture.organizations.map((item) => (
                    <option
                      key={item.organization_id}
                      value={item.organization_id}
                    >
                      {item.organization_id} · {item.split}
                    </option>
                  ))}
                </select>
              </label>
              <label className="gi-control">
                <span>Graph snapshot</span>
                <select
                  value={snapshotIndex}
                  onChange={(event) => {
                    setSnapshotIndex(Number(event.target.value));
                    setSelection(undefined);
                  }}
                  aria-label="Select graph snapshot"
                >
                  {organization?.snapshots.map((item, index) => (
                    <option key={item.graph.snapshot_id} value={index}>
                      {item.graph.snapshot_id} ·{" "}
                      {new Date(item.graph.cutoff).toLocaleDateString()}
                    </option>
                  ))}
                </select>
              </label>
              <label className="gi-control">
                <span>Layout</span>
                <select
                  value={layout}
                  onChange={(event) =>
                    setLayout(event.target.value as LayoutName)
                  }
                  aria-label="Graph layout"
                >
                  <option value="cose">Force-directed</option>
                  <option value="breadthfirst">Layered</option>
                  <option value="concentric">Concentric</option>
                  <option value="circle">Circle</option>
                  <option value="grid">Grid</option>
                </select>
              </label>
              <label className="gi-control">
                <span>Risk category filter</span>
                <select
                  value={riskFilter}
                  onChange={(event) => setRiskFilter(event.target.value)}
                  aria-label="Filter graph by advisory risk category"
                >
                  <option value="all">All categories · scores absent</option>
                  <option value="unscored">Unscored elements</option>
                  <option value="scored">Scored elements</option>
                  <option value="BENIGN">BENIGN · absent in fixture</option>
                  <option value="SUSPICIOUS">
                    SUSPICIOUS · absent in fixture
                  </option>
                  <option value="HIGH_RISK">
                    HIGH_RISK · absent in fixture
                  </option>
                  <option value="UNKNOWN">UNKNOWN · absent in fixture</option>
                </select>
              </label>
              <Input
                label="Search nodes"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value);
                  setNodeOffset(0);
                  setEdgeOffset(0);
                }}
                placeholder="Node name, ID or type"
                leadingIcon={<ScanSearch size={15} />}
              />
            </div>

            <div className="gi-type-filters">
              <fieldset>
                <legend>Node types</legend>
                {NODE_TYPES.map((type) => (
                  <label key={type}>
                    <input
                      type="checkbox"
                      checked={nodeTypes.has(type)}
                      onChange={() => toggle(setNodeTypes, nodeTypes, type)}
                    />
                    <span
                      className="gi-type-dot"
                      style={{ backgroundColor: TYPE_COLORS[type] }}
                      aria-hidden="true"
                    />
                    {NODE_LABELS[type]}
                  </label>
                ))}
              </fieldset>
              <fieldset>
                <legend>Relationship types</legend>
                {EDGE_TYPES.map((type) => (
                  <label key={type}>
                    <input
                      type="checkbox"
                      checked={edgeTypes.has(type)}
                      onChange={() => toggle(setEdgeTypes, edgeTypes, type)}
                    />
                    {EDGE_LABELS[type]}
                  </label>
                ))}
              </fieldset>
            </div>

            <div
              className="gi-canvas-toolbar"
              role="group"
              aria-label="Graph viewport controls"
            >
              <Button
                variant="secondary"
                size="sm"
                disabled={!canvasReady}
                aria-label="Zoom in"
                leadingIcon={<ZoomIn size={14} />}
                onClick={() => {
                  const cy = graphRef.current;
                  if (cy)
                    cy.zoom({
                      level: Math.min(3.4, cy.zoom() * 1.2),
                      renderedPosition: {
                        x: cy.width() / 2,
                        y: cy.height() / 2,
                      },
                    });
                }}
              >
                Zoom in
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!canvasReady}
                aria-label="Zoom out"
                leadingIcon={<ZoomOut size={14} />}
                onClick={() => {
                  const cy = graphRef.current;
                  if (cy)
                    cy.zoom({
                      level: Math.max(0.18, cy.zoom() / 1.2),
                      renderedPosition: {
                        x: cy.width() / 2,
                        y: cy.height() / 2,
                      },
                    });
                }}
              >
                Zoom out
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!canvasReady}
                aria-label="Fit graph to view"
                leadingIcon={<Focus size={14} />}
                onClick={() => graphRef.current?.fit(undefined, 38)}
              >
                Fit graph
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={!canvasReady}
                aria-label="Reset view: reset graph zoom and pan"
                leadingIcon={<RefreshCw size={14} />}
                onClick={() => {
                  const cy = graphRef.current;
                  if (cy) {
                    cy.zoom(1);
                    cy.center();
                  }
                }}
              >
                Reset view
              </Button>
              <span>
                {filteredNodes.length} nodes · {filteredEdges.length}{" "}
                relationships after filters
              </span>
            </div>
            {filteredNodes.length ? (
              <Suspense
                fallback={
                  <div className="gi-canvas" role="status">
                    <LoadingSkeleton />
                  </div>
                }
              >
                <GraphCanvas
                  nodes={canvasData.nodes}
                  edges={canvasData.edges}
                  layout={layout}
                  selectedElementId={visibleSelection?.id}
                  onSelect={onGraphSelect}
                  onReady={onGraphReady}
                />
              </Suspense>
            ) : (
              <EmptyState
                title="No graph elements match these filters"
                description="Adjust node type, relationship, search or advisory category filters. Risk category filtering returns no results when a category is absent from the score payload."
              />
            )}
            <div className="gi-graph-footnote">
              <Info size={14} aria-hidden="true" />
              <span>
                Canvas renders up to 500 nodes and 1,500 edges. The paginated
                tables retain every matching record. The current fixture has{" "}
                {loadedCount} total elements. Canvas edge labels are omitted to
                reduce visual density; inspect a selected relationship or use
                its table below.
              </span>
            </div>
          </Card>

          <div className="gi-detail-layout">
            <DetailPanel selection={visibleSelection} graph={graph} />
            <Card
              title="Snapshot statistics"
              description={`Descriptive graph properties · ${graph.snapshot_id}`}
            >
              <dl className="gi-stats-grid">
                <div>
                  <dt>Average degree</dt>
                  <dd>{stats?.average_degree.toFixed(2) ?? "Unavailable"}</dd>
                </div>
                <div>
                  <dt>Maximum degree</dt>
                  <dd>{stats?.max_degree ?? "Unavailable"}</dd>
                </div>
                <div>
                  <dt>Largest component</dt>
                  <dd>
                    {stats
                      ? percent(stats.largest_component_fraction)
                      : "Unavailable"}
                  </dd>
                </div>
                <div>
                  <dt>Clustering coefficient</dt>
                  <dd>
                    {stats
                      ? stats.clustering_coefficient.toFixed(3)
                      : "Unavailable"}
                  </dd>
                </div>
                <div>
                  <dt>Isolated nodes</dt>
                  <dd>{stats?.isolated_nodes ?? "Unavailable"}</dd>
                </div>
                <div>
                  <dt>Snapshot cutoff</dt>
                  <dd>
                    <time dateTime={graph.cutoff}>
                      {formatTime(graph.cutoff)}
                    </time>
                  </dd>
                </div>
              </dl>
              <p className="gi-muted">
                These are structural summaries of generated data; they are not
                compromise probabilities or causal evidence.
              </p>
            </Card>
          </div>

          <Card
            title="Temporal snapshot comparison"
            description="Compares node and relationship identifiers between two synthetic snapshots from the same organization."
          >
            <div className="gi-compare-controls">
              <label className="gi-control">
                <span>Compare against snapshot</span>
                <select
                  value={compareIndex}
                  onChange={(event) =>
                    setCompareIndex(Number(event.target.value))
                  }
                  aria-label="Select comparison snapshot"
                >
                  {organization?.snapshots.map((item, index) => (
                    <option key={item.graph.snapshot_id} value={index}>
                      {item.graph.snapshot_id} ·{" "}
                      {new Date(item.graph.cutoff).toLocaleDateString()}
                    </option>
                  ))}
                </select>
              </label>
              <p>
                Added nodes{" "}
                <strong>
                  {compareIndex === snapshotIndex ? "—" : addedNodes}
                </strong>
                <span aria-hidden="true">·</span> Removed nodes{" "}
                <strong>
                  {compareIndex === snapshotIndex ? "—" : removedNodes}
                </strong>
                <span aria-hidden="true">·</span> Added relationships{" "}
                <strong>
                  {compareIndex === snapshotIndex ? "—" : addedEdges}
                </strong>
                <span aria-hidden="true">·</span> Removed relationships{" "}
                <strong>
                  {compareIndex === snapshotIndex ? "—" : removedEdges}
                </strong>
              </p>
            </div>
            <p className="gi-muted">
              Identifier differences describe generated graph structure only;
              changes are not a causal explanation or risk assessment.
            </p>
          </Card>

          <div className="gi-table-grid">
            <Card
              title="Accessible node table"
              description={`${filteredNodes.length} filtered nodes · paginated for keyboard and screen-reader access`}
            >
              <DataTable
                caption="Synthetic graph nodes; use Select node controls to inspect elements"
                columns={nodeColumns}
                rows={nodePage}
                getRowId={(node) => node.node_id}
                empty={
                  <EmptyState
                    title="No visible nodes"
                    description="No nodes match the selected filters."
                  />
                }
              />
              <Pagination
                offset={nodeOffset}
                limit={PAGE_SIZE}
                hasMore={nodeOffset + PAGE_SIZE < filteredNodes.length}
                onOffsetChange={setNodeOffset}
                label="Graph nodes"
              />
            </Card>
            <Card
              title="Accessible relationship table"
              description={`${filteredEdges.length} filtered relationships · relationships are associations, not causal claims`}
            >
              <DataTable
                caption="Synthetic graph relationships; use Select relationship controls to inspect elements"
                columns={edgeColumns}
                rows={edgePage}
                getRowId={(edge) => edge.edge_id}
                empty={
                  <EmptyState
                    title="No visible relationships"
                    description="No relationships match the selected filters."
                  />
                }
              />
              <Pagination
                offset={edgeOffset}
                limit={PAGE_SIZE}
                hasMore={edgeOffset + PAGE_SIZE < filteredEdges.length}
                onOffsetChange={setEdgeOffset}
                label="Graph relationships"
              />
            </Card>
          </div>

          <GraphLegend />
        </>
      )}

      <div className="gi-bottom-grid">
        <AssessmentRequest serverSession={serverSession} />
        <Card
          title="Inference limits"
          description="DeepSeek's published Gateway v1 operation contract"
        >
          <ul className="gi-limits">
            <li>
              Graph risk scores and confidence are not available from the
              assessment receipt.
            </li>
            <li>
              Risk categories are model assessments, not confirmed incidents or
              authorization decisions.
            </li>
            <li>Fixture attributes and links are synthetic and non-causal.</li>
            <li>Real-world graph mapping or discovery is out of scope.</li>
            <li>
              Only the backend can authorize access to organization graph
              references.
            </li>
          </ul>
        </Card>
      </div>
      <footer className="gi-footer">
        <span>
          Fixture schema: graph visualization v1.0.0 · seed{" "}
          {fixture?.seed ?? "—"} · no risk scores or ground-truth labels
          exported.
        </span>
        <span>
          Data provenance: generated demonstration fixture; not live security
          intelligence.
        </span>
      </footer>
    </div>
  );
}
