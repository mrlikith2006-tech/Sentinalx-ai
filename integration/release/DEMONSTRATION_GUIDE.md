# Academic demonstration guide (v1.0.0-rc.1 proposal)

**What can be demonstrated honestly today:** the separate components, using their own tests, research bundles and the
frontend in labelled **development-mock** mode. **What cannot be demonstrated:** the integrated platform. No
integrated workflow has passed (see `full_system_acceptance_report.md`). No screenshots were captured for this guide,
and none should be presented as integrated-system output.

Every demo below uses synthetic or fictional data only.

| # | Topic | What to show (real, implemented) | Command / location | Label to state aloud |
|---|---|---|---|---|
| 1 | Platform architecture | Contracts v1, service boundaries | `docs/architecture/system_design.md`, `backend/contracts/v1/README.md` | "Designed architecture. Integration pending" |
| 2 | AI agent management | Identity registry lifecycle | `python -m pytest security/tests -k "registry or lifecycle" -v` | Component test, in-memory store |
| 3 | Zero Trust authorization | Default-deny, grant checks | `python -m pytest tests/authorization -q` | Component test |
| 4 | Human approval | Single-use, self-approval rejected | `python -m pytest tests/authorization/test_mcp_approval_regression.py -v` | Component test. 2 known xfails (D-MCP-1/2) |
| 5 | ML security assessments | Baseline, hybrid and transformer results | `ml_engine/docs/reports/research_eval_v1/README.md` (charts under `charts/`) | Synthetic research data |
| 6 | Behavioral intelligence | **Not implemented** (D-ML-1) | — | Say so explicitly |
| 7 | Graph intelligence | Synthetic graph risk | `python -m pytest ml_engine/tests/test_graph_intelligence.py -v` | Synthetic |
| 8 | Explainable AI | Explanation fidelity experiment | `research_eval_v1` Exp 9. `ml_engine/tests/test_explainable_ai.py` | Synthetic |
| 9 | RAG security | Authorized retrieval and integrity checks | `python -m pytest knowledge_security/tests/test_rag_gateway.py -v` | `LocalVectorStore`, not Qdrant |
| 10 | Privacy protection | Synthetic PII detection and redaction | `python -m pytest knowledge_security/tests/test_pii_detector.py knowledge_security/tests/test_data_redactor.py -v` | Fictional records. No compliance claim |
| 11 | Digital twin | Twin API health and a bounded simulation | Start the twin (`INSTALLATION_GUIDE.md` §2). `digital_twin/research_eval/results/RESULTS.md` | Simulation, not operational data. Pause/cancel defects open |
| 12 | Research laboratory | Frontend research pages in mock mode | `cd frontend; npm run dev` with `NEXT_PUBLIC_ENABLE_API_MOCKS=true` (development only) | The UI labels responses `development-mock` |
| 13 | Audit verification | Hash-chain verification and tamper detection | `python -m pytest security/tests -k audit -v` | Component test, in-memory store |

Smoke-test evidence that can be shown: `integration/smoke_tests/results/20261217T150550Z/summary.json`. It shows real
startup timings, refusal of unauthenticated requests, and clean shutdown.

Before giving a demonstration, re-run every listed command and show its live output. Do not reuse output from this
document.
