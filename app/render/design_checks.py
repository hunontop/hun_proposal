# -*- coding: utf-8 -*-
from __future__ import annotations

import re

SCHEMA_VERSION = 1


MAX_TEXT_CHARS = 600
MIN_TEXT_CHARS = 90
MAX_BULLETS = 8

MAX_LINE_CHARS = 110


TITLE_OVERFLOW_CHARS = 40


_SECTION_RE = re.compile(
    r'<section\b(?P<attrs>[^>]*class="[^"]*\bslide\b[^"]*"[^>]*)>(?P<rest>.*?)</section>', re.S)
_SECTION_ID_RE = re.compile(r'id="slide-([^"]+)"')
_SLOT_RE = re.compile(r'class="dov-slot[ "]')
_SLOT_PH_RE = re.compile(r'class="dov-slot dov-slot--ph')
_TEXT_NODE_RE = re.compile(r'<(li|p|h1|h2|h3)\b[^>]*>(.*?)</\1>', re.S | re.I)
_TITLE_TEXT_RE = re.compile(r'<h[12] class="slide__title[^"]*">(.*?)</h[12]>', re.S)
_LI_RE = re.compile(r"<li\b", re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_DROP_RE = re.compile(r"<(script|style|svg)\b.*?</\1>", re.S | re.I)


_SLOT_BLOCK_RE = re.compile(r'<div class="dov-slot[ "].*?</div>', re.S)


def _plain(html: str) -> str:
    return re.sub(r"\s+", " ", _TAG_RE.sub(" ", _DROP_RE.sub(" ", html))).strip()


def _long_lines(section_html: str) -> int:
    n = 0
    for _, inner in _TEXT_NODE_RE.findall(_DROP_RE.sub(" ", section_html)):
        if len(_plain(inner)) > MAX_LINE_CHARS:
            n += 1
    return n


def measure_slide(section_html: str) -> dict:
    content = _SLOT_BLOCK_RE.sub(" ", section_html)
    chars = len(_plain(content))
    bullets = len(_LI_RE.findall(content))
    long_lines = _long_lines(content)
    slots = len(_SLOT_RE.findall(section_html))
    placeholder = len(_SLOT_PH_RE.findall(section_html))


    title_m = _TITLE_TEXT_RE.search(section_html)
    title_chars = len(_plain(title_m.group(1))) if title_m else 0

    flags: list[str] = []
    if chars > MAX_TEXT_CHARS:
        flags.append("density_over")
    elif chars < MIN_TEXT_CHARS:
        flags.append("density_under")
    if bullets > MAX_BULLETS:
        flags.append("bullets_over")
    if long_lines:
        flags.append("overflow_risk")
    if title_chars > TITLE_OVERFLOW_CHARS:
        flags.append("title_overflow_risk")
    if placeholder:
        flags.append("slot_placeholder")

    return {
        "text_chars": chars,
        "title_chars": title_chars,
        "bullets": bullets,
        "long_lines": long_lines,
        "image_slots": slots,
        "image_slots_placeholder": placeholder,
        "flags": flags,
    }


def compute_design_checks(html: str) -> dict:
    slides: list[dict] = []
    for i, m in enumerate(_SECTION_RE.finditer(html or ""), 1):
        sid = _SECTION_ID_RE.search(m.group("attrs"))
        row = {"slide_id": sid.group(1) if sid else str(i)}
        row.update(measure_slide(m.group("rest")))
        slides.append(row)

    total_slots = sum(s["image_slots"] for s in slides)
    placeholder = sum(s["image_slots_placeholder"] for s in slides)
    filled = total_slots - placeholder

    def _count(flag: str) -> int:
        return sum(1 for s in slides if flag in s["flags"])

    summary = {
        "slides": len(slides),
        "density_over": _count("density_over"),
        "density_under": _count("density_under"),
        "bullets_over": _count("bullets_over"),
        "overflow_risk": _count("overflow_risk"),
        "title_overflow_risk": _count("title_overflow_risk"),
        "image_slots": {
            "total": total_slots,
            "filled": filled,
            "placeholder": placeholder,

            "fulfillment": round(filled / total_slots, 3) if total_slots else None,
        },
    }
    flagged = summary["density_over"] + summary["density_under"] + \
        summary["bullets_over"] + summary["overflow_risk"] + summary["title_overflow_risk"] + placeholder


    if not slides:
        status = "unmeasured"
    elif flagged:
        status = "warn"
    else:
        status = "pass"

    return {
        "schema_version": SCHEMA_VERSION,
        "measured_from": "deck.html (마크업 실측 — 자기보고 아님)",
        "method": ("정적 파싱 휴리스틱. 브라우저 레이아웃(픽셀·폰트 메트릭) 미측정 → "
                   "overflow 는 확정이 아니라 위험 신호다. title_overflow_risk 는 "
                   "크롬 헤더(제목) 글자수만 별도로 보는 신호 — htmlgen auto-fit 발동점과 같은 값."),
        "thresholds": {
            "max_text_chars": MAX_TEXT_CHARS,
            "min_text_chars": MIN_TEXT_CHARS,
            "max_bullets": MAX_BULLETS,
            "max_line_chars": MAX_LINE_CHARS,
            "title_overflow_chars": TITLE_OVERFLOW_CHARS,
            "calibration": ("기존 덱 코퍼스(166 슬라이드) 분포의 바깥 경계 — 정상 덱은 걸리지 않는다. "
                            "이상치 탐지기이지 품질 판정기가 아니며, 사람 평가와 대조 전이다(N3-5). "
                            "title_overflow_chars는 코퍼스 교정치가 아니라 htmlgen auto-fit 임계 복제다."),
        },
        "summary": summary,
        "slides": slides,

        "status": status,
    }


def attach_browser_layer(checks: dict, probe: dict) -> dict:
    checks = dict(checks)
    checks["browser"] = probe
    b_status = probe.get("status")
    b_summary = dict(probe.get("summary") or {})
    b_summary["status"] = b_status
    summary = dict(checks.get("summary") or {})
    summary["browser"] = b_summary
    checks["summary"] = summary
    checks["method"] = (
        checks.get("method", "")
        + " | 브라우저 계층(browser): " + str(probe.get("method", "(없음)"))
    )
    if b_status == "warn" and checks.get("status") == "pass":
        checks["status"] = "warn"
    return checks
