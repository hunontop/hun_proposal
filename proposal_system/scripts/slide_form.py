# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import drawing_note
import relation

FILE = "slide_form.json"
DRAWS = {
    "image": "그림",
    "html": "HTML 조판",
    "drawn": "「맞춤 슬라이드」",
}
DRAW_HELP = {
    "image": "이미지 모델이 본문을 그린다 — 장면·분위기·개념 그림에 맞다(래스터 — 글자는 틀릴 수 있다)",
    "html": "엔진 틀로 짠 장을 그대로 쓴다 — 글자는 정확하지만 레퍼런스 룩이 약하다. 엔진 장은 그림·「맞춤 슬라이드」의 「배치 가안」(레퍼런스)으로 쓰고, 최종 장으로는 표지·목차·실제 캡처에만 권한다",
    "drawn": "틀에 없는 모양을 그 장만을 위해 새로 짠다 — 숫자 막대·곡선·아이콘 줄(벡터, 에이전트가 짠다)",
}


VIAS = {"drawn": "「배치 가안」(「맞춤 슬라이드」)", "html": "「배치 가안」(「템플릿 슬라이드」)"}
VIA_HELP = ("그림 장의 「배치 가안」 — 배치를 먼저 「맞춤 슬라이드」(에이전트가 짬)이나 엔진 조판으로 고정하고, 그 캡처를 붙여 같은 배치의 그림으로 "
            "다시 그린다. 비교·흐름·단계·구획처럼 배치가 메시지를 나르는 장에 권한다. 「바로」는 「배치 가안」 없이 그린다")
UNDERLAY_DIR = "imagedeck_refs/underlay"
MOTION_HELP = "발표 때 차례로 움직인다(움직이는 덱) — 표·목록·흐름이 하나씩 나오는 장. 그림 장은 움직이지 않는다"

CHOICES = {"image": "이미지", "html": "템플릿 슬라이드", "motion": "움직이는 슬라이드", "drawn": "맞춤 슬라이드"}
HTML_LIKE = {"html", "drawn", "motion"}
DRAWN_DIR = "drawn"
DRAWN_PROMPTS = "drawn_prompts"

_TABLE_TEMPLATES = {"comparison_table", "roadmap_gantt", "data_interpretation", "risk_dashboard",
                    "matrix_priority", "portfolio_cases", "closing_matrix"}
_TEXT_TEMPLATES = {"cover_slide", "agenda", "closing_thanks"}
_PICTURE_WORDS = ("일러스트", "장면", "사진", "분위기", "전폭", "삽화", "그림 1장", "hero")
_BUILD_WORDS = ("순차", "흐름", "단계", "차례", "쌓", "목록")
_SHAPE_WORDS = ("곡선", "막대", "수치", "숫자", "동심원", "그래프")

_LAYOUT_WORDS = ("비교", "대비", "구획", "나란히", "좌우", "전후", "구조", "도식", "합류", "경계", "겹침", "지도", "흐름", "단계")
_SEQ_WORDS = ("순차", "차례", "쌓")


HTML_FINAL_OK_SECTIONS = ("표지", "간지", "목차")
HTML_STEER_NOTE = "엔진 조판 장은 「배치 가안」으로만 쓴다 — 최종은 「맞춤 슬라이드」·그림이 레퍼런스를 더 닮는다"


def is_statement(slide: dict) -> bool:
    return bool(isinstance(slide.get("fields"), dict) and slide["fields"].get("statement"))


def html_final_ok(slide: dict) -> bool:
    tid = str(slide.get("template_id") or "")
    return is_statement(slide) or tid in _TEXT_TEMPLATES or str(slide.get("section") or "") in HTML_FINAL_OK_SECTIONS \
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
        import deck_form
        return deck_form.allowed(run)
    except Exception:
        return {"image": True, "html": True, "drawn": False, "motion": False}


def normalize(value: Any) -> "dict | None":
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
    if v.get("draw") != "image" or v.get("via") not in VIAS:
        return {k: x for k, x in v.items() if k != "via"}
    if v["via"] == "drawn" and not allow.get("drawn"):
        return {**v, "via": "html"}
    return v


def _fit(draw: str, motion: bool, allow: dict) -> tuple[str, bool, str]:
    note = ""
    if not allow.get(draw):
        order = {"image": ("drawn", "html"), "drawn": ("html", "image"), "html": ("drawn", "image")}[draw]
        alt = next((d for d in order if allow.get(d)), None) or next(d for d in DRAWS if allow.get(d))
        note = f" (「덱 제작 방식」에서 {DRAWS[draw]}을 꺼 두어 {DRAWS[alt]}으로)"
        draw = alt
    if motion and (draw == "image" or not allow.get("motion")):
        motion = False
    return draw, motion, note


