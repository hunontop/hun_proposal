#!/usr/bin/env python3
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import relation

FIELD = "diagram"
MARK = "## 도식 `diagram`"
KINDS = {
    "흐름": "순서·일정·절차 — 단계 칸을 한 방향으로 놓고 화살표로 잇는다. 때(1~2주 차)와 할 일을 따로 떼어 적는다",
    "갈래": "조건에 따라 달라지는 것 — 조건 하나에서 두세 갈래로 나눈다",
    "비교": "전·후, 우리·기존 — 같은 항목을 같은 줄에 놓고 두 면으로 나눈다",
    "구성": "한 덩어리를 이루는 것들 — 묶음별 칸(예: 구 지원 / 자부담)이나 평면·나무 모양으로 놓는다",
    "수치": "숫자가 주인공 — 숫자를 크게 떼고 단위와 무엇의 수인지를 작게 붙인다",
    **relation.KINDS,
    "없음": "도식으로 바꿀 관계가 없다 — `why`에 이유를 적는다",
}
BURIED = 45
PARAGRAPH = 90
_SKIP = re.compile(r"cover|toc|agenda|closing|statement|표지|목차|끝인사|감사|간지|divider", re.I)
_SEQ = re.compile(r"\d+\s*(?:[~∼–-]\s*\d+\s*)?(?:주\s*차|단계|일\s*차|개월\s*차|차시|분기|월(?!\s*\d))")
_ORDER = re.compile(r"먼저|이어서|그다음|다음으로|마지막으로|그 뒤")
_BRANCH = re.compile(r"없으면|못하면|안\s?되면|어려우면|불가하면|불가능하면")
_COMPARE = re.compile(r"반면|에 비해|(?:기존|종전|지금까지).{2,60}(?:새로|바꾸|바뀌|개선|앞으로|이제)")
_NUM = re.compile(r"\d[\d,.]*\s*(?:%|퍼센트|원|명|개|㎡|석|곳|배|회|점|건|시간|m\b)")
_SEP = re.compile(r"(?<=[가-힣A-Za-z)\]㎡석])\s*[,·]\s*(?=[가-힣A-Za-z\d])")


def size(t: str) -> int:
    return len(re.sub(r"\s+", "", str(t)))


def _strings(v: Any) -> list[str]:
    if isinstance(v, str):
        return [v] if v.strip() else []
    if isinstance(v, dict):
        return [t for x in v.values() for t in _strings(x)]
    if isinstance(v, list):
        return [t for x in v for t in _strings(x)]
    return []


def texts(slide: dict) -> list[str]:
    out = [t for t in _strings(slide.get("fields")) + _strings(slide.get("bullets")) + _strings(slide.get("body"))
           if not re.search(r"\.(png|jpe?g|webp|svg)$", t, re.I)]
    return list(dict.fromkeys(out))


def buried(blocks: list[str]) -> list[str]:
    got: list[str] = []
    for b in blocks:
        if size(b) <= BURIED:
            continue
        for kind, hit in (("흐름", len(set(_SEQ.findall(b))) >= 3 or len(_ORDER.findall(b)) >= 2), ("갈래", _BRANCH.search(b)),
                          ("비교", _COMPARE.search(b)), ("구성", len(_SEP.findall(b)) >= 4), ("수치", len(_NUM.findall(b)) >= 3)):
            if hit and kind not in got:
                got.append(kind)
    return got


def skip(slide: dict) -> bool:
    return bool(_SKIP.search(f"{slide.get('role') or ''} {slide.get('section') or ''} {slide.get('template_id') or ''} {slide.get('title') or ''}"))


def needs(slide: dict, relations: bool = True) -> str:
    if skip(slide):
        return ""
    bs = texts(slide)
    kinds = buried(bs)
    if "흐름" not in kinds and len(set(_SEQ.findall("\n".join(bs)))) >= 3:
        kinds.append("흐름")
    long = max((size(b) for b in bs), default=0)
    why = []
    if relations and relation.of(slide):
        why.append(f"원고가 적은 관계 「{slide['form_intent']}」 = **{relation.of(slide)}**")
    if kinds:
        why.append("문장 속 관계: " + "·".join(kinds))
    if long > PARAGRAPH:
        why.append(f"{long}자 문단")
    return " · ".join(why)


