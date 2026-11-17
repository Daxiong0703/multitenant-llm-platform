from __future__ import annotations

import json
import sys
from pathlib import Path


WORKER = Path(__file__).resolve().parents[1]
PROJECT = WORKER.parent
sys.path.insert(0, str(WORKER))

from app.contracts import TaskEnvelope, TaskResult  # noqa: E402


def write_schema(name: str, schema: dict[str, object]) -> None:
    output = PROJECT / "contracts" / name
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(schema, indent=2), encoding="utf-8")
    print(output)


def main() -> None:
    write_schema("task-envelope.schema.json", TaskEnvelope.model_json_schema())
    write_schema("task-result.schema.json", TaskResult.model_json_schema())


if __name__ == "__main__":
    main()
