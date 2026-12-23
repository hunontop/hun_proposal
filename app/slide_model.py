# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

APP = Path(__file__).resolve().parent
SCHEMAS = APP / "schemas"


def _load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def validate(doc: dict, schema_name: str = "slide_model") -> list[str]:
    schema = _load_json(SCHEMAS / f"{schema_name}.schema.json")
    try:
        import jsonschema

        errs = sorted(
            jsonschema.Draft7Validator(schema).iter_errors(doc),
            key=lambda e: list(e.path),
        )
        return [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in errs]
    except ImportError:

        problems: list[str] = []
        for key in schema.get("required", []):
            if key not in doc:
                problems.append(f"(root): 필수 키 누락 '{key}'")
        return problems


def slide_ids(doc: dict) -> set[int]:
    return {s["slide_id"] for s in doc.get("slides", []) if "slide_id" in s}


def cross_validate(stage_docs: dict[str, dict]) -> list[str]:
    problems: list[str] = []
    sets = {name: slide_ids(doc) for name, doc in stage_docs.items()}
    if not sets:
        return problems
    union: set[int] = set().union(*sets.values())
    for name, ids in sets.items():
        missing = union - ids
        if missing:
            problems.append(f"단계 {name}: slide_id 누락 {sorted(missing)}")
    return problems


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("사용: python slide_model.py <deck.json> [schema_name]")
        raise SystemExit(1)
    name = sys.argv[2] if len(sys.argv) > 2 else "slide_model"
    errors = validate(_load_json(sys.argv[1]), name)
    if errors:
        print(f"[검증 실패] {len(errors)}건")
        for e in errors:
            print(f"  - {e}")
        raise SystemExit(2)
    print("[검증 통과]")
