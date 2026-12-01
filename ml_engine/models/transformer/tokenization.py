"""Tokenizer loading, input validation and batch encoding."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from ml_engine.models.transformer.config import ModelCandidate, TrainingConfig
from ml_engine.models.transformer.dependencies import (
    TransformerDependencyError,
    require_transformer_runtime,
)


class InputValidationError(ValueError):
    """An input cannot be safely passed to the tokenizer."""


class TokenizerPipeline:
    """A tokenizer bound to one candidate and one maximum sequence length."""

    def __init__(
        self,
        tokenizer: Any,
        *,
        model_id: str,
        max_length: int,
        max_input_chars: int,
    ) -> None:
        self.tokenizer = tokenizer
        self.model_id = model_id
        self.max_length = max_length
        self.max_input_chars = max_input_chars

    @classmethod
    def from_pretrained(
        cls,
        candidate: ModelCandidate,
        training: TrainingConfig,
    ) -> TokenizerPipeline:
        _, transformers = require_transformer_runtime()
        try:
            tokenizer = transformers.AutoTokenizer.from_pretrained(
                candidate.hf_model_id,
                revision=candidate.revision,
                use_fast=True,
                trust_remote_code=False,
            )
        except Exception as exc:  # pragma: no cover - network/model dependent
            raise TransformerDependencyError(
                f"Could not load tokenizer for {candidate.hf_model_id!r}: "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        if tokenizer.pad_token is None:
            if tokenizer.eos_token is not None:
                tokenizer.pad_token = tokenizer.eos_token
            else:
                tokenizer.add_special_tokens({"pad_token": "[PAD]"})
        tokenizer.padding_side = "right"
        return cls(
            tokenizer,
            model_id=candidate.model_id,
            max_length=training.max_length,
            max_input_chars=training.max_input_chars,
        )

    def validate_text(self, text: Any) -> str:
        if not isinstance(text, str):
            raise InputValidationError("input text must be a string")
        if "\x00" in text:
            raise InputValidationError("input text must not contain NUL bytes")
        value = text.strip()
        if not value:
            raise InputValidationError("input text must not be blank")
        if len(value) > self.max_input_chars:
            raise InputValidationError(
                f"input text exceeds the configured {self.max_input_chars} character limit"
            )
        return value

    def validate_texts(self, texts: Sequence[Any]) -> list[str]:
        return [self.validate_text(text) for text in texts]

    def encode_batch(
        self,
        texts: Sequence[str],
        *,
        device: str = "cpu",
        return_tensors: bool = True,
    ) -> dict[str, Any]:
        values = self.validate_texts(texts)
        encoded = self.tokenizer(
            values,
            truncation=True,
            max_length=self.max_length,
            padding=True,
            return_attention_mask=True,
            return_tensors="pt" if return_tensors else None,
        )
        if return_tensors:
            torch, _ = require_transformer_runtime()
            encoded = {
                key: value.to(device) if hasattr(value, "to") else value
                for key, value in encoded.items()
            }
            if not isinstance(encoded, dict):  # pragma: no cover - defensive
                raise TransformerDependencyError("tokenizer returned an unexpected batch type")
            encoded.setdefault(
                "attention_mask",
                torch.ones_like(encoded["input_ids"], dtype=torch.long),
            )
        return encoded

    def sequence_lengths(self, texts: Sequence[str]) -> list[int]:
        values = self.validate_texts(texts)
        encoded = self.tokenizer(
            values,
            truncation=True,
            max_length=self.max_length,
            padding=False,
            return_attention_mask=False,
        )
        return [len(item["input_ids"]) for item in encoded["input_ids"]]

    def batch_encode_dataset(
        self,
        texts: Sequence[str],
        labels: Sequence[int],
    ) -> TextDataset:
        if len(texts) != len(labels):
            raise InputValidationError("texts and labels must have equal length")
        return TextDataset(
            texts=self.validate_texts(texts),
            labels=list(labels),
            tokenizer=self.tokenizer,
            max_length=self.max_length,
        )


class TextDataset:
    """A minimal dataset that tokenizes one record at a time.

    It deliberately does not import torch at module import time. Dynamic
    padding is applied by the collator, keeping short security-event inputs
    cheap on CPU.
    """

    def __init__(
        self,
        *,
        texts: Sequence[str],
        labels: Sequence[int],
        tokenizer: Any,
        max_length: int,
    ) -> None:
        if len(texts) != len(labels):
            raise InputValidationError("texts and labels must have equal length")
        self.texts = list(texts)
        self.labels = [int(label) for label in labels]
        self.tokenizer = tokenizer
        self.max_length = max_length

    def __len__(self) -> int:
        return len(self.texts)

    def __getitem__(self, index: int) -> dict[str, Any]:
        encoded = self.tokenizer(
            self.texts[index],
            truncation=True,
            max_length=self.max_length,
            padding=False,
            return_attention_mask=True,
        )
        encoded["labels"] = self.labels[index]
        return encoded


def collate_features(features: Sequence[dict[str, Any]], tokenizer: Any) -> dict[str, Any]:
    """Pad a list of tokenized features into a torch batch."""
    torch, _ = require_transformer_runtime()
    labels = [int(feature.pop("labels")) for feature in features]
    batch = tokenizer.pad(features, padding=True, return_tensors="pt")
    batch["labels"] = torch.tensor(labels, dtype=torch.long)
    return batch
