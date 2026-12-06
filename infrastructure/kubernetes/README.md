# Kubernetes Reference Architecture — SentinelAI X (OPTIONAL)

## Feasibility assessment

- **Justification**: SentinelAI X is a multi-service research platform; K8s
  manifests are provided as a *reference* for teams that outgrow Compose.
  For local research, **Docker Compose remains the primary deployment** —
  lighter, already working, no cluster dependency.
- **Hardware**: no kubectl/minikube/kind installed; no cluster available.
  Manifests are **statically validated only** — runtime deployment unverified.
- **Decision**: K8s is OPTIONAL, not a mandatory dependency. Compose covers
  dev/test/prod-reference needs today.

## Contents

- `deployments/app-deployments.yaml` — namespace, restricted SA
  (`automountServiceAccountToken: false`), digital-twin + backend Deployments
  with requests/limits, startup/readiness/liveness probes, rolling updates,
  read-only root FS, dropped caps, non-root UIDs.
- `deployments/data-statefulsets.yaml` — postgres/redis/qdrant StatefulSets
  + PVCs (5/1/10 Gi), secretKeyRef env, probes, non-root.
- `services/services.yaml` — ClusterIP only; no NodePort/LoadBalancer.
- `configmaps/configmaps.yaml` — non-secret env only; `sentinel-secrets`
  documented as out-of-band (never in VCS).
- `network_policies/network-policies.yaml` — default-deny all, DNS allow,
  per-app egress/ingress allowlists, data tier locked to backend+twin.
- `ingress/ingress.yaml` — optional nginx ingress, host placeholder,
  TLS commented pending approval.

## Least-privilege posture

- No cluster-admin, no privileged containers, no host namespaces.
- `runAsNonRoot`, `seccompProfile: RuntimeDefault`,
  `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`,
  `readOnlyRootFilesystem: true` (except postgres data dir), `/tmp` emptyDir.
- Secrets via `secretKeyRef` only; no plaintext in manifests.
- NetworkPolicy default-deny; egress restricted to declared upstreams.

## Scaling & updates

- backend `replicas: 2`, twin `replicas: 1` (stateful sim engine — scale
  carefully; shared in-memory state is NOT horizontally scalable today).
- RollingUpdate `maxSurge:1 maxUnavailable:0` on all Deployments.

## Rollback

```
kubectl rollout undo deployment/<name> -n sentinel
kubectl rollout status deployment/<name> -n sentinel
```

Rollback is safe because Deployments are stateless; data tier uses
StatefulSets — restore from PVC/snapshot, do NOT delete PVCs on rollback.

## Monitoring interfaces

- prometheus/grafana/mlflow manifests deferred to `monitoring` compose
  profile; K8s ServiceMonitor/PrometheusRule CRDs added at integration if a
  monitoring stack is deployed.
- Probes feed kubelet metrics; app `/metrics` endpoints are internal-only.

## Unverified / pending

- `kubectl apply --dry-run=client` and cluster apply NOT run (no cluster).
- Owner Dockerfiles for security/ml_engine/knowledge_security/frontend are
  stubs — their Deployments/Services are intentionally omitted.
- Secret `sentinel-secrets` must be created out-of-band before apply.
- Ingress requires an ingress controller + real DNS/TLS decision.
