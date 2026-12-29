# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

import message_map

SCENARIOS_DIR = Path(__file__).resolve().parents[1] / "scenarios"


DEFAULT_SCENARIO = "public_proposal_core"


EXAMPLE_FLAG = "실데이터로 교체 필요"


EVIDENCE_TEMPLATE = {
    "실적": ("portfolio_cases", "실적"),
    "데이터": ("data_interpretation", "데이터"),
    "체계": ("process_steps", "프로세스"),
    "인력": ("org_roles", "조직"),
}
_EVIDENCE_FALLBACK = ("data_interpretation", "데이터")


THIN_BAND = [20, 70]
THICK_BAND = [80, 220]


DEFAULT_LEVEL1: list[dict[str, Any]] = [


    {"section": "표지", "title": "[예시] 제안서 표지 — 사업명이 들어갈 자리",
     "message": "[예시] 제안을 관통하는 단일 컨셉 한 줄", "template_id": "cover_slide",
     "role": "cover", "frame": "cover", "length_band": THIN_BAND,
     "fields": {"project_title": "[예시] ○○기관 사업 제안", "concept_message": "[예시] 제안을 관통하는 단일 컨셉 한 줄"},
     "note": "문서 프레임 — 발주처가 처음 마주하는 표지(role=cover → 클라이언트 브랜드 마크 자리 자동 활성). 제안명=message_map/분석이 채움, 지어내기 0."},
    {"section": "목차", "title": "[예시] 목차", "template_id": "agenda",
     "role": "agenda", "frame": "agenda", "length_band": THIN_BAND,
     "note": "문서 프레임 — 대목차(Level 1) 섹션 제목 자동 조립(지어내기 0). items는 골격이 채운다."},
    {"section": "제안개요", "title": "[예시] Ⅰ. 제안 개요 — 사업 이해 복창", "template_id": "executive_summary",
     "role": "overview", "mandatory": True, "length_band": THIN_BAND,
     "note": "복창 의무 슬롯(RFP 작성요령 서식 — 협상 불가). 발주 요구를 우리 언어로 복창해 이해를 증명."},
    {"section": "제안업체", "title": "[예시] Ⅱ. 제안업체 일반현황·특장점", "template_id": "portfolio_cases",
     "role": "company", "length_band": THICK_BAND,
     "note": "제안업체 일반현황(RFP 의무 서식). Ⅱ.제안업체 일반 부문."},
    {"section": "사업관리", "title": "[예시] Ⅲ. 사업관리 — 추진조직·일정", "template_id": "org_roles",
     "role": "management", "length_band": THICK_BAND,
     "note": "추진조직·R&R·추진일정(실현가능성·사업관리 역량 증명, P5.4). Ⅲ.사업관리 부문."},
    {"axis_groups": True, "section": "사업내용",
     "note": "Ⅳ. 사업내용 — message_map 전략 축별 전략+근거(Level 2 서사 자유). 축이 여기에 조립된다."},
    {"section": "마무리", "title": "[예시] 마무리 — 이행 약속", "template_id": "process_steps",
     "role": "closing", "length_band": THIN_BAND,
     "note": "마무리 슬롯(중립). G6 성과관리 닫기 관성은 opt-in 오버레이로 이동(목표조정 2)."},
    {"section": "끝인사", "title": "감사합니다", "template_id": "closing_thanks",
     "role": "endcard", "frame": "closing", "length_band": THIN_BAND,
     "note": "문서 프레임 — 명시 끝인사(감사합니다 / End of document). G6 마무리 뒤 별도 슬롯(발표덱 관례). 정적 문구, 지어내기 0."},
]


GSERIES_LEVEL1_OVERLAY: list[dict[str, Any]] = [
    {"section": "고민", "title": "[예시] 제안에 앞선 우리의 고민", "template_id": "problem_questions",
     "role": "opening", "length_band": THIN_BAND,
     "note": "G1 고민 오프닝 — 제안개요 복창 직전(물음표로 끝나는 고민 2~3개, 4/4 수주작 공통)."},
]


GSERIES_NOTE_OVERRIDES: dict[str, str] = {
    "제안업체": "제안업체 일반현황(말미에 G8 특장점 3분해). Ⅱ.제안업체 일반 부문.",
    "마무리": "G6 — 성과관리·효과조사로 닫는 관성(closing_matrix 대체).",
}