def rule_recommend(slide: dict, allow: "dict | None" = None) -> tuple[dict, str]:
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
    elif tid in _TABLE_TEMPLATES:
        d, m, why = "drawn", True, "표·수치는 글자가 정확해야 한다 — 「맞춤 슬라이드」로 레퍼런스 룩까지(엔진 조판 장은 「배치 가안」)"
    elif any(w in form for w in _SHAPE_WORDS):
        d, m, why = "drawn", any(w in form for w in _SEQ_WORDS), "숫자·막대·곡선은 글자와 수치가 정확해야 한다 — 「맞춤 슬라이드」로 짠다"
    elif any(w in form for w in _SEQ_WORDS):
        d, m, why = "drawn", True, "하나씩 차례로 나오면 설명과 박자가 맞는다 — 「맞춤 슬라이드」으로(엔진 조판 장은 「배치 가안」)"
    else:


        d, m, note = _fit("image", False, allow)
        v = _fit_via({"draw": d, "motion": m, "via": "drawn"}, allow)
        why = ("배치가 메시지를 나르는 장 — 배치를 먼저 고정한 뒤 그림으로(「배치 가안」(「맞춤 슬라이드」) → 그림)"
               if any(w in form for w in _LAYOUT_WORDS + _BUILD_WORDS) else
               "본문 장 — 「배치 가안」(「맞춤 슬라이드」)으로 배치·글을 먼저 고정한 뒤 그림으로(가장 품질이 좋았던 길)")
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
    if draw == "html" and not html_final_ok(slide):
        draw, why = "drawn", (why + " · " if why else "") + HTML_STEER_NOTE
    d, m, note = _fit(draw, v["motion"], allow)
    return _fit_via({"draw": d, "motion": m, **({"via": v["via"]} if v.get("via") else {})}, allow), why + note


def view(run: Path) -> "dict | None":
    slides = _storyline_slides(run)
    if not slides:
        return None
    allow = _allowed(run)
    doc = load(run) or {}
    chosen = {str(k): normalize(v) for k, v in (doc.get("slides") or {}).items()}
    pinned: set[str] = set()
    try:
        import body_refs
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

            rec, why = {"draw": "drawn", "motion": rec.get("motion", False)}, "이 장에 「배치」 레퍼런스를 붙였다 — 엔진 틀 대신 그 배치를 따르도록 「맞춤 슬라이드」"
        if relation.of(s) and allow.get("drawn") and rec.get("draw") == "image" and rec.get("via") != "drawn":
            rec, why = {**rec, "via": "drawn"}, f"원고가 적은 관계({relation.of(s)})는 엔진 틀에 없다 — 「배치 가안」(「맞춤 슬라이드」)으로 모양을 먼저 고정한 뒤 그림으로"
        pick = chosen.get(n)
        if pick:
            pick = _fit_via(pick, allow)
        if is_statement(s):
            rec, why, pick, llm = {"draw": "html", "motion": False}, "키 메시지 슬라이드 — 엔진이 짙은 바탕 한 문장으로 그린다(그림으로 그리지 않음)", None, True
        off = None
        if pick and (not allow.get(pick["draw"]) or (pick["motion"] and not allow.get("motion"))):
            off = f"고른 방식({label(pick)})을 「덱 제작 방식」에서 꺼 두었다 - 다시 골라 주세요"
        hint = (HTML_STEER_NOTE + " — 이 장은 「맞춤 슬라이드」지만, 이 조판을 「배치 가안」 삼은 그림(그림 → 「배치 가안」: 엔진 조판)을 권합니다"
                if (pick or rec).get("draw") == "html" and not html_final_ok(s) else "")
        eff = pick or (rec if llm else None)
        rows.append({"n": n, "title": s.get("title") or "", "recommended": rec, "why": why, "hint": hint,
                     "source": "AI 추천" if llm else "규칙 추천", "chosen": pick, "off": off,
                     "effective": eff, "drawn_ready": (Path(run) / DRAWN_DIR / drawn_name(n)).is_file()})
    return {"rows": rows, "draws": DRAWS, "draw_help": DRAW_HELP, "motion_help": MOTION_HELP,
            "vias": VIAS, "via_help": VIA_HELP,
            "allow": allow, "decided_at": doc.get("decided_at"), "decided": bool(chosen)}


def effective_map(run: Path) -> dict[str, dict]:
    v = view(run)
    if not v:
        return {}
    return {r["n"]: r["effective"] for r in v["rows"] if r["effective"]}


