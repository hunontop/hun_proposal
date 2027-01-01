# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Any


STEPS: dict[str, list[tuple[str, str, str, str, list[tuple[str, str]]]]] = {
    "04": [
        ("our_files", "자료 올리기", "human", "ourSec", [("cp", "our_files")]),
        ("our_questions", "모자란 것 질문 만들기", "agent", "ourSec", [("stage", "our_questions_bundle"), ("in", "questions.json")]),
        ("our_answers", "질문에 답하기", "human", "ourSec", [("cp", "our_answers")]),
        ("eligibility", "참가 자격이 없을 때 정하기", "human", "ourSec", [("await", "eligibility")]),
        ("message_map", "핵심 주장(메시지맵)", "agent", "statusSec", [("stage", "message_map_bundle"), ("stage", "message_map"), ("in", "message_map.json")]),
        ("skeleton", "「슬라이드 구성」 검토", "human", "skelSec", [("stage", "skeleton"), ("stage", "skeleton_refresh"), ("cp", "skeleton_review")]),
        ("storyline", "슬라이드마다 글", "agent", "statusSec", [("stage", "storyline_bundle"), ("in", "storyline.json"), ("stage", "render")]),
    ],
    "05": [
        ("claims_fix", "단정한 문장의 근거 찾기", "agent", "volSec", [("stage", "claims_fix")]),
        ("slide_text", "슬라이드 구조로 바꾸기", "agent", "volSec", [("stage", "slide_text_bundle"), ("stage", "slide_text"), ("stage", "slide_text_check"), ("in", "slide_text")]),
        ("text_look", "제목과 본문 맞는지 보기", "agent", "volSec", [("stage", "text_look")]),
        ("volume", "분량 조정", "agent", "volSec", [("stage", "volume_adjust"), ("in", "분량 조정")]),
        ("review", "검토 의견", "agent", "revSec", [("stage", "review_run"), ("in", "review_result"), ("in", "검토 의견")]),
        ("decision", "내용 확인", "human", "deckSec", [("cp", "decision"), ("stage", "review_resolve")]),
    ],
    "06": [
        ("refs_in", "06 시작 정하기", "human", "lookSec", [("cp", "refs_in")]),
        ("statement", "키 메시지 슬라이드 넣기", "engine", "stSec", [("stage", "statement_insert")]),
        ("ref_suggest", "레퍼런스 쓰임새 추천", "agent", "lookSec", [("in", "ref_suggest.json"), ("stage", "wireframe_bundle")]),
        ("ref_table", "레퍼런스 표 확정", "human", "lookSec", [("await", "ref_table")]),
        ("structure_read", "쪽 구조 읽기", "agent", "structSec", [("in", "page_structure.json")]),
        ("structure_pick", "부제 줄·쪽 역할 고르기", "human", "structSec", [("await", "structure")]),
        ("ref_board_make", "「레퍼런스 배정표」 만들기", "agent", "sfSec", []),
        ("ref_board", "「슬라이드별 제작 방식」 고르기", "human", "sfSec", [("await", "ref_board"), ("await", "slide_form")]),
        ("wireframe", "「슬라이드 배치」 짜기", "agent", "sfSec", [("in", "wireframe.json"), ("stage", "wireframe_apply")]),
        ("wireframe_review", "「슬라이드 배치」 확인", "human", "deckSec", [("cp", "wireframe_review")]),
    ],
    "07": [
        ("materials", "테마 재료 묶기", "engine", "themeSec", [("stage", "design_brief"), ("stage", "design_contract")]),
        ("theme_plan_read", "테마 구성 제안", "agent", "themeSec", [("in", "theme_plan.json")]),
        ("theme_plan_pick", "테마 구성 정하기", "human", "themeSec", [("await", "theme_plan")]),
        ("master", "테마 적용안 만들기", "agent", "themeSec", [("in", "master_design.json"), ("in", "theme.css")]),
        ("key_message", "핵심 문장 모양 고르기", "human", "themeSec", [("await", "key_message")]),
        ("self_check", "에이전트 자기 대조", "agent", "themeSec", [("in", "self_check.json")]),
        ("ref_check", "레퍼런스와 다른 것 정하기", "human", "themeSec", [("await", "ref_check_07")]),
        ("theme_confirm", "테마 확정", "human", "themeSec", [("cp", "theme_confirm")]),
    ],
    "08": [
        ("prompts", "이미지 프롬프트 묶기", "engine", "promptSec", [("stage", "imagedeck_bundle")]),
        ("trial_make", "한 장 먼저 그리기", "agent", "trialSec", []),
        ("trial", "먼저 그린 한 장 보기", "human", "trialSec", [("await", "trial")]),
        ("underlay", "「배치 가안」 짜기", "agent", "promptSec", [("stage", "imagedeck_drawn"), ("in", "drawn_prompts")]),
        ("prompt_ack", "프롬프트·레퍼런스 확인", "human", "promptSec", [("cp", "imagedeck_prompt_ack")]),
    ],
    "11": [
        ("ref_check_agent", "맞춤 슬라이드 레퍼런스 대조", "agent", "slidesSec", [("in", "ref_check.json")]),
        ("ref_check", "레퍼런스와 다른 것 정하기", "human", "slidesSec", [("await", "ref_check_11")]),
        ("image_look", "그린 이미지 살펴보기", "agent", "slidesSec", [("stage", "image_look"), ("in", "image_look.json")]),
        ("slides_ack", "슬라이드마다 판정", "human", "slidesSec", [("cp", "imagedeck_ack")]),
    ],
    "12": [
        ("compose", "완성 덱 조립", "engine", "statusSec", [("stage", "imagedeck_compose"), ("stage", "stage9_apply")]),
        ("design", "완성 덱 승인", "human", "deckSec", [("cp", "design")]),
    ],
    "13": [
        ("edit_pick", "고칠 수 있게 할 슬라이드 고르기", "human", "pptxSec", []),
        ("edit_agent", "이미지를 보고 HTML로 옮기기", "agent", "pptxSec", [("in", "editable_pptx/prompt.md")]),
        ("edit_build", "PPT 글상자·도형으로 바꾸기", "engine", "pptxSec", [("stage", "editable_pptx_build")]),
        ("edit_review", "옮긴 결과 확인", "human", "pptxSec", [("await", "editable_review")]),
        ("ship", "PPTX 만들기", "engine", "pptxSec", [("stage", "approve")]),
    ],
}
WHO = {"human": "사람", "agent": "AI", "engine": "진행 버튼"}


