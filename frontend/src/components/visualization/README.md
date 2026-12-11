# Performance benchmark visualization

The reusable archive and detail views appear on Research Laboratory and
Digital Twin. Run `python frontend/scripts/project-benchmark-archive.py`
to refresh the aggregate archive from Cline's committed Phase 5 evidence
and DeepSeek's thread-limit study. This command reads existing results
without executing benchmarks.

Comparison stays within a single record and uses recorded condition
and workload labels. Recovery ticks are distinct from wall-clock time.
The local permission-check, workload-generation and thread-limit
measurements use synthetic workloads. They do not estimate service
capacity in production. Confidence intervals are shown only where the
committed artifact publishes them. There are no fabricated distributions
or intervals. Percentiles depict reported summary statistics.

The Twin uses its existing verified proxy opt-in and an authenticated
session to call Cline's fixed benchmark submit and job status routes.
Submission uses an approved type and profile with an integer seed and no
arbitrary workload parameters. Status polling is bounded and write
requests are never retried automatically. The existing Twin integration
blockers still apply. The contract exposes per-job status without a job
list, so the inventory is the committed archive. The live job is scoped
to its initiating browser session and organization.

GPU availability is separate from utilization. P99 requires sufficient
samples on Cline's direct service response. Nulls and the -1 sentinel
are unavailable. CPU and allocation telemetry depend on the producer;
peak Python allocation in MB does not measure memory utilization.
Storage utilization, model loading time, startup time, per-event
processing latency, and simulation execution time remain unavailable
unless a producer publishes those measures. Benchmark wall time is
identified separately. JSON export includes only the selected normalized
record, its provenance, configuration, and measured fields.
