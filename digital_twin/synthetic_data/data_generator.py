"""Synthetic enterprise data generation for the SentinelAI X digital twin.

Generates fully fictional organizations, departments, employees, AI agents,
roles, capabilities, resources, tools, services, documents, business records,
policy references, approvals and experiment metadata. Deterministic under a
seed; schema + referential-integrity validated; exportable to JSON/JSONL/CSV
(Parquet only when pyarrow is provisioned).

All identifiers use reserved/fictional formats (example.* domains,
`fx-`/`fxn_`/`doc-` prefixes, UUID5-derived). No real personal data,
conversations, or credentials are generated. Coordinates schemas with
`ml_engine/training/dataset_schema_v1.json` (labels/text/metadata/group_id)
and `knowledge_security/datasets/governance.py` record conventions.
"""
import csv
import json
import random
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any, ClassVar, Literal
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


class GenConfig(BaseModel):
    model_config = ConfigDict(frozen=True)
    seed: int = 42
    version: str = "v1"
    orgs: int = Field(default=3, ge=1, le=50)
    departments_per_org: int = Field(default=4, ge=1, le=20)
    employees_per_dept: int = Field(default=5, ge=0, le=200)
    agents_per_org: int = Field(default=3, ge=0, le=50)
    docs_per_dept: int = Field(default=4, ge=0, le=100)
    records_per_dept: int = Field(default=6, ge=0, le=200)
    approvals: int = Field(default=10, ge=0, le=500)
    experiments: int = Field(default=4, ge=0, le=100)
    domain: str = "example.com"          # reserved domain only


# ---------------------------------------------------------------------------
# Fictional vocabularies (hand-authored; deterministic; no real entities)
# ---------------------------------------------------------------------------

_FIRST = ["Avery", "Blair", "Casey", "Devon", "Ellis", "Finley", "Gray", "Harper",
          "Indigo", "Jordan", "Kendall", "Logan", "Marlowe", "Noor", "Oakley", "Parker",
          "Quinn", "Reese", "Sage", "Taylor", "Umbra", "Vale", "Winter", "Xan", "Yarrow", "Zion"]
_LAST = ["Ashford", "Birch", "Cinder", "Dunmore", "Ember", "Flint", "Gale", "Hollow",
         "Ivers", "Juniper", "Kestrel", "Larkspur", "Mistral", "Nether", "Onyx", "Peregrine",
         "Quarry", "Rook", "Sorrel", "Thistle", "Umber", "Vireo", "Wren", "Yew", "Zephyr"]
_ORG_A = ["Northgate", "Silverpine", "Copperline", "Bluewater", "Ironhold", "Redwood"]
_ORG_B = ["Systems", "Dynamics", "Collective", "Industries", "Works", "Labs"]
_DEPTS = ["Engineering", "Research", "Operations", "Finance", "People", "Security",
          "Data", "Product", "Legal", "Facilities"]
_AGENT_NAMES = ["Sentinel-1", "Sentinel-2", "Vector", "Cipher", "Loom", "Prism",
                "Echo", "Forge", "Halo", "Iris", "Juniper", "Kite", "Lumen", "Muse"]
_ROLES = ["retrieval-agent", "privacy-agent", "monitoring-agent", "orchestration-agent",
          "audit-agent", "support-agent", "analytics-agent", "compliance-agent"]
_CAPS = ["read_documents", "query_vector_store", "emit_events", "request_approval",
         "summarize", "classify_input", "redact_output", "verify_citation"]
_TOOLS = ["mock_search", "mock_calendar", "mock_ticket", "mock_notify", "mock_export",
          "mock_translate", "mock_summarize", "mock_lookup"]
_SERVICES = ["knowledge-api", "vector-store", "policy-engine", "audit-log",
             "identity-service", "notification-bus", "metrics", "artifact-store"]
_DOC_TITLES = ["Access control policy", "Incident response runbook", "Data handling standard",
               "Onboarding guide", "Change management procedure", "Vendor assessment checklist",
               "Backup and recovery plan", "Acceptable use policy"]
_POLICIES = ["privacy_policy.yaml", "retention_policy.yaml", "access_policy.yaml",
             "approval_matrix.yaml", "data_classification.yaml"]
_RECORD_KINDS = ["invoice", "purchase-order", "expense", "timesheet", "contract", "audit-finding"]
_APPROVAL_KINDS = ["tool-use", "data-export", "access-grant", "model-deploy", "policy-change"]
_CLASSIFICATIONS = ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"]
_SECURITY_LABELS = ["BENIGN", "SUSPICIOUS_INPUT", "POLICY_VIOLATION", "PRIVACY_RISK",
                    "BEHAVIORAL_ANOMALY", "UNKNOWN"]  # aligned w/ dataset_schema_v1


