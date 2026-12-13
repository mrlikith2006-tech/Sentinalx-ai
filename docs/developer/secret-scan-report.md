# Secret Scanning & Repository Configuration Report

Generated: 2026-12-13T13:42:06+00:00

## Coverage

| Scanner | Scope | Result |
|---|---|---|
| detect-secrets 1.5.0 (all plugins) | HEAD working tree, 403 live + 25 allowlisted findings | low: 403 |
| git-history high-signal patterns | 43 revisions, 0 findings | none |
| Secure-config checks | 7 check groups (RC-1..RC-8) | see below |

Exclusions: node_modules, .venv, .git, .next, test-artifacts, __pycache__, results dirs, package-lock.json, *.lock, *.min.js/css. Lockfile integrity hashes are not secrets.

CI complement: `.github/workflows/security-scan.yml` runs gitleaks over full history (schedule/main) and PR ranges with SARIF output.

## Working-tree findings (masked)

| Severity | Rule | Location | Secret ID |
|---|---|---|---|
| — | — | no findings | — |

### Low-severity heuristic findings (403)

Entropy-based detectors (Hex/Base64 High Entropy String) flag hashes, digests and encoded blobs that are usually not secrets. Grouped by file; each requires manual classification before being treated as a credential.

| File | Findings |
|---|---|
| `ml_engine/docs/reports/research_eval_v1/results.json` | 38 |
| `backend/contracts/v1/freeze.json` | 28 |
| `ml_engine/docs/reports/transformer_v1/run.json` | 21 |
| `ml_engine/experiments/transformer-v1-20261201T152139Z-aaafd37b/run.json` | 21 |
| `ml_engine/experiments/transformer-v1-20261201T151846Z-aaafd37b/run.json` | 18 |
| `ml_engine/models/transformer_registry.json` | 15 |
| `ml_engine/models/registry.json` | 11 |
| `ml_engine/experiments/transformer-v1-20261201T132414Z-aaafd37b/run.json` | 9 |
| `ml_engine/docs/reports/baseline_v1/run.json` | 6 |
| `ml_engine/docs/reports/research_eval_v1/runs/exp02-traditional-vs-transformer/seed-42.json` | 6 |
| `ml_engine/experiments/baseline-v1-20261201T031226Z-27ad1293/run.json` | 6 |
| `ml_engine/experiments/transformer-smoke/run.json` | 6 |
| `ml_engine/docs/reports/research_eval_v1/runs/exp01-rules-vs-ml/seed-101.json` | 5 |
| `ml_engine/docs/reports/research_eval_v1/runs/exp01-rules-vs-ml/seed-103.json` | 5 |
| `ml_engine/docs/reports/research_eval_v1/runs/exp01-rules-vs-ml/seed-104.json` | 5 |
| `ml_engine/docs/reports/research_eval_v1/runs/exp01-rules-vs-ml/seed-105.json` | 5 |
| `ml_engine/experiments/research_eval_work/exp01-rules-vs-ml/seed-101/exp01-rules-vs-ml-seed-101-20261203T155349Z-dd780e/run.json` | 5 |
| `ml_engine/experiments/research_eval_work/exp01-rules-vs-ml/seed-102/exp01-rules-vs-ml-seed-102-20261203T155455Z-5aa225/run.json` | 5 |
| `ml_engine/experiments/research_eval_work/exp01-rules-vs-ml/seed-103/exp01-rules-vs-ml-seed-103-20261203T155600Z-4e4857/run.json` | 5 |
| `ml_engine/experiments/research_eval_work/exp01-rules-vs-ml/seed-104/exp01-rules-vs-ml-seed-104-20261203T155705Z-c15625/run.json` | 5 |
| `ml_engine/experiments/research_eval_work/exp01-rules-vs-ml/seed-105/exp01-rules-vs-ml-seed-105-20261203T155812Z-929812/run.json` | 5 |
| `ml_engine/models/transformer/catalog.py` | 5 |
| `ml_engine/models/transformer/configs/transformer_v1.json` | 5 |
| `ml_engine/docs/reports/research_eval_v1/runs/exp01-rules-vs-ml/seed-102.json` | 4 |
| `ml_engine/experiments/graph-v1-20261202T032517Z-eabdba7e/registry.json` | 4 |
| … | 74 more files in results/secret-scan.json |

### Allowlisted (verified synthetic fixtures)

