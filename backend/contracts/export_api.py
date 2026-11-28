"""Regenerate the frontend REST and WebSocket schemas from their runtime definitions."""
import json
from pathlib import Path
from typing import Annotated

from pydantic import Field, TypeAdapter

from backend.contracts.security_events import DashboardConnected, DashboardNotification
from backend.main import create_app
from backend.config import Settings


def schemas() -> dict[str, dict]:
    frames = TypeAdapter(Annotated[DashboardConnected | DashboardNotification, Field(discriminator="type")])
    return {
        "openapi.yaml": create_app(Settings()).openapi(),
        "dashboard_frames.json": frames.json_schema(mode="serialization"),
    }


if __name__ == "__main__":
    for name, schema in schemas().items():
        Path(__file__).with_name(name).write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
