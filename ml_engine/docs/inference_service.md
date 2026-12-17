# Inference service and approved-model registry

Status: implemented foundation, validated only with synthetic data. This
document describes the `ml_engine/inference/` package. It does not claim a
production deployment, a production model or real-world performance.

The service loads only approved, hash-verified artifacts and returns typed,
advisory predictions. Every result carries:

- `advisory_only = true`
- `authorization_evaluated = false`
- `authorization_effect = "none"`
- `decision_authority = "external_security_gateway"`

No method in this package grants, denies or changes a permission. The
independent security gateway remains the only decision authority.

## Components

| Module | Responsibility |
|---|---|
| `model_registry.py` | Reviewable JSON registry, approval evidence, lifecycle transitions, artifact verification and trusted-root path resolution. |
| `inference_service.py` | Typed task contracts, verified loading, bounded execution, uncertainty, fallback, health, metrics, events, FastAPI routes and the Claude Code port. |
| `ml_engine/models/baseline/serialization.py` | Existing skops verification and loading used by the baseline adapter. |
| `ml_engine/models/transformer/artifacts.py` | Existing safetensors verification and loading used by the transformer adapter. |
| `ml_engine/graph_intelligence/gnn_model.py` | Existing restricted graph artifact verification and loading. |

## Trusted artifact model

The registry accepts these formats:

| Format | Safe serialization | Verification |
|---|---|---|
| `linear-text-json` | Yes | Canonical parameter hash plus embedded hash check. |
| `json` | Yes | File hash; the embedded `artifact_hash`, when present, must be well formed. |
| `skops+json` | Yes | Existing skops manifest, file-tree hash and safe-format policy. |
| `safetensors+json` | Yes | Existing transformer manifest and tensor-file verification. |
| `component` | Yes | Deterministic in-process identity hash; no on-disk artifact. |
| `torch-state-dict` | Restricted | Existing graph verifier with `weights_only` deserialization. Disabled unless `allow_restricted_formats=True`. |

Pickle and joblib are not supported formats. The service never downloads a
model, resolves a remote reference or executes unverified remote code.

Artifact paths must resolve inside the configured `artifact_root` or an explicit
trusted root. Paths containing `..` and paths that escape a trusted root are
rejected with `ArtifactPathError`.

### Linear text artifact

`LinearTextArtifact` is a dependency-free classifier with a vocabulary, one
weight row per label, a bias vector, a calibration temperature and optional risk
scores. Its hash covers canonical parameters and excludes the `artifact_hash`
field, so `compute_hash()` and the embedded hash can be compared without a
circular dependency. `save_linear_text_artifact()` writes the hashed artifact
atomically.

### Component identity

An in-process component has no artifact file. Its identity is
`component_artifact_hash(model_id, model_version, task, adapter_id)`. An
approval must cover exactly that hash. Registering a component never downloads
or imports remote code; the caller supplies an approved callable.

## Registry lifecycle

The registry document is JSON and records a monotonically increasing revision,
entries and append-only lifecycle events. Writes use a temporary file followed
by an atomic replace, and concurrent modification is detected before a write.

Lifecycle states:

```text
registered -> validated -> approved -> active -> deprecated -> retired
                         \-> rejected
active -> rolled_back -> active
```

Only `approved` and `active` entries are loadable, and an entry must also have
unexpired approval evidence whose `artifact_hash` matches the artifact.

```python
from ml_engine.inference.model_registry import (
    ModelApproval,
    ModelRegistry,
)

registry = ModelRegistry(
    "ml_engine/experiments/inference/registry.json",
    "ml_engine/experiments/inference/artifacts",
)
entry = registry.resolve(
    "synthetic-input-classifier",
    require_approved=True,
)
```

Registration is optimistic: the registry verifies the artifact once to learn its
hash, substitutes that hash, and verifies again before committing the entry. A
new artifact for an existing version is refused unless replacement is explicit
and the dataset and training-configuration provenance are unchanged.

## Inference contracts

The service exposes one request and one result alias per task:

| Task | Request | Item type |
|---|---|---|
| Input classification | `InputClassificationRequest` | `ClassificationItem` |
| Hybrid security assessment | `HybridSecurityAssessmentRequest` | `HybridSignalAssessmentItem` |
| Behavioral anomaly | `BehavioralAnomalyAssessmentRequest` | `BehaviorAnomalyItem` |
| Graph risk | `GraphRiskAssessmentRequest` | `GraphNodeRiskItem` |
| Drift assessment | `DriftAssessmentRequest` | `DriftFeatureItem` |
| Explainable AI | `ExplainableAIRequest` | `ExplanationEvidenceItem` |
| Collaborative assessment | `CollaborativeSecurityAssessmentRequest` | `CollaborativeAgentItem` |

