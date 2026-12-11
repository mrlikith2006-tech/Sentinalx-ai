"use client";

import { useState } from "react";
import type { ReactNode } from "react";
import { ScrollableRegion } from "@/components/ui";
import { useThemePreference } from "@/hooks/use-theme-preference";

const semanticGroups = [
  {
    title: "Security severity",
    values: [
      ["Critical", "critical"],
      ["High", "high"],
      ["Medium", "warning"],
      ["Low", "info"],
      ["Informational", "neutral"],
    ],
  },
  {
    title: "Authorization",
    values: [
      ["Allowed", "success"],
      ["Denied", "critical"],
      ["Needs review", "warning"],
      ["Unknown", "unknown"],
    ],
  },
  {
    title: "Agent lifecycle",
    values: [
      ["Active", "success"],
      ["Idle", "info"],
      ["Suspended", "warning"],
      ["Revoked", "critical"],
    ],
  },
  {
    title: "Model uncertainty",
    values: [
      ["Low", "success"],
      ["Elevated", "warning"],
      ["Insufficient evidence", "unknown"],
      ["Stale signal", "warning"],
    ],
  },
  {
    title: "Privacy assessment",
    values: [
      ["Clear", "success"],
      ["Redacted", "info"],
      ["Restricted", "critical"],
      ["Needs review", "warning"],
      ["Unknown", "unknown"],
    ],
  },
  {
    title: "Service availability",
    values: [
      ["Available", "success"],
      ["Degraded", "warning"],
      ["Unavailable", "critical"],
      ["Unknown", "unknown"],
    ],
  },
  {
    title: "Simulation state",
    values: [
      ["Pending", "neutral"],
      ["Running", "info"],
      ["Paused", "warning"],
      ["Completed", "success"],
      ["Failed", "critical"],
      ["Cancelled", "neutral"],
    ],
  },
  {
    title: "Data provenance",
    values: [
      ["Recorded", "info"],
      ["Synthetic", "synthetic"],
      ["Mock", "synthetic"],
      ["Unverified", "unknown"],
    ],
  },
];

const palette = [
  ["Series 01", "var(--viz-1)"],
  ["Series 02", "var(--viz-2)"],
  ["Series 03", "var(--viz-3)"],
  ["Series 04", "var(--viz-4)"],
  ["Series 05", "var(--viz-5)"],
  ["Series 06", "var(--viz-6)"],
];

function Mark({ small = false }: { small?: boolean }) {
  return (
    <span
      className={`brand-mark${small ? " brand-mark-small" : ""}`}
      aria-hidden="true"
    >
      <svg viewBox="0 0 40 40" fill="none">
        <path d="M20 3.5 34 9v10.2c0 8.2-5.7 14.2-14 17.3C11.7 33.4 6 27.4 6 19.2V9l14-5.5Z" />
        <path d="m11.5 20 5.2 5.1L28.8 13" />
        <path d="M20 8v5" className="mark-line" />
      </svg>
    </span>
  );
}

function Badge({ tone, children }: { tone: string; children: ReactNode }) {
  return (
    <span className={`badge badge-${tone}`}>
      <i aria-hidden="true" />
      {children}
    </span>
  );
}

function SectionHeading({
  number,
  eyebrow,
  title,
  children,
}: {
  number: string;
  eyebrow: string;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="section-heading">
      <span className="section-number">{number}</span>
      <div>
        <p className="eyebrow">{eyebrow}</p>
        <h2>{title}</h2>
        {children && <p className="section-description">{children}</p>}
      </div>
    </div>
  );
}

