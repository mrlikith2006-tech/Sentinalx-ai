import { useEffect, useRef, useState, type FormEvent } from "react";
import { useAppStore } from "@/store/app-store";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ScrollableRegion,
  Button,
  Card,
  ConfirmationDialog,
  DataTable,
  EmptyState,
  ErrorState,
  Input,
  LoadingSkeleton,
  MetricCard,
  Pagination,
  SelectField,
  Timeline,
  type DataColumn,
} from "@/components/ui";
import {
  digitalTwinApi,
  type Simulation,
  type SimulationResult,
  type TwinAction,
  type TwinState,
} from "@/services/digital-twin-api";
import {
  downloadJson,
  errorText,
  publishedScenarios,
  readable,
} from "./twin-artifacts";

type Scope = readonly ["twin", string, string];
const active = (state?: TwinState) => state === "running" || state === "paused";
const label = (state: TwinState) =>
  state === "pending" ? "Pending (created)" : state.toUpperCase();
const displayTime = (timestamp: string) => (
  <time dateTime={timestamp}>{timestamp}</time>
);
const simulationOptions = (runs: Simulation[]) =>
  runs.map((run) => ({
    value: run.simulation_id,
    label: `${run.name} · ${label(run.state)}`,
  }));

export function ScenarioCatalog({
  scope,
  onCreated,
}: {
  scope?: Scope;
  onCreated?: (id: string) => void;
}) {
  const [category, setCategory] = useState("normal");
  const [selected, setSelected] = useState("");
  const [name, setName] = useState("");
  const catalog = useQuery({
    queryKey: [...(scope ?? ["twin-offline"]), "catalog"],
    queryFn: ({ signal }) => digitalTwinApi.catalog(signal),
    enabled: Boolean(scope),
    retry: false,
  });
  const client = useQueryClient();
  const creation = useMutation({
    mutationFn: (scenarioId: string) => {
      if (!scope) throw new Error("Twin connection unavailable");
      return digitalTwinApi.create(scope[1], { name, scenario_id: scenarioId });
    },
    retry: false,
    gcTime: 0,
    onSuccess: async (run) => {
      if (!scope) return;
      setName("");
      onCreated?.(run.simulation_id);
      await client.invalidateQueries({ queryKey: scope });
    },
  });
  const scenarios = catalog.data?.items ?? publishedScenarios;
  const scenario =
    scenarios.find((row) => row.scenario_id === selected) ?? scenarios[0];
  const canCreate = Boolean(
    scope &&
    catalog.isSuccess &&
    scenario &&
    name.trim() &&
    !creation.isPending,
  );
  const categories = [
    { value: "normal", label: "Normal operations" },
    { value: "authorization", label: "Authorization validation" },
    { value: "privacy", label: "Privacy validation" },
    { value: "reliability", label: "Reliability validation" },
  ];
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (canCreate && scenario) creation.mutate(scenario.scenario_id);
  }

  return (
    <Card
      title="Simulation scenarios"
      description="Select an approved scenario and review its fixed parameters before creating a run."
    >
      <SelectField
        label="Scenario category"
        options={categories}
        value={category}
        onChange={(event) => setCategory(event.target.value)}
      />
      {category === "normal" ? (
        <>
          {scope && catalog.isError && (
            <ErrorState
              title="Live scenario catalog unavailable"
              description={errorText(catalog.error)}
              retry={() => void catalog.refetch()}
            />
          )}
          <p>
            {catalog.data
              ? "Twin service catalog"
              : "Published Cline catalog · reference only"}
          </p>
          {scenario ? (
            <form className="twin-stack" onSubmit={submit}>
              <SelectField
                label="Normal operations scenario"
                value={scenario.scenario_id}
                onChange={(event) => setSelected(event.target.value)}
                options={scenarios.map((row) => ({
                  value: row.scenario_id,
                  label: readable(row.scenario_id),
                }))}
                disabled={creation.isPending}
              />
              <div>
                <p>{scenario.objective}</p>
                <dl className="twin-facts">
                  <div>
                    <dt>Scenario seed</dt>
                    <dd>{scenario.seed}</dd>
                  </div>
                  <div>
                    <dt>Time limit</dt>
                    <dd>{scenario.time_limit_seconds} s</dd>
                  </div>
                  <div>
                    <dt>Fictional participants</dt>
                    <dd>{scenario.participants.join(", ")}</dd>
                  </div>
                  <div>
                    <dt>Fictional resources</dt>
                    <dd>{scenario.resources.join(", ")}</dd>
                  </div>
                </dl>
                <p>
                  Expected outcomes: {scenario.expected_outcomes.join("; ")}.
                </p>
              </div>
              {scope && (
                <>
                  <Input
                    label="Synthetic simulation name"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    required
                    maxLength={128}
                    disabled={creation.isPending}
                  />
                  <div>
                    <Button
                      type="submit"
                      loading={creation.isPending}
                      disabled={!canCreate}
                    >
                      Create simulation
                    </Button>
                  </div>
                </>
              )}
            </form>
          ) : (
            <EmptyState
              title="No registered scenarios returned"
              description="Creation requires a scenario from the current service catalog."
            />
          )}
          {creation.isError && (
            <ErrorState
              title="Simulation creation failed"
              description={errorText(creation.error)}
            />
          )}
          {creation.data && (
            <p role="status">
              Simulation created · {label(creation.data.state)}.
            </p>
          )}
        </>
      ) : (
        <EmptyState
          title="Research suite · execution unavailable"
          description={`${categories.find((item) => item.value === category)?.label} is available as a research category. The Twin REST scenario registry exposes normal operations for execution. See the published research results below.`}
        />
      )}
    </Card>
  );
}

