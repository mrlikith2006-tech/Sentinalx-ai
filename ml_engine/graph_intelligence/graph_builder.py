"""Synthetic-only organizational graph construction for security intelligence.

This module builds bounded, typed graphs of AI agents, approved tools,
services, sessions, resources, security events and policy references. It also
provides schema validation, node/edge feature extraction, temporal snapshots,
graph statistics and a visualization contract.

Design boundaries
-----------------
* Every graph in this module is synthetic. The generator never reads, infers
  or maps a real organization, identity, endpoint or network.
* Ground-truth labels live beside a graph in ``SyntheticSnapshot``. They are
  never stored in ``SecurityGraph`` and are never accepted by inference or
  visualization contracts.
* All graph outputs are advisory. No contract can grant, deny or modify a
  permission; ``authorization_effect`` is always ``"none"``.
"""
from __future__ import annotations

import itertools
import math
import random
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from typing import Any, Literal

import networkx as nx
import numpy as np
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ml_engine.training.schema import canonical_json, sha256_bytes, stable_seed

GRAPH_SCHEMA_VERSION = "1.0.0"
SYNTHETIC_SOURCE = "sentinelai-synthetic-organizational-graph"
ADVISORY_EFFECT = "none"

RiskLabel = Literal["BENIGN", "SUSPICIOUS", "HIGH_RISK", "UNKNOWN"]
SplitName = Literal["train", "validation", "test"]
RISK_LABELS: tuple[str, ...] = ("BENIGN", "SUSPICIOUS", "HIGH_RISK", "UNKNOWN")
FORBIDDEN_ATTRIBUTE_TOKENS: tuple[str, ...] = (
    "label",
    "ground_truth",
    "target",
    "y_true",
    "risk_label",
)


class GraphSchemaError(ValueError):
    """A graph violates the typed organizational schema."""


class GraphFeatureError(ValueError):
    """A feature extractor or schema is inconsistent."""


class GraphLeakageError(ValueError):
    """A split or snapshot crosses an information boundary."""


class NodeType(str, Enum):
    """Node types in the organizational security graph."""

    AI_AGENT = "ai_agent"
    TOOL = "tool"
    SERVICE = "service"
    SESSION = "session"
    RESOURCE = "resource"
    SECURITY_EVENT = "security_event"
    POLICY = "policy"


class EdgeType(str, Enum):
    """Relationship types in the organizational security graph."""

    AGENT_TOOL = "agent_tool"
    AGENT_SERVICE = "agent_service"
    SESSION_OWNERSHIP = "session_ownership"
    RESOURCE_ACCESS = "resource_access"
    SERVICE_DEPENDENCY = "service_dependency"
    SECURITY_EVENT_ASSOCIATION = "security_event_association"
    POLICY_REFERENCE = "policy_reference"


class RiskClass(str, Enum):
    """Closed advisory risk vocabulary."""

    BENIGN = "BENIGN"
    SUSPICIOUS = "SUSPICIOUS"
    HIGH_RISK = "HIGH_RISK"
    UNKNOWN = "UNKNOWN"


NODE_TYPE_ORDER: tuple[NodeType, ...] = tuple(NodeType)
EDGE_TYPE_ORDER: tuple[EdgeType, ...] = tuple(EdgeType)

ALLOWED_EDGE_ENDPOINTS: dict[EdgeType, frozenset[tuple[NodeType, NodeType]]] = {
    EdgeType.AGENT_TOOL: frozenset({(NodeType.AI_AGENT, NodeType.TOOL)}),
    EdgeType.AGENT_SERVICE: frozenset({(NodeType.AI_AGENT, NodeType.SERVICE)}),
    EdgeType.SESSION_OWNERSHIP: frozenset(
        {(NodeType.AI_AGENT, NodeType.SESSION)}
    ),
    EdgeType.RESOURCE_ACCESS: frozenset(
        {(NodeType.SESSION, NodeType.RESOURCE)}
    ),
    EdgeType.SERVICE_DEPENDENCY: frozenset(
        {(NodeType.SERVICE, NodeType.SERVICE)}
    ),
    EdgeType.SECURITY_EVENT_ASSOCIATION: frozenset(
        {
            (NodeType.SECURITY_EVENT, NodeType.AI_AGENT),
            (NodeType.SECURITY_EVENT, NodeType.SESSION),
            (NodeType.SECURITY_EVENT, NodeType.TOOL),
            (NodeType.SECURITY_EVENT, NodeType.SERVICE),
            (NodeType.SECURITY_EVENT, NodeType.RESOURCE),
        }
    ),
    EdgeType.POLICY_REFERENCE: frozenset(
        {
            (NodeType.POLICY, NodeType.AI_AGENT),
            (NodeType.POLICY, NodeType.TOOL),
            (NodeType.POLICY, NodeType.SERVICE),
            (NodeType.POLICY, NodeType.RESOURCE),
        }
    ),
}

TRUST_TIER_SCORE: dict[str, float] = {
    "high": 1.0,
    "standard": 0.66,
    "low": 0.33,
    "untrusted": 0.0,
}
CLASSIFICATION_SCORE: dict[str, float] = {
    "public": 0.0,
    "internal": 0.33,
    "confidential": 0.66,
    "restricted": 1.0,
}
EVENT_CATEGORY_SCORE: dict[str, float] = {
    "benign_admin": 0.0,
    "failed_auth": 0.25,
    "policy_denied": 0.45,
    "unusual_access": 0.65,
    "malware_signal": 0.85,
    "data_exfiltration_signal": 1.0,
}

REQUIRED_NODE_ATTRIBUTES: dict[NodeType, tuple[str, ...]] = {
    NodeType.AI_AGENT: (
        "trust_tier",
        "privilege_level",
        "external_identity",
        "observed_activity",
    ),
    NodeType.TOOL: ("sensitivity", "approved", "scope"),
    NodeType.SERVICE: ("criticality", "external_exposure", "availability"),
    NodeType.SESSION: (
        "authentication_strength",
        "duration_minutes",
        "unusual_hours",
    ),
    NodeType.RESOURCE: ("classification", "contains_pii", "sensitivity"),
    NodeType.SECURITY_EVENT: ("severity", "category"),
    NodeType.POLICY: ("coverage", "enforcement"),
}

REQUIRED_EDGE_ATTRIBUTES: dict[EdgeType, tuple[str, ...]] = {
    EdgeType.AGENT_TOOL: ("frequency",),
    EdgeType.AGENT_SERVICE: ("frequency",),
    EdgeType.SESSION_OWNERSHIP: ("frequency",),
    EdgeType.RESOURCE_ACCESS: ("authorized", "frequency"),
    EdgeType.SERVICE_DEPENDENCY: ("dependency_weight",),
    EdgeType.SECURITY_EVENT_ASSOCIATION: ("association_strength",),
    EdgeType.POLICY_REFERENCE: ("enforcement_weight",),
}


def _is_forbidden_key(name: str) -> bool:
    lowered = name.lower()
    return any(token in lowered for token in FORBIDDEN_ATTRIBUTE_TOKENS)


def _require_finite(value: float, name: str) -> float:
    if not math.isfinite(value):
        raise GraphSchemaError(f"{name} must be finite")
    return float(value)


