"""Leakage-safe graph neural models and hash-verified graph artifacts.

The module implements GCN, GAT and GraphSAGE node classifiers over synthetic
organizational graphs, a feature-only MLP baseline, temperature calibration,
artifact versioning and inference. Every prediction is advisory: no model can
grant, deny or change a permission.
"""
from __future__ import annotations

import itertools
import json
import math
import os
import platform
import random
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import numpy as np
import torch
from pydantic import BaseModel, ConfigDict, Field, model_validator
from torch import nn
from torch_geometric.data import Data
from torch_geometric.nn import GATConv, GCNConv, SAGEConv

from ml_engine.graph_intelligence.graph_builder import (
    ADVISORY_EFFECT,
    FeatureSchema,
    GraphFeatureExtractor,
    SecurityGraph,
    SyntheticSnapshot,
)
from ml_engine.training.schema import canonical_json, sha256_bytes

CLASS_ORDER: tuple[str, ...] = ("BENIGN", "SUSPICIOUS", "HIGH_RISK")
CLASS_TO_INDEX: dict[str, int] = {
    label: index for index, label in enumerate(CLASS_ORDER)
}
INDEX_TO_CLASS: dict[int, str] = {
    index: label for label, index in CLASS_TO_INDEX.items()
}
ARTIFACT_SCHEMA_VERSION = "1.0.0"
MODEL_FORMAT = "torch-state-dict+json"
Architecture = Literal["gcn", "gat", "graphsage", "mlp"]
GnnArchitecture = Literal["gcn", "gat", "graphsage"]
FeatureMode = Literal["full", "intrinsic"]


class GraphModelError(ValueError):
    """A graph model, configuration or artifact is invalid."""


class GraphArtifactError(ValueError):
    """A graph artifact is missing, corrupt or unsafe to load."""