def rule(mode: str) -> str:
    return ("- **문단을 쓰지 않는다. 관계대로 나눠 쓴다** — 화면 글 한 줄은 하나의 사실, "
            + ("공백 빼고 60자 안팎(최대 90자)" if mode == "handout" else "약 60자 이내") + ":\n"
            "  · 순서·일정·절차 → 단계마다 한 줄, 「때나 단계: 할 일」(예: 「1~2주 차: 영업신고, 장비 주문」)\n"
            "  · 조건에 따라 달라지는 것 → 갈래마다 한 줄, 「조건: 그때 하는 일」\n"
            "  · 전·후, 우리·기존 → 항목마다 「항목: 전 → 후」\n"
            "  · 여러 가지로 이루어진 것 → 묶음마다 한 줄, 「묶음 이름: 가, 나, 다」\n"
            "  · 숫자 → 「무엇: 숫자와 단위」로 떼어 적는다\n"
            "- 화면에서 뺀 설명·배경·출처는 버리지 말고 그 장의 `notes`(문자열, 발표자 메모)에 옮긴다. 숫자·이름·조건은 화면에 남긴다.")


def wireframe_block(deck: dict) -> str:
    rows = [(str(s.get("slide_id")), str(s.get("title") or "")[:30], w) for s in deck.get("slides") or [] if (w := needs(s))]
    if not rows:
        return ""
    return "\n".join([
        f"{MARK} — 문단을 글상자에 담지 않는다",
        "아래 장은 내용에 순서·조건·구성 같은 관계가 있다. 장마다 `diagram`을 **반드시** 적는다. 08 「배치 가안」이 이것을 뼈대로 그린다.",
        *[f"- {n}장({t}): {w}" for n, t, w in rows],
        "꼴: `\"diagram\": [{\"kind\": \"흐름\", \"items\": [\"1~2주 차 영업신고와 장비 주문\", \"3~5주 차 설치와 시제품 제작\"]}]` — 한 장에 1~3개.",
        *[f"- `{k}`: {v}" for k, v in KINDS.items()],
        "- `items`는 **그 장의 글에서 그대로 떼어 온 조각**이다(2~12개, 한 조각 40자 이내). 줄여 쓰거나 바꿔 쓰면 검사에서 되돌아온다. 이음말은 빼도 된다.",
        "- `수렴`·`확산`은 모이거나 퍼져 나가는 칸 하나를 `\"to\"`에 따로 적는다 — 그 장의 글 조각, 글에 없으면 `\"삽화: 휴대전화\"`처럼.",
        "- 「원고가 적은 관계」가 있는 장은 그 kind를 그대로 쓴다. 나란한 칸이나 차례로 바꾸지 않는다. 내용에 맞지 않아 빼야 하면 `없음`과 `why`를 적는다(사람이 06에서 본다).",
        "- 사람이 레퍼런스 장 표에서 고른 배치는 그대로 둔다 — 도식은 그 배치의 칸 **안에** 들어간다.",
        "- 어휘에 맞는 조각(예: flow_arrow)이 있으면 slots도 그것으로 고르고, 없으면 text_block에 두되 diagram은 적는다.",
    ])


def _norm(t: Any) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣%㎡]+", "", str(t))


def plan(ent: "dict | None") -> list[dict]:
    d = (ent or {}).get(FIELD)
    d = [d] if isinstance(d, dict) else d
    return [x for x in d if isinstance(x, dict)] if isinstance(d, list) else []


def asked(run: Path) -> bool:
    try:
        return MARK in (Path(run) / "wireframe_prompt" / "prompt.md").read_text(encoding="utf-8")
    except OSError:
        return False


def asked_relations(run: Path) -> bool:
    try:
        return relation.MARK in (Path(run) / "wireframe_prompt" / "prompt.md").read_text(encoding="utf-8")
    except OSError:
        return False


