# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

MASTER = "master_design.json"
STATE_FILE = "theme/fonts_state.json"
PICK_FILE = "font_pick.json"
DEFAULT_FALLBACK = "Pretendard"


CATALOG: dict[str, dict[str, str]] = {
    "Pretendard": {"license": "SIL OFL", "url": "https://github.com/orioncactus/pretendard", "feel": "중립 고딕(현대·깔끔)"},
    "Noto Sans KR": {"license": "SIL OFL", "url": "https://fonts.google.com/noto/specimen/Noto+Sans+KR", "feel": "중립 고딕"},
    "IBM Plex Sans KR": {"license": "SIL OFL", "url": "https://github.com/IBM/plex", "feel": "단정한 고딕(기업 문서)"},
    "Spoqa Han Sans Neo": {"license": "SIL OFL", "url": "https://spoqa.github.io/spoqa-han-sans/", "feel": "둥근 기운의 고딕"},
    "SUIT": {"license": "SIL OFL", "url": "https://sun.fo/suit/", "feel": "얇게도 굵게도 고른 고딕"},
    "NanumSquare": {"license": "SIL OFL", "url": "https://hangeul.naver.com/font", "feel": "네모난 제목용 고딕"},
    "NanumGothic": {"license": "SIL OFL", "url": "https://hangeul.naver.com/font", "feel": "부드러운 본문 고딕"},
    "GmarketSans": {"license": "무료(상업 사용 가능)", "url": "https://corp.gmarket.com/fonts/", "feel": "굵은 기하학 고딕(제목)"},
}
_ALIASES = {"g마켓 산스": "GmarketSans", "gmarket sans": "GmarketSans", "본고딕": "Noto Sans KR",
            "noto sans cjk kr": "Noto Sans KR", "나눔스퀘어": "NanumSquare", "나눔고딕": "NanumGothic",
            "스포카 한 산스": "Spoqa Han Sans Neo", "프리텐다드": "Pretendard"}
_SAFE_NAME = re.compile(r"^[\w가-힣 .\-]{1,48}$")


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def canon(name: Any) -> str:
    n = str(name or "").strip().strip("'\"")
    return _ALIASES.get(n.lower(), next((k for k in CATALOG if k.lower() == n.lower()), n))


