# tests/ — Cross-project acceptance suite (Phase 7, GitHub Copilot)

Repository-level verification that no single service owner can own:
frozen contract integrity, configuration validity, test-infrastructure
presence, and committed-file secret hygiene.

## Run

```bash
# from repository root, Python 3.12 target (3.11 works for local smoke)
python -m pytest tests/ -q
```

Prerequisites: `backend/requirements.txt` + `backend/requirements-test.txt`
installed (the contract gates import the backend). Without them the contract
tests skip with an explicit reason — recorded as missing-prerequisite
evidence, never a pass.

## What is covered

| File | Gate |
|---|---|
| `test_contract_freeze.py` | `backend.contracts.v1.validate --candidate` + `backend.verification.release_contracts` |
| `test_repository_config.py` | requirements manifests bounded/parseable; all committed YAML parses; no high-confidence credential patterns |
| `test_test_infrastructure.py` | owner test dirs exist and collect; `.github/` files populated and valid; pytest.ini + docs/developer present |

## What is deliberately NOT here

- Owner unit/component suites — they run in their own CI jobs
  (`backend-tests.yml`, `python-services-tests.yml`, `frontend-tests.yml`).
- Phase 8 assembled-system integration smoke — Claude Code owns `integration/`.
- Any check requiring credentials, external services, or production data.

## Evidence policy

Every run should record: git revision, Python version, OS, command, duration,
pass/fail/skip counts. CI uploads JUnit XML as an artifact. See
`docs/developer/testing-strategy.md` §7.
