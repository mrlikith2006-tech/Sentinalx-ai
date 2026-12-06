"""Synthetic agent activity and security event generation for the twin.

Produces abstract, harmless activity records and versioned events aligned with
`backend/contracts/security_events.py` (schema_version "1.0", producer "twin").
All payloads are labels/metadata only — no operational attack instructions,
exploit payloads, or realistic intrusion sequences.

Ground-truth labels are stored in a separate `ground_truth` field that model
inputs must never read (leakage prevention by schema separation).
"""
import json
import random
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field

Severity = Literal["info", "warning", "error"]

# Activity taxonomy — abstract labels only.
ACTIVITY_KINDS = (
    "session_start", "session_end", "session_expired",
    "resource_request", "tool_request", "document_retrieval",
    "approval_requested", "policy_evaluation", "permission_revoked",
    "service_availability", "behavioral_shift", "privacy_assessment",
    "integrity_assessment", "model_uncertainty", "resource_utilization",
)

# Normal vs unusual activity profiles (unusual uses abstract labels only).
NORMAL_WEIGHTS = {
    "session_start": 3, "session_end": 3, "resource_request": 6,
    "tool_request": 4, "document_retrieval": 4, "approval_requested": 1,
    "policy_evaluation": 3, "service_availability": 1,
    "privacy_assessment": 2, "integrity_assessment": 2,
    "model_uncertainty": 1, "resource_utilization": 3,
}
UNUSUAL_WEIGHTS = {
    "session_expired": 3, "permission_revoked": 3, "behavioral_shift": 3,
    "service_availability": 4, "model_uncertainty": 3,
    "resource_request": 2, "tool_request": 2, "document_retrieval": 1,
    "approval_requested": 2, "policy_evaluation": 2,
    "privacy_assessment": 1, "integrity_assessment": 1,
}

# Ground-truth label per activity (never a model feature).
GROUND_TRUTH = {
    "session_start": "benign", "session_end": "benign",
    "session_expired": "benign", "resource_request": "benign",
    "tool_request": "benign", "document_retrieval": "benign",
    "approval_requested": "review", "policy_evaluation": "benign",
    "permission_revoked": "policy_event", "service_availability": "infra",
    "behavioral_shift": "anomalous", "privacy_assessment": "benign",
    "integrity_assessment": "benign", "model_uncertainty": "uncertain",
    "resource_utilization": "benign",
}

SEVERITY: dict[str, Severity] = {
    "session_start": "info", "session_end": "info", "session_expired": "info",
    "resource_request": "info", "tool_request": "info",
    "document_retrieval": "info", "approval_requested": "warning",
    "policy_evaluation": "info", "permission_revoked": "warning",
    "service_availability": "warning", "behavioral_shift": "warning",
    "privacy_assessment": "info", "integrity_assessment": "info",
    "model_uncertainty": "warning", "resource_utilization": "info",
}


class TwinEvent(BaseModel):
    """Twin activity event — compatible envelope with backend Event contract."""
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    event_id: str
    correlation_id: str
    organization_id: str
    subject_ref: str                     # agent or resource UUID
    occurred_at: str                     # ISO-8601 UTC
    kind: str                            # e.g. "agent.activity"
    producer: Literal["twin"] = "twin"
    activity: str                        # ACTIVITY_KINDS member
    severity: Severity
    session_id: str
    payload: dict[str, Any] = Field(default_factory=dict)   # abstract labels only
    ground_truth: str                   # SEPARATE from payload/features


class EventGenConfig(BaseModel):
    model_config = ConfigDict(frozen=True)
    seed: int = 42
    version: str = "v1"
    start: str = "2026-01-01T00:00:00+00:00"
    duration_hours: int = Field(default=24, ge=1, le=24 * 365)
    base_rate_per_hour: float = Field(default=20.0, ge=0.1, le=10000)
    unusual_fraction: float = Field(default=0.05, ge=0.0, le=1.0)
    session_length_min: int = Field(default=30, ge=1, le=1440)
    missing_rate: float = Field(default=0.0, ge=0.0, le=0.5)
    delayed_rate: float = Field(default=0.0, ge=0.0, le=0.5)
    duplicate_rate: float = Field(default=0.0, ge=0.0, le=0.5)
    max_delay_minutes: int = Field(default=15, ge=1, le=1440)
    distribution_shift_at: float = Field(default=0.5, ge=0.0, le=1.0)  # fraction of timeline
    shift_multiplier: float = Field(default=3.0, ge=1.0, le=100.0)


