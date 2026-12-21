"""Rewrites schemas/ from the models. Run after changing src/refault/contract.py."""
import json
from pathlib import Path

from refault.contract import JobResult, JobSpec, TestCase

SCHEMAS = {"testcase.v1": TestCase, "job.v1": JobSpec, "result.v1": JobResult}

if __name__ == "__main__":
    out = Path(__file__).resolve().parent.parent / "schemas"
    for name, model in SCHEMAS.items():
        text = json.dumps(model.model_json_schema(mode="serialization"), indent=2) + "\n"
        (out / f"{name}.schema.json").write_text(text, encoding="utf-8")
