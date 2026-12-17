# Reproducible training pipeline

This document describes the configuration-driven training and experiment
tracking layer in `ml_engine/training/`. It composes the existing baseline
experiment instead of duplicating its feature fitting, calibration, artifact
serialization or registry logic. It is development and research tooling, not a
production runbook, and it does not authorize model promotion.

The pipeline remains synthetic-data-only unless a separately approved dataset is
supplied by the caller. Results from the bundled 72-record corpus are smoke-test
and method evidence, not evidence of real-world detection quality.

## Scope and composition

| Concern | Implementation |
|---|---|
| Profile and budget selection | `training/profiles.py` |
| Orchestration and run metadata | `training/pipeline.py` |
| Training, validation selection, calibration, artifacts | `models/baseline/experiment.py` |
| Experiment tracking | `training/tracking.py` (optional MLflow, local JSON fallback) |
| Hyperparameter search | `training/optimization.py` (grid, optional Optuna, local fallback) |
| Early stopping | `training/optimization.py` (`PatienceEarlyStopping`) |
| Checkpoint and resume | `training/checkpointing.py` |
| Resource monitoring | `training/monitoring.py` |
| Artifact/run evaluation | `training/evaluate.py` |
| Dataset version capture | `training/preprocessing.py` (`dataset_version_info`) |

The pipeline calls `run_baseline_experiment` with optional hooks:

- `tuner` replaces the default grid search with the configured tuning strategy.
- `should_stop` requests patience-based early stopping between models.
- `on_model_complete` / `on_model_failure` write checkpoints, tracking records
  and artifact references.
- `resume_results` reuses artifacts reconstructed from a verified checkpoint.
- `run_dir` pins a resumed or explicitly named run directory.

All hooks are optional, so existing baseline callers keep their behaviour.

## Profiles

Three profiles are pre-registered. They set the model subset, cross-validation
budget, tuning strategy, early stopping, test policy and registry policy.

| Profile | Models | CV folds | Tuning | Early stopping | Test evaluation | Registry | Tracking |
|---|---|---:|---|---|---|---|---|
| `cpu_dev` | `rule-keyword-tfidf`, `logreg-tfidf`, `nb-tfidf` | 2 | grid | patience 2 | no | no | local |
| `gpu_standard` | full configured matrix | 4 | grid | disabled | yes | yes | auto |
| `research_extended` | full configured matrix | 5 | auto (Optuna when available) | patience 4 | yes | no | auto |

`gpu_standard` requests a CUDA device, but the bundled estimators are
scikit-learn CPU models. Run metadata records `requested_device` separately from
`device_used: cpu`; no GPU training is claimed. Set `require_gpu` only when a
CUDA-capable estimator backend is actually wired in.

Custom profiles can be supplied as JSON:

```json
{
  "profiles": {
    "my_profile": {
      "name": "my_profile",
      "description": "Local experiment",
      "cv_folds": 2,
      "model_ids": ["logreg-tfidf"],
      "evaluate_test": false,
      "register_models": false,
      "tracking": {"backend": "local"}
    }
  }
}
```

Use `--profile-file profiles.json --profile my_profile`. Profiles are validated;
for example, Optuna tuning requires `n_trials >= 1`, and `require_gpu` cannot be
combined with `device: cpu`.

## Reproducibility contract

Every run records:

- profile name, profile fingerprint and experiment configuration hash;
- dataset id, dataset version, content hash, manifest digest, split
  fingerprints and split counts;
- experiment, preprocessing, profile and tuning sampler seeds;
- software versions (Python, NumPy, SciPy, scikit-learn, skops, optional
  MLflow/Optuna), git commit and dirty state;
- host hardware, requested device, device actually used and thread/memory
  limits;
- per-model family, feature set, weighting, calibration, parameter grid, best
  hyperparameters, CV scores and artifact hash;
- wall time, peak RSS, CPU seconds and optional CUDA memory samples;
- known limitations and the incomplete-run reason, when applicable.

Dataset versions are content-addressed. The content hash covers normalized
records and split assignment; the manifest digest excludes wall-clock fields and
is stable across reruns.

## Test isolation

The evaluation boundary is unchanged and is verified before test metrics are
written:

1. Features are fit on the training split.
2. Hyperparameters are selected with group-aware cross-validation on the
   training split only.
3. Temperature calibration is fit on the validation split.
4. `selection.json` is written and hash-locked in `selection.lock` before any
   test prediction.
5. Test metrics are descriptive and never feed back into selection or tuning.

`evaluate.py --run-dir` verifies the selection lock before evaluating artifacts.
`hyperparameter_tuning.py` reports `test_split_accessed: false`.

## Run directory layout

