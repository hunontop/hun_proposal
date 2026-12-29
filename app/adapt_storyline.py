# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


APP = Path(__file__).resolve().parent


class StorylineAdapterError(ValueError):
    pass


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (str, int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def _slide_id(value: Any, index: int) -> int:
    if isinstance(value, bool):
        raise StorylineAdapterError(f"slide {index}: n must be an integer, got boolean")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        return int(value.strip())
    raise StorylineAdapterError(f"slide {index}: stable integer n is required")


def _body(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [text for item in value if (text := _text(item))]
    text = _text(value)
    return [text] if text else []


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (str, int, float)):
        return value
    return None


def _fields(value: Any) -> dict:
    if not isinstance(value, dict):
        return {}
    cleaned = _json_safe(value)
    return cleaned if isinstance(cleaned, dict) else {}


def _example_flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "예시", "example"}
    return False


def _carry_optional(record: dict) -> dict:
    out: dict = {}
    axis = record.get("supports_axis")
    if isinstance(axis, str) and axis.strip():
        out["supports_axis"] = axis.strip()
    band = record.get("length_band")
    if (isinstance(band, (list, tuple)) and len(band) == 2
            and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in band)):
        out["length_band"] = [int(band[0]), int(band[1])]
    budget = record.get("separate_budget")
    if isinstance(budget, bool):
        out["separate_budget"] = budget
    elif isinstance(budget, str) and budget.strip():
        out["separate_budget"] = budget.strip()
    emphasis = record.get("emphasis")
    if isinstance(emphasis, str) and emphasis.strip():
        out["emphasis"] = emphasis.strip()


    form_intent = record.get("form_intent")
    if isinstance(form_intent, str) and form_intent.strip():
        out["form_intent"] = form_intent.strip()
    return out


def _review_needed(value: Any) -> list[str]:
    if isinstance(value, (list, tuple)):
        return [text for item in value if (text := _text(item))]
    text = _text(value)
    return [text] if text else []


def _role(section: Any) -> str:
    source_role = _text(section).strip()
    return "cover" if source_role.lower() in {"표지", "cover"} else source_role


def _load_template_catalog(pack: str) -> dict[str, dict]:
    path = APP.parent / "packs" / pack / "templates.json"
    if not path.exists():

        path = APP.parent / "packs_excluded" / pack / "templates.json"
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    items = data.get("templates", data) if isinstance(data, dict) else data
    if not isinstance(items, list):
        return {}
    return {item["id"]: item for item in items if isinstance(item, dict) and item.get("id")}


def _contains_any(haystack: str, needles: tuple[str, ...]) -> bool:
    return any(needle and needle in haystack for needle in needles)


def _renderable(catalog: dict[str, dict], template_id: str) -> bool:
    template = catalog.get(template_id)
    return bool(template and template.get("renderer"))


def _pick_existing_template(catalog: dict[str, dict], candidates: tuple[str, ...]) -> str | None:
    for template_id in candidates:
        if _renderable(catalog, template_id):
            return template_id
    return None


_TEMPLATE_RULES = (
    {
        "candidates": ("cover_cinematic", "cover_slide"),
        "roles": ("cover", "표지"),
        "keywords": ("표지", "cover", "제안서", "proposal"),
    },
    {
        "candidates": ("agenda",),
        "roles": ("agenda", "목차"),
        "keywords": ("목차", "agenda", "contents", "차례"),
    },
    {
        "candidates": ("problem_questions", "issue_tree"),
        "roles": ("problem_intro", "problem", "challenge", "고민", "문제"),
        "keywords": ("고민", "문제", "질문", "과제", "이슈", "challenge", "problem", "question", "issue"),
    },
    {
        "candidates": ("executive_summary", "executive_summary_takeaways", "dark_navy_summary"),
        "roles": ("summary", "executive_summary", "요약"),
        "keywords": ("요약", "핵심", "결론", "시사점", "takeaway", "summary", "executive"),
    },
    {
        "candidates": ("roadmap_gantt", "gantt_timeline", "phases_table_4", "waves_timeline_4", "phases_chevron_3"),
        "roles": ("roadmap", "timeline", "일정"),
        "keywords": ("일정", "로드맵", "기간", "주차", "timeline", "gantt", "schedule", "roadmap", "phase"),
    },
    {
        "candidates": ("process_steps", "process_flow_horizontal", "process_activities"),
        "roles": ("process", "프로세스", "절차"),
        "keywords": ("프로세스", "절차", "단계", "흐름", "process", "step", "workflow"),
    },
    {
        "candidates": ("comparison_table", "two_column_compare", "pros_cons"),
        "roles": ("comparison", "contrast", "assessment", "비교"),
        "keywords": ("비교", "as-is", "to-be", "asis", "tobe", "장단점", "평가", "compare", "comparison", "option"),
    },
    {
        "candidates": ("contrast_as_is_to_be", "two_column_compare"),
        "roles": ("contrast",),
        "keywords": ("as-is", "to-be", "현재", "목표", "전환", "before", "after"),
    },
    {
        "candidates": ("org_roles", "team_chart", "project_team_circles", "org_chart"),
        "roles": ("organization", "org", "hierarchy", "조직", "인력"),
        "keywords": ("조직", "인력", "역할", "r&r", "rnr", "팀", "참여", "staff", "team", "role", "organization"),
    },
    {
        "candidates": ("risk_dashboard", "assessment_table"),
        "roles": ("risk", "리스크"),
        "keywords": ("리스크", "위험", "대응", "risk", "mitigation"),
    },
    {
        "candidates": ("strategy_pillars", "three_trends_table", "three_trends_numbered", "five_key_areas", "overview_areas"),
        "roles": ("strategy", "areas", "trends", "전략"),
        "keywords": ("전략", "추진전략", "체계", "축", "방향", "핵심영역", "pillar", "strategy", "trend", "area"),
    },
    {
        "candidates": ("data_interpretation", "kpi_dashboard", "assessment_table", "stat_hero", "column_comparison"),
        "roles": ("data", "chart", "kpi", "stat", "예산"),
        "keywords": ("data", "chart", "kpi", "성과", "지표", "수치", "예산", "금액", "비용", "효과", "측정", "dashboard", "metric", "budget", "cost"),
    },
    {
        "candidates": ("portfolio_cases", "overview_areas"),
        "roles": ("portfolio", "case", "실적"),
        "keywords": ("실적", "사례", "경험", "이력", "증빙", "portfolio", "case", "reference", "track record"),
    },
    {
        "candidates": ("closing_matrix", "dark_navy_summary"),
        "roles": ("closing", "마무리"),
        "keywords": ("마무리", "감사", "약속", "closing", "thank", "commitment"),
    },
)


