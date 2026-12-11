"""Mock graph intelligence — topology/risk-concentration assessment.

Returns synthetic graph summaries (node/edge/community counts, risk
concentration). No real graph store; provenance is labeled synthetic.
Supports the shared ``MockOutcome`` set.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .outcomes import MockOutcome, MockResult, OutcomeMixin


@dataclass(frozen=True)
class MockGraphResult(MockResult):
    organization_id: str = ""
    node_count: int = 0
    edge_count: int = 0
    communities: int = 0
    risk_concentration: float = 0.0
    notable_nodes: tuple[str, ...] = ()
    provenance: dict = field(default_factory=dict)


class MockGraphService(OutcomeMixin):
    service_name = "mock-graph"

    def assess(
        self,
        *,
        organization_id: str,
        snapshot_id: str = "synthetic-snapshot",
        outcome: MockOutcome | str | None = None,
    ) -> MockGraphResult:
        resolved = self._resolve(outcome)
        if resolved == MockOutcome.MISSING_DATA:
            return MockGraphResult(
                service=self.service_name, outcome=resolved,
                organization_id=organization_id,
            )
        # Deterministic topology summary from the org id.
        seed = sum(ord(c) for c in organization_id + snapshot_id)
        nodes = 8 + seed % 20
        return MockGraphResult(
            service=self.service_name, outcome=resolved,
            organization_id=organization_id,
            node_count=nodes,
            edge_count=nodes + seed % 15,
            communities=2 + seed % 4,
            risk_concentration=round(((seed * 7) % 100) / 100.0, 4),
            notable_nodes=tuple(f"node-{i:02d}" for i in range(3)),
            provenance={"snapshot_id": snapshot_id, "synthetic": True},
        )


# This module is a test double only — never a production adapter.
PRODUCTION_READY = False