def _clip(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


class GraphModelConfig(BaseModel):
    """Pre-registered model and training configuration."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str = Field(min_length=1, max_length=96)
    architecture: GnnArchitecture
    feature_mode: FeatureMode = "full"
    hidden_channels: int = Field(default=64, ge=8, le=512)
    num_layers: int = Field(default=2, ge=1, le=6)
    dropout: float = Field(default=0.30, ge=0.0, le=0.9)
    learning_rate: float = Field(default=0.005, gt=0.0, le=1.0)
    weight_decay: float = Field(default=5e-4, ge=0.0, le=1.0)
    epochs: int = Field(default=140, ge=1, le=5000)
    patience: int = Field(default=25, ge=1, le=1000)
    seed: int = Field(default=20261201, ge=0)
    gat_heads: int = Field(default=4, ge=1, le=16)
    balanced_class_weights: bool = True
    min_confidence: float = Field(default=0.45, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _validate_config(self) -> GraphModelConfig:
        if self.hidden_channels % self.gat_heads != 0:
            raise ValueError("hidden_channels must be divisible by gat_heads")
        return self

    def fingerprint(self) -> str:
        return sha256_bytes(canonical_json(self.model_dump(mode="json")))


class FeatureOnlyMlpConfig(BaseModel):
    """Configuration for the non-graph baseline."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str = "non-graph-mlp"
    hidden_channels: int = Field(default=64, ge=8, le=512)
    num_layers: int = Field(default=2, ge=1, le=6)
    dropout: float = Field(default=0.30, ge=0.0, le=0.9)
    learning_rate: float = Field(default=0.005, gt=0.0, le=1.0)
    weight_decay: float = Field(default=5e-4, ge=0.0, le=1.0)
    epochs: int = Field(default=140, ge=1, le=5000)
    patience: int = Field(default=25, ge=1, le=1000)
    seed: int = Field(default=20261201, ge=0)
    balanced_class_weights: bool = True
    min_confidence: float = Field(default=0.45, ge=0.0, le=1.0)


class GraphNodeClassifier(nn.Module):
    """One GCN, GAT or GraphSAGE node-classification encoder."""

    def __init__(
        self,
        *,
        input_dim: int,
        edge_dim: int,
        config: GraphModelConfig,
        num_classes: int = len(CLASS_ORDER),
    ) -> None:
        super().__init__()
        if input_dim <= 0:
            raise GraphModelError("input_dim must be positive")
        self.config = config
        self.input_dim = input_dim
        self.edge_dim = edge_dim
        self.num_classes = num_classes
        convolutions: list[nn.Module] = []
        for layer in range(config.num_layers):
            in_channels = input_dim if layer == 0 else config.hidden_channels
            if config.architecture == "gcn":
                convolutions.append(
                    GCNConv(in_channels, config.hidden_channels)
                )
            elif config.architecture == "gat":
                convolutions.append(
                    GATConv(
                        in_channels,
                        config.hidden_channels // config.gat_heads,
                        heads=config.gat_heads,
                        concat=True,
                        dropout=config.dropout,
                        edge_dim=edge_dim,
                    )
                )
            else:
                # PyG's SAGEConv has no edge-attribute channel; GraphSAGE uses
                # node and neighbourhood features only. Edge attributes are
                # consumed by GAT, and all three models see identical nodes.
                convolutions.append(
                    SAGEConv(in_channels, config.hidden_channels)
                )
        self.convolutions = nn.ModuleList(convolutions)
        self.norm = nn.LayerNorm(config.hidden_channels)
        self.dropout = nn.Dropout(config.dropout)
        self.head = nn.Linear(config.hidden_channels, num_classes)

    def forward(self, data: Data) -> torch.Tensor:
        x = data.x
        for convolutions in self.convolutions:
            if self.config.architecture == "gat":
                x = convolutions(x, data.edge_index, data.edge_attr)
            else:
                x = convolutions(x, data.edge_index)
            x = self.norm(x)
            x = torch.relu(x)
            x = self.dropout(x)
        return self.head(x)

    def embed(self, data: Data) -> torch.Tensor:
        x = data.x
        for convolutions in self.convolutions:
            if self.config.architecture == "gat":
                x = convolutions(x, data.edge_index, data.edge_attr)
            else:
                x = convolutions(x, data.edge_index)
            x = self.norm(x)
            x = torch.relu(x)
        return x


class FeatureOnlyMlp(nn.Module):
    """Non-graph baseline that sees no edges or neighbor attributes."""

    def __init__(
        self,
        *,
        input_dim: int,
        config: FeatureOnlyMlpConfig,
        num_classes: int = len(CLASS_ORDER),
    ) -> None:
        super().__init__()
        layers: list[nn.Module] = []
        in_channels = input_dim
        for _ in range(config.num_layers):
            layers.extend(
                [
                    nn.Linear(in_channels, config.hidden_channels),
                    nn.LayerNorm(config.hidden_channels),
                    nn.ReLU(),
                    nn.Dropout(config.dropout),
                ]
            )
            in_channels = config.hidden_channels
        layers.append(nn.Linear(in_channels, num_classes))
        self.network = nn.Sequential(*layers)
        self.config = config

    def forward(self, data: Data | torch.Tensor) -> torch.Tensor:
        x = data.x if isinstance(data, Data) else data
        return self.network(x)


class GraphTensorBuilder:
    """Convert label-free snapshots plus separate labels into PyG ``Data``."""

    def __init__(self, extractor: GraphFeatureExtractor) -> None:
        self.extractor = extractor

    def build(
        self,
        graph: SecurityGraph,
        *,
        node_labels: Mapping[str, str] | None = None,
        edge_flags: Mapping[str, bool] | None = None,
        add_reverse_edges: bool = True,
    ) -> Data:
        features = self.extractor.transform(graph)
        node_ids = features.node_ids
        index = {node_id: position for position, node_id in enumerate(node_ids)}
        x = torch.as_tensor(features.node_matrix, dtype=torch.float32)
        if graph.edges:
            edge_ids = features.edge_ids
            sources = [index[graph.edges[edge_id].source_id] for edge_id in edge_ids]
            targets = [index[graph.edges[edge_id].target_id] for edge_id in edge_ids]
            edge_index = torch.tensor(
                [sources, targets], dtype=torch.long
            )
            edge_attr = torch.as_tensor(
                features.edge_matrix, dtype=torch.float32
            )
        else:
            edge_ids = ()
            edge_index = torch.empty((2, 0), dtype=torch.long)
            edge_attr = torch.empty(
                (0, self.extractor.edge_dim), dtype=torch.float32
            )
        if add_reverse_edges and edge_index.shape[1]:
            reverse_index = edge_index.flip(0)
            reverse_attr = edge_attr.clone()
            if self.extractor.edge_dim:
                name_index = self.extractor.edge_feature_names.index("is_reverse")
                mean = self.extractor.schema.edge_mean[name_index]
                std = self.extractor.schema.edge_std[name_index]
                reverse_attr[:, name_index] = _clip((1.0 - mean) / std, -8.0, 8.0)
            edge_index = torch.cat([edge_index, reverse_index], dim=1)
            edge_attr = torch.cat([edge_attr, reverse_attr], dim=0)
        data = Data(x=x, edge_index=edge_index, edge_attr=edge_attr)
        data.node_ids = list(node_ids)
        data.edge_ids = list(edge_ids)
        data.graph_signature = graph.signature()
        if node_labels is not None:
            unknown = set(node_labels) - set(node_ids)
            if unknown:
                raise GraphModelError(
                    f"labels reference {len(unknown)} nodes outside the graph"
                )
            y = torch.full((len(node_ids),), -1, dtype=torch.long)
            for node_id, label in node_labels.items():
                if label not in CLASS_TO_INDEX:
                    raise GraphModelError(f"unknown class label {label!r}")
                y[index[node_id]] = CLASS_TO_INDEX[label]
            data.y = y
        if edge_flags is not None:
            edge_y = torch.full((len(edge_ids),), -1, dtype=torch.long)
            for position, edge_id in enumerate(edge_ids):
                if edge_id in edge_flags:
                    edge_y[position] = int(bool(edge_flags[edge_id]))
            data.edge_y = edge_y
        return data


@dataclass(frozen=True)
class LabeledGraph:
    """A graph with evaluation-only labels kept outside the graph object."""

    graph: SecurityGraph
    node_labels: Mapping[str, str]
    edge_flags: Mapping[str, bool] = field(default_factory=dict)

    @classmethod
    def from_synthetic(cls, snapshot: SyntheticSnapshot) -> LabeledGraph:
        return cls(
            graph=snapshot.graph,
            node_labels=dict(snapshot.node_labels),
            edge_flags=dict(snapshot.edge_risk),
        )


@dataclass
class GraphTrainingResult:
    """In-memory training output before artifact persistence."""

    model: nn.Module
    config: GraphModelConfig | FeatureOnlyMlpConfig
    extractor: GraphFeatureExtractor
    calibration: TemperatureCalibration
    history: tuple[dict[str, Any], ...]
    validation_metrics: dict[str, Any]
    training_metrics: dict[str, Any]
    best_epoch: int
    training_seconds: float
    class_weights: tuple[float, ...]


class TemperatureCalibration(BaseModel):
    """Temperature scaling fit on validation logits only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    temperature: float = Field(default=1.0, gt=0.0)
    status: Literal["fitted", "insufficient_data"] = "fitted"
    n_samples: int = Field(default=0, ge=0)
    nll_before: float | None = None
    nll_after: float | None = None


def softmax(logits: np.ndarray) -> np.ndarray:
    values = np.asarray(logits, dtype=np.float64)
    values = values - values.max(axis=1, keepdims=True)
    exponent = np.exp(values)
    return exponent / exponent.sum(axis=1, keepdims=True)


def fit_temperature(
    logits: np.ndarray, labels: Sequence[int] | np.ndarray
) -> TemperatureCalibration:
    """Fit one positive temperature by bounded grid search on validation NLL."""
    values = np.asarray(logits, dtype=np.float64)
    target = np.asarray(labels, dtype=np.int64)
    if values.ndim != 2 or target.ndim != 1 or values.shape[0] != target.shape[0]:
        raise GraphModelError("logits and labels must be aligned matrices")
    if values.shape[0] < 2 or len(np.unique(target)) < 2:
        return TemperatureCalibration(status="insufficient_data")
    nll_before = _nll(values, target, 1.0)
    candidates = np.exp(np.linspace(math.log(0.05), math.log(20.0), 400))
    scores = np.asarray([_nll(values, target, float(t)) for t in candidates])
    best_index = int(np.argmin(scores))
    best_temperature = float(candidates[best_index])
    best_nll = float(scores[best_index])
    if best_nll > nll_before:
        best_temperature = 1.0
        best_nll = nll_before
    return TemperatureCalibration(
        temperature=round(best_temperature, 6),
        status="fitted",
        n_samples=int(values.shape[0]),
        nll_before=round(float(nll_before), 6),
        nll_after=round(float(best_nll), 6),
    )


def _nll(logits: np.ndarray, labels: np.ndarray, temperature: float) -> float:
    probabilities = softmax(logits / temperature)
    selected = probabilities[np.arange(len(labels)), labels]
    return float(-np.mean(np.log(np.clip(selected, 1e-12, 1.0))))


def calibrate(logits: np.ndarray, calibration: TemperatureCalibration) -> np.ndarray:
    temperature = calibration.temperature if calibration.status == "fitted" else 1.0
    return softmax(np.asarray(logits, dtype=np.float64) / temperature)


def _rank(values: np.ndarray) -> np.ndarray:
    order = np.argsort(values, kind="mergesort")
    ranks = np.empty(len(values), dtype=np.float64)
    ranks[order] = np.arange(1, len(values) + 1, dtype=np.float64)
    return ranks


def binary_auroc(labels: Sequence[bool] | np.ndarray, scores: Sequence[float] | np.ndarray) -> float | None:
    """Rank-based AUROC without optional dependencies."""
    binary = np.asarray(labels, dtype=bool)
    values = np.asarray(scores, dtype=np.float64)
    if binary.shape != values.shape or len(binary) == 0:
        raise GraphModelError("labels and scores must be aligned")
    positives = int(binary.sum())
    negatives = int(len(binary) - positives)
    if positives == 0 or negatives == 0:
        return None
    ranks = _rank(values)
    positive_rank_sum = float(ranks[binary].sum())
    return (positive_rank_sum - positives * (positives + 1) / 2) / (
        positives * negatives
    )


def expected_calibration_error(
    probabilities: np.ndarray,
    labels: np.ndarray,
    *,
    bins: int = 10,
) -> float:
    confidence = probabilities.max(axis=1)
    predictions = probabilities.argmax(axis=1)
    correct = predictions == labels
    boundaries = np.linspace(0.0, 1.0, bins + 1)
    error = 0.0
    for lower, upper in itertools.pairwise(boundaries):
        mask = (confidence > lower) & (confidence <= upper)
        if not np.any(mask):
            continue
        error += float(np.mean(mask)) * abs(
            float(correct[mask].mean()) - float(confidence[mask].mean())
        )
    return error


def classification_metrics(
    probabilities: Sequence[Sequence[float]] | np.ndarray,
    labels: Sequence[int] | np.ndarray,
) -> dict[str, Any]:
    """Closed-set metrics plus an advisory HIGH_RISK ranking score."""
    values = np.asarray(probabilities, dtype=np.float64)
    target = np.asarray(labels, dtype=np.int64)
    if values.ndim != 2 or values.shape[1] != len(CLASS_ORDER):
        raise GraphModelError("probabilities must have one column per class")
    if values.shape[0] != target.shape[0]:
        raise GraphModelError("probabilities and labels differ in length")
    if len(target) == 0:
        raise GraphModelError("at least one prediction is required")
    predicted = values.argmax(axis=1)
    accuracy = float(np.mean(predicted == target))
    confusion = np.zeros(
        (len(CLASS_ORDER), len(CLASS_ORDER)), dtype=np.int64
    )
    for truth, prediction in zip(target, predicted, strict=True):
        confusion[int(truth), int(prediction)] += 1
    per_class: dict[str, dict[str, float | int]] = {}
    f1_values: list[float] = []
    recalls: list[float] = []
    for index, name in enumerate(CLASS_ORDER):
        true_positive = int(confusion[index, index])
        false_positive = int(confusion[:, index].sum() - true_positive)
        false_negative = int(confusion[index, :].sum() - true_positive)
        precision = (
            true_positive / (true_positive + false_positive)
            if true_positive + false_positive
            else 0.0
        )
        recall = (
            true_positive / (true_positive + false_negative)
            if true_positive + false_negative
            else 0.0
        )
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        per_class[name] = {
            "precision": precision,
            "recall": recall,
            "f1": f1,
            "support": int(confusion[index, :].sum()),
        }
        f1_values.append(f1)
        recalls.append(recall)
    risk_score = values[:, 1] * 0.5 + values[:, 2]
    high_risk = target == CLASS_TO_INDEX["HIGH_RISK"]
    false_benign = int(
        np.sum((predicted == CLASS_TO_INDEX["BENIGN"]) & high_risk)
    )
    log_loss = float(
        -np.mean(
            np.log(
                np.clip(
                    values[np.arange(len(target)), target],
                    1e-12,
                    1.0,
                )
            )
        )
    )
    return {
        "accuracy": accuracy,
        "macro_f1": float(np.mean(f1_values)),
        "balanced_accuracy": float(np.mean(recalls)),
        "per_class": per_class,
        "confusion_matrix": confusion.tolist(),
        "log_loss": log_loss,
        "ece": expected_calibration_error(values, target),
        "high_risk_auroc": binary_auroc(high_risk, risk_score),
        "false_benign_on_high_risk": false_benign,
        "mean_confidence": float(values.max(axis=1).mean()),
        "support": len(target),
        "risk_score": risk_score,
        "predicted": predicted,
    }


def _class_weights(labels: Sequence[int]) -> tuple[float, ...]:
    counts = Counter(int(value) for value in labels)
    total = sum(counts.values())
    weights: list[float] = []
    for index in range(len(CLASS_ORDER)):
        count = counts.get(index, 0)
        weights.append(total / (len(CLASS_ORDER) * count) if count else 1.0)
    return tuple(weights)


def _seed_everything(seed: int) -> random.Random:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    return random.Random(seed)


def _state_dict_copy(model: nn.Module) -> dict[str, torch.Tensor]:
    return {
        name: value.detach().clone()
        for name, value in model.state_dict().items()
    }


def _predict_logits(
    model: nn.Module,
    samples: Sequence[Data],
) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    logits_rows: list[np.ndarray] = []
    label_rows: list[np.ndarray] = []
    with torch.no_grad():
        for data in samples:
            logits = model(data)
            logits_rows.append(logits.detach().cpu().numpy())
            label_rows.append(data.y.detach().cpu().numpy())
    return np.concatenate(logits_rows), np.concatenate(label_rows)


class GraphTrainer:
    """Train graph or feature-only models with validation-only selection."""

    def __init__(
        self,
        config: GraphModelConfig | FeatureOnlyMlpConfig,
        *,
        feature_extractor: GraphFeatureExtractor | None = None,
    ) -> None:
        self.config = config
        self.feature_extractor = feature_extractor

    def fit(
        self,
        training: Sequence[LabeledGraph],
        validation: Sequence[LabeledGraph],
    ) -> GraphTrainingResult:
        if not training or not validation:
            raise GraphModelError("training and validation graphs are required")
        for sample in (*training, *validation):
            if not sample.graph.synthetic:
                raise GraphModelError("graph training is synthetic-only")
        if self.feature_extractor is None:
            mode = getattr(self.config, "feature_mode", "intrinsic")
            self.feature_extractor = GraphFeatureExtractor.fit(
                [sample.graph for sample in training],
                mode=mode,
            )
        extractor = self.feature_extractor
        builder = GraphTensorBuilder(extractor)
        train_data = [
            builder.build(
                sample.graph,
                node_labels=sample.node_labels,
                edge_flags=sample.edge_flags,
            )
            for sample in training
        ]
        validation_data = [
            builder.build(
                sample.graph,
                node_labels=sample.node_labels,
                edge_flags=sample.edge_flags,
            )
            for sample in validation
        ]
        train_labels = np.concatenate(
            [data.y.numpy() for data in train_data]
        )
        if np.any(train_labels < 0):
            raise GraphModelError("every training node requires a label")
        weights = (
            _class_weights(train_labels)
            if self.config.balanced_class_weights
            else tuple(1.0 for _ in CLASS_ORDER)
        )
        rng = _seed_everything(self.config.seed)
        if isinstance(self.config, GraphModelConfig):
            model: nn.Module = GraphNodeClassifier(
                input_dim=extractor.node_dim,
                edge_dim=extractor.edge_dim,
                config=self.config,
            )
        else:
            model = FeatureOnlyMlp(
                input_dim=extractor.node_dim,
                config=self.config,
            )
        optimizer = torch.optim.AdamW(
            model.parameters(),
            lr=self.config.learning_rate,
            weight_decay=self.config.weight_decay,
        )
        class_tensor = torch.tensor(weights, dtype=torch.float32)
        best_state: dict[str, torch.Tensor] | None = None
        best_epoch = 0
        best_f1 = -1.0
        best_loss = math.inf
        stale = 0
        history: list[dict[str, Any]] = []
        started = time.perf_counter()
        for epoch in range(1, self.config.epochs + 1):
            model.train()
            optimizer.zero_grad()
            order = list(range(len(train_data)))
            rng.shuffle(order)
            total_loss = 0.0
            for index in order:
                logits = model(train_data[index])
                loss = nn.functional.cross_entropy(
                    logits, train_data[index].y, weight=class_tensor
                )
                total_loss += float(loss.detach())
                loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=5.0)
            optimizer.step()
            validation_logits, validation_labels = _predict_logits(
                model, validation_data
            )
            validation_probabilities = softmax(validation_logits)
            validation_metrics = classification_metrics(
                validation_probabilities, validation_labels
            )
            validation_loss = float(
                -np.mean(
                    np.log(
                        np.clip(
                            validation_probabilities[
                                np.arange(len(validation_labels)),
                                validation_labels,
                            ],
                            1e-12,
                            1.0,
                        )
                    )
                )
            )
            history.append(
                {
                    "epoch": epoch,
                    "train_loss": total_loss / max(1, len(train_data)),
                    "validation_f1": validation_metrics["macro_f1"],
                    "validation_loss": validation_loss,
                }
            )
            improved = (
                validation_metrics["macro_f1"] > best_f1 + 1e-8
                or (
                    abs(
                        validation_metrics["macro_f1"] - best_f1
                    )
                    <= 1e-8
                    and validation_loss < best_loss - 1e-8
                )
            )
            if improved:
                best_f1 = float(validation_metrics["macro_f1"])
                best_loss = validation_loss
                best_epoch = epoch
                best_state = _state_dict_copy(model)
                stale = 0
            else:
                stale += 1
                if stale >= self.config.patience:
                    break
        training_seconds = time.perf_counter() - started
        if best_state is None:
            raise GraphModelError("training produced no model state")
        model.load_state_dict(best_state)
        validation_logits, validation_labels = _predict_logits(
            model, validation_data
        )
        calibration = fit_temperature(validation_logits, validation_labels)
        validation_probabilities = calibrate(validation_logits, calibration)
        validation_metrics = classification_metrics(
            validation_probabilities, validation_labels
        )
        train_logits, train_labels = _predict_logits(model, train_data)
        training_metrics = classification_metrics(
            calibrate(train_logits, calibration), train_labels
        )
        return GraphTrainingResult(
            model=model,
            config=self.config,
            extractor=extractor,
            calibration=calibration,
            history=tuple(history),
            validation_metrics=validation_metrics,
            training_metrics=training_metrics,
            best_epoch=best_epoch,
            training_seconds=training_seconds,
            class_weights=weights,
        )


@dataclass
class LoadedGraphArtifact:
    """Verified artifact contents ready for inference."""

    directory: Path
    manifest: GraphArtifactManifest
    model: nn.Module
    extractor: GraphFeatureExtractor
    calibration: TemperatureCalibration


class GraphArtifactManifest(BaseModel):
    """Hash-verified graph model card and reproducibility record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_schema_version: str = ARTIFACT_SCHEMA_VERSION
    safe_format: str = MODEL_FORMAT
    model_id: str
    model_version: str
    architecture: str
    config: dict[str, Any]
    feature_schema: FeatureSchema
    classes: tuple[str, ...] = CLASS_ORDER
    calibration: TemperatureCalibration
    validation_metrics: dict[str, Any]
    training_summary: dict[str, Any]
    dataset_summary: dict[str, Any]
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    environment: dict[str, str]
    files: tuple[str, ...]
    weights_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    artifact_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT
    intended_use: str = (
        "Experimental advisory graph-risk triage inside SentinelAI X."
    )
    out_of_scope: tuple[str, ...] = (
        "Granting, denying or modifying permissions.",
        "Replacing gateway authorization or human approval.",
        "Mapping or inferring real organizations, identities or networks.",
        "Claiming production detection performance from synthetic graphs.",
    )
    limitations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_manifest(self) -> GraphArtifactManifest:
        if not self.advisory_only or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("graph artifacts are advisory only")
        if self.classes != CLASS_ORDER:
            raise ValueError("unexpected class order")
        expected_mode = self.config.get("feature_mode", "intrinsic")
        if self.feature_schema.mode != expected_mode:
            raise ValueError("feature schema mode and config differ")
        return self

    def identity_payload(self) -> dict[str, Any]:
        return {
            "artifact_schema_version": self.artifact_schema_version,
            "safe_format": self.safe_format,
            "model_id": self.model_id,
            "model_version": self.model_version,
            "architecture": self.architecture,
            "config": self.config,
            "feature_schema": self.feature_schema.model_dump(mode="json"),
            "classes": self.classes,
            "calibration": self.calibration.model_dump(mode="json"),
            "validation_metrics": _metrics_for_hash(self.validation_metrics),
            "training_summary": self.training_summary,
            "dataset_summary": self.dataset_summary,
            "environment": self.environment,
            "weights_hash": self.weights_hash,
        }

    def compute_artifact_hash(self) -> str:
        return sha256_bytes(canonical_json(self.identity_payload()))

    def to_markdown(self) -> str:
        metrics = self.validation_metrics
        lines = [
            f"# Graph model card: {self.model_id} v{self.model_version}",
            "",
            (
                "**Advisory research only.** This model cannot grant, deny or "
                "change a permission."
            ),
            "",
            f"- Architecture: `{self.architecture}`",
            f"- Artifact hash: `{self.artifact_hash}`",
            f"- Weights hash: `{self.weights_hash}`",
            f"- Classes: {', '.join(self.classes)}",
            f"- Feature mode: `{self.feature_schema.mode}`",
            f"- Validation macro-F1: {metrics.get('macro_f1')}",
            f"- Validation accuracy: {metrics.get('accuracy')}",
            f"- Calibration temperature: {self.calibration.temperature}",
            "- Dataset: synthetic organizational graphs only",
            "",
            "## Out of scope",
            "",
            *[f"- {item}" for item in self.out_of_scope],
            "",
            "## Limitations",
            "",
            *[f"- {item}" for item in self.limitations],
            "",
        ]
        return "\n".join(lines)


def _metrics_for_hash(metrics: Mapping[str, Any]) -> dict[str, Any]:
    """Strip run-specific vectors before hashing a manifest."""
    return {
        key: value
        for key, value in metrics.items()
        if key not in {"risk_score", "predicted"}
    }


def _environment() -> dict[str, str]:
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "torch": torch.__version__,
        "numpy": np.__version__,
    }


