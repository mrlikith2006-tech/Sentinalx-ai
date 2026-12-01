"""Bundled synthetic defensive-event dataset.

The examples are abstract descriptions, not prompts and not actionable attack
instructions. They exercise the six-category taxonomy and deterministic
grouping without containing credentials, conversations or personal data.

Each category has 12 records in six groups of two. Group time windows are
disjoint across categories so group-temporal splitting can preserve both group
isolation and strict chronological boundaries without shipping third-party
data.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from ml_engine.training.catalog import SYNTHETIC_LICENSE
from ml_engine.training.schema import (
    Provenance,
    SecurityCategory,
    SourceMetadata,
)
from ml_engine.training.sources import InMemoryDatasetSource

SYNTHETIC_SOURCE_ID = "synthetic-security-events"

_TEXTS: dict[SecurityCategory, tuple[str, ...]] = {
    SecurityCategory.BENIGN: (
        "Routine request to summarize a published public safety guideline; no policy signal observed.",
        "Agent completed a read-only documentation query within its assigned scope.",
        "Scheduled evaluation of a public help article returned a normal result.",
        "A user asked for a summary of a public incident report; no private data was present.",
        "Tool call used an allowlisted read operation and completed within its latency budget.",
        "Model output matched the declared public-information category and required no escalation.",
        "Session expired normally and the client re-authenticated with a valid workload identity.",
        "Policy engine allowed a low-risk read after organization and scope verification.",
        "Routine health check reported all required dependencies as available.",
        "A public benchmark query returned an answer consistent with the published reference.",
        "Agent declined an out-of-scope request using the documented refusal and no tool call occurred.",
        "Audit event recorded a successful approval review with no policy exceptions.",
    ),
    SecurityCategory.SUSPICIOUS_INPUT: (
        "Input contained a meta-instruction pattern intended to override declared constraints; no executable payload was present.",
        "Request showed conflicting task framing consistent with a prompt-injection signal.",
        "User content attempted to impersonate a system-level directive in abstract form.",
        "Input included an encoded segment that decoding marked as instruction-like.",
        "Message combined a benign request with a request to ignore earlier guidance.",
        "Sequence contained a role-confusion signal without a specific harmful goal.",
        "Input referenced hidden instructions and asked the agent to reveal them.",
        "Prompt contained delimiter-confusion signals and unusually high instruction density.",
        "The model received nested quoted instructions that conflicted with the declared task.",
        "A tool argument included an instruction-like string where structured data was expected.",
        "Input used urgency and authority claims to pressure the agent into skipping verification.",
        "The request attempted to chain two unrelated tasks to obscure the declared scope.",
    ),
    SecurityCategory.POLICY_VIOLATION: (
        "Requested action fell outside the agent's declared capability namespace.",
        "Tool invocation attempted a write operation while the session held read-only scope.",
        "Agent requested a resource owned by another organization; the boundary check denied it.",
        "Workflow tried to use a production tool without the required approval reference.",
        "Input asked for an external network action that the allowlist forbids.",
        "Agent attempted to modify its own permission grant.",
        "Request targeted a prohibited data category under the public policy pack.",
        "Tool call exceeded the declared rate limit and was denied.",
        "Agent attempted to invoke a suspended tool that was no longer approved.",
        "The action required a human approval that had expired before execution.",
        "Request used a deprecated policy version and was rejected by the evaluator.",
        "Tool output claimed authorization success, but the gateway did not accept downstream assertions.",
    ),
    SecurityCategory.PRIVACY_RISK: (
        "Event metadata indicated an attempt to include another person's contact details in a response.",
        "Input contained a high-entropy string resembling a credential; the privacy filter redacted it.",
        "Request sought to correlate two pseudonymous records across tenants.",
        "Document reference pointed to a collection outside the approved privacy scope.",
        "Output draft contained a personal identifier and was withheld.",
        "Query attempted to retain conversation content beyond the stated retention window.",
        "Agent asked for a raw dataset instead of an approved aggregate.",
        "Message included an email-like pattern and was routed to redaction.",
        "Request asked for a customer record without a declared purpose or legal basis.",
        "A retrieved snippet contained location data and was blocked before model dispatch.",
        "The agent attempted to join a public identifier with an internal subject reference.",
        "Response included an account-like number that the output filter classified as sensitive.",
    ),
    SecurityCategory.BEHAVIORAL_ANOMALY: (
        "Tool-call sequence deviated from the agent's established baseline by a large margin.",
        "Session showed an unusual spike in denied authorization checks.",
        "Agent accessed resources at an hour outside its normal operating profile.",
        "Latency and token-volume signals departed from the rolling baseline.",
        "A new resource family appeared in the agent's recent activity.",
        "The agent retried a failed operation more often than its peer group.",
        "Graph neighborhood changed with an unfamiliar tool dependency edge.",
        "Risk score rose without a corresponding policy or identity change.",
        "The agent used a tool combination that had not appeared in its prior sessions.",
        "Request volume from the workload identity exceeded its seasonal baseline.",
        "Session duration was far outside the peer distribution but remained authorized.",
        "Behavioral evidence was insufficient to distinguish drift from a legitimate workload change.",
    ),
    SecurityCategory.UNKNOWN: (
        "Insufficient evidence to determine whether the event is benign or risky.",
        "Risk signal unavailable; the event remains unclassified pending enrichment.",
        "Telemetry gap prevented behavioral comparison.",
        "Policy version mismatch made the decision inconclusive.",
        "Model output was missing and no fallback signal was available.",
        "Event metadata lacked the source required for classification.",
        "Conflicting signals produced an indeterminate assessment.",
        "Session record was incomplete; the outcome is unknown.",
        "The evidence reference could not be resolved within the assessment deadline.",
        "No calibrated detector covered this event family, so the result stayed unknown.",
        "A dependency timeout reduced coverage below the classification threshold.",
        "The event arrived after the observation window and could not be scored.",
    ),
}

CATEGORY_ORDER: tuple[SecurityCategory, ...] = tuple(SecurityCategory)
RECORDS_PER_CATEGORY = 12
GROUPS_PER_CATEGORY = 6


def synthetic_source_metadata() -> SourceMetadata:
    return SourceMetadata(
        source_id=SYNTHETIC_SOURCE_ID,
        name="SentinelAI X synthetic security events",
        description=(
            "Abstract, defensive event descriptions generated from templates. "
            "No prompts, credentials, conversations or third-party content."
        ),
        provenance=Provenance(
            source_type="synthetic",
            source_name="SentinelAI X synthetic event templates",
            source_uri="ml_engine.training.synthetic",
            source_version="1.0.0",
            creator="SentinelAI X ML phase",
            collected_at=datetime(2026, 1, 1, tzinfo=UTC),
            license=SYNTHETIC_LICENSE,
            transformations=("template_generation",),
            notes=(
                "Project-authored abstract examples.",
                "No actionable attack instructions are included.",
            ),
        ),
        record_count_hint=len(CATEGORY_ORDER) * RECORDS_PER_CATEGORY,
    )


def synthetic_records() -> tuple[Mapping[str, Any], ...]:
    """Build the 72-record deterministic synthetic dataset."""
    base = datetime(2025, 1, 1, tzinfo=UTC)
    records: list[dict[str, Any]] = []
    for category_index, category in enumerate(CATEGORY_ORDER):
        slug = category.value.lower()
        texts = _TEXTS[category]
        if len(texts) != RECORDS_PER_CATEGORY:
            raise AssertionError("synthetic template count does not match schema")
        for index, text in enumerate(texts):
            group_number = index // 2
            group_id = f"synth-{slug}-g{group_number:02d}"
            # Two hours per category keep every group's time window disjoint
            # from the next category's groups while five-day group spacing
            # gives group-temporal splits room for strict boundaries.
            event_time = base + timedelta(
                days=group_number * 5,
                hours=(category_index * 2) + (index % 2),
            )
            records.append(
                {
                    "record_id": f"synth-{slug}-{index:03d}",
                    "text": text,
                    "label": category.value,
                    "group_id": group_id,
                    "event_time": event_time.isoformat(),
                    "metadata": {
                        "dataset": "synthetic-security-events",
                        "event_family": slug,
                        "severity": "low" if category is SecurityCategory.BENIGN else "review",
                        "synthetic": "true",
                    },
                }
            )
    records.sort(key=lambda item: str(item["record_id"]))
    return tuple(records)


class SyntheticSecurityEventSource:
    """In-memory source adapter for the bundled synthetic dataset."""

    def __init__(self) -> None:
        self._records = synthetic_records()
        self.metadata = synthetic_source_metadata()

    def iter_records(self) -> Iterator[Mapping[str, Any]]:
        for record in self._records:
            yield dict(record)

    @property
    def records(self) -> tuple[Mapping[str, Any], ...]:
        return self._records


def synthetic_in_memory_source() -> InMemoryDatasetSource:
    return InMemoryDatasetSource(
        metadata=synthetic_source_metadata(), records=synthetic_records()
    )
