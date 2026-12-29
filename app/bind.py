# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Callable


EXAMPLE_REVIEW_TAG = "[예시 데이터] 실데이터로 교체 필요"


def _title(s): return s.get("title", "")
def _msg(s): return s.get("key_message", "")
def _body(s): return list(s.get("body") or [])


BINDERS: dict[str, Callable[[dict], dict]] = {

    "cover_cinematic": lambda s: {"project_title": _title(s), "concept_message": _msg(s)},
    "problem_questions": lambda s: {"core_question": _msg(s), "sub_questions": _body(s)},
    "executive_summary": lambda s: {"main_claim": _msg(s), "supporting_points": _body(s)},
    "strategy_pillars": lambda s: {"pillars": _body(s)},
    "closing_matrix": lambda s: {"commitments": _body(s)},

    "data_interpretation": lambda s: {"metric": _msg(s), "interpretation": _body(s)},
    "comparison_table": lambda s: {"options": _body(s), "recommendation": _msg(s)},
    "org_roles": lambda s: {"roles": _body(s)},
    "process_steps": lambda s: {"steps": _body(s)},
    "roadmap_gantt": lambda s: {"workstreams": _body(s)},
    "risk_dashboard": lambda s: {"risks": _body(s)},
    "portfolio_cases": lambda s: {"cases": _body(s)},


    "cover": lambda s: {"project_title": _title(s), "concept_message": _msg(s)},
    "problem_intro": lambda s: {"core_question": _msg(s), "sub_questions": _body(s)},
    "summary": lambda s: {"main_claim": _msg(s), "supporting_points": _body(s)},
    "closing": lambda s: {"commitments": _body(s)},
    "data": lambda s: {"metric": _msg(s), "interpretation": _body(s)},
    "comparison": lambda s: {"options": _body(s), "recommendation": _msg(s)},
    "process": lambda s: {"steps": _body(s)},
}


def bind_slide(slide: dict, required_fields: list[str]) -> list[str]:
    fields = slide.setdefault("fields", {})
    tid = slide.get("template_id")
    role = slide.get("role")
    binder = BINDERS.get(tid or "") or BINDERS.get(role or "")
    if binder:
        for k, v in binder(slide).items():
            if v and not fields.get(k):
                fields[k] = v

    missing = [rf for rf in (required_fields or []) if not fields.get(rf)]
    return missing


AUTO_TEMPLATE_META_KEY = "template_auto"


def _missing_flag(field: str) -> str:
    return f"[필수입력 미확보] {field} — 구조 데이터 필요(지어내지 않음)"


def _fallback_warning(sid, template_id: str, missing: list[str]) -> str:
    return (
        f"slide {sid}: 자동배정 '{template_id}' → generic 폴백 "
        f"(필수필드 {', '.join(missing)} 전부 미확보 — 근거 없는 템플릿을 강제하지 않는다)"
    )


def _strip_field_flags(slide: dict, template_id: str, fields: list[str]) -> None:
    tags = slide.get("review_needed") or []
    if not tags:
        return
    doomed = {_missing_flag(f) for f in fields}
    enrich_marks = {f"required field '{f}' unresolved for template '{template_id}'." for f in fields}
    slide["review_needed"] = [
        t for t in tags
        if t not in doomed and not any(t.endswith(mark) for mark in enrich_marks)
    ]


def apply_template_fallback(deck: dict, templates_by_id: dict[str, dict]) -> list[dict]:
    auto = set((deck.get("meta") or {}).get(AUTO_TEMPLATE_META_KEY) or [])
    if not auto:
        return []
    out: list[dict] = []
    for s in deck.get("slides", []):
        tid = s.get("template_id")
        if not tid or s.get("slide_id") not in auto:
            continue
        req = list((templates_by_id.get(tid) or {}).get("required_fields") or [])
        if not req:
            continue
        fields = s.get("fields") or {}
        missing = [rf for rf in req if not fields.get(rf)]
        if len(missing) != len(req):

            _strip_field_flags(s, tid, missing)
            continue
        s["template_id"] = None
        _strip_field_flags(s, tid, req)
        bind_slide(s, [])
        out.append({
            "slide_id": s.get("slide_id"),
            "from": tid,
            "missing": missing,
            "warning": _fallback_warning(s.get("slide_id"), tid, missing),
        })
    return out


def tag_example_slides(deck: dict) -> int:
    added = 0
    for s in deck.get("slides", []):
        if not isinstance(s, dict) or not s.get("example"):
            continue
        tags = s.setdefault("review_needed", [])
        if EXAMPLE_REVIEW_TAG not in tags:
            tags.append(EXAMPLE_REVIEW_TAG)
            added += 1
    return added


def bind_deck(deck: dict, templates_by_id: dict[str, dict], *, allow_fallback: bool = True) -> dict:
    report: dict = {"bound": 0, "flagged": {}, "template_fallback": []}
    pending: list[tuple[dict, list[str]]] = []
    for s in deck.get("slides", []):
        tdef = templates_by_id.get(s.get("template_id") or "", {})
        req = tdef.get("required_fields", [])
        pending.append((s, bind_slide(s, req)))

    if allow_fallback:
        report["template_fallback"] = apply_template_fallback(deck, templates_by_id)
        fell_back = {f["slide_id"] for f in report["template_fallback"]}
        auto = set((deck.get("meta") or {}).get(AUTO_TEMPLATE_META_KEY) or [])
        pending = [(s, [] if s.get("slide_id") in fell_back | auto else m) for s, m in pending]

    for s, missing in pending:
        if s.get("fields"):
            report["bound"] += 1
        if missing:
            s.setdefault("review_needed", [])
            for m in missing:
                flag = _missing_flag(m)
                if flag not in s["review_needed"]:
                    s["review_needed"].append(flag)
            report["flagged"][s["slide_id"]] = missing

    report["example_tagged"] = tag_example_slides(deck)
    return report
