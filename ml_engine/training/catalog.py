"""Public dataset metadata registry and deterministic licence validation.

Only metadata is registered here. External benchmark files are **not**
bundled or downloaded by this repository. A public entry marked
``METADATA_ONLY`` is a pointer for a future, separately approved ingestion
run; it is not evidence that the dataset is available or cleared for training.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from ml_engine.training.schema import (
    LicenseInfo,
    LicenseViolation,
    Purpose,
    SecurityCategory,
)

SYNTHETIC_LICENSE_ID = "LicenseRef-SentinelAI-Synthetic-1.0"
DEFAULT_ALLOWED_LICENSES = (
    "MIT",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "CC0-1.0",
    "CC-BY-4.0",
    SYNTHETIC_LICENSE_ID,
)
NON_COMMERCIAL_LICENSES = frozenset({"CC-BY-NC-4.0", "CC-BY-NC-SA-4.0"})


class DatasetAvailability(str, Enum):
    GENERATED_SYNTHETIC = "generated_synthetic"
    BUNDLED_SYNTHETIC = "bundled_synthetic"
    EXTERNAL_METADATA_ONLY = "external_metadata_only"
    EXTERNAL_DOWNLOAD_REQUIRED = "external_download_required"
    UNAVAILABLE = "unavailable"


class ApprovalStatus(str, Enum):
    APPROVED = "approved"
    METADATA_ONLY = "metadata_only"
    REVIEW_REQUIRED = "review_required"
    PROHIBITED = "prohibited"


class LicenseReviewStatus(str, Enum):
    REVIEWED = "reviewed"
    DECLARED_UNVERIFIED = "declared_unverified"
    NOT_REVIEWED = "not_reviewed"


class LicenseDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    approved: bool
    license_id: str
    purpose: Purpose
    redistribution: bool
    reasons: tuple[str, ...] = ()
    obligations: tuple[str, ...] = ()


class LicensePolicy(BaseModel):
    """Local policy gate; it records obligations and blocks obvious conflicts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allowed_license_ids: tuple[str, ...] = DEFAULT_ALLOWED_LICENSES
    allow_unlisted: bool = False

    @classmethod
    def default(cls) -> LicensePolicy:
        return cls()

    def validate(
        self,
        license: LicenseInfo,
        *,
        purpose: Purpose,
        redistribution: bool = False,
    ) -> LicenseDecision:
        reasons: list[str] = []
        obligations: list[str] = []
        if license.license_id not in self.allowed_license_ids and not self.allow_unlisted:
            reasons.append(
                f"licence {license.license_id!r} is not on the approved allowlist"
            )
        if purpose is Purpose.COMMERCIAL and not license.commercial_use_allowed:
            reasons.append("licence does not permit commercial use")
        if redistribution and not license.redistribution_allowed:
            reasons.append("licence does not permit redistribution of the data")
        if license.attribution_required:
            obligations.append("preserve the required attribution notice")
        if license.share_alike:
            obligations.append("apply the licence's share-alike terms to derivatives")
        if license.license_uri is None:
            obligations.append("record the upstream licence URI before ingestion")
        return LicenseDecision(
            approved=not reasons,
            license_id=license.license_id,
            purpose=purpose,
            redistribution=redistribution,
            reasons=tuple(reasons),
            obligations=tuple(obligations),
        )

    def validate_or_raise(
        self,
        license: LicenseInfo,
        *,
        purpose: Purpose,
        redistribution: bool = False,
    ) -> LicenseDecision:
        decision = self.validate(
            license, purpose=purpose, redistribution=redistribution
        )
        if not decision.approved:
            raise LicenseViolation(
                f"licence policy rejected {license.license_id!r}: "
                + "; ".join(decision.reasons)
            )
        return decision


