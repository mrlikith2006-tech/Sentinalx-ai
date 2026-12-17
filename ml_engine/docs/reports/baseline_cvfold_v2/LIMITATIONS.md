# Limitations and interpretation

- This is a reproducible baseline on 72 project-authored synthetic records,
  with 48 training, 12 validation and 12 held-out test records across six
  classes. It is not evidence of production security effectiveness.
- One held-out test example changes accuracy by about 8.3 percentage points.
  Macro metrics, class-specific error rates, ROC-AUC, PR-AUC and calibration
  estimates are consequently unstable at this sample size.
- The data is small and template-based. It does not represent real traffic,
  deployment drift, adversarial adaptation or the prevalence of real incidents.
- Cross-validation preprocessing is fold-local in this run: each fold learns
  its own TF-IDF vocabulary/IDF values and numeric scaler from fold training
  records only. `cv/*.json` records fit fingerprints and disjoint fold IDs.
  Earlier baseline-v1 CV scores used preprocessing fitted once on the complete
  training split and should not be compared as leakage-free CV estimates.
- The frozen held-out test split was not used for hyperparameter tuning,
  calibration or model selection. `selection.lock` binds the validation-only
  selection created before test prediction.
- The selected `svm-tfidf` achieved test Macro-F1 0.3730, accuracy 0.4167,
  macro FPR 0.1167, macro FNR 0.5833, PR-AUC 0.5583, ROC-AUC 0.7917 and ECE
  0.3206 on only 12 synthetic records. This does not justify deployment.
- Calibration uses the 12-record validation set, too small to establish
  reliable probability estimates. The ECE is descriptive and sensitive to
  binning and sample composition.
- Memory numbers are process-level measurements from this environment and
  should be treated as approximate, not comparable deployment sizing.
- `gpu_standard` is the run profile name only. These scikit-learn estimators
  trained and inferred on CPU; no GPU acceleration is claimed.
- The environment used Python 3.11.9 while repository guidance targets Python
  3.12. Re-run in the target environment before treating the run as a release
  reference.
- Local experiment tracking was used because MLflow was unavailable. Tracking
  backend fallback is recorded in `training_run.json`.
- Artifacts serialize with skops and require trusted-type inspection on load.
  The experiment is not connected to authorization, enforcement or runtime
  policy.
- The working tree was dirty at run time. The run records the source commit and
  dirty flag, and this versioned evidence bundle preserves the exact resolved
  run configuration and results but does not claim a clean-commit build.
