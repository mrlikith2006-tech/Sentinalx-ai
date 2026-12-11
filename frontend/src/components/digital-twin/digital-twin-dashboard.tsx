"use client";

import { useState, type FormEvent } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  Button,
  Card,
  ErrorState,
  Input,
  NotificationMessage,
  SelectField,
  StatusIndicator,
} from "@/components/ui";
import { useSession } from "@/hooks/use-session";
import { ApiError } from "@/lib/api/api-error";
import { SimulationRequestSchema } from "@/lib/api/schemas";
import { digitalTwinApi } from "@/services/digital-twin-api";
import { gatewayServices } from "@/services/gateway-api";
import {
  DatasetPanel,
  downloadJson,
  EnterpriseTopology,
  errorText,
  readable,
  ResearchArchive,
} from "./twin-artifacts";
import { ScenarioCatalog, TwinRuns } from "./twin-runs";
import { ProgressiveBenchmarks } from "@/components/visualization/progressive-benchmarks";
import "./digital-twin.css";

function GatewaySubmission() {
  const [validation, setValidation] = useState("");
  const submission = useMutation({
    mutationFn: (
      body: Parameters<typeof gatewayServices.digitalTwin.simulate>[0],
    ) => gatewayServices.digitalTwin.simulate(body),
    retry: false,
    gcTime: 0,
  });
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submission.isPending) return;
    submission.reset();
    const fields = new FormData(event.currentTarget);
    const request = SimulationRequestSchema.safeParse({
      scenario_ref: String(fields.get("scenario_ref") ?? "").trim(),
      evidence_ref: String(fields.get("evidence_ref") ?? "").trim(),
    });
    setValidation(
      request.success ? "" : "Enter valid UUIDs for both references.",
    );
    if (request.success) submission.mutate(request.data);
  }
  const error = submission.error instanceof ApiError ? submission.error : null;
  return (
    <Card
      title="Submit Gateway simulation references"
      description="Use approved scenario and evidence UUIDs issued by the Gateway. A receipt confirms submission only."
    >
      <form className="twin-grid twin-form" onSubmit={submit}>
        <Input
          name="scenario_ref"
          label="Scenario reference UUID"
          autoComplete="off"
          required
          disabled={submission.isPending}
        />
        <Input
          name="evidence_ref"
          label="Evidence reference UUID"
          autoComplete="off"
          required
          disabled={submission.isPending}
        />
        <Button
          type="submit"
          loading={submission.isPending}
          disabled={submission.isPending}
        >
          Submit references
        </Button>
      </form>
      {validation && <p role="alert">{validation}</p>}
      {submission.isError && (
        <ErrorState
          title="Simulation submission unavailable"
          description={
            error?.status === 501
              ? "The Gateway has yet to connect the Digital Twin service."
              : (error?.userMessage ?? "The request could not be completed.")
          }
          requestId={error?.requestId}
        />
      )}
      {submission.data && (
        <NotificationMessage
          title={
            submission.data.source === "development-mock"
              ? "Mock receipt"
              : "Gateway submission accepted"
          }
        >
          Operation <code>{submission.data.data.operation_id}</code>. The
          receipt supplies no simulation ID, state, or result.
        </NotificationMessage>
      )}
    </Card>
  );
}

