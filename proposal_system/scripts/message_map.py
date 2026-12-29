# -*- coding: utf-8 -*-

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

MAP_NAME = "message_map.json"


EVIDENCE_TYPES = ("실적", "데이터", "체계", "인력")
SLOT_STATUS = ("empty", "example", "filled")

AXIS_MIN, AXIS_MAX = 2, 4
SUBJECT_BAD = ("제안사", "자사", "당사")


def map_path(run: Path) -> Path:
    return Path(run) / MAP_NAME


def prompt_path(run: Path) -> Path:
    return Path(run) / "message_map" / "message_map_prompt.md"


def exists(run: Path) -> bool:
    return map_path(run).is_file()


def load(run: Path) -> dict[str, Any] | None:
    p = map_path(run)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _governing_list(doc: dict[str, Any]) -> list[str]:
    gm = (doc or {}).get("governing_message")
    if gm is None:
        return []
    if isinstance(gm, str):
        return [gm] if gm.strip() else []
    if isinstance(gm, list):
        return [str(x) for x in gm if str(x).strip()]
    return [str(gm)] if str(gm).strip() else []


def governing_text(doc: dict[str, Any]) -> str:
    return " / ".join(_governing_list(doc))


def axes(doc: dict[str, Any]) -> list[dict[str, Any]]:
    a = (doc or {}).get("strategy_axes")
    return [x for x in a if isinstance(x, dict)] if isinstance(a, list) else []


def _all_slots(doc: dict[str, Any]) -> list[tuple[Any, dict[str, Any]]]:
    out: list[tuple[Any, dict[str, Any]]] = []
    for a in axes(doc):
        for s in (a.get("evidence_slots") or []):
            if isinstance(s, dict):
                out.append((a.get("id"), s))
    return out


def slot_counts(doc: dict[str, Any]) -> dict[str, int]:
    counts = {k: 0 for k in SLOT_STATUS}
    for _, s in _all_slots(doc):
        st = s.get("status")
        if st in counts:
            counts[st] += 1
    return counts


def empty_slots(doc: dict[str, Any]) -> list[tuple[Any, dict[str, Any]]]:
    return [(aid, s) for aid, s in _all_slots(doc) if s.get("status") == "empty"]


def validate(doc: dict[str, Any]) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []

    gl = _governing_list(doc)
    if len(gl) != 1:
        errors.append(
            f"governing_message는 정확히 1개여야 한다(현재 {len(gl)}개) — "
            "영역마다 핵심은 1개다(P2.2 확정원칙). 구조 위반이라 차단한다."
        )

    ax = axes(doc)
    n = len(ax)
    if n < AXIS_MIN or n > AXIS_MAX:
        warnings.append(
            f"전략 축 {n}개 — 권장 범위는 {AXIS_MIN}~{AXIS_MAX}(P2.3, house_a 승). 확인 필요."
        )

    gt = governing_text(doc)
    hit = [w for w in SUBJECT_BAD if w in gt]
    if hit:
        warnings.append(
            f"핵심 주장에 '{', '.join(hit)}'가 보인다 — 주장은 '너의 무엇을 위한 나의 무엇'"
            "(주어=발주처/수혜집단, P2.1). 제안사명을 지워도 성립하는지 확인 필요."
        )

    for i, a in enumerate(ax, 1):
        slots = a.get("evidence_slots") or []
        if not (isinstance(slots, list) and any(isinstance(s, dict) for s in slots)):
            warnings.append(f"축 '{a.get('id') or i}'에 근거 슬롯이 없다 — 축마다 1개 이상(계약).")

    return errors, warnings


def gating_block(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "axes": len(axes(doc)),
        "slots": slot_counts(doc),
        "governing_ok": len(_governing_list(doc)) == 1,
    }


def render_for_prompt(doc: dict[str, Any]) -> str:
    lines = [f"- 핵심 주장(governing): {governing_text(doc) or '(없음)'}"]
    for i, a in enumerate(axes(doc), 1):
        aid = a.get("id") or f"axis{i}"
        lines.append(f"- 전략 축 [{aid}]: {a.get('message', '')}")
        for s in (a.get("evidence_slots") or []):
            if isinstance(s, dict):
                lines.append(
                    f"    · 근거[{s.get('type', '?')}/{s.get('status', '?')}]: {s.get('desc', '')}"
                )
    note = doc.get("audience_note")
    if note:
        lines.append(f"- 청중(심사위원) 관점: {note}")
    return "\n".join(lines)