Shared request fields include `request_id`, `organization_id`,
`correlation_id`, `model_id`, `model_version`, `device`, `timeout_seconds`,
`allow_fallback`, `allow_mock` and bounded `metadata`. Requests reject unknown
fields and oversized payloads.

`InferenceResult` is generic over its item type. It includes model identity,
artifact hash, adapter, device, status, origin, confidence, uncertainty,
fallback report, latency, stable reason codes and a content hash. Task-specific
aliases such as `InputClassificationResult` are
`InferenceResult[ClassificationItem]`.

Graph inference is synthetic-only: `GraphRiskAssessmentRequest` refuses
`synthetic=False`.

## Genuine predictions, mocks and unavailable states

`PredictionOrigin` makes provenance explicit:

| Origin | Status | Meaning |
|---|---|---|
| `model` | `ok` or `degraded` | A verified model produced the output. `degraded` means a fallback version served the request. |
| `mock` | `degraded` | A deterministic placeholder, only when both the service and the request opt in. `mock=true` and a warning are always present. |
| `unavailable` | `unavailable` or `failed` | No approved model produced a prediction. This is **not** a negative classification and must not be treated as evidence of benign behaviour. |

Mock inference is disabled by default. Enabling it never changes an unavailable
state into a genuine prediction; the result remains `degraded`, has
`coverage=0.0` uncertainty and carries the reasons `mock_response` and
`not_a_model_prediction`.

## Uncertainty and confidence

`UncertaintyReport` combines normalized entropy and probability margin into a
unit-scale uncertainty score. `confidence` is exactly `1 - score`. The tier is
`low` up to `0.33`, `moderate` up to `0.66` and `high` above that.

The report also records the method, coverage, components and human-readable
interpretation. An unavailable result has `score=1.0`, `confidence=0.0` and
`coverage=0.0`.

## Safety limits and failure behavior

The service applies:

- a per-service batch-size and input-byte limit;
- per-model `max_batch_size`, `max_input_bytes`, `max_sequence_length`,
  `max_graph_nodes`, `max_graph_edges`, timeout and estimated-memory limits;
- a bounded `ThreadPoolExecutor` with per-call deadlines;
- a maximum number of simultaneously loaded models and an optional memory
  budget;
- a maximum result-item count;
- one fallback attempt per request, never a retry loop.

Ordinary inference failures do not raise to the caller. They return an explicit
unavailable result with a stable code:

| Code | Meaning |
|---|---|
| `model_not_found` | No approved or active version matches the request. |
| `model_not_approved` | A version exists but is not loadable. |
| `artifact_integrity` | The artifact is missing, corrupt or outside the trusted roots. |
| `adapter_unavailable` | No approved adapter can load or score the artifact. |
| `timeout` | The bounded inference deadline was exceeded. |
| `resource_limit` | A batch, input, memory or loaded-model limit was exceeded. |
| `invalid_request` | The request violates a contract or service limit. |
| `inference_failed` | An unexpected inference failure was converted to a result. |

## Fallback

When `allow_fallback` is true and another approved version exists, the service
tries the newest loadable fallback once. A successful fallback returns
`status=degraded`, `origin=model`, the fallback model version and a
`FallbackReport` with `used=true`. If both attempts fail, the result is
unavailable and the report records the primary failure reason without claiming
the fallback succeeded.

## Health, readiness, metrics and events

- `health()` reports service state, registry revision, registered/loadable/loaded
  counts, device availability and event-sink errors. It is `degraded` when no
  approved model is available and `unhealthy` when the default device is not.
- `readiness()` reports whether the service can serve an approved model now.
- `metrics()` reports process-local counters and bounded p50/p95/max latency by
  task and model.
- `InferenceEvent` notifications cover model load/unload, completed, unavailable,
  fallback and failed outcomes. A failing external sink increments a bounded
  error counter and never fails inference.

Metrics and events are process-local. A durable observability pipeline is a
separate integration concern.

## FastAPI surface

`create_app(service, admin_token=...)` builds the HTTP application and OpenAPI
document:

| Method and path | Purpose |
|---|---|
| `GET /` | Service identity and advisory boundary. |
| `GET /healthz` | Health report; `503` when unhealthy. |
| `GET /readyz` | Readiness report; `503` when not ready. |
| `GET /v1/models` | Approved-model catalog. |
| `GET /v1/models/{model_id}` | One model card. |
| `POST /v1/inference` | Discriminated generic request. |
| `POST /v1/inference/batch` | Bounded heterogeneous batch. |
| `POST /v1/inference/input-classification` | Typed input classification. |
| `POST /v1/inference/hybrid-assessment` | Typed hybrid assessment. |
| `POST /v1/inference/behavioral-anomaly` | Typed behavioral anomaly. |
| `POST /v1/inference/graph-risk` | Typed synthetic graph risk. |
| `POST /v1/inference/drift-assessment` | Typed drift assessment. |
| `POST /v1/inference/explainable-ai` | Typed explanation composition. |
| `POST /v1/inference/collaborative-assessment` | Typed collaborative assessment. |
| `GET /v1/metrics` | Process-local metrics. |
| `POST /v1/admin/models/{id}/{version}/promote` | Token-protected promotion. |
| `POST /v1/admin/models/{id}/{version}/rollback` | Token-protected rollback. |
| `POST /v1/admin/models/{id}/{version}/deprecate` | Token-protected deprecation. |
| `POST /v1/admin/models/{id}/{version}/reject` | Token-protected rejection. |

