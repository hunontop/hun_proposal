# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

MODE_FILE = "run_mode.json"
LOG_FILE = "auto_log.json"
MODES = {"auto": "자동 모드", "advanced": "고급 모드"}
STAGE = "auto_decide"
STOPS = ("our_files", "our_answers", "eligibility", "decision", "theme_confirm", "trial", "editable_review")
WHAT = {"research": ("03", "발주처 조사"), "skeleton_review": ("04", "슬라이드 구성"), "refs_in": ("06", "덱 제작 방식 · 키 메시지 슬라이드"),
        "ref_table": ("06", "레퍼런스 쓰임"), "structure": ("06", "쪽 구조"), "slide_form": ("06", "슬라이드별 제작 방식"),
        "ref_board": ("06", "슬라이드별 배치"), "wireframe_review": ("06", "배치 확인"), "design_refs": ("07", "디자인 레퍼런스"),
        "theme_plan": ("07", "테마 구성"), "key_message": ("07", "핵심 문장 모양"), "ref_check_07": ("07", "레퍼런스와 다른 것"),
        "imagedeck_prompt_ack": ("08", "이미지 프롬프트"), "ref_check_11": ("11", "맞춤 슬라이드 — 레퍼런스와 다른 것"),
        "imagedeck_ack": ("11", "이미지 확인"), "design": ("12", "완성 덱 조립")}

BACK = {"skeleton_review": "skeleton_review", "refs_in": "refs_in", "ref_table": "refs_in", "structure": "refs_in", "slide_form": "refs_in", "ref_board": "refs_in",
        "theme_plan": "wireframe_review", "key_message": "theme_confirm"}


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write(p: Path, doc: Any) -> None:
    Path(p).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def load(run: Path) -> dict:
    d = _json(Path(run) / MODE_FILE)
    return d if isinstance(d, dict) and d.get("mode") in MODES else {}


def on(run: "Path | None") -> bool:
    return run is not None and load(run).get("mode") == "auto"


def set_mode(run: Path, mode: str, by: str = "dashboard", manual: "list[str] | None" = None) -> dict:
    if mode not in MODES:
        raise ValueError("모드는 자동(auto) 또는 고급(advanced)")
    old = load(run)
    doc = {"_note": "사람이 고른 진행 모드 — 에이전트가 대신 바꾸지 않는다.", "mode": mode, "by": by, "at": _now(),
           "manual": sorted(set(manual if manual is not None else old.get("manual") or [])), "retry_at": old.get("retry_at")}
    _write(Path(run) / MODE_FILE, doc)
    return doc


def retry(run: Path) -> None:
    doc = load(run) or {"mode": "auto"}
    _write(Path(run) / MODE_FILE, {**doc, "retry_at": _now()})
    lg = _log(run)
    lg["tries"], lg["same"], lg["failed"] = {}, {}, {}
    _write(Path(run) / LOG_FILE, lg)


def _log(run: Path) -> dict:
    d = _json(Path(run) / LOG_FILE)
    d = d if isinstance(d, dict) else {}
    return {"_note": "엔진 기록 — 자동 모드가 추천대로 정한 것(사람이 고른 것이 아니다).", "items": d.get("items") or [], "tries": d.get("tries") or {},
            "failed": d.get("failed") or {}, "same": d.get("same") or {}}


def note(run: Path, key: str, value: str, basis: str) -> None:
    lg = _log(run)
    st, what = WHAT.get(key, ("", key))
    lg["items"] = [i for i in lg["items"] if i.get("key") != key] + [{"key": key, "stage": st, "what": what, "value": value, "basis": basis, "at": _now()}]
    lg["failed"].pop(key, None)
    _write(Path(run) / LOG_FILE, lg)


def fail(run: Path, key: str, why: str) -> None:
    lg = _log(run)
    lg["failed"][key] = why
    _write(Path(run) / LOG_FILE, lg)


def mark_try(run: Path, key: str) -> None:
    lg = _log(run)
    lg["tries"].setdefault(key, _now())
    _write(Path(run) / LOG_FILE, lg)


