"""Run from repository root: python -m backend.contracts.v1.validate."""
import argparse
import hashlib
import json
from pathlib import Path
from uuid import UUID

from fastapi.routing import APIRoute
from pydantic import TypeAdapter

from backend.config import Settings
from backend.contracts import gateway, interfaces, rest, runtime_agents, security_events
from backend.contracts.export_api import schemas
from backend.contracts.v1 import handoff_types
from backend.core import risk_engine
from backend.main import create_app

HERE = Path(__file__).resolve().parent
CONTRACTS = HERE.parent
ROOT = CONTRACTS.parents[1]
MODULES = {"gateway": gateway, "interfaces": interfaces, "rest": rest, "runtime": runtime_agents,
           "event": security_events, "risk": risk_engine, "handoff": handoff_types}
SPECIAL = {"str": str, "none": type(None), "uuid-list": tuple[UUID, ...],
           "experiment-envelope": interfaces.Envelope[rest.Page[rest.Experiment]],
           "benchmark-envelope": interfaces.Envelope[rest.Page[rest.Benchmark]],
           "status-envelope": interfaces.Envelope[interfaces.Status],
           "dashboard-envelope": interfaces.Envelope[rest.Dashboard]}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def resolve(name):
    if name in SPECIAL:
        return SPECIAL[name]
    module, symbol = name.split(".")
    return getattr(MODULES[module], symbol)


def validate_examples():
    catalog = read(HERE / "examples.json")
    require(catalog["version"] == "1.0.0", "Unexpected catalog version")
    exported = schemas()
    event_schema = security_events.Event.model_json_schema()
    event_schema["required"] = sorted(event_schema["properties"])
    exported["events.json"] = event_schema
    for filename, generated in exported.items():
        require(read(CONTRACTS / filename) == generated, f"Export drift: {filename}")
    routes = {(r.path, method): r for r in create_app(Settings()).routes if isinstance(r, APIRoute)
              for method in r.methods}
    examples = catalog["examples"]
    require(len({e["id"] for e in examples}) == len(examples), "Duplicate example ID")
    require({e["owner"] for e in examples} == {"Devin", "DeepSeek", "Qwen", "Cline", "OpenCode", "Copilot", "Claude"},
            "Missing owner")
    for e in examples:
        for part in (*e["inputs"].values(), e["output"]):
            TypeAdapter(resolve(part["schema"])).validate_json(json.dumps(part["value"]))
        if "path" in e:
            route = routes[e["path"], e["method"]]
            response = e["output"]["value"]
            if e["profile"] == "submission":
                require(route.status_code == 202, e["path"])
                body = exported["openapi.yaml"]["paths"][e["path"]]["post"]["requestBody"]
                ref = body["content"]["application/json"]["schema"]["$ref"]
                expected = resolve(e["inputs"]["body"]["schema"]).__name__
                require(ref == f"#/components/schemas/{expected}", e["path"])
                response = {"request_id": str(UUID(int=1)), "data": response}
            TypeAdapter(route.response_model).validate_json(json.dumps(response))
    return len(examples)


def fingerprints():
    files = sorted([ROOT / "AGENTS.md", *CONTRACTS.glob("*.py"), *CONTRACTS.glob("*.json"), *CONTRACTS.glob("*.yaml"),
                    *CONTRACTS.glob("*.md"), *(p for p in HERE.iterdir() if p.is_file() and p.name != "freeze.json"),
                    *(ROOT / "docs/agent_handoffs").glob("*.md")])
    # Normalize text newlines so that a Windows checkout reproduces the release.
    return {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_text(encoding="utf-8").encode()).hexdigest()
            for p in files}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidate", action="store_true", help="validate examples and exports before freezing")
    args = parser.parse_args()
    count = validate_examples()
    if not args.candidate:
        freeze = read(HERE / "freeze.json")
        require(freeze["version"] == "1.0.0" and freeze["state"] == "frozen", "Unexpected release")
        require(fingerprints() == freeze["sha256_lf_utf8"], "Frozen files changed; review a new version")
    print(f"{count} synthetic exchanges and three wire exports validated")


if __name__ == "__main__":
    main()