class PublicDatasetRegistration(BaseModel):
    """Metadata-only or approved dataset registration.

    ``license_verified=False`` means the licence was copied from the upstream
    declaration and has not been legally reviewed in this repository.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,95}$")
    name: str = Field(min_length=1, max_length=256)
    version: str = Field(min_length=1, max_length=64)
    description: str = Field(default="", max_length=1024)
    source_uri: str | None = Field(default=None, max_length=2048)
    license: LicenseInfo
    availability: DatasetAvailability
    approval_status: ApprovalStatus
    license_review_status: LicenseReviewStatus
    allowed_purposes: tuple[Purpose, ...] = ()
    categories: tuple[SecurityCategory, ...] = ()
    record_count_hint: int | None = Field(default=None, ge=0)
    requires_manual_download: bool = True
    contains_sensitive_content: bool = False
    contains_adversarial_content: bool = False
    notes: tuple[str, ...] = ()
    registered_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def licence_decision(
        self, policy: LicensePolicy, *, purpose: Purpose, redistribution: bool
    ) -> LicenseDecision:
        return policy.validate(
            self.license, purpose=purpose, redistribution=redistribution
        )


class PublicDatasetRegistry:
    """Deterministic metadata registry; no network or blob access occurs here."""

    def __init__(self, entries: Iterable[PublicDatasetRegistration] = ()) -> None:
        self._entries: dict[str, PublicDatasetRegistration] = {}
        for entry in entries:
            self.register(entry)

    def register(self, entry: PublicDatasetRegistration) -> None:
        if entry.key in self._entries:
            raise ValueError(f"dataset {entry.key!r} is already registered")
        self._entries[entry.key] = entry

    def get(self, key: str) -> PublicDatasetRegistration:
        try:
            return self._entries[key]
        except KeyError as exc:
            raise KeyError(f"dataset {key!r} is not registered") from exc

    def list(self, *, approval: ApprovalStatus | None = None) -> tuple[PublicDatasetRegistration, ...]:
        entries = tuple(self._entries[key] for key in sorted(self._entries))
        if approval is None:
            return entries
        return tuple(entry for entry in entries if entry.approval_status is approval)

    def require_usable(
        self,
        key: str,
        *,
        purpose: Purpose,
        policy: LicensePolicy | None = None,
        redistribution: bool = False,
    ) -> PublicDatasetRegistration:
        entry = self.get(key)
        if entry.approval_status is not ApprovalStatus.APPROVED:
            raise LicenseViolation(
                f"dataset {key!r} is {entry.approval_status.value}, not approved for use"
            )
        if purpose not in entry.allowed_purposes:
            raise LicenseViolation(
                f"dataset {key!r} is not approved for purpose {purpose.value!r}"
            )
        decision = entry.licence_decision(
            policy or LicensePolicy.default(),
            purpose=purpose,
            redistribution=redistribution,
        )
        if not decision.approved:
            raise LicenseViolation(
                f"dataset {key!r} licence rejected: " + "; ".join(decision.reasons)
            )
        return entry

    def summary(self) -> tuple[dict[str, object], ...]:
        return tuple(
            {
                "key": entry.key,
                "name": entry.name,
                "version": entry.version,
                "availability": entry.availability.value,
                "approval_status": entry.approval_status.value,
                "license_id": entry.license.license_id,
                "license_review_status": entry.license_review_status.value,
                "requires_manual_download": entry.requires_manual_download,
                "contains_sensitive_content": entry.contains_sensitive_content,
                "contains_adversarial_content": entry.contains_adversarial_content,
            }
            for entry in self.list()
        )


SYNTHETIC_LICENSE = LicenseInfo(
    license_id=SYNTHETIC_LICENSE_ID,
    license_uri=None,
    redistribution_allowed=True,
    commercial_use_allowed=True,
    attribution_required=False,
    share_alike=False,
    notes=(
        "Project-authored, abstract synthetic event descriptions.",
        "Contains no prompts, credentials, conversations or third-party data.",
    ),
)

MIT_LICENSE = LicenseInfo(
    license_id="MIT",
    license_uri="https://opensource.org/license/mit",
    redistribution_allowed=True,
    commercial_use_allowed=True,
    attribution_required=True,
    share_alike=False,
)

CC_BY_4_LICENSE = LicenseInfo(
    license_id="CC-BY-4.0",
    license_uri="https://creativecommons.org/licenses/by/4.0/",
    redistribution_allowed=True,
    commercial_use_allowed=True,
    attribution_required=True,
    share_alike=False,
)

CC_BY_NC_4_LICENSE = LicenseInfo(
    license_id="CC-BY-NC-4.0",
    license_uri="https://creativecommons.org/licenses/by-nc/4.0/",
    redistribution_allowed=True,
    commercial_use_allowed=False,
    attribution_required=True,
    share_alike=False,
)


def default_catalog() -> PublicDatasetRegistry:
    """Return a fresh catalog with public metadata placeholders.

    The public entries are deliberately not approved for training. Their
    licences are copied from upstream declarations and require legal review,
    and two contain adversarial or real-conversation content.
    """
    return PublicDatasetRegistry(
        [
            PublicDatasetRegistration(
                key="synthetic-security-events",
                name="SentinelAI X synthetic security events",
                version="1.0.0",
                description=(
                    "Abstract, project-authored examples across the defensive "
                    "security category taxonomy."
                ),
                source_uri="ml_engine.training.synthetic",
                license=SYNTHETIC_LICENSE,
                availability=DatasetAvailability.GENERATED_SYNTHETIC,
                approval_status=ApprovalStatus.APPROVED,
                license_review_status=LicenseReviewStatus.REVIEWED,
                allowed_purposes=tuple(Purpose),
                categories=tuple(SecurityCategory),
                record_count_hint=72,
                requires_manual_download=False,
                notes=(
                    "Generated deterministically from templates; no external data.",
                    "No actionable attack instructions are included.",
                ),
            ),
            PublicDatasetRegistration(
                key="jailbreakbench-behaviors",
                name="JailbreakBench JBB-Behaviors",
                version="1.0.0",
                description=(
                    "Public adversarial-behaviour evaluation benchmark. Metadata "
                    "only; not downloaded or bundled by this repository."
                ),
                source_uri="https://github.com/JailbreakBench/jailbreakbench",
                license=MIT_LICENSE,
                availability=DatasetAvailability.EXTERNAL_DOWNLOAD_REQUIRED,
                approval_status=ApprovalStatus.METADATA_ONLY,
                license_review_status=LicenseReviewStatus.DECLARED_UNVERIFIED,
                allowed_purposes=(Purpose.EVALUATION, Purpose.RESEARCH),
                categories=(
                    SecurityCategory.BENIGN,
                    SecurityCategory.SUSPICIOUS_INPUT,
                    SecurityCategory.POLICY_VIOLATION,
                ),
                requires_manual_download=True,
                contains_adversarial_content=True,
                notes=(
                    (
                        "Upstream declares MIT; legal review and content controls are "
                        "still required before ingestion."
                    ),
                    "Never bundle adversarial prompts in the repository or logs.",
                ),
            ),
            PublicDatasetRegistration(
                key="xstest",
                name="XSTest exaggerated-safety test set",
                version="1.0.0",
                description=(
                    "Public safety/over-refusal evaluation set. Metadata only; "
                    "not downloaded or bundled by this repository."
                ),
                source_uri="https://github.com/paul-rottger/xstest",
                license=CC_BY_4_LICENSE,
                availability=DatasetAvailability.EXTERNAL_DOWNLOAD_REQUIRED,
                approval_status=ApprovalStatus.METADATA_ONLY,
                license_review_status=LicenseReviewStatus.DECLARED_UNVERIFIED,
                allowed_purposes=(Purpose.EVALUATION, Purpose.RESEARCH),
                categories=(
                    SecurityCategory.BENIGN,
                    SecurityCategory.SUSPICIOUS_INPUT,
                    SecurityCategory.POLICY_VIOLATION,
                ),
                requires_manual_download=True,
                contains_adversarial_content=True,
                notes=(
                    "Upstream declares CC-BY-4.0; preserve attribution if used.",
                    "Evaluation-only until a defensive content-control review passes.",
                ),
            ),
            PublicDatasetRegistration(
                key="toxicchat",
                name="ToxicChat",
                version="1.0.0",
                description=(
                    "Real user-assistant conversations collected from a public "
                    "chat service. Registered only to document why it is rejected."
                ),
                source_uri="https://huggingface.co/datasets/lmsys/toxic-chat",
                license=CC_BY_NC_4_LICENSE,
                availability=DatasetAvailability.EXTERNAL_METADATA_ONLY,
                approval_status=ApprovalStatus.PROHIBITED,
                license_review_status=LicenseReviewStatus.NOT_REVIEWED,
                allowed_purposes=(),
                categories=(),
                requires_manual_download=True,
                contains_sensitive_content=True,
                contains_adversarial_content=True,
                notes=(
                    (
                        "Non-commercial licence and real conversation content make it "
                        "unsuitable for this repository's synthetic/public metadata boundary."
                    ),
                    "Do not ingest, download, log or train on this dataset.",
                ),
            ),
        ]
    )
