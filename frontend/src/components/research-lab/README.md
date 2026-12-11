# Research Laboratory frontend

The pages consume an aggregate-only projection of committed DeepSeek, Qwen,
and Cline research files. To refresh it from the repository root, run
`python frontend/scripts/project-research-lab.py`. This projects records
without training models or rerunning evaluations. The detail page exports
the displayed record and source paths as JSON.

- DeepSeek provides trial states, reported statistics and configuration.
  Frozen artifact evaluations stay labeled separately. Baseline hardware
  comes from the recorded training run, with the actual device separate
  from the requested device. Machine identifiers and local artifact
  directories are excluded.
- Qwen provides hypothesis register status, descriptive synthetic pilots,
  and a reported Wilson interval for citation recall. Confirmatory data
  dependencies remain visible separately from completed pilot evidence.
- Cline provides recorded component and mock experiment outcomes. Its
  `-1` missing-value sentinel is exposed as unavailable.
- The protected Gateway experiment list provides organization-scoped opaque
  references. Its contract supplies no run status or mapping to repository
  artifacts. The catalog does not infer running or failed status from a
  missing artifact.

Tables preserve recorded differences, interval bounds, effect sizes, p-values
and correction fields. The dashboard does not rerun tests, recompute claims
of significance, or interpret null results as equivalence. On a chart, select
one metric and consult the reported split, method, unit and limitations
before comparing systems. Missing results and unavailable effects remain
explicit. The manuscript status is the recorded draft status, not publication
verification.
