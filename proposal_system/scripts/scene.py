# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path

MARK = "- `scene`: "
SCHEMA = """  "scene": {"place": "사업이 벌어지는 곳(시·군·구와 거리·시설 이름)", "subject": "이 사업이 다루는 것(짧게)"},"""
RULE = (MARK + "이미지의 배경을 틀리지 않게 그리려고 적는다. 공고에 적힌 사업 지역과 다루는 대상을 옮긴다. 지역이 정해지지 않은 사업이면 `place`를 빈 글로, "
        "그림에 나올 장소도 대상도 없으면 `null`.")

GENERIC = ("- Background places: 어느 도시인지 알아볼 수 있는 탑·궁궐·성문·다리·스카이라인은 그리지 않는다. 위 원고가 그 이름을 직접 말할 때만 그린다. "
           "거리와 건물은 특정하지 않는 평범한 모습으로 둔다.\n"
           "- Objects: 음식·물건·도구는 원고가 말하는 종류로 그린다. 원고에 없는 종류로 바꾸지 않는다.")


def problems(doc: dict, asked: bool = False) -> list[str]:
    if "scene" not in doc:
        return ["scene이 없다 — 사업 지역과 다루는 것을 적거나, 없으면 null"] if asked else []
    s = doc["scene"]
    if s is not None and not (isinstance(s, dict) and all(isinstance(s.get(k, ""), str) for k in ("place", "subject"))):
        return ["scene은 {place, subject} 글이거나 null이어야 한다"]
    return []


def load(run: "Path | None") -> dict:
    if run is None:
        return {"place": "", "subject": ""}
    import our_info
    doc = our_info.load_questions(Path(run))
    s = doc.get("scene") if isinstance(doc, dict) else None
    s = s if isinstance(s, dict) else {}
    return {k: " ".join(str(s.get(k) or "").split())[:80] for k in ("place", "subject")}


def prompt_lines(run: "Path | None") -> str:
    s, out = load(run), []
    if s["place"] or s["subject"]:
        out.append("- Setting: " + " · ".join(x for x in (f"무대는 {s['place']}" if s["place"] else "", f"다루는 것은 {s['subject']}" if s["subject"] else "") if x)
                   + ". 그림을 고르는 데만 쓰고, 이 줄의 말을 그림에 글자로 쓰지 않는다.")
    return "\n".join([*out, GENERIC])


def look_line(run: Path) -> str:
    s = load(run)
    return " · ".join(x for x in (f"사업 지역은 **{s['place']}**" if s["place"] else "", f"다루는 것은 **{s['subject']}**" if s["subject"] else "") if x)
