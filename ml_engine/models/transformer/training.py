"""CPU-friendly fine-tuning, early stopping and checkpoint management."""
from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict

from ml_engine.models.transformer.calibration import softmax
from ml_engine.models.transformer.config import (
    ClassWeighting,
    TrainingConfig,
)
from ml_engine.models.transformer.data import TransformerSplit
from ml_engine.models.transformer.dependencies import (
    require_transformer_runtime,
    set_seed,
)
from ml_engine.models.transformer.metrics import classification_metrics, metric_subset
from ml_engine.models.transformer.modeling import LoadedModel, parameter_groups
from ml_engine.models.transformer.tokenization import (
    TextDataset,
    TokenizerPipeline,
    collate_features,
)


class TrainingError(RuntimeError):
    """The fine-tuning run could not complete under the configured policy."""


class EpochRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    epoch: int
    train_loss: float
    validation_loss: float
    validation_accuracy: float
    validation_macro_f1: float
    learning_rate: float
    epoch_seconds: float
    improved: bool


@dataclass
class TrainResult:
    loaded: LoadedModel
    tokenizer: TokenizerPipeline
    classes: tuple[str, ...]
    history: tuple[EpochRecord, ...]
    best_epoch: int
    best_validation_loss: float
    best_validation_macro_f1: float
    train_seconds: float
    total_steps: int
    class_weights: dict[str, float]
    checkpoint_best: Path
    checkpoint_last: Path
    output_dir: Path
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def summary(self) -> dict[str, Any]:
        return {
            "best_epoch": self.best_epoch,
            "best_validation_loss": self.best_validation_loss,
            "best_validation_macro_f1": self.best_validation_macro_f1,
            "train_seconds": self.train_seconds,
            "total_steps": self.total_steps,
            "epochs": [record.model_dump(mode="json") for record in self.history],
            "class_weights": self.class_weights,
            "checkpoint_best": str(self.checkpoint_best),
            "checkpoint_last": str(self.checkpoint_last),
            "warnings": list(self.warnings),
            "parameters": self.loaded.summary(),
        }


def compute_class_weights(
    labels: list[str], classes: tuple[str, ...], mode: ClassWeighting
) -> dict[str, float]:
    if mode is ClassWeighting.NONE:
        return {label: 1.0 for label in classes}
    counts = {label: 0 for label in classes}
    for label in labels:
        if label not in counts:
            raise TrainingError(f"training label {label!r} is not in the class list")
        counts[label] += 1
    missing = [label for label, count in counts.items() if count == 0]
    if missing:
        raise TrainingError("training split is missing classes: " + ", ".join(missing))
    total = sum(counts.values())
    return {
        label: total / (len(classes) * counts[label]) for label in classes
    }


def _label_indices(labels: list[str], classes: tuple[str, ...]) -> list[int]:
    mapping = {label: index for index, label in enumerate(classes)}
    return [mapping[label] for label in labels]


def _linear_schedule(step: int, *, warmup_steps: int, total_steps: int) -> float:
    if warmup_steps > 0 and step < warmup_steps:
        return float(step) / float(max(1, warmup_steps))
    remaining = max(1, total_steps - warmup_steps)
    return max(0.0, float(total_steps - step) / float(remaining))


def _checkpoint_state(
    *,
    epoch: int,
    best_epoch: int,
    best_validation_loss: float,
    best_validation_macro_f1: float,
    history: list[EpochRecord],
) -> dict[str, Any]:
    return {
        "epoch": epoch,
        "best_epoch": best_epoch,
        "best_validation_loss": best_validation_loss,
        "best_validation_macro_f1": best_validation_macro_f1,
        "history": [record.model_dump(mode="json") for record in history],
    }


def save_checkpoint(
    model: Any,
    tokenizer: TokenizerPipeline,
    directory: Path,
    state: dict[str, Any],
) -> Path:
    """Save model weights, tokenizer files and trainer state."""
    directory.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(str(directory), safe_serialization=True)
    tokenizer.tokenizer.save_pretrained(str(directory))
    (directory / "trainer_state.json").write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return directory


def _evaluate(
    *,
    model: Any,
    loader: Any,
    loss_function: Any,
    classes: tuple[str, ...],
    device: str,
) -> tuple[float, np.ndarray, np.ndarray, dict[str, Any]]:
    torch, _ = require_transformer_runtime()
    model.eval()
    losses: list[float] = []
    logits: list[np.ndarray] = []
    labels: list[int] = []
    with torch.no_grad():
        for batch in loader:
            labels_tensor = batch["labels"]
            outputs = model(**batch)
            loss = loss_function(outputs.logits, labels_tensor)
            losses.append(float(loss.detach().cpu()))
            logits.append(outputs.logits.detach().float().cpu().numpy())
            labels.extend(labels_tensor.detach().cpu().tolist())
    if not logits:
        raise TrainingError("empty evaluation loader")
    logits_array = np.concatenate(logits, axis=0)
    labels_array = np.asarray(labels, dtype=np.int64)
    probabilities = softmax(logits_array)
    predictions = [classes[int(index)] for index in np.argmax(probabilities, axis=1)]
    true_labels = [classes[int(index)] for index in labels_array]
    metrics = classification_metrics(true_labels, predictions, probabilities, classes)
    return float(np.mean(losses)), logits_array, labels_array, metrics


