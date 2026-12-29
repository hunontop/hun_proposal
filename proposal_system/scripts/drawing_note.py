# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

LIMIT = 900
HEADER = "## 그리기 설명"
_END = "(그리기 설명 끝)"
_LEAD = ("이 슬라이드를 어떻게 그릴지 정한 설명이다. 이 글의 문장을 이미지에 글자로 쓰지 않는다. 들어갈 글·핵심 문장·배치·바탕·색·크기·"
         "레퍼런스 규칙과 다르면 그 규칙을 따른다.")
_USED = re.compile(r"^\s*[-*]?\s*참고한 카드\s*[:：]\s*(.*)$")
_ANCHOR = "불일치 = collect 불합격)\n"


def note_name(n: Any) -> str:
    return (f"{int(n):02d}" if str(n).isdigit() else f"{n}") + ".note.md"


def path(run: Path, n: Any) -> Path:
    return Path(run) / "drawn" / note_name(n)


def newest(src: Path, run: Path, n: Any) -> float:
    p = path(run, n)
    return max(src.stat().st_mtime, p.stat().st_mtime if p.is_file() else 0.0)


def parse(raw: str) -> dict:
    keep, cards = [], []
    for line in str(raw or "").replace("\r\n", "\n").split("\n"):
        m = _USED.match(line)
        if m:
            cards += [c.strip(" `[]") for c in re.split(r"[,、]", m[1]) if c.strip(" `[]") and c.strip(" `[].") != "없음"]
        elif not line.strip().startswith("```"):
            keep.append(re.sub(r"^\s*#+\s*", "", line))
    return {"text": re.sub(r"\n{3,}", "\n\n", "\n".join(keep)).strip(), "cards": cards}


def problems(text: str, slugs: "list[str] | None" = None) -> list[str]:
    out = []
    if len(text) > LIMIT:
        out.append(f"「그리기 설명」이 {len(text)}자다 — {LIMIT}자 안으로 줄인다")
    if re.search(r"#[0-9A-Fa-f]{6}\b", text):
        out.append("「그리기 설명」에 색 코드가 있다 — 색은 키 컬러 규칙이 정한다")
    named = [s for s in slugs or [] if s and "-" in s and s in text]
    if named:
        out.append(f"「그리기 설명」 본문에 카드 이름이 있다({', '.join(named)}) — 뜻을 풀어 쓰고, 이름은 「참고한 카드:」 줄에만 적는다")
    return out


def load(run: "Path | None", n: Any, wf_slide: "dict | None", via: "str | None") -> "dict | None":
    if via == "drawn":
        p = path(run, n) if run is not None else None
        raw, src = (p.read_text(encoding="utf-8-sig"), f"drawn/{note_name(n)}") if p and p.is_file() else ("", "")
    else:
        raw, src = (wf_slide or {}).get("drawing_note") or "", "wireframe.json"
    d = parse(raw if isinstance(raw, str) else "")
    if not d["text"]:
        return None
    return {**d, "source": src, "problems": problems(d["text"], (wf_slide or {}).get("knowledge_cards"))}


def meta(d: "dict | None") -> "dict | None":
    if not d:
        return None
    return {"source": d["source"], "cards": d["cards"], "used": not d["problems"], **({"problems": d["problems"]} if d["problems"] else {})}


def put(body: str, d: "dict | None") -> str:
    body = re.sub(r"\n" + re.escape(HEADER) + r"\n.*?\n" + re.escape(_END) + r"\n", "", body, count=1, flags=re.S)
    if not d or d["problems"]:
        return body
    block = f"\n{HEADER}\n{_LEAD}\n\n{d['text']}\n{_END}\n"
    i = body.find(_ANCHOR)
    if i < 0:
        return body + block
    i += len(_ANCHOR)
    return body[:i] + block + body[i:]


def ask(n: Any, early: str = "") -> str:
    return "\n".join([
        "## 「그리기 설명」도 쓴다",
        f"가안을 다 짠 뒤 `drawn/{note_name(n)}`에 **이 슬라이드를 어떻게 그릴지** 3~6문장으로 쓴다. 이미지 모델이 이 글을 그대로 읽는다.",
        "- 쓸 것: 가장 먼저 눈에 들어와야 할 것, 칸마다 어울리는 삽화·아이콘, 칸 사이의 관계를 보이는 방법, 강조와 여백.",
        "- 방금 짠 가안과 맞게 쓴다. 칸을 더하거나 옮기라는 말은 쓰지 않는다.",
        "- 슬라이드 바탕은 덱 전체가 같다 — 바탕색이나 배경 풍경을 바꾸는 말은 쓰지 않는다. 삽화는 칸 안에 둔다.",
        "- 슬라이드에 들어갈 글·핵심 문장·색·크기·레퍼런스는 이미지 지시문에 따로 실린다 — 되풀이하거나 바꾸지 않는다.",
        "- 지식 카드에서 도움이 된 것은 이 슬라이드에 맞게 풀어 쓴다. 마지막 줄에 `참고한 카드: 이름, 이름`(없으면 `참고한 카드: 없음`)을 적는다 — 이 줄은 기록에만 남는다.",
        *([f"- 배치를 정할 때 적어 둔 생각: {early}"] if early else []),
    ])


def _confirmed(run: Path) -> bool:
    import pipeline_state
    try:
        cp = (pipeline_state.load(run).get("checkpoints") or {}).get("imagedeck_prompt_ack") or {}
        at = cp.get("cleared_at")
        return bool(at) and not pipeline_state.is_stale(run, "imagedeck_prompt_ack", at)
    except Exception:
        return False


def apply(run: Path) -> list[str]:
    run = Path(run)
    mp = run / "imagedeck_manifest.json"
    if not mp.is_file():
        return []
    man = json.loads(mp.read_text(encoding="utf-8"))
    try:
        wf = {str(s.get("slide_id")): s for s in json.loads((run / "wireframe.json").read_text(encoding="utf-8")).get("slides") or []}
    except (OSError, ValueError, AttributeError):
        wf = {}
    locked, notes, dirty = _confirmed(run), [], False
    for e in man.get("slides") or []:
        ul = e.get("underlay") if isinstance(e.get("underlay"), dict) else None
        f = run / str(e.get("prompt_file") or "")
        if not ul or ul.get("via") != "drawn" or not e.get("prompt_file") or not f.is_file():
            continue
        n = str(e.get("n"))
        if not (run / (ul.get("src") or "")).is_file():
            continue
        d = load(run, n, wf.get(n), "drawn")
        old = f.read_text(encoding="utf-8")
        new = put(old, d)
        if new != old and locked:
            notes.append(f"{n}장: 이미지 프롬프트를 확인한 뒤 「그리기 설명」이 바뀌었다 — 프롬프트를 다시 묶고 확인해야 반영된다")
            continue
        if d is None:
            notes.append(f"{n}장: 「그리기 설명」(drawn/{note_name(n)})이 없다 — 설명 없이 그린다")
        if new != old:
            f.write_text(new, encoding="utf-8")
        if e.get("drawing_note") != meta(d):
            if locked:
                continue
            e["drawing_note"], dirty = meta(d), True
    if dirty:
        mp.write_text(json.dumps(man, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return list(dict.fromkeys(notes))