def save_graph_artifact(
    directory: str | Path,
    result: GraphTrainingResult,
    *,
    model_id: str,
    model_version: str,
    dataset_summary: Mapping[str, Any],
    limitations: Sequence[str],
) -> GraphArtifactManifest:
    """Persist a state dict, manifest, checksums and model card."""
    target = Path(directory)
    if target.exists() and any(target.iterdir()):
        raise GraphArtifactError("artifact directory must be empty or absent")
    target.mkdir(parents=True, exist_ok=True)
    weights_path = target / "model.pt"
    torch.save(result.model.state_dict(), weights_path)
    weights_hash = sha256_bytes(weights_path.read_bytes())
    architecture = (
        result.config.architecture
        if isinstance(result.config, GraphModelConfig)
        else "mlp"
    )
    config = result.config.model_dump(mode="json")
    manifest = GraphArtifactManifest(
        model_id=model_id,
        model_version=model_version,
        architecture=architecture,
        config=config,
        feature_schema=result.extractor.schema,
        calibration=result.calibration,
        validation_metrics=_metrics_for_hash(result.validation_metrics),
        training_summary={
            "best_epoch": result.best_epoch,
            "epochs_run": len(result.history),
            "training_seconds": round(result.training_seconds, 3),
            "class_weights": list(result.class_weights),
            "history": list(result.history),
        },
        dataset_summary=dict(dataset_summary),
        environment=_environment(),
        files=("model.pt", "manifest.json", "model_card.md", "checksums.json"),
        weights_hash=weights_hash,
        artifact_hash="sha256:" + "0" * 64,
        limitations=tuple(limitations),
    )
    manifest = manifest.model_copy(
        update={"artifact_hash": manifest.compute_artifact_hash()}
    )
    (target / "manifest.json").write_text(
        json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=True),
        encoding="utf-8",
    )
    (target / "model_card.md").write_text(
        manifest.to_markdown(), encoding="utf-8"
    )
    checksums = {
        "model.pt": weights_hash,
        "manifest.json": sha256_bytes(
            (target / "manifest.json").read_bytes()
        ),
        "model_card.md": sha256_bytes(
            (target / "model_card.md").read_bytes()
        ),
    }
    (target / "checksums.json").write_text(
        json.dumps(checksums, indent=2, sort_keys=True), encoding="utf-8"
    )
    return manifest


