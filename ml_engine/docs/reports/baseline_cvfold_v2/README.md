# Baseline run `baseline-cvfold-v2b-20261206`

Selected model: `svm-tfidf`.

Files:

- `run.json` — configuration, environment, selection and summaries.
- `selection.json` / `selection.lock` — frozen validation selection before test.
- `leaderboard.md` — validation ranking.
- `test_report.md` — held-out test metrics.
- `experiment_report.md` — full measured report and limitations.
- `models/<model>/` — hash-verified skops artifacts.
- `metrics/<model>.validation.json` and `.test.json` — full metrics.
- `predictions/<model>.*.jsonl` — per-record predictions.

Test metrics are descriptive and did not affect selection.