Admin routes exist only when `admin_token` is configured. The token is compared
with `hmac.compare_digest`, is never written to a result or event, and is not an
authorization decision for the rest of the platform. Promotion and rollback also
require explicit `approval_id` and `approved_by` evidence.

## Claude Code integration port

`ClaudeCodeInferencePort` is a runtime-checkable protocol with health,
readiness, catalog, one method per task, generic and batch inference, async
variants and metrics. `InferenceService` satisfies it. The port intentionally
exposes no authorization, approval or policy method. Claude Code and other
orchestrators should treat every result as advisory input to the independent
gateway.

## Example

```python
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ml_engine.inference.inference_service import (
    InferenceService,
    InputClassificationRequest,
)
from ml_engine.inference.model_registry import (
    LinearTextArtifact,
    ModelApproval,
    ModelRegistry,
    save_linear_text_artifact,
)

root = Path("ml_engine/experiments/inference")
artifact = LinearTextArtifact(
    model_id="synthetic-input-classifier",
    model_version="1.0.0",
    labels=("benign", "malicious"),
    vocabulary={"safe": 0, "hello": 1, "attack": 2, "malware": 3},
    weights=((0.4, 0.2, -1.0, -0.8), (-0.4, -0.2, 2.0, 1.6)),
    bias=(0.1, -0.1),
    risk_scores={"benign": 0.05, "malicious": 0.95},
    description="Synthetic linear text classifier.",
)
saved = save_linear_text_artifact(root / "artifacts" / "linear.json", artifact)

registry = ModelRegistry(root / "registry.json", root / "artifacts")
service = InferenceService(registry, allow_mock=False)
service.register_linear_text(
    artifact_path="linear.json",
    model_id=artifact.model_id,
    model_version=artifact.model_version,
    approval=ModelApproval(
        approval_id="approval-synthetic",
        approved_by="synthetic-reviewer",
        approved_at=datetime.now(UTC),
        artifact_hash=saved.artifact_hash,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    ),
)

result = service.input_classification(
    InputClassificationRequest(
        model_id=artifact.model_id,
        texts=("hello safe", "attack malware"),
    )
)
assert result.origin.value == "model"
assert result.authorization_effect == "none"
```

Serve the same service over HTTP:

```python
from ml_engine.inference.inference_service import create_app

app = create_app(service, admin_token="deployment-secret")
```

## Testing

```powershell
$env:PYTHONPATH="D:\SentinelAI-X"
python -m pytest ml_engine/tests/test_inference_service.py -q
python -m ruff check ml_engine/inference ml_engine/tests/test_inference_service.py
```

The tests cover artifact hashing and tamper detection, trusted-root enforcement,
restricted-format policy, approval binding, lifecycle promotion/rollback/
deprecation/rejection, genuine and unavailable inference, mock opt-in, batch and
model limits, fallback, timeouts, device rejection, health/readiness, metrics,
events, every task contract, component identity, the Claude Code port and the
FastAPI routes including admin token gating and OpenAPI generation.

## Limitations and next steps

- All validation is synthetic. No approved public security dataset is
  available, so no real-world performance is claimed.
- The registry is a single-host JSON document, not a durable database service.
  Multi-writer coordination and audit export remain integration work.
- Metrics and events are process-local and bounded; they are not a substitute
  for the platform observability pipeline.
- Scikit-learn and sentencepiece native modules are blocked by Windows
  Application Control in the current environment, so live skops and transformer
  paths cannot be exercised here. The adapters remain implemented and report
  `adapter_unavailable` when their runtime is missing.
- The restricted graph state-dict path remains disabled by default and requires
  an explicit operator setting.
- No production promotion, authorization or deployment is performed by this
  package.


## Phase 3 final review disposition

Final review: implemented routes include GET /healthz, /readyz, /v1/models and /v1/models/{model_id}; POST /v1/inference and /v1/inference/batch plus task-specific routes. Typed source response models are authoritative. No frozen backend contract was changed. Runtime integration and external identity/approval wiring remain Claude Code handoff dependencies; API acceptance is not complete.
