# -*- coding: utf-8 -*-
from __future__ import annotations

from pathlib import Path

MARK = "- `scene`: "
REPEAT_MARK = "  - `repeat`: "
SCHEMA = """  "scene": {"place": "사업이 벌어지는 곳(시·군·구와 거리·시설 이름)", "subject": "이 사업이 다루는 것(짧게)",
            "repeat": [ {"names": ["여러 장에 나올 건물·장소 이름", "원고에서 줄여 부를 이름"], "look": "층수·지붕·벽 재료·둘레가 정해지는 한 줄", "from": "생김새를 확인한 자료(없으면 빈 글)"} ]},"""
REPEAT_MAX = 4
RULE = (MARK + "이미지의 배경을 틀리지 않게 그리려고 적는다. 공고에 적힌 사업 지역과 다루는 대상을 옮긴다. 지역이 정해지지 않은 사업이면 `place`를 빈 글로, "
        "그림에 나올 장소도 대상도 없으면 `null`.\n"
        + REPEAT_MARK + "여러 슬라이드에 되풀이해 나올 건물·장소만(많아야 4개, 없으면 `[]`). 장마다 따로 그리므로 생김새를 하나로 정해 둔다. "
        "자료에 사진이나 설명이 있으면 그대로 옮기고 `from`에 적는다. 없으면 특징 없는 평범한 모습 하나로 정하고 `from`은 빈 글로 둔다(사람에게 실제와 견주라고 알린다). "
        "색 이름은 적지 않는다.")

GENERIC = ("- Background places: 어느 도시인지 알아볼 수 있는 탑·궁궐·성문·다리·스카이라인은 그리지 않는다. 위 원고가 그 이름을 직접 말할 때만 그린다. "
           "거리와 건물은 특정하지 않는 평범한 모습으로 둔다.\n"
           "- Objects: 음식·물건·도구는 원고가 말하는 종류로 그린다. 원고에 없는 종류로 바꾸지 않는다.")


def problems(doc: dict, asked: bool = False, asked_repeat: bool = False) -> list[str]:
    if "scene" not in doc:
        return ["scene이 없다 — 사업 지역과 다루는 것을 적거나, 없으면 null"] if asked else []
    s = doc["scene"]
    if s is not None and not (isinstance(s, dict) and all(isinstance(s.get(k, ""), str) for k in ("place", "subject"))):
        return ["scene은 {place, subject} 글이거나 null이어야 한다"]
    rep = (s or {}).get("repeat")
    if s is not None and rep is None:
        return ["scene.repeat이 없다 — 여러 장에 되풀이해 나올 건물·장소를 적거나, 없으면 []"] if asked and asked_repeat else []
    if rep is not None and (not isinstance(rep, list) or len(rep) > REPEAT_MAX or any(
            not isinstance(x, dict) or not _names(x) or len(str(x.get("look") or "").strip()) < 8 for x in rep)):
        return [f"scene.repeat은 {{names, look, from}} 목록(많아야 {REPEAT_MAX}개)이고 look에 생김새가 있어야 한다"]
    return []


def _names(x: dict) -> list[str]:
    return [n for n in (" ".join(str(v or "").split()) for v in (x.get("names") if isinstance(x.get("names"), list) else [])) if len(n) >= 2]


def load(run: "Path | None") -> dict:
    if run is None:
        return {"place": "", "subject": ""}
    import our_info
    doc = our_info.load_questions(Path(run))
    s = doc.get("scene") if isinstance(doc, dict) else None
    s = s if isinstance(s, dict) else {}
    return {k: " ".join(str(s.get(k) or "").split())[:80] for k in ("place", "subject")}


def repeats(run: "Path | None") -> list[dict]:
    if run is None:
        return []
    import our_info
    doc = our_info.load_questions(Path(run))
    s = doc.get("scene") if isinstance(doc, dict) else None
    rep = s.get("repeat") if isinstance(s, dict) else None
    return [{"names": _names(x), "look": " ".join(str(x["look"]).split())[:160], "source": " ".join(str(x.get("from") or "").split())}
            for x in (rep if isinstance(rep, list) else [])[:REPEAT_MAX] if isinstance(x, dict) and _names(x) and str(x.get("look") or "").strip()]


def guesses(run: Path) -> list[str]:
    return [f"「{x['names'][0]}」의 생김새는 자료에 없어 AI가 정했습니다 — 실제 모습과 견줘 주세요: {x['look']}" for x in repeats(run) if not x["source"]]


def repeat_lines(run: "Path | None", text: str = "") -> list[str]:
    flat = "".join(text.split())
    return [f"- Same place on every slide: 「{x['names'][0]}」은 그림에 나오면 언제나 이 모습이다 — {x['look']}. 이 설명을 글자로 쓰지 않는다."
            for x in repeats(run) if any("".join(n.split()) in flat for n in x["names"])]


def prompt_lines(run: "Path | None", text: str = "") -> str:
    s, out = load(run), []
    if s["place"] or s["subject"]:
        out.append("- Setting: " + " · ".join(x for x in (f"무대는 {s['place']}" if s["place"] else "", f"다루는 것은 {s['subject']}" if s["subject"] else "") if x)
                   + ". 그림을 고르는 데만 쓰고, 이 줄의 말을 그림에 글자로 쓰지 않는다.")
    return "\n".join([*out, *repeat_lines(run, text), GENERIC])


def look_line(run: Path) -> str:
    s = load(run)
    return " · ".join(x for x in (f"사업 지역은 **{s['place']}**" if s["place"] else "", f"다루는 것은 **{s['subject']}**" if s["subject"] else "") if x)
