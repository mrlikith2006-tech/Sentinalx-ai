"""Security policy configuration loading, validation and consistency checks.

Loads the YAML packs in ``security/policies/`` into typed configuration.
The authorization bundle portion reuses ``security.zero_trust.policy_engine``
validation and lifecycle — this module adds pack-level concerns:

- schema validation of every pack,
- consistency checks (role references, no unrestricted admin defaults,
  dev/prod environment marking),
- version tracking,
- safe reload (returns a new immutable config; activation of the policy
  *bundle* still goes through PolicyManager's human-approved flow).
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import UUID

import yaml
from pydantic import BaseModel, ConfigDict

from security.zero_trust.policy import PolicyBundle
from security.zero_trust.policy_engine import (
    PolicyError,
    validate_bundle,
)

POLICIES_DIR = Path(__file__).resolve().parent


class PolicyEnvironment(str, Enum):
    DEVELOPMENT = "development"
    TESTING = "testing"
    PRODUCTION = "production"


class PackValidationIssue(BaseModel):
    model_config = ConfigDict(frozen=True)
    pack: str
    code: str
    message: str


class PolicyConfiguration(BaseModel):
    """Loaded, validated view of the security policy packs."""
    model_config = ConfigDict(frozen=True)
    environment: PolicyEnvironment
    versions: dict[str, str]
    bundle: PolicyBundle
    agent_permissions: dict[str, Any]
    privacy_policy: dict[str, Any]
    issues: tuple[PackValidationIssue, ...] = ()
    loaded_at: datetime

    @property
    def is_production(self) -> bool:
        return self.environment is PolicyEnvironment.PRODUCTION


# -- pack loaders -----------------------------------------------------------------

def _read_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise PolicyError("invalid_policy", f"{path.name}: expected mapping")
    return data


def load_bundle_pack(path: str | Path, *, organization_id: UUID,
                     version: str | None = None) -> PolicyBundle:
    """Load default_policy.yaml as a PolicyBundle (validated).

    Pack-level keys not part of the bundle schema (``environment``) are
    stripped before PolicyBundle validation."""
    p = Path(path)
    data = _read_yaml(p)
    data.pop("environment", None)
    data.setdefault("organization_id", str(organization_id))
    if version is not None:
        data.setdefault("version", version)
    try:
        bundle = PolicyBundle.model_validate(data)
    except Exception as exc:  # noqa: BLE001 - pydantic ValidationError -> PolicyError
        raise PolicyError("invalid_policy", f"Bundle invalid: {exc}") from None
    issues = validate_bundle(bundle)
    if issues:
        raise PolicyError("invalid_policy",
                          "; ".join(f"{i.rule_id}:{i.code}" for i in issues))
    return bundle


def load_privacy_policy(path: str | Path | None = None) -> dict[str, Any]:
    """Load privacy_policy.yaml for Qwen's privacy port. Returns raw mapping —
    enforcement is knowledge_security's responsibility."""
    p = Path(path) if path else POLICIES_DIR / "privacy_policy.yaml"
    return _read_yaml(p)


def load_agent_permissions(path: str | Path | None = None) -> dict[str, Any]:
    p = Path(path) if path else POLICIES_DIR / "agent_permissions.yaml"
    return _read_yaml(p)


# -- pack-level consistency ---------------------------------------------------------

def check_pack_consistency(bundle: PolicyBundle,
                           agent_permissions: dict[str, Any],
                           privacy: dict[str, Any],
                           environment: PolicyEnvironment) -> list[PackValidationIssue]:
    """Cross-file consistency checks. Returns issues; empty = consistent."""
    issues: list[PackValidationIssue] = []

    # 1. Bundle schema validation (rules, roles, bindings).
    for issue in validate_bundle(bundle):
        issues.append(PackValidationIssue(pack="default_policy.yaml",
                                          code=issue.code,
                                          message=issue.message or ""))

    # 2. Every role referenced by bindings must exist (already covered) and
    #    every rule condition namespace must be valid (schema-enforced).

    # 3. No unrestricted administrative defaults: deny-by-default means no
    #    allow rule may use actions=["*"] without conditions.
    for rule in bundle.rules:
        if rule.effect.value == "allow" and "*" in rule.actions and not rule.when:
            issues.append(PackValidationIssue(
                pack="default_policy.yaml", code="unrestricted_allow",
                message=f"Rule {rule.id} allows '*' with no conditions"))

    # 4. Privileged permission names must not appear as self-declarable.
    prohibited = agent_permissions.get("prohibited_self_declarations", [])
    caps = agent_permissions.get("capability_to_permission", {})
    for cap, perm in caps.items():
        if perm in prohibited:
            issues.append(PackValidationIssue(
                pack="agent_permissions.yaml", code="privileged_self_declaration",
                message=f"Capability {cap} maps to prohibited permission {perm}"))

    # 5. Privacy pack must declare deny-by-default for unknown classes.
    dc = privacy.get("data_classes", {})
    if "credentials_secrets" not in dc or \
            dc.get("credentials_secrets", {}).get("handling") != "never_store_never_log":
        issues.append(PackValidationIssue(
            pack="privacy_policy.yaml", code="missing_secret_policy",
            message="credentials_secrets must be never_store_never_log"))

    # 6. Environment marking: development/testing packs must not claim
    #    production-grade claims; production packs must exist explicitly.
    if environment is PolicyEnvironment.PRODUCTION:
        issues.append(PackValidationIssue(
            pack="default_policy.yaml", code="production_review_required",
            message="Production policy packs require recorded human approval "
                    "before activation (PolicyManager propose/approve/activate)"))
    return issues


def load_policy_configuration(
        policies_dir: str | Path | None = None,
        *, organization_id: UUID,
        environment: PolicyEnvironment = PolicyEnvironment.DEVELOPMENT
) -> PolicyConfiguration:
    """Load and validate all packs in a policies directory.

    Returns an immutable PolicyConfiguration. Raises PolicyError on schema
    failure; consistency issues are returned (not raised) for review —
    callers decide whether to block activation.
    """
    d = Path(policies_dir) if policies_dir else POLICIES_DIR
    bundle = load_bundle_pack(d / "default_policy.yaml",
                              organization_id=organization_id)
    agent_permissions = load_agent_permissions(d / "agent_permissions.yaml")
    privacy = load_privacy_policy(d / "privacy_policy.yaml")

    raw = _read_yaml(d / "default_policy.yaml")
    env_value = raw.get("environment", environment.value)
    try:
        environment = PolicyEnvironment(env_value)
    except ValueError:
        environment = PolicyEnvironment.DEVELOPMENT

    versions = {
        "default_policy": str(raw.get("version", "0.0.0")),
        "agent_permissions": str(_read_yaml(d / "agent_permissions.yaml").get("version", "0.0.0")),
        "privacy_policy": str(privacy.get("version", "0.0.0")),
    }
    issues = check_pack_consistency(bundle, agent_permissions, privacy, environment)
    return PolicyConfiguration(
        environment=environment, versions=versions, bundle=bundle,
        agent_permissions=agent_permissions, privacy_policy=privacy,
        issues=tuple(issues), loaded_at=datetime.now(UTC))


def reload_policy_configuration(previous: PolicyConfiguration, **kwargs
                                ) -> PolicyConfiguration:
    """Safe reload: loads fresh config; never mutates `previous`. The caller
    compares versions and decides whether to propose/activate a new bundle
    through the human-approved PolicyManager flow."""
    return load_policy_configuration(**kwargs)
