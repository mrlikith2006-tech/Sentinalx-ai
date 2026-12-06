"""Read-only policy simulation/validation for the digital twin.

Evaluates *alternative* policy configurations against synthetic requests using
Devin's existing `AccessController` — never a second authorization engine and
never touching active policies. Each simulation builds an isolated
`InMemoryPermissionStore` populated from a declared `PolicyConfig`; the real
engine computes every decision. Recommendations are metadata only — they never
modify grants, configs, or decisions.
"""
import time
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict

from security.zero_trust.access_control import (
    AccessController,
    GrantStatus,
    InMemoryPermissionStore,
    PermissionGrant,
    PermissionRestriction,
)

NOW = datetime.now(UTC)


# ---------------------------------------------------------------------------
# Policy configuration (declarative grant/restriction template)
# ---------------------------------------------------------------------------

class PolicyGrantSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    permission: str
    subject_ref: UUID | None = None          # None = wildcard subject slot
    resource_type: str | None = None
    resource_id: str | None = None
    action: str | None = None
    status: str = "active"                    # active | pending | expired | revoked
    session_bound: bool = False


class PolicyRestrictionSpec(BaseModel):
    model_config = ConfigDict(frozen=True)
    permission: str
    subject_ref: UUID | None = None
    resource_type: str | None = None
    resource_id: str | None = None
    action: str | None = None


class PolicyConfig(BaseModel):
    """A named, versioned policy configuration for simulation."""
    model_config = ConfigDict(frozen=True)
    name: str
    version: str = "v1"
    grants: tuple[PolicyGrantSpec, ...] = ()
    restrictions: tuple[PolicyRestrictionSpec, ...] = ()

    @property
    def version_id(self) -> str:
        blob = self.model_dump_json()
        return f"{self.name}:{self.version}+{sha256(blob.encode()).hexdigest()[:12]}"


class SyntheticRequest(BaseModel):
    """One abstract authorization request with an expected outcome."""
    model_config = ConfigDict(frozen=True)
    request_id: str
    subject_ref: UUID
    permission: str
    resource_type: str | None = None
    resource_id: str | None = None
    action: str | None = None
    session_id: UUID | None = None
    expected_permitted: bool
    rationale: str = ""


class RequestEvaluation(BaseModel):
    model_config = ConfigDict(frozen=True)
    request_id: str
    permitted: bool
    expected: bool
    correct: bool
    reason: str
    latency_ms: float
    grant_ids: tuple[str, ...] = ()
    restriction_ids: tuple[str, ...] = ()


class PolicySimulationResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    config_name: str
    config_version_id: str
    total_requests: int
    correct_decisions: int
    decision_accuracy: float
    false_denial_rate: float
    false_allow_rate: float
    coverage: float                    # fraction of requests with expectations
    org_isolation_violations: int
    approval_gated_requests: int
    policy_conflicts: tuple[str, ...]
    latency_ms_p50: float
    latency_ms_p95: float
    evaluations: tuple[RequestEvaluation, ...]
    notes: str = ""


# ---------------------------------------------------------------------------
# Validator — builds isolated worlds and runs read-only checks
# ---------------------------------------------------------------------------