```text
<output>/<run-id>/
  run.json                     # baseline start/final evidence
  dataset_reference.json
  selection.json
  selection.lock
  experiment_report.md
  models/<model-id>/           # hash-verified skops artifact
  metrics/                     # validation, calibration and test metrics
  predictions/
  cv/
  failures/
  latency/
  memory/
  checkpoints/checkpoint.json  # resumable state
  tracking/                    # local tracking or MLflow mirror
  training_run.json            # full pipeline metadata
  training_report.md           # human-readable report
  evaluation/                  # created by evaluate --run-dir
    evaluation_summary.json
    evaluation_report.md
    <model-id>/...
```

Checkpoints are written atomically after every model. Resuming validates the
profile hash, experiment id, configuration hash, dataset id, dataset version,
dataset content hash and seed before reusing an artifact. Missing, corrupt or
incompatible artifacts are retrained rather than trusted.

## Tracking and tuning fallbacks

MLflow and Optuna are optional dependencies and are not listed in the base
requirements.

- `--tracking local` writes deterministic JSON/JSONL records under
  `tracking/`: parameters, metrics, artifact hashes, tags and status.
- `--tracking auto` uses MLflow when importable and otherwise falls back to the
  local backend. The fallback reason is recorded in run metadata.
- `--tracking mlflow` fails closed when MLflow is not installed.
- `--tuning grid` preserves scikit-learn `GridSearchCV` behaviour.
- `--tuning optuna` uses Optuna when available; `auto` falls back to a
  deterministic, seed-shuffled evaluation of the configured grid.
- Early stopping is patience-based across tuning trials or model sweeps. It is
  not epoch-level neural-network early stopping.

Only the fallback backends have been exercised in this environment. No MLflow
server or Optuna study is required for a reproducible local run.

## Commands

```powershell
# Inspect profiles and validate a plan without training.
python -m ml_engine.training.train --list-profiles
python -m ml_engine.training.train --profile cpu_dev --dry-run

# Lightweight validation-only development run.
python -m ml_engine.training.train --profile cpu_dev `
  --models rule-keyword-tfidf,logreg-tfidf `
  --output ml_engine/experiments --tracking local

# Standard run with held-out test evaluation and no registry write.
python -m ml_engine.training.train --profile gpu_standard --no-register

# Resume the latest compatible incomplete run for the profile.
python -m ml_engine.training.train --profile cpu_dev --resume

# Resume a specific run.
python -m ml_engine.training.train --profile cpu_dev --resume --run-id <run-id>

# Evaluate every artifact in a completed run, or only the selected model.
python -m ml_engine.training.evaluate --run-dir ml_engine/experiments/<run-id>
python -m ml_engine.training.evaluate --run-dir ml_engine/experiments/<run-id> `
  --split test --selected-only

# Training-only tuning with group-aware CV.
python -m ml_engine.training.hyperparameter_tuning --profile cpu_dev `
  --model-id logreg-tfidf --tuning auto --n-trials 3

# Config-driven preprocessing with dataset-version output.
python -m ml_engine.training.preprocessing --source synthetic `
  --config configs/preprocessing.json --output ml_engine/datasets/bundle
```

`train.py` defaults to `gpu_standard`. `cpu_dev` intentionally produces a
validation-only run and therefore reports `incomplete: true`; this is expected
and prevents the run from being presented as a completed test evaluation.

## Incomplete-run semantics

A run is marked `incomplete` when any of the following holds:

- no model produced a result;
- one or more models failed;
- early stopping skipped remaining models;
- held-out test evaluation is missing;
- the selection lock could not be verified.

`training_run.json` records `incomplete_reason`, and `training_report.md`
prints a warning at the top. Incomplete runs are preserved as evidence but must
not be presented as completed evaluations.

## Verification status

The training-pipeline tests cover profile validation and round-tripping, local
tracking and MLflow fallback, checkpoint compatibility and corruption handling,
patience early stopping, deterministic grid tuning, pipeline metadata, resume
without retraining, run evaluation reports, CLI dry-run/profile listing and
config-driven preprocessing.

At the time of writing, the full ML suite excluding the unrelated multi-agent
tests passes (`319 passed`), Ruff reports no findings for the training modules,
and `compileall` succeeds. The full 15-model `gpu_standard` matrix has not been
executed; the two-model smoke runs exercised validation-only and held-out test
paths. MLflow and Optuna live integrations remain unexercised.

## Known limitations

- The bundled dataset is synthetic and small; template overlap can inflate text
  classifier scores.
- The current estimators are CPU scikit-learn baselines. CUDA availability is
  recorded but not used for training.
- MLflow and Optuna are optional and were not installed during verification;
  only the deterministic local backends were exercised.
- Early stopping operates over tuning trials or the model sweep, not epochs.
- Test metrics are descriptive only and do not establish production readiness.
- The local tracker appends `metrics.jsonl` and `artifacts.jsonl` on resume but
  rewrites `tracking/run.json` for the new session; `training_run.json` is the
  authoritative final record.


## Phase 3 final review disposition

Final review: local training automation is implemented; production scheduling and promotion are not established. Reproduce exact configurations and preserve train/validation/test isolation. See reproducibility.md and the Phase 3 completion report for blocked acceptance gates.
