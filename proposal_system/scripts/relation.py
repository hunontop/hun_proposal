# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

KINDS = {
    "수렴": "여럿이 하나로 모인다 — 출발 칸 여럿에서 모이는 칸 하나로 선이나 화살표가 들어간다",
    "깔때기": "많은 것에서 적은 것으로 좁힌다 — 뒤로 갈수록 칸의 폭이나 높이가 눈에 띄게 줄어든다",
    "순환": "끝이 처음으로 돌아간다 — 마지막 칸에서 첫 칸으로 되돌아가는 화살표가 있다",
    "확산": "하나에서 여럿으로 퍼진다 — 가운데 칸 하나에서 여러 칸으로 선이나 화살표가 나간다",
}
HUB = ("수렴", "확산")
_WORDS = (
    ("깔때기", re.compile(r"깔때기|퍼널|좁(?:히|혀|아지|아진)|추려")),
    ("수렴", re.compile(r"수렴|합류|(?:하나|한\s?[가-힣]+|가운데|중앙)(?:으)?로\s*(?:모[이여인]|합)")),
    ("순환", re.compile(r"순환|사이클|되풀이|되돌아|처음으로\s*돌아")),
    ("확산", re.compile(r"확산|방사형|뻗어|퍼(?:지|져|진)")),
)
MARK = "`수렴`: 여럿이"
BOARD_MARK = "`relation_kept`"


def of(slide: "dict | None") -> str:
    t = str((slide or {}).get("form_intent") or "")
    return next((k for k, rx in _WORDS if rx.search(t)), "")


