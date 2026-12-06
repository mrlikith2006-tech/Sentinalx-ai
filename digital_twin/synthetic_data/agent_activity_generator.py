"""Abstract agent activity records for the digital twin.

Builds session-centric activity records on top of `data_generator` entities
and `event_generator` events. Records are abstract metadata only — activity
kinds, counts, durations, ground-truth labels — never content or payloads.
"""
import itertools
import json
import random
from collections import Counter, defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field

from .data_generator import GeneratedDataset
from .event_generator import (
    EventGenConfig,
    EventGenerator,
    TwinEvent,
)


class AgentActivityConfig(BaseModel):
    model_config = ConfigDict(frozen=True)
    seed: int = 42
    version: str = "v1"
    event_config: EventGenConfig = Field(default_factory=EventGenConfig)
    min_session_events: int = Field(default=2, ge=1, le=1000)


class AgentActivityRecord(BaseModel):
    """Per-session abstract activity summary. Labels kept separate from features."""
    model_config = ConfigDict(frozen=True)
    record_id: str
    session_id: str
    agent_id: str
    organization_id: str
    started_at: str
    ended_at: str
    event_count: int
    activity_counts: dict[str, int]
    unusual_activity: bool
    ground_truth: str          # session-level label — NOT a feature
    features: dict[str, Any]   # model-facing features only (no labels)


class ActivityDataset:
    def __init__(self, records: list[AgentActivityRecord], provenance: dict):
        self.records = records
        self.provenance = provenance

    def validate(self) -> list[str]:
        errors = []
        for r in self.records:
            if r.ground_truth not in {"benign", "review", "policy_event",
                                      "infra", "anomalous", "uncertain"}:
                errors.append(f"bad_label:{r.record_id}")
            if "ground_truth" in r.features or "label" in r.features:
                errors.append(f"leakage:{r.record_id}")
            if r.event_count != sum(r.activity_counts.values()):
                errors.append(f"count_mismatch:{r.record_id}")
        return errors

    def statistics(self) -> dict[str, Any]:
        labels = Counter(r.ground_truth for r in self.records)
        return {
            "sessions": len(self.records),
            "events_total": sum(r.event_count for r in self.records),
            "label_distribution": dict(labels),
            "unusual_sessions": sum(1 for r in self.records if r.unusual_activity),
            "provenance": self.provenance,
        }

    def export(self, fmt: str, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "jsonl":
            with path.open("w", encoding="utf-8") as fh:
                fh.write(json.dumps({"_provenance": self.provenance}, default=str) + "\n")
                for r in self.records:
                    fh.write(r.model_dump_json() + "\n")
        elif fmt == "json":
            path.write_text(json.dumps({"provenance": self.provenance,
                                        "records": [r.model_dump(mode="json")
                                                    for r in self.records]},
                                       indent=2, default=str) + "\n",
                            encoding="utf-8")
        else:
            raise ValueError("unsupported_format")
        return path


class AgentActivityGenerator:
    """Generates session-grouped abstract activity records from twin events."""

    def __init__(self, config: AgentActivityConfig | None = None):
        self.config = config or AgentActivityConfig()
        self._rng = random.Random(self.config.seed)

    def _id(self, *parts) -> str:
        return str(uuid5(NAMESPACE_URL, "sentinelai-x:activity:" + ":".join(map(str, parts))))

    def from_events(self, events: list[TwinEvent],
                    dataset: GeneratedDataset | None = None) -> ActivityDataset:
        """Group events by session into abstract activity records."""
        by_session: dict[str, list[TwinEvent]] = defaultdict(list)
        for e in events:
            by_session[e.session_id].append(e)

        records = []
        for sess_id, evs in sorted(by_session.items()):
            evs.sort(key=lambda e: e.occurred_at)
            agent_id = evs[0].subject_ref
            org_id = evs[0].organization_id
            counts = Counter(e.activity for e in evs)
            unusual = any(e.activity in ("behavioral_shift", "permission_revoked",
                                         "session_expired") for e in evs)
            # session-level ground truth: worst-case member label
            label_rank = {"benign": 0, "infra": 1, "uncertain": 2, "review": 3,
                          "policy_event": 4, "anomalous": 5}
            label = max((e.ground_truth for e in evs), key=lambda g: label_rank.get(g, 0))
            started = datetime.fromisoformat(evs[0].occurred_at)
            ended = datetime.fromisoformat(evs[-1].occurred_at)
            features = {
                "duration_minutes": round((ended - started).total_seconds() / 60, 2),
                "unique_activities": len(counts),
                "max_gap_seconds": self._max_gap(evs),
                "distinct_org_refs": len({e.payload.get("org_ref") for e in evs}),
                "service_state_changes": counts.get("service_availability", 0),
                "approval_count": counts.get("approval_requested", 0),
                "retrieval_count": (counts.get("document_retrieval", 0)
                                    + counts.get("resource_request", 0)),
            }
            records.append(AgentActivityRecord(
                record_id=self._id("act", sess_id), session_id=sess_id,
                agent_id=agent_id, organization_id=org_id,
                started_at=evs[0].occurred_at, ended_at=evs[-1].occurred_at,
                event_count=len(evs), activity_counts=dict(counts),
                unusual_activity=unusual, ground_truth=label,
                features=features))

        prov = {
            "dataset_id": f"agent_activity_{self.config.version}",
            "version": self.config.version, "seed": self.config.seed,
            "generated_at": datetime.now(UTC).isoformat(),
            "counts": {"records": len(records),
                       "events": sum(r.event_count for r in records)},
            "content_sha256": sha256("".join(
                r.model_dump_json() for r in records).encode()).hexdigest(),
            "license_id": "LicenseRef-SentinelAI-Synthetic-1.0",
            "fictional_only": True,
            "limitations": [
                "session aggregation of abstract events only",
                "ground_truth is session-level worst-case label",
                "features exclude payloads to prevent label leakage",
            ],
        }
        return ActivityDataset(records=records, provenance=prov)

    @staticmethod
    def _max_gap(evs: list[TwinEvent]) -> float:
        gaps = []
        for a, b in itertools.pairwise(evs):
            ta = datetime.fromisoformat(a.occurred_at)
            tb = datetime.fromisoformat(b.occurred_at)
            gaps.append((tb - ta).total_seconds())
        return round(max(gaps), 2) if gaps else 0.0

    def generate(self, org_ids: list[str], agent_ids: list[str],
                 dataset: GeneratedDataset | None = None) -> ActivityDataset:
        """Convenience: generate events then aggregate to activity records."""
        gen = EventGenerator(self.config.event_config)
        events = gen.generate(org_ids=org_ids, agent_ids=agent_ids).events
        return self.from_events(events, dataset)
