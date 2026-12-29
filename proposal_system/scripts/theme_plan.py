# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

FILE = "theme_plan.json"
PICK_FILE = "theme_plan_pick.json"
PROMPT_DIR = "theme_plan_prompt"
MIN_THEMES, MAX_THEMES = 1, 4
_PAGES = re.compile(r"^\s*\d+(\s*[-,]\s*\d+)*\s*$")
CARDS = {
    "그라디언트-배경은-역할별로": "표지·간지 = 유채색으로 전환점, 본문 = 은은한 무채색. 모든 장이 같은 무게인 덱엔 맞지 않는다",
    "핵심-하나는-화면-가득-키운다": "보여 줄 것이 하나면 화면 전체를 그것으로",
    "강조는-소수에만-준다": "강조 장·강조색이 많으면 강조가 사라진다",
    "범주별-색은-3에서-5개까지": "테마 색 가짓수는 3~5개 안",
    "챕터-간지-여백": "간지는 정보가 아니라 장이 바뀐다는 리듬 — 여백",
}


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _read(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _clean_theme(t: Any) -> "dict | None":
    if not isinstance(t, dict) or not str(t.get("name") or "").strip():
        return None
    slides, ref = str(t.get("slides") or "").strip(), str(t.get("ref_pages") or "").strip()
    return {"id": str(t.get("id") or t["name"])[:40], "name": str(t["name"])[:60],
            "slides": slides if _PAGES.match(slides) else "", "ref_pages": ref if (not ref or _PAGES.match(ref)) else "",
            "look": str(t.get("look") or "")[:160], "why": str(t.get("why") or "")[:240],
            "cards": [c for c in (t.get("cards") or []) if isinstance(c, str)][:4],
            "on": t.get("on", True) is not False}


def validate(doc: Any) -> list[str]:
    if not isinstance(doc, dict) or not isinstance(doc.get("themes"), list):
        return ["theme_plan.json은 {\"themes\": [...]} 꼴"]
    themes = [_clean_theme(t) for t in doc["themes"]]
    errs = []
    if any(t is None for t in themes):
        errs.append("테마마다 name이 있어야 한다")
    themes = [t for t in themes if t]
    if not (MIN_THEMES <= len(themes) <= MAX_THEMES):
        errs.append(f"테마 종류는 {MIN_THEMES}~{MAX_THEMES}개(색·모양 가짓수가 많으면 덱이 흩어진다)")
    for t in themes:
        if not t["slides"]:
            errs.append(f"「{t['name']}」 slides(장 번호, 예: 1,13 · 2-12)가 없거나 형식이 틀렸다")
    return errs


def load(run: Path) -> "dict | None":
    d = _read(Path(run) / FILE)
    return d if isinstance(d, dict) else None


def has_refs(run: Path) -> bool:
    try:
        import theme_ref
        return theme_ref.has_refs(Path(run))
    except Exception:
        return False


def needed(run: Path) -> bool:
    run = Path(run)
    if (run / PROMPT_DIR / "declined").is_file() or not has_refs(run):
        return False
    doc = load(run)
    return doc is None or bool(validate(doc))


def pick(run: Path) -> "dict | None":
    d = _read(Path(run) / PICK_FILE)
    return d if isinstance(d, dict) and isinstance(d.get("themes"), list) else None


def awaiting_pick(run: Path) -> bool:
    doc = load(run)
    return doc is not None and not validate(doc) and pick(run) is None


def save_pick(run: Path, themes: list, by: str = "dashboard") -> dict:
    clean = [t for t in (_clean_theme(x) for x in (themes or [])) if t]
    on = [t for t in clean if t["on"]]
    if not on:
        raise ValueError("테마를 하나 이상 남겨 주세요")
    if len(on) > MAX_THEMES:
        raise ValueError(f"테마 종류는 {MAX_THEMES}개까지입니다")
    for t in on:
        if not t["slides"]:
            raise ValueError(f"「{t['name']}」의 장 번호가 비었거나 형식이 틀렸습니다(예: 1,13 · 2-12)")
    doc = {"_note": "사람 전속 기록 — run 화면 07에서 고른 테마 구성. 에이전트가 대신 고르지 않는다.",
           "themes": clean, "by": by, "at": _now()}
    (Path(run) / PICK_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def effective(run: Path) -> list[dict]:
    p = pick(run)
    src = p["themes"] if p else ((load(run) or {}).get("themes") or [])
    return [t for t in (_clean_theme(x) for x in src) if t and t["on"]]


def view(run: Path) -> "dict | None":
    run = Path(run)
    doc = load(run)
    if doc is None:
        return {"pending": True} if needed(run) else None
    errs = validate(doc)
    rec = [t for t in (_clean_theme(x) for x in doc.get("themes") or []) if t]
    p = pick(run)
    return {"pending": False, "errors": errs, "why": str(doc.get("why") or ""), "recommended": rec,
            "themes": [t for t in (_clean_theme(x) for x in (p or {}).get("themes") or rec) if t],
            "picked": p is not None, "cards": CARDS, "max": MAX_THEMES, "page_thumbs": _design_thumbs(run), "page_source": str(_design_pdf(run) or "")}


def _design_pdf(run: Path) -> "Path | None":
    try:
        import look, ref_table
        d = Path(run) / look.UPLOAD_DIR
        pdfs = [f for f in sorted(d.iterdir()) if f.suffix.lower() == ".pdf"] if d.is_dir() else []
        if not pdfs:
            return None
        doc = ref_table.load(run)
        pdfs.sort(key=lambda f: "design" not in ref_table.kinds_of(doc, f.name))
        return pdfs[0]
    except Exception:
        return None


def _design_thumbs(run: Path) -> list[str]:
    try:
        import look
        f = _design_pdf(run)
        return look.page_thumbs(Path(run), str(f))["thumbs"] if f else []
    except Exception:
        return []


def prompt_block(run: Path) -> str:
    th = effective(run)
    if not th:
        return ""
    rows = "\n".join(f"- 「{t['name']}」: 장 {t['slides']}" + (f" · 레퍼런스 {t['ref_pages']}쪽 기준" if t["ref_pages"] else "")
                     + (f" · {t['look']}" if t["look"] else "") for t in th)
    return ("\n### 테마 구성 — 사람이 07에서 정했다(바꾸지 않는다)\n"
            "background_plan의 shapes·palettes 묶음을 아래 테마마다 하나씩, 장 번호 그대로 짠다. 테마마다 그 레퍼런스 쪽을 기준으로 "
            "모양·색을 읽는다(여러 쪽을 섞지 않는다). 키 메시지 슬라이드(06 시작에서 고른 장 — fields.statement)는 `.slide.statement`로 꾸민다.\n"
            + rows + "\n")


def build_prompt(run: Path) -> str:
    run = Path(run)
    st = _read(run / "storyline.json") or {}
    lines = []
    for s in st.get("slides") or []:
        if not isinstance(s, dict):
            continue
        kind = "키 메시지 슬라이드" if isinstance(s.get("fields"), dict) and s["fields"].get("statement") else str(s.get("template_id") or "")
        lines.append(f"- {s.get('n')}장 [{kind}] {s.get('section') or ''} · {str(s.get('title') or '')[:60]}")
    roles = ""
    try:
        import page_structure
        rs = page_structure.roles(run)
        roles = " · ".join(f"{page_structure.ROLES[k]} = {v}쪽" for k, v in rs.items())
    except Exception:
        pass
    import design_knowledge_cards
    have = [k for k in CARDS if design_knowledge_cards.has_card(k)]
    cards = "\n".join(f"- {k}: {v}" if k in have else f"- {v}" for k, v in CARDS.items())
    eg = lambda k: f', "cards": ["{k}"]' if k in have else ""
    return f"""# 테마 구성 계획 — 06에서 07로 넘어가며 내용 기반으로

이 덱에 **테마 종류가 몇 개 필요한지**(1~{MAX_THEMES}개) 내용을 보고 정하고, 종류마다 쓸 장·기준 레퍼런스 쪽을 적는다.
예: 「표지·간지(유채색 전환)」 · 「본문(은은한 무채색)」 · 「키 메시지 슬라이드(짙은 바탕 한 문장)」 · 「데이터 강조장」.
종류를 늘리는 것은 비용이다 — 내용이 요구할 때만 나눈다(모든 장이 같은 무게인 덱이면 1~2개).
사람이 07 맨 위 표에서 보고 빼거나 장·쪽을 고친다(이것은 추천이다). 07 적용안의 배경 계획이 이 묶음을 그대로 따른다.

## 장 목록
{chr(10).join(lines) or "- (storyline 없음)"}

## 06에서 정한 쪽 역할(레퍼런스)
{roles or "- (없음)"}

## 근거(디자인지식)
{cards}

## 저장: run 루트 `{FILE}`
```json
{{"why": "본문 무게가 고르고 전환점이 셋이라 3종",
  "themes": [
    {{"name": "표지·간지", "slides": "1,13", "ref_pages": "1", "look": "짙은 남색 유채색 그라디언트", "why": "전환점"{eg("그라디언트-배경은-역할별로")}}},
    {{"name": "본문", "slides": "2-12", "ref_pages": "9", "look": "밝은 무채색 바탕 + 강조색 하나", "why": "읽는 장"{eg("강조는-소수에만-준다")}}}
  ]}}
```
저장한 뒤 go. 나누지 않기로 했으면(테마 하나) 그대로 하나만 적는다.
"""


def write_prompt(run: Path) -> Path:
    d = Path(run) / PROMPT_DIR
    d.mkdir(exist_ok=True)
    p = d / "prompt.md"
    p.write_text(build_prompt(run), encoding="utf-8")
    return p