def load(run: "Path | None") -> "dict | None":
    if run is None:
        return None
    try:
        doc = json.loads((Path(run) / MASTER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    t = doc.get("typography") if isinstance(doc, dict) else None
    if not isinstance(t, dict):
        return None
    fam = canon(t.get("family"))
    fb = canon(t.get("fallback") or DEFAULT_FALLBACK)
    if not fam or not _SAFE_NAME.match(fam) or not _SAFE_NAME.match(fb):
        return None
    w = t.get("title_weight")
    out = {"family": fam, "fallback": fb, "reference_font": str(t.get("reference_font") or ""),
           "reason": str(t.get("reason") or ""), "feel": str(t.get("feel") or ""),
           "title_weight": int(w) if isinstance(w, (int, float)) and 300 <= w <= 900 else None}
    for k in ("title_tracking", "body_tracking"):
        v = str(t.get(k) or "").strip()
        out[k] = v if re.fullmatch(r"-?\d*\.?\d+(em|px)", v) else ""
    return out


def state(run: Path) -> dict:
    try:
        d = json.loads((Path(run) / STATE_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(run: Path, found: dict[str, bool]) -> None:
    p = Path(run) / STATE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"checked_at": _now(), "installed": found}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def installed(run: Path, name: str) -> "bool | None":
    return (state(run).get("installed") or {}).get(name)


def pick(run: Path) -> "str | None":
    try:
        v = json.loads((Path(run) / PICK_FILE).read_text(encoding="utf-8")).get("decision")
    except (OSError, ValueError, AttributeError):
        return None
    return v if v == "fallback" else None


def save_pick(run: Path, by: str = "dashboard") -> dict:
    doc = {"_note": "사람 전속 기록 — run 화면 07에서 「대체 글꼴로 진행」을 골랐다. 에이전트가 대신 고르지 않는다.",
           "decision": "fallback", "by": by, "at": _now()}
    (Path(run) / PICK_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def effective_family(run: "Path | None") -> "str | None":
    t = load(run)
    if not t:
        return None
    return t["family"] if installed(Path(run), t["family"]) else t["fallback"]


def view(run: Path) -> "dict | None":
    t = load(run)
    if not t:
        return None
    have = installed(run, t["family"])
    cat = CATALOG.get(t["family"])
    return {**t, "installed": have, "catalog": cat, "effective": effective_family(run),
            "picked_fallback": pick(run) == "fallback",
            "recommend_install": have is False and bool(cat) and pick(run) != "fallback"}


def css(run: "Path | None", title_px: "int | None" = None) -> str:
    rules = []
    t = load(run)
    if t:
        fam = effective_family(run)
        stack = ", ".join(f'"{x}"' for x in dict.fromkeys([fam, t["fallback"]])) + ", sans-serif"
        rules.append(f".slide, .ck-h, .ck-f, .compose {{ font-family: {stack}; }}")
        if t["title_weight"]:
            rules.append(f".ck-h .title, .ck-h .bd-title {{ font-weight: {t['title_weight']}; }}")
        if t["title_tracking"]:
            rules.append(f".ck-h .title, .ck-h .bd-title {{ letter-spacing: {t['title_tracking']}; }}")
        if t["body_tracking"]:
            rules.append(f".compose, .slide__msg {{ letter-spacing: {t['body_tracking']}; }}")
    if title_px:
        rules.append(f".ck-h .title {{ font-size: {int(title_px)}px; }}")
    return ("\n/* 1.57 글자 설계(06 제목 크기 · 07 글꼴) */\n" + "\n".join(rules) + "\n") if rules else ""


def image_line(run: "Path | None") -> str:
    t = load(run)
    if not t:
        return ""
    fam = effective_family(run)
    feel = t["feel"] or (CATALOG.get(fam) or {}).get("feel") or ""
    return f"그림 안 글자 글꼴: {fam}" + (f"({feel})" if feel else "") + " — 제목줄·다른 장과 같은 글꼴 느낌으로."


DETECT_JS = """names => { const c = document.createElement('canvas').getContext('2d');
  const t = '가나다라마바사 ABCabc 0123', base = ['monospace', 'serif'];
  const w = f => { c.font = '40px ' + f; return c.measureText(t).width; };
  const b = base.map(w); const out = {};
  for (const n of names) out[n] = base.some((x, i) => Math.abs(w('"' + n + '", ' + x) - b[i]) > 0.5);
  return out; }"""


def detect_with(page: Any, run: Path) -> dict[str, bool]:
    t = load(run) or {}
    names = list(dict.fromkeys([x for x in (t.get("family"), t.get("fallback")) if x] + list(CATALOG)))
    found = page.evaluate(DETECT_JS, names)
    found = {k: bool(v) for k, v in (found or {}).items()}
    save_state(run, found)
    return found


def recheck(run: Path) -> dict[str, bool]:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content("<html><body></body></html>")
        found = detect_with(pg, run)
        b.close()
    return found


def prompt_block(run: Path) -> str:
    st = state(run).get("installed") or {}
    have = [k for k, v in st.items() if v]
    cat = "\n".join(f"- {k} — {v['feel']} · {v['license']} · {v['url']}" for k, v in CATALOG.items())
    return ("\n### 글자 설계(1.57) — 글꼴·굵기·자간은 여기서 한 번 정하고 덱 전체에 쓴다\n"
            "레퍼런스 글꼴을 보고 master_design.json에 적는다(글자 크기는 06에서 정했다 — 본문 최소 크기는 04 분량 기준 그대로):\n"
            '`"typography": {"reference_font": "굵은 기하학 고딕(○○ 계열로 보임)", "family": "GmarketSans", '
            '"fallback": "Pretendard", "feel": "굵은 기하학 고딕", "title_weight": 800, "title_tracking": "-0.02em", '
            '"body_tracking": "0em", "reason": "9쪽 제목이 굵고 각진 고딕"}`\n'
            "- family는 레퍼런스에 가장 가까운 글꼴. 이 컴퓨터에 없으면 사람이 설치를 고를 수 있게 **아래 목록(무료·상업 사용 가능)에서** 고른다 — "
            "목록 밖 글꼴은 설치를 권하지 않고 fallback으로 간다. fallback은 이 컴퓨터에 있는 글꼴로.\n"
            "- 엔진은 글꼴을 내려받거나 설치하지 않는다. 외부 주소 웹폰트(@import·url)도 쓰지 않는다.\n"
            f"- 이 컴퓨터에 있다고 잰 글꼴: {', '.join(have) if have else '(아직 안 잼 — 07 견본을 찍을 때 잰다)'}\n"
            "설치를 권할 수 있는 글꼴:\n" + cat + "\n")
