"""Environment management framework for the SentinelAI X Security Digital Twin.

Handles simulation environment lifecycle, isolation, resource limits, and sandbox
configuration for reproducible defensive security research.

NOTE (Phase 5 verification): this file was reconstructed after being found
mangled (interleaved/truncated class bodies, missing imports). All field
definitions were recovered from the original fragments; semantics preserved.
No EnvironmentManager orchestrator class existed in the original — only
the policy/metadata models below. IsolationPolicy defaults are
deny-by-design.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger("sentinel.twin.environment")


class IsolationPolicy(BaseModel):
    """Isolation policy configuration for simulation environments.

    Controls network, filesystem, and resource access restrictions.
    All defaults are deny-by-design for defensive security research.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    # Network isolation
    allow_outbound_network: bool = Field(
        default=False,
        description="Allow outbound network connections",
    )
    allowed_registries: tuple[str, ...] = Field(
        default=(),
        description="Docker registries allowed for image pull (empty = none)",
    )
    dns_servers: tuple[str, ...] = Field(
        default=(),
        description="Allowed DNS servers",
    )

    # Filesystem isolation
    read_only_filesystem: bool = Field(
        default=True,
        description="Mount root filesystem as read-only",
    )
    tmpfs_path: str = Field(
        default="/tmp",
        description="Path for temporary writable overlay",
    )
    prohibited_paths: tuple[str, ...] = Field(
        default=(
            "/host", "/proc", "/sys", "/dev",
            "/etc", "/var", "/root", "/boot",
        ),
        description="Paths prohibited from mount/access",
    )

    # Container security
    privileged_container: bool = Field(
        default=False,
        description="Run container in privileged mode",
    )
    drop_capabilities: tuple[str, ...] = Field(
        default=("ALL",),
        description="Kernel capabilities to drop",
    )
    run_as_non_root: bool = Field(
        default=True,
        description="Execute container as non-root user",
    )
    user_id: int | None = Field(
        default=None,
        description="Explicit user ID for non-root execution",
    )

    # Resource limits
    memory_limit_mb: int = Field(
        default=512, ge=64, le=8192,
        description="Maximum memory in MB",
    )
    cpu_limit_percent: float = Field(
        default=50.0, ge=1.0, le=100.0,
        description="CPU time limit percentage",
    )
    cpu_quota: int | None = Field(
        default=None, ge=1,
        description="CPU quota in milliseconds per 100ms period (None = use percent)",
    )
    pids_limit: int = Field(
        default=256, ge=10,
        description="Maximum PID count for container",
    )

    # Execution limits
    max_execution_seconds: int = Field(
        default=3600, ge=1, le=86400,
        description="Maximum simulation execution time in seconds",
    )
    max_concurrent_simulations: int = Field(
        default=10, ge=1, le=100,
        description="Maximum number of concurrent simulations",
    )
    enable_checkpoint: bool = Field(
        default=True,
        description="Enable checkpoint/restore for failure recovery",
    )
    checkpoint_interval_seconds: int = Field(
        default=300, ge=0,
        description="Checkpoint interval in seconds (0 = disabled)",
    )
    max_checkpoints: int = Field(
        default=10, ge=1, le=100,
        description="Maximum number of checkpoints to retain",
    )

    # Synthetic data controls
    synthetic_seed: int | None = Field(
        default=None, ge=0, le=2**32 - 1,
        description="Override RNG seed for reproducibility",
    )
    environment_size: str = Field(
        default="small",
        pattern=r"^(small|medium|large|multi_org)$",
        description="Enterprise environment size profile",
    )

    # Audit and metadata
    require_audit_log: bool = Field(
        default=True,
        description="Require audit logging for all operations",
    )
    audit_fields: tuple[str, ...] = Field(
        default=(
            "created_at", "created_by", "modified_at",
            "modified_by", "action", "details",
        ),
        description="Mandatory audit field names",
    )

    @field_validator("allowed_registries", "prohibited_paths",
                     "drop_capabilities", "audit_fields", mode="before")
    @classmethod
    def _coerce_tuples(cls, v: Any) -> tuple:
        if v is None:
            return ()
        return tuple(v)

    @field_validator("allowed_registries", "dns_servers", "prohibited_paths",
                     mode="after")
    @classmethod
    def _no_empty_strings(cls, v: tuple) -> tuple:
        for item in v:
            if not item or not isinstance(item, str):
                raise ValueError("All items must be non-empty strings")
        return v


class ResourceLimits(BaseModel):
    """Resource limit configuration derived from isolation policy."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    memory_limit_bytes: int
    cpu_quota: int | None
    pids_limit: int
    max_execution_seconds: int
    max_concurrent: int

    @classmethod
    def from_policy(cls, policy: IsolationPolicy) -> ResourceLimits:
        """Build ResourceLimits from an IsolationPolicy instance."""
        memory_bytes = policy.memory_limit_mb * 1024 * 1024
        cpu_quota = policy.cpu_quota
        if cpu_quota is None and policy.cpu_limit_percent is not None:
            cpu_quota = int(100000 * policy.cpu_limit_percent / 100)
        return cls(
            memory_limit_bytes=memory_bytes,
            cpu_quota=cpu_quota,
            pids_limit=policy.pids_limit,
            max_execution_seconds=policy.max_execution_seconds,
            max_concurrent=policy.max_concurrent_simulations,
        )


class EnvironmentStatus(str, Enum):
    """Current status of a simulation environment."""
    CREATED = "created"
    CONFIGURING = "configuring"
    READY = "ready"
    RUNNING = "running"
    PAUSED = "paused"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ISOLATING = "isolating"
    CLEANING = "cleaning"


class EnvironmentMetadata(BaseModel):
    """Audit metadata for environment operations."""
    model_config = ConfigDict(extra="forbid")
    environment_id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC))
    created_by: str = Field(default="system")
    modified_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC))
    modified_by: str = Field(default="system")
    action: str = Field(default="initialization")
    details: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str | None = Field(
        default=None,
        description="Correlation ID for multi-environment workflows",
    )

    def update(self, action: str,
               details: dict[str, Any] | None = None) -> EnvironmentMetadata:
        object.__setattr__(self, "modified_at", datetime.now(UTC))
        object.__setattr__(self, "modified_by",
                           os.environ.get("USER", "system"))
        object.__setattr__(self, "action", action)
        if details:
            object.__setattr__(self, "details",
                               {**self.details, **details})
        return self


class EnvironmentAuditLog(BaseModel):
    """Append-only audit log for environment operations."""
    model_config = ConfigDict(extra="forbid")
    entries: list[EnvironmentMetadata] = Field(
        default_factory=list, max_length=500)

    def log(self, metadata: EnvironmentMetadata) -> None:
        self.entries.append(metadata)
        if len(self.entries) > 500:
            self.entries = self.entries[-500:]

    def get_entries_by_action(
            self, action: str) -> list[EnvironmentMetadata]:
        return [e for e in self.entries if e.action == action]

    def get_entries_by_time_range(
            self, start: datetime, end: datetime) -> list[EnvironmentMetadata]:
        return [e for e in self.entries
                if start <= e.created_at <= end]