def _slides(run: Path) -> list[dict]:
    try:
        d = json.loads((Path(run) / "storyline.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in d.get("slides") or [] if isinstance(s, dict)]


def rows(run: Path) -> dict[str, dict]:
    import diagram
    out = {}
    try:
        wf = {str(e.get("slide_id")): e for e in json.loads((Path(run) / "wireframe.json").read_text(encoding="utf-8")).get("slides") or [] if isinstance(e, dict)}
    except (OSError, ValueError, AttributeError):
        wf = {}
    try:
        import slide_form
        made = slide_form.effective_map(Path(run))
    except Exception:
        made = {}
    for s in _slides(run):
        k, n = of(s), str(s.get("n"))
        if not k:
            continue
        m = made.get(n) or {}
        p = diagram.plan(wf.get(n))
        if n not in wf:
            st, why = "unknown", ""
        elif any(x.get("kind") == k for x in p):
            st, why = "kept", ""
            if m.get("draw") == "html" or m.get("via") == "html":
                st, why = "dropped", TEMPLATE
        else:
            st, why = "dropped", next((str(x.get("why") or "") for x in p if x.get("kind") == "없음"), "")
        out[n] = {"kind": k, "intent": str(s.get("form_intent") or ""), "state": st, "why": " ".join(why.split())}
    return out


TEMPLATE = "「템플릿 슬라이드」 배치에는 이 모양이 없습니다"


def dropped_line(r: dict) -> str:
    if r["why"] == TEMPLATE:
        return f"원고는 이 장을 「{r['intent']}」(으)로 적었는데 {TEMPLATE} — 06 「슬라이드별 제작 방식」에서 「맞춤 슬라이드」나 그 가안을 따른 이미지로 바꾸면 보입니다"
    return (f"원고는 이 장을 「{r['intent']}」(으)로 적었는데 배치에 그 모양({r['kind']})이 없습니다"
            + (f" — AI가 적은 까닭: {r['why']}" if r["why"] else ""))


def board_block(run: Path) -> list[str]:
    rs = [(str(s.get("n")), of(s), str(s.get("form_intent"))) for s in _slides(run) if of(s)]
    if not rs:
        return []
    return ["## 관계가 정해진 장 — 나란한 칸으로 바꾸지 않는다",
            "원고가 아래 장의 관계를 적어 두었다. 추천 후보의 스케치에 그 모양을 그린다. 레퍼런스에 맞는 쪽이 없으면 `bespoke`로 짠다. "
            f"이 장의 후보마다 {BOARD_MARK}에 스케치가 그 관계를 보이면 true, 아니면 false를 적는다(사람이 고를 때 보인다).",
            *[f"- {n}장: 「{t}」 → **{k}**: {KINDS[k]}" for n, k, t in rs], ""]


def board_problems(run: Path, doc: dict, prompt: Path) -> list[str]:
    try:
        if BOARD_MARK not in prompt.read_text(encoding="utf-8"):
            return []
    except OSError:
        return []
    by, errs = {str(s.get("n")): of(s) for s in _slides(run)}, []
    for e in doc.get("slides") or []:
        n = str((e or {}).get("n"))
        if not by.get(n):
            continue
        cs = [c for c in e.get("candidates") or [] if isinstance(c, dict)]
        if any(not isinstance(c.get("relation_kept"), bool) for c in cs):
            errs.append(f"장 {n}: 후보마다 relation_kept(true/false)를 적어라 — 스케치가 {by[n]}({KINDS[by[n]].split(' — ')[0]})을 보이는가")
        elif cs and not any(c["relation_kept"] for c in cs):
            errs.append(f"장 {n}: {by[n]}을 보이는 후보가 하나도 없다 — 하나는 그 모양으로 짜라(레퍼런스에 없으면 bespoke)")
    return errs


def drawn_lines(kinds: list[str]) -> list[str]:
    how = {
        "수렴": "출발 칸마다 `data-part`, 모이는 칸에 `data-to`, 둘을 잇는 선·화살표에 `data-link`",
        "확산": "가운데 칸에 `data-to`, 퍼져 나간 칸마다 `data-part`, 둘을 잇는 선·화살표에 `data-link`",
        "깔때기": "단계 칸마다 넓은 쪽부터 차례로 `data-part` — 뒤로 갈수록 폭(또는 높이)을 앞 칸의 90% 아래로 줄인다",
        "순환": "칸마다 `data-part`, 마지막에서 처음으로 돌아가는 화살표에 `data-link=\"back\"`",
    }
    ks = [k for k in kinds if k in KINDS]
    return ["- **관계를 나란한 칸으로 바꾸지 않는다.** 아래 표시를 달면 엔진이 자리와 크기를 재어 관계가 보이는지 확인한다. 선과 화살표는 `<svg>`로 그린다.",
            *[f"  - {k}: {how[k]}" for k in ks]] if ks else []


MEASURE_JS = """() => { const R = q => [...document.querySelectorAll('section.slide ' + q)].map(e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e);
  return {x: r.x, y: r.y, w: r.width, h: r.height, v: e.getAttribute('data-link') || '', on: c.visibility !== 'hidden' && c.opacity !== '0'}; }).filter(r => r.on && (r.w > 1 || r.h > 1));
  return {part: R('[data-part]'), to: R('[data-to]'), link: R('[data-link]')}; }"""


def shape_problems(kinds: list[str], m: dict) -> list[str]:
    out, part, to, link = [], m.get("part") or [], m.get("to") or [], m.get("link") or []
    for k in kinds:
        if k not in KINDS:
            continue
        if len(part) < 2:
            out.append(f"{k}: `data-part`를 단 칸이 {len(part)}개다 — 관계를 이루는 칸마다 단다")
            continue
        if k in HUB:
            if len(to) != 1:
                out.append(f"{k}: {'모이는' if k == '수렴' else '퍼져 나가는'} 칸(`data-to`)이 {len(to)}개다 — 하나가 있어야 한다. 나란한 칸만으로는 관계가 보이지 않는다")
            elif not link:
                out.append(f"{k}: 칸을 잇는 선·화살표(`data-link`)가 없다")
        elif k == "깔때기":
            less = lambda d: all(b[d] <= a[d] * .92 for a, b in zip(part, part[1:]))
            if not (less("w") or less("h")):
                out.append("깔때기: 칸이 차례로 좁아지지 않는다(폭 " + " → ".join(str(round(p["w"])) for p in part[:5]) + ") — 뒤 칸을 앞 칸의 90% 아래로 줄인다")
        elif k == "순환" and not any(x["v"] == "back" for x in link):
            out.append("순환: 처음으로 돌아가는 화살표(`data-link=\"back\"`)가 없다")
    return out


def look_line(run: "Path | None", n: Any) -> str:
    r = rows(Path(run)).get(str(n).rstrip("AB")) if run is not None else None
    return f"{r['kind']}({KINDS[r['kind']].split(' — ')[1]})" if r and r["state"] == "kept" else ""