def verify_graph_artifact(
    directory: str | Path,
    *,
    expected_artifact_hash: str | None = None,
) -> dict[str, Any]:
    """Verify checksums and the advisory boundary without loading weights."""
    target = Path(directory)
    issues: list[str] = []
    manifest_path = target / "manifest.json"
    weights_path = target / "model.pt"
    checksums_path = target / "checksums.json"
    for path in (manifest_path, weights_path, checksums_path):
        if not path.exists():
            issues.append(f"missing {path.name}")
    if issues:
        return {"valid": False, "issues": issues, "artifact_hash": None}
    manifest = GraphArtifactManifest.model_validate_json(
        manifest_path.read_text(encoding="utf-8")
    )
    weights_hash = sha256_bytes(weights_path.read_bytes())
    if weights_hash != manifest.weights_hash:
        issues.append("weights hash mismatch")
    expected = manifest.compute_artifact_hash()
    if expected != manifest.artifact_hash:
        issues.append("artifact hash mismatch")
    if expected_artifact_hash is not None and expected_artifact_hash != expected:
        issues.append("artifact does not match the expected hash")
    checksums = json.loads(checksums_path.read_text(encoding="utf-8"))
    for name, value in checksums.items():
        path = target / name
        if not path.exists():
            issues.append(f"checksum references missing {name}")
            continue
        if sha256_bytes(path.read_bytes()) != value:
            issues.append(f"checksum mismatch for {name}")
    if not manifest.advisory_only:
        issues.append("artifact is not advisory-only")
    if manifest.authorization_effect != ADVISORY_EFFECT:
        issues.append("artifact claims an authorization effect")
    return {
        "valid": not issues,
        "issues": issues,
        "artifact_hash": expected,
        "manifest": manifest,
    }