def check(wf: dict, deck: dict, relations: bool = False) -> list[str]:
    ents = {str(e.get("slide_id")): e for e in wf.get("slides") or [] if isinstance(e, dict)}
    errs = []
    for s in deck.get("slides") or []:
        n, why = str(s.get("slide_id")), needs(s, relations)
        if n not in ents:
            continue
        p = plan(ents[n])
        rel = relation.of(s) if relations and not skip(s) else ""
        if not p:
            if why:
                errs.append(f"slide {n}: diagram이 없다({why}) - 문단을 글상자에 담지 말고 도식을 정하거나, 관계가 없으면 kind 「없음」과 why를 적어라")
            continue
        blob = _norm(" ".join([str(s.get("title") or ""), str(s.get("key_message") or "")] + texts(s)))
        if rel and not any(x.get("kind") in (rel, "없음") for x in p):
            errs.append(f"slide {n}: 원고가 적은 관계 「{s['form_intent']}」이 사라졌다 - diagram kind를 「{rel}」로 적거나, 빼야 하면 「없음」과 why를 적어라")
        for x in p:
            k, items = x.get("kind"), x.get("items")
            if k not in KINDS:
                errs.append(f"slide {n}: diagram.kind {k!r} - {', '.join(KINDS)} 중 하나")
            elif k == "없음":
                if size(x.get("why") or "") < 8:
                    errs.append(f"slide {n}: diagram 「없음」인데 why(이유)가 없다")
            elif not isinstance(items, list) or not 2 <= len(items) <= 12 or not all(isinstance(i, str) and _norm(i) for i in items):
                errs.append(f"slide {n}: diagram 「{k}」의 items는 글 조각 2~12개여야 한다")
            else:
                bad = [i for i in items if _norm(i) not in blob]
                if bad:
                    errs.append(f"slide {n}: diagram 조각이 그 장의 글에 없다({' / '.join(bad[:3])}) - 줄여 쓰지 말고 그대로 떼어 와라")
                to = str(x.get("to") or "").strip()
                if relations and k in relation.HUB and not (to.startswith("삽화") or _norm(to) and _norm(to) in blob):
                    errs.append(f"slide {n}: diagram 「{k}」에 to({'모이는' if k == '수렴' else '퍼져 나가는'} 칸)가 없다 - 그 장의 글 조각이나 「삽화: …」")
                long = [i for i in items if size(i) > 40]
                if long:
                    errs.append(f"slide {n}: diagram 조각이 길다({long[0][:24]}…) - 40자 이내로 더 나눠라")
    return errs


def for_slide(run: Path, n: Any) -> list[dict]:
    try:
        wf = json.loads((Path(run) / "wireframe.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ent = next((e for e in wf.get("slides") or [] if isinstance(e, dict) and str(e.get("slide_id")) == str(n)), None)
    return [x for x in plan(ent) if x.get("kind") in KINDS and x["kind"] != "없음" and isinstance(x.get("items"), list)]


def _lines(p: list[dict]) -> list[str]:
    return [f"- **{x['kind']}** ({KINDS[x['kind']].split(' — ')[1]}): " + " | ".join(str(i) for i in x["items"]) + (f" · 가운데 칸 하나: {x['to']}" if x.get("to") else "") for x in p]


def drawn_block(p: list[dict]) -> str:
    if not p:
        return ""
    return "\n".join([
        "## 이 장의 도식 뼈대 (06에서 정함) — 문단을 옮겨 적지 않는다", *_lines(p),
        "- 조각마다 칸이나 마디를 만들고, 관계(화살표·갈림·나란함·묶음)를 **선과 자리로** 그린다. 도식이 이 장의 주인공이다 — 캔버스의 절반 이상을 준다.",
        *relation.drawn_lines([x["kind"] for x in p]),
        "- 도식으로 다 나타난 문장은 문장으로 다시 쓰지 않는다. 도식에 들어가지 않은 사실(숫자·이름·조건)은 짧은 줄로 곁에 둔다 — **빠뜨리지 않는다**.",
        "- 글은 원문에서 떼어 온 조각 그대로 쓴다(이음말만 뺀다). 새 말로 바꾸지 않는다.",
        f"- 한 덩어리 글이 {PARAGRAPH}자를 넘으면 점검에서 되돌아온다.", ""])


def image_block(p: list[dict], sketch: bool) -> str:
    if not p:
        return ""
    return "\n".join([
        "Diagram plan (이 장은 글상자 나열이 아니라 도식이다):", *_lines(p),
        *(["**관계를 나란한 카드로 바꾸지 않는다** — 「배치 가안」의 가운데 칸, 줄어드는 폭, 잇는 선과 되돌아가는 화살표를 그대로 그린다. 상자 모양 설명보다 이것이 먼저다."]
          if any(x["kind"] in relation.KINDS for x in p) else []),
        ("Text to draw = the text in the layout sketch, piece by piece. " if sketch else "Draw the fragments above as the nodes of the diagram. ")
        + "Do not copy the storyline paragraphs back as body text (원고의 문단을 본문 글로 되살리지 않는다). Keep every number and name exactly."])


def html_problems(text: str, p: list[dict], key_message: str = "") -> list[str]:
    if not p:
        return []
    t = re.sub(r"<(style|script)\b.*?</\1>", " ", text, flags=re.S | re.I)
    t = re.sub(r"</?(?:b|strong|em|i|span|a|u|small|sup|sub|tspan)\b[^>]*>", "", t, flags=re.I)
    km = _norm(key_message)
    long = [c.strip() for c in re.split(r"<[^>]+>", t) if size(c) > PARAGRAPH and not (km and _norm(c) == km)]
    return [f"문단이 그대로 있다({size(long[0])}자: {re.sub(chr(10), ' ', long[0])[:24]}…) — 도식 뼈대의 조각으로 나눠 놓는다"] if long else []
