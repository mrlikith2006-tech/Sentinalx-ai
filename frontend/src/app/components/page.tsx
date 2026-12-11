"use client";

import { useState } from "react";
import { Activity, ArrowUpRight, ShieldCheck } from "lucide-react";
import {
  Accordion,
  Button,
  Card,
  ChartContainer,
  Checkbox,
  ConfirmationDialog,
  DataTable,
  DateRangeSelector,
  Dialog,
  DropdownMenu,
  EmptyState,
  ErrorState,
  FilterPanel,
  Input,
  JsonViewer,
  LoadingSkeleton,
  MetricCard,
  MetadataViewer,
  NotificationMessage,
  Pagination,
  Popover,
  ProgressIndicator,
  RadioGroup,
  SearchField,
  SelectField,
  SelectMenu,
  SeverityIndicator,
  StatusIndicator,
  Switch,
  Tabs,
  Timeline,
  Tooltip,
} from "@/components/ui";
import {
  AgentStatusIndicator,
  AuthorizationDecisionIndicator,
  DocumentIntegrityIndicator,
  ModelConfidenceIndicator,
  PrivacyAssessmentIndicator,
  ResearchExperimentStatusIndicator,
  RiskScoreIndicator,
  ServiceHealthIndicator,
  SimulationStatusIndicator,
} from "@/components/security/indicators";

interface FixtureRow {
  id: string;
  component: string;
  state: string;
  purpose: string;
  archived?: boolean;
}
const rows: FixtureRow[] = [
  {
    id: "fixture-01",
    component: "Risk indicator",
    state: "Example state",
    purpose: "Review a score with evidence",
  },
  {
    id: "fixture-02",
    component: "Status pill",
    state: "Example state",
    purpose: "Name lifecycle and health",
  },
  {
    id: "fixture-03",
    component: "Data table",
    state: "Example state",
    purpose: "Scan structured records",
  },
  {
    id: "fixture-04",
    component: "Archived row",
    state: "Example state",
    purpose: "Optional archived fixture",
    archived: true,
  },
];
const columns = [
  { key: "component", header: "Component", sortable: true },
  { key: "state", header: "State" },
  { key: "purpose", header: "Use" },
] as const;

