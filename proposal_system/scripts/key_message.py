# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

PICK_FILE = "key_message_pick.json"
FORMS = {
    "below": {"label": "카드 아래 결론", "where": "본문 맨 아래(카드 밑)", "shape": "연한 바탕 위 가운데 정렬한 크고 굵은 글"},
    "band": {"label": "본문 위 띠", "where": "본문 맨 위", "shape": "연한 바탕에 왼쪽 세로선을 둔 띠 안 굵은 글"},
    "big": {"label": "본문 위 큰 글자", "where": "본문 맨 위", "shape": "선과 바탕 없이 가운데 정렬한 크고 굵은 글"},
}
DEFAULT = "band"


def applies(run: "Path | None") -> bool:
    if run is None:
        return False
    import page_structure
    return page_structure.drop(Path(run))


def ai(run: Path) -> "dict | None":
    import theme_ref
    return theme_ref.key_message(Path(run))


def ai_form(run: Path) -> "str | None":
    f = (ai(run) or {}).get("form")
    return f if f in FORMS else None


def pick(run: Path) -> "str | None":
    try:
        f = json.loads((Path(run) / PICK_FILE).read_text(encoding="utf-8")).get("form")
    except (OSError, ValueError, AttributeError):
        return None
    return f if f in FORMS else None


def save_pick(run: Path, form: str, by: str = "dashboard") -> dict:
    if form not in FORMS:
        raise ValueError("핵심 문장 모양은 " + " · ".join(v["label"] for v in FORMS.values()) + " 중 하나")
    doc = {"_note": "사람 전속 기록 — run 화면 07 「핵심 문장 모양」. 에이전트가 대신 고르지 않는다.", "form": form, "by": by,
           "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    (Path(run) / PICK_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def awaiting_pick(run: Path) -> bool:
    return applies(run) and pick(run) is None


def form(run: Path) -> str:
    return pick(run) or ai_form(run) or DEFAULT


def overriding(run: "Path | None") -> bool:
    return applies(run) and pick(run) is not None and pick(run) != ai_form(run)


def place(run: Path) -> "dict | None":
    if not applies(run):
        return None
    a, p = ai(run), pick(run)
    if p and p != ai_form(run):
        return {"where": FORMS[p]["where"], "shape": FORMS[p]["shape"], "own_css": False}
    return {"where": a["where"], "shape": a["shape"], "own_css": True} if a else None


_SHAPE = {
    "band": "background:var(--accent-soft,#EEF3F9){i};border:0{i};border-left:6px solid var(--accent,#1B7A88){i};border-radius:0{i};"
            "color:#1a1a1a{i};text-align:left{i};justify-content:flex-start{i};font-weight:800{i};box-shadow:none{i};padding:10px 16px{i}",
    "below": "background:var(--accent-soft,#EEF3F9){i};border:0{i};border-radius:8px{i};color:var(--accent-strong,#16324C){i};"
             "text-align:center{i};justify-content:center{i};font-weight:800{i};box-shadow:none{i};padding:12px 20px{i}",
    "big": "background:transparent{i};border:0{i};border-radius:0{i};color:var(--accent-strong,#16324C){i};"
           "text-align:center{i};justify-content:center{i};font-weight:800{i};box-shadow:none{i};padding:4px 16px{i}",
}


_PAINT = ("background-color", "border-left", "border-radius", "color", "text-align", "font-weight")
_PAINT_JS = """(keys) => { const c = getComputedStyle(document.querySelector('.slide__msg'));
  return Object.fromEntries(keys.map(k => [k, c.getPropertyValue(k)])); }"""


def painted(run: "Path | None", browser, css_text: str, w: int, h: int) -> dict:
    if not applies(run):
        return {}
    html = ('<!doctype html><meta charset="utf-8"><style>.slide .slide__msg{' + _SHAPE[form(run)].replace("{i}", "") + "}" + css_text
            + '</style><section class="slide"><div class="slide__msg">가</div></section>')
    def read(b) -> dict:
        page = b.new_page(viewport={"width": w, "height": h})
        try:
            page.set_content(html)
            return page.evaluate(_PAINT_JS, list(_PAINT))
        finally:
            page.close()
    if browser is not None:
        got = read(browser)
    else:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                got = read(b)
            finally:
                b.close()
    return {**got, "font-size": "30px", "line-height": "1.3", "padding": "12px 24px", "box-shadow": "none", "word-break": "keep-all"}


def css(run: "Path | None") -> str:
    if not applies(run):
        return ""
    f, over = form(run), overriding(run)
    out = ""
    if f == "below":
        out += (".slide .slide__msg{order:99;margin:14px 0 0!important}"
                ".km-wrap .km-over{top:auto;bottom:0}")
    if f != DEFAULT or over:
        shape = _SHAPE[f].replace("{i}", "!important" if over else "")

        size = "" if f == "band" else "font-size:calc(var(--type-body,16pt)*1.5)" + ("!important" if over else "") + ";"
        out += ".slide .slide__msg{word-break:keep-all;text-wrap:balance;" + size + shape + "}"
        if over and f != "band":
            out += ".slide .km-over .slide__msg{font-size:32px!important}"
    return "\n/* 핵심 문장 모양(07) */\n" + out + "\n" if out else ""


def view(run: Path) -> "dict | None":
    if not applies(run):
        return None
    a, rec = ai(run) or {}, ai_form(run)
    forms = []
    for k, v in FORMS.items():
        if k == rec:
            why = (f"레퍼런스 {a['pages']}쪽의 모양" if a["from"] == "reference" else "레퍼런스에 없는 모양 — AI가 새로 정함")
            why += " — " + (a["shape"] if a["from"] == "reference" else a["reason"])
        elif rec:
            why = "레퍼런스에서 읽은 모양이 아닙니다 — " + v["shape"]
        else:
            why = v["shape"]
        forms.append({"key": k, "label": v["label"], "why": why, "rec": k == rec})
    return {"forms": forms, "pick": pick(run), "now": form(run), "rec": rec, "waiting": awaiting_pick(run)}
