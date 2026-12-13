# Phase 1 corrective maintenance after Phase 7

**Review decision, 2026-12-13.** R-09 and D-DEP-1 are resolved on the backend remediation branch based on QA commit `3bd065e`. Release-wide acceptance and Phase 8 integration remain pending.

## Evidence reviewed

The [Phase 7 verification](../developer/phase7-qa-verification.md), including its section 8 readiness assessment, the [quality gates](../developer/quality-gate-report.md), [defect register](../developer/defect-register.md), QA test sources, and the original shared release at `a09c2dd` supplied the baseline. The requested `PHASE_7_COMPLETION_REPORT.md` and `PHASE_8_INTEGRATION_READINESS.md` were absent from the checkout and local branch history. The working workspace also contained later, uncommitted owner changes. Verification used a separate checkout of the specified QA commit.

## R-09 — frozen contract drift

The original failing node is `tests/api_contract/test_contract_freeze.py::test_release_contract_manifest`. The defect register names the wrong test module. Before remediation this node failed on file membership and content. The 24 synthetic exchanges and three generated wire exports themselves validated.

The v1 manifest covers 28 files. Its validator discovers every Markdown file in the handoff directory. The previous release wrapper removed a single Phase 1 report from that set. By the QA commit the directory had eight post-freeze documents: the four Phase 1, 2, 5 and 6 completion reports, three Phase 5 recipient handoffs, and the twin integration guide. Three files occupying frozen paths also had new content. Devin added service specifications and readiness notes; Cline appended twin implementation and deployment evidence; OpenCode replaced the original frontend specification with a frontend milestone handoff. Those publications mix implementation status and service-specific details with references to the normative interfaces.

The release verifier now anchors the original manifest digest and verifies every original SHA-256. For the three updated handoffs it checks archived original bytes retrieved directly from `a09c2dd` and separately checks the later publication at the existing path. All other frozen paths are checked in place. A supplemental digest list identifies each reviewed publication, including this report. Both content and membership must match. Unknown additions, missing paths and content drift fail the gate. A future handoff publication requires review and an explicit digest update. The historical low-level `backend.contracts.v1.validate` default still compares the entire directory with its original snapshot. The release entry point used by the unchanged R-09 test is `python -m backend.verification.release_contracts`.

**Compatibility.** Contract version remains **1.0.0**. The backend produces the REST, event and WebSocket contracts. Devin and Cline supply independent domain services; OpenCode consumes dashboard REST and WebSocket data. Copilot validates the exchange catalog; Claude consumes the shared interfaces during later integration. Routes, fields, decision authority, error semantics and existing handoff URLs are preserved. Service-specific vocabulary in later documents does not supersede the approved exchange catalog. No wire migration or new contract version is required.

## D-DEP-1 — Starlette

The previous runtime lock selected Starlette 0.52.1 under FastAPI 0.128.8, which declares `starlette>=0.40.0,<1.0.0`. The ten scanner rows include alias duplicates for five vulnerabilities. The GitHub advisory records give the following affected ranges and first fixes.

- PYSEC-2026-161 / CVE-2026-48710. Host-header validation, affected through 1.0.0, fixed in 1.0.1. [Advisory](https://github.com/advisories/GHSA-86qp-5c8j-p5mr)
- PYSEC-2026-2280 / CVE-2026-48817. HTTP method dispatch, affected below 1.1.0, fixed in 1.1.0. [Advisory](https://github.com/advisories/GHSA-x746-7m8f-x49c)
- PYSEC-2026-2281 / CVE-2026-48818. Windows static-file path handling, affected below 1.1.0, fixed in 1.1.0. [Advisory](https://github.com/advisories/GHSA-wqp7-x3pw-xc5r)
- PYSEC-2026-248 / CVE-2026-54282. URL authority construction, affected below 1.3.0, fixed in 1.3.0. [Advisory](https://github.com/advisories/GHSA-jp82-jpqv-5vv3)
- PYSEC-2026-249 / CVE-2026-54283. URL-encoded form limits, affected from 0.4.1 through versions below 1.3.1, fixed in 1.3.1. [Advisory](https://github.com/advisories/GHSA-82w8-qh3p-5jfq)

The requirements and universal hash lock now select **FastAPI 0.133.0 and Starlette 1.3.1**. Published release metadata for each stable FastAPI release from 0.128.8 through 0.132.1 excludes Starlette 1.x. FastAPI 0.133.0 declares `starlette>=0.40.0`. Starlette 1.3.1 is the lowest release covering all five fixes. Only these two resolved package versions changed. The patched runtime installed with hash verification. [FastAPI release metadata](https://pypi.org/pypi/fastapi/0.133.0/json) · [Starlette release metadata](https://pypi.org/pypi/starlette/1.3.1/json)

## Verification

- Original R-09 node failed before the correction and passed afterward. All 28 frozen records, 24 typed exchanges and three exports verified. Five new negative tests reject changed wire data, a missing file, an unexpected file, a changed current publication and a changed archived original.
- Python 3.12.10 backend suite including disposable PostgreSQL and migration checks: **113 passed**, zero skips. TestClient issued two deprecation warnings for HTTPX and AnyIO compatibility.
- Central authorization suite: **315 passed, 2 expected failures** (Devin's D-MCP-1 and D-MCP-2).
- Central API contract modules collectable at this commit: **101 passed, 1 skipped**. The default frontend generator command skipped because its tool was absent in the clean checkout. A separate comparison using the installed, lock-matching openapi-typescript 7.13.0 produced the committed TypeScript client exactly after newline normalization. The entire API directory was attempted first. Three modules could not collect due to absent knowledge-security and ML owner sources (`test_knowledge_schemas_qa.py`, `test_multimodal_schemas_qa.py`, `test_model_contracts.py`).
- `python -m pip_audit --require-hashes --no-deps --disable-pip -r backend/requirements.lock` checked the already fully resolved runtime lock and reported **no known vulnerabilities**. No advisories were ignored and no exception was added. PyPI's history lists the five findings on 0.52.1 and none on 1.3.1 at verification time. `uv pip check` found all installed packages compatible.
- Supply-chain artifact suite: **8 passed, 1 failed**. The inventory test requires a model registry artifact which is absent at this commit. This is separate from the live dependency audit.
- Python compilation passed. Backend Pyright returned **0 errors and 0 warnings**. Changed Python files passed Ruff. Full backend Ruff reported 17 findings outside those files.
- An initial pytest run encountered a host-blocked native DLL in an auto-loaded Hypothesis plugin. The reported tests used pytest with the required asyncio plugin explicitly loaded.

## Modified files

- `backend/requirements.txt`, `backend/requirements.lock` — compatible framework pins and release hashes.
- `backend/verification/release_contracts.py`, `backend/verification/phase7_handoff_hashes.json` — original freeze and reviewed publication verification.
- `backend/verification/v1_handoffs/phase_02_devin.md`, `phase_05_cline.md`, `phase_06_opencode.md` in the same directory — original approved text, byte-preserved.
- `backend/tests/test_release_contracts.py` — negative integrity regressions.
- `docs/agent_handoffs/PHASE_1_REMEDIATION_REPORT.md` — this evidence.

## Integration readiness

These two backend findings can be closed on this branch. The original Copilot-owned defect and quality-gate reports remain historical evidence against `3bd065e`. Copilot can reconcile the central register against this handoff. Outstanding service-owner defects, missing cross-project inputs and integration requirements in the Phase 7 readiness assessment still apply. This maintenance verified local components and published contracts. Phase 8 and final cross-service integration have not started here.