def _agenda_items(level1: list[dict[str, Any]]) -> list[str]:
    items: list[str] = []
    for entry in level1:
        if entry.get("frame"):
            continue
        section = entry.get("section")
        if section:
            items.append(str(section))
    return items


def _apply_gseries_overlay(level1: list[dict[str, Any]]) -> list[dict[str, Any]]:
    has_gomin = any(e.get("section") == "고민" for e in level1)
    merged: list[dict[str, Any]] = []
    inserted = has_gomin
    for entry in level1:
        entry = dict(entry)
        if not inserted and not entry.get("frame"):
            merged.extend(dict(e) for e in GSERIES_LEVEL1_OVERLAY)
            inserted = True
        override = GSERIES_NOTE_OVERRIDES.get(entry.get("section"))
        if override:
            entry["note"] = override
        merged.append(entry)
    if not inserted:
        merged.extend(dict(e) for e in GSERIES_LEVEL1_OVERLAY)
    return merged


class SkeletonError(ValueError):
    pass


def available_scenarios() -> list[str]:
    if not SCENARIOS_DIR.is_dir():
        return []
    return sorted(p.stem for p in SCENARIOS_DIR.glob("*.json"))


def load_scenario(scenario_id: str | None) -> dict[str, Any]:
    sid = (scenario_id or DEFAULT_SCENARIO).strip()
    path = SCENARIOS_DIR / f"{sid}.json"
    if not path.is_file():
        raise SkeletonError(
            f"시나리오 없음: {sid} (등록: {available_scenarios() or '(없음)'}) — "
            f"{SCENARIOS_DIR} 에 <id>.json 추가"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SkeletonError(f"시나리오 JSON 파손: {path}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("slides"), list) or not data["slides"]:
        raise SkeletonError(f"시나리오 형식 오류: {path} (slides 배열 필요)")
    return data


def _example_fields_by_template(scenario: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for item in scenario.get("slides", []):
        if not isinstance(item, dict):
            continue
        tid = item.get("template_id")
        fields = item.get("fields")
        if tid and isinstance(fields, dict) and tid not in out:
            out[tid] = fields
    return out


def _mk_axis_slide(
    n: int, section: str, title: str, message: str, template_id: str | None, *,
    band: list[int], fields: dict[str, Any] | None = None,
    supports_axis: str | None = None, note: str | None = None, mandatory: bool = False,
    overlaps: str | None = None,
) -> dict[str, Any]:
    slide: dict[str, Any] = {
        "n": n, "section": section, "title": title, "message": message,
        "bullets": [], "template_id": template_id,
        "example": True, "flag": [EXAMPLE_FLAG],
        "length_band": list(band),
    }
    if isinstance(fields, dict) and fields:
        slide["fields"] = json.loads(json.dumps(fields, ensure_ascii=False))
    if supports_axis:
        slide["supports_axis"] = supports_axis
    if mandatory:
        slide["mandatory"] = True
    if overlaps:
        slide["overlaps"] = overlaps
    if note:
        slide["note"] = note
    return slide


_TITLE_CUT = re.compile(r"\s+[—–→]\s+|\s*[(（:：]|\s+-\s+|[.。]\s")


def short_title(desc: str, status: str | None = None, kind: str | None = None, limit: int = 28) -> str:
    text = re.sub(r"\s+", " ", str(desc or "")).strip()
    text = re.sub(r"\s*(답 없음\s*)?→?\s*확인 필요\.?$", "", text).strip()
    parts = [x.strip() for x in _TITLE_CUT.split(text, maxsplit=2)] if text else [""]
    head = parts[0]
    if len(head) <= 4 and len(parts) > 1 and parts[1]:
        head = f"{head} · {parts[1]}"
    if len(head) > limit:
        head = head[:limit].rstrip() + "…"
    head = head or str(kind or "근거")
    return f"(확인 필요) {head}" if status == "empty" else head


def _build_axis_skeleton(
    scenario: dict[str, Any], doc: dict[str, Any], *, project: str | None = None,
    house_knowledge: str | None = None,
) -> dict[str, Any]:
    level1 = scenario.get("level1") or DEFAULT_LEVEL1
    evidence_slides = scenario.get("evidence_slides", True)
    if house_knowledge == "gseries":
        level1 = _apply_gseries_overlay(level1)
    ex_fields = _example_fields_by_template(scenario)
    ax = message_map.axes(doc)
    governing = message_map.governing_text(doc)
    slides: list[dict[str, Any]] = []
    n = 0
    for entry in level1:
        if entry.get("axis_groups"):

            section = entry.get("section", "사업내용")
            for i, a in enumerate(ax, 1):
                aid = a.get("id") or f"axis{i}"
                n += 1
                ev_note = "" if evidence_slides else " 근거(양식의 맞는 절에 채운다): " + " / ".join(
                    f"[{s.get('type', '?')}/{s.get('status')}] {s.get('desc', '')}"
                    for s in (a.get("evidence_slots") or []) if isinstance(s, dict))
                slides.append(_mk_axis_slide(
                    n, "전략", f"[예시][{aid}] {a.get('message', '전략 축')}",
                    a.get("message", ""), "strategy_pillars",
                    band=THIN_BAND, fields=ex_fields.get("strategy_pillars"),
                    supports_axis=aid, overlaps=str(a.get("form_section") or "").strip() or None,
                    note=f"전략 축 {aid} — Level 2 서사 자유(사업내용 부문 내부).{ev_note}"))
                for s in (a.get("evidence_slots") or []) if evidence_slides else []:
                    if not isinstance(s, dict):
                        continue
                    tid, sect = EVIDENCE_TEMPLATE.get(str(s.get("type")), _EVIDENCE_FALLBACK)
                    n += 1
                    status = s.get("status")
                    slides.append(_mk_axis_slide(
                        n, sect, f"[예시] {short_title(s.get('desc', ''), status, s.get('type'))}",
                        s.get("desc", ""), tid,
                        band=THICK_BAND, fields=ex_fields.get(tid),
                        supports_axis=aid,
                        note=f"근거[{s.get('type', '?')}/{status}] {section} — {s.get('desc', '')}"))
            continue
        n += 1
        role = entry.get("role")

        msg = entry.get("message") or (governing if role == "overview" else "")
        tid = entry.get("template_id")


        entry_fields = entry.get("fields")
        if entry.get("frame") == "agenda":
            entry_fields = {"items": _agenda_items(level1)}
        fields = entry_fields if entry_fields is not None else (ex_fields.get(tid) if tid else None)
        slides.append(_mk_axis_slide(
            n, entry.get("section", ""), entry.get("title", ""), msg, tid,
            band=entry.get("length_band", THIN_BAND),
            fields=fields,
            note=entry.get("note"), mandatory=bool(entry.get("mandatory")),
        ))

    proj = project or scenario.get("label") or scenario.get("id") or "제안 스켈레톤"
    return {
        "meta": {
            "project": str(proj),
            "scenario": scenario.get("id"),
            "skeleton": True,
            "message_driven": True,
            "governing_message": governing,

            "message_map_fingerprint": message_map_fingerprint(doc),
        },
        "slides": slides,
    }


NOTICE_FORM_SCENARIO = "notice_form"
_STRATEGY_HINT = re.compile(r"목적|추진\s*방향|전략|사업\s*내용|사업\s*계획|추진\s*계획|핵심")


def notice_form_level1(form: "list[dict[str, Any]]") -> "list[dict[str, Any]]":
    frames = {e.get("frame"): e for e in DEFAULT_LEVEL1 if e.get("frame")}
    rows = [f for f in form if isinstance(f, dict) and str(f.get("title") or "").strip()]
    pick = next((i for i, f in enumerate(rows) if f.get("strategy") is True), None)
    if pick is None:
        pick = next((i for i, f in enumerate(rows) if _STRATEGY_HINT.search(str(f.get("title")))), len(rows) // 2)
    level1: list[dict[str, Any]] = [dict(frames["cover"]), dict(frames["agenda"])]
    for i, f in enumerate(rows):
        title = str(f["title"]).strip()
        note = str(f.get("note") or "").strip()
        level1.append({"section": title, "title": f"[예시] {title}", "length_band": THICK_BAND,
                       "note": "공고 양식의 절 — 이 순서·이름을 지킨다." + (f" 양식 안내: {note}" if note else "")})
        if i == pick:
            level1.append({"axis_groups": True, "section": "",
                           "note": f"전략 축 — 「{title}」을 받쳐 주는 메시지(공고 양식 안에서)."})
    level1.append(dict(frames["closing"]))
    return level1


def build_notice_form_skeleton(form: "list[dict[str, Any]]", message_map_doc: "dict[str, Any] | None", *,
                               project: str | None = None) -> dict[str, Any]:
    base = load_scenario(None)
    scenario = {**base, "id": NOTICE_FORM_SCENARIO, "label": "공고 양식", "level1": notice_form_level1(form),
                "evidence_slides": False}
    doc = (_build_axis_skeleton(scenario, message_map_doc, project=project)
           if message_map_doc is not None and message_map.axes(message_map_doc) else
           _build_axis_skeleton(scenario, {"strategy_axes": []}, project=project))
    doc["meta"]["from_notice_form"] = True
    return doc


def build_skeleton(
    scenario: dict[str, Any], *, project: str | None = None,
    message_map_doc: dict[str, Any] | None = None,
    house_knowledge: str | None = None,
) -> dict[str, Any]:

    if (message_map_doc is not None and message_map.axes(message_map_doc)
            and scenario.get("axis_assembly", True)):
        return _build_axis_skeleton(
            scenario, message_map_doc, project=project, house_knowledge=house_knowledge
        )

    slides: list[dict[str, Any]] = []
    for i, item in enumerate(scenario["slides"], 1):
        if not isinstance(item, dict):
            raise SkeletonError(f"시나리오 slide {i}: 객체가 아니다")
        slide: dict[str, Any] = {
            "n": i,
            "section": item.get("section", ""),
            "title": item.get("title", ""),
            "message": item.get("message", ""),
            "bullets": list(item.get("bullets") or []),
            "template_id": item.get("template_id"),
            "example": True,
            "flag": [EXAMPLE_FLAG],
        }
        if isinstance(item.get("fields"), dict):
            slide["fields"] = item["fields"]
        if item.get("note"):
            slide["note"] = item["note"]


        band = item.get("length_band")
        if isinstance(band, list) and len(band) == 2:
            slide["length_band"] = list(band)
        slides.append(slide)

    proj = project or scenario.get("label") or scenario.get("id") or "제안 스켈레톤"
    return {
        "meta": {
            "project": str(proj),
            "scenario": scenario.get("id"),
            "skeleton": True,
        },
        "slides": slides,
    }


OUTLINE_SCENARIO = "brief_outline"
LECTURE_SCENARIO = "lecture"
_OUTLINE_HEAD = None


def outline_from_brief(text: str) -> "list[dict[str, Any]] | None":
    import re
    head = re.compile(r"^#{2,4}\s*(\d+)[.)]\s*(.+?)\s*(?:\(([^()]*)\))?\s*$")
    slides: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    in_body = False
    for raw in str(text or "").splitlines():
        m = head.match(raw)
        if m:
            if int(m.group(1)) != len(slides) + 1:
                if slides:
                    break
                continue
            cur = {"title": m.group(2).strip(), "message": "", "bullets": [], "origin": (m.group(3) or "").strip()}
            slides.append(cur)
            in_body = False
            continue
        if cur is None:
            continue
        if raw.startswith("#"):
            cur = None
            continue
        line = raw.rstrip()
        top = re.match(r"^- ([^:：]+)[:：]\s*(.*)$", line)
        if top:
            key, val = top.group(1).strip(), top.group(2).strip()
            in_body = key == "내용"
            if key == "핵심":
                cur["message"] = val
            elif key == "화면 캡처" and val:
                cur["capture"] = val
            elif key == "원본 형태" and val:
                cur["form_intent"] = val
            continue
        sub = re.match(r"^\s{2,}- (.+)$", line)
        if sub and in_body:
            cur["bullets"].append(sub.group(1).strip())
        elif line.startswith("- "):
            in_body = False
    return slides if len(slides) >= 3 else None


def build_outline_skeleton(outline: "list[dict[str, Any]]", *, project: str | None = None) -> dict[str, Any]:
    slides = []
    for i, o in enumerate(outline, 1):
        slide: dict[str, Any] = {"n": i, "section": "", "title": o["title"], "message": o.get("message", ""),
                                 "bullets": list(o.get("bullets") or [])}
        if o.get("capture"):
            slide["template_id"] = "image_board"
            slide["fields"] = {"images": [o["capture"]], "captions": [o["title"]],
                               "takeaway": o.get("message", "")}
        if o.get("form_intent"):
            slide["form_intent"] = o["form_intent"]
        if o.get("origin"):
            slide["note"] = f"브리프: {o['origin']}"
        slides.append(slide)
    return {"meta": {"project": str(project or "브리프 장 목록"), "scenario": OUTLINE_SCENARIO,
                     "skeleton": True, "from_brief_outline": True},
            "slides": slides}


def looks_like_lecture(text: str) -> bool:
    t = str(text or "")
    return any(k in t for k in ("강의 교안", "강의안", "교안", "강의 덱", "강의 화면", "강의용"))


def message_map_fingerprint(message_map_doc: dict[str, Any] | None) -> str | None:
    if not message_map_doc:
        return None
    axes = message_map.axes(message_map_doc) or []
    payload = {
        "governing": (message_map_doc.get("governing_message") or "").strip(),
        "axes": [
            {
                "id": (a.get("id") or "").strip(),
                "message": (a.get("message") or "").strip(),
                "slots": [
                    {"type": (s.get("type") or "").strip(),
                     "desc": (s.get("desc") or "").strip(),
                     "status": (s.get("status") or "").strip()}
                    for s in (a.get("evidence_slots") or [])
                ],
            }
            for a in axes
        ],
    }
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


def stale_reason(run: Path) -> str | None:
    skel = load_skeleton(run)
    if not skel:
        return None
    meta = skel.get("meta") or {}
    if not meta.get("message_driven"):
        return None
    doc = message_map.load(run)
    if doc is None:
        return None
    now = message_map_fingerprint(doc)
    was = meta.get("message_map_fingerprint")
    if was is None:

        return None
    if now == was:
        return None
    return (
        "스켈레톤이 현재 message_map보다 낡았다 — 메시지맵을 고친 뒤 뼈대를 재조립하지 "
        "않았다(축·근거가 옛 메시지맵 기준). 사람 편집 보존 때문에 자동 재생성하지 않는다. "
        "재조립하려면 `go --redo-skeleton`(기존 skeleton.json은 .bak_redo로 보존), "
        "지금 구조를 유지하려면 그대로 진행하라."
    )


def skeleton_path(run: Path) -> Path:
    return Path(run) / "skeleton.json"


def write_skeleton(run: Path, skeleton: dict[str, Any]) -> Path:
    path = skeleton_path(run)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(skeleton, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def load_skeleton(run: Path) -> dict[str, Any] | None:
    path = skeleton_path(run)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def structure_block(skeleton: dict[str, Any]) -> str:
    lines: list[str] = [
        "[확정된 스켈레톤 구조 — 이 구성을 채우세요]",
        "아래는 사용자가 검토·확정한 제안 덱의 「슬라이드 구성」입니다. 지켜야 할 규칙:",
        "1) 슬라이드 수·순서·section·template_id를 유지합니다(사용자가 이미 뺄/바꿀 장표를 정했습니다).",
        "2) 각 슬라이드의 예시(example) 데이터를 입력 문서의 **실제 사실**로 교체합니다.",
        "   근거가 없으면 창작하지 말고 flag(\"확인 필요\")로 남기거나, 구조가 핵심인 슬라이드는",
        "   example=true를 유지한 채 데모 데이터로 두세요(W9 예시 데이터 정책).",
        "3) note는 '이 장표가 왜 필요한가'입니다 — 내용을 채울 때 그 의도를 만족시키세요.",
        "",
    ]


    driven = bool((skeleton.get("meta") or {}).get("message_driven"))
    if driven:
        lines.append(
            "※ 이 스켈레톤은 message_map에 종속해 축별로 조립됐습니다 — 각 슬라이드의 "
            "supports_axis(지지 축)와 분량 밴드를 유지하세요(장표는 메시지가 요구하는 것만)."
        )
        lines.append("")
    for s in skeleton.get("slides", []):
        n = s.get("n")
        section = s.get("section", "")
        title = s.get("title", "")
        tid = s.get("template_id") or "(자동배정)"
        axis = s.get("supports_axis")
        axis_tag = f" · 지지축={axis}" if axis else ""
        mand = " · [복창 의무]" if s.get("mandatory") else ""
        band = s.get("length_band")
        band_tag = f" · 분량밴드 {band[0]}~{band[1]}어절" if isinstance(band, list) and len(band) == 2 else ""
        lines.append(
            f"- 슬라이드 {n} · [{section}]{axis_tag}{mand}{band_tag} · template_id={tid} · 제목자리: {title}"
        )
        note = s.get("note")
        if note:
            lines.append(f"    └ 왜 필요한가: {note}")
    return "\n".join(lines)