def record(run: Path, picks: dict, by: str = "dashboard") -> dict:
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
            raise SlideFormError(f"{k}장 {DRAWS[val['draw']]} — 「덱 제작 방식」에서 꺼 둔 방식이다(켜거나 다른 방식을 고르세요)")
        if val["motion"] and not allow.get("motion"):
            raise SlideFormError(f"{k}장 움직임 — 「덱 제작 방식」에서 움직임을 꺼 두었다")
        if val.get("via") == "drawn" and not allow.get("drawn"):
            raise SlideFormError(f"{k}장 「배치 가안」(「맞춤 슬라이드」) — 「덱 제작 방식」에서 「맞춤 슬라이드」를 꺼 두었다(「배치 가안」(「템플릿 슬라이드」)을 고르세요)")
        clean[k] = {**val, "by": by, "at": now}
    if not clean:
        raise SlideFormError("고른 장이 없다")
    doc = load(run) or {}
    slides = {str(k): v for k, v in (doc.get("slides") or {}).items()}
    slides.update(clean)
    doc = {"_note": "사람 전속 기록 — run 화면에서 장마다 고른 그리는 방식·움직임. 에이전트가 대신 채우지 않는다.",
           "slides": dict(sorted(slides.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0)),
           "decided_by": by, "decided_at": now}
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    route = sync_route(run, by=by)
    return {"saved": len(clean), "route": route}


def needs_image_route(run: Path) -> "bool | None":
    eff = effective_map(run)
    if not eff:
        return None
    return any(v["draw"] in ("image", "drawn") for v in eff.values())


def sync_route(run: Path, by: str = "dashboard") -> "str | None":
    need = needs_image_route(run)
    if need is None:
        return None
    import pipeline_state
    route, mode = pipeline_state.render_route(run)
    want = "image_infographic" if need else "html_editable"
    if route != want:
        pipeline_state.set_render_route(run, want, mode, chosen_by=f"slide_form:{by}")
    return want


def apply(slides: list[dict], run: Path) -> list[dict]:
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
    eff = effective_map(run)
    if not eff:
        return None
    return {int(n) for n, v in eff.items() if v["motion"] and str(n).isdigit()}


def wireframe_block(run: Path) -> str:
    eff = effective_map(run)
    if not eff:
        return ""
    lines = ["## 장별 그리는 방식 — 이미 정해졌다(사람 선택 또는 스토리라인 추천, 바꾸지 말 것)",
             "- `motion`은 아래에서 「움직임」인 장만 true, 나머지는 false로 적는다.",
             "- 「맞춤 슬라이드」는 에이전트가 따로 짠다(drawn/NN.html) — 「슬라이드 배치」는 그 장의 칸 배치만 참고로 적는다.",
             "- 「그림 ← 「배치 가안」」 장은 「배치 가안」(「맞춤 슬라이드」·엔진 조판)이 배치를 정한다 — 「슬라이드 배치」는 그 배치를 적는다."]
    for n, v in sorted(eff.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0):
        lines.append(f"- {n}장: {label(v)}")
    return "\n".join(lines)


def drawn_name(n: Any) -> str:
    return f"{int(n):02d}.html" if str(n).isdigit() else f"{n}.html"


def drawn_slides(run: Path) -> list[str]:
    return [n for n, v in effective_map(run).items() if v["draw"] == "drawn" or v.get("via") == "drawn"]


SKETCH = "_sketch.png"


def underlay_name(n: Any) -> str:
    return (f"{int(n):02d}" if str(n).isdigit() else f"{n}") + SKETCH


UNDERLAY_NOTE = ("## 이 「맞춤 슬라이드」는 그림 장의 「배치 가안」이다\n"
                 "이 장의 최종은 그림이다 — 엔진이 이 HTML에서 **색·테두리·둥글기·그림자를 지우고** 칸 경계(점선)와 글만 남긴 스케치를 찍어 "
                 "그림 프롬프트에 붙이고, 이미지 모델이 같은 배치로 다시 그린다. 그러니 **배치(칸의 위치·순서·크기 비율)와 글을 정확히** 짜는 데 집중한다. 상자 장식·삽화·질감은 "
                 "그림이 입히니 공들이지 않아도 된다 — 다만 칸마다 아이콘·삽화가 들어갈 자리는 비워 둔다.\n"

                 "- **칸 크기는 들어갈 글·삽화의 양에 맞춘다** — 「배치 가안」의 빈 공간도 그림에 「정답」으로 읽힌다. 글이 적은 칸을 "
                 "크게 잡지 말고, 캔버스를 고르게 채운다.\n"
                 "- 점선 빈 네모는 **삽화가 들어갈 자리에만** 쓴다. 그 안에는 `삽화: 집`처럼 「삽화:」를 앞에 붙여 무엇을 그릴지 한두 낱말로 적는다(이 표시가 없으면 그 말이 이미지에 글자로 찍힌다). 글 자리는 비우지 "
                 "않는다 — 원문에 없는 칸은 만들지 않는다.\n"
                 "- **색은 그림이 정한다** — 「배치 가안」은 회색·검정 무채색으로만 칠한다(키 컬러로 배지를 칠하면 그 한 색이 그림에 "
                 "묶인다). 뜻이 갈리는 칸(사람/AI/코드 같은 주체, 단계)은 색 대신 칸 이름으로 구분해 둔다.\n")