function PolicySimulation({ connected }: { connected: boolean }) {
  const [candidate, setCandidate] = useState("withhold");
  const mutation = useMutation({
    mutationFn: (canRead: boolean) => digitalTwinApi.simulatePolicy(canRead),
    retry: false,
    gcTime: 0,
  });
  const result = mutation.data;
  return (
    <Card
      title="Policy simulation"
      description="Compare a fixed fictional document-read request against two isolated policy snapshots."
    >
      <p>
        The baseline permits the synthetic read. Candidate settings are limited
        to the same fictional request. Results require human review before any
        policy decision.
      </p>
      {connected ? (
        <div className="twin-stack">
          <div className="twin-grid twin-form">
            <SelectField
              label="Candidate behavior"
              value={candidate}
              disabled={mutation.isPending}
              options={[
                { value: "withhold", label: "Withhold fictional read" },
                { value: "permit", label: "Permit fictional read" },
              ]}
              onChange={(event) => {
                setCandidate(event.target.value);
                mutation.reset();
              }}
            />
            <Button
              disabled={mutation.isPending}
              loading={mutation.isPending}
              onClick={() => mutation.mutate(candidate === "permit")}
            >
              Compare synthetic policies
            </Button>
          </div>
          {mutation.isError && (
            <ErrorState
              title="Policy simulation failed"
              description={errorText(mutation.error)}
            />
          )}
          {result && (
            <div>
              <dl className="twin-facts">
                <div>
                  <dt>Baseline accuracy</dt>
                  <dd>
                    {(result.comparison.baseline.accuracy * 100).toFixed(1)}%
                  </dd>
                </div>
                <div>
                  <dt>Candidate accuracy</dt>
                  <dd>
                    {(result.comparison.candidate.accuracy * 100).toFixed(1)}%
                  </dd>
                </div>
                <div>
                  <dt>Changed decisions</dt>
                  <dd>{result.comparison.flipped_count}</dd>
                </div>
                <div>
                  <dt>Result</dt>
                  <dd>
                    {readable(result.comparison.recommendation.direction)}
                  </dd>
                </div>
                <div>
                  <dt>Report hash</dt>
                  <dd>
                    <code>{result.report_hash}</code>
                  </dd>
                </div>
              </dl>
              <Button
                variant="secondary"
                onClick={() =>
                  downloadJson("sentinelai-synthetic-policy-comparison.json", {
                    synthetic: true,
                    result,
                  })
                }
              >
                Export policy comparison
              </Button>
            </div>
          )}
        </div>
      ) : (
        <p>
          Live policy comparison requires a verified Twin connection. The
          published archive below includes measured authorization and policy
          experiments.
        </p>
      )}
    </Card>
  );
}

export function DigitalTwinDashboard({
  connected,
  linkedSimulationId,
}: {
  connected: boolean;
  linkedSimulationId?: string;
}) {
  const { state } = useSession();
  const session =
    state.status === "authenticated" && state.session?.source === "server"
      ? state.session
      : null;
  const scope =
    connected && session
      ? (["twin", session.activeOrganizationId, session.sessionId] as const)
      : undefined;
  return (
    <div className="twin-stack">
      <header>
        <StatusIndicator
          label="Isolated synthetic environment"
          tone="synthetic"
        />
        <h1>Digital Twin</h1>
        <p>
          Inspect fictional enterprise topology, approved simulation scenarios,
          and reproducible results.
        </p>
      </header>
      <Card title="Digital twin overview">
        <p>
          {scope
            ? "Execution panels use the configured organization-scoped Twin integration."
            : "Live execution, progress events, resource utilization and run history require a verified Twin connection. The catalog, topology and recorded research remain available."}
        </p>
        <p>
          The current service reports <strong>Pending (created)</strong>,
          Running, Paused, Completed, Failed and Cancelled. Its REST schema does
          not report Initializing or Ready as separate states.
        </p>
      </Card>
      <EnterpriseTopology />
      {scope ? (
        <TwinRuns
          key={`${scope.join(":")}:${linkedSimulationId ?? ""}`}
          scope={scope}
          initialId={linkedSimulationId}
        />
      ) : (
        <ScenarioCatalog />
      )}
      <DatasetPanel
        key={`datasets:${scope?.join(":") ?? "offline"}`}
        connected={Boolean(scope)}
      />
      <PolicySimulation
        key={`policy:${scope?.join(":") ?? "offline"}`}
        connected={Boolean(scope)}
      />
      {session && !scope && (
        <GatewaySubmission
          key={`${session.sessionId}:${session.activeOrganizationId}`}
        />
      )}
      <ProgressiveBenchmarks includeRunner scope={scope?.join(":")} />
      <ResearchArchive />
    </div>
  );
}