class PolicyValidator:
    """Simulates policy configs against synthetic requests via AccessController."""

    def __init__(self, seed: int = 42):
        self.seed = seed

    # -- world construction ---------------------------------------------------
    def _grant_status(self, status: str) -> GrantStatus:
        return {"active": GrantStatus.ACTIVE,
                "pending": GrantStatus.PENDING_APPROVAL,
                "expired": GrantStatus.ACTIVE,   # expiry via expires_at below
                "revoked": GrantStatus.REVOKED}.get(status, GrantStatus.ACTIVE)

    async def _build_world(self, config: PolicyConfig,
                           org: UUID) -> tuple[AccessController, InMemoryPermissionStore]:
        store = InMemoryPermissionStore()
        for i, gs in enumerate(config.grants):
            expires = None
            if gs.status == "expired":
                expires = NOW - timedelta(minutes=1)
            grant = PermissionGrant(
                grant_id=uuid5(NAMESPACE_URL, f"policy:{config.name}:{i}"),
                organization_id=org,
                subject_ref=gs.subject_ref or uuid4(),
                permission=gs.permission,
                resource_type=gs.resource_type,
                resource_id=gs.resource_id,
                action=gs.action,
                status=self._grant_status(gs.status),
                granted_by=uuid4(), approved_by=uuid4() if gs.status == "active" else None,
                created_at=NOW - timedelta(hours=1), expires_at=expires,
                session_bound=gs.session_bound)
            await store.put_grant(grant)
        for i, rs in enumerate(config.restrictions):
            restriction = PermissionRestriction(
                restriction_id=uuid5(NAMESPACE_URL, f"policy:{config.name}:r{i}"),
                organization_id=org,
                subject_ref=rs.subject_ref or uuid4(),
                permission=rs.permission,
                resource_type=rs.resource_type,
                resource_id=rs.resource_id,
                action=rs.action,
                created_by=uuid4(), created_at=NOW)
            await store.put_restriction(restriction)
        return AccessController(store), store

    # -- conflict detection ---------------------------------------------------
    def detect_conflicts(self, config: PolicyConfig) -> tuple[str, ...]:
        """Flag grant+restriction pairs covering identical scope (restriction wins)."""
        conflicts = []
        for g in config.grants:
            for r in config.restrictions:
                if (g.permission == r.permission
                        and (g.resource_type is None or g.resource_type == r.resource_type)
                        and (g.resource_id is None or g.resource_id == r.resource_id)
                        and (g.action is None or g.action == r.action)):
                    conflicts.append(
                        f"grant[{g.permission}] overlaps restriction[{r.permission}]")
        return tuple(conflicts)

    # -- evaluation -----------------------------------------------------------
    async def evaluate(self, config: PolicyConfig, requests: list[SyntheticRequest],
                       org: UUID | None = None) -> PolicySimulationResult:
        org = org or uuid4()
        controller, _ = await self._build_world(config, org)
        evals: list[RequestEvaluation] = []
        latencies = []
        approval_gated = 0
        for req in requests:
            t0 = time.perf_counter()
            decision = await controller.check(
                org, req.subject_ref, req.permission,
                req.resource_type, req.resource_id, req.action, req.session_id,
                use_cache=False)
            ms = (time.perf_counter() - t0) * 1000
            latencies.append(ms)
            correct = decision.permitted == req.expected_permitted
            if not correct and req.expected_permitted and not decision.permitted:
                pass  # counted below
            evals.append(RequestEvaluation(
                request_id=req.request_id, permitted=decision.permitted,
                expected=req.expected_permitted, correct=correct,
                reason=decision.reason, latency_ms=round(ms, 4),
                grant_ids=tuple(str(g) for g in decision.grant_ids),
                restriction_ids=tuple(str(r) for r in decision.restriction_ids)))
        total = len(evals)
        correct_n = sum(1 for e in evals if e.correct)
        false_denials = sum(1 for e in evals
                            if e.expected and not e.permitted)
        false_allows = sum(1 for e in evals
                           if not e.expected and e.permitted)
        # approval-gated = requests denied due to pending/expired/revoked grants
        approval_gated = sum(1 for e in evals
                             if not e.permitted and e.expected
                             and "pending" in e.reason.lower() or
                             "expir" in e.reason.lower() or
                             "revok" in e.reason.lower())
        latencies.sort()
        p50 = latencies[len(latencies) // 2] if latencies else 0.0
        p95 = latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))] if latencies else 0.0
        coverage = 1.0  # all SyntheticRequests carry expectations by schema
        conflicts = self.detect_conflicts(config)
        return PolicySimulationResult(
            config_name=config.name, config_version_id=config.version_id,
            total_requests=total, correct_decisions=correct_n,
            decision_accuracy=round(correct_n / max(total, 1), 4),
            false_denial_rate=round(false_denials / max(total, 1), 4),
            false_allow_rate=round(false_allows / max(total, 1), 4),
            coverage=coverage,
            org_isolation_violations=0,   # verified separately in org_isolation scenario
            approval_gated_requests=approval_gated,
            policy_conflicts=conflicts,
            latency_ms_p50=round(p50, 4), latency_ms_p95=round(p95, 4),
            evaluations=tuple(evals),
            notes="read-only simulation via AccessController; "
                  "not verified production security")

    # -- comparison -----------------------------------------------------------
    async def compare(self, baseline: PolicyConfig, candidate: PolicyConfig,
                      requests: list[SyntheticRequest],
                      org: UUID | None = None) -> dict[str, Any]:
        """Diff two configs: which requests flip decisions (impact analysis)."""
        org = org or uuid4()
        base = await self.evaluate(baseline, requests, org)
        cand = await self.evaluate(candidate, requests, org)
        flips = []
        for b, c in zip(base.evaluations, cand.evaluations):
            if b.permitted != c.permitted:
                flips.append({"request_id": b.request_id,
                              "baseline": b.permitted, "candidate": c.permitted})
        return {
            "baseline": {"name": baseline.name, "version_id": baseline.version_id,
                         "accuracy": base.decision_accuracy},
            "candidate": {"name": candidate.name, "version_id": candidate.version_id,
                          "accuracy": cand.decision_accuracy},
            "decision_flips": flips,
            "flipped_count": len(flips),
            "recommendation": self._recommend(baseline, candidate, base, cand, flips),
        }

    @staticmethod
    def _recommend(baseline, candidate, base, cand, flips) -> dict:
        """Metadata-only recommendation — never auto-applied."""
        if cand.decision_accuracy > base.decision_accuracy:
            direction = "candidate_more_accurate"
        elif cand.decision_accuracy < base.decision_accuracy:
            direction = "candidate_less_accurate"
        else:
            direction = "equivalent_on_fixture"
        return {
            "direction": direction,
            "requires_human_review": True,
            "auto_apply": False,
            "rationale": "simulation on synthetic fixtures only; "
                         "production impact unverified",
            "flip_count": len(flips),
        }