def _sig(step: dict) -> str:
    return f"{step.get('for_stage')}|{str(step.get('why') or '')[:300]}"


def count_same(run: Path, step: dict) -> None:
    lg, s = _log(run), _sig(step)
    lg["same"] = {"sig": s, "n": (lg["same"].get("n", 0) + 1) if lg["same"].get("sig") == s else 1}
    _write(Path(run) / LOG_FILE, lg)


SAME_MAX = 4


def _image_rows(run: Path) -> list[dict]:
    import imagedeck, km_draw
    man = _json(Path(run) / imagedeck.MANIFEST_NAME) or {}
    out = []
    for s in man.get("slides") or []:
        if isinstance(s, dict) and s.get("render") not in ("html", "html_form") and s.get("out_name"):
            png = Path(run) / imagedeck.SLIDES_DIR / s["out_name"]
            out.append({"n": str(s.get("n")), "png": png, "info": km_draw.info(run, png) if png.is_file() else None})
    return out


def trouble(run: Path, key: str) -> list[str]:
    run = Path(run)
    out: list[str] = []
    if key == "wireframe_review":
        rows = (((_json(run / "gating_report.json") or {}).get("design_checks") or {}).get("browser") or {}).get("slides") or []
        over = [str(r.get("slide_id")) for r in rows if {"overflow_measured", "overflow_measured_x"} & set(r.get("flags") or [])]
        if over:
            out.append(f"{', '.join(over)}장의 글이 화면이나 상자 밖으로 넘칩니다")
    elif key == "imagedeck_ack":
        try:
            import gates
            sig = gates.signal(run, "imagedeck_ack")
            if sig.get("available") and sig.get("bad"):
                out += [str(r) for r in sig.get("reasons") or []]
        except Exception:
            pass
        import image_look
        out += image_look.trouble(run)
        seen = {r["n"] for r in image_look.rows(run) if r["entry"]}
        for r in _image_rows(run):
            miss = (r["info"] or {}).get("missing") or []
            if miss and r["n"] not in seen:
                out.append(f"{r['n']}장 이미지에서 글 {len(miss)}개를 찾지 못했습니다: " + " / ".join(str(x)[:24] for x in miss[:3]))
    return out


def _changed_after(run: Path, key: str, at: str) -> bool:
    try:
        t = dt.datetime.fromisoformat(at).timestamp()
    except (TypeError, ValueError):
        return False
    files = [Path(run) / "deck.html"] if key == "wireframe_review" else [r["png"] for r in _image_rows(run)]
    return any(f.is_file() and f.stat().st_mtime > t + 1 for f in files)


def _produce_stuck(run: Path) -> dict[str, str]:
    import imagedeck
    bad = imagedeck.produce_failures(run)
    log = Path(run) / imagedeck.PRODUCE_LOG
    at = load(run).get("retry_at")
    if bad and at and log.is_file():
        try:
            if log.stat().st_mtime <= dt.datetime.fromisoformat(at).timestamp():
                return {}
        except ValueError:
            pass
    return bad


def _key(step: dict) -> "str | None":
    if step.get("awaiting_human"):
        return str(step["awaiting_human"])
    return str(step.get("checkpoint")) if step.get("kind") == "checkpoint" else None


def _folder(step: dict) -> "str | None":
    try:
        import journey_folders
        return journey_folders._current_folder_key({"next": step})
    except Exception:
        return None


