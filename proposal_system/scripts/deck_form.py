# -*- coding: utf-8 -*-
"""덱 형태 — 초반에 한 번 정한다: 어떻게 그릴지 · 움직이는 덱으로도 낼지 (마찰 74, 1.14).

사용자 원문(2026-12-21): 「움직이는 덱이 움직이지 않더라도 직접 그려서 만든 디자인도 마음에 들기도
했거든. 각각을 구분해줘.」 → 둘은 **따로 고르는 두 축**이다.

  그리는 방식(draw)
    ai   — AI 그림 덱: 본문을 이미지 모델이 그린다(이미지 라우트 image_infographic)
    hand — 직접 짠 디자인: HTML로 짠 장을 그대로 최종본으로 쓴다(그림 생성 없음, html_editable 라우트)
  움직임(motion)
    yes  — 움직이는 덱으로도 낸다(`tools/motion_deck.py` — 간지·글 장을 층으로 움직인다. 그림 장은 그대로)
    no   — 움직이지 않는 덱만

정하는 때: 스켈레톤을 보여 주는 정지 화면(골격을 정하기 전)에 `go`가 세션에게 「채팅으로 한 번 물어라」를
알린다. 대시보드 run 화면에서도 고를 수 있다. 답은 `deck_form.json`에 남고, 그리는 방식은 렌더 라우트를
정한다. 움직임 = yes면 뼈대가 장마다 `motion`(움직일 장인가)을 표시하고 `motion_deck --suggest`가 그 표시를
읽는다. 답이 없으면 종전과 같다(기본 라우트 그대로, 움직임 표시 없음).
"""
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
ASK = ("이 덱을 어떻게 만들까요? ① 그리는 방식: AI가 그린 그림 덱 / 직접 짠 디자인(HTML 그대로) "
       "② 움직이는 덱으로도 낼까요: 예 / 아니요")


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
    if not isinstance(doc, dict) or doc.get("draw") not in DRAW:
        return None
    doc["motion"] = bool(doc.get("motion"))
    return doc


def parse_motion(value: Any) -> bool:
    v = str(value).strip().lower()
    if v in ("yes", "y", "true", "1", "예", "네", "on"):
        return True
    if v in ("no", "n", "false", "0", "아니요", "아니오", "off"):
        return False
    raise DeckFormError(f"움직임 「{value}」 - yes 또는 no")


def record(run: Path, draw: str, motion: Any, by: str = "chat") -> dict:
    """답을 남기고 그리는 방식대로 렌더 라우트를 정한다."""
    draw = str(draw).strip().lower()
    if draw not in DRAW:
        raise DeckFormError(f"그리는 방식 「{draw}」 - ai 또는 hand")
    motion = motion if isinstance(motion, bool) else parse_motion(motion)
    doc = {"draw": draw, "motion": motion, "decided_by": by,
           "decided_at": dt.datetime.now().isoformat(timespec="seconds")}
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    import pipeline_state  # sibling, 지연 임포트
    _route, mode = pipeline_state.render_route(run)
    pipeline_state.set_render_route(run, DRAW_ROUTE[draw], mode, chosen_by=f"deck_form:{by}")
    return doc


def describe(doc: "dict | None") -> str:
    if not doc:
        return "아직 안 정함"
    return f"{DRAW[doc['draw']].split(' — ')[0]} · {'움직이는 덱도' if doc['motion'] else '움직이지 않음'}"


def wireframe_block(run: Path) -> str:
    """뼈대 지시문에 덧붙이는 덱 전체 안내(움직임 = yes일 때만). 아니면 빈 글."""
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
    """레퍼런스 장 표 지시문에 넣는 한 줄(움직임 = yes일 때만)."""
    doc = load(run)
    if not doc or not doc["motion"]:
        return ""
    return ("- 이 덱은 **움직이는 덱으로도 낸다** — 글 장은 글이 HTML 글자로 남는 방식(catalog·bespoke)을 앞세우고, "
            "손그림(handdrawn)은 그림이 주인공인 장에 쓴다(그림 장은 움직이지 않는다).")


def motion_slides(run: Path) -> "list[int]":
    """뼈대가 motion: true로 표시한 장 번호(storyline 위치). 없으면 빈 목록."""
    try:
        wf = json.loads((Path(run) / "wireframe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for e in wf.get("slides") or []:
        if isinstance(e, dict) and e.get("motion") is True and str(e.get("slide_id")).isdigit():
            out.append(int(e["slide_id"]))
    return sorted(out)
