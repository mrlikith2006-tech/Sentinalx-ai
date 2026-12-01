"""Model loading and resource-efficient fine-tuning strategies."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from ml_engine.models.transformer.config import (
    ModelCandidate,
    TrainingConfig,
    TuningMode,
)
from ml_engine.models.transformer.dependencies import (
    TransformerDependencyError,
    require_peft,
    require_transformer_runtime,
)
from ml_engine.models.transformer.tokenization import TokenizerPipeline

HEAD_NAME_FRAGMENTS = ("classifier", "pre_classifier", "score")
LORA_TARGET_SUFFIXES = (
    "query",
    "value",
    "q_proj",
    "v_proj",
    "query_proj",
    "value_proj",
    "Wqkv",
    "Wo",
)


class ModelLoadError(RuntimeError):
    """The pretrained encoder could not be loaded or adapted."""


@dataclass(frozen=True)
class LoadedModel:
    model: Any
    candidate: ModelCandidate
    classes: tuple[str, ...]
    device: str
    tuning_mode: str
    total_parameters: int
    trainable_parameters: int
    frozen_encoder_layers: int
    total_encoder_layers: int
    lora_target_modules: tuple[str, ...] = ()

    def summary(self) -> dict[str, Any]:
        return {
            "model_id": self.candidate.model_id,
            "hf_model_id": self.candidate.hf_model_id,
            "revision": self.candidate.revision,
            "architecture": self.candidate.architecture,
            "license_id": self.candidate.license_id,
            "parameters_millions": self.candidate.parameters_millions,
            "total_parameters": self.total_parameters,
            "trainable_parameters": self.trainable_parameters,
            "trainable_fraction": (
                self.trainable_parameters / self.total_parameters
                if self.total_parameters
                else 0.0
            ),
            "tuning_mode": self.tuning_mode,
            "frozen_encoder_layers": self.frozen_encoder_layers,
            "total_encoder_layers": self.total_encoder_layers,
            "lora_target_modules": list(self.lora_target_modules),
            "device": self.device,
        }


def _nested_attr(root: Any, path: str) -> Any:
    current = root
    for part in path.split("."):
        if not hasattr(current, part):
            return None
        current = getattr(current, part)
    return current


def encoder_layers(model: Any) -> list[Any]:
    """Find the transformer layer list without depending on one architecture."""
    for path in (
        "distilbert.transformer.layer",
        "bert.encoder.layer",
        "roberta.encoder.layer",
        "deberta.encoder.layer",
        "model.layers",
        "encoder.layer",
        "layers",
    ):
        value = _nested_attr(model, path)
        if value is not None and len(value) > 0:
            return list(value)
    raise ModelLoadError(
        "could not locate encoder layers for model class "
        f"{type(model).__name__}; partial fine-tuning is unsupported"
    )


def _embeddings(model: Any) -> Any:
    for path in (
        "distilbert.embeddings",
        "bert.embeddings",
        "roberta.embeddings",
        "deberta.embeddings",
        "model.embeddings",
        "embeddings",
    ):
        value = _nested_attr(model, path)
        if value is not None:
            return value
    return None


def _head_parameter_names(model: Any) -> set[str]:
    names: set[str] = set()
    for name, _ in model.named_parameters():
        if any(fragment in name for fragment in HEAD_NAME_FRAGMENTS):
            names.add(name)
    return names


def apply_partial_freeze(model: Any, freeze_fraction: float) -> tuple[int, int]:
    """Freeze embeddings and the lowest fraction of encoder layers."""
    layers = encoder_layers(model)
    freeze_count = int(len(layers) * freeze_fraction)
    embeddings = _embeddings(model)
    if embeddings is not None:
        for parameter in embeddings.parameters():
            parameter.requires_grad = False
    for layer in layers[:freeze_count]:
        for parameter in layer.parameters():
            parameter.requires_grad = False
    head_names = _head_parameter_names(model)
    for name, parameter in model.named_parameters():
        if name in head_names:
            parameter.requires_grad = True
    trainable = sum(parameter.numel() for parameter in model.parameters() if parameter.requires_grad)
    if trainable == 0:
        raise ModelLoadError("partial fine-tuning left no trainable parameters")
    return freeze_count, len(layers)


def _lora_targets(model: Any) -> tuple[list[str], list[str]]:
    targets: list[str] = []
    for name, module in model.named_modules():
        leaf = name.rsplit(".", 1)[-1]
        if not leaf:
            continue
        if (
            leaf in LORA_TARGET_SUFFIXES
            and not isinstance(module, type(model))
            and name not in targets
        ):
            targets.append(name)
    modules_to_save: list[str] = []
    for name, _ in model.named_modules():
        leaf = name.rsplit(".", 1)[-1]
        if leaf in {"classifier", "pre_classifier", "score"} and name not in modules_to_save:
            modules_to_save.append(name)
    return targets, modules_to_save


def apply_lora(model: Any, training: TrainingConfig) -> tuple[Any, tuple[str, ...]]:
    peft = require_peft()
    targets, modules_to_save = _lora_targets(model)
    if not targets:
        raise ModelLoadError(
            "could not identify attention projection modules for LoRA"
        )
    lora_config = peft.LoraConfig(
        task_type=peft.TaskType.SEQ_CLS,
        inference_mode=False,
        r=training.lora_rank,
        lora_alpha=training.lora_alpha,
        lora_dropout=training.lora_dropout,
        target_modules=targets,
        modules_to_save=modules_to_save or None,
        bias="none",
    )
    wrapped = peft.get_peft_model(model, lora_config)
    for name, parameter in wrapped.named_parameters():
        if any(fragment in name for fragment in HEAD_NAME_FRAGMENTS):
            parameter.requires_grad = True
    return wrapped, tuple(targets)


def load_model(
    candidate: ModelCandidate,
    classes: tuple[str, ...],
    training: TrainingConfig,
    *,
    device: str,
) -> LoadedModel:
    """Load a sequence-classification model and apply the tuning policy."""
    _torch, transformers = require_transformer_runtime()
    if candidate.requires_sentencepiece:
        try:
            import sentencepiece  # noqa: F401  # type: ignore[import-not-found]
        except Exception as exc:  # pragma: no cover - environment dependent
            raise TransformerDependencyError(
                f"{candidate.model_id} requires the optional `sentencepiece` package"
            ) from exc
    try:
        config = transformers.AutoConfig.from_pretrained(
            candidate.hf_model_id,
            revision=candidate.revision,
            trust_remote_code=False,
        )
        config.num_labels = len(classes)
        config.id2label = {index: label for index, label in enumerate(classes)}
        config.label2id = {label: index for index, label in enumerate(classes)}
        config.problem_type = "single_label_classification"
        model = transformers.AutoModelForSequenceClassification.from_pretrained(
            candidate.hf_model_id,
            revision=candidate.revision,
            config=config,
            trust_remote_code=False,
            ignore_mismatched_sizes=False,
        )
    except Exception as exc:  # pragma: no cover - network/model dependent
        raise ModelLoadError(
            f"Could not load {candidate.hf_model_id!r} at revision "
            f"{candidate.revision!r}: {type(exc).__name__}: {exc}"
        ) from exc

    model.to(device)
    # Some upstream checkpoints (notably microsoft/deberta-v3-base) are stored
    # with float16 weights. The frozen protocol trains in float32 with float32
    # loss weights and optimizer state, so normalise the model dtype explicitly
    # instead of depending on the checkpoint's serialization dtype.
    model.float()
    frozen_layers = 0
    total_layers = 0
    lora_targets: tuple[str, ...] = ()
    if training.tuning_mode is TuningMode.PARTIAL:
        frozen_layers, total_layers = apply_partial_freeze(model, training.freeze_fraction)
    elif training.tuning_mode is TuningMode.LORA:
        total_layers = len(encoder_layers(model))
        model, lora_targets = apply_lora(model, training)
    else:
        total_layers = len(encoder_layers(model))
        for parameter in model.parameters():
            parameter.requires_grad = True

    total_parameters = sum(parameter.numel() for parameter in model.parameters())
    trainable_parameters = sum(
        parameter.numel() for parameter in model.parameters() if parameter.requires_grad
    )
    if trainable_parameters == 0:
        raise ModelLoadError("the selected tuning strategy has no trainable parameters")
    return LoadedModel(
        model=model,
        candidate=candidate,
        classes=tuple(classes),
        device=device,
        tuning_mode=training.tuning_mode.value,
        total_parameters=total_parameters,
        trainable_parameters=trainable_parameters,
        frozen_encoder_layers=frozen_layers,
        total_encoder_layers=total_layers,
        lora_target_modules=lora_targets,
    )


def parameter_groups(
    model: Any, training: TrainingConfig
) -> list[dict[str, Any]]:
    """Split trainable parameters into encoder and random-head groups."""
    head_names = _head_parameter_names(model)
    head_ids: set[int] = set()
    encoder: list[Any] = []
    head: list[Any] = []
    for name, parameter in model.named_parameters():
        if not parameter.requires_grad:
            continue
        if name in head_names or any(fragment in name for fragment in HEAD_NAME_FRAGMENTS):
            if id(parameter) not in head_ids:
                head_ids.add(id(parameter))
                head.append(parameter)
        elif id(parameter) not in head_ids:
            encoder.append(parameter)
    groups: list[dict[str, Any]] = []
    if encoder:
        groups.append({"params": encoder, "lr": training.learning_rate})
    if head:
        groups.append({"params": head, "lr": training.head_learning_rate})
    if not groups:
        raise ModelLoadError("no trainable parameter groups were produced")
    return groups


def predict_logits(
    model: Any,
    tokenizer: TokenizerPipeline,
    texts: list[str],
    *,
    batch_size: int,
    device: str,
) -> np.ndarray:
    """Batched inference returning one logit row per input, in order."""
    torch, _ = require_transformer_runtime()
    chunks: list[np.ndarray] = []
    model.eval()
    with torch.no_grad():
        for start in range(0, len(texts), batch_size):
            batch_texts = texts[start : start + batch_size]
            batch = tokenizer.encode_batch(batch_texts, device=device)
            outputs = model(**batch)
            chunks.append(outputs.logits.detach().float().cpu().numpy())
    if not chunks:
        return np.zeros((0, int(getattr(model.config, "num_labels", 0))), dtype=np.float64)
    return np.concatenate(chunks, axis=0)


def predict_logits_mc_dropout(
    model: Any,
    tokenizer: TokenizerPipeline,
    texts: list[str],
    *,
    batch_size: int,
    device: str,
    samples: int,
) -> list[np.ndarray]:
    """Run several dropout-enabled passes for epistemic uncertainty."""
    if samples < 1:
        return [predict_logits(model, tokenizer, texts, batch_size=batch_size, device=device)]
    torch, _ = require_transformer_runtime()
    results: list[np.ndarray] = []
    was_training = model.training
    try:
        model.train()
        for _ in range(samples):
            chunks: list[np.ndarray] = []
            with torch.no_grad():
                for start in range(0, len(texts), batch_size):
                    batch_texts = texts[start : start + batch_size]
                    batch = tokenizer.encode_batch(batch_texts, device=device)
                    outputs = model(**batch)
                    chunks.append(outputs.logits.detach().float().cpu().numpy())
            results.append(np.concatenate(chunks, axis=0))
    finally:
        model.train(was_training)
    return results
