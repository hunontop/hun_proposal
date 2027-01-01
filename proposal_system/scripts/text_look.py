# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

FILE = "text_look.json"
PROMPT = "text_look_prompt.md"
VERDICTS = ("ok", "fix", "ask")
MARK = "[제목과 본문 맞추기]"
FLAG = "확인 필요: 제목과 본문"
KEYS = ("title", "message", "bullets", "fields")
RULE = f"""
{MARK}
- 제목과 요지가 말하는 시기·수·순서·범위·주체는 같은 슬라이드의 본문과 같아야 한다. 표와 일정은 칸을 하나씩 읽어 견준다(제목이 「여름에 시작」이면 표의 첫 칸도 여름이다).
  원고를 저장한 뒤 이것만 따로 한 번 더 점검한다.
"""


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def asked(run: Path) -> bool:
    try:
        return MARK in (Path(run) / "storyline_prompt" / "storyline_prompt.md").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def _id(s: dict) -> str:
    return hashlib.sha1(json.dumps({k: s.get(k) for k in KEYS}, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]


def _flat(v: Any, head: str = "", cols: "list | None" = None) -> list[str]:
    if isinstance(v, dict):
        cols = v.get("time_units") if isinstance(v.get("time_units"), list) else cols
        cells = v.get("cells")
        if isinstance(cells, list) and cells and all(isinstance(c, bool) for c in cells) and cols and len(cols) == len(cells):
            on = [str(c) for c, x in zip(cols, cells) if x]
            return [f"{head}{v.get('label') or ''}: " + (", ".join(on) if on else "표시된 칸 없음")]
        if v and all(not isinstance(x, (dict, list)) for x in v.values()):
            return [head + " · ".join(str(x) for x in v.values() if x not in (None, ""))]
        out = []
        for k, x in v.items():
            out += _flat(x, head if isinstance(x, (dict, list)) else f"{head}{k}: ", cols)
        return out
    if isinstance(v, list):
        if all(not isinstance(x, (dict, list)) for x in v):
            return [head + " | ".join(map(str, v))] if v else []
        return [y for x in v for y in _flat(x, head, cols)]
    return [f"{head}{v}"] if v not in (None, "") else []


def rows(run: Path) -> list[dict]:
    run = Path(run)
    st, doc = _json(run / "storyline.json"), _json(run / FILE)
    got = doc.get("slides") if isinstance(doc, dict) else None
    got = got if isinstance(got, dict) else {}
    out = []
    for s in (st.get("slides") if isinstance(st, dict) else None) or []:
        if not isinstance(s, dict) or str(s.get("template_id") or "").startswith(("cover", "agenda", "closing")) or (isinstance(s.get("fields"), dict) and s["fields"].get("statement")):
            continue
        body = [str(b.get("text") if isinstance(b, dict) else b) for b in s.get("bullets") or []] + _flat(s.get("fields") or {})
        if not body or not str(s.get("title") or "").strip():
            continue
        n, i = str(s.get("n")), _id(s)
        e = got.get(n)
        bad = "" if not isinstance(e, dict) else "글이 바뀌었다" if str(e.get("id")) != i else _bad(e, s)
        out.append({"n": n, "id": i, "title": str(s["title"]), "message": str(s.get("message") or ""), "body": body,
                    "entry": e if isinstance(e, dict) and not bad else None, "bad": bad})
    return out


def _bad(e: dict, s: dict) -> str:
    if e.get("verdict") not in VERDICTS:
        return "verdict는 ok · fix · ask 중 하나"
    if len(str(e.get("body_says") or "").strip()) < 5:
        return "body_says(본문이 실제로 말하는 것)가 비었다"
    if e["verdict"] != "ok" and len(str(e.get("why") or "").strip()) < 5:
        return "why(무엇이 어긋나는지)가 비었다"
    fl = s.get("flag")
    if e["verdict"] == "ask" and not any(FLAG in str(f) for f in (fl if isinstance(fl, list) else [fl]) if f):
        return f"ask인데 그 장의 flag에 「{FLAG} — 까닭」이 없다"
    return ""


def write_prompt(run: Path) -> Path:
    run = Path(run)
    todo = [r for r in rows(run) if r["entry"] is None]
    lines = [
        "# 제목과 본문이 맞는지 보기", "",
        "**쓴 사람이 아닌 눈으로 본다**: 하위 에이전트나 새 세션을 열 수 있으면 이 지시문만 주고 맡긴다. 열 수 없으면 직접 본다.", "",
        "장마다 본문을 먼저 읽고 「본문이 실제로 말하는 것」을 적은 뒤, 제목·요지와 견준다.", "",
        "## 볼 것",
        "- **시기**: 제목의 계절·달·순서가 표와 목록의 첫 칸·끝 칸과 같은가. 준비와 운영이 겹치는데 차례로 한다고 하지 않았나.",
        "- **수**: 「세 가지」 「네 단계」 「8회」가 실제 개수·숫자와 같은가.",
        "- **범위·주체**: 「모두」 「처음부터 끝까지」 「한곳에서」 「직접」이 본문과 같은가.",
        "- **주장**: 본문이 제목의 말을 받치는가. 다른 이야기를 하지 않나.",
        "- 말투나 더 좋은 표현은 보지 않는다.", "",
        "## 판정",
        "- `ok`: 맞는다 · `fix`: 어긋난다 · `ask`: 어느 쪽이 맞는지 자료로 정할 수 없다.", "",
        "## 볼 슬라이드",
    ]
    for r in todo:
        lines += [f"### {r['n']}장 · id `{r['id']}`", f"- 제목: {r['title']}", *([f"- 요지: {r['message']}"] if r["message"] else []), "- 본문:", *[f"  - {b}" for b in r["body"]], ""]
    lines += [f"## 저장 — `{(run / FILE).as_posix()}`", "이미 적힌 다른 장은 그대로 두고 위 장만 더하거나 바꾼다.", "```json",
              json.dumps({"slides": {"7": {"id": "위에 적힌 id", "body_says": "교육은 3월부터 11월까지, 평가는 6월과 11월 두 번", "verdict": "fix",
                                           "why": "제목은 「가을에 한 번 평가」인데 표는 두 번이다"}}}, ensure_ascii=False, indent=1), "```", ""]
    out = run / PROMPT
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def step(run: Path, handoff: str, py: str) -> "dict | None":
    run = Path(run)
    if not asked(run):
        return None
    rs = rows(run)
    todo, fix = [r for r in rs if r["entry"] is None], [r for r in rs if (r["entry"] or {}).get("verdict") == "fix"]
    base = {"kind": "llm", "for_stage": "text_look", "substep": "text_look", "handoff": handoff}
    if todo:
        wrong = [f"{r['n']}장: {r['bad']}" for r in todo if r["bad"]]
        return {**base, "why": f"「에이전트 차례」 슬라이드 {len(todo)}장의 제목이 본문과 맞는지 본다." + (f" 다시 적을 것: {' / '.join(wrong[:4])}." if wrong else ""),
                "command": f"{run / PROMPT} 대로 {run / FILE} 저장 → `{py} go --run {run.name}`"}
    if fix:
        return {**base, "why": "「에이전트 차례」 제목과 본문이 어긋난다 — " + " · ".join(f"{r['n']}장: {' '.join(str(r['entry']['why']).split())[:120]}" for r in fix[:5])
                + f". 자료에 맞는 쪽으로 고친다. 어느 쪽이 맞는지 정할 수 없으면 {FILE}의 verdict를 ask로 바꾸고 그 장의 flag에 「{FLAG} — 까닭」을 적는다.",
                "command": f"{run / 'storyline.json'} 고침 → `{py} go --run {run.name}`"}
    return None