def summary(doc: dict[str, Any]) -> str:
    block = gating_block(doc)
    s = block["slots"]
    return (
        f"governing_ok={block['governing_ok']} axes={block['axes']} "
        f"slots={{filled:{s['filled']}, example:{s['example']}, empty:{s['empty']}}}"
    )


def knowledge_pull_text(run: "Path | str", profile: str | None) -> str | None:
    import knowledge_ledger

    return knowledge_ledger.handoff_block(run, "message_map", profile)


_SCHEMA_BLOCK = """[message_map.json 스키마 — 정확히 이 키만 사용, JSON 객체 하나만 출력]
{
  "governing_message": "핵심 주장 1문장",       // 정확히 1개(P2.2)
  "strategy_axes": [                             // 2~4개(P2.3), 상호 배타적
    {"id": "axis1", "message": "하위 메시지 1문장",
     "form_section": null 또는 "내용이 겹치는 작성 목차의 절 이름",
     "evidence_slots": [                         // 축마다 1개 이상
       {"type": "실적|데이터|체계|인력", "desc": "근거 설명",
        "status": "empty|example|filled", "source": null 또는 "출처 문자열"}
     ]}
  ],
  "audience_note": "심사위원 관점 1줄(선택)",
  "knowledge_used": {                            // 생략 금지
    "cards": ["반영한 지식 카드 슬러그", "..."],  // 없으면 빈 배열 []
    "web": [{"url": "https://...", "purpose": "용도 한 줄"}]  // 없으면 빈 배열 []
  }
}"""

_PRINCIPLES_BLOCK = """[확정 기획 원칙 — 반드시 지킬 것 (PLANNING_SEED_v1 확정 원칙)]
- P2.2 영역마다 핵심은 **정확히 1개**다 — governing_message는 병렬 슬로건이 아니라 한 문장.
- P2.1 핵심 주장은 "**너의 무엇을 위한 나의 무엇**"으로 쓴다 — 주어는 **발주처/수혜집단**이며
  제안사명(자사·당사·제안사)을 지워도 성립해야 한다. 표지가 아니라 전략 층위의 주장이다.
- P2.3 하위 메시지(전략 축)는 **2~4개**, 상호 배타적으로 나눈다.
  공고가 작성 목차를 정했으면 축은 그 절들을 되풀이하지 않고, 여러 절을 묶는 「뽑을 이유」로 나눈다.
  그래도 한 절과 내용이 겹치는 축은 form_section에 그 절 이름을 적는다(사람이 합칠지 정한다).
- P1.3 발주처의 숨은 관심사는 문서 밖(발주기관 공개문서)에서 수집해 도입에 직인용한다.
- P1.4 결과 진술을 **원인 또는 간극**으로 변환한다(진단).
- P1.5 5Why로 발주처의 진짜 why(왜 지금·왜 여기·왜 이것)에 도달한다.
  → 도입~진단(P1.3~1.5) 3종은 축의 근거 슬롯 desc에 힌트로 반영하라.
- P4.1 근거 유형: **데이터·실적·체계는 필수**, 인력은 실현가능성 증명(P5.4). 비교·성과는 조건부.
- 창작 금지: 근거가 없으면 status=empty로 두고 지어내지 마라
  (status=example은 '예시임을 명시'할 때만, status=filled는 실근거가 있을 때만)."""


def build_handoff_prompt(
    *, source_sections: str, skeleton_block: str | None = None,
    institution_research_block: str | None = None,
    company_profile_block: str | None = None,
    master_design_block: str | None = None,
    knowledge_pull_block: str | None = None,
) -> str:
    skeleton_section = f"\n{skeleton_block}\n" if skeleton_block else ""
    institution_section = f"\n{institution_research_block}\n" if institution_research_block else ""
    company_section = f"\n{company_profile_block}\n" if company_profile_block else ""
    master_design_section = f"\n{master_design_block}\n" if master_design_block else ""
    knowledge_pull_section = f"\n{knowledge_pull_block}\n" if knowledge_pull_block else ""
    return f"""당신은 제안 기획의 메시지 설계자입니다.
아래 입력만 사용해 message_map.json 하나를 작성하세요. 설명·마크다운 코드펜스·JSON 바깥
텍스트는 금지합니다 — 최종 출력은 유효한 JSON 객체 하나뿐이어야 합니다.

{_PRINCIPLES_BLOCK}

{_SCHEMA_BLOCK}

{source_sections}
{institution_section}{company_section}{master_design_section}{skeleton_section}{knowledge_pull_section}"""