def wrap(run: Path, step: dict, rid: str, py: str) -> dict:
    if not isinstance(step, dict) or not on(run):
        return step
    run, key, lg = Path(run), _key(step), _log(run)
    if key is None and step.get("kind") == "llm" and step.get("for_stage") == "wireframe_apply" and "wireframe.json" in str(step.get("command") or ""):
        import slide_form
        if slide_form.load(run) is None and slide_form.view(run) and "slide_form" not in lg["failed"]:
            key = "slide_form"
    if key is None:
        if step.get("kind") == "llm" and lg["same"].get("n", 0) >= SAME_MAX and lg["same"].get("sig") == _sig(step):
            t = f"AI가 같은 일을 {lg['same']['n']}번 했지만 넘어가지 못했습니다 — {' '.join(str(step.get('why') or '').replace('「에이전트 차례」 ', '').split())[:200]}"
            return {**step, "awaiting_human": "auto_trouble", "trouble": [t], "substep": None, "why": "「사람 차례」 자동 진행을 멈췄다 — " + t}
        if step.get("for_stage") == "imagedeck_produce" and step.get("kind") == "llm":
            bad = _produce_stuck(run)
            if bad:
                why = [f"{n}장을 그리지 못했습니다 — {w}" for n, w in bad.items()]
                return {**step, "awaiting_human": "auto_trouble", "trouble": why, "substep": None,
                        "why": "「사람 차례」 자동 진행을 멈췄다 — " + " · ".join(why) + ". 사람이 화면에서 다시 시도하거나 고급 모드로 바꾼다.",
                        "command": f"run 화면 /run/{rid} 에서 정하기 (실행 명령 아님)"}
        return step
    if key in STOPS or key in (load(run).get("manual") or []) or key not in WHAT:
        return step
    if key in lg["failed"]:
        return {**step, "trouble": [f"「{WHAT[key][1]}」 — 자동으로 정하지 못했습니다: {lg['failed'][key]}"]}
    if key == "key_message" and (run / "master_design.json").is_file():
        import key_message
        if key_message.ai_form(run) is None and not lg["tries"].get("key_message"):
            return {"kind": "llm", "handoff": step.get("handoff") or "direct", "for_stage": "design_contract", "auto_try": "key_message",
                    "why": "「에이전트 차례」 master_design.json에 핵심 문장 줄 추천(`key_message` — form·where·shape·from)이 없다. master_design_prompt.md의 「핵심 문장 줄」대로 적고 go.",
                    "command": f"{run / 'master_design.json'} 에 key_message를 적어 저장 → {py} go --run {rid}"}
    import pipeline_state
    ack = pipeline_state.read_ack(run, key)
    if ack is not None and pipeline_state.is_stale(run, key, ack["at"]) is None:
        if key == "imagedeck_ack" or trouble(run, key):
            return step
    elif key == "imagedeck_ack":
        import image_look
        look_ = image_look.step(run, rid, py)
        if look_:
            return look_
    bad = trouble(run, key)
    if bad:
        at = lg["tries"].get(key)
        if not at or not _changed_after(run, key, at):
            fix = (f"wireframe.json이나 그 장의 글을 고쳐(뜻은 그대로) 넘치지 않게 하고 go" if key == "wireframe_review" else
                   f"그 장만 다시 그리고(`{py} imagedeck --run {rid} --produce --redo --only <장>`) go")
            return {"kind": "llm", "handoff": "direct", "for_stage": "wireframe_apply" if key == "wireframe_review" else "imagedeck_produce",
                    "folder": _folder(step), "auto_try": key, "why": "「에이전트 차례」 자동 모드 점검에서 문제가 나왔다 — " + " · ".join(bad) + f". {fix}. 한 번만 고친다.",
                    "command": f"고친 뒤 {py} go --run {rid}"}
        return {**step, "trouble": bad, "why": "자동 진행을 멈췄다 — " + " · ".join(bad) + ". " + str(step.get("why") or "")}
    st, what = WHAT[key]
    return {"kind": "command", "stage": STAGE, "auto_key": key, "folder": _folder(step) or st, "command": f"{py} go --run {rid}",
            "why": f"자동 모드 — 「{what}」: AI 추천대로 정하고 이어 간다."}


def decide(run: Path, key: str) -> str:
    run = Path(run)
    value, basis = _DECIDE[key](run) if key in _DECIDE else _gate(run, key)
    note(run, key, value, basis)
    return value


def _clear(run: Path, gate: str) -> None:
    import pipeline_state
    pipeline_state.clear_checkpoint(run, gate)