class GraphNode(BaseModel):
    """One typed graph node with observed, label-free attributes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str = Field(min_length=1, max_length=160)
    node_type: NodeType
    organization_id: str = Field(min_length=1, max_length=96)
    observed_at: AwareDatetime
    attributes: dict[str, float | int | str | bool] = Field(default_factory=dict)

    @field_validator("attributes")
    @classmethod
    def _validate_attributes(
        cls, value: dict[str, float | int | str | bool]
    ) -> dict[str, float | int | str | bool]:
        for key, item in value.items():
            if not key or len(key) > 64:
                raise ValueError("attribute names must be 1-64 characters")
            if _is_forbidden_key(key):
                raise ValueError(
                    f"attribute {key!r} looks like a ground-truth label"
                )
            if isinstance(item, float):
                _require_finite(item, key)
        return value

    @model_validator(mode="after")
    def _validate_typed_attributes(self) -> GraphNode:
        missing = [
            key
            for key in REQUIRED_NODE_ATTRIBUTES[self.node_type]
            if key not in self.attributes
        ]
        if missing:
            raise ValueError(
                f"{self.node_type.value} node {self.node_id!r} is missing "
                f"required attributes: {', '.join(missing)}"
            )
        self._check_unit_interval("privilege_level", required=False)
        self._check_unit_interval("observed_activity", required=False)
        self._check_unit_interval("sensitivity", required=False)
        self._check_unit_interval("scope", required=False)
        self._check_unit_interval("criticality", required=False)
        self._check_unit_interval("external_exposure", required=False)
        self._check_unit_interval("availability", required=False)
        self._check_unit_interval("authentication_strength", required=False)
        self._check_unit_interval("severity", required=False)
        self._check_unit_interval("coverage", required=False)
        self._check_unit_interval("enforcement", required=False)
        if "duration_minutes" in self.attributes:
            duration = self.attributes["duration_minutes"]
            if not isinstance(duration, (int, float)) or duration < 0:
                raise ValueError("duration_minutes must be a non-negative number")
        for key in ("external_identity", "unusual_hours", "contains_pii"):
            if key in self.attributes and not isinstance(
                self.attributes[key], bool
            ):
                raise ValueError(f"{key} must be a boolean")
        trust = self.attributes.get("trust_tier")
        if trust is not None and trust not in TRUST_TIER_SCORE:
            raise ValueError(
                f"trust_tier must be one of {sorted(TRUST_TIER_SCORE)}"
            )
        classification = self.attributes.get("classification")
        if (
            classification is not None
            and classification not in CLASSIFICATION_SCORE
        ):
            raise ValueError(
                "classification must be one of "
                f"{sorted(CLASSIFICATION_SCORE)}"
            )
        category = self.attributes.get("category")
        if category is not None and category not in EVENT_CATEGORY_SCORE:
            raise ValueError(
                f"category must be one of {sorted(EVENT_CATEGORY_SCORE)}"
            )
        approved = self.attributes.get("approved")
        if approved is not None and not isinstance(approved, bool):
            raise ValueError("approved must be a boolean")
        return self

    def _check_unit_interval(self, key: str, *, required: bool) -> None:
        if key not in self.attributes:
            if required:
                raise ValueError(f"missing required attribute {key}")
            return
        value = self.attributes[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"{key} must be numeric")
        if not 0.0 <= float(value) <= 1.0:
            raise ValueError(f"{key} must be in [0, 1]")


class GraphEdge(BaseModel):
    """One typed directed relationship between two graph nodes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    edge_id: str = Field(min_length=1, max_length=160)
    edge_type: EdgeType
    source_id: str = Field(min_length=1, max_length=160)
    target_id: str = Field(min_length=1, max_length=160)
    organization_id: str = Field(min_length=1, max_length=96)
    observed_at: AwareDatetime
    attributes: dict[str, float | int | str | bool] = Field(default_factory=dict)

    @field_validator("attributes")
    @classmethod
    def _validate_attributes(
        cls, value: dict[str, float | int | str | bool]
    ) -> dict[str, float | int | str | bool]:
        for key, item in value.items():
            if not key or len(key) > 64:
                raise ValueError("attribute names must be 1-64 characters")
            if _is_forbidden_key(key):
                raise ValueError(
                    f"attribute {key!r} looks like a ground-truth label"
                )
            if isinstance(item, float):
                _require_finite(item, key)
        return value

    @model_validator(mode="after")
    def _validate_typed_attributes(self) -> GraphEdge:
        missing = [
            key
            for key in REQUIRED_EDGE_ATTRIBUTES[self.edge_type]
            if key not in self.attributes
        ]
        if missing:
            raise ValueError(
                f"{self.edge_type.value} edge {self.edge_id!r} is missing "
                f"required attributes: {', '.join(missing)}"
            )
        authorized = self.attributes.get("authorized")
        if authorized is not None and not isinstance(authorized, bool):
            raise ValueError("authorized must be a boolean")
        for key in (
            "frequency",
            "dependency_weight",
            "association_strength",
            "enforcement_weight",
        ):
            if key not in self.attributes:
                continue
            value = self.attributes[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError(f"{key} must be numeric")
            if not math.isfinite(float(value)):
                raise ValueError(f"{key} must be finite")
            if key != "frequency" and not 0.0 <= float(value) <= 1.0:
                raise ValueError(f"{key} must be in [0, 1]")
            if key == "frequency" and float(value) < 1.0:
                raise ValueError("frequency must be at least 1")
        return self


class SecurityGraph(BaseModel):
    """A label-free, immutable graph snapshot for one synthetic organization.

    Ground truth is deliberately absent. Evaluation keeps labels in a separate
    object so that inference and visualization cannot accidentally consume
    them.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = GRAPH_SCHEMA_VERSION
    organization_id: str = Field(min_length=1, max_length=96)
    snapshot_id: str = Field(min_length=1, max_length=160)
    cutoff: AwareDatetime
    nodes: dict[str, GraphNode]
    edges: dict[str, GraphEdge]
    metadata: dict[str, float | int | str | bool] = Field(default_factory=dict)
    synthetic: bool = True
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @field_validator("metadata")
    @classmethod
    def _validate_metadata(
        cls, value: dict[str, float | int | str | bool]
    ) -> dict[str, float | int | str | bool]:
        for key in value:
            if _is_forbidden_key(key):
                raise ValueError(f"metadata key {key!r} is reserved")
        return value

    @model_validator(mode="after")
    def _validate_consistency(self) -> SecurityGraph:
        if self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("graph contracts are advisory only")
        for key, node in self.nodes.items():
            if key != node.node_id:
                raise ValueError(f"node key {key!r} does not match its id")
            if node.organization_id != self.organization_id:
                raise ValueError("all nodes must belong to the graph organization")
            if node.observed_at > self.cutoff:
                raise ValueError(
                    f"node {node.node_id!r} is newer than the snapshot cutoff"
                )
        for key, edge in self.edges.items():
            if key != edge.edge_id:
                raise ValueError(f"edge key {key!r} does not match its id")
            if edge.organization_id != self.organization_id:
                raise ValueError("all edges must belong to the graph organization")
            if edge.observed_at > self.cutoff:
                raise ValueError(
                    f"edge {edge.edge_id!r} is newer than the snapshot cutoff"
                )
            if edge.source_id not in self.nodes or edge.target_id not in self.nodes:
                raise ValueError(f"edge {edge.edge_id!r} has a dangling endpoint")
        return self

    @property
    def node_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.nodes))

    @property
    def edge_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self.edges))

    def to_networkx(self) -> nx.DiGraph:
        """Return a defensive NetworkX copy with label-free attributes."""
        graph = nx.DiGraph(
            organization_id=self.organization_id,
            snapshot_id=self.snapshot_id,
            cutoff=self.cutoff.isoformat(),
            synthetic=self.synthetic,
            advisory_only=True,
            authorization_effect=ADVISORY_EFFECT,
        )
        for node_id in self.node_ids:
            node = self.nodes[node_id]
            graph.add_node(
                node_id,
                node_type=node.node_type.value,
                observed_at=node.observed_at.isoformat(),
                **node.attributes,
            )
        for edge_id in self.edge_ids:
            edge = self.edges[edge_id]
            graph.add_edge(
                edge.source_id,
                edge.target_id,
                edge_id=edge_id,
                edge_type=edge.edge_type.value,
                observed_at=edge.observed_at.isoformat(),
                **edge.attributes,
            )
        return graph

    def signature(self) -> str:
        """Stable content hash of visible identifiers and observations."""
        payload = {
            "schema_version": self.schema_version,
            "organization_id": self.organization_id,
            "snapshot_id": self.snapshot_id,
            "cutoff": self.cutoff.isoformat(),
            "nodes": [
                {
                    "id": node.node_id,
                    "type": node.node_type.value,
                    "observed_at": node.observed_at.isoformat(),
                    "attributes": node.attributes,
                }
                for node in (self.nodes[key] for key in self.node_ids)
            ],
            "edges": [
                {
                    "id": edge.edge_id,
                    "type": edge.edge_type.value,
                    "source": edge.source_id,
                    "target": edge.target_id,
                    "observed_at": edge.observed_at.isoformat(),
                    "attributes": edge.attributes,
                }
                for edge in (self.edges[key] for key in self.edge_ids)
            ],
        }
        return sha256_bytes(canonical_json(payload))


class GraphValidationIssue(BaseModel):
    """One schema-validation finding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str
    message: str
    node_id: str | None = None
    edge_id: str | None = None


class GraphValidationReport(BaseModel):
    """Result of validating a graph without mutating it."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    valid: bool
    issues: tuple[GraphValidationIssue, ...]
    node_count: int = Field(ge=0)
    edge_count: int = Field(ge=0)

    def raise_if_invalid(self) -> None:
        if not self.valid:
            details = "; ".join(
                f"{issue.code}: {issue.message}" for issue in self.issues[:5]
            )
            raise GraphSchemaError(f"graph validation failed: {details}")


def validate_graph(graph: SecurityGraph) -> GraphValidationReport:
    """Validate a constructed graph for endpoint, timestamp and type integrity."""
    issues: list[GraphValidationIssue] = []
    if not graph.synthetic:
        issues.append(
            GraphValidationIssue(
                code="non_synthetic_graph",
                message="only synthetic organizational graphs are permitted",
            )
        )
    if graph.authorization_effect != ADVISORY_EFFECT:
        issues.append(
            GraphValidationIssue(
                code="authorization_effect",
                message="graph contracts cannot affect authorization",
            )
        )
    for node_id, node in graph.nodes.items():
        if node.organization_id != graph.organization_id:
            issues.append(
                GraphValidationIssue(
                    code="organization_mismatch",
                    message="node organization does not match graph",
                    node_id=node_id,
                )
            )
        if node.observed_at > graph.cutoff:
            issues.append(
                GraphValidationIssue(
                    code="future_node",
                    message="node is newer than the snapshot cutoff",
                    node_id=node_id,
                )
            )
    for edge_id, edge in graph.edges.items():
        if edge.source_id not in graph.nodes:
            issues.append(
                GraphValidationIssue(
                    code="dangling_source",
                    message=f"unknown source {edge.source_id!r}",
                    edge_id=edge_id,
                )
            )
            continue
        if edge.target_id not in graph.nodes:
            issues.append(
                GraphValidationIssue(
                    code="dangling_target",
                    message=f"unknown target {edge.target_id!r}",
                    edge_id=edge_id,
                )
            )
            continue
        if edge.source_id == edge.target_id:
            issues.append(
                GraphValidationIssue(
                    code="self_loop",
                    message="self relationships are not permitted",
                    edge_id=edge_id,
                )
            )
        source_type = graph.nodes[edge.source_id].node_type
        target_type = graph.nodes[edge.target_id].node_type
        if (source_type, target_type) not in ALLOWED_EDGE_ENDPOINTS[edge.edge_type]:
            issues.append(
                GraphValidationIssue(
                    code="invalid_endpoint_types",
                    message=(
                        f"{edge.edge_type.value} cannot connect "
                        f"{source_type.value} to {target_type.value}"
                    ),
                    edge_id=edge_id,
                )
            )
        if edge.observed_at > graph.cutoff:
            issues.append(
                GraphValidationIssue(
                    code="future_edge",
                    message="edge is newer than the snapshot cutoff",
                    edge_id=edge_id,
                )
            )
    return GraphValidationReport(
        valid=not issues,
        issues=tuple(issues),
        node_count=len(graph.nodes),
        edge_count=len(graph.edges),
    )


class GraphBuilder:
    """Mutable builder that emits an immutable, validated ``SecurityGraph``."""

    def __init__(
        self,
        *,
        organization_id: str,
        snapshot_id: str,
        cutoff: datetime,
        synthetic: bool = True,
        metadata: Mapping[str, float | int | str | bool] | None = None,
    ) -> None:
        if cutoff.tzinfo is None:
            raise GraphSchemaError("cutoff must be offset-aware")
        self.organization_id = organization_id
        self.snapshot_id = snapshot_id
        self.cutoff = cutoff.astimezone(UTC)
        self.synthetic = synthetic
        self.metadata = dict(metadata or {})
        self._nodes: dict[str, GraphNode] = {}
        self._edges: dict[str, GraphEdge] = {}
        self._node_counter = 0
        self._edge_counter = 0

    def add_node(
        self,
        node_type: NodeType,
        *,
        node_id: str | None = None,
        observed_at: datetime | None = None,
        attributes: Mapping[str, float | int | str | bool] | None = None,
    ) -> GraphNode:
        if node_id is None:
            self._node_counter += 1
            node_id = f"{node_type.value}-{self._node_counter:05d}"
        if node_id in self._nodes:
            raise GraphSchemaError(f"duplicate node id {node_id!r}")
        observed = observed_at or self.cutoff
        if observed.tzinfo is None:
            raise GraphSchemaError("node timestamps must be offset-aware")
        node = GraphNode(
            node_id=node_id,
            node_type=node_type,
            organization_id=self.organization_id,
            observed_at=observed.astimezone(UTC),
            attributes=dict(attributes or {}),
        )
        self._nodes[node_id] = node
        return node

    def add_edge(
        self,
        edge_type: EdgeType,
        *,
        source_id: str,
        target_id: str,
        edge_id: str | None = None,
        observed_at: datetime | None = None,
        attributes: Mapping[str, float | int | str | bool] | None = None,
    ) -> GraphEdge:
        if source_id not in self._nodes:
            raise GraphSchemaError(f"unknown source node {source_id!r}")
        if target_id not in self._nodes:
            raise GraphSchemaError(f"unknown target node {target_id!r}")
        if edge_id is None:
            self._edge_counter += 1
            edge_id = f"edge-{self._edge_counter:05d}"
        if edge_id in self._edges:
            raise GraphSchemaError(f"duplicate edge id {edge_id!r}")
        observed = observed_at or self.cutoff
        if observed.tzinfo is None:
            raise GraphSchemaError("edge timestamps must be offset-aware")
        edge = GraphEdge(
            edge_id=edge_id,
            edge_type=edge_type,
            source_id=source_id,
            target_id=target_id,
            organization_id=self.organization_id,
            observed_at=observed.astimezone(UTC),
            attributes=dict(attributes or {}),
        )
        source = self._nodes[source_id]
        target = self._nodes[target_id]
        if (source.node_type, target.node_type) not in ALLOWED_EDGE_ENDPOINTS[
            edge_type
        ]:
            raise GraphSchemaError(
                f"{edge_type.value} cannot connect {source.node_type.value} "
                f"to {target.node_type.value}"
            )
        self._edges[edge_id] = edge
        return edge

    def build(self) -> SecurityGraph:
        graph = SecurityGraph(
            organization_id=self.organization_id,
            snapshot_id=self.snapshot_id,
            cutoff=self.cutoff,
            nodes=dict(self._nodes),
            edges=dict(self._edges),
            metadata=dict(self.metadata),
            synthetic=self.synthetic,
        )
        validate_graph(graph).raise_if_invalid()
        return graph


def build_graph_from_records(
    *,
    organization_id: str,
    snapshot_id: str,
    cutoff: datetime,
    nodes: Iterable[GraphNode],
    edges: Iterable[GraphEdge],
    metadata: Mapping[str, float | int | str | bool] | None = None,
) -> SecurityGraph:
    """Build a graph directly from immutable records."""
    graph = SecurityGraph(
        organization_id=organization_id,
        snapshot_id=snapshot_id,
        cutoff=cutoff,
        nodes={node.node_id: node for node in nodes},
        edges={edge.edge_id: edge for edge in edges},
        metadata=dict(metadata or {}),
    )
    validate_graph(graph).raise_if_invalid()
    return graph


class TemporalGraphSequence(BaseModel):
    """Monotonic snapshots for one synthetic organization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = GRAPH_SCHEMA_VERSION
    organization_id: str
    snapshots: tuple[SecurityGraph, ...]
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _validate_sequence(self) -> TemporalGraphSequence:
        if not self.snapshots:
            raise ValueError("a temporal sequence requires at least one snapshot")
        previous: datetime | None = None
        for snapshot in self.snapshots:
            if snapshot.organization_id != self.organization_id:
                raise ValueError("snapshots must share the organization")
            if previous is not None and snapshot.cutoff <= previous:
                raise ValueError("snapshot cutoffs must strictly increase")
            previous = snapshot.cutoff
        return self

    def latest(self) -> SecurityGraph:
        return self.snapshots[-1]

    def at(self, cutoff: datetime) -> SecurityGraph:
        candidates = [
            snapshot
            for snapshot in self.snapshots
            if snapshot.cutoff <= cutoff.astimezone(UTC)
        ]
        if not candidates:
            raise GraphSchemaError("no snapshot exists at or before the cutoff")
        return candidates[-1]


def build_temporal_sequence(
    *,
    organization_id: str,
    nodes: Iterable[GraphNode],
    edges: Iterable[GraphEdge],
    cutoffs: Sequence[datetime],
    snapshot_prefix: str = "snapshot",
    metadata: Mapping[str, float | int | str | bool] | None = None,
) -> TemporalGraphSequence:
    """Materialize monotonic snapshots without exposing future records."""
    if not cutoffs:
        raise GraphSchemaError("at least one cutoff is required")
    if any(cutoff.tzinfo is None for cutoff in cutoffs):
        raise GraphSchemaError("cutoffs must be offset-aware")
    normalized = [cutoff.astimezone(UTC) for cutoff in cutoffs]
    if any(
        later <= earlier
        for earlier, later in itertools.pairwise(normalized)
    ):
        raise GraphSchemaError("cutoffs must strictly increase")
    node_records = tuple(nodes)
    edge_records = tuple(edges)
    for node in node_records:
        if node.organization_id != organization_id:
            raise GraphLeakageError("a node belongs to another organization")
    for edge in edge_records:
        if edge.organization_id != organization_id:
            raise GraphLeakageError("an edge belongs to another organization")
    snapshots: list[SecurityGraph] = []
    for index, cutoff in enumerate(normalized, start=1):
        visible_nodes = {
            node.node_id: node
            for node in node_records
            if node.observed_at <= cutoff
        }
        visible_edges = {
            edge.edge_id: edge
            for edge in edge_records
            if edge.observed_at <= cutoff
            and edge.source_id in visible_nodes
            and edge.target_id in visible_nodes
        }
        graph = build_graph_from_records(
            organization_id=organization_id,
            snapshot_id=f"{snapshot_prefix}-{index:02d}",
            cutoff=cutoff,
            nodes=visible_nodes.values(),
            edges=visible_edges.values(),
            metadata=metadata,
        )
        snapshots.append(graph)
    return TemporalGraphSequence(
        organization_id=organization_id,
        snapshots=tuple(snapshots),
    )


# ---------------------------------------------------------------------------
# Feature extraction
# ---------------------------------------------------------------------------


INTRINSIC_NODE_FEATURES: tuple[str, ...] = (
    "trust_tier_score",
    "privilege_level",
    "external_identity",
    "observed_activity",
    "tool_sensitivity",
    "tool_approved",
    "tool_scope",
    "service_criticality",
    "service_external_exposure",
    "service_availability",
    "session_auth_strength",
    "session_duration_log",
    "session_unusual_hours",
    "resource_classification",
    "resource_contains_pii",
    "resource_sensitivity",
    "event_severity",
    "event_category_score",
    "policy_coverage",
    "policy_enforcement",
)
STRUCTURAL_NODE_FEATURES: tuple[str, ...] = (
    "degree_total_log",
    "degree_in_log",
    "degree_out_log",
    "degree_centrality",
    "betweenness_centrality",
    "closeness_centrality",
    "clustering_coefficient",
    "kcore_normalized",
    "isolated_node",
    *(f"neighbor_type_ratio_{node_type.value}" for node_type in NODE_TYPE_ORDER),
    *(f"relation_count_{edge_type.value}" for edge_type in EDGE_TYPE_ORDER),
)
TYPE_ONE_HOT_FEATURES: tuple[str, ...] = tuple(
    f"node_type_{node_type.value}" for node_type in NODE_TYPE_ORDER
)
NODE_FEATURE_NAMES: tuple[str, ...] = (
    *TYPE_ONE_HOT_FEATURES,
    *INTRINSIC_NODE_FEATURES,
    *STRUCTURAL_NODE_FEATURES,
)
INTRINSIC_ONLY_NODE_FEATURES: tuple[str, ...] = (
    *TYPE_ONE_HOT_FEATURES,
    *INTRINSIC_NODE_FEATURES,
)
EDGE_FEATURE_NAMES: tuple[str, ...] = (
    *(f"relation_{edge_type.value}" for edge_type in EDGE_TYPE_ORDER),
    "authorized",
    "frequency_log",
    "dependency_weight",
    "association_strength",
    "enforcement_weight",
    "source_degree_log",
    "destination_degree_log",
    "is_reverse",
)
INTRINSIC_ONLY_EDGE_FEATURES: tuple[str, ...] = (
    *EDGE_FEATURE_NAMES[:-3],
    EDGE_FEATURE_NAMES[-1],
)


class FeatureSchema(BaseModel):
    """Fitted, train-only feature normalization and ordering contract."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = "1.0.0"
    mode: Literal["full", "intrinsic"] = "full"
    node_feature_names: tuple[str, ...]
    edge_feature_names: tuple[str, ...]
    node_mean: tuple[float, ...]
    node_std: tuple[float, ...]
    edge_mean: tuple[float, ...]
    edge_std: tuple[float, ...]
    training_graph_count: int = Field(ge=0)
    training_node_count: int = Field(ge=0)
    training_edge_count: int = Field(ge=0)
    synthetic_only: bool = True
    label_free: bool = True

    @model_validator(mode="after")
    def _validate_schema(self) -> FeatureSchema:
        if len(self.node_feature_names) != len(self.node_mean):
            raise ValueError("node feature names and means differ in length")
        if len(self.node_feature_names) != len(self.node_std):
            raise ValueError("node feature names and stds differ in length")
        if len(self.edge_feature_names) != len(self.edge_mean):
            raise ValueError("edge feature names and means differ in length")
        if len(self.edge_feature_names) != len(self.edge_std):
            raise ValueError("edge feature names and stds differ in length")
        for name in (*self.node_feature_names, *self.edge_feature_names):
            if _is_forbidden_key(name):
                raise ValueError(f"feature {name!r} looks like a label")
        expected_nodes = (
            NODE_FEATURE_NAMES
            if self.mode == "full"
            else INTRINSIC_ONLY_NODE_FEATURES
        )
        if self.node_feature_names != expected_nodes:
            raise ValueError("node feature names do not match the schema version")
        expected_edges = (
            EDGE_FEATURE_NAMES
            if self.mode == "full"
            else INTRINSIC_ONLY_EDGE_FEATURES
        )
        if self.edge_feature_names != expected_edges:
            raise ValueError("edge feature names do not match the schema version")
        for value in (*self.node_std, *self.edge_std):
            if value <= 0 or not math.isfinite(value):
                raise ValueError("feature standard deviations must be positive")
        for value in (*self.node_mean, *self.edge_mean):
            if not math.isfinite(value):
                raise ValueError("feature means must be finite")
        if not self.synthetic_only or not self.label_free:
            raise ValueError("feature schemas may only describe synthetic data")
        return self

    def fingerprint(self) -> str:
        return sha256_bytes(
            canonical_json(self.model_dump(mode="json"))
        )


@dataclass(slots=True)
class GraphFeatures:
    """Transformed matrices for one graph, ordered deterministically."""

    graph: SecurityGraph
    node_ids: tuple[str, ...]
    node_matrix: np.ndarray
    edge_ids: tuple[str, ...]
    edge_matrix: np.ndarray

    def __post_init__(self) -> None:
        if self.node_matrix.shape[0] != len(self.node_ids):
            raise GraphFeatureError("node matrix and id count differ")
        if self.edge_matrix.shape[0] != len(self.edge_ids):
            raise GraphFeatureError("edge matrix and id count differ")

    def node_lookup(self) -> dict[str, np.ndarray]:
        return {
            node_id: self.node_matrix[index]
            for index, node_id in enumerate(self.node_ids)
        }

    def edge_lookup(self) -> dict[str, np.ndarray]:
        return {
            edge_id: self.edge_matrix[index]
            for index, edge_id in enumerate(self.edge_ids)
        }


def _node_intrinsic_values(node: GraphNode) -> list[float]:
    attributes = node.attributes

    def number(name: str) -> float:
        value = attributes.get(name, 0.0)
        if isinstance(value, bool):
            return float(value)
        if isinstance(value, (int, float)) and math.isfinite(float(value)):
            return float(value)
        return 0.0

    trust = attributes.get("trust_tier")
    category = attributes.get("category")
    classification = attributes.get("classification")
    return [
        TRUST_TIER_SCORE.get(str(trust), 0.0),
        number("privilege_level"),
        number("external_identity"),
        number("observed_activity"),
        number("sensitivity") if node.node_type is NodeType.TOOL else 0.0,
        number("approved") if node.node_type is NodeType.TOOL else 0.0,
        number("scope") if node.node_type is NodeType.TOOL else 0.0,
        number("criticality"),
        number("external_exposure"),
        number("availability"),
        number("authentication_strength"),
        math.log1p(max(0.0, number("duration_minutes")))
        if node.node_type is NodeType.SESSION
        else 0.0,
        number("unusual_hours"),
        CLASSIFICATION_SCORE.get(str(classification), 0.0),
        number("contains_pii"),
        number("sensitivity")
        if node.node_type is NodeType.RESOURCE
        else 0.0,
        number("severity"),
        EVENT_CATEGORY_SCORE.get(str(category), 0.0),
        number("coverage"),
        number("enforcement"),
    ]


def _structural_values(graph: SecurityGraph, node_id: str) -> list[float]:
    nx_graph = graph.to_networkx()
    undirected = nx_graph.to_undirected(as_view=False)
    total_degree = nx_graph.degree(node_id)
    in_degree = nx_graph.in_degree(node_id)
    out_degree = nx_graph.out_degree(node_id)
    neighbor_ids = set(undirected.neighbors(node_id))
    neighbor_types = Counter(
        graph.nodes[neighbor].node_type for neighbor in neighbor_ids
    )
    incident_edges = [
        edge
        for edge in graph.edges.values()
        if node_id in (edge.source_id, edge.target_id)
    ]
    relation_counts = Counter(edge.edge_type for edge in incident_edges)
    max_core = max(nx.core_number(undirected).values(), default=1) or 1
    neighbor_total = max(1, len(neighbor_ids))
    degree_total = max(1, total_degree)
    return [
        math.log1p(total_degree),
        math.log1p(in_degree),
        math.log1p(out_degree),
        float(nx.degree_centrality(undirected)[node_id]),
        float(nx.betweenness_centrality(undirected, normalized=True)[node_id]),
        float(nx.closeness_centrality(undirected)[node_id]),
        float(nx.clustering(undirected, nodes=[node_id])[node_id]),
        float(nx.core_number(undirected)[node_id] / max_core),
        1.0 if total_degree == 0 else 0.0,
        *(
            neighbor_types.get(node_type, 0) / neighbor_total
            for node_type in NODE_TYPE_ORDER
        ),
        *(
            relation_counts.get(edge_type, 0) / degree_total
            for edge_type in EDGE_TYPE_ORDER
        ),
    ]


def _edge_values(
    edge: GraphEdge,
    *,
    source_degree: int | None = None,
    target_degree: int | None = None,
    is_reverse: bool = False,
) -> list[float]:
    attributes = edge.attributes

    def number(name: str) -> float:
        value = attributes.get(name, 0.0)
        if isinstance(value, bool):
            return float(value)
        if isinstance(value, (int, float)) and math.isfinite(float(value)):
            return float(value)
        return 0.0

    relation = [
        1.0 if edge.edge_type is edge_type else 0.0
        for edge_type in EDGE_TYPE_ORDER
    ]
    values = [
        *relation,
        number("authorized"),
        math.log1p(max(0.0, number("frequency"))),
        number("dependency_weight"),
        number("association_strength"),
        number("enforcement_weight"),
    ]
    if source_degree is not None and target_degree is not None:
        values.extend(
            [
                math.log1p(source_degree),
                math.log1p(target_degree),
            ]
        )
    values.append(1.0 if is_reverse else 0.0)
    return values


class GraphFeatureExtractor:
    """Deterministic, label-free node and edge feature extraction.

    The scaler is fit only on the graphs supplied to ``fit``. Callers must pass
    training graphs only; the evaluator performs an explicit split audit.
    """

    def __init__(self, schema: FeatureSchema) -> None:
        if schema.mode not in {"full", "intrinsic"}:
            raise GraphFeatureError("unknown feature mode")
        self.schema = schema
        self._node_mean = np.asarray(schema.node_mean, dtype=np.float64)
        self._node_std = np.asarray(schema.node_std, dtype=np.float64)
        self._edge_mean = np.asarray(schema.edge_mean, dtype=np.float64)
        self._edge_std = np.asarray(schema.edge_std, dtype=np.float64)

    @property
    def node_feature_names(self) -> tuple[str, ...]:
        return self.schema.node_feature_names

    @property
    def edge_feature_names(self) -> tuple[str, ...]:
        return self.schema.edge_feature_names

    @property
    def node_dim(self) -> int:
        return len(self.schema.node_feature_names)

    @property
    def edge_dim(self) -> int:
        return len(self.schema.edge_feature_names)

    @classmethod
    def fit(
        cls,
        graphs: Sequence[SecurityGraph],
        *,
        mode: Literal["full", "intrinsic"] = "full",
    ) -> GraphFeatureExtractor:
        if not graphs:
            raise GraphFeatureError("at least one training graph is required")
        for graph in graphs:
            if not graph.synthetic:
                raise GraphFeatureError("features may only be fit on synthetic data")
        node_rows: list[list[float]] = []
        edge_rows: list[list[float]] = []
        for graph in graphs:
            nx_graph = graph.to_networkx()
            undirected = nx_graph.to_undirected(as_view=False)
            betweenness = nx.betweenness_centrality(undirected, normalized=True)
            closeness = nx.closeness_centrality(undirected)
            clustering = nx.clustering(undirected)
            core = nx.core_number(undirected)
            out_degrees = dict(nx_graph.out_degree())
            in_degrees = dict(nx_graph.in_degree())
            max_core = max(core.values(), default=1) or 1
            for node_id in graph.node_ids:
                node = graph.nodes[node_id]
                neighbor_ids = set(undirected.neighbors(node_id))
                neighbor_types = Counter(
                    graph.nodes[neighbor].node_type for neighbor in neighbor_ids
                )
                incident_edges = [
                    edge
                    for edge in graph.edges.values()
                    if node_id in (edge.source_id, edge.target_id)
                ]
                relation_counts = Counter(edge.edge_type for edge in incident_edges)
                total_degree = nx_graph.degree(node_id)
                in_degree = nx_graph.in_degree(node_id)
                out_degree = nx_graph.out_degree(node_id)
                node_vector = [
                    *(
                        1.0 if node.node_type is node_type else 0.0
                        for node_type in NODE_TYPE_ORDER
                    ),
                    *_node_intrinsic_values(node),
                ]
                if mode == "full":
                    neighbor_total = max(1, len(neighbor_ids))
                    degree_total = max(1, total_degree)
                    node_vector.extend(
                        [
                            math.log1p(total_degree),
                            math.log1p(in_degree),
                            math.log1p(out_degree),
                            float(nx.degree_centrality(undirected)[node_id]),
                            float(betweenness[node_id]),
                            float(closeness[node_id]),
                            float(clustering[node_id]),
                            float(core[node_id] / max_core),
                            1.0 if total_degree == 0 else 0.0,
                            *(
                                neighbor_types.get(node_type, 0) / neighbor_total
                                for node_type in NODE_TYPE_ORDER
                            ),
                            *(
                                relation_counts.get(edge_type, 0) / degree_total
                                for edge_type in EDGE_TYPE_ORDER
                            ),
                        ]
                    )
                node_rows.append(node_vector)
            for edge in graph.edges.values():
                edge_rows.append(
                    _edge_values(
                        edge,
                        source_degree=(
                            out_degrees[edge.source_id]
                            if mode == "full"
                            else None
                        ),
                        target_degree=(
                            in_degrees[edge.target_id] if mode == "full" else None
                        ),
                    )
                )
        node_matrix = np.asarray(node_rows, dtype=np.float64)
        edge_matrix = np.asarray(edge_rows, dtype=np.float64)
        if not np.all(np.isfinite(node_matrix)):
            raise GraphFeatureError("node features contain non-finite values")
        if edge_matrix.size and not np.all(np.isfinite(edge_matrix)):
            raise GraphFeatureError("edge features contain non-finite values")
        node_mean = node_matrix.mean(axis=0)
        node_std = node_matrix.std(axis=0)
        node_std[node_std < 1e-8] = 1.0
        if edge_matrix.size:
            edge_mean = edge_matrix.mean(axis=0)
            edge_std = edge_matrix.std(axis=0)
            edge_std[edge_std < 1e-8] = 1.0
        else:
            edge_mean = np.zeros(len(EDGE_FEATURE_NAMES), dtype=np.float64)
            edge_std = np.ones(len(EDGE_FEATURE_NAMES), dtype=np.float64)
        schema = FeatureSchema(
            mode=mode,
            node_feature_names=(
                NODE_FEATURE_NAMES
                if mode == "full"
                else INTRINSIC_ONLY_NODE_FEATURES
            ),
            edge_feature_names=(
                EDGE_FEATURE_NAMES
                if mode == "full"
                else INTRINSIC_ONLY_EDGE_FEATURES
            ),
            node_mean=tuple(float(value) for value in node_mean),
            node_std=tuple(float(value) for value in node_std),
            edge_mean=tuple(float(value) for value in edge_mean),
            edge_std=tuple(float(value) for value in edge_std),
            training_graph_count=len(graphs),
            training_node_count=int(node_matrix.shape[0]),
            training_edge_count=int(edge_matrix.shape[0]),
        )
        return cls(schema)

    @classmethod
    def from_schema(cls, schema: FeatureSchema) -> GraphFeatureExtractor:
        return cls(schema)

    def transform(self, graph: SecurityGraph) -> GraphFeatures:
        node_ids = graph.node_ids
        edge_ids = graph.edge_ids
        node_rows = [
            self._raw_node_vector(graph, graph.nodes[node_id], node_id)
            for node_id in node_ids
        ]
        nx_graph = graph.to_networkx()
        out_degrees = dict(nx_graph.out_degree())
        in_degrees = dict(nx_graph.in_degree())
        edge_rows = [
            _edge_values(
                graph.edges[edge_id],
                source_degree=(
                    out_degrees[graph.edges[edge_id].source_id]
                    if self.schema.mode == "full"
                    else None
                ),
                target_degree=(
                    in_degrees[graph.edges[edge_id].target_id]
                    if self.schema.mode == "full"
                    else None
                ),
            )
            for edge_id in edge_ids
        ]
        node_matrix = self._scale(
            np.asarray(node_rows, dtype=np.float64), self._node_mean, self._node_std
        )
        edge_matrix = np.asarray(edge_rows, dtype=np.float64)
        if edge_matrix.size:
            edge_matrix = self._scale(
                edge_matrix, self._edge_mean, self._edge_std
            )
        else:
            edge_matrix = np.zeros(
                (0, len(self.schema.edge_feature_names)), dtype=np.float64
            )
        return GraphFeatures(
            graph=graph,
            node_ids=node_ids,
            node_matrix=node_matrix,
            edge_ids=edge_ids,
            edge_matrix=edge_matrix,
        )

    def transform_many(
        self, graphs: Sequence[SecurityGraph]
    ) -> list[GraphFeatures]:
        return [self.transform(graph) for graph in graphs]

    def _raw_node_vector(
        self, graph: SecurityGraph, node: GraphNode, node_id: str
    ) -> list[float]:
        type_values = [
            1.0 if node.node_type is node_type else 0.0
            for node_type in NODE_TYPE_ORDER
        ]
        values = [*type_values, *_node_intrinsic_values(node)]
        if self.schema.mode == "full":
            values.extend(_structural_values(graph, node_id))
        return values

    @staticmethod
    def _scale(
        matrix: np.ndarray, mean: np.ndarray, std: np.ndarray
    ) -> np.ndarray:
        scaled = (matrix - mean) / std
        return np.clip(scaled, -8.0, 8.0)


# ---------------------------------------------------------------------------
# Graph statistics and visualization
# ---------------------------------------------------------------------------


class GraphStatistics(BaseModel):
    """Aggregate structural statistics for one label-free snapshot."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: str
    snapshot_id: str
    cutoff: AwareDatetime
    node_count: int = Field(ge=0)
    edge_count: int = Field(ge=0)
    node_type_counts: dict[str, int]
    edge_type_counts: dict[str, int]
    density: float = Field(ge=0.0)
    average_degree: float = Field(ge=0.0)
    max_degree: int = Field(ge=0)
    degree_std: float = Field(ge=0.0)
    weak_components: int = Field(ge=0)
    largest_component_fraction: float = Field(ge=0.0, le=1.0)
    clustering_coefficient: float = Field(ge=0.0, le=1.0)
    isolated_nodes: int = Field(ge=0)
    sensitive_resource_ratio: float = Field(ge=0.0, le=1.0)
    externally_exposed_service_ratio: float = Field(ge=0.0, le=1.0)
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory_only(self) -> GraphStatistics:
        if not self.advisory_only or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("graph statistics are advisory only")
        return self

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def compute_graph_statistics(graph: SecurityGraph) -> GraphStatistics:
    """Compute descriptive statistics without labels or authorization claims."""
    nx_graph = graph.to_networkx()
    undirected = nx_graph.to_undirected(as_view=False)
    node_count = len(graph.nodes)
    edge_count = len(graph.edges)
    degrees = [degree for _, degree in nx_graph.degree()]
    if node_count > 1:
        density = float(nx.density(nx_graph))
        average_degree = float(sum(degrees) / node_count)
        max_degree = int(max(degrees, default=0))
        degree_std = float(np.std(np.asarray(degrees, dtype=np.float64)))
    else:
        density = 0.0
        average_degree = float(sum(degrees))
        max_degree = int(max(degrees, default=0))
        degree_std = 0.0
    if node_count:
        components = list(nx.weakly_connected_components(nx_graph))
        largest = max((len(component) for component in components), default=0)
        largest_fraction = largest / node_count
        clustering = float(nx.average_clustering(undirected))
        isolated = sum(1 for degree in degrees if degree == 0)
    else:
        components = []
        largest_fraction = 0.0
        clustering = 0.0
        isolated = 0
    resources = [
        node for node in graph.nodes.values() if node.node_type is NodeType.RESOURCE
    ]
    services = [
        node for node in graph.nodes.values() if node.node_type is NodeType.SERVICE
    ]
    sensitive_resources = sum(
        1
        for node in resources
        if CLASSIFICATION_SCORE.get(
            str(node.attributes.get("classification")), 0.0
        )
        >= CLASSIFICATION_SCORE["confidential"]
    )
    exposed_services = sum(
        1
        for node in services
        if float(node.attributes.get("external_exposure", 0.0)) >= 0.5
    )
    return GraphStatistics(
        organization_id=graph.organization_id,
        snapshot_id=graph.snapshot_id,
        cutoff=graph.cutoff,
        node_count=node_count,
        edge_count=edge_count,
        node_type_counts={
            node_type.value: sum(
                1
                for node in graph.nodes.values()
                if node.node_type is node_type
            )
            for node_type in NODE_TYPE_ORDER
        },
        edge_type_counts={
            edge_type.value: sum(
                1
                for edge in graph.edges.values()
                if edge.edge_type is edge_type
            )
            for edge_type in EDGE_TYPE_ORDER
        },
        density=density,
        average_degree=average_degree,
        max_degree=max_degree,
        degree_std=degree_std,
        weak_components=len(components),
        largest_component_fraction=largest_fraction,
        clustering_coefficient=clustering,
        isolated_nodes=isolated,
        sensitive_resource_ratio=(
            sensitive_resources / len(resources) if resources else 0.0
        ),
        externally_exposed_service_ratio=(
            exposed_services / len(services) if services else 0.0
        ),
    )


class VisualizationNode(BaseModel):
    """Presentation-safe node projection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    node_id: str
    node_type: NodeType
    display_name: str
    observed_at: AwareDatetime
    attributes: dict[str, float | int | str | bool]
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_label: RiskLabel | None = None


class VisualizationEdge(BaseModel):
    """Presentation-safe relationship projection."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    edge_id: str
    edge_type: EdgeType
    source_id: str
    target_id: str
    observed_at: AwareDatetime
    attributes: dict[str, float | int | str | bool]
    risk_score: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_label: RiskLabel | None = None


class GraphVisualization(BaseModel):
    """Versioned frontend contract with no ground truth or permissions."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = "1.0.0"
    organization_id: str
    snapshot_id: str
    cutoff: AwareDatetime
    nodes: tuple[VisualizationNode, ...]
    edges: tuple[VisualizationEdge, ...]
    legend: dict[str, Any]
    summary: dict[str, Any]
    truncated: bool = False
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory_only(self) -> GraphVisualization:
        if not self.advisory_only or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("graph visualizations are advisory only")
        return self

    def to_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


def build_graph_visualization(
    graph: SecurityGraph,
    *,
    node_risk_scores: Mapping[str, float] | None = None,
    node_risk_labels: Mapping[str, str] | None = None,
    edge_risk_scores: Mapping[str, float] | None = None,
    edge_risk_labels: Mapping[str, str] | None = None,
    max_nodes: int = 500,
) -> GraphVisualization:
    """Project a graph and advisory risks into a frontend-safe contract.

    Ground-truth labels are not parameters of this function. It therefore cannot
    emit them even if a caller has them.
    """
    if max_nodes < 1:
        raise GraphSchemaError("max_nodes must be positive")
    node_ids = list(graph.node_ids)
    risk_scores = dict(node_risk_scores or {})
    risk_labels = dict(node_risk_labels or {})
    for label in risk_labels.values():
        if label not in RISK_LABELS:
            raise GraphSchemaError(f"unknown risk label {label!r}")
    if len(node_ids) > max_nodes:
        node_ids.sort(
            key=lambda node_id: (
                -float(risk_scores.get(node_id, 0.0)),
                node_id,
            )
        )
        selected = set(node_ids[:max_nodes])
        truncated = True
    else:
        selected = set(node_ids)
        truncated = False
    ordered = sorted(selected)
    nodes = tuple(
        VisualizationNode(
            node_id=node_id,
            node_type=graph.nodes[node_id].node_type,
            display_name=f"{graph.nodes[node_id].node_type.value}/{node_id}",
            observed_at=graph.nodes[node_id].observed_at,
            attributes=dict(graph.nodes[node_id].attributes),
            risk_score=(
                max(0.0, min(1.0, float(risk_scores[node_id])))
                if node_id in risk_scores
                else None
            ),
            risk_label=risk_labels.get(node_id),
        )
        for node_id in ordered
    )
    edges = tuple(
        VisualizationEdge(
            edge_id=edge.edge_id,
            edge_type=edge.edge_type,
            source_id=edge.source_id,
            target_id=edge.target_id,
            observed_at=edge.observed_at,
            attributes=dict(edge.attributes),
            risk_score=(
                max(0.0, min(1.0, float(edge_risk_scores[edge.edge_id])))
                if edge_risk_scores and edge.edge_id in edge_risk_scores
                else None
            ),
            risk_label=(
                edge_risk_labels.get(edge.edge_id) if edge_risk_labels else None
            ),
        )
        for edge in (graph.edges[key] for key in graph.edge_ids)
        if edge.source_id in selected and edge.target_id in selected
    )
    return GraphVisualization(
        organization_id=graph.organization_id,
        snapshot_id=graph.snapshot_id,
        cutoff=graph.cutoff,
        nodes=nodes,
        edges=edges,
        legend={
            "node_types": [node_type.value for node_type in NODE_TYPE_ORDER],
            "edge_types": [edge_type.value for edge_type in EDGE_TYPE_ORDER],
            "risk_labels": list(RISK_LABELS),
            "risk_color_hint": {
                "BENIGN": "green",
                "SUSPICIOUS": "amber",
                "HIGH_RISK": "red",
                "UNKNOWN": "grey",
            },
        },
        summary={
            "displayed_nodes": len(nodes),
            "displayed_edges": len(edges),
            "total_nodes": len(graph.nodes),
            "total_edges": len(graph.edges),
            "synthetic": graph.synthetic,
            "risk_scores_are_advisory": True,
        },
        truncated=truncated,
    )


# ---------------------------------------------------------------------------
# Synthetic organizational graph generator
# ---------------------------------------------------------------------------


class SyntheticDatasetConfig(BaseModel):
    """Pre-registered synthetic population and split definition."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    generator_version: str = "1.0.0"
    seed: int = 20261201
    train_organizations: int = Field(default=18, ge=1, le=200)
    validation_organizations: int = Field(default=6, ge=1, le=100)
    test_organizations: int = Field(default=6, ge=1, le=100)
    snapshots_per_organization: int = Field(default=3, ge=1, le=24)
    duration_days: int = Field(default=30, ge=2, le=365)
    start_time: AwareDatetime = datetime(2026, 1, 1, tzinfo=UTC)

    @model_validator(mode="after")
    def _validate_population(self) -> SyntheticDatasetConfig:
        if self.snapshots_per_organization < 1:
            raise ValueError("at least one snapshot is required")
        if self.duration_days < self.snapshots_per_organization:
            raise ValueError("duration must allow one day per snapshot")
        return self

    @property
    def total_organizations(self) -> int:
        return (
            self.train_organizations
            + self.validation_organizations
            + self.test_organizations
        )

    def fingerprint(self) -> str:
        return sha256_bytes(
            canonical_json(self.model_dump(mode="json"))
        )


class SyntheticSnapshot(BaseModel):
    """A label-free graph plus separate synthetic ground truth."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: str
    split: SplitName
    snapshot_index: int = Field(ge=1)
    graph: SecurityGraph
    node_labels: dict[str, RiskLabel]
    node_raw_risk: dict[str, float]
    edge_risk: dict[str, bool]
    edge_raw_risk: dict[str, float]
    active_seed_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_ground_truth(self) -> SyntheticSnapshot:
        if set(self.node_labels) != set(self.graph.nodes):
            raise ValueError("every visible node requires a synthetic label")
        if set(self.node_raw_risk) != set(self.graph.nodes):
            raise ValueError("every visible node requires a raw risk score")
        if set(self.edge_risk) != set(self.graph.edges):
            raise ValueError("every visible edge requires a synthetic flag")
        if set(self.edge_raw_risk) != set(self.graph.edges):
            raise ValueError("every visible edge requires a raw risk score")
        for label in self.node_labels.values():
            if label not in RISK_LABELS or label == "UNKNOWN":
                raise ValueError("synthetic labels must be BENIGN/SUSPICIOUS/HIGH_RISK")
        if set(self.active_seed_ids) - set(self.graph.nodes):
            raise ValueError("active seeds must be visible nodes in the snapshot")
        return self


class SyntheticOrganization(BaseModel):
    """One synthetic organization and its temporal snapshots."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organization_id: str
    split: SplitName
    snapshots: tuple[SyntheticSnapshot, ...]

    @model_validator(mode="after")
    def _validate_snapshots(self) -> SyntheticOrganization:
        if not self.snapshots:
            raise ValueError("an organization requires snapshots")
        if any(
            snapshot.organization_id != self.organization_id
            for snapshot in self.snapshots
        ):
            raise ValueError("snapshot organization mismatch")
        if any(snapshot.split != self.split for snapshot in self.snapshots):
            raise ValueError("snapshot split mismatch")
        return self

    def latest(self) -> SyntheticSnapshot:
        return self.snapshots[-1]


class SyntheticGraphDataset(BaseModel):
    """Deterministic synthetic population with organization-disjoint splits."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: str = GRAPH_SCHEMA_VERSION
    source: str = SYNTHETIC_SOURCE
    config: SyntheticDatasetConfig
    config_hash: str
    content_hash: str
    organizations: tuple[SyntheticOrganization, ...]
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _validate_dataset(self) -> SyntheticGraphDataset:
        organizations = {org.organization_id for org in self.organizations}
        if len(organizations) != len(self.organizations):
            raise ValueError("organization ids must be unique")
        if not self.organizations:
            raise ValueError("dataset requires at least one organization")
        return self

    def snapshots(
        self, *, split: SplitName | None = None, final_only: bool = False
    ) -> tuple[SyntheticSnapshot, ...]:
        values: list[SyntheticSnapshot] = []
        for organization in self.organizations:
            if split is not None and organization.split != split:
                continue
            if final_only:
                values.append(organization.latest())
            else:
                values.extend(organization.snapshots)
        return tuple(values)

    def summary(self) -> dict[str, Any]:
        counts = Counter(org.split for org in self.organizations)
        node_counts = Counter()
        for snapshot in self.snapshots(final_only=True):
            for node in snapshot.graph.nodes.values():
                node_counts[node.node_type.value] += 1
        return {
            "schema_version": self.schema_version,
            "source": self.source,
            "config": self.config.model_dump(mode="json"),
            "config_hash": self.config_hash,
            "content_hash": self.content_hash,
            "organizations": {
                split: counts.get(split, 0)
                for split in ("train", "validation", "test")
            },
            "total_organizations": len(self.organizations),
            "total_snapshots": sum(
                len(organization.snapshots) for organization in self.organizations
            ),
            "final_snapshot_nodes": dict(sorted(node_counts.items())),
            "advisory_only": True,
            "authorization_effect": ADVISORY_EFFECT,
        }

    def validate_splits(self) -> SplitAudit:
        """Verify organization, entity and node-id isolation across splits."""
        organization_sets = {
            split: {
                organization.organization_id
                for organization in self.organizations
                if organization.split == split
            }
            for split in ("train", "validation", "test")
        }
        node_sets = {
            split: {
                node_id
                for snapshot in self.snapshots(split=split)  # type: ignore[arg-type]
                for node_id in snapshot.graph.nodes
            }
            for split in ("train", "validation", "test")
        }
        edge_sets = {
            split: {
                edge_id
                for snapshot in self.snapshots(split=split)  # type: ignore[arg-type]
                for edge_id in snapshot.graph.edges
            }
            for split in ("train", "validation", "test")
        }
        issues: list[str] = []
        splits = ("train", "validation", "test")
        for index, left in enumerate(splits):
            for right in splits[index + 1 :]:
                for name, values in (
                    ("organization", organization_sets),
                    ("node", node_sets),
                    ("edge", edge_sets),
                ):
                    overlap = values[left] & values[right]
                    if overlap:
                        issues.append(
                            f"{name} overlap between {left} and {right}: "
                            f"{len(overlap)} ids"
                        )
        return SplitAudit(
            valid=not issues,
            organization_counts={
                split: len(organization_sets[split]) for split in splits
            },
            node_counts={split: len(node_sets[split]) for split in splits},
            edge_counts={split: len(edge_sets[split]) for split in splits},
            issues=tuple(issues),
        )


class SplitAudit(BaseModel):
    """Cross-split isolation evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    valid: bool
    organization_counts: dict[str, int]
    node_counts: dict[str, int]
    edge_counts: dict[str, int]
    issues: tuple[str, ...]

    def raise_if_invalid(self) -> None:
        if not self.valid:
            raise GraphLeakageError("; ".join(self.issues))


class SyntheticGraphGenerator:
    """Generate bounded synthetic organizations and temporal snapshots.

    No real identity, hostname, network range or telemetry is read. Identifiers
    are synthetic and prefixed by the synthetic organization id.
    """

    def __init__(self, config: SyntheticDatasetConfig | None = None) -> None:
        self.config = config or SyntheticDatasetConfig()

    def generate(self) -> SyntheticGraphDataset:
        organizations: list[SyntheticOrganization] = []
        split_plan = (
            ("train", self.config.train_organizations),
            ("validation", self.config.validation_organizations),
            ("test", self.config.test_organizations),
        )
        for split, count in split_plan:
            for index in range(1, count + 1):
                organization_id = f"synth-{split}-{index:02d}"
                organizations.append(
                    self._generate_organization(
                        organization_id=organization_id,
                        split=split,  # type: ignore[arg-type]
                    )
                )
        content_payload = {
            "config_hash": self.config.fingerprint(),
            "organizations": [
                {
                    "organization_id": organization.organization_id,
                    "split": organization.split,
                    "snapshots": [
                        {
                            "snapshot_id": snapshot.graph.snapshot_id,
                            "cutoff": snapshot.graph.cutoff.isoformat(),
                            "signature": snapshot.graph.signature(),
                            "node_labels": snapshot.node_labels,
                            "edge_risk": snapshot.edge_risk,
                        }
                        for snapshot in organization.snapshots
                    ],
                }
                for organization in organizations
            ],
        }
        dataset = SyntheticGraphDataset(
            config=self.config,
            config_hash=self.config.fingerprint(),
            content_hash=sha256_bytes(canonical_json(content_payload)),
            organizations=tuple(organizations),
        )
        dataset.validate_splits().raise_if_invalid()
        return dataset

    def _generate_organization(
        self, *, organization_id: str, split: SplitName
    ) -> SyntheticOrganization:
        rng = random.Random(stable_seed(self.config.seed, organization_id))
        start = self.config.start_time.astimezone(UTC)
        duration = self.config.duration_days

        def timestamp(day: float, hour: float = 0.0) -> datetime:
            return start + timedelta(days=day, hours=hour)

        records: list[GraphNode] = []
        edges: list[GraphEdge] = []

        def add_node(
            node_type: NodeType,
            name: str,
            attributes: Mapping[str, float | int | str | bool],
            observed_at: datetime,
        ) -> GraphNode:
            node = GraphNode(
                node_id=f"{organization_id}:{name}",
                node_type=node_type,
                organization_id=organization_id,
                observed_at=observed_at,
                attributes=dict(attributes),
            )
            records.append(node)
            return node

        edge_counter = 0

        def add_edge(
            edge_type: EdgeType,
            source: GraphNode,
            target: GraphNode,
            attributes: Mapping[str, float | int | str | bool],
            observed_at: datetime,
        ) -> GraphEdge:
            nonlocal edge_counter
            edge_counter += 1
            edge = GraphEdge(
                edge_id=f"{organization_id}:edge:{edge_counter:04d}",
                edge_type=edge_type,
                source_id=source.node_id,
                target_id=target.node_id,
                organization_id=organization_id,
                observed_at=observed_at,
                attributes=dict(attributes),
            )
            edges.append(edge)
            return edge

        # Persistent organizational entities.
        policy_count = rng.randint(2, 4)
        policies = [
            add_node(
                NodeType.POLICY,
                f"policy:{index:02d}",
                {
                    "coverage": round(rng.uniform(0.35, 1.0), 4),
                    "enforcement": round(rng.uniform(0.35, 1.0), 4),
                },
                start,
            )
            for index in range(policy_count)
        ]
        tool_count = rng.randint(8, 12)
        tools = [
            add_node(
                NodeType.TOOL,
                f"tool:{index:02d}",
                {
                    "sensitivity": round(rng.betavariate(2.0, 3.0), 4),
                    "approved": True,
                    "scope": round(rng.uniform(0.1, 1.0), 4),
                },
                start,
            )
            for index in range(tool_count)
        ]
        service_count = rng.randint(5, 8)
        services = [
            add_node(
                NodeType.SERVICE,
                f"service:{index:02d}",
                {
                    "criticality": round(rng.betavariate(2.0, 3.0), 4),
                    "external_exposure": round(rng.betavariate(1.5, 4.0), 4),
                    "availability": round(rng.uniform(0.4, 1.0), 4),
                },
                start,
            )
            for index in range(service_count)
        ]
        resource_count = rng.randint(10, 14)
        classifications = (
            "public",
            "internal",
            "internal",
            "confidential",
            "confidential",
            "restricted",
        )
        resources = [
            add_node(
                NodeType.RESOURCE,
                f"resource:{index:02d}",
                {
                    "classification": rng.choice(classifications),
                    "contains_pii": rng.random() < 0.35,
                    "sensitivity": round(rng.betavariate(2.0, 3.0), 4),
                },
                start,
            )
            for index in range(resource_count)
        ]
        agent_count = rng.randint(8, 12)
        trust_tiers = ("high", "standard", "standard", "low", "untrusted")
        agents = [
            add_node(
                NodeType.AI_AGENT,
                f"agent:{index:02d}",
                {
                    "trust_tier": rng.choice(trust_tiers),
                    "privilege_level": round(rng.betavariate(2.0, 3.0), 4),
                    "external_identity": rng.random() < 0.25,
                    "observed_activity": round(rng.uniform(0.2, 1.0), 4),
                },
                start,
            )
            for index in range(agent_count)
        ]

        for agent in agents:
            for tool in rng.sample(tools, k=rng.randint(2, min(5, len(tools)))):
                add_edge(
                    EdgeType.AGENT_TOOL,
                    agent,
                    tool,
                    {"frequency": rng.randint(1, 12)},
                    start,
                )
            for service in rng.sample(
                services, k=rng.randint(1, min(3, len(services)))
            ):
                add_edge(
                    EdgeType.AGENT_SERVICE,
                    agent,
                    service,
                    {"frequency": rng.randint(1, 8)},
                    start,
                )
        for index, service in enumerate(services):
            for dependency in rng.sample(
                services,
                k=rng.randint(0, min(2, len(services) - 1)),
            ):
                if dependency.node_id == service.node_id:
                    continue
                add_edge(
                    EdgeType.SERVICE_DEPENDENCY,
                    service,
                    dependency,
                    {"dependency_weight": round(rng.uniform(0.2, 1.0), 4)},
                    start,
                )
            if index % 2 == 0:
                add_edge(
                    EdgeType.POLICY_REFERENCE,
                    rng.choice(policies),
                    service,
                    {"enforcement_weight": round(rng.uniform(0.3, 1.0), 4)},
                    start,
                )
        for tool in tools:
            if rng.random() < 0.6:
                add_edge(
                    EdgeType.POLICY_REFERENCE,
                    rng.choice(policies),
                    tool,
                    {"enforcement_weight": round(rng.uniform(0.3, 1.0), 4)},
                    start,
                )
        for resource in resources:
            if rng.random() < 0.7:
                add_edge(
                    EdgeType.POLICY_REFERENCE,
                    rng.choice(policies),
                    resource,
                    {"enforcement_weight": round(rng.uniform(0.3, 1.0), 4)},
                    start,
                )

        # Latent compromise seeds start before sessions so that their onset can
        # shape observable behaviour. Seeds are never exposed as node or edge
        # attributes; only the evaluation ground truth knows them.
        seed_candidates = (
            [agent.node_id for agent in agents]
            + [tool.node_id for tool in tools]
            + [service.node_id for service in services]
            + [resource.node_id for resource in resources]
        )
        seed_count = 1 if rng.random() < 0.65 else rng.randint(2, 3)
        seed_nodes = set(
            rng.sample(seed_candidates, k=min(seed_count, len(seed_candidates)))
        )
        seed_onsets: dict[str, datetime] = {
            node_id: timestamp(rng.uniform(0.25 * duration, 0.8 * duration))
            for node_id in sorted(seed_nodes)
        }

        def active_seed(node_id: str, at: datetime) -> bool:
            onset = seed_onsets.get(node_id)
            return onset is not None and onset <= at

        # Sessions and their observed access patterns.
        sessions: list[GraphNode] = []
        session_agents: dict[str, GraphNode] = {}
        for agent in agents:
            for session_index in range(rng.randint(1, 2)):
                started_day = rng.uniform(1.0, max(2.0, duration - 3.0))
                duration_minutes = rng.randint(10, 240)
                observed_at = timestamp(started_day, rng.uniform(0.0, 12.0))
                session = add_node(
                    NodeType.SESSION,
                    f"session:{agent.node_id.rsplit(':', 1)[-1]}:{session_index}",
                    {
                        "authentication_strength": round(
                            rng.uniform(0.3, 1.0), 4
                        ),
                        "duration_minutes": duration_minutes,
                        "unusual_hours": rng.random() < 0.18,
                    },
                    observed_at,
                )
                sessions.append(session)
                session_agents[session.node_id] = agent
                add_edge(
                    EdgeType.SESSION_OWNERSHIP,
                    agent,
                    session,
                    {"frequency": rng.randint(1, 6)},
                    observed_at,
                )
                privileged = float(agent.attributes["privilege_level"])
                access_count = rng.randint(1, 4)
                for resource in rng.sample(
                    resources, k=min(access_count, len(resources))
                ):
                    classification = CLASSIFICATION_SCORE[
                        str(resource.attributes["classification"])
                    ]
                    denial_probability = max(
                        0.0,
                        min(0.85, 0.15 + 0.55 * classification - 0.35 * privileged),
                    )
                    access_at = min(
                        timestamp(
                            started_day,
                            rng.uniform(0.0, max(0.1, duration_minutes / 60.0)),
                        ),
                        start + timedelta(days=duration - 0.01),
                    )
                    access_at = min(
                        timestamp(
                            started_day,
                            rng.uniform(0.0, max(0.1, duration_minutes / 60.0)),
                        ),
                        start + timedelta(days=duration - 0.01),
                    )
                    if active_seed(agent.node_id, access_at):
                        denial_probability = min(0.92, denial_probability + 0.40)
                    authorized = rng.random() >= denial_probability
                    add_edge(
                        EdgeType.RESOURCE_ACCESS,
                        session,
                        resource,
                        {
                            "authorized": bool(authorized),
                            "frequency": rng.randint(1, 3),
                        },
                        access_at,
                    )

        # Security events are safe synthetic categories, not attack payloads.
        event_categories = tuple(EVENT_CATEGORY_SCORE)
        event_counter = 0
        for session in sessions:
            agent = session_agents[session.node_id]
            event_at = session.observed_at + timedelta(
                minutes=rng.randint(0, 120)
            )
            if event_at >= start + timedelta(days=duration):
                event_at = start + timedelta(days=duration - 0.01)
            elevated = active_seed(agent.node_id, event_at)
            if rng.random() >= (0.70 if elevated else 0.28):
                continue
            category = rng.choice(event_categories)
            severity = round(
                max(
                    0.0,
                    min(
                        1.0,
                        EVENT_CATEGORY_SCORE[category]
                        + rng.uniform(-0.15, 0.15)
                        + (0.25 if elevated else 0.0),
                    ),
                ),
                4,
            )
            event_counter += 1
            event = add_node(
                NodeType.SECURITY_EVENT,
                f"event:{event_counter:03d}",
                {"severity": severity, "category": category},
                event_at,
            )
            add_edge(
                EdgeType.SECURITY_EVENT_ASSOCIATION,
                event,
                session,
                {"association_strength": round(rng.uniform(0.5, 1.0), 4)},
                event_at,
            )
            add_edge(
                EdgeType.SECURITY_EVENT_ASSOCIATION,
                event,
                agent,
                {"association_strength": round(rng.uniform(0.4, 0.95), 4)},
                event_at,
            )
            if rng.random() < 0.5:
                add_edge(
                    EdgeType.SECURITY_EVENT_ASSOCIATION,
                    event,
                    rng.choice(tools),
                    {"association_strength": round(rng.uniform(0.3, 0.8), 4)},
                    event_at,
                )

        cutoffs = [
            start
            + timedelta(
                days=duration * index / self.config.snapshots_per_organization
            )
            for index in range(1, self.config.snapshots_per_organization + 1)
        ]
        snapshots: list[SyntheticSnapshot] = []
        for index, cutoff in enumerate(cutoffs, start=1):
            visible_nodes = {
                node.node_id: node
                for node in records
                if node.observed_at <= cutoff
            }
            visible_edges = {
                edge.edge_id: edge
                for edge in edges
                if edge.observed_at <= cutoff
                and edge.source_id in visible_nodes
                and edge.target_id in visible_nodes
            }
            graph = build_graph_from_records(
                organization_id=organization_id,
                snapshot_id=f"{organization_id}:snapshot:{index:02d}",
                cutoff=cutoff,
                nodes=visible_nodes.values(),
                edges=visible_edges.values(),
                metadata={
                    "source": SYNTHETIC_SOURCE,
                    "generator_version": self.config.generator_version,
                    "split": split,
                    "snapshot_index": index,
                },
            )
            labels, raw_risk, edge_risk, edge_raw = _synthetic_ground_truth(
                graph,
                seed_onsets=seed_onsets,
                seed=self.config.seed,
            )
            snapshots.append(
                SyntheticSnapshot(
                    organization_id=organization_id,
                    split=split,
                    snapshot_index=index,
                    graph=graph,
                    node_labels=labels,
                    node_raw_risk=raw_risk,
                    edge_risk=edge_risk,
                    edge_raw_risk=edge_raw,
                    active_seed_ids=tuple(
                        sorted(
                            node_id
                            for node_id, onset in seed_onsets.items()
                            if onset <= cutoff
                        )
                    ),
                )
            )
        return SyntheticOrganization(
            organization_id=organization_id,
            split=split,
            snapshots=tuple(snapshots),
        )


def _synthetic_ground_truth(
    graph: SecurityGraph,
    *,
    seed_onsets: Mapping[str, datetime],
    seed: int,
) -> tuple[
    dict[str, RiskLabel],
    dict[str, float],
    dict[str, bool],
    dict[str, float],
]:
    """Derive evaluation-only labels from a latent synthetic process.

    The model never receives these values. Risk partly propagates from latent
    seeds through visible relationships, which is what graph message passing can
    learn; intrinsic and observed-behaviour terms keep the task non-trivial.
    """
    nx_graph = graph.to_networkx()
    undirected = nx_graph.to_undirected(as_view=False)
    propagation: dict[str, float] = {node_id: 0.0 for node_id in graph.nodes}
    for seed_node, onset in seed_onsets.items():
        if seed_node not in propagation or onset > graph.cutoff:
            continue
        for node_id, distance in nx.single_source_shortest_path_length(
            undirected, seed_node, cutoff=2
        ).items():
            value = 0.95 * (0.62**distance)
            propagation[node_id] = max(propagation[node_id], value)
    unauthorized_counts = Counter()
    event_severity: dict[str, float] = {}
    event_association: dict[str, float] = {}
    for edge in graph.edges.values():
        if edge.edge_type is EdgeType.RESOURCE_ACCESS and not bool(
            edge.attributes.get("authorized", False)
        ):
            unauthorized_counts[edge.source_id] += 1
            unauthorized_counts[edge.target_id] += 1
        if edge.edge_type is EdgeType.SECURITY_EVENT_ASSOCIATION:
            strength = float(edge.attributes.get("association_strength", 0.0))
            for node_id in (edge.source_id, edge.target_id):
                event_association[node_id] = max(
                    event_association.get(node_id, 0.0), strength
                )
    for node in graph.nodes.values():
        if node.node_type is NodeType.SECURITY_EVENT:
            event_severity[node.node_id] = float(
                node.attributes.get("severity", 0.0)
            )
    raw: dict[str, float] = {}
    for node_id, node in graph.nodes.items():
        intrinsic_values = _node_intrinsic_values(node)
        intrinsic = sum(intrinsic_values) / max(1, len(intrinsic_values))
        degree = max(1, nx_graph.degree(node_id))
        behavior = min(
            1.0,
            0.55 * unauthorized_counts[node_id] / degree
            + 0.30 * event_association.get(node_id, 0.0)
            + 0.15 * event_severity.get(node_id, 0.0),
        )
        noise_rng = random.Random(stable_seed(seed, node_id, graph.snapshot_id))
        noise = noise_rng.uniform(0.0, 0.08)
        value = min(
            1.0,
            max(
                0.0,
                0.42 * intrinsic
                + 0.23 * behavior
                + 0.35 * propagation.get(node_id, 0.0)
                + noise,
            ),
        )
        raw[node_id] = round(value, 6)
    ordered_risk = sorted(raw.values())
    suspicious_threshold = _quantile(ordered_risk, 0.55)
    high_threshold = _quantile(ordered_risk, 0.85)
    labels: dict[str, RiskLabel] = {}
    for node_id, value in raw.items():
        if value >= high_threshold:
            labels[node_id] = "HIGH_RISK"
        elif value >= suspicious_threshold:
            labels[node_id] = "SUSPICIOUS"
        else:
            labels[node_id] = "BENIGN"
    edge_raw: dict[str, float] = {}
    for edge_id, edge in graph.edges.items():
        endpoints = max(raw.get(edge.source_id, 0.0), raw.get(edge.target_id, 0.0))
        unauthorized = (
            0.0
            if edge.edge_type is not EdgeType.RESOURCE_ACCESS
            or bool(edge.attributes.get("authorized", False))
            else 1.0
        )
        association = float(edge.attributes.get("association_strength", 0.0))
        edge_noise = random.Random(
            stable_seed(seed, edge_id, graph.snapshot_id)
        ).uniform(0.0, 0.05)
        edge_raw[edge_id] = round(
            min(
                1.0,
                max(
                    0.0,
                    0.55 * endpoints
                    + 0.25 * unauthorized
                    + 0.20 * association
                    + edge_noise,
                ),
            ),
            6,
        )
    edge_values = sorted(edge_raw.values())
    edge_threshold = _quantile(edge_values, 0.85)
    edge_risk = {
        edge_id: value >= edge_threshold
        for edge_id, value in edge_raw.items()
    }
    return labels, raw, edge_risk, edge_raw


def _quantile(sorted_values: Sequence[float], quantile: float) -> float:
    if not sorted_values:
        return 0.0
    index = min(
        len(sorted_values) - 1,
        max(0, round(quantile * (len(sorted_values) - 1))),
    )
    return float(sorted_values[index])


__all__ = [
    "ADVISORY_EFFECT",
    "ALLOWED_EDGE_ENDPOINTS",
    "EDGE_FEATURE_NAMES",
    "EDGE_TYPE_ORDER",
    "EVENT_CATEGORY_SCORE",
    "GRAPH_SCHEMA_VERSION",
    "INTRINSIC_NODE_FEATURES",
    "NODE_FEATURE_NAMES",
    "NODE_TYPE_ORDER",
    "RISK_LABELS",
    "FeatureSchema",
    "GraphBuilder",
    "GraphEdge",
    "GraphFeatureError",
    "GraphFeatureExtractor",
    "GraphFeatures",
    "GraphLeakageError",
    "GraphNode",
    "GraphSchemaError",
    "GraphStatistics",
    "GraphValidationIssue",
    "GraphValidationReport",
    "GraphVisualization",
    "NodeType",
    "RiskClass",
    "SecurityGraph",
    "SplitAudit",
    "SyntheticDatasetConfig",
    "SyntheticGraphDataset",
    "SyntheticGraphGenerator",
    "SyntheticOrganization",
    "SyntheticSnapshot",
    "TemporalGraphSequence",
    "VisualizationEdge",
    "VisualizationNode",
    "build_graph_from_records",
    "build_graph_visualization",
    "build_temporal_sequence",
    "compute_graph_statistics",
    "validate_graph",
]
