# -*- coding: utf-8 -*-
from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

FILE = "theme/chrome.html"
MAX_BYTES = 12000
PARTS = ("header", "footer")


SLOTS_HEADER = {
    "section": "단락 이름표 전체(예: 「2-3. 청년가게 운영계획」)",
    "section_no": "단락 번호만(예: 「2-3」 — 없으면 빈칸)",
    "section_name": "단락 이름만(번호 뺀 것)",
    "para_no": "단락 순번(1, 2, 3… — 띠 숫자 상자처럼 쓸 때)",
    "title": "제목(제목 강조 단어 꾸밈 포함 — 엔진이 넣는다)",
    "subtitle": "부제(한 줄 요지 — 없으면 빈칸)",
    "proposer": "제안사 이름 또는 로고",
}
SLOTS_FOOTER = {
    "project": "덱 이름",
    "proposer": "제안사 이름",
    "page": "쪽 표시 전체(예: 「09 / 13」)",
    "page_no": "쪽 번호만",
    "page_total": "전체 쪽 수",
    "client_logo": "발주처 로고(있을 때만)",
}
REQUIRED = {"header": ("title",), "footer": ()}

_PART = re.compile(r'<template\s+data-part\s*=\s*["\'](header|footer)["\']\s*>(.*?)</template\s*>', re.S | re.I)
_SLOT = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
_BAD = re.compile(r"<\s*(script|iframe|object|embed|link|meta|style|form|input)\b|javascript:|\son\w+\s*=|"
                  r"https?://|@import|url\s*\(", re.I)
_SECTION = re.compile(r"^\s*((?:\d+(?:[-.]\d+)*)|(?:[IVXⅠ-Ⅻ]+)|[①-⑳])[.)]?\s+(.+?)\s*$")


class ChromeTplError(ValueError):
    pass


def path(run: Path) -> Path:
    return Path(run) / FILE


def split_section(section: Any) -> tuple[str, str]:
    s = str(section or "").strip()
    m = _SECTION.match(s)
    return (m.group(1), m.group(2)) if m else ("", s)


def check(text: str) -> tuple[dict[str, str], list[str]]:
    probs: list[str] = []
    if len(text.encode("utf-8")) > MAX_BYTES:
        return {}, [f"맞춤 제목줄 틀이 {MAX_BYTES // 1000}KB를 넘는다"]
    parts: dict[str, str] = {}
    for m in _PART.finditer(text):
        part, body = m.group(1).lower(), m.group(2).strip()
        known = SLOTS_HEADER if part == "header" else SLOTS_FOOTER
        bad = _BAD.search(body)
        if bad:
            probs.append(f"{part}: 쓸 수 없는 것({bad.group(0).strip()}) — 스크립트·외부 주소·style 태그·이벤트 속성은 안 된다(꾸밈은 theme.css에)")
            continue
        unknown = sorted({s for s in _SLOT.findall(body) if s not in known})
        if unknown:
            probs.append(f"{part}: 모르는 재료 {', '.join('{{' + u + '}}' for u in unknown)} — 쓸 수 있는 것: "
                         + ", ".join("{{" + k + "}}" for k in known))
            continue
        miss = [r for r in REQUIRED[part] if r not in _SLOT.findall(body)]
        if miss:
            probs.append(f"{part}: 꼭 넣을 재료가 빠졌다: " + ", ".join("{{" + r + "}}" for r in miss))
            continue
        parts[part] = body
    if not parts and not probs:
        probs.append('틀이 없다 — <template data-part="header">…</template> 꼴로 적는다')
    return parts, probs


def load(run: "Path | None") -> tuple[dict[str, str], list[str]]:
    if run is None:
        return {}, []
    p = path(run)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return {}, []
    return check(text)


def _fill(tpl: str, values: dict[str, str]) -> str:
    return _SLOT.sub(lambda m: values.get(m.group(1), ""), tpl)


def header_html(tpl: str, slide: dict, title_html: str, proposer: str) -> str:
    no, name = split_section(slide.get("section"))
    vals = {"section": html.escape(str(slide.get("section") or "")), "section_no": html.escape(no),
            "section_name": html.escape(name), "para_no": html.escape(str(slide.get("_para_no") or "")),
            "title": title_html, "subtitle": html.escape(str(slide.get("message") or "")), "proposer": proposer}
    return _fill(tpl, vals)


def footer_html(tpl: str, *, project: str, proposer: str, page: str, client_logo: str) -> str:
    no, _, total = str(page or "").partition("/")
    vals = {"project": html.escape(project or ""), "proposer": html.escape(proposer or ""),
            "page": html.escape(page or ""), "page_no": html.escape(no.strip()),
            "page_total": html.escape(total.strip()), "client_logo": client_logo}
    return _fill(tpl, vals)


def prompt_block() -> str:
    head = "".join(f"- `{{{{{k}}}}}` {v}\n" for k, v in SLOTS_HEADER.items())
    foot = "".join(f"- `{{{{{k}}}}}` {v}\n" for k, v in SLOTS_FOOTER.items())
    return ("\n### 맞춤 제목줄·바닥줄(선택, 1.57) — 레퍼런스 구조가 엔진 제목줄과 다를 때\n"
            "**먼저 판단한다(경제적인 쪽이 기본)**: 레퍼런스 제목줄·바닥줄이 엔진 구조(아래)와 CSS만으로 나오면 엔진 구조를 쓴다 — "
            "이 파일을 만들지 않는다. 엔진 구조에 없는 **칸**(따로 떨어진 번호·아이콘 자리·두 줄 이름표 등)이 있어야만 할 때만 "
            "맞춤 틀을 짠다. 어느 쪽이든 master_design.json에 "
            '`"chrome_choice": {"use": "engine" 또는 "custom", "reason": "레퍼런스 9쪽 이름표는 굵은 글자 + 원 번호라 번호 칸이 따로 필요"}`'
            "를 적는다(07 화면에 보인다).\n"
            "엔진 제목줄은 `이름표(.badge) → 제목 → 부제`가 세로로 쌓인 한 가지 구조다. 레퍼런스가 다른 구조면"
            "(작은 번호 태그 + 굵은 글자, 굵은 글자 + 원 번호, 세로 색 막대 + 두 줄 이름표, 제목 앞 아이콘, 오른쪽 위 쪽 번호 원 등) "
            "CSS로는 만들 수 없다 — 그때 `theme/chrome.html`에 **구조를 직접** 짠다. 엔진이 장마다 재료를 끼우고, "
            "제목줄 높이·넓이는 엔진이 정한 그대로다(넘치면 07 화면에 알린다). 꾸밈은 `theme/theme.css`에 적는다 — "
            "틀 안 이름은 자유롭게 짓되 `.ck-h .내이름`처럼 쓴다.\n"
            '```html\n<template data-part="header">\n  <div class="hd-row"><span class="hd-no">{{section_no}}</span>'
            '<span class="hd-name">{{section_name}}</span></div>\n  <div class="title">{{title}}</div>\n'
            '  <div class="subtitle">{{subtitle}}</div>\n</template>\n<template data-part="footer">\n'
            '  <span class="proj">{{project}}</span><span class="page">{{page_no}} / {{page_total}}</span>\n</template>\n```\n'
            "제목줄 재료:\n" + head + "바닥줄 재료:\n" + foot +
            "- 안 되는 것: 스크립트·외부 주소·`<style>` 태그·이벤트 속성(검사에 걸리면 그 부분은 엔진 기본으로 돌아간다). "
            "엔진 구조로 충분하면 이 파일을 만들지 않는다.\n")
