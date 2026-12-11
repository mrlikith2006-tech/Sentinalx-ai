"""Generate fictional topology and project Cline's recorded research results."""

import json
from pathlib import Path

from digital_twin.scenarios.normal_operations.scenario import SCENARIO_REGISTRY
from digital_twin.synthetic_data.data_generator import GenConfig, SyntheticDataGenerator

root = Path(__file__).resolve().parents[2]
output = root / "frontend/src/components/digital-twin/artifacts.json"
config = GenConfig(orgs=2, departments_per_org=3, employees_per_dept=2,
                   agents_per_org=2, docs_per_dept=2, seed=42)
dataset = SyntheticDataGenerator(config).generate()
fields = {
    "organization": ("name",),
    "department": ("name", "org_id"),
    "agent": ("name", "org_id", "role", "capabilities", "approved_tools"),
    "resource": ("name", "org_id", "kind", "classification", "owner_agent_id"),
}
entities = [
    {"id": item.id, "kind": item.kind,
     **{key: item.attributes[key] for key in fields[item.kind]}}
    for item in dataset.entities if item.kind in fields
]
research = json.loads((root / "digital_twin/research_eval/results/phase5_research_results.json")
                      .read_text(encoding="utf-8"))
report = {
    "dataset": dataset.provenance.model_dump(mode="json"),
    "config": config.model_dump(mode="json", exclude={"domain"}),
    "entities": entities,
    "scenarios": [
        spec.model_dump(mode="json", include={
            "scenario_id", "objective", "participants", "resources",
            "expected_outcomes", "seed", "time_limit_seconds",
        }) for spec in SCENARIO_REGISTRY.values()
    ],
    "research": research,
}
output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
