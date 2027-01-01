# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

PICK_FILE = "eligibility_pick.json"
CHOICES = {"yes": "갖췄습니다", "no": "없습니다", "ask": "모르겠습니다"}
MARK = "- `eligibility`: "

SCHEMA = """  "eligibility": [ {"id": "e1", "need": "입찰·신청에 꼭 있어야 하는 자격(한 줄)", "quote": "공고에서 그 자격을 적은 구절 그대로",
                     "met": "yes|no|ask", "basis": "yes·no일 때 자료의 어느 대목으로 알았는지"} ],"""
RULE = (MARK + "공고가 정한 **참가 자격**을 하나씩 옮긴다 — 없으면 낼 수 없거나 무효가 되는 것(면허·등록 업종, 지역, 기업 규모, 필수 실적, 제재 여부, 공동수급 조건). "
        "점수를 더 받는 조건은 적지 않는다. 자료에 분명히 적혀 있으면 `yes`·`no`와 `basis`, 아니면 `ask`. "
        "비슷한 것으로 미루어 `yes`라고 하지 않는다. `ask`는 화면이 사람에게 따로 물으니 `questions`에 같은 것을 또 넣지 않는다. 자격 제한이 없으면 `[]`.")


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def problems(doc: dict, asked: bool = False) -> list[str]:
    if "eligibility" not in doc:
        return ["eligibility가 없다 — 공고의 참가 자격을 적거나, 자격 제한이 없으면 []"] if asked else []
    el = doc["eligibility"]
    if not isinstance(el, list):
        return ["eligibility는 목록이어야 한다(없으면 [])"]
    errs, seen = [], set()
    for i, e in enumerate(el, 1):
        if not isinstance(e, dict) or not str(e.get("need") or "").strip():
            errs.append(f"eligibility {i}번째에 need가 없다")
            continue
        eid = str(e.get("id") or "").strip()
        if not eid or eid in seen:
            errs.append(f"eligibility {i}번째의 id가 비었거나 겹친다")
        seen.add(eid)
        if e.get("met") not in CHOICES:
            errs.append(f"eligibility {eid or i}: met는 yes|no|ask")
        elif e["met"] != "ask" and not str(e.get("basis") or "").strip():
            errs.append(f"eligibility {eid or i}: {e['met']}의 basis(자료의 어느 대목)가 없다 — 모르면 ask")
    return errs


def clean_answers(doc: dict, got: Any) -> dict[str, str]:
    ids = {str(e.get("id")) for e in doc.get("eligibility") or [] if isinstance(e, dict)}
    return {str(k): str(v) for k, v in (got if isinstance(got, dict) else {}).items() if str(k) in ids and v in CHOICES}


def rows(run: "Path | None") -> list[dict]:
    if run is None:
        return []
    import our_info
    run = Path(run)
    doc = our_info.load_questions(run)
    if not isinstance(doc, dict) or doc.get("_invalid") or problems(doc):
        return []
    a = _json(our_info.root(run) / our_info.ANSWERS)
    mine = clean_answers(doc, a.get("eligibility") if isinstance(a, dict) else None)
    out = []
    for e in doc.get("eligibility") or []:
        i, one = str(e["id"]), lambda k: " ".join(str(e.get(k) or "").split())
        out.append({"id": i, "need": one("need"), "quote": one("quote"), "basis": one("basis"), "ai": e["met"],
                    "met": mine.get(i, e["met"]), "by": "person" if i in mine else "agent"})
    return out


def unmet(run: "Path | None") -> list[dict]:
    return [r for r in rows(run) if r["met"] == "no"]


def unknown(run: "Path | None") -> list[dict]:
    return [r for r in rows(run) if r["met"] == "ask"]


def practicing(run: Path) -> bool:
    d = _json(Path(run) / PICK_FILE)
    return isinstance(d, dict) and {r["need"] for r in unmet(run)} <= set(map(str, d.get("unmet") or []))


def save_pick(run: Path, by: str = "dashboard") -> dict:
    need = [r["need"] for r in unmet(run)]
    if not need:
        raise ValueError("갖추지 못한 참가 자격이 없습니다")
    doc = {"_note": "사람 전속 기록 — 참가 자격이 없는 것을 보고 연습으로 계속하기로 했다. 에이전트가 대신 만들지 않는다.",
           "kind": "practice", "unmet": need, "by": by, "at": dt.datetime.now().isoformat(timespec="seconds")}
    (Path(run) / PICK_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def step(run: Path, rid: str) -> "dict | None":
    bad = unmet(run)
    if not bad or practicing(run):
        return None
    return {"kind": "llm", "awaiting_human": "eligibility", "for_stage": "our_questions_bundle", "handoff": "direct",
            "why": "「사람 차례」 참가 자격이 없어 이 공고에는 낼 수 없다 — " + " · ".join(r["need"] for r in bad)
                   + ". 사람이 run 화면에서 연습으로 계속할지 정한다(잘못 골랐으면 답을 고친다). 에이전트는 이 사실을 알리고 기다린다.",
            "command": f"run 화면 /run/{rid} 에서 정하기 (실행 명령 아님)"}


def warnings(run: Path) -> list[str]:
    return ([f"참가 자격이 없어 이 공고에는 낼 수 없습니다(연습용 덱): {r['need']}" for r in unmet(run)]
            + [f"참가 자격을 확인하지 못했습니다 — 없으면 낼 수 없습니다: {r['need']}" for r in unknown(run)])


def view(run: Path) -> dict:
    return {"rows": rows(run), "choices": CHOICES, "unmet": [r["need"] for r in unmet(run)], "unknown": [r["need"] for r in unknown(run)],
            "practice": bool(unmet(run)) and practicing(run)}


def prompt_lines(run: Path) -> list[str]:
    rs = rows(run)
    if not rs:
        return []
    word = {"yes": "갖춤", "no": "**없음**", "ask": "**확인하지 못함**"}
    out = ["## 참가 자격", *[f"- {r['need']}: {word[r['met']]}" for r in rs]]
    if any(r["met"] != "yes" for r in rs):
        out.append("- 없거나 확인하지 못한 자격을 갖춘 것처럼 쓰지 않는다. 자격은 화면이 따로 알리므로 슬라이드의 flag에 또 적지 않는다.")
    return out
