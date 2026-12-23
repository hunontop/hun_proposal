# -*- coding: utf-8 -*-
"""장별 그리는 방식 — 장마다 추천값을 보이고 사람이 고른다 (마찰 83 1.20 · 마찰 84·맞춤장 1.21).

사용자 원문(2026-12-22): 「ai가 그린 그림덱과 직접짠 디자인 움직이는 덱은 가능한 선택지인거고 일괄적으로
선택하는 선택지는 아닌것 같아. 그래서 이 단계에서는 각 페이지가 그림덱이 적합한지, html인지, 움직이는 덱,
ai가 손으로 그린덱 (움직이는 덱처럼 그리되 움직이진 않는) 이 적합한지 추천값이 뿌려져야 할 것 같아.」

장마다 **두 칸**을 고른다(1.21 — 1.20의 선택지 넷은 두 축이 섞인 것이었다):

  그리는 방식(draw)
    image — 그림: 이미지 모델이 본문을 그린다(래스터 — 글자가 틀릴 수 있다)
    html  — HTML 조판: 틀(템플릿)로 짠 장(벡터 — 글자 정확)
    drawn — 맞춤장: 틀에 없는 모양을 그 장만을 위해 HTML/SVG로 새로 짠다(벡터 — lecture 1210 견본 덱의
            「손으로 만든 장」 방식. 세션이 `drawn/NN.html`을 짠다 — 이름은 2026-12-22 사용자가 정했다)
  움직임(motion)
    true  — 발표 때 차례로 움직인다(`tools/motion_deck.py`). 그림 장은 움직이지 않는다(사용자 원칙 12-07)
    false — 정지

쓸 수 있는 방식은 덱 형태(`deck_form.allowed`)가 켜고 끈다 — 추천은 켜 둔 방식 안에서만 고른다.
추천은 두 곳에서 온다: 스토리라인이 장마다 적은 `form_choice_rec`({draw, motion, why}) = 「AI 추천」,
없으면 아래 규칙 = 「규칙 추천」. 사람이 run 화면에서 고르면 `slide_form.json`에 남는다(사람 전속 기록).
적용(엔진이 읽는 값)은 **사람이 정했거나 스토리라인이 추천을 적었을 때만** 생긴다. 둘 다 없는 옛 run은
종전과 바이트 동일하다(규칙 추천은 화면에 보이기만 한다).

옛 값(1.20 한 칸 — image/html/motion/drawn)은 읽을 때 두 칸으로 옮긴다: motion = 조판+움직임.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

FILE = "slide_form.json"
DRAWS = {
    "image": "그림",
    "html": "HTML 조판",
    "drawn": "맞춤장",
}
DRAW_HELP = {
    "image": "이미지 모델이 본문을 그린다 — 장면·분위기·개념 그림에 맞다(래스터 — 글자는 틀릴 수 있다)",
    "html": "엔진 틀로 짠 장을 그대로 쓴다 — 글자는 정확하지만 레퍼런스 룩이 약하다. 엔진 장은 그림·맞춤장의 밑그림(레퍼런스)으로 쓰고, 최종 장으로는 표지·목차·실제 캡처에만 권한다",
    "drawn": "틀에 없는 모양을 그 장만을 위해 새로 짠다 — 숫자 막대·곡선·아이콘 줄(벡터, 세션이 짠다)",
}
# 1.41(마찰 150): 밑그림 경유 — 그림 장을 바로 그리지 않고, 배치를 먼저 맞춤장(또는 엔진 조판)으로 고정한 뒤
# 그 캡처를 「배치 정답」으로 붙여 같은 배치의 그림으로 다시 그린다. 배치가 메시지를 나르는 장(비교·흐름·단계·구획)에 권한다.
VIAS = {"drawn": "맞춤장 밑그림", "html": "엔진 조판 밑그림"}
VIA_HELP = ("그림 장의 밑그림 — 배치를 먼저 맞춤장(세션이 짬)이나 엔진 조판으로 고정하고, 그 캡처를 붙여 같은 배치의 그림으로 "
            "다시 그린다. 비교·흐름·단계·구획처럼 배치가 메시지를 나르는 장에 권한다. 「바로」는 밑그림 없이 그린다")
UNDERLAY_DIR = "imagedeck_refs/underlay"
MOTION_HELP = "발표 때 차례로 움직인다(움직이는 덱) — 표·목록·흐름이 하나씩 나오는 장. 그림 장은 움직이지 않는다"
# 1.20 이름표(옛 화면·지시문 호환) — 두 칸을 한 줄로 읽을 때 쓴다
CHOICES = {"image": "그림", "html": "HTML 조판", "motion": "움직이는 장", "drawn": "맞춤장"}
HTML_LIKE = {"html", "drawn", "motion"}   # 그림 경로 안에서 이미지 모델을 부르지 않는 장(motion = 옛 값)
DRAWN_DIR = "drawn"
DRAWN_PROMPTS = "drawn_prompts"

_TABLE_TEMPLATES = {"comparison_table", "roadmap_gantt", "data_interpretation", "risk_dashboard",
                    "matrix_priority", "portfolio_cases", "closing_matrix"}
_TEXT_TEMPLATES = {"cover_slide", "agenda", "closing_thanks"}
_PICTURE_WORDS = ("일러스트", "장면", "사진", "분위기", "전폭", "삽화", "그림 1장", "hero")
_BUILD_WORDS = ("순차", "흐름", "단계", "차례", "쌓", "목록")
_SHAPE_WORDS = ("곡선", "막대", "수치", "숫자", "동심원", "그래프")
# 1.41(마찰 150): 배치가 메시지를 나르는 장 — 밑그림(맞춤장)으로 배치를 고정한 뒤 그림으로
_LAYOUT_WORDS = ("비교", "대비", "구획", "나란히", "좌우", "전후", "구조", "도식", "합류", "경계", "겹침", "지도", "흐름", "단계")
_SEQ_WORDS = ("순차", "차례", "쌓")


# 1.39(사용자 방향 2026-12-23): 「엔진으로 만든 장은 그림으로 만들기 전의 레퍼런스로만, 최종 아웃풋은 맞춤장과 그림이
# 더 효과적」 — 본문 장 추천은 그림·맞춤장으로 유도한다. HTML 조판을 최종으로 권하는 곳은 표지·간지·목차·실제 캡처뿐.
HTML_FINAL_OK_SECTIONS = ("표지", "간지", "목차")
HTML_STEER_NOTE = "엔진 조판 장은 밑그림으로만 쓴다 — 최종은 맞춤장·그림이 레퍼런스를 더 닮는다"


def html_final_ok(slide: dict) -> bool:
    tid = str(slide.get("template_id") or "")
    return tid in _TEXT_TEMPLATES or str(slide.get("section") or "") in HTML_FINAL_OK_SECTIONS \
        or bool(slide.get("capture")) or tid == "image_board"


class SlideFormError(ValueError):
    pass


def path(run: Path) -> Path:
    return Path(run) / FILE


def _storyline_slides(run: Path) -> list[dict]:
    try:
        doc = json.loads((Path(run) / "storyline.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in (doc.get("slides") or []) if isinstance(s, dict)]


def load(run: Path) -> "dict | None":
    try:
        doc = json.loads(path(run).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def _allowed(run: Path) -> dict:
    try:
        import deck_form  # sibling
        return deck_form.allowed(run)
    except Exception:
        return {"image": True, "html": True, "drawn": False, "motion": False}


def normalize(value: Any) -> "dict | None":
    """한 장의 값 → {draw, motion[, via]}. 1.20 한 칸 값(문자열·{choice})도 받는다. via는 그림 장에만(1.41)."""
    if isinstance(value, dict) and value.get("draw") in DRAWS:
        out = {"draw": value["draw"], "motion": bool(value.get("motion")) and value["draw"] != "image"}
        if value["draw"] == "image" and value.get("via") in VIAS:
            out["via"] = value["via"]
        return out
    c = value.get("choice") if isinstance(value, dict) else value
    if c == "motion":
        return {"draw": "html", "motion": True}
    if c in DRAWS:
        return {"draw": c, "motion": False}
    return None


def label(v: "dict | None") -> str:
    if not v:
        return ""
    return DRAWS[v["draw"]] + (f" ← {VIAS[v['via']]}" if v.get("via") in VIAS else "") + (" · 움직임" if v.get("motion") else "")


def _fit_via(v: dict, allow: dict) -> dict:
    """밑그림은 그림 장에만, 맞춤장 밑그림은 맞춤장을 켰을 때만(꺼 두었으면 엔진 조판 밑그림으로)."""
    if v.get("draw") != "image" or v.get("via") not in VIAS:
        return {k: x for k, x in v.items() if k != "via"}
    if v["via"] == "drawn" and not allow.get("drawn"):
        return {**v, "via": "html"}
    return v


def _fit(draw: str, motion: bool, allow: dict) -> tuple[str, bool, str]:
    """추천을 켜 둔 방식 안으로 옮긴다 — (draw, motion, 옮긴 이유 또는 빈 글)."""
    note = ""
    if not allow.get(draw):
        order = {"image": ("drawn", "html"), "drawn": ("html", "image"), "html": ("drawn", "image")}[draw]
        alt = next((d for d in order if allow.get(d)), None) or next(d for d in DRAWS if allow.get(d))
        note = f" (덱 형태에서 {DRAWS[draw]}을 꺼 두어 {DRAWS[alt]}으로)"
        draw = alt
    if motion and (draw == "image" or not allow.get("motion")):
        motion = False
    return draw, motion, note


def rule_recommend(slide: dict, allow: "dict | None" = None) -> tuple[dict, str]:
    """스토리라인 추천이 없을 때의 규칙 추천 — ({draw, motion}, 이유 한 줄). 켜 둔 방식 안에서만."""
    allow = allow or {"image": True, "html": True, "drawn": False, "motion": False}
    tid = str(slide.get("template_id") or "")
    section = str(slide.get("section") or "")
    form = f"{slide.get('form_intent') or ''} {slide.get('visual') or ''}"
    if tid in _TEXT_TEMPLATES or section in ("표지", "간지", "목차"):
        d, m, why = "html", False, "표지·간지·목차는 글이 주인공 — 조판이 선명하고 고치기 쉽다"
    elif slide.get("capture") or tid == "image_board":
        d, m, why = "html", False, "실제 캡처를 그대로 싣는 장 — 그림 모델이 다시 그리지 않는다"
    elif any(w in form for w in _PICTURE_WORDS):
        d, m, why = "image", False, "장면·분위기를 보여 주는 장 — 그림이 말을 대신한다"
    elif tid in _TABLE_TEMPLATES:   # 1.39: 표·수치도 맞춤장(글자 정확 + 레퍼런스 룩) — 엔진 조판은 밑그림
        d, m, why = "drawn", True, "표·수치는 글자가 정확해야 한다 — 맞춤장으로 레퍼런스 룩까지(엔진 조판 장은 밑그림)"
    elif any(w in form for w in _SHAPE_WORDS):
        d, m, why = "drawn", any(w in form for w in _SEQ_WORDS), "숫자·막대·곡선은 글자와 수치가 정확해야 한다 — 맞춤장으로 짠다"
    elif any(w in form for w in _SEQ_WORDS):
        d, m, why = "drawn", True, "하나씩 차례로 나오면 설명과 박자가 맞는다 — 맞춤장으로(엔진 조판 장은 밑그림)"
    else:
        # 1.43(사용자 평가, 2026-12-23): 맞춤장 밑그림을 거친 그림 장의 품질이 가장 좋았다 — 본문 장의 기본 추천.
        # 장면·분위기 삽화 장만 바로 그림(위 _PICTURE_WORDS), 표·수치·차례로 나오는 장은 글자 정확성 때문에 맞춤장.
        d, m, note = _fit("image", False, allow)
        v = _fit_via({"draw": d, "motion": m, "via": "drawn"}, allow)
        why = ("배치가 메시지를 나르는 장 — 배치를 먼저 고정한 뒤 그림으로(맞춤장 밑그림 → 그림)"
               if any(w in form for w in _LAYOUT_WORDS + _BUILD_WORDS) else
               "본문 장 — 맞춤장 밑그림으로 배치·글을 먼저 고정한 뒤 그림으로(가장 품질이 좋았던 길)")
        return v, why + note
    d, m, note = _fit(d, m, allow)
    return {"draw": d, "motion": m}, why + note


def _llm_rec(slide: dict, allow: dict) -> "tuple[dict, str] | None":
    rec = slide.get("form_choice_rec")
    v = normalize(rec)
    if not v:
        return None
    draw = v["draw"]
    why = str(rec.get("why") or "") if isinstance(rec, dict) else ""
    if draw == "html" and not html_final_ok(slide):   # 1.39: 본문 장의 HTML 조판 추천은 맞춤장으로 돌린다
        draw, why = "drawn", (why + " · " if why else "") + HTML_STEER_NOTE
    d, m, note = _fit(draw, v["motion"], allow)
    return _fit_via({"draw": d, "motion": m, **({"via": v["via"]} if v.get("via") else {})}, allow), why + note


def view(run: Path) -> "dict | None":
    """run 화면 표 — 장마다 추천(출처)·사람 선택·적용값·꺼진 방식 경고. 스토리라인이 없으면 None."""
    slides = _storyline_slides(run)
    if not slides:
        return None
    allow = _allowed(run)
    doc = load(run) or {}
    chosen = {str(k): normalize(v) for k, v in (doc.get("slides") or {}).items()}
    pinned: set[str] = set()
    try:   # 1.32(마찰 121): 장 번호를 붙인 구성 레퍼런스
        import body_refs  # sibling
        for it in body_refs.load(run)["items"]:
            if "구성" in (it.get("roles") or []) or "layout" in (it.get("roles") or []):
                if isinstance(it.get("slides"), list):
                    pinned |= {str(x) for x in it["slides"]}
    except Exception:
        pass
    rows = []
    for s in slides:
        n = str(s.get("n"))
        llm = _llm_rec(s, allow)
        rec, why = llm or rule_recommend(s, allow)
        if n in pinned and rec.get("draw") == "html" and allow.get("drawn"):
            # 1.32(마찰 121): 이 장에 구성 레퍼런스를 붙였다 — 엔진 틀은 그 배치를 못 따를 수 있어 처음부터 맞춤장을 권한다
            rec, why = {"draw": "drawn", "motion": rec.get("motion", False)}, "이 장에 구성 레퍼런스를 붙였다 — 엔진 틀 대신 그 배치를 따르도록 맞춤장"
        pick = chosen.get(n)
        if pick:
            pick = _fit_via(pick, allow)
        off = None
        if pick and (not allow.get(pick["draw"]) or (pick["motion"] and not allow.get("motion"))):
            off = f"고른 방식({label(pick)})을 덱 형태에서 꺼 두었다 - 다시 골라 주세요"
        hint = (HTML_STEER_NOTE + " — 이 장은 맞춤장이나, 이 조판을 밑그림 삼은 그림(그림 → 밑그림: 엔진 조판)을 권합니다"
                if (pick or rec).get("draw") == "html" and not html_final_ok(s) else "")   # 1.39
        eff = pick or (rec if llm else None)
        rows.append({"n": n, "title": s.get("title") or "", "recommended": rec, "why": why, "hint": hint,
                     "source": "AI 추천" if llm else "규칙 추천", "chosen": pick, "off": off,
                     "effective": eff, "drawn_ready": (Path(run) / DRAWN_DIR / drawn_name(n)).is_file()})
    return {"rows": rows, "draws": DRAWS, "draw_help": DRAW_HELP, "motion_help": MOTION_HELP,
            "vias": VIAS, "via_help": VIA_HELP,
            "allow": allow, "decided_at": doc.get("decided_at"), "decided": bool(chosen)}


def effective_map(run: Path) -> dict[str, dict]:
    """엔진이 읽는 장별 값 {n: {draw, motion}}. 사람 선택 > 스토리라인 추천. 둘 다 없는 장은 빠진다."""
    v = view(run)
    if not v:
        return {}
    return {r["n"]: r["effective"] for r in v["rows"] if r["effective"]}


def record(run: Path, picks: dict, by: str = "dashboard") -> dict:
    """사람 선택을 남기고 렌더 라우트를 맞춘다. picks = {n: {draw, motion}} (1.20 한 칸 값도 받는다)."""
    v = view(run)
    if not v:
        raise SlideFormError("storyline.json이 없다 — 장별 방식은 스토리라인이 생긴 뒤에 고른다")
    known = {r["n"] for r in v["rows"]}
    allow = v["allow"]
    clean: dict[str, dict] = {}
    now = dt.datetime.now().isoformat(timespec="seconds")
    for k, c in (picks or {}).items():
        k = str(k)
        if k not in known:
            raise SlideFormError(f"{k}장은 스토리라인에 없다")
        val = normalize(c)
        if not val:
            raise SlideFormError(f"{k}장 「{c}」 — 그리는 방식은 {', '.join(DRAWS)} 중 하나")
        if not allow.get(val["draw"]):
            raise SlideFormError(f"{k}장 {DRAWS[val['draw']]} — 덱 형태에서 꺼 둔 방식이다(켜거나 다른 방식을 고르세요)")
        if val["motion"] and not allow.get("motion"):
            raise SlideFormError(f"{k}장 움직임 — 덱 형태에서 움직임을 꺼 두었다")
        if val.get("via") == "drawn" and not allow.get("drawn"):
            raise SlideFormError(f"{k}장 맞춤장 밑그림 — 덱 형태에서 맞춤장을 꺼 두었다(엔진 조판 밑그림을 고르세요)")
        clean[k] = {**val, "by": by, "at": now}
    if not clean:
        raise SlideFormError("고른 장이 없다")
    doc = load(run) or {}
    slides = {str(k): v for k, v in (doc.get("slides") or {}).items()}
    slides.update(clean)
    doc = {"_note": "사람 전속 기록 — run 화면에서 장마다 고른 그리는 방식·움직임. 세션이 대신 채우지 않는다.",
           "slides": dict(sorted(slides.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0)),
           "decided_by": by, "decided_at": now}
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    route = sync_route(run, by=by)
    return {"saved": len(clean), "route": route}


def needs_image_route(run: Path) -> "bool | None":
    """그림·맞춤장 장이 하나라도 있으면 True(그림 경로가 장을 찍어 조립한다), 아니면 False, 정한 게 없으면 None."""
    eff = effective_map(run)
    if not eff:
        return None
    return any(v["draw"] in ("image", "drawn") for v in eff.values())


def sync_route(run: Path, by: str = "dashboard") -> "str | None":
    need = needs_image_route(run)
    if need is None:
        return None
    import pipeline_state  # sibling, 지연 임포트
    route, mode = pipeline_state.render_route(run)
    want = "image_infographic" if need else "html_editable"
    if route != want:
        pipeline_state.set_render_route(run, want, mode, chosen_by=f"slide_form:{by}")
    return want


def apply(slides: list[dict], run: Path) -> list[dict]:
    """엔진 로드 직후 장마다 `form_choice`(그리는 방식)·`form_motion`을 얹는다. 적용값이 없으면 원본 그대로."""
    eff = effective_map(run)
    if not eff:
        return slides
    out = []
    for s in slides:
        v = eff.get(str(s.get("n")))
        out.append({**s, "form_choice": v["draw"], "form_motion": bool(v["motion"]),
                    **({"form_via": v["via"]} if v.get("via") else {})} if v else s)
    return out


def motion_slides(run: Path) -> "set[int] | None":
    """움직이는 장 번호. 장별로 정한 게 없으면 None(그때는 뼈대 표시를 쓴다)."""
    eff = effective_map(run)
    if not eff:
        return None
    return {int(n) for n, v in eff.items() if v["motion"] and str(n).isdigit()}


def wireframe_block(run: Path) -> str:
    """뼈대 지시문에 덧붙이는 장별 고정값(사람 선택 또는 스토리라인 추천). 없으면 빈 글."""
    eff = effective_map(run)
    if not eff:
        return ""
    lines = ["## 장별 그리는 방식 — 이미 정해졌다(사람 선택 또는 스토리라인 추천, 바꾸지 말 것)",
             "- `motion`은 아래에서 「움직임」인 장만 true, 나머지는 false로 적는다.",
             "- 맞춤장은 세션이 따로 짠다(drawn/NN.html) — 뼈대는 그 장의 칸 배치만 참고로 적는다.",
             "- 「그림 ← 밑그림」 장은 밑그림(맞춤장·엔진 조판)이 배치를 정한다 — 뼈대는 그 배치를 적는다."]
    for n, v in sorted(eff.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
        lines.append(f"- {n}장: {label(v)}")
    return "\n".join(lines)


# --- 맞춤장 제작(1.21) — 세션이 장마다 HTML/SVG를 짠다 -------------------------------------------------

def drawn_name(n: Any) -> str:
    return f"{int(n):02d}.html" if str(n).isdigit() else f"{n}.html"


def drawn_slides(run: Path) -> list[str]:
    """적용값이 맞춤장인 장 번호(문자열) — 맞춤장 밑그림을 쓰는 그림 장도(1.41)."""
    return [n for n, v in effective_map(run).items() if v["draw"] == "drawn" or v.get("via") == "drawn"]


def underlay_name(n: Any) -> str:
    return f"{int(n):02d}.png" if str(n).isdigit() else f"{n}.png"


UNDERLAY_NOTE = ("## 이 맞춤장은 그림 장의 밑그림이다 (1.41)\n"
                 "이 장의 최종은 그림이다 — 엔진이 이 HTML을 찍어 그림 지시문에 「배치 정답」으로 붙이고, 이미지 모델이 같은 배치로 "
                 "다시 그린다. 그러니 **배치(칸의 위치·순서·크기 비율)와 글을 정확히** 짜는 데 집중한다. 상자 장식·삽화·질감은 "
                 "그림이 입히니 공들이지 않아도 된다 — 다만 칸마다 아이콘·삽화가 들어갈 자리는 비워 둔다.\n"
                 # 1.42(마찰 158·159)
                 "- **칸 크기는 들어갈 글·삽화의 양에 맞춘다** — 밑그림의 빈 공간도 그림에 「정답」으로 읽힌다. 글이 적은 칸을 "
                 "크게 잡지 말고, 캔버스를 고르게 채운다.\n"
                 "- 점선 빈 네모는 **삽화가 들어갈 자리에만** 쓴다(그 안에 무엇이 들어갈지 한두 낱말로 적는다). 글 자리는 비우지 "
                 "않는다 — 원문에 없는 칸은 만들지 않는다.\n"
                 "- **색은 그림이 정한다** — 밑그림은 회색·검정 무채색으로만 칠한다(키 컬러로 배지를 칠하면 그 한 색이 그림에 "
                 "묶인다). 뜻이 갈리는 칸(사람/AI/코드 같은 주체, 단계)은 색 대신 칸 이름으로 구분해 둔다.\n")


def drawn_missing(run: Path) -> list[str]:
    """맞춤장인데 drawn/NN.html이 아직 없는 장."""
    return [n for n in drawn_slides(run) if not (Path(run) / DRAWN_DIR / drawn_name(n)).is_file()]


def check_drawn(text: str) -> list[str]:
    """맞춤장 HTML 최소 점검 — 문제 목록(빈 목록 = 통과)."""
    probs = []
    low = text.lower()
    if "<section" not in low:
        probs.append("<section class=\"slide drawn\"> 한 장이 없다")
    if low.count('class="slide') > 1:
        probs.append("장이 둘 이상이다 — 파일 하나에 한 장")
    for bad in ("http://", "https://"):
        if f'src="{bad}' in low or f"url({bad}" in low or f"href=\"{bad}" in low:
            probs.append("바깥 주소를 불러온다 — 그림·글꼴·스크립트는 파일 안에 넣는다")
            break
    return probs


def drawn_id(n: Any) -> str:
    return f"drawn-{int(n):02d}" if str(n).isdigit() else f"drawn-{n}"


def to_motion_raw(text: str, n: Any) -> str:
    """맞춤장 HTML → 움직이는 덱(`tools/motion_deck.py` raw)이 끼우는 `<section class="mv ...">` 한 장.
    차례(data-step)의 최댓값을 data-steps로 단다 — 엔진이 누를 때마다 그 차례의 덩어리에 .in을 붙인다."""
    import re
    m = re.search(r"<section\b[^>]*>.*</section>", text, re.S | re.I)
    if not m:
        raise SlideFormError(f"맞춤장 {n}장: <section> 한 장을 찾지 못했다")
    sec = m.group(0)
    steps = [int(x) for x in re.findall(r'data-step="(\d+)"', sec)]
    head = re.match(r"<section\b([^>]*)>", sec, re.I)
    attrs = re.sub(r'class="([^"]*)"', lambda c: 'class="' + c.group(1).replace("slide", "mv").strip() + '"',
                   head.group(1), count=1)
    if "class=" not in attrs:
        attrs += ' class="mv drawn"'
    attrs = re.sub(r'\s*data-(n|steps)="[^"]*"', "", attrs)
    return (f'<section{attrs} data-n="{n}" data-steps="{max(steps) if steps else 0}">'
            + sec[head.end():])


def drawn_prompt(slide: dict, *, n: Any, w: int, h: int, colors: dict, family: str, motion: bool,
                 refs: "list[dict] | None" = None, color_block: str = "",
                 layout_refs: "list[dict] | None" = None) -> str:
    """맞춤장 핸드오프 지시문 — 세션이 이 글을 보고 drawn/NN.html을 짠다(창작 금지 · 한 장 · 정지)."""
    body = {k: slide.get(k) for k in ("bullets", "fields", "form_intent", "art_note") if slide.get(k)}
    head = {k: slide.get(k) for k in ("section", "title", "message") if slide.get(k)}
    pal = "\n".join(f"- {k}: #{str(v).lstrip('#')}" for k, v in (colors or {}).items() if v)
    return "\n".join([
        f"# 맞춤장 {n}장 — 이 장만을 위해 HTML/SVG로 짠다",
        "",
        f"`drawn/{drawn_name(n)}` 파일 하나를 쓴다. 틀(템플릿)에 없는 모양을 이 장의 내용에 맞춰 새로 짠다 — "
        "숫자가 차오르는 막대, 곡선, 아이콘 줄, 합류 도식, 동심원처럼 내용의 관계를 모양으로 보여 준다.",
        "lecture 1210 견본 덱(`공무원-핵심리더37기-1210/_실험_액티브덱/견본_움직이는덱.html`)의 「손으로 만든 장」이 본보기다.",
        "",
        "## 지킬 것",
        f"- 캔버스 {w}×{h}px = 장의 **본문 자리**다. `<section class=\"slide drawn\" id=\"{drawn_id(n)}\">` 한 장이 "
        "`width:100vw;height:100vh`로 본문 자리를 꽉 채운다(크기는 vw·vh로 — 어느 화면에서 찍어도 같은 모양).",
        "- **머리(이름표·제목·부제)와 쪽 번호·프로젝트명은 그리지 않는다** — 조립이 모든 장에 같은 양식으로 얹는다. "
        "제목·메시지를 본문에 크게 다시 쓰지 않는다(위 머리와 겹친다).",
        f"- CSS 고르개는 모두 `#{drawn_id(n)}`로 시작한다(움직이는 덱에 다른 장과 함께 들어가도 섞이지 않게). "
        "`<style>`은 `<section>` 안에 둔다.",
        "- 화면 글은 아래 「이 장의 내용」에 있는 글만 쓴다. 새 수치·사례·문장을 지어내지 않는다(제목·메시지는 그대로).",
        "- 파일 하나에 다 넣는다 — CSS는 `<style>`, 도형은 인라인 `<svg>`. 바깥 주소(그림·글꼴·스크립트)를 부르지 않는다.",
        f"- 글꼴은 `{family}`(없으면 sans-serif). 색은 아래 색(디자인 계약 + 이 장 배경 계획)과 맞춤 테마에 나온 색을 쓴다 — "
        "키 컬러는 강조에.",
        "- " + ("움직임 장이다 — 정지 상태(다 나온 끝 모습)로 그리고, 차례로 나올 덩어리마다 `data-step=\"1\"`, `\"2\"`… "
                "를 붙여 둔다(움직이는 덱이 이 표시로 차례를 잡는다)." if motion else
                "정지 장이다 — 애니메이션·스크립트를 넣지 않는다."),
        "- 긴 줄표(—)를 화면 글에 쓰지 않는다. 내부 메모(축 id·제작 메모)를 화면에 싣지 않는다.",
        "- 한글이 낱말 중간에서 끊기지 않게 글 칸에 `word-break:keep-all`을 준다.",
        "- 캔버스를 고르게 쓴다 — 도식을 위쪽에 몰고 아래를 비워 두지 않는다(내용의 무게가 화면 가운데에 오게).",
        "",
        "## 디자인 계약 색 (+ 이 장 배경 계획)",
        pal or "- (계약 색 없음 — 검정·회색·흰색과 강조색 하나)",
        "",
        *([color_block, ""] if color_block else []),
        *(["## 구성 레퍼런스 — 이 장은 이 배치를 따른다(칸의 관계·순서·모양 · 글·수치는 빌리지 않는다)",
           *[f"- `{r['path']}` — {r.get('why') or ''}" for r in layout_refs], ""] if layout_refs else []),
        *(["## 참고 그림 (룩만 빌린다 — 글·수치는 베끼지 않는다" + ("" if layout_refs else "·배치도 베끼지 않는다")
           + ", 색은 위 색을 따른다)",
           *[f"- `{r['path']}` — {r.get('why') or ''}" for r in refs], ""] if refs else []),
        "## 머리(조립이 얹는다 — 본문에 다시 쓰지 말 것, 참고만)",
        "```json",
        json.dumps(head, ensure_ascii=False, indent=1),
        "```",
        "",
        "## 이 장의 본문 내용(storyline.json — 이것만 본문에)",
        "```json",
        json.dumps(body, ensure_ascii=False, indent=1),
        "```",
        "",
        "## 다 짰으면",
        f"`drawn/{drawn_name(n)}`로 저장하고 `go`를 이어 친다 — 엔진이 이 파일을 찍어 그림 덱에 싣는다(run 화면 「다음 단계 진행」).",
    ]) + "\n"