function RunEvents({ scope, run }: { scope: Scope; run: Simulation }) {
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: [...scope, "events", run.simulation_id, run.state, offset],
    queryFn: ({ signal }) =>
      digitalTwinApi.events(run.simulation_id, offset, signal),
    retry: false,
    refetchInterval: (query) =>
      active(run.state) && query.state.status !== "error" ? 5000 : false,
  });
  return (
    <Card
      title="Simulation event timeline"
      description="Actual events returned by REST polling. The service may publish events in batches."
    >
      {query.isPending && <LoadingSkeleton />}
      {query.isError && (
        <ErrorState
          title="Simulation events unavailable"
          description={errorText(query.error)}
          retry={() => void query.refetch()}
        />
      )}
      {query.data && (
        <>
          {query.data.items.length ? (
            <Timeline
              label="Returned Twin events"
              items={query.data.items.map((event) => ({
                id: event.event_id,
                title: `${event.kind} · ${event.severity}`,
                timestamp: event.occurred_at,
                description: [
                  event.activity,
                  event.correlation_id
                    ? `Correlation ${event.correlation_id}`
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · "),
              }))}
            />
          ) : (
            <EmptyState
              title="No events returned"
              description="The service has not published events for this page."
            />
          )}
          <Pagination
            offset={query.data.offset}
            limit={query.data.limit}
            hasMore={query.data.has_more}
            onOffsetChange={setOffset}
            label="Simulation event page"
          />
        </>
      )}
    </Card>
  );
}

function resultMetrics(value?: SimulationResult) {
  if (!value) return {};
  const { metrics, scenario, outcome, events_generated, events, sessions } =
    value.report;
  return {
    ...(scenario !== undefined && { scenario }),
    ...(outcome !== undefined && { outcome }),
    ...(events_generated !== undefined && { events_generated }),
    ...(events !== undefined && { events }),
    ...(sessions !== undefined && { sessions }),
    ...metrics,
  };
}