def _gate(run: Path, key: str) -> "tuple[str, str]":
    _clear(run, key)
    if key == "wireframe_review":
        return "글 넘침 없음", "자동 점검"
    if key == "imagedeck_ack":
        import image_look
        n, ask = len(_image_rows(run)), image_look.asks(run)
        return (f"이미지 {n}장을 에이전트가 한 장씩 봄" + (f" — 사람이 볼 것 {len(ask)}건" if ask else " — 문제 없음"), "살필 것" if ask else "에이전트 확인")
    if key == "skeleton_review":
        import talk
        v = talk.view(run)
        if v:
            o = next(x for x in v["options"] if x["key"] == v["current"])
            return f"{o['label']} {o['slides']}장", "AI 추천" if o["recommended"] else "사람이 고름"
    return {"research": "조사 없이 진행", "skeleton_review": "AI가 짠 구성 그대로", "design_refs": "참고 자료 없이", "imagedeck_prompt_ack": "묶은 그대로",
            "design": "웹 덱까지 만듦(사람 확인 전)"}.get(key, "그대로"), "기본값"


def _refs_in(run: Path) -> "tuple[str, str]":
    import deck_form, volume
    recs = {r["n"]: True for r in volume.statement_rows(run) if r["rec"] and not r["frame"]}
    if recs and not (run / volume.STATEMENT_FILE).is_file():
        volume.save_statements(run, dict(list(recs.items())[:volume.STATEMENT_MAX]), by="auto")
    on_ = [k for k, v in volume.load_statements(run).items() if v]
    allow = deck_form.allowed(run)
    _clear(run, "refs_in")
    return (" · ".join(deck_form.ALLOW[k] for k in deck_form.ALLOW if allow.get(k)) + " 사용 · 키 메시지 슬라이드 "
            + (f"{', '.join(on_)}장 앞에 넣음" if on_ else "없음")), "AI 추천" if on_ else "기본값"


def _ref_table(run: Path) -> "tuple[str, str]":
    import pipeline_state, ref_table
    stage = next((s for s in ("06", "07", "08") if ref_table.waiting(run, ref_table.STAGE_USES[s]) == "confirm"), "06")
    uses = ref_table.STAGE_USES[stage]
    picks = [{"name": r["name"], "page": r["page"], "use": u} for r in ref_table.rows(run) for u in uses if r["cells"].get(u) == "rec"]
    got = ref_table.confirm(run, uses, picks)
    if got["errors"] and not got["added"]:
        raise ValueError("; ".join(got["errors"][:2]))
    return f"{len(got['added'])}곳에 씀" + (f" · {len(got['errors'])}곳은 넣지 못함" if got["errors"] else ""), "AI 추천"


def _structure(run: Path) -> "tuple[str, str]":
    import page_structure
    doc = page_structure.load(run) or {}
    sub = doc.get("subtitle") if isinstance(doc.get("subtitle"), dict) else {}
    rec = sub.get("recommend") or doc.get("subtitle_recommend")
    c = rec if rec in page_structure.CHOICES else "keep"
    page_structure.save_pick(run, c, by="auto")
    return "부제 줄 빼기" if c == "drop" else "부제 줄 남기기", "AI 추천" if rec in page_structure.CHOICES else "기본값"


def _slide_form(run: Path) -> "tuple[str, str]":
    import slide_form
    v = slide_form.view(run) or {"rows": []}
    slide_form.record(run, {r["n"]: r["recommended"] for r in v["rows"]}, by="auto")
    return _forms(run), "AI 추천"


def _forms(run: Path) -> str:
    import slide_form
    v, c = slide_form.view(run) or {"rows": [], "draws": {}}, {}
    for r in v["rows"]:
        d = (r["chosen"] or r["recommended"])["draw"]
        c[d] = c.get(d, 0) + 1
    names = {"image": "이미지", "drawn": "맞춤 슬라이드", "html": "템플릿 슬라이드"}
    return " · ".join(f"{names.get(k, k)} {n}장" for k, n in c.items())


def _ref_board(run: Path) -> "tuple[str, str]":
    import journey_folders, ref_board, slide_form
    if slide_form.load(run) is None:
        _slide_form(run)
    chosen = ref_board.pick(run, "rec")
    ref_board.sync_slide_form(run, by="auto")
    folder = journey_folders.folder_path(run, "06")
    ref_board.apply(run, folder if folder.is_dir() else None)
    note(run, "slide_form", _forms(run), "AI 추천")
    return f"{len(chosen)}장 추천 배치", "AI 추천"