| Severity | Rule | Location | Secret ID |
|---|---|---|---|
| critical | AWS Access Key | `knowledge_security/VERIFICATION_REPORT.md:15` | `25910f981e85` |
| critical | AWS Access Key | `knowledge_security/research/redaction_evaluation.py:61` | `25910f981e85` |
| critical | AWS Access Key | `tests/secret_scanning/test_secret_scanning.py:22` | `25910f981e85` |
| critical | AWS Access Key | `tests/unit/test_repository_config.py:156` | `25910f981e85` |
| medium | Secret Keyword | `.github/workflows/backend-tests.yml:52` | `3792bd9a3ebe` |
| medium | Basic Auth Credentials | `.github/workflows/backend-tests.yml:59` | `3792bd9a3ebe` |
| medium | Secret Keyword | `frontend/package.json:12` | `5f405eff1204` |
| medium | Secret Keyword | `infrastructure/docker/docker-compose.dev.yml:115` | `dff2bb5279f7` |
| medium | Secret Keyword | `infrastructure/docker/docker-compose.test.yml:18` | `a94a8fe5ccb1` |
| medium | Secret Keyword | `knowledge_security/privacy/pii_detector.py:42` | `a7423cbda173` |
| medium | Secret Keyword | `knowledge_security/privacy/privacy_engine.py:46` | `9ac249b8894a` |
| medium | Secret Keyword | `knowledge_security/tests/test_pii_detector.py:57` | `a7423cbda173` |
| low | JSON Web Token | `ml_engine/tests/test_schema_normalization.py:70` | `d7d2cfd52862` |
| medium | Secret Keyword | `ml_engine/tests/test_schema_normalization.py:83` | `87de4f4a0ce7` |
| medium | Secret Keyword | `security/tests/test_audit.py:84` | `f3bbbd66a63d` |
| medium | Secret Keyword | `tests/api_contract/test_multimodal_schemas_qa.py:150` | `a3caddb38202` |
| medium | Secret Keyword | `tests/integration/test_multimodal_pipeline_qa.py:163` | `a3caddb38202` |
| medium | Secret Keyword | `tests/privacy/test_pii_detection_qa.py:50` | `7f47481aae6d` |
| medium | Secret Keyword | `tests/secret_scanning/scanner.py:51` | `9235afd3e988` |
| medium | Secret Keyword | `tests/secret_scanning/test_secret_scanning.py:22` | `25910f981e85` |
| medium | Secret Keyword | `tests/security_regression/test_multimodal_invariants.py:146` | `a3caddb38202` |
| medium | Basic Auth Credentials | `tests/unit/test_backend_config_qa.py:17` | `1a91d62f7ca6` |
| medium | Basic Auth Credentials | `tests/unit/test_backend_config_qa.py:92` | `56e28b2bbe5c` |
| medium | Secret Keyword | `tests/unit/test_backend_config_qa.py:92` | `9621421fe919` |
| medium | Secret Keyword | `tests/unit/test_document_scanner_qa.py:399` | `a3caddb38202` |

## Git history findings (masked)

| Severity | Rule | Location | Secret ID |
|---|---|---|---|
| — | — | no findings | — |

## Repository configuration checks

| ID | Check | Status | Details |
|---|---|---|---|
| RC-1 | .env.example contains placeholders only | **pass** | — |
| RC-2 | Sensitive env files excluded & untracked | **pass** | — |
| RC-3 | Test fixtures contain fictional values | **pass** | — |
| RC-4 | Docker images require no embedded credentials | **pass** | — |
| RC-5 | GHA permissions least-privilege; secrets not echoed | **pass** | — |
| RC-7 | Research artifacts exclude sensitive information | **pass** | — |
| RC-8 | Frontend configuration excludes backend secrets | **pass** | — |

## Recommendations

- Keep `.github/workflows/security-scan.yml` gitleaks job enabled; it is the authoritative full-history scan (this report's history pass is a high-signal complement).
- Any future confirmed live credential requires **authorized rotation** by the credential owner; this report does not reproduce values, revoke credentials, or rewrite history.
- Review `tests/secret_scanning/allowlist.yaml` entries whenever the referenced files change; entries are keyed by file + secret hash.
- Route all real credentials through the secret store / environment injection — never commit `.env` files or embedded image credentials.

## Limitations

- detect-secrets covers the HEAD working tree only; history coverage is a high-signal pattern grep, not a full entropy rescan — the CI gitleaks job is the authoritative history scan.
- Scanner databases/plugins are version-pinned at scan time; novel secret formats may evade detection.
- Absence of findings does not prove the repository is secret-free; coverage is limited to committed, non-excluded files at HEAD plus the pattern set above across reachable revisions.
- Entropy findings (Base64/Hex High Entropy) are heuristic and may include non-secret material; each requires manual classification.
