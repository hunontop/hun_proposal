# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _compose():
    try:
        from . import compose
    except ImportError:
        import compose
    return compose


def _design_spec():
    try:
        from . import design_spec
    except ImportError:
        import design_spec
    return design_spec


def _knowledge_card_index() -> str:
    ds = _design_spec()
    root = ds._reference_images_root()
    if root is None:
        return "(디자인지식 색인 없음 - config knowledge.reference_images_root 미설정)"
    cards_dir = root / "cards" / "와이어프레임"
    if not cards_dir.is_dir():
        return "(디자인지식 색인 없음 - config knowledge.reference_images_root 미설정)"
    lines = ["## 디자인지식 카드 색인 (형태 원칙 - 와이어프레임 층 전용)"]
    for path in sorted(cards_dir.glob("*.md")):
        try:
            meta = ds._parse_card_md(path)
        except (OSError, UnicodeError):
            continue
        name = str(meta.get("name") or path.stem).strip()
        claim = str(meta.get("claim") or "").strip()
        lines.append(f"- {name}: {claim}")
    if len(lines) == 1:
        return "(디자인지식 색인 없음 - config knowledge.reference_images_root 미설정)"
    return "\n".join(lines)


_COMPARE_KIND = {
    "contrast_pair": "대조", "compare_table": "대조",
    "before_after": "흐름", "flow_arrow": "흐름", "loop_pair": "흐름",
    "part_of_whole": "구성",
}


FLOW_KINDS = {
    "build": "손장 — 바뀌어 가는 것·수치·원리가 주인공인 장. 도표 하나의 **끝 모습**으로 보여 준다",
    "walk": "칸 걷기 — 칸을 차례로 읽는 장(왼쪽→오른쪽·위→아래). 칸 경계가 또렷하고 결론은 따로 둔다",
    "reveal": "한 덩어리 — 표지·간지·선언 장. 글 한 덩어리만 남긴다",
    "still": "없음 — 사진 한 장·읽기만 하면 되는 장. 순서를 만들지 않는다",
}


def _check_flow(sid: str, flow: object, n_slots: int) -> "tuple[list[str], list[str]]":
    if not isinstance(flow, dict) or flow.get("kind") not in FLOW_KINDS:
        return [f"slide {sid}: flow.kind는 {'/'.join(FLOW_KINDS)} 중 하나여야 함"], []
    order = flow.get("order")
    if order is None:
        return [], []
    if (not isinstance(order, list) or not all(type(i) is int and 1 <= i <= n_slots for i in order)
            or len(set(order)) != len(order)):
        return [f"slide {sid}: flow.order는 겹치지 않는 슬롯 번호(1~{n_slots}) 배열이어야 함"], []
    if len(order) < n_slots:
        return [], [f"slide {sid}: flow.order에 빠진 슬롯이 있음({len(order)}/{n_slots}) — 읽는 순서가 끊긴다"]
    return [], []


def load(path: "str | Path") -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _slot_resolves(slot: dict, slide: dict) -> "dict | None":
    data = slot.get("data")
    if isinstance(data, dict) and data:
        return data
    binds = slot.get("binds")
    fields = slide.get("fields") or {}
    if binds == "*":
        return fields if fields else None
    if binds in ("body", "bullets") and not fields.get(binds):
        body = slide.get("body") or slide.get("bullets")
        return {"body": body} if body else None
    if binds:
        val = fields.get(binds)
        if isinstance(val, dict) and val:
            return val
        if val not in (None, "", [], {}):
            req = (_compose()._contracts()["pieces"].get(slot.get("piece") or "") or {}).get("requires") or []
            return {binds: val} if binds in req else {"body": val}
        if binds == "key_message" and str(slide.get("key_message") or "").strip():
            return {"body": slide["key_message"]}
    return None


