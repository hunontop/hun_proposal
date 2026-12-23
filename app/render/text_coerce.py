# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from typing import Any


LABEL_KEYS = ("label", "name", "title", "term", "key", "step", "phase")
DETAIL_KEYS = ("description", "detail", "desc", "text", "summary", "value", "note", "content")


records: list[str] = []


def as_text(x: Any) -> str:
    if x is None:
        return ""
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        label = next((str(x[k]) for k in LABEL_KEYS if x.get(k)), "")
        detail = next((str(x[k]) for k in DETAIL_KEYS if x.get(k)), "")
        if not label and not detail:

            detail = " · ".join(str(v) for v in x.values() if v not in (None, "", [], {}))
        records.append(f"객체→문자열 코어스: {json.dumps(x, ensure_ascii=False)[:120]}")
        return f"{label}: {detail}" if (label and detail) else (label or detail)
    if isinstance(x, (list, tuple)):
        records.append(f"배열→문자열 코어스: {json.dumps(list(x), ensure_ascii=False, default=str)[:120]}")
        return " · ".join(as_text(i) for i in x if i not in (None, ""))
    return str(x)


def reset() -> None:
    records.clear()


def drain() -> list[str]:
    out = list(dict.fromkeys(records))
    records.clear()
    return out