function RunResults({
  scope,
  run,
  runs,
}: {
  scope: Scope;
  run: Simulation;
  runs: Simulation[];
}) {
  const [comparisonId, setComparisonId] = useState("");
  const result = useQuery({
    queryKey: [...scope, "result", run.simulation_id, run.state],
    queryFn: ({ signal }) => digitalTwinApi.result(run.simulation_id, signal),
    retry: false,
    refetchInterval: (query) =>
      active(run.state) && query.state.status !== "error" ? 5000 : false,
  });
  const comparisonRuns = runs.filter(
    (row) =>
      row.simulation_id !== run.simulation_id && row.state === "completed",
  );
  const comparisonRun = comparisonRuns.find(
    (row) => row.simulation_id === comparisonId,
  );
  const other = useQuery({
    queryKey: [...scope, "comparison", comparisonRun?.simulation_id],
    queryFn: ({ signal }) =>
      digitalTwinApi.result(comparisonRun!.simulation_id, signal),
    enabled: Boolean(comparisonRun),
    retry: false,
  });
  const first = new Map(Object.entries(resultMetrics(result.data)));
  const second = new Map(
    Object.entries(resultMetrics(comparisonRun ? other.data : undefined)),
  );
  const keys = [...new Set([...first.keys(), ...second.keys()])];
  return (
    <Card
      title="Simulation results"
      action={
        result.data &&
        first.size > 0 && (
          <Button
            variant="secondary"
            onClick={() =>
              downloadJson("sentinelai-simulation-result.json", {
                source: "digital_twin_service",
                synthetic: true,
                result: result.data,
              })
            }
          >
            Export simulation JSON
          </Button>
        )
      }
    >
      {result.isPending && <LoadingSkeleton />}
      {result.isError && (
        <ErrorState
          title="Simulation result unavailable"
          description={errorText(result.error)}
          retry={() => void result.refetch()}
        />
      )}
      {result.data && (
        <>
          <p>
            Reported result state: {label(result.data.state)}.{" "}
            {result.data.completed_at ? (
              <>Completed {displayTime(result.data.completed_at)}.</>
            ) : (
              "Completion timestamp unavailable."
            )}
          </p>
          {!first.size && (
            <EmptyState
              title="No result report returned"
              description="A lifecycle state or event count alone does not supply a result."
            />
          )}
          {comparisonRuns.length > 0 && (
            <SelectField
              label="Compare with a completed run on this page"
              value={comparisonRun?.simulation_id ?? ""}
              options={simulationOptions(comparisonRuns)}
              onChange={(event) => setComparisonId(event.target.value)}
            />
          )}
          {other.isFetching && comparisonRun && <LoadingSkeleton />}
          {other.isError && comparisonRun && (
            <ErrorState
              title="Comparison result unavailable"
              description={errorText(other.error)}
            />
          )}
          {comparisonRun && other.data && !second.size && (
            <p>The comparison run returned an empty report.</p>
          )}
          {keys.length > 0 && (
            <ScrollableRegion
              label="Simulation metric comparison"
              className="twin-table-scroll"
            >
              <table>
                <caption>
                  Reported metrics. Values from different scenarios may use
                  different workloads.
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Metric</th>
                    <th scope="col">{run.name}</th>
                    {comparisonRun && <th scope="col">{comparisonRun.name}</th>}
                  </tr>
                </thead>
                <tbody>
                  {keys.map((key) => (
                    <tr key={key}>
                      <th scope="row">{readable(key)}</th>
                      <td>{first.get(key) ?? "Unavailable"}</td>
                      {comparisonRun && (
                        <td>{second.get(key) ?? "Unavailable"}</td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </ScrollableRegion>
          )}
        </>
      )}
    </Card>
  );
}

function SelectedRun({
  scope,
  id,
  runs,
}: {
  scope: Scope;
  id: string;
  runs: Simulation[];
}) {
  const client = useQueryClient();
  const queryKey = [...scope, "detail", id];
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => digitalTwinApi.detail(scope[1], id, signal),
    retry: false,
    refetchInterval: (query) =>
      active(query.state.data?.state) && query.state.status !== "error"
        ? 5000
        : false,
  });
  const mutation = useMutation({
    mutationFn: (action: TwinAction) =>
      digitalTwinApi.action(scope[1], id, action),
    retry: false,
    gcTime: 0,
    onSuccess: async (run) => {
      await client.cancelQueries({ queryKey });
      client.setQueryData(queryKey, run);
    },
    onSettled: () => client.invalidateQueries({ queryKey: scope }),
  });
  const run = query.data;
  const previousState = useRef<TwinState | undefined>(undefined);
  const transition = useRef(0);
  useEffect(() => {
    if (!run || query.isError) return;
    const previous = previousState.current;
    previousState.current = run.state;
    if (!previous || previous === run.state) return;
    useAppStore.getState().addNotification({
      id: `simulation:${id}:${query.dataUpdatedAt}:${++transition.current}`,
      scope: `${scope[2]}:${scope[1]}`,
      category: "simulation",
      source: "api",
      title: "Simulation state changed",
      message: `Reported state: ${label(run.state)}.`,
      tone:
        run.state === "failed"
          ? "error"
          : run.state === "paused"
            ? "warning"
            : "info",
      href: `/digital-twin?simulation=${encodeURIComponent(id)}#twin-execution`,
    });
  }, [id, query.dataUpdatedAt, query.isError, run, scope]);
  const blocked = mutation.isPending || query.isError;
  return (
    <div className="twin-stack">
      <Card
        title="Execution status"
        action={
          <Button
            variant="secondary"
            size="sm"
            disabled={query.isFetching}
            onClick={() => void query.refetch()}
          >
            Refresh status
          </Button>
        }
      >
        {query.isPending && <LoadingSkeleton />}
        {query.isError && (
          <ErrorState
            title="Simulation status unavailable"
            description={errorText(query.error)}
          />
        )}
        {run && (
          <>
            <div className="twin-grid">
              <MetricCard label="Reported state" value={label(run.state)} />
              <MetricCard
                label="Simulation clock"
                value={`${run.clock_seconds} s`}
              />
              <MetricCard label="Events reported" value={run.event_count} />
            </div>
            {run.state === "running" && !query.isError && (
              <progress
                className="twin-progress"
                aria-label="Simulation reported running, completion percentage unavailable"
              />
            )}
            <p>
              Progress uses the reported clock and event count. The contract
              supplies no completion percentage. Pause and resume update the
              state flag without engine checkpointing.
            </p>
            <div className="twin-actions">
              <Button
                disabled={blocked || run.state !== "pending"}
                onClick={() => mutation.mutate("start")}
              >
                Start
              </Button>
              <Button
                variant="secondary"
                disabled={blocked || run.state !== "running"}
                onClick={() => mutation.mutate("pause")}
              >
                Pause
              </Button>
              <Button
                variant="secondary"
                disabled={blocked || run.state !== "paused"}
                onClick={() => mutation.mutate("resume")}
              >
                Resume
              </Button>
              <ConfirmationDialog
                title="Cancel this simulation?"
                description="The Twin service will request cancellation of the selected synthetic run."
                confirmLabel="Cancel simulation"
                cancelLabel="Keep simulation"
                destructive
                onConfirm={() => mutation.mutate("cancel")}
                trigger={
                  <Button
                    variant="danger"
                    disabled={
                      blocked || (run.state !== "pending" && !active(run.state))
                    }
                  >
                    Cancel simulation
                  </Button>
                }
              />
            </div>
            {mutation.isPending && (
              <p role="status">
                Waiting for the Twin service to confirm the transition.
              </p>
            )}
            {mutation.isError && (
              <ErrorState
                title="Simulation action failed"
                description={errorText(mutation.error)}
              />
            )}
          </>
        )}
      </Card>
      {run && !query.isError && (
        <>
          <RunEvents scope={scope} run={run} />
          <RunResults scope={scope} run={run} runs={runs} />
        </>
      )}
    </div>
  );
}

type HistoryRow = Awaited<
  ReturnType<typeof digitalTwinApi.history>
>["items"][number];
const historyColumns: DataColumn<HistoryRow>[] = [
  { key: "name", header: "Simulation", render: (row) => row.name },
  { key: "state", header: "Recorded state", render: (row) => label(row.state) },
  {
    key: "date",
    header: "Created (UTC)",
    render: (row) => displayTime(row.created_at),
  },
  {
    key: "duration",
    header: "Duration",
    render: (row) =>
      row.duration_seconds === null
        ? "Unavailable"
        : `${row.duration_seconds} s`,
  },
];

function RunHistory({ scope }: { scope: Scope }) {
  const [offset, setOffset] = useState(0);
  const query = useQuery({
    queryKey: [...scope, "history", offset],
    queryFn: ({ signal }) => digitalTwinApi.history(offset, signal),
    retry: false,
  });
  return (
    <Card
      title="Simulation history"
      description="Recorded history states may lag current execution status."
    >
      {query.isPending && <LoadingSkeleton />}
      {query.isError && (
        <ErrorState
          title="Simulation history unavailable"
          description={errorText(query.error)}
          retry={() => void query.refetch()}
        />
      )}
      {query.data && (
        <>
          <DataTable
            caption="Simulation history records"
            columns={historyColumns}
            rows={query.data.items}
            getRowId={(row) => row.simulation_id}
          />
          <Pagination
            label="History page"
            offset={query.data.offset}
            limit={query.data.limit}
            hasMore={query.data.has_more}
            onOffsetChange={setOffset}
          />
        </>
      )}
    </Card>
  );
}

function RunResources({ scope }: { scope: Scope }) {
  const query = useQuery({
    queryKey: [...scope, "resources"],
    queryFn: ({ signal }) => digitalTwinApi.resources(scope[1], signal),
    retry: false,
  });
  return (
    <Card
      title="Simulation resources"
      description="Service-reported counts and limits. Per-run CPU and memory usage are unavailable."
      action={
        <Button
          variant="secondary"
          size="sm"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          Refresh resources
        </Button>
      }
    >
      {query.isPending && <LoadingSkeleton />}
      {query.isError && (
        <ErrorState
          title="Resource report unavailable"
          description={errorText(query.error)}
        />
      )}
      {query.data && (
        <>
          <div className="twin-grid">
            <MetricCard
              label="Active simulations"
              value={query.data.active_simulations}
            />
            <MetricCard
              label="Queued jobs as reported"
              value={query.data.queued_jobs}
            />
            <MetricCard
              label="Events processed as reported"
              value={query.data.events_processed}
            />
          </div>
          <dl className="twin-facts">
            {Object.entries(query.data.resource_limits).map(([name, value]) => (
              <div key={name}>
                <dt>{readable(name)} limit</dt>
                <dd>{value}</dd>
              </div>
            ))}
            {Object.entries(query.data.utilization).map(([name, value]) => (
              <div key={name}>
                <dt>{readable(name)} · reported utilization</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </Card>
  );
}

export function TwinRuns({
  scope,
  initialId,
}: {
  scope: Scope;
  initialId?: string;
}) {
  const [offset, setOffset] = useState(0);
  const [selectedId, setSelectedId] = useState(initialId ?? "");
  const list = useQuery({
    queryKey: [...scope, "list", offset],
    queryFn: ({ signal }) => digitalTwinApi.list(scope[1], offset, signal),
    retry: false,
    refetchInterval: (query) =>
      query.state.status !== "error" &&
      query.state.data?.items.some((run) => active(run.state))
        ? 5000
        : false,
  });
  const runs = list.data?.items ?? [];
  return (
    <section className="twin-stack" aria-labelledby="twin-execution">
      <h2 id="twin-execution">Simulation execution</h2>
      <ScenarioCatalog scope={scope} onCreated={setSelectedId} />
      <RunResources scope={scope} />
      <Card
        title="Organization simulations"
        action={
          <Button
            variant="secondary"
            size="sm"
            disabled={list.isFetching}
            onClick={() => void list.refetch()}
          >
            Refresh runs
          </Button>
        }
      >
        {list.isPending && <LoadingSkeleton />}
        {list.isError && (
          <ErrorState
            title="Simulation list unavailable"
            description={errorText(list.error)}
          />
        )}
        {list.data && (
          <>
            {runs.length ? (
              <SelectField
                label="Select a simulation"
                value={
                  runs.some((row) => row.simulation_id === selectedId)
                    ? selectedId
                    : ""
                }
                onChange={(event) => setSelectedId(event.target.value)}
                options={simulationOptions(runs)}
              />
            ) : (
              <EmptyState
                title="No simulations on this page"
                description="Create a run using an approved catalog scenario."
              />
            )}
            <Pagination
              label="Simulation page"
              offset={list.data.offset}
              limit={list.data.limit}
              hasMore={list.data.has_more}
              onOffsetChange={setOffset}
            />
          </>
        )}
      </Card>
      {selectedId && (
        <SelectedRun
          key={selectedId}
          scope={scope}
          id={selectedId}
          runs={runs}
        />
      )}
      <RunHistory scope={scope} />
    </section>
  );
}