def validate(wf: dict, deck: dict) -> dict:
    contracts = _compose()._contracts()
    frames, pieces = contracts["frames"], contracts["pieces"]
    presets = contracts.get("presets", {})
    errors: list[str] = []
    warnings: list[str] = []
    gaps: list[dict] = []
    deck_by_id = {str(s.get("slide_id")): s for s in deck.get("slides", [])}

    if not isinstance(wf.get("slides"), list) or not wf["slides"]:
        return {"errors": ["wireframe.slides가 비어 있음"], "warnings": [], "stats": {}, "catalog_gap": []}
    if not wf.get("selected_by"):
        errors.append("selected_by 없음 — 출처 표기 의무(결정 8 문법)")

    group_frames: dict[str, set] = {}
    frames_used: set = set()
    pieces_used: set = set()
    presets_used: set = set()
    combos: set = set()
    flows: dict[str, list[str]] = {}

    for ent in wf["slides"]:
        sid = str(ent.get("slide_id"))
        slide = deck_by_id.get(sid)
        if slide is None:
            errors.append(f"slide {sid}: deck.json에 없는 slide_id")
            continue
        knowledge_cards = ent.get("knowledge_cards")
        if knowledge_cards is not None:
            if not isinstance(knowledge_cards, list) or not all(
                isinstance(card, str) for card in knowledge_cards
            ):
                errors.append(
                    f"slide {sid}: knowledge_cards는 문자열 슬러그 리스트여야 함"
                )

        if ent.get("drawing_note") is not None and not isinstance(ent["drawing_note"], str):
            errors.append(f"slide {sid}: drawing_note는 글이어야 함")

        frame_id = ent.get("frame")
        slots_src = ent.get("slots")
        preset_id = ent.get("preset")
        if frame_id is None and preset_id is not None:

            pdef = presets.get(preset_id)
            if pdef is None:
                errors.append(f"slide {sid}: preset '{preset_id}' 미정의 — 없는 조합은 catalog_gap으로 선언하라")
                continue
            presets_used.add(preset_id)
            frame_id = pdef.get("frame")
            if not slots_src:
                slots_src = pdef.get("slots")
        if frame_id not in frames:
            errors.append(f"slide {sid}: frame '{frame_id}' 미정의 — 없는 형태는 catalog_gap으로 선언하라")
            continue
        frames_used.add(frame_id)
        slots = [s for s in (slots_src or []) if isinstance(s, dict)]
        if not slots:
            errors.append(f"slide {sid}: slots 없음")
            continue
        if ent.get("motion") is not None and not isinstance(ent.get("motion"), bool):
            warnings.append(f"slide {sid}: motion은 true/false여야 함 — 무시한다")
        if ent.get("flow") is not None:
            flow_errors, flow_warnings = _check_flow(sid, ent["flow"], len(slots))
            errors += flow_errors
            warnings += flow_warnings
            if not flow_errors:
                flows.setdefault(ent["flow"]["kind"], []).append(sid)
        kinds: set = set()
        filled = 0
        for slot in slots:
            pid = slot.get("piece")
            pdef = pieces.get(pid)
            if pdef is None:
                errors.append(f"slide {sid}: piece '{pid}' 미정의 — catalog_gap으로 선언하라")
                continue
            pieces_used.add(pid)
            combos.add(f"{frame_id}×{pid}")
            if pid in _COMPARE_KIND:
                kinds.add(_COMPARE_KIND[pid])
            data = _slot_resolves(slot, slide)
            if data is None:
                warnings.append(f"slide {sid}: piece '{pid}' 슬롯 데이터 미해석(렌더에서 제외됨)")
                continue
            filled += 1
            missing = [k for k in pdef.get("requires", []) if data.get(k) in (None, "", [], {})]
            if missing:
                warnings.append(f"slide {sid}: '{pid}' 필수 필드 누락 {missing} — 렌더가 검토요망 표면화")
        if len(kinds) > 1:
            warnings.append(f"slide {sid}: 비교 유형 혼합 {sorted(kinds)} (R1 위반 — 한 장 한 유형)")
        if filled == 0:
            warnings.append(f"slide {sid}: 유효 슬롯 0 (전면 검토요망으로 렌더됨)")
        group = ent.get("layout_group")
        if group:
            group_frames.setdefault(group, set())
            if frame_id not in group_frames[group] and group_frames[group] and not ent.get("variation_reason"):
                warnings.append(
                    f"slide {sid}: layout_group '{group}' 내 frame 변주({sorted(group_frames[group])[0]}→{frame_id})에 "
                    "variation_reason 없음 (무사유 변주=AI티 신호)"
                )
            group_frames[group].add(frame_id)
        for g in ent.get("catalog_gap") or []:
            gaps.append({"slide_id": sid, "wanted": g})

    limit = max(2, len(wf["slides"]) // 10)
    if len(flows.get("build", [])) > limit:
        warnings.append(f"flow=build {len(flows['build'])}장 — {limit}장까지 권고(강의 덱 기준 한 교시 한두 장). "
                        "움직임이 곧 메시지인 장만 남기고 나머지는 walk로")
    stats = {
        "slides_in_wireframe": len(wf["slides"]),
        "slides_in_deck": len(deck_by_id),
        "frames_used": sorted(frames_used),
        "pieces_used": sorted(pieces_used),
        "presets_used": sorted(presets_used),
        "unique_combos": len(combos),
        "layout_groups": {g: sorted(f) for g, f in group_frames.items()},
    }
    if flows:
        stats["flows"] = flows
    return {"errors": errors, "warnings": warnings, "stats": stats, "catalog_gap": gaps}


_MERGE_KEYS = ("frame", "preset", "rendition", "layout_group", "variation_reason", "slots", "message_type", "principles", "flow",
               "motion")


OWN_SHAPE = ("cover_slide", "closing_thanks", "section_divider")


def own_shape(slide: dict) -> bool:
    f = slide.get("fields") if isinstance(slide.get("fields"), dict) else {}
    return str(slide.get("template_id") or "") in OWN_SHAPE or bool(f.get("statement"))


def merge_into_deck(deck: dict, wf: dict, base: "dict | None" = None) -> int:
    deck_by_id = {str(s.get("slide_id")): s for s in deck.get("slides", [])}
    before = {str(s.get("slide_id")): s for s in (base or {}).get("slides", []) if isinstance(s, dict)}
    for sid, slide in deck_by_id.items():
        if "wireframe_selected_by" not in slide:
            continue
        for k in (*_MERGE_KEYS, "wireframe_selected_by"):
            slide.pop(k, None)
            if k in before.get(sid, {}):
                slide[k] = before[sid][k]
    applied = 0
    for ent in wf.get("slides", []):
        slide = deck_by_id.get(str(ent.get("slide_id")))
        if slide is None or own_shape(slide):
            continue
        for k in _MERGE_KEYS:
            if ent.get(k) is not None:
                slide[k] = ent[k]
        slide["wireframe_selected_by"] = wf.get("selected_by")
        applied += 1
    return applied


def gating_block(wf: dict, validation: dict) -> dict:
    wf_slides = [ent for ent in wf.get("slides", []) if isinstance(ent, dict)]
    cards: set[str] = set()
    slides_with_cards = 0
    for ent in wf_slides:
        raw = ent.get("knowledge_cards")
        if not isinstance(raw, list):
            continue
        cited = {card.strip() for card in raw if isinstance(card, str) and card.strip()}
        if cited:
            slides_with_cards += 1
            cards.update(cited)
    return {
        "schema_version": 1,
        "selected_by": wf.get("selected_by"),
        "stats": validation.get("stats") or {},
        "rule_warnings": validation.get("warnings") or [],
        "catalog_gap": validation.get("catalog_gap") or [],
        "applied_knowledge": {
            "cards": sorted(cards),
            "slides_with_cards": slides_with_cards,
            "slides_total": len(wf_slides),
        },
        "slides": [
            {"slide_id": str(e.get("slide_id")), "message_type": e.get("message_type"),
             "frame": e.get("frame"), "rendition": e.get("rendition") or "boxed",
             "layout_group": e.get("layout_group"), "variation_reason": e.get("variation_reason"),
             "pieces": [s.get("piece") for s in (e.get("slots") or []) if isinstance(s, dict)],
             "principles": e.get("principles") or [],
             **({"flow": e["flow"]} if e.get("flow") else {})}
            for e in wf.get("slides", [])
        ],
    }


def _vocab_summary() -> str:
    contracts = _compose()._contracts()
    lines = ["### frame (골격 — 콘텐츠 영역 슬롯 분할)"]
    for f in contracts["frames"].values():
        lines.append(f"- `{f['id']}`: {f.get('label', '')} — {f.get('use', '')}")
    lines.append("")
    lines.append("### piece (조각 — 원전 원칙의 원자 표현. source가 결정 근거다)")
    for p in contracts["pieces"].values():
        req = ", ".join(p.get("requires", []))
        lines.append(f"- `{p['id']}` [{p.get('group', '')}] requires({req}) — {p.get('source', '')}")
    return "\n".join(lines)


def _preset_summary() -> str:
    contracts = _compose()._contracts()
    lines = ["### preset (의무 규범 조합 — 그대로 쓰거나 해체 가능, 특권 없음)"]
    for p in contracts.get("presets", {}).values():
        lines.append(f"- `{p['id']}` [{p.get('frame', '')}]: {p.get('label', '')} — {p.get('source', '')}")
    return "\n".join(lines)


def _rules_summary() -> str:
    pieces_path = _compose()._CONTRACT_DIR / "pieces.json"
    rules = json.loads(pieces_path.read_text(encoding="utf-8")).get("rules", {})
    return "\n".join(f"- **{k}**: {v}" for k, v in rules.items())


_SCHEMA_EXAMPLE = """{
  "schema_version": 1,
  "selected_by": "llm:<모델/세션 식별을 여기에>",
  "knowledge_used": {"cards": ["반영한 지식 카드 슬러그", "..."],
                      "web": [{"url": "https://...", "purpose": "용도 한 줄"}]},
  "slides": [
    {"slide_id": "7", "message_type": "비교",
     "frame": "split_v", "rendition": "boxed",
     "layout_group": "axis1-evidence", "variation_reason": null,
     "slots": [
       {"piece": "before_after", "size": "half",
        "data": {"metrics": ["지표"], "before": ["45"], "after": ["80"]}},
       {"piece": "text_block", "size": "half", "binds": "interpretation", "title": "해석"}
     ],
     "flow": {"kind": "walk", "order": [1, 2], "why": "전 → 후 → 해석 순으로 읽는다"},
     "principles": ["2-5"], "knowledge_cards": ["<카드 name>"],
     "drawing_note": "왼쪽의 낮은 막대와 오른쪽의 높은 막대가 먼저 보이게 하고, 해석 칸은 작고 조용하게 둔다.",
     "notes": null, "catalog_gap": []}
  ]
}"""


def _body_only_lines(slide: dict) -> list[str]:
    body = slide.get("body") or slide.get("bullets") or []
    if isinstance(body, str):
        body = [body]
    blob = json.dumps(slide.get("fields") or {}, ensure_ascii=False)
    return [str(b) for b in body if str(b).strip() and str(b).strip() not in blob]


def build_prompt(deck: dict, message_map: "dict | None" = None, *,
                  run: "str | None" = None, profile: "str | None" = None,
                  layout_notes: "dict[str, str] | None" = None) -> str:
    parts = [
        "# 와이어프레임 결정 — [3] 장 수준 형태 결정 (무채·내용 불변)",
        "",
        "너는 와이어프레임 결정기다. 아래 **동결된 내용**을 읽고 장별 메시지 유형",
        "(수치/비교/구조/성과/서사)을 판별한 뒤, 원전 표현원칙(각 piece의 source)에 따라",
        "frame×piece를 결정해 wireframe.json을 작성하라.",
        "",
        "## 절대 규칙",
        "- **내용을 바꾸지 마라.** 텍스트·수치의 생성·삭제·수정 금지 — binds로 기존 필드를",
        "  가리키거나, 기존 필드 값을 재배열한 data만 허용(요약·창작 금지).",
        "- 형태 선택의 근거는 **메시지 유형→원전 원칙**이다.",
        "- 원하는 형태가 어휘에 없으면 **지어내지 말고 catalog_gap에 선언**하라.",
        "- 같은 역할 그룹은 layout_group으로 묶고 같은 frame을 써라. 의도적 변주만",
        "  variation_reason과 함께 허용.",
        "- AI티(장식·정렬)는 네 소관이 아니다 — [4] 테마 공정 몫. 너는 형태 선택만 한다.",
        "- 장별 frame×piece 결정에 적용한 카드를 `knowledge_cards`로 인용하라(적용 없으면 생략).",
        "  원칙과 어긋난 결정은 그 이유를 notes에 남겨라.",
        "- 장마다 `drawing_note`에 **어떻게 그리면 좋은지** 1~3문장으로 적어라(무엇이 먼저 보이고, 어떤 삽화·아이콘이 어울리는지).",
        "  이 장의 내용과 배치만 보고 쓴다(카드는 배치를 고를 때 쓴다). 화면에 들어갈 글·색·배경은 적지 않는다. 표지·간지·목차는 생략한다.",
        "",
        "## 전개 꼴 `flow` — 장마다 하나",
        "형태보다 **이 장이 어떤 순서로 읽히는가**를 먼저 정하라. 고르는 순서 = build 후보 → walk → 나머지.",
        *[f"- `{k}`: {v}" for k, v in FLOW_KINDS.items()],
        "- build는 움직임이 곧 메시지인 장에만 쓴다(10장에 한 장꼴). 수치가 있다는 이유만으로 고르지 않는다.",
        "- walk는 `order`에 읽는 순서를 slots 번호(1부터)로 적는다. 결론 조각은 맨 뒤다(움직이는 덱이 쓴다).",
        "- 순서·번호·화살표 글자를 새로 만들지 않는다(내용 불변).",
        "",
        "## 칸 제목 `title`(선택) — 칸 위에 얹는 짧은 이름표",
        "- 상자 위 제목 탭이 필요할 때만 slot에 `title`을 적는다. **그 장의 글에 이미 있는 말**만 쓴다(새 내용 금지).",
        "- 적지 않으면 이름표가 없다(엔진이 「산출물」 같은 말을 대신 붙이지 않는다).",
        "- size가 `footer`인 셋째 칸은 어느 골격에서나 아래 전폭으로 놓인다.",
        "",
        "## 조합 규칙 (검증기가 표면화한다)",
        _rules_summary(),
        "",
        "## 어휘 (이 밖의 frame/piece id는 계약 위반)",
        _vocab_summary(),
        "",
        _preset_summary(),
        "",
        _knowledge_card_index(),
        "",
        "## 출력 스키마 (wireframe.json — run 루트에 저장)",
        "```json", _SCHEMA_EXAMPLE, "```",
        "",
        "## 동결된 내용 (deck.json 발췌 — slide_id·role·title·key_message·fields)",
    ]
    for s in deck.get("slides", []):
        if own_shape(s):
            parts.append(f"### slide {s.get('slide_id')} — 전용 모양으로 그린다(배치를 적지 않는다): {s.get('title')}")
            continue
        parts.append(f"### slide {s.get('slide_id')} — role={s.get('role')} · 현행 template={s.get('template_id')}")
        parts.append(f"제목: {s.get('title')}")
        if s.get("key_message"):
            parts.append(f"키메시지: {s.get('key_message')}")
        parts.append("fields:")
        parts.append("```json")
        parts.append(json.dumps(s.get("fields") or {}, ensure_ascii=False, indent=1))
        parts.append("```")

        only_body = _body_only_lines(s)
        if only_body:
            parts.append("본문에만 있는 글(fields에 없음 — 칸에 담으려면 `binds: \"body\"`, 안 담으면 발표자 노트로 간다):")
            parts += [f"- {x}" for x in only_body]


        if s.get("emphasis") == "hero":
            parts.append(
                "**디자인 강조(emphasis=hero) 장** — hero_body 등 강조 계열 골격을 권장한다"
                "(A5에서 사람이 확정한 구조 결정, 축B — 밋밋 보완과 다르다)."
            )


        if s.get("form_intent"):
            parts.append(
                f"형태 의도(form_intent — 스토리라인 작성자/생성기 기입): {s['form_intent']} "
                "— 원전 원칙과 대조해 판단하라(권장이지 강제가 아님. 근거 없이 그대로 베끼지 말 것)."
            )
        note = (layout_notes or {}).get(str(s.get("slide_id")))
        if note:
            parts.append(note)
    if message_map:
        parts += ["", "## message_map (전략 축 — layout_group 힌트)",
                  "```json", json.dumps(message_map, ensure_ascii=False, indent=1), "```"]
    if run is not None:
        import sys as _sys
        scripts_dir = Path(__file__).resolve().parents[2] / "proposal_system" / "scripts"
        if str(scripts_dir) not in _sys.path:
            _sys.path.insert(0, str(scripts_dir))
        import knowledge_ledger
        parts += ["", knowledge_ledger.handoff_block(run, "wireframe", profile)]
    return "\n".join(parts)