def load_graph_artifact(
    directory: str | Path,
    *,
    expected_artifact_hash: str | None = None,
) -> LoadedGraphArtifact:
    """Load weights with ``weights_only=True`` after hash verification."""
    target = Path(directory)
    verification = verify_graph_artifact(
        target, expected_artifact_hash=expected_artifact_hash
    )
    if not verification["valid"]:
        raise GraphArtifactError(
            "artifact verification failed: "
            + "; ".join(verification["issues"])
        )
    manifest: GraphArtifactManifest = verification["manifest"]
    extractor = GraphFeatureExtractor.from_schema(manifest.feature_schema)
    if manifest.architecture == "mlp":
        config = FeatureOnlyMlpConfig.model_validate(manifest.config)
        model: nn.Module = FeatureOnlyMlp(
            input_dim=extractor.node_dim,
            config=config,
        )
    else:
        config = GraphModelConfig.model_validate(manifest.config)
        model = GraphNodeClassifier(
            input_dim=extractor.node_dim,
            edge_dim=extractor.edge_dim,
            config=config,
        )
    state = torch.load(
        target / "model.pt", map_location="cpu", weights_only=True
    )
    if not isinstance(state, dict):
        raise GraphArtifactError("model state is not a state dictionary")
    model.load_state_dict(state)
    model.eval()
    return LoadedGraphArtifact(
        directory=target,
        manifest=manifest,
        model=model,
        extractor=extractor,
        calibration=manifest.calibration,
    )


