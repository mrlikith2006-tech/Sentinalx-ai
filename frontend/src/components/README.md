# SentinelAI X component library

Import common UI building blocks from `@/components/ui` and domain status views from `@/components/security/indicators`. Theme behavior comes from the existing semantic CSS variables in `src/styles/globals.css`; component styles are in `src/styles/components.css`.

## Component catalog

The interactive catalog at `/components` renders live examples from this library. Its records and statuses are explicitly labelled as UI fixtures and must not be treated as security findings.

Dark and light canvas colors are `#0B1120` and `#F2F6FA`. Primary text uses `#F1F5F9` and `#172235`. Accent uses `#38BDF8` and `#0369A1`. Semantic feedback uses separate foreground/background pairs and visible text labels. The six visualization colors carry matching legend labels or table equivalents. Base text is 14px with 1.5 line height. Radius values are 5, 9, 14 and 20px. Two shadow levels distinguish raised surfaces and overlays. A two-layer focus ring uses the canvas or surface and accent. The 1,420px maximum content width and responsive grids let dashboard cards reflow before their controls lose usable space. [Theme and focus rules](../styles/globals.css) · [Measured accessibility review](../../ACCESSIBILITY_REVIEW.md)

### Controls and overlays

- `Button`: primary, secondary, ghost, danger, loading and disabled variants. Loading disables repeat activation and announces busy state.
- `Input`, `SelectField`, `SelectMenu`, `Checkbox`, `RadioGroup`, `Switch`, `SearchField`, `DateRangeSelector`: labeled form controls with descriptions and validation messages.
- `Dialog`, `Drawer`, `ConfirmationDialog`, `Popover`, `Tooltip`, `DropdownMenu`, `Tabs`, `Accordion`: Radix-backed overlays and navigation controls with managed focus and keyboard patterns.
- `FilterPanel`: submit/reset container. The parent owns its applied filter state and should wire both callbacks.

### Data display and feedback

- `Card`, `MetricCard`, `DataTable`, `Pagination`, `Timeline`, `ChartContainer`, `CodeViewer`, `JsonViewer`, `MetadataViewer`.
- `StatusIndicator`, `SeverityIndicator`, `ProgressIndicator`, `LoadingSkeleton`, `EmptyState`, `ErrorState`, `NotificationMessage`.
- `DataTable` takes a stable row key and column renderers. Mark a column `sortable` only when passing `onSort`; the parent owns and applies sorting so remote data can use its server contract.
- `Pagination` is offset-based and takes an explicit `hasMore`; this aligns with the current Gateway page envelope, which does not return a total count.
- `ChartContainer` requires a plain-language `dataSummary`. Include an equivalent text summary when embedding a chart library.

### Security indicators

`RiskScoreIndicator`, `AgentStatusIndicator`, `AuthorizationDecisionIndicator`, `ModelConfidenceIndicator`, `PrivacyAssessmentIndicator`, `ServiceHealthIndicator`, `DocumentIntegrityIndicator`, `SimulationStatusIndicator` and `ResearchExperimentStatusIndicator` use explicit text for each state. Null or unknown values remain visibly unknown. Model confidence is intentionally not described as calibrated probability unless model metadata confirms calibration.

## Interaction and accessibility guidance

- Prefer Radix primitives for dialogs, menus, popovers, tabs, accordions, select menus, checkboxes, radios, switches, progress and tooltips; use native HTML for inputs, date controls and tables.
- Associate every field with a visible label. Use `error` for validation messages, with `role="alert"` and `aria-describedby` associations.
- Keep destructive actions behind `ConfirmationDialog` when the action is consequential. Its caller supplies the actual operation.
- Pass `retry` to `ErrorState` only when retry is safe and meaningful. Use a user-driven retry; the component never retries itself.
- Status must always include a text label. Do not rely on color, icon shape or placement alone.
- Avoid rendering raw prompts, credentials, access tokens or other sensitive payloads in code or metadata viewers.
- Components inherit dark/light semantic variables and support reduced-motion preferences. Maintain visible keyboard focus, and do not remove component focus rings.

## Component verification

Run `npm test` from `frontend/`. It runs the existing session tests and the Node test-runner component interaction/accessibility checks in `tests/components.test.tsx` using jsdom and React Testing Library.
