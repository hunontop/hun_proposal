# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

FIELDS = {
    "corner": "모서리(각짐·둥글기 정도)",
    "border": "카드 둘레 선·그림자",
    "head": "칸 제목의 모양(띠·알약·탭·글자만)과 무늬·그러데이션",
    "link": "칸과 칸, 본문과 결론을 잇는 모양(뾰족한 이음·화살표)",
    "result": "카드 안 결론 칸·아래 결론 띠",
    "label": "소제목(알약·한쪽만 둥근 띠·밑줄)",
    "emphasis": "문장을 강조하는 방식(각진 띠·인용 띠·큰 글자)",
}
KEY = "box_look"
_SHAPE = re.compile(r"모서리|둥근|둥글|테두리|경계선|외곽선|그림자|헤더 ?띠|칸 ?머리|칸 ?제목|알약|결론 (?:영역|칸|띠)|상자|카드|이름표")


SKETCH_JS = r"""(km) => {
  const root = document.querySelectorAll('section.slide');
  const all = [...document.querySelectorAll('section.slide *')].filter(e => !['STYLE', 'SCRIPT'].includes(e.tagName));
  const seen = c => c && c !== 'transparent' && !/rgba\(.*, 0\)$/.test(c);
  const isBox = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return r.width > 40 && r.height > 16 && !e.closest('svg') && (seen(s.backgroundColor) || s.backgroundImage !== 'none'
      || ['Top', 'Left', 'Right', 'Bottom'].some(k => parseFloat(s['border' + k + 'Width']) > 0 && seen(s['border' + k + 'Color']))); };
  const box = new Set(all.filter(isBox));
  const H = e => { const s = e.closest('section.slide'); return s ? s.getBoundingClientRect().height : innerHeight; };
  const round = new Map(all.filter(e => box.has(e)).map(e => { const r = e.getBoundingClientRect(), m = Math.min(r.width, r.height), c = getComputedStyle(e);
    const v = ['TopLeft', 'TopRight', 'BottomLeft', 'BottomRight'].map(k => { const t = c['border' + k + 'Radius'].split(' ')[0]; return t.endsWith('%') ? parseFloat(t) / 100 * m : parseFloat(t) || 0; });
    return [e, m >= .14 * H(e) && Math.min(...v) >= .42 * m ? c.borderRadius : '']; }).filter(x => x[1]));
  const flat = t => (t || '').replace(/\s+/g, '');
  const want = new Set(((km || {}).texts || []).map(flat).filter(Boolean)), line = [];
  if (Object.keys((km || {}).style || {}).length) root.forEach(s => { const c = all.filter(e => s.contains(e) && !e.closest('svg') && want.has(flat(e.textContent)) && e.getBoundingClientRect().width > 0);
    const e = c.find(x => box.has(x)) || c[0]; if (e) line.push(e); });
  const st = document.createElement('style');
  st.textContent = 'section.slide *::before,section.slide *::after{background:none!important;border-color:transparent!important;'
    + 'box-shadow:none!important;color:#111!important}';
  document.head.appendChild(st);
  document.documentElement.style.setProperty('background', '#fff', 'important');
  document.body.style.setProperty('background', '#fff', 'important');
  root.forEach(s => { s.style.setProperty('background', '#fff', 'important'); s.style.setProperty('box-shadow', 'none', 'important'); });
  all.forEach(e => { const p = (k, v) => e.style.setProperty(k, v, 'important');
    if (e.closest('svg')) { if (e.tagName.toLowerCase() === 'svg') p('filter', 'grayscale(1)'); return; }
    if (e.tagName === 'IMG') { p('filter', 'grayscale(1)'); return; }
    p('background', 'none'); p('box-shadow', 'none'); p('border-color', 'transparent'); p('border-radius', '0');
    p('color', '#111'); p('-webkit-text-fill-color', '#111'); p('text-shadow', 'none');
    if (round.has(e)) p('border-radius', round.get(e));
    if (box.has(e)) { p('outline', '1px dashed #9a9a9a'); p('outline-offset', '-1px'); } });
  line.forEach(e => { e.querySelectorAll('*').forEach(x => { x.style.setProperty('outline', 'none', 'important'); for (const k of ['font-size', 'font-weight', 'line-height']) x.style.setProperty(k, 'inherit', 'important');
      for (const k of ['color', '-webkit-text-fill-color']) x.style.setProperty(k, km.style.color, 'important'); });
    Object.entries({...km.style, '-webkit-text-fill-color': km.style.color, outline: 'none'}).forEach(([k, v]) => e.style.setProperty(k, v, 'important')); });
  return line.length;
}"""


def has_box_refs(run: "Path | None") -> bool:
    if run is None:
        return False
    try:
        import body_refs
        return any("box" in (i.get("roles") or []) for i in body_refs.load(Path(run))["items"])
    except Exception:
        return False