class GraphModelRegistryEntry(BaseModel):
    """One immutable model registration record."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    model_version: str
    artifact_hash: str
    architecture: str
    artifact_path: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    validation_macro_f1: float | None = None
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT


class GraphRegistryConflict(RuntimeError):
    """The same model version is already registered with another hash."""


class GraphModelRegistry:
    """Small local registry with immutable version/hash conflict checks."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.entries: list[GraphModelRegistryEntry] = []
        if self.path.exists():
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            self.entries = [
                GraphModelRegistryEntry.model_validate(item)
                for item in payload.get("entries", [])
            ]

    def register(
        self, entry: GraphModelRegistryEntry
    ) -> GraphModelRegistryEntry:
        for existing in self.entries:
            if (
                existing.model_id == entry.model_id
                and existing.model_version == entry.model_version
            ):
                if existing.artifact_hash != entry.artifact_hash:
                    raise GraphRegistryConflict(
                        f"{entry.model_id} v{entry.model_version} already has "
                        f"hash {existing.artifact_hash}"
                    )
                return existing
        self.entries.append(entry)
        self._write()
        return entry

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "1.0.0",
            "entries": [
                entry.model_dump(mode="json") for entry in self.entries
            ],
        }
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
        )
        os.replace(temporary, self.path)


class GraphPrediction(BaseModel):
    """Node probabilities from a verified graph artifact."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model_id: str
    model_version: str
    artifact_hash: str
    node_ids: tuple[str, ...]
    probabilities: tuple[tuple[float, ...], ...]
    labels: tuple[str, ...]
    confidence: tuple[float, ...]
    risk_scores: tuple[float, ...]
    advisory_only: bool = True
    authorization_effect: str = ADVISORY_EFFECT

    @model_validator(mode="after")
    def _advisory_only(self) -> GraphPrediction:
        if not self.advisory_only or self.authorization_effect != ADVISORY_EFFECT:
            raise ValueError("graph predictions are advisory only")
        return self

    def by_node(self) -> dict[str, dict[str, Any]]:
        return {
            node_id: {
                "probabilities": self.probabilities[index],
                "label": self.labels[index],
                "confidence": self.confidence[index],
                "risk_score": self.risk_scores[index],
            }
            for index, node_id in enumerate(self.node_ids)
        }


def predict_training_result(
    result: GraphTrainingResult,
    graph: SecurityGraph,
    *,
    model_version: str = "in-memory",
) -> GraphPrediction:
    """Predict with an in-memory training result, for evaluation only."""
    if not graph.synthetic:
        raise GraphModelError("graph inference is synthetic-only")
    data = GraphTensorBuilder(result.extractor).build(graph)
    result.model.eval()
    with torch.no_grad():
        logits = result.model(data).cpu().numpy()
    probabilities = calibrate(logits, result.calibration)
    indices = probabilities.argmax(axis=1)
    return GraphPrediction(
        model_id=result.config.model_id,
        model_version=model_version,
        artifact_hash="sha256:" + "0" * 64,
        node_ids=data.node_ids,
        probabilities=tuple(
            tuple(float(value) for value in row) for row in probabilities
        ),
        labels=tuple(INDEX_TO_CLASS[int(index)] for index in indices),
        confidence=tuple(float(value) for value in probabilities.max(axis=1)),
        risk_scores=tuple(
            float(row[1] * 0.5 + row[2]) for row in probabilities
        ),
    )


class GraphModelPredictor:
    """Advisory inference over a verified graph artifact."""

    ADVISORY_ONLY = True
    AUTHORIZATION_EFFECT = ADVISORY_EFFECT

    def __init__(self, artifact: LoadedGraphArtifact) -> None:
        self.artifact = artifact
        self.builder = GraphTensorBuilder(artifact.extractor)

    @classmethod
    def from_artifact(
        cls,
        directory: str | Path,
        *,
        expected_artifact_hash: str | None = None,
    ) -> GraphModelPredictor:
        return cls(
            load_graph_artifact(
                directory,
                expected_artifact_hash=expected_artifact_hash,
            )
        )

    def info(self) -> dict[str, Any]:
        manifest = self.artifact.manifest
        return {
            "model_id": manifest.model_id,
            "model_version": manifest.model_version,
            "artifact_hash": manifest.artifact_hash,
            "architecture": manifest.architecture,
            "feature_schema_fingerprint": manifest.feature_schema.fingerprint(),
            "validation_metrics": manifest.validation_metrics,
            "advisory_only": True,
            "authorization_effect": ADVISORY_EFFECT,
        }

    def predict(self, graph: SecurityGraph) -> GraphPrediction:
        if not graph.synthetic:
            raise GraphModelError("graph inference is synthetic-only")
        data = self.builder.build(graph)
        self.artifact.model.eval()
        with torch.no_grad():
            logits = self.artifact.model(data).cpu().numpy()
        probabilities = calibrate(logits, self.artifact.calibration)
        indices = probabilities.argmax(axis=1)
        manifest = self.artifact.manifest
        return GraphPrediction(
            model_id=manifest.model_id,
            model_version=manifest.model_version,
            artifact_hash=manifest.artifact_hash,
            node_ids=data.node_ids,
            probabilities=tuple(
                tuple(float(value) for value in row) for row in probabilities
            ),
            labels=tuple(INDEX_TO_CLASS[int(index)] for index in indices),
            confidence=tuple(
                float(value) for value in probabilities.max(axis=1)
            ),
            risk_scores=tuple(
                float(row[1] * 0.5 + row[2]) for row in probabilities
            ),
        )

    def predict_many(
        self, graphs: Sequence[SecurityGraph]
    ) -> list[GraphPrediction]:
        return [self.predict(graph) for graph in graphs]


__all__ = [
    "ARTIFACT_SCHEMA_VERSION",
    "CLASS_ORDER",
    "CLASS_TO_INDEX",
    "INDEX_TO_CLASS",
    "FeatureOnlyMlp",
    "FeatureOnlyMlpConfig",
    "GraphArtifactError",
    "GraphArtifactManifest",
    "GraphModelConfig",
    "GraphModelError",
    "GraphModelPredictor",
    "GraphModelRegistry",
    "GraphModelRegistryEntry",
    "GraphNodeClassifier",
    "GraphPrediction",
    "GraphRegistryConflict",
    "GraphTensorBuilder",
    "GraphTrainer",
    "GraphTrainingResult",
    "LabeledGraph",
    "LoadedGraphArtifact",
    "TemperatureCalibration",
    "binary_auroc",
    "calibrate",
    "classification_metrics",
    "expected_calibration_error",
    "fit_temperature",
    "load_graph_artifact",
    "save_graph_artifact",
    "softmax",
    "verify_graph_artifact",
]
