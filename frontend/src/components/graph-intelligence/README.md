# Graph intelligence dashboard

Route: `/graph-intelligence`.

## Graph library decision

The dashboard uses Cytoscape.js `3.35.0` (MIT). The graph is a typed security network with dozens to hundreds of entity and relationship records, so Cytoscape's network-oriented canvas renderer, built-in layouts, pan/zoom gestures, selection and direct graph APIs fit better than a React node editor. `@xyflow/react` is also actively maintained and MIT licensed; it is better suited to workflow and node-based editors whose nodes are React UI and whose edges describe a designed flow. It was evaluated but not added.

## Data sources and trust boundary

- `public/fixtures/graph-synthetic-demo.json` was generated from `ml_engine.graph_intelligence.SyntheticGraphGenerator` (seed `20261201`, schema `1.0.0`). It contains 3 synthetic organization partitions and 3 snapshots per partition.
- The fixture is projected through the ML visualization contract and contains no synthetic ground-truth labels, node/edge risk scores, or model confidence. Its structural statistics were computed by the existing graph utility.
- Digital Twin v1 dataset generation currently returns a metadata view (counts/hash/license) rather than graph records or relationship export. The frontend does not infer Twin relationships from that metadata.
- Gateway v1 exposes `POST /api/v1/graph` with UUID `graph_ref` and `evidence_ref`; a success returns only a `ServiceReceipt`. No graph/snapshot GET, assessment result, score, confidence, or polling route is published.
- Assessment submission accepts only server-authorized opaque references and never retries automatically. The browser does not grant access to graphs.

## Interaction and scale

The canvas uses an initial 500-node projection ceiling, no viewport animation, reduced pixel ratio, hidden viewport edges and client-side filters. The generated demonstration fixture is smaller. Organization/snapshot selectors, type/relationship/risk filters, search, layout, zoom/pan/fit, details, structural snapshot diffs and JSON export work only over the clearly labeled synthetic fixture. Keyboard and assistive technology users can inspect/select graph elements through paginated node and relationship tables.

Graph relationships are displayed as associations. Structural changes and advisory risk categories must not be interpreted as causal proof or authorization decisions.