def drawn_missing(run: Path) -> list[str]:
    return [n for n in drawn_slides(run) if not (Path(run) / DRAWN_DIR / drawn_name(n)).is_file()]


DRAWN_VARS = {"--accent", "--accent-strong", "--accent-soft", "--accent-line", "--on-accent"}


def check_drawn(text: str, extra_vars: "set[str] | None" = None) -> list[str]:
    import re
    probs = []
    low = text.lower()
    if "<section" not in low:
        probs.append("<section class=\"slide drawn\"> 한 장이 없다")
    if len(re.findall(r'class="slide[\s"]', low)) > 1:
        probs.append("장이 둘 이상이다 — 파일 하나에 한 장")
    for bad in ("http://", "https://"):
        if f'src="{bad}' in low or f"url({bad}" in low or f"href=\"{bad}" in low:
            probs.append("바깥 주소를 불러온다 — 그림·글꼴·스크립트는 파일 안에 넣는다")
            break
    known = DRAWN_VARS | (extra_vars or set()) | set(re.findall(r"(--[\w-]+)\s*:", text)) | set(re.findall(r"setProperty\(\s*['\"](--[\w-]+)", text))
    lost = sorted(set(re.findall(r"var\(\s*(--[\w-]+)\s*\)", text)) - known)
    if lost:
        probs.append(f"정해지지 않은 색 변수를 쓴다({', '.join(lost)}) — 그대로 찍으면 검게 나온다. 색 가족 변수를 쓰거나 <style>에 값을 정한다")
    return probs


def drawn_id(n: Any) -> str:
    return f"drawn-{int(n):02d}" if str(n).isdigit() else f"drawn-{n}"


def to_motion_raw(text: str, n: Any) -> str:
    import re
    m = re.search(r"<section\b[^>]*>.*</section>", text, re.S | re.I)
    if not m:
        raise SlideFormError(f"「맞춤 슬라이드」 {n}장: <section> 한 장을 찾지 못했다")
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
                 layout_refs: "list[dict] | None" = None, key_msg: str = "",
                 cards_block: str = "", note_block: str = "") -> str:
    body = {k: slide.get(k) for k in ("bullets", "fields", "form_intent", "art_note") if slide.get(k)}
    head = {k: slide.get(k) for k in ("section", "title", "message") if slide.get(k)}
    pal = "\n".join(f"- {k}: #{str(v).lstrip('#')}" for k, v in (colors or {}).items() if v)
    return "\n".join([
        f"# 「맞춤 슬라이드」 {n}장 — 이 장만을 위해 HTML/SVG로 짠다",
        "",
        f"`drawn/{drawn_name(n)}` 파일 하나" + ("와 아래 「그리기 설명」" if note_block else "") + "를 쓴다. 틀(템플릿)에 없는 모양을 이 장의 내용에 맞춰 새로 짠다 — "
        "숫자가 차오르는 막대, 곡선, 아이콘 줄, 합류 도식, 동심원처럼 내용의 관계를 모양으로 보여 준다.",
        "기성 틀을 채우는 장이 아니라, 이 장 하나만을 위해 손으로 짠 장처럼 만든다.",
        "",
        "## 지킬 것",
        f"- 캔버스 {w}×{h}px = 장의 **본문 자리**다. `<section class=\"slide drawn\" id=\"{drawn_id(n)}\">` 한 장이 "
        "`width:100vw;height:100vh`로 본문 자리를 꽉 채운다(크기는 vw·vh로 — 어느 화면에서 찍어도 같은 모양).",
        "- **머리(이름표·제목·부제)와 쪽 번호·프로젝트명은 그리지 않는다** — 조립이 모든 장에 같은 양식으로 얹는다. "
        + ("제목은 본문에 다시 쓰지 않는다. " + key_msg if key_msg else
           "제목·메시지를 본문에 크게 다시 쓰지 않는다(위 머리와 겹친다)."),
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
        *(["## 「배치」 레퍼런스 — 이 장은 이 배치를 따른다(칸의 관계·순서·모양 · 글·수치는 빌리지 않는다)",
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
        *([cards_block, ""] if cards_block else []),
        *([note_block, ""] if note_block else []),
        "## 다 짰으면",
        f"`drawn/{drawn_name(n)}`" + (f"와 `drawn/{drawing_note.note_name(n)}`" if note_block else "") + "로 저장하고 `go`를 이어 친다 — 엔진이 이 파일을 찍어 그림 덱에 싣는다(run 화면 「다음 단계 진행」).",
    ]) + "\n"