def _theme_plan(run: Path) -> "tuple[str, str]":
    import theme_plan
    doc = theme_plan.save_pick(run, (theme_plan.view(run) or {}).get("recommended") or [], by="auto")
    return " · ".join(t["name"] for t in doc["themes"] if t["on"]), "AI 추천"


def _key_message(run: Path) -> "tuple[str, str]":
    import key_message
    f = key_message.ai_form(run)
    key_message.save_pick(run, f or key_message.DEFAULT, by="auto")
    return key_message.FORMS[f or key_message.DEFAULT]["label"], "AI 추천" if f else "기본값"


def _ref_check(rnd: str):
    def go(run: Path) -> "tuple[str, str]":
        import ref_check
        ps = ref_check.picks(run, rnd)
        ch = {i["what"]: "keep" if i["verdict"] == "비슷함" or (ps.get(i["what"]) or {}).get("choice") == "fix" else "fix" for i in ref_check.open_items(run, rnd)}
        ref_check.save_picks(run, rnd, ch, by="auto")
        fx = [k for k, v in ch.items() if v == "fix"]
        kp = [k for k, v in ref_check.picks(run, rnd).items() if v.get("choice") == "keep"]
        return " · ".join(x for x in (f"고치기 {len(fx)}개" if fx else "", f"이대로 둠: {', '.join(kp)}" if kp else "") if x) or "다른 것 없음", "기본값"
    return go


_DECIDE = {"refs_in": _refs_in, "ref_table": _ref_table, "structure": _structure, "slide_form": _slide_form, "ref_board": _ref_board,
           "theme_plan": _theme_plan, "key_message": _key_message, "ref_check_07": _ref_check("07"), "ref_check_11": _ref_check("11")}


def checklist(run: Path) -> list[str]:
    import eligibility, scene
    run = Path(run)
    out = eligibility.warnings(run)
    rows = _image_rows(run)
    import image_look
    looked = {r["n"]: r for r in image_look.rows(run) if r["entry"]}
    no = [r["n"] for r in rows if r["n"] not in looked and (r["info"] or {}).get("state") != "ok"]
    if no:
        why = sorted({str((r["info"] or {}).get("why") or "글자를 읽어 본 기록이 없다") for r in rows if r["n"] in no})
        out.append(f"{', '.join(no)}장 이미지의 글자를 확인하지 못했습니다({' · '.join(why)}) — 크게 열어 봐 주세요")
    out += image_look.asks(run)
    for r in rows:
        m = image_look.missing(looked[r["n"]]) if r["n"] in looked else (r["info"] or {}).get("missing") or []
        if m:
            out.append(f"{r['n']}장 이미지에서 찾지 못한 글: " + " / ".join(str(x)[:30] for x in m[:4]))
    if rows:
        out.append("이미지를 한 번씩 봐 주세요 — AI가 봤더라도 획 하나 차이 오타나 사업 지역과 다른 풍경, 남의 상표를 놓칠 수 있습니다")
    out += scene.guesses(run) if rows else []
    try:
        import review_resolve
        gaps = review_resolve.final_gaps(run)
    except Exception:
        gaps = []
    for g in gaps:
        out.append(f"{g['n']}장 비어 있는 자료: {g['tag']}")
    return out


def view(run: Path, step: "dict | None" = None, folder: "str | None" = None) -> dict:
    run, m = Path(run), load(run)
    v = {"mode": m.get("mode") or "advanced", "chosen": bool(m), "modes": MODES, "manual": m.get("manual") or [],
         "log": [{**i, "back": i.get("key") in BACK} for i in _log(run)["items"]] if m.get("mode") == "auto" else [],
         "trouble": (step or {}).get("trouble") or [], "checklist": []}
    if v["mode"] == "auto" and folder in ("13", "14"):
        v["checklist"] = checklist(run)
    return v