def _catalog_hint_score(template: dict, keywords: tuple[str, ...]) -> int:
    hint_text = " ".join(
        _text(part)
        for part in (
            template.get("id"),
            template.get("role"),
            " ".join(template.get("use_when") or []),
        )
    ).lower()
    return 1 if _contains_any(hint_text, keywords) else 0


def _infer_template_id(
    *,
    role: str,
    title: str,
    key_message: str,
    body: list[str],
    catalog: dict[str, dict],
    fields: dict | None = None,
) -> str | None:
    if not catalog:
        return None
    role_text = role.lower()
    header_text = " ".join([role, title, key_message]).lower()
    body_text = " ".join(body).lower()
    if _contains_any(header_text, ("목차", "agenda", "contents", "차례")) and not _pick_existing_template(catalog, ("agenda",)):
        return None
    best: tuple[int, int, str] | None = None
    for priority, rule in enumerate(_TEMPLATE_RULES):
        template_id = _pick_existing_template(catalog, rule["candidates"])
        if not template_id:
            continue
        roles = rule["roles"]
        keywords = rule["keywords"]
        score = 0
        if role_text in roles or _contains_any(role_text, roles):
            score += 3
        if _contains_any(header_text, keywords):
            score += 2
        elif _contains_any(body_text, keywords):
            score += 1
        score += _catalog_hint_score(catalog[template_id], keywords)
        if score < 3:
            continue
        candidate = (score, -priority, template_id)
        if best is None or candidate > best:
            best = candidate
    if best and best[2] in _ORG_TEMPLATES and not _org_ready(fields, body):
        return None
    return best[2] if best else None


_ORG_TEMPLATES = ("org_roles", "team_chart", "project_team_circles", "org_chart")


def _org_ready(fields: dict | None, body: list[str]) -> bool:
    if any((fields or {}).get(k) for k in ("teams", "lead", "roles")) or not body:
        return True
    return all(len(b) <= 40 or (":" in b[:20] or "：" in b[:20]) for b in body)


def _existing_template_id(record: dict) -> str | None:
    existing = _text(record.get("template_id") or record.get("selected_template_id")).strip()
    return existing or None


AUTO_TEMPLATE_META_KEY = "template_auto"


def adapt_storyline(
    document: dict | list,
    *,
    project: str | None = None,
    pack: str = "core",
    source_file: str | Path | None = None,
) -> dict:
    if isinstance(document, dict):
        records = document.get("slides")
        source_meta = document.get("meta") if isinstance(document.get("meta"), dict) else {}
    elif isinstance(document, list):
        records = document
        source_meta = {}
    else:
        raise StorylineAdapterError("storyline root must be an object or slide array")
    if not isinstance(records, list) or not records:
        raise StorylineAdapterError("storyline must contain a non-empty slides array")

    catalog = _load_template_catalog(pack)
    slides: list[dict] = []
    seen: set[int] = set()
    auto_assigned: list[int] = []
    for index, record in enumerate(records, 1):
        if not isinstance(record, dict):
            raise StorylineAdapterError(f"slide {index}: record must be an object")
        sid = _slide_id(record.get("n"), index)
        if sid in seen:
            raise StorylineAdapterError(f"slide {index}: duplicate n={sid}")
        seen.add(sid)
        role = _role(record.get("section"))
        title = _text(record.get("title"))
        key_message = _text(record.get("message"))
        body = _body(record.get("bullets"))
        template_id = _existing_template_id(record)
        if template_id is None:
            template_id = _infer_template_id(
                role=role,
                title=title,
                key_message=key_message,
                body=body,
                catalog=catalog,
                fields=record.get("fields") if isinstance(record.get("fields"), dict) else None,
            )
            if template_id:
                auto_assigned.append(sid)
        slides.append(
            {
                "slide_id": sid,
                "role": role,
                "template_id": template_id,
                "title": title,
                "key_message": key_message,
                "body": body,
                "fields": _fields(record.get("fields")),
                "evidence": [],
                "review_needed": _review_needed(record.get("flag")),
                "open_questions": [],
                "style": {},

                **({"example": True} if _example_flag(record.get("example")) else {}),


                **_carry_optional(record),
            }
        )

    project_name = _text(project) if project is not None else _text(source_meta.get("project"))
    source_files = [str(source_file)] if source_file is not None else []
    return {
        "meta": {
            "project": project_name,
            "pack": pack,
            "source_files": source_files,
            AUTO_TEMPLATE_META_KEY: sorted(auto_assigned),
        },
        "slides": sorted(slides, key=lambda slide: slide["slide_id"]),
    }