export default function DesignSystemPage() {
  const { resolvedTheme: theme, setPreference } = useThemePreference();
  const [activeNav, setActiveNav] = useState("Foundation");
  const [showToast, setShowToast] = useState(false);

  function changeTheme(next: "dark" | "light") {
    setPreference(next);
  }

  const nav = [
    "Foundation",
    "Color & meaning",
    "Typography",
    "Components",
    "Data visualization",
    "Accessibility",
  ];

  return (
    <main className="workspace">
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <aside className="sidebar" aria-label="Design system navigation">
        <a className="brand-lockup" href="#top">
          <Mark />
          <span>
            <strong>
              SentinelAI <b>X</b>
            </strong>
            <small>SECURITY INTELLIGENCE</small>
          </span>
        </a>
        <div className="sidebar-rule" />
        <p className="nav-caption">
          DESIGN SYSTEM <span>1.0</span>
        </p>
        <nav className="side-nav">
          {nav.map((item, i) => (
            <a
              key={item}
              href={`#${item.toLowerCase().replaceAll(" ", "-").replace("&", "and")}`}
              className={activeNav === item ? "active" : ""}
              aria-current={activeNav === item ? "location" : undefined}
              onClick={() => setActiveNav(item)}
            >
              <span className="nav-index">0{i + 1}</span>
              {item}
            </a>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className="online-dot" /> Visual language{" "}
          <span className="sidebar-version">Phase 06</span>
        </div>
      </aside>

      <section className="main-column" id="top">
        <header className="topbar">
          <div className="breadcrumb">
            <span>SentinelAI X</span>
            <span className="crumb-slash">/</span>
            <strong>Design system</strong>
          </div>
          <div className="topbar-actions">
            <a className="component-library-link" href="/dashboard">
              Open dashboard
            </a>
            <a className="component-library-link" href="/components">
              Component library
            </a>
            <span className="topbar-label">APPEARANCE</span>
            <div
              className="theme-switch"
              role="group"
              aria-label="Choose color theme"
            >
              <button
                aria-label="Dark"
                aria-pressed={theme === "dark"}
                onClick={() => changeTheme("dark")}
              >
                <span aria-hidden="true">◐</span>
                <span className="theme-label">Dark</span>
              </button>
              <button
                aria-label="Light"
                aria-pressed={theme === "light"}
                onClick={() => changeTheme("light")}
              >
                <span aria-hidden="true">☼</span>
                <span className="theme-label">Light</span>
              </button>
            </div>
            <span className="avatar" aria-hidden="true">
              SX
            </span>
          </div>
        </header>

        <div className="content" id="main-content" tabIndex={-1}>
          <section
            className="hero"
            id="foundation"
            aria-labelledby="page-title"
          >
            <div className="hero-copy">
              <div className="kicker">
                <span className="kicker-mark">
                  <Mark small />
                </span>{" "}
                PRODUCT LANGUAGE <span className="kicker-line" /> 2026
              </div>
              <h1 id="page-title">
                A clear signal
                <br />
                <span>in complex systems.</span>
              </h1>
              <p className="hero-lead">
                The visual foundation for security decisions that deserve
                context, evidence and calm attention.
              </p>
              <div className="hero-meta">
                <span>
                  <i className="meta-dot" /> SYSTEM STATUS: OPERATIONAL
                </span>
                <span>DESIGN LANGUAGE / 01</span>
              </div>
            </div>
            <div className="hero-art" aria-hidden="true">
              <div className="art-orbit orbit-one" />
              <div className="art-orbit orbit-two" />
              <div className="art-grid" />
              <div className="art-shield">
                <Mark />
              </div>
              <span className="art-coord coord-a">TRUST / VERIFIED</span>
              <span className="art-coord coord-b">SIGNAL 01—08</span>
              <span className="art-cross">+</span>
              <span className="art-ring-label">SENTINEL / 01</span>
            </div>
          </section>

          <div className="callout">
            <span className="callout-icon" aria-hidden="true">
              i
            </span>
            <p>
              <strong>Design principle</strong> — Make uncertainty visible.
              Every state has a name, a source and a clear next step. Color
              reinforces meaning; it never carries the message alone.
            </p>
            <span className="callout-tag">FOUNDATION</span>
          </div>

          <section className="design-section" id="color-and-meaning">
            <SectionHeading
              number="01"
              eyebrow="COLOR SYSTEM"
              title="Meaning before decoration"
            >
              A restrained palette for long sessions and high-consequence
              decisions. Switch themes above to preview the same tokens across
              both surfaces.
            </SectionHeading>
            <div className="theme-preview-grid">
              <article className="theme-card dark-card">
                <div className="theme-card-head">
                  <span className="theme-chip dark-chip">01</span>
                  <div>
                    <h3>Midnight / Dark</h3>
                    <p>Low-glare workspace</p>
                  </div>
                  <span className="theme-indicator">
                    {theme === "dark" ? "ACTIVE" : "PREVIEW"}
                  </span>
                </div>
                <div className="swatch-row">
                  <div className="swatch swatch-bg">
                    <span>Canvas</span>
                    <code>#0B1120</code>
                  </div>
                  <div className="swatch swatch-panel">
                    <span>Surface</span>
                    <code>#111B2B</code>
                  </div>
                  <div className="swatch swatch-raised">
                    <span>Raised</span>
                    <code>#18263A</code>
                  </div>
                  <div className="swatch swatch-accent">
                    <span>Signal</span>
                    <code>#38BDF8</code>
                  </div>
                </div>
                <div className="theme-card-foot">
                  <span>
                    Primary text <b>#F1F5F9</b>
                  </span>
                  <span>
                    Muted text <b>#A4B3C7</b>
                  </span>
                  <span>
                    Hairline <b>#2A3A50</b>
                  </span>
                </div>
              </article>
              <article className="theme-card light-card">
                <div className="theme-card-head">
                  <span className="theme-chip light-chip">02</span>
                  <div>
                    <h3>Daylight / Light</h3>
                    <p>High-clarity workspace</p>
                  </div>
                  <span className="theme-indicator">
                    {theme === "light" ? "ACTIVE" : "PREVIEW"}
                  </span>
                </div>
                <div className="swatch-row">
                  <div className="swatch swatch-bg">
                    <span>Canvas</span>
                    <code>#F2F6FA</code>
                  </div>
                  <div className="swatch swatch-panel">
                    <span>Surface</span>
                    <code>#FFFFFF</code>
                  </div>
                  <div className="swatch swatch-raised">
                    <span>Raised</span>
                    <code>#EAF0F7</code>
                  </div>
                  <div className="swatch swatch-accent">
                    <span>Signal</span>
                    <code>#0369A1</code>
                  </div>
                </div>
                <div className="theme-card-foot">
                  <span>
                    Primary text <b>#172235</b>
                  </span>
                  <span>
                    Muted text <b>#5A6D84</b>
                  </span>
                  <span>
                    Hairline <b>#D2DCE8</b>
                  </span>
                </div>
              </article>
            </div>
            <div className="semantic-heading">
              <div>
                <p className="eyebrow">SEMANTIC STATUS</p>
                <h3>One status. One consistent meaning.</h3>
              </div>
              <p>Each label combines a color, a shape and explicit text.</p>
            </div>
            <div className="semantic-grid">
              {semanticGroups.map((group) => (
                <article className="semantic-card" key={group.title}>
                  <h4>{group.title}</h4>
                  <div className="badge-list">
                    {group.values.map(([label, tone]) => (
                      <Badge key={label} tone={tone}>
                        {label}
                      </Badge>
                    ))}
                  </div>
                </article>
              ))}
            </div>
            <div className="uncertainty-note">
              <span className="uncertainty-symbol">?</span>
              <div>
                <strong>Uncertainty is a first-class state</strong>
                <p>
                  Insufficient evidence, stale signals and unavailable services
                  use “Unknown” or “Unavailable” — never green, never silently
                  converted to zero.
                </p>
              </div>
            </div>
          </section>

          <section className="design-section" id="typography">
            <SectionHeading
              number="02"
              eyebrow="TYPE & RHYTHM"
              title="Designed for scanning"
            >
              A compact, legible hierarchy pairs a humanist sans with tabular
              data numerals and a quiet technical accent.
            </SectionHeading>
            <div className="type-layout">
              <div className="type-specimens">
                <div className="type-line">
                  <span className="type-label">DISPLAY / 48</span>
                  <p className="type-display">
                    Decisions
                    <br />
                    with context.
                  </p>
                </div>
                <div className="type-line">
                  <span className="type-label">HEADING / 28</span>
                  <p className="type-heading">Security posture</p>
                </div>
                <div className="type-line">
                  <span className="type-label">BODY / 15</span>
                  <p className="type-body">
                    Risk is an advisory signal. Authorization remains
                    independent and is evaluated by the policy service.
                  </p>
                </div>
                <div className="type-line">
                  <span className="type-label">MONO / 12</span>
                  <p className="type-mono">evt_01J8… / 2026-12-06T09:42Z</p>
                </div>
              </div>
              <aside className="type-guides">
                <h3>Type tokens</h3>
                <dl>
                  <div>
                    <dt>Family</dt>
                    <dd>Inter / system sans</dd>
                  </div>
                  <div>
                    <dt>Technical</dt>
                    <dd>ui-monospace</dd>
                  </div>
                  <div>
                    <dt>Scale</dt>
                    <dd>12 · 13 · 15 · 18 · 22 · 28 · 48</dd>
                  </div>
                  <div>
                    <dt>Reading</dt>
                    <dd>1.55 body / 1.15 display</dd>
                  </div>
                  <div>
                    <dt>Data</dt>
                    <dd>Tabular numerals</dd>
                  </div>
                </dl>
              </aside>
            </div>
            <div className="metrics-strip">
              <div>
                <span className="metric-value">
                  24<span>px</span>
                </span>
                <span className="metric-label">GRID UNIT</span>
              </div>
              <div>
                <span className="metric-value">
                  8<span>px</span>
                </span>
                <span className="metric-label">SPACING BASE</span>
              </div>
              <div>
                <span className="metric-value">
                  12<span>col</span>
                </span>
                <span className="metric-label">RESPONSIVE GRID</span>
              </div>
              <div>
                <span className="metric-value">
                  4–20<span>px</span>
                </span>
                <span className="metric-label">RADIUS RANGE</span>
              </div>
              <div className="metric-note">
                Consistent rhythm.
                <br />
                Room for evidence.
              </div>
            </div>
            <div className="foundation-token-grid">
              <article className="token-card">
                <p className="eyebrow">SPACING / 4 PX BASE</p>
                <h3>Measured rhythm</h3>
                <div className="space-scale">
                  {[4, 8, 12, 16, 24, 32, 48].map((value) => (
                    <div className="space-token" key={value}>
                      <i style={{ width: `${value * 1.45}px` }} />
                      <span>{value}</span>
                    </div>
                  ))}
                </div>
                <p className="token-note">
                  Use 8 and 16 px for most control gaps; 24 and 32 px separate
                  content groups.
                </p>
              </article>
              <article className="token-card">
                <p className="eyebrow">SHAPE / RADIUS</p>
                <h3>Purposeful corners</h3>
                <div className="radius-samples">
                  <div>
                    <i className="radius-4" />
                    <span>4 / control</span>
                  </div>
                  <div>
                    <i className="radius-8" />
                    <span>8 / card</span>
                  </div>
                  <div>
                    <i className="radius-12" />
                    <span>12 / panel</span>
                  </div>
                  <div>
                    <i className="radius-20" />
                    <span>20 / feature</span>
                  </div>
                </div>
                <p className="token-note">
                  Pills are reserved for compact status labels and filters.
                </p>
              </article>
              <article className="token-card">
                <p className="eyebrow">ELEVATION / SHADOW</p>
                <h3>Depth with restraint</h3>
                <div className="elevation-samples">
                  <div className="elevation-one">
                    01 <span>Surface lift</span>
                  </div>
                  <div className="elevation-two">
                    02 <span>Overlay</span>
                  </div>
                </div>
                <p className="token-note">
                  Hairline borders establish structure; shadows only separate
                  floating content.
                </p>
              </article>
              <article className="token-card">
                <p className="eyebrow">LAYOUT / 12 COLUMNS</p>
                <h3>Adapt to the viewport</h3>
                <div className="grid-samples">
                  <div className="grid-bars twelve" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                  </div>
                  <div className="grid-bars eight" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                    <i />
                  </div>
                  <div className="grid-bars four" aria-hidden="true">
                    <i />
                    <i />
                    <i />
                    <i />
                  </div>
                </div>
                <p className="token-note">
                  12 desktop · 8 tablet · 4 mobile. 24 px gutters, 16 px on
                  small screens.
                </p>
              </article>
              <article className="token-card icon-token-card">
                <p className="eyebrow">ICONOGRAPHY / LINEAR</p>
                <h3>Consistent, quiet symbols</h3>
                <div className="icon-samples">
                  <span aria-hidden="true">⌕</span>
                  <span aria-hidden="true">✓</span>
                  <span aria-hidden="true">↗</span>
                  <span aria-hidden="true">!</span>
                  <span aria-hidden="true">⟳</span>
                </div>
                <p className="token-note">
                  Use 16/20 px icons, 1.75 px strokes, rounded joins. Pair
                  status icons with a text label; avoid decorative glyph-only
                  controls.
                </p>
              </article>
            </div>
          </section>

          <section className="design-section" id="components">
            <SectionHeading
              number="03"
              eyebrow="COMPONENT LANGUAGE"
              title="Quiet, precise, reusable"
            >
              Controls stay predictable under pressure. Their labels describe
              the action; their states explain what is happening.
            </SectionHeading>
            <article className="component-panel">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">ACTIONS</p>
                  <h3>Buttons & interaction states</h3>
                </div>
                <span className="panel-code">COMPONENT / 01</span>
              </div>
              <div className="button-showcase">
                <div className="button-row">
                  <button
                    className="btn btn-primary"
                    onClick={() => {
                      setShowToast(true);
                      window.setTimeout(() => setShowToast(false), 2800);
                    }}
                  >
                    Review assessment <span aria-hidden="true">↗</span>
                  </button>
                  <button className="btn btn-secondary">View event log</button>
                  <button className="btn btn-quiet">Cancel</button>
                  <button className="btn btn-danger">Revoke access</button>
                  <button className="btn btn-primary" disabled>
                    Unavailable
                  </button>
                </div>
                <p className="component-caption">
                  Hover, focus and pressed states use subtle contrast shifts.
                  Destructive actions use an explicit label and a confirmation
                  step.
                </p>
              </div>
            </article>

            <div className="component-grid">
              <article className="component-panel">
                <div className="panel-heading">
                  <div>
                    <p className="eyebrow">INPUTS</p>
                    <h3>Clear field affordance</h3>
                  </div>
                  <span className="panel-code">COMPONENT / 02</span>
                </div>
                <label className="field-label" htmlFor="search-demo">
                  Search by event, agent or reference
                </label>
                <div className="input-wrap">
                  <span aria-hidden="true">⌕</span>
                  <input
                    id="search-demo"
                    type="search"
                    placeholder="e.g. authorization.denied"
                  />
                  <kbd>/</kbd>
                </div>
                <p className="field-help">
                  Search uses references and event metadata. Sensitive content
                  is not indexed here.
                </p>
                <label
                  className="field-label disabled-label"
                  htmlFor="disabled-demo"
                >
                  Unavailable filter
                </label>
                <input
                  className="text-input"
                  id="disabled-demo"
                  disabled
                  value="Requires connected service"
                  readOnly
                />
              </article>
              <article className="component-panel">
                <div className="panel-heading">
                  <div>
                    <p className="eyebrow">FEEDBACK</p>
                    <h3>Loading, empty & error</h3>
                  </div>
                  <span className="panel-code">COMPONENT / 03</span>
                </div>
                <div className="state-examples">
                  <div className="mini-state">
                    <span className="spinner" aria-hidden="true" />
                    <span>
                      <strong>Loading events</strong>
                      <small>Refreshing from the gateway…</small>
                    </span>
                  </div>
                  <div className="mini-state empty-state">
                    <span className="state-icon" aria-hidden="true">
                      ∅
                    </span>
                    <span>
                      <strong>No matching events</strong>
                      <small>Adjust filters or choose another window.</small>
                    </span>
                  </div>
                  <div className="mini-state error-state">
                    <span className="state-icon" aria-hidden="true">
                      !
                    </span>
                    <span>
                      <strong>Service unavailable</strong>
                      <small>
                        Request ID: req_8d12…{" "}
                        <button className="inline-action">Retry</button>
                      </small>
                    </span>
                  </div>
                </div>
              </article>
            </div>

            <article className="component-panel table-panel">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">DATA DENSITY</p>
                  <h3>Evidence table</h3>
                </div>
                <span className="panel-code">COMPONENT / 04</span>
              </div>
              <ScrollableRegion
                label="Example security records"
                className="table-scroll"
              >
                <table>
                  <caption className="sr-only">
                    Example event records with explicit severity labels
                  </caption>
                  <thead>
                    <tr>
                      <th scope="col">EVENT</th>
                      <th scope="col">SEVERITY</th>
                      <th scope="col">SOURCE</th>
                      <th scope="col">OCCURRED AT</th>
                      <th scope="col">STATE</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>
                        <code>authorization.denied</code>
                      </td>
                      <td>
                        <Badge tone="critical">Critical</Badge>
                      </td>
                      <td>gateway</td>
                      <td className="mono-cell">09:42:18 UTC</td>
                      <td>
                        <span className="table-state">
                          <i className="state-square denied-square" />
                          Recorded
                        </span>
                      </td>
                    </tr>
                    <tr>
                      <td>
                        <code>risk.updated</code>
                      </td>
                      <td>
                        <Badge tone="warning">Review</Badge>
                      </td>
                      <td>ml</td>
                      <td className="mono-cell">09:40:02 UTC</td>
                      <td>
                        <span className="table-state">
                          <i className="state-square unknown-square" />
                          Unknown
                        </span>
                      </td>
                    </tr>
                    <tr>
                      <td>
                        <code>research.finished</code>
                      </td>
                      <td>
                        <Badge tone="synthetic">Synthetic</Badge>
                      </td>
                      <td>twin</td>
                      <td className="mono-cell">09:31:45 UTC</td>
                      <td>
                        <span className="table-state">
                          <i className="state-square synthetic-square" />
                          Mock-kind
                        </span>
                      </td>
                    </tr>
                  </tbody>
                </table>
              </ScrollableRegion>
              <div className="table-foot">
                <span>Example records · illustrative only</span>
                <span>
                  01—03{" "}
                  <button aria-label="Previous page" className="pager" disabled>
                    ←
                  </button>
                  <button aria-label="Next page" className="pager">
                    →
                  </button>
                </span>
              </div>
            </article>
          </section>

          <section className="design-section" id="data-visualization">
            <SectionHeading
              number="04"
              eyebrow="VISUAL EVIDENCE"
              title="Charts that explain, not decorate"
            >
              Sequential, color-vision-aware hues identify series. Semantic
              status colors remain reserved for state, never reused as chart
              categories.
            </SectionHeading>
            <div className="viz-layout">
              <article className="component-panel viz-panel">
                <div className="panel-heading">
                  <div>
                    <p className="eyebrow">SERIES PALETTE</p>
                    <h3>Distinct without shouting</h3>
                  </div>
                  <span className="panel-code">VIZ / SEQUENTIAL</span>
                </div>
                <div className="palette-bars">
                  {palette.map(([label, color], i) => (
                    <div className="palette-row" key={label}>
                      <span className="palette-index">0{i + 1}</span>
                      <span className="palette-name">{label}</span>
                      <div className="palette-track">
                        <i
                          style={{
                            background: color,
                            width: `${100 - i * 9}%`,
                          }}
                        />
                      </div>
                      <span className="palette-pattern">
                        {i % 2 ? "— —" : "● ●"}
                      </span>
                    </div>
                  ))}
                </div>
                <div className="chart-summary">
                  <span className="summary-icon" aria-hidden="true">
                    ↗
                  </span>
                  <p>
                    <strong>Text equivalent</strong>
                    <br />
                    Series 01 is highest; Series 06 is lowest across the
                    displayed interval.
                  </p>
                </div>
              </article>
              <aside className="viz-side">
                <div className="viz-note">
                  <span className="note-index">A</span>
                  <div>
                    <strong>Always identify the unit</strong>
                    <p>
                      Counts, rates and confidence are never interchangeable.
                    </p>
                  </div>
                </div>
                <div className="viz-note">
                  <span className="note-index">B</span>
                  <div>
                    <strong>Show provenance in context</strong>
                    <p>
                      Mock and synthetic labels remain visible in legends and
                      tooltips.
                    </p>
                  </div>
                </div>
                <div className="viz-note">
                  <span className="note-index">C</span>
                  <div>
                    <strong>Keep the table nearby</strong>
                    <p>
                      Every chart has an equivalent data view and missing-value
                      state.
                    </p>
                  </div>
                </div>
                <div className="uncertainty-chip">
                  <Badge tone="unknown">Unknown</Badge>
                  <span>is not zero.</span>
                </div>
              </aside>
            </div>
          </section>

          <section className="design-section" id="accessibility">
            <SectionHeading
              number="05"
              eyebrow="ACCESSIBILITY & MOTION"
              title="Confidence through consistency"
            >
              Aim for WCAG 2.2 AA across supported views, including keyboard
              use, contrast, reflow and assistive technology.
            </SectionHeading>
            <div className="guideline-grid">
              <article className="guideline-card">
                <span className="guideline-number">01</span>
                <h3>Visible focus</h3>
                <p>
                  All controls use a high-contrast two-pixel focus ring with
                  offset. Focus follows document order and never disappears
                  behind sticky UI.
                </p>
                <div className="focus-demo">
                  <button className="btn btn-secondary demo-focused">
                    Focused control <span aria-hidden="true">↵</span>
                  </button>
                  <span>2 px ring / 3 px offset</span>
                </div>
              </article>
              <article className="guideline-card">
                <span className="guideline-number">02</span>
                <h3>Color plus language</h3>
                <p>
                  Status is conveyed through a text label and icon or shape. Do
                  not rely on hue, chart legend color, or position alone.
                </p>
                <div className="contrast-demo">
                  <span>
                    <i className="contrast-dot" /> <b>Denied</b>{" "}
                    <small>×</small>
                  </span>
                  <span>
                    <i className="contrast-dot warning-dot" /> <b>Review</b>{" "}
                    <small>◷</small>
                  </span>
                </div>
              </article>
              <article className="guideline-card">
                <span className="guideline-number">03</span>
                <h3>Motion with purpose</h3>
                <p>
                  Prefer instant feedback. Use 120–180 ms for small transitions;
                  no looping animation except a restrained loading indicator.
                </p>
                <div className="motion-demo">
                  <span className="motion-track">
                    <i />
                  </span>
                  <span>120 ms · ease-out</span>
                </div>
              </article>
              <article className="guideline-card">
                <span className="guideline-number">04</span>
                <h3>Reduced motion</h3>
                <p>
                  Honor <code>prefers-reduced-motion</code>. Remove transforms,
                  parallax and animated chart transitions when requested.
                </p>
                <div className="reduced-demo">
                  <span className="reduced-icon">◌</span>
                  <span>Reduced motion supported</span>
                </div>
              </article>
            </div>
            <div className="accessibility-footer">
              <div>
                <span className="access-check">✓</span>
                <div>
                  <strong>
                    Accessibility is part of the component contract.
                  </strong>
                  <p>
                    Check text and essential control contrast in both themes.
                    Provide accessible chart summaries and tables. Aim for a 24
                    × 24 CSS px minimum target size where applicable.
                  </p>
                </div>
              </div>
              <span className="wcag-mark">
                WCAG
                <br />
                <b>2.2 AA</b>
              </span>
            </div>
          </section>

          <footer className="page-footer">
            <a className="footer-brand" href="#top">
              <Mark small />
              <span>SentinelAI X</span>
            </a>
            <span>DESIGN LANGUAGE / PHASE 06</span>
            <span>Built for clarity under pressure.</span>
          </footer>
        </div>
      </section>

      {showToast && (
        <div className="toast" role="status" aria-live="polite">
          <span className="toast-check">✓</span>
          <span>
            <strong>Review opened</strong>
            <small>Illustrative interaction · no API request sent</small>
          </span>
          <button
            onClick={() => setShowToast(false)}
            aria-label="Dismiss notification"
          >
            ×
          </button>
        </div>
      )}
    </main>
  );
}