def train_model(
    loaded: LoadedModel,
    tokenizer: TokenizerPipeline,
    train_split: TransformerSplit,
    validation_split: TransformerSplit,
    training: TrainingConfig,
    *,
    output_dir: str | Path,
    verbose: bool = True,
) -> TrainResult:
    """Fine-tune one candidate with validation-only early stopping."""
    torch, _ = require_transformer_runtime()
    from torch.utils.data import DataLoader

    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    classes = loaded.classes
    class_weights = compute_class_weights(
        list(train_split.labels), classes, training.class_weighting
    )
    weight_tensor = torch.tensor(
        [class_weights[label] for label in classes], dtype=torch.float32
    )
    loss_function = torch.nn.CrossEntropyLoss(
        weight=weight_tensor if training.class_weighting is ClassWeighting.BALANCED else None,
        label_smoothing=training.label_smoothing,
    )

    train_dataset = TextDataset(
        texts=train_split.texts,
        labels=_label_indices(list(train_split.labels), classes),
        tokenizer=tokenizer.tokenizer,
        max_length=training.max_length,
    )
    validation_dataset = TextDataset(
        texts=validation_split.texts,
        labels=_label_indices(list(validation_split.labels), classes),
        tokenizer=tokenizer.tokenizer,
        max_length=training.max_length,
    )

    def collate(features: list[dict[str, Any]]) -> dict[str, Any]:
        return collate_features(features, tokenizer.tokenizer)

    generator = torch.Generator()
    generator.manual_seed(training.seed)
    train_loader = DataLoader(
        train_dataset,
        batch_size=training.batch_size,
        shuffle=True,
        collate_fn=collate,
        num_workers=training.num_workers,
        generator=generator,
    )
    validation_loader = DataLoader(
        validation_dataset,
        batch_size=training.eval_batch_size,
        shuffle=False,
        collate_fn=collate,
        num_workers=training.num_workers,
    )

    optimizer = torch.optim.AdamW(
        parameter_groups(loaded.model, training),
        lr=training.learning_rate,
        weight_decay=training.weight_decay,
        eps=training.adam_epsilon,
    )
    updates_per_epoch = math.ceil(
        len(train_loader) / training.gradient_accumulation_steps
    )
    total_steps = max(1, updates_per_epoch * training.epochs)
    warmup_steps = int(total_steps * training.warmup_ratio)
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer,
        lr_lambda=lambda step: _linear_schedule(
            step, warmup_steps=warmup_steps, total_steps=total_steps
        ),
    )

    set_seed(training.seed)
    random.seed(training.seed)
    np.random.seed(training.seed)
    history: list[EpochRecord] = []
    best_state: dict[str, Any] | None = None
    best_epoch = 0
    best_loss = float("inf")
    best_f1 = -1.0
    patience_counter = 0
    started = time.perf_counter()
    global_step = 0

    for epoch in range(1, training.epochs + 1):
        epoch_started = time.perf_counter()
        loaded.model.train()
        optimizer.zero_grad(set_to_none=True)
        running_loss = 0.0
        seen = 0
        for step, batch in enumerate(train_loader, start=1):
            outputs = loaded.model(**batch)
            # Use the explicit loss so balanced class weights and label
            # smoothing are actually applied; the model's internal loss does
            # not receive the class weights.
            loss = loss_function(outputs.logits, batch["labels"])
            loss = loss / training.gradient_accumulation_steps
            if not bool(torch.isfinite(loss).item()):
                raise TrainingError(
                    f"non-finite training loss at epoch {epoch}, step {step}"
                )
            loss.backward()
            running_loss += float(loss.detach().cpu()) * training.gradient_accumulation_steps
            seen += 1
            if step % training.gradient_accumulation_steps == 0 or step == len(train_loader):
                torch.nn.utils.clip_grad_norm_(
                    [parameter for parameter in loaded.model.parameters() if parameter.requires_grad],
                    training.gradient_clip_norm,
                )
                optimizer.step()
                scheduler.step()
                optimizer.zero_grad(set_to_none=True)
                global_step += 1
                if (
                    training.log_every_n_steps
                    and global_step % training.log_every_n_steps == 0
                ):
                    print(
                        f"[transformer] {loaded.candidate.model_id} "
                        f"epoch {epoch} step {global_step}/{total_steps} "
                        f"loss {running_loss / max(seen, 1):.4f}"
                    )
        validation_loss, _, _, metrics = _evaluate(
            model=loaded.model,
            loader=validation_loader,
            loss_function=loss_function,
            classes=classes,
            device=loaded.device,
        )
        validation_f1 = float(metrics["f1_macro"])
        improved = (
            validation_f1 > best_f1 + training.early_stopping_min_delta
            or (
                abs(validation_f1 - best_f1) <= training.early_stopping_min_delta
                and validation_loss < best_loss - 1e-12
            )
        )
        if improved:
            best_f1 = validation_f1
            best_loss = validation_loss
            best_epoch = epoch
            patience_counter = 0
            best_state = {
                name: tensor.detach().cpu().clone()
                for name, tensor in loaded.model.state_dict().items()
            }
        else:
            patience_counter += 1
        record = EpochRecord(
            epoch=epoch,
            train_loss=float(running_loss / max(seen, 1)),
            validation_loss=float(validation_loss),
            validation_accuracy=float(metrics["accuracy"]),
            validation_macro_f1=validation_f1,
            learning_rate=float(scheduler.get_last_lr()[0]),
            epoch_seconds=float(time.perf_counter() - epoch_started),
            improved=improved,
        )
        history.append(record)
        if verbose:
            print(
                f"[transformer] {loaded.candidate.model_id} epoch {epoch}: "
                f"train_loss {record.train_loss:.4f} val_loss {record.validation_loss:.4f} "
                f"val_macro_f1 {record.validation_macro_f1:.4f}"
            )
        if training.early_stopping_patience and patience_counter >= training.early_stopping_patience:
            if verbose:
                print(
                    f"[transformer] {loaded.candidate.model_id}: early stop after "
                    f"{patience_counter} epoch(s) without improvement"
                )
            break

    train_seconds = float(time.perf_counter() - started)
    if best_state is None:
        raise TrainingError("training produced no best checkpoint")

    checkpoint_last = save_checkpoint(
        loaded.model,
        tokenizer,
        target / "checkpoint-last",
        _checkpoint_state(
            epoch=len(history),
            best_epoch=best_epoch,
            best_validation_loss=best_loss,
            best_validation_macro_f1=best_f1,
            history=history,
        ),
    )
    loaded.model.load_state_dict(best_state)
    checkpoint_best = save_checkpoint(
        loaded.model,
        tokenizer,
        target / "checkpoint-best",
        _checkpoint_state(
            epoch=len(history),
            best_epoch=best_epoch,
            best_validation_loss=best_loss,
            best_validation_macro_f1=best_f1,
            history=history,
        ),
    )
    warnings: list[str] = []
    if len(history) == training.epochs and best_epoch == len(history):
        warnings.append("best validation epoch was the final epoch; more epochs may help")
    if best_epoch < len(history):
        warnings.append(
            f"restored best epoch {best_epoch}; training stopped at epoch {len(history)}"
        )
    return TrainResult(
        loaded=loaded,
        tokenizer=tokenizer,
        classes=classes,
        history=tuple(history),
        best_epoch=best_epoch,
        best_validation_loss=best_loss,
        best_validation_macro_f1=best_f1,
        train_seconds=train_seconds,
        total_steps=total_steps,
        class_weights={label: float(value) for label, value in class_weights.items()},
        checkpoint_best=checkpoint_best,
        checkpoint_last=checkpoint_last,
        output_dir=target,
        warnings=tuple(warnings),
    )


def evaluate_split(
    loaded: LoadedModel,
    tokenizer: TokenizerPipeline,
    split: TransformerSplit,
    *,
    batch_size: int,
) -> dict[str, Any]:
    """Evaluate one split and return logits plus metrics."""
    torch, _ = require_transformer_runtime()
    dataset = TextDataset(
        texts=split.texts,
        labels=_label_indices(list(split.labels), loaded.classes),
        tokenizer=tokenizer.tokenizer,
        max_length=tokenizer.max_length,
    )
    loader = torch.utils.data.DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=False,
        collate_fn=lambda features: collate_features(features, tokenizer.tokenizer),
        num_workers=0,
    )
    loss_function = torch.nn.CrossEntropyLoss()
    loss, logits, indices, metrics = _evaluate(
        model=loaded.model,
        loader=loader,
        loss_function=loss_function,
        classes=loaded.classes,
        device=loaded.device,
    )
    return {
        "loss": loss,
        "logits": logits,
        "label_indices": indices,
        "metrics": metrics,
        "metric_subset": metric_subset(metrics),
    }