def _hit(rule: tuple[str, str], nxt: dict[str, Any]) -> bool:
    kind, val = rule
    if kind == "cp":
        return nxt.get("kind") == "checkpoint" and nxt.get("checkpoint") == val
    if kind == "await":
        return nxt.get("awaiting_human") == val
    if kind == "stage":
        return nxt.get("stage") == val or nxt.get("for_stage") == val and nxt.get("kind") == "command"
    if kind == "in":
        return val in str(nxt.get("command") or "") or (nxt.get("kind") == "llm" and val in str(nxt.get("why") or "")[:160])
    return False


def find(stage: "str | None", nxt: dict[str, Any]) -> "str | None":
    steps = STEPS.get(stage or "")
    if not steps or not isinstance(nxt, dict):
        return None
    if nxt.get("substep") in {s[0] for s in steps}:
        return nxt["substep"]
    for kinds in (("cp", "await"), ("stage",), ("in",)):
        for key, _l, _w, _s, rules in steps:
            if any(r[0] in kinds and _hit(r, nxt) for r in rules):
                return key
    return None


def view(stage: "str | None", nxt: dict[str, Any]) -> "dict | None":
    steps = STEPS.get(stage or "")
    if not steps:
        return None
    cur = find(stage, nxt)
    idx = next((i for i, s in enumerate(steps) if s[0] == cur), None)
    items = []
    for i, (key, label, who, sec, _r) in enumerate(steps):
        state = "later" if idx is None else ("done" if i < idx else "now" if i == idx else "later")
        items.append({"key": key, "label": label, "who": who, "who_label": WHO[who], "sec": sec, "state": state})
    return {"stage": stage, "current": cur, "items": items}
