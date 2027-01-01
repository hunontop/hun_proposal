# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

PICK_FILE = "structure_kind.json"
SCENARIO = "talk"
KINDS = {"talk": "발표 시간과 배점에 맞춘 구성", "form": "공고 목차대로", "standard": "표준 제안서 구성"}
DEFAULT_MINUTES = 15
FRAME = 3
BODY_MIN, BODY_MAX = 5, 30
MARK = "- `talk`: "

SCHEMA = """  "talk": {"minutes": 15, "from": "발표 시간이 적힌 구절(없으면 빈 글)",
           "parts": [ {"title": "발표 순서의 묶음 이름(짧게)", "criteria": ["답하는 평가 항목 이름"], "topics": ["이 묶음에서 한 장씩 다룰 내용, 중요한 것부터"],
                       "form": ["내용을 가져올 작성 목차의 절 이름"], "strategy": true} ]},"""

RULE = (MARK + "**만들 것이 발표자료(평가위원 앞에서 말하며 넘기는 덱)일 때만** 적는다. 제안서·신청서처럼 읽는 문서면 `null`. "
        "공고의 작성 목차는 제안서용이라 발표에 그대로 쓰지 않는다 — 듣는 사람이 따라올 순서로 묶음 3~6개를 짠다.\n"
        "  - `minutes`: 질의응답을 뺀 발표 시간(분). 공고에 없으면 `null`(엔진이 15분으로 보고 화면에 그렇게 적는다).\n"
        "  - `criteria`에 적은 평가 항목 이름을 묶음의 `criteria`에 그대로 쓴다. 발표로 점수를 매기는 항목은 모두 어느 묶음에 들어가야 한다.\n"
        "  - 장 수는 적지 않는다 — 엔진이 배점대로 나누고 `topics`를 앞에서부터 쓴다. 배점이 큰 묶음일수록 topics를 넉넉히(많으면 8개) 적는다. 한 장을 채울 수 없는 것을 억지로 늘리지 않는다.\n"
        "  - 회사 소개·인력·실적처럼 서류로 점수를 매기는 내용은 한 묶음으로 모은다. 핵심 전략을 펼칠 묶음 하나에 `\"strategy\": true`.")


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _points(v: Any) -> float:
    try:
        return max(0.0, float(v))
    except (TypeError, ValueError):
        return 0.0


def problems(doc: dict, asked: bool = False) -> list[str]:
    if "talk" not in doc:
        return ["talk가 없다 — 발표자료면 발표 구성을, 아니면 null을 적는다"] if asked else []
    t = doc["talk"]
    if t is None:
        return []
    if not isinstance(t, dict):
        return ["talk는 객체이거나 null이어야 한다"]
    errs = []
    m = t.get("minutes")
    if m is not None and (isinstance(m, bool) or not isinstance(m, (int, float)) or not 3 <= m <= 180):
        errs.append("talk.minutes는 발표 시간(분, 3~180)이거나 null")
    parts = t.get("parts")
    if not isinstance(parts, list) or not 2 <= len(parts) <= 8:
        return errs + ["talk.parts는 묶음 2~8개"]
    names = {str(c.get("name")).strip(): c for c in doc.get("criteria") or [] if isinstance(c, dict)}
    used = set()
    for i, p in enumerate(parts, 1):
        if not isinstance(p, dict) or not str(p.get("title") or "").strip():
            errs.append(f"talk의 {i}번째 묶음에 title이 없다")
            continue
        if not _topics(p):
            errs.append(f"talk 「{p['title']}」에 topics가 없다")
        for c in p.get("criteria") or []:
            if str(c).strip() not in names:
                errs.append(f"talk 「{p['title']}」의 평가 항목 「{c}」이 criteria에 없다")
            used.add(str(c).strip())
    lost = [n for n, c in names.items() if n not in used and not c.get("paper")]
    if lost:
        errs.append("발표 구성에 들어가지 않은 평가 항목: " + ", ".join(lost) + " (서류로만 매기는 항목이면 그 항목에 \"paper\": true)")
    return errs


def _topics(p: dict) -> list[str]:
    return [str(x).strip() for x in p.get("topics") or [] if str(x or "").strip()] if isinstance(p.get("topics"), list) else []


def load(run: Path) -> "dict | None":
    import our_info
    doc = our_info.load_questions(Path(run))
    if not isinstance(doc, dict) or doc.get("_invalid") or not isinstance(doc.get("talk"), dict) or our_info.validate(doc):
        return None
    t = doc["talk"]
    return {"minutes": t.get("minutes") or DEFAULT_MINUTES, "guessed": not t.get("minutes"), "from": str(t.get("from") or ""),
            "parts": allot(t["parts"], doc.get("criteria") or [], t.get("minutes") or DEFAULT_MINUTES)}


def allot(parts: list[dict], criteria: list[dict], minutes: float) -> list[dict]:
    pts = {str(c.get("name")).strip(): (0.0 if c.get("paper") else _points(c.get("points"))) for c in criteria if isinstance(c, dict)}
    rows = []
    for p in parts:
        names = [str(c).strip() for c in p.get("criteria") or []]
        rows.append({"title": str(p["title"]).strip(), "topics": _topics(p), "criteria": names, "points": sum(pts.get(c, 0.0) for c in names),
                     "form": [str(x) for x in p.get("form") or []] if isinstance(p.get("form"), list) else [], "strategy": p.get("strategy") is True, "slides": 1})
    body = min(BODY_MAX, max(BODY_MIN, len(rows), round(minutes) - FRAME))
    flat = not any(r["points"] for r in rows)
    while sum(r["slides"] for r in rows) < body:
        room = [r for r in rows if (r["points"] or flat) and r["slides"] < len(r["topics"])]
        if not room:
            break
        max(room, key=lambda r: (r["points"] or 1.0) / (2 * r["slides"] + 1))["slides"] += 1
    return rows


