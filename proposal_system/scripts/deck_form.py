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
# 1.21(마찰 84): 덱 형태는 「쓸 수 있는 방식」을 켜고 끄는 목록이다 — 장마다 추천은 켜 둔 방식 안에서만 고른다.
# 사용자 원문(2026-12-22): 「덱형태 기본값은 가능한 값을 온오프하는 방식이 더 좋지 않을까. 추천덱의 선택지 같은거지.」
ALLOW = {
    "image": "그림",          # 이미지 모델이 그린다(래스터)
    "html": "HTML 조판",      # 틀로 짠다(벡터)
    "drawn": "맞춤장",        # 그 장만을 위해 새로 짠다(벡터)
    "motion": "움직임",       # 조판·맞춤장을 발표 때 차례로 움직인다(그림 장은 움직이지 않는다)
}
DEFAULT_ALLOW = {"image": True, "html": True, "drawn": True, "motion": False}   # 1.39: 맞춤장 기본 켬(최종은 맞춤장·그림)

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
    if isinstance(doc.get("allow"), dict):   # 1.21 꼴 — 옛 두 칸(draw·motion)은 여기서 유도해 둔다(옛 호출부 호환)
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
    """옛 두 칸 → 켜고 끄는 목록. AI 그림 = 그림·조판, 직접 짠 디자인 = 조판만, 움직임 예 = 움직임도."""
    return {"image": draw == "ai", "html": True, "drawn": False, "motion": bool(motion)}


def allowed(run: Path) -> dict:
    """이 run에서 쓸 수 있는 방식 {image, html, drawn, motion: bool}. 정한 게 없으면 기본값."""
    doc = load(run)
    return dict(doc["allow"]) if doc else dict(DEFAULT_ALLOW)


def record_allow(run: Path, allow: dict, by: str = "dashboard") -> dict:
    """1.21(마찰 84): 쓸 수 있는 방식을 켜고 끈다. 그리는 방식(그림·조판·맞춤장) 중 하나는 켜져 있어야 한다."""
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
    import pipeline_state  # sibling, 지연 임포트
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
    """답을 남기고 그리는 방식대로 렌더 라우트를 정한다."""
    draw = str(draw).strip().lower()
    if draw not in DRAW:
        raise DeckFormError(f"그리는 방식 「{draw}」 - ai 또는 hand")
    motion = motion if isinstance(motion, bool) else parse_motion(motion)
    doc = {"draw": draw, "motion": motion, "allow": allow_from_legacy(draw, motion), "decided_by": by,
           "decided_at": dt.datetime.now().isoformat(timespec="seconds")}
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    import pipeline_state  # sibling, 지연 임포트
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
    return ("- 이 덱은 **움직이는 덱으로도 낸다** — 글 장은 글이 HTML 글자로 남는 방식(catalog·bespoke)을 앞세운다 "
            "(그림이 주인공인 장은 움직이지 않는다).")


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