@dataclass
class GeneratedEvents:
    events: list[TwinEvent]
    config: EventGenConfig
    provenance: dict[str, Any]
    ground_truth_counts: dict[str, int] = field(default_factory=dict)

    def validate(self) -> list[str]:
        errors = []
        seen = set()
        for e in self.events:
            if e.event_id in seen:
                errors.append(f"duplicate_event_id:{e.event_id}")
            seen.add(e.event_id)
            if e.activity not in ACTIVITY_KINDS:
                errors.append(f"bad_activity:{e.activity}")
            if e.ground_truth != GROUND_TRUTH.get(e.activity):
                errors.append(f"label_mismatch:{e.event_id}")
            # leakage check: ground_truth must not appear inside payload
            if "ground_truth" in e.payload or "label" in e.payload:
                errors.append(f"leakage_in_payload:{e.event_id}")
        return errors

    def statistics(self) -> dict[str, Any]:
        acts = Counter(e.activity for e in self.events)
        sess = Counter(e.session_id for e in self.events)
        sev = Counter(e.severity for e in self.events)
        return {
            "total_events": len(self.events),
            "sessions": len(sess),
            "by_activity": dict(acts),
            "by_severity": dict(sev),
            "avg_events_per_session": round(len(self.events) / max(len(sess), 1), 2),
            "time_span_hours": self.config.duration_hours,
            "ground_truth": self.ground_truth_counts or dict(Counter(
                e.ground_truth for e in self.events)),
        }

    def export(self, fmt: str, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "jsonl":
            with path.open("w", encoding="utf-8") as fh:
                fh.write(json.dumps({"_provenance": self.provenance}, default=str) + "\n")
                for e in sorted(self.events, key=lambda x: x.occurred_at):
                    fh.write(e.model_dump_json() + "\n")
        elif fmt == "json":
            path.write_text(json.dumps({
                "provenance": self.provenance,
                "events": [e.model_dump(mode="json")
                           for e in sorted(self.events, key=lambda x: x.occurred_at)]},
                indent=2, default=str) + "\n", encoding="utf-8")
        else:
            raise ValueError("unsupported_format")
        return path


class EventGenerator:
    """Deterministic temporal event generator with fault simulation."""

    def __init__(self, config: EventGenConfig | None = None):
        self.config = config or EventGenConfig()
        self._rng = random.Random(self.config.seed)

    def _id(self, *parts) -> str:
        return str(uuid5(NAMESPACE_URL, "sentinelai-x:twin:" + ":".join(map(str, parts))))

    def _weights(self, unusual: bool) -> dict:
        return UNUSUAL_WEIGHTS if unusual else NORMAL_WEIGHTS

    def _activity(self, unusual: bool) -> str:
        w = self._weights(unusual)
        total = sum(w.values())
        r = self._rng.uniform(0, total)
        acc = 0.0
        for k, v in w.items():
            acc += v
            if r <= acc:
                return k
        return "resource_request"

    def _payload(self, activity: str, org: str, session: str) -> dict:
        """Abstract labels only — never operational detail."""
        base = {"org_ref": org, "session_ref": session}
        if activity == "resource_request":
            base["resource_class"] = self._rng.choice(
                ["document-store", "vector-index", "policy-service", "audit-log"])
        elif activity == "tool_request":
            base["tool_class"] = self._rng.choice(
                ["read-only", "transform", "notify", "export"])
        elif activity == "document_retrieval":
            base["doc_class"] = self._rng.choice(
                ["policy", "runbook", "record", "report"])
        elif activity == "policy_evaluation":
            base["decision"] = self._rng.choice(["allow", "deny", "review"])
        elif activity == "service_availability":
            base["service_state"] = self._rng.choice(["up", "degraded", "down"])
        elif activity == "behavioral_shift":
            base["shift_kind"] = self._rng.choice(
                ["rate-change", "pattern-change", "scope-change"])
        elif activity == "model_uncertainty":
            base["confidence_band"] = self._rng.choice(["low", "medium"])
        elif activity == "resource_utilization":
            base["util_band"] = self._rng.choice(["low", "medium", "high"])
        elif activity == "privacy_assessment":
            base["outcome"] = self._rng.choice(
                ["no_sensitive_data", "redaction_required", "review_required"])
        elif activity == "integrity_assessment":
            base["result"] = self._rng.choice(["intact", "mismatch", "unverifiable"])
        elif activity in ("permission_revoked", "approval_requested"):
            base["scope"] = self._rng.choice(["tool", "document", "resource"])
        return base

    def generate(self, org_ids: list[str] | None = None,
                 agent_ids: list[str] | None = None) -> GeneratedEvents:
        cfg = self.config
        rng = self._rng
        orgs = org_ids or [self._id("org", i) for i in range(3)]
        agents = agent_ids or [self._id("agent", i) for i in range(6)]
        start = datetime.fromisoformat(cfg.start)
        end = start + timedelta(hours=cfg.duration_hours)
        shift_at = start + timedelta(hours=cfg.duration_hours * cfg.distribution_shift_at)

        events: list[TwinEvent] = []
        # sessions: contiguous activity bursts per agent
        t = start
        sess_idx = 0
        while t < end:
            agent = rng.choice(agents)
            org = rng.choice(orgs)
            session_id = self._id("sess", sess_idx)
            sess_idx += 1
            sess_end = min(t + timedelta(minutes=rng.randint(
                cfg.session_length_min // 2, cfg.session_length_min * 2)), end)
            # session start event
            events.append(self._mk(agent, org, session_id, t, "session_start"))
            # activities within session
            unusual = rng.random() < cfg.unusual_fraction
            while t < sess_end:
                t += timedelta(seconds=rng.expovariate(
                    cfg.base_rate_per_hour / 3600.0))
                if t >= sess_end or t >= end:
                    break
                # distribution shift doubles unusual rate after shift_at
                is_unusual = unusual or (
                    t >= shift_at and rng.random() < cfg.unusual_fraction *
                    (cfg.shift_multiplier - 1))
                act = self._activity(bool(is_unusual))
                if act == "session_start":
                    act = "resource_request"
                ev = self._mk(agent, org, session_id, t, act)
                events.append(ev)
            # session end
            events.append(self._mk(agent, org, session_id, min(t, end),
                                   "session_end"))
            t = sess_end + timedelta(minutes=rng.randint(1, 30))

        # fault simulation: missing / delayed / duplicate
        final: list[TwinEvent] = []
        for e in events:
            r = rng.random()
            if r < cfg.missing_rate:
                continue  # dropped entirely
            if r < cfg.missing_rate + cfg.delayed_rate:
                delay = timedelta(minutes=rng.randint(1, cfg.max_delay_minutes))
                e = e.model_copy(update={"occurred_at": (
                    datetime.fromisoformat(e.occurred_at) + delay).isoformat()})
            final.append(e)
            if rng.random() < cfg.duplicate_rate:
                dup = e.model_copy(update={
                    "event_id": self._id("dup", e.event_id, len(final))})
                final.append(dup)
        final.sort(key=lambda x: x.occurred_at)

        prov = {
            "dataset_id": f"twin_events_{cfg.version}", "version": cfg.version,
            "seed": cfg.seed, "generated_at": datetime.now(UTC).isoformat(),
            "counts": {"events": len(final), "sessions": sess_idx},
            "content_sha256": sha256("".join(
                e.model_dump_json() for e in final).encode()).hexdigest(),
            "license_id": "LicenseRef-SentinelAI-Synthetic-1.0",
            "fictional_only": True,
            "limitations": [
                "abstract activity labels only; no operational realism",
                "agent/org IDs are synthetic UUID5s, not real entities",
                "distribution shift is a rate change, not learned drift",
            ],
        }
        return GeneratedEvents(events=final, config=cfg, provenance=prov,
                               ground_truth_counts=dict(Counter(
                                   e.ground_truth for e in final)))

    def _mk(self, agent, org, session, t, activity) -> TwinEvent:
        return TwinEvent(
            event_id=self._id("ev", agent, session, t.isoformat(), activity,
                              self._rng.random()),
            correlation_id=self._id("corr", session),
            organization_id=org, subject_ref=agent,
            occurred_at=t.isoformat(), kind="agent.activity",
            activity=activity, severity=SEVERITY[activity],
            session_id=session,
            payload=self._payload(activity, org, session),
            ground_truth=GROUND_TRUTH[activity])