def form_available(run: Path) -> bool:
    import our_info
    return our_info.form_outline(Path(run)) is not None


def other(run: Path) -> str:
    return "form" if form_available(run) else "standard"


def kind(run: Path) -> "str | None":
    if load(run) is None:
        return None
    k = (_json(Path(run) / PICK_FILE) or {}).get("kind")
    return k if k in ("talk", other(run)) else "talk"


def save_pick(run: Path, k: str, by: str = "dashboard") -> dict:
    if load(run) is None or k not in ("talk", other(run)):
        raise ValueError("고를 수 있는 구성이 아닙니다")
    doc = {"_note": "사람 전속 기록 — 04에서 고른 구성. 에이전트가 대신 채우지 않는다.", "kind": k, "by": by,
           "at": dt.datetime.now().isoformat(timespec="seconds")}
    (Path(run) / PICK_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def build(run: Path, k: "str | None" = None, project: "str | None" = None) -> dict:
    import message_map, our_info, skeleton
    run, mm = Path(run), message_map.load(Path(run))
    k = k or kind(run)
    if k == "form":
        return skeleton.build_notice_form_skeleton(our_info.form_outline(run), mm, project=project)
    if k == "standard":
        return skeleton.build_skeleton(skeleton.load_scenario(None), project=project, message_map_doc=mm)
    t = load(run)
    frames = {e.get("frame"): e for e in skeleton.DEFAULT_LEVEL1 if e.get("frame")}
    axes = message_map.axes(mm) if mm else []
    level1 = [dict(frames["cover"]), dict(frames["agenda"])]
    for p in t["parts"]:
        for i, topic in enumerate(p["topics"][:p["slides"]]):
            note = (f"발표 {t['minutes']:g}분 구성 — 「{p['title']}」 {i + 1}/{p['slides']}"
                    + (f" · 평가 항목: {', '.join(p['criteria'])}" if p["criteria"] else "")
                    + (f" · 내용을 가져올 절: {', '.join(p['form'])}" if p["form"] else "") + ". 제목은 이 장의 주장이나 답으로 쓴다(목차 이름을 쓰지 않는다).")
            if i == 0 and len(p["topics"]) > p["slides"]:
                note += f" 장 수에 못 들어간 내용: {' / '.join(p['topics'][p['slides']:])} — 꼭 필요하면 이 묶음 안에서 한 줄로 다룬다."
            if p["strategy"] and i == 0 and axes:
                note += " 전략 축을 이 묶음의 장들에 나눠 담고 맡은 장에 supports_axis를 적는다: " + " / ".join(f"{a.get('id')}={a.get('message')}" for a in axes)
            level1.append({"section": p["title"], "title": f"[예시] {topic}", "length_band": skeleton.THIN_BAND, "note": note})
    level1.append(dict(frames["closing"]))
    doc = skeleton._build_axis_skeleton({**skeleton.load_scenario(None), "id": SCENARIO, "label": "발표 구성", "level1": level1},
                                        mm or {"strategy_axes": []}, project=project)
    ag = next((s for s in doc["slides"] if s.get("template_id") == "agenda"), None)
    if ag is not None:
        ag["fields"] = {"items": [p["title"] for p in t["parts"]]}
    doc["meta"].update({"from_talk": True, "minutes": t["minutes"]})
    return doc


def view(run: Path) -> "dict | None":
    run, t = Path(run), load(run)
    if t is None:
        return None
    m = f"{t['minutes']:g}분"
    o = other(run)
    return {"current": kind(run), "minutes": t["minutes"], "guessed": t["guessed"], "from": t["from"],
            "parts": [{k: p[k] for k in ("title", "slides", "points", "criteria")} for p in t["parts"]],
            "options": [{"key": "talk", "label": KINDS["talk"], "slides": FRAME + sum(p["slides"] for p in t["parts"]), "recommended": True,
                         "why": f"발표 {m}에 1분에 한 장, 배점이 큰 항목에 더 많이" + (" (공고에 발표 시간이 없어 15분으로 봤습니다)" if t["guessed"] else "")},
                        {"key": o, "label": KINDS[o], "slides": len(build(run, o)["slides"]), "recommended": False,
                         "why": "공고가 정한 절마다 한 장 — 목차를 그대로 따라야 할 때" if o == "form" else "나라장터 제안서의 표준 순서"}]}


def prompt_lines(run: Path) -> list[str]:
    if kind(run) != "talk":
        return []
    t = load(run)
    return [f"## 발표 구성 — 발표 {t['minutes']:g}분, 평가위원 앞에서 말하며 넘기는 덱",
            *[f"- {p['title']} {p['slides']}장" + (f" · {', '.join(p['criteria'])} {p['points']:g}점" if p["points"] else "") + f": {' / '.join(p['topics'][:p['slides']])}"
              for p in t["parts"]],
            "- 공고의 작성 목차는 제안서용이다. 이 덱의 순서와 제목은 위 발표 구성을 따른다."]