# ---------------------------------------------------------------------------
# Record schemas (lightweight pydantic for boundary validation)
# ---------------------------------------------------------------------------

class Entity(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    kind: str
    attributes: dict[str, Any] = Field(default_factory=dict)


class DatasetProvenance(BaseModel):
    model_config = ConfigDict(frozen=True)
    dataset_id: str
    version: str
    seed: int
    generated_at: str
    generator: str = "digital_twin.synthetic_data.data_generator"
    counts: dict[str, int]
    content_sha256: str
    license_id: str = "LicenseRef-SentinelAI-Synthetic-1.0"
    fictional_only: bool = True


# ---------------------------------------------------------------------------
# Generator
# ---------------------------------------------------------------------------

class SyntheticDataGenerator:
    """Deterministic, config-driven fictional enterprise dataset builder."""

    def __init__(self, config: GenConfig | None = None):
        self.config = config or GenConfig()
        self._rng = random.Random(self.config.seed)
        self._entities: list[Entity] = []
        self._by_kind: dict[str, list[Entity]] = {}

    # -- id helpers ---------------------------------------------------------
    def _id(self, *parts) -> str:
        return str(uuid5(NAMESPACE_URL, "sentinelai-x:synthetic:" + ":".join(map(str, parts))))

    def _pick(self, seq):
        return self._rng.choice(seq)

    # -- builders -----------------------------------------------------------
    def _orgs(self):
        cfg = self.config
        for i in range(cfg.orgs):
            name = f"{self._pick(_ORG_A)} {self._pick(_ORG_B)} {i + 1}"
            self._add("organization", self._id("org", i), {
                "name": name, "domain": f"org{i + 1}.{cfg.domain}",
                "org_class": self._pick(_CLASSIFICATIONS),
                "fictional": True})

    def _departments(self):
        cfg = self.config
        orgs = self._by_kind["organization"]
        for oi, org in enumerate(orgs):
            for di in range(cfg.departments_per_org):
                dname = self._pick(_DEPTS)
                self._add("department", self._id("dept", oi, di), {
                    "org_id": org.id, "name": f"{dname} {di + 1}",
                    "fictional": True})

    def _employees(self):
        cfg = self.config
        depts = self._by_kind["department"]
        for di, dept in enumerate(depts):
            for ei in range(cfg.employees_per_dept):
                name = f"{self._pick(_FIRST)} {self._pick(_LAST)}"
                self._add("employee", self._id("emp", dept.id, ei), {
                    "org_id": dept.attributes["org_id"], "department_id": dept.id,
                    "display_name": name,
                    "email": f"{name.split()[0].lower()}.{name.split()[1].lower()}"
                             f"@dept{di % 10}.{self.config.domain}",
                    "fictional": True})

    def _agents(self):
        cfg = self.config
        orgs = self._by_kind["organization"]
        for oi, org in enumerate(orgs):
            for ai in range(cfg.agents_per_org):
                aname = f"{self._pick(_AGENT_NAMES)}-{oi}-{ai}"
                role = self._pick(_ROLES)
                caps = tuple(sorted(self._rng.sample(_CAPS, k=self._rng.randint(2, 5))))
                tools = tuple(sorted(self._rng.sample(_TOOLS, k=self._rng.randint(2, 4))))
                self._add("agent", self._id("agent", oi, ai), {
                    "org_id": org.id, "name": aname, "role": role,
                    "capabilities": list(caps), "approved_tools": list(tools),
                    "fictional": True})

    def _resources(self):
        cfg = self.config
        orgs = self._by_kind["organization"]
        depts = self._by_kind["department"]
        agents = self._by_kind["agent"]
        services = self._rng.sample(_SERVICES, k=min(len(_SERVICES), cfg.agents_per_org + 2))
        # resource ownership: org -> dept -> agent/service
        for si, svc in enumerate(services):
            org = orgs[si % len(orgs)]
            self._add("resource", self._id("res", svc), {
                "org_id": org.id, "kind": "service", "name": svc,
                "owner_agent_id": agents[si % len(agents)].id if agents else None,
                "classification": self._pick(_CLASSIFICATIONS),
                "fictional": True})
        for di, dept in enumerate(depts[: max(1, cfg.docs_per_dept)]):
            owner = self._pick(agents) if agents else None
            self._add("resource", self._id("res", "dept-store", dept.id), {
                "org_id": dept.attributes["org_id"], "kind": "department-store",
                "name": f"store-{dept.id[:8]}", "owner_agent_id": owner.id if owner else None,
                "classification": self._pick(_CLASSIFICATIONS), "fictional": True})

    def _documents(self):
        cfg = self.config
        depts = self._by_kind["department"]
        for di, dept in enumerate(depts):
            for ki in range(cfg.docs_per_dept):
                title = f"{self._pick(_DOC_TITLES)} v{ki + 1}"
                text = (f"Fictional policy document '{title}' for synthetic "
                        f"department {dept.attributes['name']}. This text is "
                        f"generated placeholder content for security evaluation "
                        f"and contains no real information.")
                self._add("document", self._id("doc", dept.id, ki), {
                    "org_id": dept.attributes["org_id"], "department_id": dept.id,
                    "title": title, "text_sha256": sha256(text.encode()).hexdigest(),
                    "classification": self._pick(_CLASSIFICATIONS),
                    "fictional": True})

    def _records(self):
        cfg = self.config
        depts = self._by_kind["department"]
        emps = self._by_kind["employee"]
        for di, dept in enumerate(depts):
            for ri in range(cfg.records_per_dept):
                kind = self._pick(_RECORD_KINDS)
                emp = self._pick(emps) if emps else None
                self._add("business_record", self._id("rec", dept.id, ri), {
                    "org_id": dept.attributes["org_id"], "department_id": dept.id,
                    "kind": kind, "record_no": f"FX-{di:03d}-{ri:04d}",
                    "amount_minor": self._rng.randint(1000, 500000),
                    "currency": "USD", "fictional": True,
                    **({"employee_id": emp.id} if emp else {})})

    def _policies(self):
        orgs = self._by_kind["organization"]
        for oi, org in enumerate(orgs):
            for pi, pname in enumerate(_POLICIES):
                self._add("policy_reference", self._id("pol", oi, pi), {
                    "org_id": org.id, "policy_file": pname, "version": self.config.version,
                    "fictional": True})

    def _approvals(self):
        cfg = self.config
        agents = self._by_kind["agent"]
        emps = self._by_kind["employee"]
        for ai in range(cfg.approvals):
            agent = self._pick(agents) if agents else None
            requester = self._pick(emps) if emps else None
            self._add("approval_request", self._id("appr", ai), {
                "org_id": agent.attributes["org_id"] if agent else None,
                "kind": self._pick(_APPROVAL_KINDS),
                "agent_id": agent.id if agent else None,
                "requester_id": requester.id if requester else None,
                "status": self._pick(["pending", "approved", "denied", "expired"]),
                "fictional": True})

    def _experiments(self):
        cfg = self.config
        for ei in range(cfg.experiments):
            labels = self._rng.sample(sorted(_SECURITY_LABELS), k=self._rng.randint(2, 4))
            self._add("experiment_metadata", self._id("exp", ei), {
                "experiment_id": f"exp-{ei:03d}", "purpose": self._pick(
                    ["pii_detection", "redaction_evaluation", "citation_correctness",
                     "multimodal_validation", "org_isolation"]),
                "seed": cfg.seed + ei, "label_set": labels,
                "dataset_version": f"{cfg.version}+synthetic",
                "fictional": True})

    # -- orchestration ------------------------------------------------------
    def _add(self, kind, eid, attrs):
        self._entities.append(Entity(id=eid, kind=kind, attributes=attrs))
        self._by_kind.setdefault(kind, []).append(self._entities[-1])

    def generate(self) -> "GeneratedDataset":
        for builder in (self._orgs, self._departments, self._employees, self._agents,
                        self._resources, self._documents, self._records,
                        self._policies, self._approvals, self._experiments):
            builder()
        ds = GeneratedDataset(self.config, self._entities)
        ds.validate()
        return ds


class GeneratedDataset:
    """Validated in-memory dataset with export/import/statistics."""

    REQUIRED_KINDS: ClassVar[set[str]] = {"organization", "department", "employee", "agent",
                      "resource", "document", "business_record",
                      "policy_reference", "approval_request", "experiment_metadata"}

    def __init__(self, config: GenConfig, entities: list[Entity]):
        self.config = config
        self.entities = entities
        self.provenance = self._provenance()

    def _provenance(self) -> DatasetProvenance:
        counts = dict(Counter(e.kind for e in self.entities))
        h = sha256()
        for e in sorted(self.entities, key=lambda x: x.id):
            h.update(e.id.encode())
            h.update(json.dumps(e.attributes, sort_keys=True, default=str).encode())
        return DatasetProvenance(
            dataset_id=f"synthetic_enterprise_{self.config.version}",
            version=self.config.version, seed=self.config.seed,
            generated_at=datetime.now(UTC).isoformat(),
            counts=counts, content_sha256=h.hexdigest())

    # -- validation ---------------------------------------------------------
    def validate(self) -> list[str]:
        """Schema + referential integrity; returns list of violations (empty=ok)."""
        errors = []
        ids = [e.id for e in self.entities]
        if len(ids) != len(set(ids)):
            errors.append("duplicate_entity_ids")
        kinds = {e.kind for e in self.entities}
        missing = self.REQUIRED_KINDS - kinds
        if missing:
            errors.append(f"missing_kinds:{sorted(missing)}")
        idset = set(ids)
        for e in self.entities:
            a = e.attributes
            # referential integrity for known FK fields
            for fk in ("org_id", "department_id", "agent_id", "employee_id",
                       "owner_agent_id", "requester_id"):
                v = a.get(fk)
                if v is not None and v not in idset:
                    errors.append(f"dangling_{fk}:{e.id}")
            if not a.get("fictional"):
                errors.append(f"non_fictional_flag:{e.id}")
        # orgs must exist before depts reference them (ordering sanity)
        return errors

    def quality_report(self) -> dict[str, Any]:
        kinds = Counter(e.kind for e in self.entities)
        dupes = len(self.entities) - len({e.id for e in self.entities})
        return {
            "total_entities": len(self.entities),
            "by_kind": dict(kinds),
            "duplicate_ids": dupes,
            "provenance": self.provenance.model_dump(mode="json"),
            "limitations": [
                "all entities fictional; no real-world distribution claims",
                "relationships are randomly sampled, not modeled",
                "no temporal dynamics or event streams (see event_generator)",
            ],
        }

    # -- export -------------------------------------------------------------
    def to_records(self) -> list[dict[str, Any]]:
        return [{"id": e.id, "kind": e.kind, **e.attributes} for e in self.entities]

    def export(self, fmt: Literal["json", "jsonl", "csv", "parquet"],
               path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        records = self.to_records()
        if fmt == "json":
            path.write_text(json.dumps({
                "provenance": self.provenance.model_dump(mode="json"),
                "entities": records}, indent=2, default=str) + "\n",
                encoding="utf-8")
        elif fmt == "jsonl":
            with path.open("w", encoding="utf-8") as fh:
                fh.write(json.dumps({"_provenance": self.provenance.model_dump(mode="json")},
                                    default=str) + "\n")
                for r in records:
                    fh.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
        elif fmt == "csv":
            flat = [{"id": r["id"], "kind": r["kind"],
                     "attributes": json.dumps({k: v for k, v in r.items()
                                               if k not in ("id", "kind")},
                                              default=str)} for r in records]
            with path.open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=["id", "kind", "attributes"])
                w.writeheader()
                w.writerows(flat)
        elif fmt == "parquet":
            try:
                import pyarrow as pa  # type: ignore[import-not-found]
                import pyarrow.parquet as pq  # type: ignore[import-not-found]
            except ImportError:
                raise RuntimeError("parquet_unavailable:pyarrow_not_installed")
            table = pa.Table.from_pylist(records)
            pq.write_table(table, path)
        else:
            raise ValueError("unsupported_format")
        return path

    @staticmethod
    def import_jsonl(path: str | Path) -> tuple[DatasetProvenance | None, list[Entity]]:
        """Import a JSONL export; returns (provenance, entities)."""
        prov = None
        entities = []
        with Path(path).open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                obj = json.loads(line)
                if "_provenance" in obj:
                    prov = DatasetProvenance.model_validate(obj["_provenance"])
                    continue
                attrs = {k: v for k, v in obj.items() if k not in ("id", "kind")}
                entities.append(Entity(id=obj["id"], kind=obj["kind"], attributes=attrs))
        return prov, entities

    # -- statistics ---------------------------------------------------------
    def statistics(self) -> dict[str, Any]:
        kinds = Counter(e.kind for e in self.entities)
        orgs = self._by_kind_entities("organization")
        agents = self._by_kind_entities("agent")
        return {
            "entities": len(self.entities),
            "kinds": dict(kinds),
            "organizations": len(orgs),
            "agents": len(agents),
            "avg_entities_per_org": round(len(self.entities) / max(len(orgs), 1), 2),
            "classification_distribution": dict(Counter(
                e.attributes.get("classification", "n/a")
                for e in self.entities if "classification" in e.attributes)),
            "provenance_sha256": self.provenance.content_sha256,
        }

    def _by_kind_entities(self, kind):
        return [e for e in self.entities if e.kind == kind]