export default function ComponentsCatalogPage() {
  const [search, setSearch] = useState("");
  const [selected, setSelected] = useState("default");
  const [severity, setSeverity] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [accepted, setAccepted] = useState(false);
  const [radioValue, setRadioValue] = useState("balanced");
  const [offset, setOffset] = useState(0);
  const [sort, setSort] = useState<
    { key: string; direction: "asc" | "desc" } | undefined
  >();
  const [range, setRange] = useState({ from: "2026-12-01", to: "2026-12-08" });
  const [notice, setNotice] = useState(true);
  const [actionMessage, setActionMessage] = useState("");
  const visibleRows = rows.filter(
    (row) =>
      (accepted || !row.archived) &&
      `${row.component} ${row.purpose}`
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  const sortedRows = [...visibleRows].sort((a, b) => {
    if (!sort) return 0;
    const result = String(a[sort.key as keyof FixtureRow]).localeCompare(
      String(b[sort.key as keyof FixtureRow]),
    );
    return sort.direction === "asc" ? result : -result;
  });
  const pageRows = sortedRows.slice(offset, offset + 2);

  return (
    <main className="sx-library-page">
      <a className="skip-link" href="#components-content">
        Skip to components
      </a>
      <header className="sx-library-header">
        <div>
          <p className="sx-library-kicker">SENTINELAI X / FRONTEND SYSTEM</p>
          <h1>Component library</h1>
          <p>
            Reusable controls and evidence-aware visual patterns for security
            intelligence interfaces.
          </p>
        </div>
        <span className="sx-status sx-status-synthetic">
          <span className="sx-status-symbol" aria-hidden="true">
            i
          </span>{" "}
          UI fixtures · not security findings
        </span>
      </header>
      <div className="sx-library-content" id="components-content">
        {actionMessage && (
          <NotificationMessage
            title="Component action"
            tone="success"
            onDismiss={() => setActionMessage("")}
          >
            {actionMessage}
          </NotificationMessage>
        )}

        <section
          className="sx-library-section"
          aria-labelledby="controls-heading"
        >
          <div className="sx-library-section-head">
            <span>01</span>
            <div>
              <h2 id="controls-heading">Inputs and controls</h2>
              <p>
                Native form semantics, explicit labels, keyboard-operable
                selections.
              </p>
            </div>
          </div>
          <div className="sx-library-grid sx-grid-two">
            <Card
              headingLevel={3}
              title="Buttons and fields"
              description="States remain visible in both themes"
            >
              <div className="sx-demo-stack">
                <div className="sx-demo-row">
                  <Button
                    onClick={() =>
                      setActionMessage(
                        "Primary action callback ran in the UI fixture.",
                      )
                    }
                  >
                    Primary action
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() =>
                      setActionMessage(
                        "Secondary action callback ran in the UI fixture.",
                      )
                    }
                  >
                    Secondary
                  </Button>
                  <Button
                    variant="ghost"
                    onClick={() =>
                      setActionMessage(
                        "Quiet action callback ran in the UI fixture.",
                      )
                    }
                  >
                    Quiet action
                  </Button>
                  <Button
                    variant="danger"
                    onClick={() =>
                      setActionMessage(
                        "Destructive variant previewed; no data was changed.",
                      )
                    }
                  >
                    Destructive
                  </Button>
                  <Button loading>Working</Button>
                  <Button disabled>Disabled</Button>
                </div>
                <Input
                  label="Workspace label"
                  placeholder="e.g. Research tenant"
                  description="A human-readable label for this view."
                />
                <Input
                  label="Invalid field"
                  error="Choose a valid value."
                  defaultValue="unknown"
                />
                <SelectField
                  label="Severity"
                  value={severity}
                  onChange={(event) => setSeverity(event.target.value)}
                  options={[
                    { value: "critical", label: "Critical" },
                    { value: "high", label: "High" },
                    { value: "medium", label: "Medium" },
                  ]}
                  placeholder="Choose severity"
                />
                <p className="sx-help">
                  Selected example severity: {severity || "none"}
                </p>
                <SelectMenu
                  label="Sort preset"
                  value={selected}
                  onValueChange={(value) => {
                    setSelected(value);
                    setSort(
                      value === "component-name"
                        ? { key: "component", direction: "asc" }
                        : undefined,
                    );
                    setOffset(0);
                  }}
                  options={[
                    { value: "default", label: "Default order" },
                    { value: "component-name", label: "Component name A–Z" },
                  ]}
                />
                <p className="sx-help">
                  Selected sort preset:{" "}
                  {selected === "default"
                    ? "default order"
                    : "component name A–Z"}
                </p>
              </div>
            </Card>
            <Card
              headingLevel={3}
              title="Choice controls"
              description="Radix primitives provide predictable keyboard interaction"
            >
              <div className="sx-demo-stack">
                <Checkbox
                  label="Include archived items"
                  description="Shows the archived example row in the table."
                  checked={accepted}
                  onCheckedChange={(value) => {
                    setAccepted(value === true);
                    setOffset(0);
                  }}
                />
                <RadioGroup
                  label="Display density"
                  value={radioValue}
                  onValueChange={setRadioValue}
                  options={[
                    { value: "comfortable", label: "Comfortable" },
                    {
                      value: "balanced",
                      label: "Balanced",
                      description: "Recommended for review workflows.",
                    },
                    { value: "compact", label: "Compact" },
                  ]}
                />
                <Switch
                  label="Live refresh"
                  description="Changes this preview preference; no live service is connected."
                  checked={enabled}
                  onCheckedChange={setEnabled}
                />
                <div className="sx-demo-row">
                  <Tooltip content="Live events need a trusted same-origin event proxy.">
                    <Button
                      variant="secondary"
                      leadingIcon={<Activity size={15} />}
                    >
                      Live update help
                    </Button>
                  </Tooltip>
                  <Popover
                    label="View settings"
                    trigger={
                      <Button variant="secondary">Popover details</Button>
                    }
                  >
                    <div>
                      <strong>View settings</strong>
                      <p className="sx-help">
                        Current density: {radioValue}. Preview refresh:{" "}
                        {enabled ? "on" : "off"}.
                      </p>
                    </div>
                  </Popover>
                  <DropdownMenu
                    label="Component actions"
                    trigger={
                      <Button
                        variant="secondary"
                        trailingIcon={<ArrowUpRight size={14} />}
                      >
                        Actions
                      </Button>
                    }
                    items={[
                      {
                        label: "Show saved view",
                        onSelect: () =>
                          setActionMessage("Saved view selected."),
                      },
                      {
                        label: "Clear selection",
                        onSelect: () => {
                          setSelected("default");
                          setSort(undefined);
                          setActionMessage("Selection cleared.");
                        },
                      },
                      {
                        label: "Unavailable action",
                        onSelect: () =>
                          setActionMessage(
                            "This action is intentionally disabled.",
                          ),
                        disabled: true,
                      },
                    ]}
                  />
                </div>
              </div>
            </Card>
          </div>
        </section>

        <section
          className="sx-library-section"
          aria-labelledby="layout-heading"
        >
          <div className="sx-library-section-head">
            <span>02</span>
            <div>
              <h2 id="layout-heading">Layout and navigation</h2>
              <p>
                Composed surfaces for review flows, filters and data
                exploration.
              </p>
            </div>
          </div>
          <div className="sx-library-grid sx-grid-two">
            <Card headingLevel={3} title="Tabs and accordion">
              <Tabs
                defaultValue="overview"
                tabs={[
                  {
                    value: "overview",
                    label: "Overview",
                    content: (
                      <p>
                        Use tabs to switch between related views without
                        changing the record scope.
                      </p>
                    ),
                  },
                  {
                    value: "metadata",
                    label: "Metadata",
                    content: (
                      <p>
                        Keep identifiers and provenance grouped with the item
                        they describe.
                      </p>
                    ),
                  },
                  {
                    value: "disabled",
                    label: "Unavailable",
                    content: <p>This panel is disabled.</p>,
                    disabled: true,
                  },
                ]}
              />
              <div className="sx-demo-gap">
                <Accordion
                  items={[
                    {
                      value: "keyboard",
                      title: "Keyboard behavior",
                      content: (
                        <p>
                          Tab enters a control group; arrow keys move within
                          Radix menus, tabs and radio groups.
                        </p>
                      ),
                    },
                    {
                      value: "contrast",
                      title: "Status communication",
                      content: (
                        <p>
                          Status text remains explicit, so color is always
                          reinforcement rather than the only signal.
                        </p>
                      ),
                    },
                  ]}
                />
              </div>
            </Card>
            <FilterPanel
              title="Filter preview"
              onApply={() =>
                setActionMessage(
                  `Date range selected: ${range.from || "any"} through ${range.to || "any"}. Fixture rows contain no timestamps.`,
                )
              }
              onReset={() => {
                setRange({ from: "", to: "" });
                setSearch("");
                setOffset(0);
              }}
            >
              <DateRangeSelector
                label="Observed between"
                from={range.from}
                to={range.to}
                onChange={setRange}
              />
              <SearchField
                value={search}
                onChange={(value) => {
                  setSearch(value);
                  setOffset(0);
                }}
                label="Filter component examples"
                placeholder="Filter this example table"
              />
            </FilterPanel>
          </div>
          <div className="sx-library-grid sx-grid-two">
            <Card
              headingLevel={3}
              title="Responsive table"
              description="Sortable columns expose the current sort direction"
            >
              <DataTable
                caption="Illustrative component rows"
                columns={columns}
                rows={pageRows}
                getRowId={(row) => row.id}
                sort={sort}
                onSort={setSort}
                empty={
                  <EmptyState
                    title="No matching components"
                    description="Try a different search phrase."
                  />
                }
              />
              <div className="sx-demo-gap">
                <Pagination
                  offset={offset}
                  limit={2}
                  hasMore={offset + 2 < visibleRows.length}
                  onOffsetChange={setOffset}
                  label="Example table"
                />
              </div>
            </Card>
            <Card headingLevel={3} title="Panels and metadata">
              <div className="sx-demo-stack">
                <MetadataViewer
                  title="UI fixture metadata"
                  values={{
                    fixture: true,
                    environment: "component catalog",
                    provenance: "illustrative only",
                    request_id: null,
                  }}
                />
                <JsonViewer
                  title="Small structured example"
                  value={{
                    source: "component fixture",
                    finding: null,
                    confidence: null,
                  }}
                />
              </div>
            </Card>
          </div>
        </section>

        <section
          className="sx-library-section"
          aria-labelledby="feedback-heading"
        >
          <div className="sx-library-section-head">
            <span>03</span>
            <div>
              <h2 id="feedback-heading">Feedback and progress</h2>
              <p>
                Loading, empty, error and notification patterns remain
                distinguishable.
              </p>
            </div>
          </div>
          <div className="sx-library-grid sx-grid-three">
            <Card headingLevel={3} title="Metric">
              <MetricCard
                label="Example records"
                value="—"
                detail="No live data connected"
                trend={{ direction: "neutral", label: "No measurement" }}
                icon={<ShieldCheck size={17} />}
              />
            </Card>
            <Card headingLevel={3} title="Loading">
              <LoadingSkeleton lines={4} />
            </Card>
            <Card headingLevel={3} title="Progress">
              <ProgressIndicator label="Review stage" value={2} max={4} />
              <ProgressIndicator label="Waiting on service" indeterminate />
            </Card>
          </div>
          <div className="sx-library-grid sx-grid-two">
            <Card headingLevel={3} title="Empty state">
              <EmptyState
                title="No records available"
                description="The connected service has not returned records for this view."
                action={
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() =>
                      setActionMessage(
                        "Empty-state action callback ran; this UI fixture made no backend request.",
                      )
                    }
                  >
                    Example action
                  </Button>
                }
              />
            </Card>
            <Card headingLevel={3} title="Error state">
              <ErrorState
                title="Service unavailable"
                description="The request could not reach the service. Existing cached information may be stale."
                requestId="fixture-request-id"
                retry={() =>
                  setActionMessage(
                    "Retry callback ran; this UI fixture made no backend request.",
                  )
                }
              />
            </Card>
          </div>
          {notice && (
            <NotificationMessage
              title="Illustrative notification"
              tone="warning"
              onDismiss={() => setNotice(false)}
            >
              This preview is static UI content; it is not an active alert.
            </NotificationMessage>
          )}
        </section>

        <section
          className="sx-library-section"
          aria-labelledby="security-heading"
        >
          <div className="sx-library-section-head">
            <span>04</span>
            <div>
              <h2 id="security-heading">Security intelligence indicators</h2>
              <p>
                Each specialized indicator provides a textual status and treats
                missing evidence as unknown.
              </p>
            </div>
          </div>
          <div className="sx-indicator-grid">
            <Card headingLevel={3} title="Risk score">
              <RiskScoreIndicator score={null} />
            </Card>
            <Card headingLevel={3} title="Agent lifecycle">
              <AgentStatusIndicator status="active" />
            </Card>
            <Card headingLevel={3} title="Authorization decision">
              <AuthorizationDecisionIndicator decision="approval_required" />
            </Card>
            <Card headingLevel={3} title="Model confidence">
              <ModelConfidenceIndicator confidence={null} />
            </Card>
            <Card headingLevel={3} title="Privacy assessment">
              <PrivacyAssessmentIndicator outcome="review_required" />
            </Card>
            <Card headingLevel={3} title="Service availability">
              <ServiceHealthIndicator status="degraded" />
            </Card>
            <Card headingLevel={3} title="Document integrity">
              <DocumentIntegrityIndicator status="unverified" />
            </Card>
            <Card headingLevel={3} title="Simulation state">
              <SimulationStatusIndicator status="running" />
            </Card>
            <Card headingLevel={3} title="Research experiment">
              <ResearchExperimentStatusIndicator status="queued" />
            </Card>
            <Card headingLevel={3} title="Severity">
              <SeverityIndicator severity="unknown" />
            </Card>
            <Card headingLevel={3} title="Live dialog">
              <Dialog
                trigger={<Button variant="secondary">Open dialog</Button>}
                title="Review context"
                description="Dialog content remains labelled for assistive technology."
                footer={
                  <Button
                    onClick={() => setActionMessage("Dialog action completed.")}
                  >
                    Acknowledge
                  </Button>
                }
              >
                <p>
                  Use confirmation dialogs before consequential actions. This
                  generic dialog does not perform a security operation.
                </p>
              </Dialog>
            </Card>
            <Card headingLevel={3} title="Confirmation">
              <ConfirmationDialog
                trigger={
                  <Button variant="danger">Confirm example action</Button>
                }
                title="Confirm this UI example?"
                description="No security state will be changed by this component preview."
                confirmLabel="Continue"
                destructive
                onConfirm={() =>
                  setActionMessage("Example confirmation accepted.")
                }
              />
            </Card>
          </div>
        </section>

        <section
          className="sx-library-section"
          aria-labelledby="visuals-heading"
        >
          <div className="sx-library-section-head">
            <span>05</span>
            <div>
              <h2 id="visuals-heading">Visualization and event history</h2>
              <p>
                Charts provide a summary and event records retain explicit
                timestamps and labels.
              </p>
            </div>
          </div>
          <div className="sx-library-grid sx-grid-two">
            <ChartContainer
              title="Example chart container"
              description="Attach a real chart implementation and data provenance here."
              dataSummary="No chart values are available in this component fixture."
            >
              <EmptyState
                title="No chart data"
                description="The component does not invent series values."
              />
            </ChartContainer>
            <Card headingLevel={3} title="Timeline">
              <Timeline
                items={[
                  {
                    id: "fixture-a",
                    title: "Component preview opened",
                    timestamp: "2026-12-08T00:00:00Z",
                    tone: "info",
                    description: "Illustrative interaction state.",
                  },
                  {
                    id: "fixture-b",
                    title: "No security event data",
                    timestamp: "2026-12-08T00:01:00Z",
                    tone: "unknown",
                  },
                ]}
              />
            </Card>
          </div>
          <Card headingLevel={3} title="Accessible feedback">
            <div className="sx-demo-row">
              <StatusIndicator label="Current view" tone="info" />
              <StatusIndicator label="Waiting for service" tone="warning" />
              <StatusIndicator label="Evidence unknown" tone="unknown" />
              <Button
                variant="secondary"
                onClick={() =>
                  setActionMessage("All controls use the active theme tokens.")
                }
              >
                Verify theme behavior
              </Button>
            </div>
          </Card>
        </section>
      </div>
    </main>
  );
}
