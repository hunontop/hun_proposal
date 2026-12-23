# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

FILE = "deck_form.json"
DRAW = {
    "ai": "AI 그림 덱 — 본문을 이미지 모델이 그린다",
    "hand": "직접 짠 디자인 — HTML로 짠 장을 그대로 최종본으로 쓴다(그림 생성 없음)",
}
DRAW_ROUTE = {"ai": "image_infographic", "hand": "html_editable"}
MOTION = {
    True: "움직이는 덱으로도 낸다 — 간지·글 장을 층으로 움직인다(그림 장은 그대로)",
    False: "움직이지 않는 덱만",
}


ALLOW = {
    "image": "그림",
    "html": "HTML 조판",
    "drawn": "맞춤장",
    "motion": "움직임",
}
DEFAULT_ALLOW = {"image": True, "html": True, "drawn": True, "motion": False}

ASK = ("이 덱에서 쓸 수 있는 방식을 켜 주세요(여러 개): 그림 / HTML 조판 / 맞춤장 / 움직임 — "
       "장마다 추천은 켜 둔 방식 안에서만 고릅니다")


class DeckFormError(ValueError):
    pass


def path(run: Path) -> Path:
    return Path(run) / FILE


def load(run: Path) -> "dict | None":
    p = path(run)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict):
        return None
    if isinstance(doc.get("allow"), dict):
        allow = {k: bool(doc["allow"].get(k)) for k in ALLOW}
        doc["allow"] = allow
        doc["draw"] = "ai" if (allow["image"] or allow["drawn"]) else "hand"
        doc["motion"] = allow["motion"]
        return doc
    if doc.get("draw") not in DRAW:
        return None
    doc["motion"] = bool(doc.get("motion"))
    doc["allow"] = allow_from_legacy(doc["draw"], doc["motion"])
    return doc


def allow_from_legacy(draw: str, motion: bool) -> dict:
    return {"image": draw == "ai", "html": True, "drawn": False, "motion": bool(motion)}


def allowed(run: Path) -> dict:
    doc = load(run)
    return dict(doc["allow"]) if doc else dict(DEFAULT_ALLOW)


def record_allow(run: Path, allow: dict, by: str = "dashboard") -> dict:
    if not isinstance(allow, dict):
        raise DeckFormError("allow는 {image, html, drawn, motion: true|false} 꼴이어야 한다")
    bad = [k for k in allow if k not in ALLOW]
    if bad:
        raise DeckFormError(f"모르는 방식 {bad} - {', '.join(ALLOW)} 중에서")
    a = {k: bool(allow.get(k, DEFAULT_ALLOW[k])) for k in ALLOW}
    if not (a["image"] or a["html"] or a["drawn"]):
        raise DeckFormError("그림 · HTML 조판 · 맞춤장 중 하나는 켜 두어야 한다")
    draw = "ai" if (a["image"] or a["drawn"]) else "hand"
    doc = {"allow": a, "draw": draw, "motion": a["motion"], "decided_by": by,
           "decided_at": dt.datetime.now().isoformat(timespec="seconds")}
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    import pipeline_state
    _route, mode = pipeline_state.render_route(run)
    pipeline_state.set_render_route(run, DRAW_ROUTE[draw], mode, chosen_by=f"deck_form:{by}")
    return load(run)


def parse_motion(value: Any) -> bool:
    v = str(value).strip().lower()
    if v in ("yes", "y", "true", "1", "예", "네", "on"):
        return True
    if v in ("no", "n", "false", "0", "아니요", "아니오", "off"):
        return False
    raise DeckFormError(f"움직임 「{value}」 - yes 또는 no")


def record(run: Path, draw: str, motion: Any, by: str = "chat") -> dict:
    draw = str(draw).strip().lower()
    if draw not in DRAW:
        raise DeckFormError(f"그리는 방식 「{draw}」 - ai 또는 hand")
    motion = motion if isinstance(motion, bool) else parse_motion(motion)
    doc = {"draw": draw, "motion": motion, "allow": allow_from_legacy(draw, motion), "decided_by": by,
           "decided_at": dt.datetime.now().isoformat(timespec="seconds")}
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    import pipeline_state
    _route, mode = pipeline_state.render_route(run)
    pipeline_state.set_render_route(run, DRAW_ROUTE[draw], mode, chosen_by=f"deck_form:{by}")
    return doc


def describe(doc: "dict | None") -> str:
    if not doc:
        return "아직 안 정함(기본: 그림 · HTML 조판)"
    a = doc.get("allow") or allow_from_legacy(doc["draw"], doc["motion"])
    on = [ALLOW[k] for k in ALLOW if a.get(k)]
    return "쓸 수 있는 방식: " + " · ".join(on)


def wireframe_block(run: Path) -> str:
    doc = load(run)
    if not doc or not doc["motion"]:
        return ""
    return "\n".join([
        "## 움직이는 덱 표시 `motion` — 장마다 true/false (사람이 「움직이는 덱으로도 낸다」고 정했다)",
        "- 움직임은 **간지와 그림이 아닌 장**에만 넣는다(사용자 원칙). 사진·캡처·삽화가 주인공인 장은 false.",
        "- true 후보: 글 칸이 차례로 읽히는 장(walk), 표, 핵심 수치 하나가 커지는 장(build), 목록이 쌓이는 장.",
        "- true인 장은 글을 그림에 굽지 않는 배치를 고른다 — 칸마다 글이 떨어져 있어야 층으로 따로 움직인다.",
        "- 각 장 항목에 `\"motion\": true|false`를 적는다. 표지·간지는 움직이는 덱이 자동으로 다룬다(적지 않아도 된다).",
    ])


def ref_board_line(run: Path) -> str:
    doc = load(run)
    if not doc or not doc["motion"]:
        return ""
    return ("- 이 덱은 **움직이는 덱으로도 낸다** — 글 장은 글이 HTML 글자로 남는 방식(catalog·bespoke)을 앞세운다 "
            "(그림이 주인공인 장은 움직이지 않는다).")


def motion_slides(run: Path) -> "list[int]":
    try:
        wf = json.loads((Path(run) / "wireframe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for e in wf.get("slides") or []:
        if isinstance(e, dict) and e.get("motion") is True and str(e.get("slide_id")).isdigit():
            out.append(int(e["slide_id"]))
    return sorted(out)
