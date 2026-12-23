
from __future__ import annotations

from typing import Any


DIVERGENT_KEYWORDS: tuple[str, ...] = (
    "전략", "strategy",
    "차별", "차별화", "차별점", "differentiat",
    "접근방법", "접근 방법", "접근법", "방법론", "approach", "methodology",
    "핵심메시지", "핵심 메시지", "가치제안", "value proposition",
    "창의", "아이디어", "창의제안", "idea", "creative",
)

DETERMINISTIC_KEYWORDS: tuple[str, ...] = (
    "표지", "cover",
    "목차", "agenda", "contents", "차례",
    "개요", "배경", "overview", "background",
    "문제", "이슈", "과제", "고민", "problem", "issue", "challenge",
    "요약", "핵심요약", "시사점", "summary", "takeaway",
    "프로세스", "절차", "단계", "process", "step", "workflow",
    "일정", "로드맵", "기간", "주차", "schedule", "roadmap", "timeline", "gantt",
    "비교", "평가", "장단점", "compare", "comparison", "assessment",
    "데이터", "지표", "성과", "예산", "정량", "data", "metric", "kpi", "budget",
    "자격", "요건", "요구사항", "qualification", "requirement",
    "리스크", "위험", "risk",
    "조직", "인력", "역할", "team", "organization", "org",
    "사례", "실적", "경험", "포트폴리오", "case", "portfolio", "reference",
    "결론", "기대효과", "마무리", "감사", "약속", "closing", "conclusion",
)


_DETERMINISTIC_PRECEDENCE = True


_CONTENT_TARGET = 3
_THIN_THRESHOLD = 3
_SHORT_MESSAGE_CHARS = 20

_EXAMPLE_MARKERS = ("[예시]", "예시 데이터")


def _filled_leaves(value: Any) -> int:
    if isinstance(value, dict):
        if value.get("is_example") is True:
            return 0
        return sum(
            _filled_leaves(v) for k, v in value.items()
            if not (isinstance(k, str) and (k.startswith("_") or k == "is_example"))
        )
    if isinstance(value, (list, tuple)):
        return sum(_filled_leaves(v) for v in value)
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        return 1
    text = str(value).strip()
    if not text or any(m in text for m in _EXAMPLE_MARKERS):
        return 0
    return 1

VERDICT_DIVERGE = "발산추천"
VERDICT_BLAND = "밋밋"
VERDICT_SUBSTANTIAL = "충실"


def _haystack(slide: dict) -> str:
    parts = (slide.get("role"), slide.get("title"))
    return " ".join(str(p) for p in parts if p).lower()


def _classify_section(slide: dict) -> str:
    text = _haystack(slide)
    hit_det = any(k in text for k in DETERMINISTIC_KEYWORDS)
    hit_div = any(k in text for k in DIVERGENT_KEYWORDS)
    if hit_det and (_DETERMINISTIC_PRECEDENCE or not hit_div):
        return "deterministic"
    if hit_div:
        return "divergent"
    return "deterministic" if hit_det else "other"


def _thinness(slide: dict) -> tuple[int, dict]:
    body = slide.get("body") or []
    fields = slide.get("fields") or {}
    review = slide.get("review_needed") or []
    key_message = slide.get("key_message") or ""

    bullets = len(body) if isinstance(body, (list, tuple)) else 0
    has_fields = bool(fields) if isinstance(fields, dict) else False
    field_values = _filled_leaves(fields) if isinstance(fields, dict) else 0
    has_flag = bool(review) if isinstance(review, (list, tuple)) else bool(review)
    msg_len = len(str(key_message))


    content_units = bullets + field_values
    score = max(0, _CONTENT_TARGET - content_units)
    if has_flag:
        score += 1
    if msg_len < _SHORT_MESSAGE_CHARS:
        score += 1

    signals = {
        "bullets": bullets,
        "has_fields": has_fields,
        "field_values": field_values,
        "content_units": content_units,
        "has_flag": has_flag,
        "message_chars": msg_len,
    }
    return score, signals


def _verdict(section_type: str, thin_score: int) -> str:
    thin = thin_score >= _THIN_THRESHOLD
    if not thin:
        return VERDICT_SUBSTANTIAL
    return VERDICT_DIVERGE if section_type == "divergent" else VERDICT_BLAND


def compute_review_badges(deck: dict) -> dict:
    slides = deck.get("slides") or []
    badges: list[dict] = []
    for slide in slides:
        if not isinstance(slide, dict):
            continue
        section_type = _classify_section(slide)
        thin_score, signals = _thinness(slide)
        if slide.get("emphasis") == "hero":
            verdict = VERDICT_SUBSTANTIAL
            signals["emphasis"] = True
        else:
            verdict = _verdict(section_type, thin_score)
        badges.append(
            {
                "slide_id": slide.get("slide_id"),
                "section_type": section_type,
                "verdict": verdict,
                "thin_score": thin_score,
                "signals": signals,
            }
        )

    candidates = sorted(
        (b for b in badges if b["verdict"] == VERDICT_DIVERGE),
        key=lambda b: (-b["thin_score"], b["slide_id"] if b["slide_id"] is not None else 0),
    )
    counts = {VERDICT_DIVERGE: 0, VERDICT_SUBSTANTIAL: 0, VERDICT_BLAND: 0}
    for b in badges:
        counts[b["verdict"]] = counts.get(b["verdict"], 0) + 1

    return {
        "badges": badges,
        "divergence_candidates": [b["slide_id"] for b in candidates],
        "counts": counts,
    }