def _master(run: Path) -> dict:
    try:
        d = json.loads((Path(run) / "master_design.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def load(run: "Path | None") -> dict:
    v = _master(Path(run)).get(KEY) if run is not None else None
    return {k: str(v[k]).strip() for k in FIELDS if str(v.get(k) or "").strip()} if isinstance(v, dict) else {}


def errors(doc: dict, run: Path) -> list[str]:
    if not has_box_refs(run):
        return []
    v = doc.get(KEY)
    if not isinstance(v, dict):
        return [f"{KEY} 없음 — 「상자 디자인」 조각을 직접 열어 보고 {', '.join(FIELDS)}를 칸마다 적어라(프롬프트 「상자 모양」). "
                "레퍼런스에 없으면 「없음」이라고 적는다"]
    errs = [f"{KEY}.{k} 없음 — {label}. 레퍼런스에 없으면 「없음」" for k, label in FIELDS.items() if not str(v.get(k) or "").strip()]
    cut = shape_sentences(str(doc.get("look") or ""))
    if cut:
        errs.append(f"look에 상자 모양이 들어 있다(「{cut[0][:60]}」) — 상자 모양은 {KEY}에만 적고 look에는 무드·색·삽화만 남겨라")
    return errs


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?。])\s+", text.strip()) if s]


def shape_sentences(look: str) -> list[str]:
    return [s for s in _sentences(look) if _SHAPE.search(s)]


def look_only(look: str) -> str:
    return " ".join(s for s in _sentences(look) if not _SHAPE.search(s))


_THING = re.compile(r"상자|카드|칸|표|띠|판|알약|이름표|아이콘|삽화|선화|일러스트|그림|사진|인물|사람|글자|글씨|문장")
_OWN_BG = re.compile(r"(?:상자|카드|칸|표|띠|판|머리|알약|이름표)(?:의|은|는)? ?(?:바탕|배경)|(?:바탕|배경)(?:에서|으로)")


def without_slide_bg(look: str) -> str:
    out = []
    for s in _sentences(look):
        word = "바탕|배경" if _THING.search(s) else "바탕|배경|곡면|물결"
        if not re.search(word, s):
            out.append(s)
            continue
        keep = []
        for c in re.split(r"(?<=,)\s+(?![^()]*\))", re.sub(r"\s+—\s+", ", ", s)):
            m = None if _OWN_BG.search(c) else re.match(rf".*(?:{word})(?:색)?(?:에는|에|을|를|이|은|는)?(?: 위에| 위)?(?:\([^)]*\))?[\s,]*", c)
            c = c[m.end():] if m and _THING.search(c[m.end():]) else "" if m else c
            c = re.sub(r"^그 위에 ", "", c)
            if c.strip(" .,"):
                keep.append(c.strip())
        if keep:
            t = " ".join(keep).rstrip(",")
            out.append(t + "." if s[-1] == "." and t[-1] != "." else t)
    return " ".join(out)


def lines(run: "Path | None") -> str:
    v = load(run)
    if v:
        return " · ".join(f"{FIELDS[k].split('(')[0]}: {t}" for k, t in v.items())
    if run is None:
        return ""
    feats = [str(f.get("what") or "") for f in _master(Path(run)).get("reference_features") or []
             if isinstance(f, dict) and f.get("decision") == "옮김" and _SHAPE.search(str(f.get("what") or ""))]
    return " · ".join(feats)


def rows(run: Path) -> list[dict]:
    return [{"key": k, "label": FIELDS[k], "text": t} for k, t in load(run).items()]


def prompt_block(run: Path) -> str:
    if not has_box_refs(run):
        return ""
    ex: dict[str, Any] = {k: f"… {label}" for k, label in FIELDS.items()}
    return ("\n\n### 상자 모양 — 반드시 적는다\n"
            "「상자 디자인」 조각을 **직접 열어 보고** 눈에 보이는 모양을 칸마다 구체적으로 적는다. 그림 모델은 이 글과 조각 그림만 보고 "
            "상자를 그린다 — 「깔끔한 카드」 같은 인상이 아니라 그대로 따라 그릴 수 있는 말로(예: 「모서리 각짐」 「둘레 선 없음」 "
            "「띠 양 끝에 겹친 사각 무늬와 대각선 그러데이션」 「흰 본문 아래가 뾰족하게 내려와 연한 결론 칸으로 이어짐」). 조각에 없는 것은 "
            "지어내지 말고 「없음」. 조각끼리 다르면 가장 자주 나오는 모양을 앞에 적는다. 색 이름은 적지 않는다(키 컬러가 정한다).\n"
            f"`{json.dumps({KEY: ex}, ensure_ascii=False)}`\n"
            "**`look`에는 상자 모양을 적지 않는다** — 무드·색·배경·삽화만. 두 곳에 적으면 그림이 어느 쪽을 따를지 갈린다(엔진이 돌려보낸다).\n")
