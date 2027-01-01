
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
STATE_NAME = "pipeline_state.json"

MODES = ("secure", "direct")


CHECKPOINTS = ("start", "decision", "design")


OPTIONAL_CHECKPOINTS = ("research", "design_refs", "skeleton_review", "wireframe_review", "theme_confirm")


ROUTE_CHECKPOINTS = ("imagedeck_prompt_ack", "imagedeck_ack")


INPUT_CHECKPOINTS = ("our_files", "our_answers", "refs_in")

HUMAN_CHECKPOINTS = ("skeleton_review", "decision", "wireframe_review", "design_refs", "design",
                     "imagedeck_prompt_ack", "imagedeck_ack", "theme_confirm") + INPUT_CHECKPOINTS
ACK_DIR = "checkpoint_ack"
ALL_CHECKPOINTS = CHECKPOINTS + OPTIONAL_CHECKPOINTS + ROUTE_CHECKPOINTS + INPUT_CHECKPOINTS


DOWNSTREAM_OF_THEME_STAGES = (
    "stage9_bundle", "stage9_apply", "refine_bundle", "refine_collect", "refine_handoff",
    "imagedeck_bundle", "imagedeck_drawn", "imagedeck_collect", "imagedeck_compose",
    "deck_review_bundle", "deck_review", "approve",
)

HUMAN_CHECKPOINT_WATCH = {
    "skeleton_review": ("skeleton.json",),
    "decision": ("storyline.json", "message_map.json"),
    "wireframe_review": ("wireframe.json", "structure_pick.json"),
    "design_refs": ("design_spec.json",),
    "design": ("deck.html", "deck.images.html", "imagedeck/produce_log.jsonl"),

    "imagedeck_prompt_ack": ("imagedeck_manifest.json",),

    "imagedeck_ack": ("imagedeck_manifest.json", "imagedeck_collect.json", "imagedeck/produce_log.jsonl"),

    "theme_confirm": ("design_contract.json", "look.json", "theme/theme.css", "theme_mode.json", "theme/chrome.html"),
    "our_answers": ("our_info/questions.json",),
}

CHECKPOINT_LABEL = {
    "start": "시작 결정 (자료 · 진행 방식)",
    "decision": "내용 확인 (05 — 슬라이드마다 글과 방향 확정)",
    "design": "완성 덱 확인 (12 — 승인 또는 반려)",

    "research": "발주처 조사 (선택 — 문서 밖 근거·브랜드 색)",
    "design_refs": "디자인 레퍼런스 확인 (선택 — 참고 파일·링크)",
    "skeleton_review": "「슬라이드 구성」 확인 (슬라이드마다 글을 쓰기 전)",
    "wireframe_review": "「슬라이드 배치」 확인 (테마를 입히기 전)",

    "imagedeck_prompt_ack": "이미지 프롬프트·레퍼런스 확인 (이미지를 그리기 전)",

    "imagedeck_ack": "슬라이드 판정 (이미지마다 맞음 / 고칠 곳 있음)",

    "theme_confirm": "테마 확정 (선택 — 07에서 대표 슬라이드 이미지로 확인)",

    "our_files": "우리 쪽 자료 올리기 (회사소개서·실적·메모 - 내용 만들기 전)",
    "our_answers": "질문에 답하기 (AI가 뽑은 모자란 정보 - 빈 답은 「확인 필요」로)",

    "refs_in": "06 시작 (레퍼런스 올리기 · 덱 제작 방식 · 키 메시지 슬라이드)",
}


STAGE_LABEL = {
    "start": "시작 (자료·진행 방식 정하기)",

    "skeleton": "「슬라이드 구성」 초안 (표준 순서로 빈 덱 찍기)",
    "skeleton_refresh": "「슬라이드 구성」 미리보기 다시 찍기 (고친 구성 반영)",


    "research_bundle": "발주처 조사 - 조사 프롬프트 묶기",
    "research_apply": "발주처 조사 - 결과 확인·발주처 색 등록",

    "our_questions_bundle": "우리 쪽 질문 프롬프트 묶기 (공고·올린 자료 글자 뽑기)",
    "message_map_bundle": "메시지맵 프롬프트 묶기 (핵심 주장·전략 축)",
    "message_map": "메시지맵 받아 확인",
    "storyline_bundle": "슬라이드마다 글 - 프롬프트 묶기",
    "render": "슬라이드 찍기",


    "review_resolve": "「확인 필요」 해소 반영 (다시 찍기)",


    "wireframe_bundle": "「슬라이드 배치」 잡기 - 프롬프트 묶기",
    "wireframe_apply": "「슬라이드 배치」 잡기 - 결과 확인·반영",
    "design_brief": "디자인 브리핑 (05 내용확정 산출물)",

    "design_contract": "테마 재료 묶기 (색·「슬라이드 프레임」 규칙)",
    "slide_text_bundle": "원고를 슬라이드 구조로 바꿀 준비", "slide_text": "원고를 슬라이드 구조로 바꾸기 (문단은 단계·항목으로, 넘치면 나누기)",
    "slide_text_check": "바꾼 슬라이드를 원고와 견주기",
    "claims_fix": "단정한 문장의 근거 찾기 (없으면 문장을 바꾸거나 확인 필요로)",
    "image_look": "그린 이미지 살펴보기 (장소·상표·사실·글자 — 자동 모드)",
    "text_look": "제목이 본문과 맞는지 보기 (시기·수·순서)",
    "volume_adjust": "분량 조정 (05에서 고른 덜어내기·나누기를 글에 반영)",
    "statement_insert": "키 메시지 슬라이드 넣기 (06에서 고른 장 앞에 — 엔진이 넣는다)",
    "review_run": "검토 의견 받기 (쓴 맥락을 모르는 새 눈으로)",
    "review_apply": "검토 반영 (05에서 고른 의견을 글에 반영)",
    "stage9_bundle": "디자인 입히기 - 프롬프트 묶기",
    "stage9_fill_images": "이미지 칸 채우기",
    "stage9_apply": "디자인 입히기 - 반영",

    "refine_bundle": "디자인 다듬기 - 목표 프롬프트 묶기",
    "refine_collect": "디자인 다듬기 - 목표 확인·레퍼런스 모으기",
    "refine_handoff": "디자인 다듬기 - 에이전트에게 넘기기 (내용은 그대로)",

    "imagedeck_bundle": "이미지 프롬프트 묶기 (슬라이드마다)",
    "imagedeck_drawn": "「맞춤 슬라이드」 - 에이전트가 짠 HTML을 찍어 싣기",
    "imagedeck_collect": "이미지 받아 확인 (크기·빠진 슬라이드)",
    "imagedeck_compose": "조립 (이미지 + 「슬라이드 프레임」)",
    "deck_review_bundle": "덱 평가 프롬프트 묶기 (승인 전)",
    "deck_review": "덱 평가 받아 보기",
    "auto_decide": "AI 추천대로 정하기 (자동 모드)",
    "editable_pptx_build": "고른 슬라이드를 PPT 글상자·도형으로 바꾸기",
    "approve": "승인",
}

STAGE_ORDER = list(STAGE_LABEL)


def state_path(run: Path) -> Path:
    return Path(run) / STATE_NAME


def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _mtime(path: Path) -> str:
    return dt.datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")


def _parse(stamp: str | None) -> dt.datetime | None:
    if not stamp:
        return None
    try:
        return dt.datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None


def _read_state(path: Path) -> "dict[str, Any] | None":
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _backup_path(run: Path) -> Path:
    return Path(run) / (STATE_NAME + ".bak")


def _blank(run: Path) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "run_dir": str(run),
        "run_id": Path(run).name,
        "mode": None,
        "input": None,
        "selection": None,
        "created_at": None,
        "updated_at": None,
        "stages": {},
        "checkpoints": {name: {"cleared_at": None} for name in ALL_CHECKPOINTS},
    }


def load(run: Path) -> dict[str, Any]:
    path = state_path(Path(run))
    if not path.is_file():
        return _blank(Path(run))
    data = _read_state(path)
    if data is None:
        data = _read_state(_backup_path(Path(run)))
        print(f"[WARN] {path.name}을 읽지 못했다 — " + ("바로 앞 기록(.bak)으로 이어 간다." if data is not None
              else "앞 기록도 없어 산출물에서 단계를 추정한다."), file=sys.stderr)
        if data is None:
            return _blank(Path(run))
    base = _blank(Path(run))
    base.update(data)

    base.setdefault("stages", {})
    cps = base.setdefault("checkpoints", {})
    for name in ALL_CHECKPOINTS:
        cps.setdefault(name, {"cleared_at": None})
    return base


def save(run: Path, state: dict[str, Any]) -> Path:
    run = Path(run)
    run.mkdir(parents=True, exist_ok=True)
    state["updated_at"] = now()
    path = state_path(run)

    if path.is_file():
        if _read_state(path) is not None:
            _replace(path, _backup_path(run), copy=True)
        else:
            _replace(path, run / f"{STATE_NAME}.broken-{dt.datetime.now():%Y%m%d%H%M%S}")
    tmp = run / f"{STATE_NAME}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _replace(tmp, path)
    return path


def _replace(src: Path, dst: Path, copy: bool = False) -> None:
    if copy:
        side = dst.with_name(f"{dst.name}.{os.getpid()}.tmp")
        side.write_bytes(src.read_bytes())
        src = side
    for i in range(10):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == 9:
                raise
            time.sleep(0.05 * (i + 1))


def init(
    run: Path, *, mode: str, input_kind: str, input_ref: str,
    selected_by: str | None = None, bid: str | None = None, feedback_match: bool | None = None,
) -> dict[str, Any]:
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}: {mode!r}")
    state = load(run)
    state["mode"] = mode
    state["input"] = {"kind": input_kind, "ref": input_ref}
    state["selection"] = {
        "selected_by": selected_by or "unspecified",
        "bid": bid,
        "feedback_match": feedback_match,
    }
    state["created_at"] = state.get("created_at") or now()
    stamp = now()
    state["stages"]["start"] = {"at": stamp, "source": "recorded", "artifacts": {}}
    state["checkpoints"]["start"] = {"cleared_at": stamp}
    save(run, state)


    route_file = Path(run) / ROUTE_FILE
    if not route_file.is_file():
        set_render_route(run, "image_infographic", "auto", chosen_by="default_main_route")
    return state


def record(run: Path, stage: str, *, artifacts: dict[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    state = load(run)
    entry: dict[str, Any] = {"at": now(), "source": "recorded", "artifacts": artifacts or {}}
    entry.update(extra)
    state["stages"][stage] = entry
    state["created_at"] = state.get("created_at") or entry["at"]
    save(run, state)
    return state


def clear_checkpoint(run: Path, name: str) -> dict[str, Any]:
    if name not in ALL_CHECKPOINTS:
        raise ValueError(f"unknown checkpoint: {name}")
    state = load(run)
    state["checkpoints"][name] = {"cleared_at": dt.datetime.now().isoformat(timespec="microseconds")}
    save(run, state)
    return state


_REOPEN_WHAT = {
    "design_contract.json": "테마(색·글꼴)가 다시 정해져서",
    "look.json": "디자인(「키 컬러」·표지 밝기)을 다시 골라서",
    "theme/theme.css": "맞춤 테마(겉모양)를 고쳐서",
    "wireframe.json": "「슬라이드 배치」가 고쳐져서",
    "skeleton.json": "「슬라이드 구성」이 고쳐져서",
    "storyline.json": "내용이 고쳐져서",
    "message_map.json": "내용이 고쳐져서",
    "our_info/questions.json": "질문이 다시 만들어져서",
    "imagedeck_manifest.json": "이미지 프롬프트가 다시 묶여서",
    "imagedeck_collect.json": "이미지를 다시 거둬서",
    "imagedeck/produce_log.jsonl": "이미지를 다시 그려서",
    "deck.html": "덱이 다시 만들어져서",
    "deck.images.html": "덱이 다시 만들어져서",
    "design_spec.json": "디자인 지시가 바뀌어서",
}


def reopen_reason(why: str) -> "str | None":
    m = re.match(r"\[재무장\] 확정 이후 산출물 변경\(([^)]*)\)", str(why or ""))
    if not m:
        return None
    whats = []
    for f in [x.strip() for x in m.group(1).split(",") if x.strip()]:
        w = _REOPEN_WHAT.get(f) or _REOPEN_WHAT.get(Path(f).name) or "확인하신 결과물이 바뀌어서"
        if w not in whats:
            whats.append(w)
    return f"확정하신 뒤 {' · '.join(whats)} 한 번 더 확인을 엽니다."


def theme_ref_pending(run: Path) -> bool:
    run = Path(run)
    if render_route(run)[0] != "image_infographic" or not (run / "storyline.json").is_file():
        return False
    if (run / "master_design.json").is_file() or (run / "master_design.none").is_file():
        return False
    g = run / "imagedeck_refs" / "global"
    has_look = g.is_dir() and any(p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") for p in g.iterdir())
    try:
        _items = json.loads((run / "imagedeck_refs" / "body" / "refs.json").read_text(encoding="utf-8")).get("items") or []
        has_box = any("box" in (i.get("roles") or []) for i in _items if isinstance(i, dict))
    except (OSError, ValueError, AttributeError):
        has_box = False
    if not (has_look or has_box):
        return False
    try:
        c = json.loads((run / "design_contract.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return not (c.get("chrome_contract") or {}).get("background_plan")


def ref_board_awaiting(run: Path) -> bool:
    p = Path(run) / "ref_board.json"
    if not p.is_file() or (Path(run) / "ref_board" / "declined").is_file():
        return False
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(doc, dict) and bool(doc.get("slides")) and not doc.get("chosen")


def ack_path(run: Path, name: str) -> Path:
    return Path(run) / ACK_DIR / f"{name}.json"


HUMAN_ACK_VIA = ("dashboard", "journey_check")


def read_ack(run: Path, name: str) -> dict[str, Any] | None:
    path = ack_path(run, name)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("gate") != name or data.get("via") not in HUMAN_ACK_VIA:
        return None
    if data.get("decision") not in ("confirm", "skip"):
        return None
    if not isinstance(data.get("at"), str) or not data["at"].strip():
        return None
    return data


def read_any_ack(run: Path, name: str) -> dict[str, Any] | None:
    path = ack_path(run, name)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def is_human(name: str) -> bool:
    return name in HUMAN_CHECKPOINTS


RENDER_ROUTES = ("html_editable", "image_infographic")
ROUTE_FILE = "render_route.json"


def render_route(run: Path) -> tuple[str, str]:
    p = Path(run) / ROUTE_FILE
    if not p.is_file():
        return "html_editable", "auto"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "html_editable", "auto"
    route = data.get("route") if isinstance(data, dict) else None
    mode = data.get("wireframe_mode") if isinstance(data, dict) else None
    if route not in RENDER_ROUTES:
        route = "html_editable"
    if mode not in ("on", "off", "auto"):
        mode = "auto"
    return route, mode


def set_render_route(run: Path, route: str, wireframe_mode: str = "auto",
                     chosen_by: str = "dashboard") -> Path:
    if route not in RENDER_ROUTES:
        raise ValueError(f"route must be one of {RENDER_ROUTES}: {route!r}")
    if wireframe_mode not in ("on", "off", "auto"):
        raise ValueError(f"wireframe_mode must be on/off/auto: {wireframe_mode!r}")
    p = Path(run) / ROUTE_FILE
    p.write_text(json.dumps(
        {"route": route, "wireframe_mode": wireframe_mode,
         "chosen_by": chosen_by, "chosen_at": now()},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def imagedeck_images_present(run: Path) -> bool:
    run = Path(run)
    mp = run / "imagedeck_manifest.json"
    if not mp.is_file():
        return False
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    slides = manifest.get("slides") or []

    image_slides = [s for s in slides if s.get("render") != "html"]
    if not image_slides:
        return False
    sd = run / "imagedeck" / "slides"
    return all((sd / s.get("out_name", "")).is_file() for s in image_slides)


def drawn_state(run: Path, only: "str | None" = None) -> "tuple[list[str], list[str]]":
    run = Path(run)
    mp = run / "imagedeck_manifest.json"
    if not mp.is_file():
        return [], []
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return [], []
    import drawing_note
    missing, stale = [], []
    for s in manifest.get("slides") or []:
        ul = s.get("underlay") if isinstance(s.get("underlay"), dict) else None
        if ul and ul.get("via") == "drawn":
            n = str(s.get("n"))
            src = run / (ul.get("src") or (f"drawn/{int(n):02d}.html" if n.isdigit() else f"drawn/{n}.html"))
            png = run / ul.get("png", "")
            if not src.is_file():
                missing.append(n) if n not in missing else None
            elif (not png.is_file() or png.stat().st_mtime < drawing_note.newest(src, run, n)) and n not in stale:
                stale.append(n)
            continue
        if only == "underlay" or s.get("render") != "html_form" or s.get("form_choice") != "drawn":
            continue
        n = str(s.get("n"))
        src = run / (s.get("drawn_file") or (f"drawn/{int(n):02d}.html" if n.isdigit() else f"drawn/{n}.html"))
        png = run / "imagedeck" / "slides" / s.get("out_name", "")
        if not src.is_file():
            missing.append(n)
        elif not png.is_file() or png.stat().st_mtime < src.stat().st_mtime:
            stale.append(n)
    return missing, stale


def imagedeck_progress(run: Path) -> "tuple[int, int]":
    run = Path(run)
    mp = run / "imagedeck_manifest.json"
    if not mp.is_file():
        return (0, 0)
    try:
        manifest = json.loads(mp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return (0, 0)
    image_slides = [s for s in (manifest.get("slides") or []) if s.get("render") != "html"]
    sd = run / "imagedeck" / "slides"
    done = sum(1 for s in image_slides if (sd / s.get("out_name", "")).is_file())
    return (done, len(image_slides))


def _gate_note(run: Path, name: str) -> str:
    try:
        import gates
    except Exception:
        return ""
    if name not in gates.GATE_IDS:
        return ""
    try:
        d = gates.decide(run, name)
    except Exception:
        return ""
    if d["action"] == "auto_pass":
        return f"[관문 프로파일={d['profile']}: 다음 go에서 자동 통과 예정 - {d['reason']}]"
    if d.get("mode") == "auto":
        return f"[관문 프로파일={d['profile']}: 자동 통과 대상이었으나 신호 나쁨 - 정지 유지({d['reason']})]"
    return f"[관문 프로파일={d['profile']}: 정지 관문]"


def file_sha(path: Path) -> "str | None":
    try:
        import hashlib
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def wireframe_picks_sha(run: Path) -> "str | None":
    try:
        import hashlib
        import body_refs, deck_form, ref_board, slide_form
        run = Path(run)
        doc = [deck_form.wireframe_block(run), slide_form.wireframe_block(run), ref_board.layout_notes(run),
               {n: body_refs.skeleton_block(r) for n, r in body_refs.layout_refs(run).items()}]
        return hashlib.sha256(json.dumps(doc, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    except Exception:
        return None


def wireframe_prompt_stale(run: Path, stage: "dict[str, Any] | None") -> bool:
    run = Path(run)
    deck, prompt = run / "deck.json", run / "wireframe_prompt" / "prompt.md"
    if not deck.is_file():
        return False
    if not prompt.is_file():
        return True
    picks = (stage or {}).get("picks_sha")
    if picks and picks != wireframe_picks_sha(run):
        return True
    sha = (stage or {}).get("deck_sha")
    if sha:
        return file_sha(deck) != sha
    return deck.stat().st_mtime > prompt.stat().st_mtime


def unseen_story(run: Path) -> bool:
    shown = ((load(Path(run)).get("stages") or {}).get("render") or {}).get("story_sha")
    now_ = file_sha(Path(run) / "storyline.json")
    return bool(shown and now_ and shown != now_)


def is_stale(run: Path, name: str, cleared_at: str | None) -> str | None:
    stamp = _parse(cleared_at)
    if stamp is None:
        return None
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone().replace(tzinfo=None)
    if name == "decision":
        seen = _parse(((load(Path(run)).get("stages") or {}).get("render") or {}).get("story_changed_at"))
        if seen and seen > stamp:
            import volume
            if not volume.engine_only_change(run):
                return "storyline.json"
    for filename in HUMAN_CHECKPOINT_WATCH.get(name, ()):
        path = Path(run) / filename
        if not path.is_file():
            continue
        try:
            mtime = dt.datetime.fromtimestamp(path.stat().st_mtime)
        except OSError:
            continue


        if mtime > stamp:
            if name == "decision" and filename == "storyline.json":
                try:
                    import volume
                    if volume.engine_only_change(run):
                        continue
                except Exception:
                    pass
            return filename
    return None


def infer(run: Path) -> dict[str, dict[str, Any]]:
    run = Path(run)
    stages: dict[str, dict[str, Any]] = {}

    def mark(stage: str, probe: Path, **extra: Any) -> None:
        if probe.is_file():
            stages[stage] = {
                "at": _mtime(probe),
                "source": "inferred",
                "evidence": probe.name,
                "artifacts": {},
                **extra,
            }

    mark("skeleton", run / "manifest_skeleton.json")
    mark("research_bundle", run / "research_prompt" / "prompt.md")


    mark("storyline_bundle", run / "storyline_prompt" / "storyline_prompt.md")
    mark("render", run / "manifest_render.json")
    mark("design_brief", run / "design_brief.json")


    mark("design_contract", run / "design_contract.json")


    mark("wireframe_bundle", run / "wireframe_prompt" / "prompt.md")
    mark("wireframe_apply", run / "deck.pre_wireframe.json")
    mark("stage9_bundle", run / "stage9_design" / "stage9_director_prompt.md")
    mark("stage9_apply", run / "deck.pre_stage9.html")

    mark("refine_bundle", run / "refine_prompt" / "prompt.md")
    mark("refine_collect", run / "design_refs" / "refs_manifest.json")
    mark("refine_handoff", run / "refine_handoff" / "prompt.md")
    mark("deck_review_bundle", run / "deck_review" / "deck_review_prompt.md")


    slots = run / "stage9_design" / "slots"
    if slots.is_dir() and any(slots.iterdir()):
        stages["stage9_fill_images"] = {
            "at": _mtime(slots), "source": "inferred", "evidence": "stage9_design/slots/", "artifacts": {},
        }

    approval = run / "approval.json"
    if approval.is_file():
        try:
            rec = json.loads(approval.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            rec = {}
        stages["approve"] = {
            "at": rec.get("timestamp") or _mtime(approval),
            "source": "inferred",
            "evidence": "approval.json",
            "artifacts": {"approval": str(approval)},
            "surface": rec.get("surface"),
        }
    return stages


CHECKPOINT_IMPLIED_BY = {
    "start": ("storyline_bundle", "render", "design_brief",
              "wireframe_bundle", "wireframe_apply", "stage9_bundle", "stage9_apply",
              "refine_bundle", "refine_collect", "refine_handoff",
              "imagedeck_bundle", "imagedeck_drawn", "imagedeck_collect", "imagedeck_compose",
              "deck_review_bundle", "deck_review", "approve"),


    "decision": ("design_brief", "wireframe_bundle", "wireframe_apply", "stage9_bundle", "stage9_apply",
                 "refine_bundle", "refine_collect", "refine_handoff",
                 "imagedeck_bundle", "imagedeck_drawn", "imagedeck_collect", "imagedeck_compose",
                 "deck_review_bundle", "deck_review", "approve"),

    "design": (),
}


def _effective_checkpoints(
    recorded: dict[str, Any], stages: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name in CHECKPOINTS:
        rec = recorded.get(name, {}) or {}
        if rec.get("cleared_at"):
            out[name] = {"cleared_at": rec["cleared_at"], "source": "recorded"}
            continue
        evidence = [s for s in CHECKPOINT_IMPLIED_BY[name] if s in stages]
        if evidence:
            first = min(evidence, key=lambda s: stages[s].get("at") or "")
            out[name] = {
                "cleared_at": stages[first].get("at"),
                "source": "inferred",
                "evidence": first,
            }
        else:
            out[name] = {"cleared_at": None, "source": "recorded"}

    for name in OPTIONAL_CHECKPOINTS:
        rec = recorded.get(name, {}) or {}
        out[name] = {"cleared_at": rec.get("cleared_at"), "source": "recorded"}

    for name in ROUTE_CHECKPOINTS + INPUT_CHECKPOINTS:
        rec = recorded.get(name, {}) or {}
        out[name] = {"cleared_at": rec.get("cleared_at"), "source": "recorded"}
    return out


def review_needed_total(run: Path) -> int | None:
    p = Path(run) / "gating_report.json"
    if not p.is_file():
        return None
    try:
        gate = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    value = gate.get("review_needed_total")
    return value if isinstance(value, int) else None


def _review_needed_warnings(run: Path) -> list[str]:
    total = review_needed_total(run)
    if not total:
        return []
    if not (Path(run) / "storyline.json").is_file():

        return [f"「슬라이드 구성」 자리 표시의 빈 칸 {total}건 — 스토리라인을 쓰면 채워진다(지금 할 일 없음)."]
    if not (Path(run) / "review_resolutions.json").is_file():
        return [f"검토요망 {total}건 잔존 — 근거 미확보 콘텐츠가 덱에 남아 있다. 의사결정 관문에서 해소지"
                f"(review_resolutions.json)가 생기면 거기서 결정한다."]
    return [
        f"검토요망 {total}건 잔존 — 근거 미확보 콘텐츠가 덱에 남아 있다. "
        f"{run / 'review_resolutions.json'} 의 decision을 채우고 `go`(해소는 사람 결정이 있을 때만)."
    ]


def _knowledge_gap_unresolved_total(run: Path) -> int:
    p = Path(run) / "knowledge_gaps.json"
    if not p.is_file():
        return 0
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    return sum(
        1 for e in data.get("entries") or []
        if isinstance(e, dict) and e.get("status") == "미해결"
    )


def _knowledge_gap_warnings(run: Path) -> list[str]:
    total = _knowledge_gap_unresolved_total(run)
    if not total:
        return []
    return [f"미해결 어휘 갭 {total}건 — {Path(run) / 'knowledge_gaps.md'} 참조."]


def _repair_targets(run: Path) -> list[dict]:
    p = Path(run) / "gating_report.json"
    if not p.is_file():
        return []
    try:
        gate = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    browser = ((gate.get("design_checks") or {}).get("browser")) or None
    if not browser:
        return []
    render_dir = Path(__file__).resolve().parents[2] / "app" / "render"
    import sys
    if str(render_dir) not in sys.path:
        sys.path.insert(0, str(render_dir))
    try:
        import layout_probe
    except Exception:
        return []
    return layout_probe.repair_targets(browser)


def _design_defect_warnings(run: Path) -> list[str]:
    if render_route(run)[0] == "image_infographic":


        return []
    targets = _repair_targets(run)
    if not targets:
        return []
    tag = ", ".join(f"slide {t['slide_id']}({'/'.join(t['flags'])})" for t in targets)
    return [
        f"디자인 실측 수리 대상 {len(targets)}건 — {tag}. "
        f"`stage9 --apply` 재실행으로 수리·재실측(ship은 막지 않는다). "
        f"상세: {run / 'gating_report.json'} 의 design_checks.browser."
    ]


def _selection_warning(state: dict[str, Any]) -> list[str]:
    selected_by = (state.get("selection") or {}).get("selected_by")
    if selected_by not in ("agent", "unspecified"):
        return []
    if selected_by == "agent":
        return ["공고 선택 출처=agent — 입찰 판단은 사람 전속, 「확인 필요」."]
    return ["공고 선택 출처=unspecified — 누가 골랐는지 기록되지 않았다. "
            "사람 선별이면 다음 run부터 `start --selected-by user`로 명시하라."]


def _manual_layer_diff_warning(run: Path) -> list[str]:
    p = Path(run) / "manual_layer_diff.md"
    if not p.is_file():
        return []
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return []
    if "변경 0건" in text:
        return []
    return [f"Claude Design 편집본 내용 변경 명세 있음 — {p} 를 검토하라(삭제·추가는 차단하지 않는다)."]


def _message_map_warnings(run: Path) -> list[str]:
    import message_map
    doc = message_map.load(run)
    if doc is None:
        return []
    errors, warns = message_map.validate(doc)
    out: list[str] = [f"message_map 구조 위반(차단 대상): {e}" for e in errors]
    out.extend(f"message_map 경고: {w}" for w in warns)
    empties = message_map.empty_slots(doc)
    if empties:
        out.append(
            f"message_map 근거 슬롯 {len(empties)}건이 empty — 근거 미확보(창작금지 대칭, 검토요망). "
            "실근거면 status=filled, 예시면 example로 채워라."
        )
    return out


def _skeleton_stale_warnings(run: Path) -> list[str]:
    import skeleton
    reason = skeleton.stale_reason(run)
    return [reason] if reason else []


def _contract_downstream_stale_warnings(run: Path) -> list[str]:
    run = Path(run)
    contract_path = run / "design_contract.json"
    manifest_path = run / "imagedeck_manifest.json"
    if not (contract_path.is_file() and manifest_path.is_file()):
        return []
    try:
        if contract_path.stat().st_mtime > manifest_path.stat().st_mtime + 2:
            return ["뒤 단계 다시 필요 · 계약이 이미지 번들보다 새로움 - 재번들 권장(imagedeck --bundle)."]
    except OSError:
        return []
    return []


def _density_band_warning(run: Path) -> list[str]:
    run = Path(run)
    contract_path = run / "design_contract.json"
    if not contract_path.is_file() or not (run / "storyline.json").is_file():
        return []
    try:
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    density = (contract or {}).get("density")
    if not density or density == "standard":
        return []
    return [
        f"[밀도 비표준] 마스터 시안 밀도={density} — 분량 밴드 재조정 → A5 부분 재생성 권장"
        "(스토리라인이 이 밀도 확정보다 먼저 있었다 — go --redo-skeleton 계열로 재작업할지 검토하라)."
    ]


def _length_rhythm_warnings(run: Path) -> list[str]:
    p = Path(run) / "gating_report.json"
    if not p.is_file():
        return []
    try:
        gate = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    lr = (gate or {}).get("length_rhythm")
    if not isinstance(lr, dict):
        return []
    out: list[str] = []
    dyn = lr.get("dynamic_range")
    target = lr.get("target_min_dynamic_range", 3.0)

    if isinstance(dyn, (int, float)) and lr.get("slides", 0) >= 3 and dyn < target:
        out.append(
            f"분량 리듬 동적 범위 {dyn}배 < 목표 {target}배 — 슬라이드 분량이 균질하다(AI티의 "
            f"내용 측 원인). 스토리 슬라이드는 얇게·근거 슬라이드는 두껍게 하라(min={lr.get('min')}"
            f"/중앙={lr.get('median')}/max={lr.get('max')} 어절)."
        )
    import gates
    viol, under = gates.split_band(run, lr.get("band_violations"))
    if under:
        out.append(f"글이 적은 슬라이드 {len(under)}장({', '.join(str(v.get('slide_id')) for v in under[:8])}) — 발표자 없이 읽는 문서라 "
                   "설명이 모자랄 수 있다. 넘칠 위험과는 상관없다.")
    if viol:
        ids = ", ".join(str(v.get("slide_id")) for v in viol[:6])
        more = " 등" if len(viol) > 6 else ""
        out.append(
            f"글이 많은 슬라이드 {len(viol)}건(slide {ids}{more}) — 분량 밴드 상한을 넘었다(경고 1급·차단 없음). "
            "⚠️ 이미지 단계에서 오버플로(카드 밖 텍스트 범람)로 실현된 실측 사례가 있다 — "
            "08_이미지프롬프트확인에서 위반 목록을 확인하라(3장 이상이면 imagedeck_prompt_ack 관문이 "
            "자동 재정지된다). 스토리/근거 role에 맞게 분량을 조정하라."
        )
    return out


def _message_map_view(run: Path) -> dict[str, Any] | None:
    import message_map
    doc = message_map.load(run)
    if doc is None:
        return None
    return {
        "governing_message": message_map.governing_text(doc),
        "axes": [{"id": a.get("id"), "message": a.get("message")} for a in message_map.axes(doc)],
        "gating": message_map.gating_block(doc),
    }


def resolve(run: Path, *, render_input: Path | None = None, auto: bool = True) -> dict[str, Any]:
    run = Path(run)
    state = load(run)
    inferred = infer(run)
    recorded = state.get("stages", {})

    merged: dict[str, dict[str, Any]] = {}
    for stage in STAGE_ORDER:
        if stage in recorded:
            merged[stage] = recorded[stage]
        elif stage in inferred:
            merged[stage] = inferred[stage]


    dr_recorded = merged.get("deck_review")
    review_md = run / "deck_review.md"
    if dr_recorded and review_md.is_file():
        t_review_file = _parse(_mtime(review_md))
        t_review_recorded = _parse(dr_recorded.get("at"))
        if t_review_file and t_review_recorded and t_review_file > t_review_recorded + dt.timedelta(seconds=2):
            import deck_review as _deck_review
            fresh = _deck_review.collect(run)
            if fresh.get("found") and not fresh["errors"]:
                merged["deck_review"] = {
                    **dr_recorded,
                    "verdict": fresh["verdict"],
                    "chars": fresh.get("chars"),
                    "recollected_at": now(),
                    "recollected_reason": "deck_review.md mtime > 기록 시각",
                }

    has_state_file = state_path(run).is_file()
    warnings: list[str] = []

    if not has_state_file:
        warnings.append(
            "state 파일 없음 — 단계를 산출물에서 추론했다(레거시 run). "
            "타임스탬프·모드는 정확하지 않을 수 있다."
        )
    if not state.get("mode"):
        warnings.append("실행 모드(secure/direct) 미기록 — `start --mode`로 확정된 run이 아니다.")

    t_render = _parse(merged.get("render", {}).get("at"))
    t_apply = _parse(merged.get("stage9_apply", {}).get("at"))
    t_approve = _parse(merged.get("approve", {}).get("at"))
    tol = dt.timedelta(seconds=2)


    if t_apply and t_render and t_render > t_apply + tol:
        warnings.append(
            "stage9 적용 후 render가 다시 실행됨 — deck.html은 현재 override 미반영본이다"
            "(gating_report.applied_axes.overrides=false가 근거). `stage9 --apply` 재실행 필요."
        )

    review_md = run / "deck_review.md"
    if review_md.is_file():
        t_review = _parse(_mtime(review_md))
        newer = [n for n, t in (("render", t_render), ("stage9_apply", t_apply))
                 if t and t_review and t > t_review + tol]
        if newer:
            warnings.append(
                f"deck_review.md 이후 {', '.join(newer)}가 다시 실행됨 — 평가가 낡은 덱을 본 것이다. "
                "재평가를 권한다(deck_review.md 삭제 후 `go`)."
            )
    else:


        review_prompt = run / "deck_review" / "deck_review_prompt.md"
        if review_prompt.is_file():
            t_bundle = _parse(_mtime(review_prompt))
            newer = [n for n, t in (("render", t_render), ("stage9_apply", t_apply))
                     if t and t_bundle and t > t_bundle + tol]
            if newer:
                warnings.append(
                    f"deck_review 번들 생성 이후 {', '.join(newer)}가 다시 실행됨 — 번들이 낡은 덱"
                    "(옛 실측)을 담았다. 재번들 필요(`go`가 재생성 후 재평가)."
                )

    if t_approve:
        newer = [n for n, t in (("render", t_render), ("stage9_apply", t_apply)) if t and t > t_approve + tol]
        if newer:
            warnings.append(f"승인 후 {', '.join(newer)}가 다시 실행됨 — approval.json이 낡았다. `ship` 재실행 필요.")
    elif "render" in merged:
        warnings.append("승인(approve) 없음 — 덱이 확정되지 않았다.")

    warnings.extend(_review_needed_warnings(run))
    warnings.extend(_design_defect_warnings(run))
    warnings.extend(_manual_layer_diff_warning(run))
    warnings.extend(_selection_warning(state))
    warnings.extend(_message_map_warnings(run))
    warnings.extend(_skeleton_stale_warnings(run))
    warnings.extend(_contract_downstream_stale_warnings(run))
    warnings.extend(_length_rhythm_warnings(run))
    warnings.extend(_knowledge_gap_warnings(run))
    warnings.extend(_density_band_warning(run))

    checkpoints = _effective_checkpoints(state.get("checkpoints", {}), merged)
    route, wf_mode_img = render_route(run)
    step = _next_step(state, merged, checkpoints, run=run, render_input=render_input)
    if auto:
        import auto_mode
        step = auto_mode.wrap(run, step, run.name, _py())


    position = progress_position(merged, checkpoints)


    gates_view: dict[str, Any] = {"profile": "full", "overrides": {}}
    try:
        import gates
        gates_view = gates.load_config(run)
    except Exception:
        pass

    knowledge_lines: list[str] = []
    try:
        import knowledge_ledger
        knowledge_lines = knowledge_ledger.surface_lines(run)
    except Exception:
        pass

    return {
        "run_dir": str(run),
        "run_id": run.name,
        "mode": state.get("mode"),
        "input": state.get("input"),
        "has_state_file": has_state_file,
        "stages": merged,
        "checkpoints": checkpoints,
        "message_map": _message_map_view(run),
        "warnings": warnings,
        "next": step,
        "progress": {"position": position, "label": PROGRESS_LABEL[position]},
        "render_route": {"route": route, "wireframe_mode": wf_mode_img},
        "gates": gates_view,
        "knowledge": knowledge_lines,
    }


def _py() -> str:
    return "python proposal_system/scripts/proposal_pipeline.py"


def _ref_table_next(run: Path, rid: str, handoff: str, stage: str, for_stage: str) -> dict[str, Any] | None:
    try:
        import ref_table
        uses = ref_table.STAGE_USES[stage]
        w = ref_table.waiting(run, uses)
    except Exception:
        return None
    if w == "suggest":
        import ref_table
        files = ", ".join(f.name for f in ref_table.unsuggested(run))
        return {
            "kind": "llm", "for_stage": for_stage, "handoff": handoff,
            "why": f"「에이전트 차례」 사람이 레퍼런스를 올렸다({files}) — 쪽마다 보고 쓰임새를 추천해 {run / 'ref_suggest.json'} 에 "
                   "쓴 뒤 go. **쓰임새 전부를 한 번에**(구성·「전체 디자인」·「이미지 화풍」·「상자 디자인」·「맞춤 슬라이드」 참고) — "
                   "사람이 06에서 표 하나로 한 번에 확정한다. 파일 하나를 구조·디자인에 함께 쓰거나 쪽마다 섞어도 된다 — 쪽마다 가장 맞는 쓰임을 고른다. 다만 사람이 표에서 한쪽을 끈 파일(ref_table.json의 kinds_by_human에 있는 이름)은 지킨다: **구조용만** 파일은 구성(layout)만, "
                   "**디자인용** 파일은 전체 디자인·상자·화풍·맞춤장만 추천한다(구조용 파일의 색이 테마로 새지 않게 — 쓰임은 ref_table.json의 kinds). 04 자료라서 저절로 구조용이 된 파일은 디자인 쓰임도 그대로 추천한다. 그 파일을 디자인용으로도 쓸지 사용자에게 한 번 묻고, 쓰겠다고 하면 `ref --run <run> --file <이름> --kinds 구조용,디자인용`으로 켠다(표에서 켜도 된다). "
                   "파일이 여럿이면 {\"files\": [{source, pages, note}, …]}. "
                   "형식·잘라 넣기 네모는 status 출력의 「사람이 웹에 올렸지만」 절.",
            "command": f"{run / 'ref_suggest.json'} 작성 → go --run {rid}",
        }
    if w == "confirm":
        names = "·".join(__import__("look").USE_SHORT[u] for u in uses)
        return {
            "kind": "llm", "for_stage": for_stage, "handoff": handoff, "awaiting_human": "ref_table",
            "why": f"「사람 차례」 레퍼런스 표의 「{names}」 칸에 AI 추천이 체크돼 있다 — 사람이 run 화면 「레퍼런스 표」에서 "
                   "보고 고친 뒤 확정한다(안 쓰면 체크를 풀고 확정). 에이전트는 그때까지 이 단계 작업을 하지 않는다.",
            "command": f"run 화면 /run/{rid} 의 레퍼런스 표에서 확정 (실행 명령 아님)",
        }
    return None


def start06_applies(run: Path, stages: dict[str, dict[str, Any]]) -> bool:
    run = Path(run)
    if read_ack(run, "refs_in") is not None:
        return True
    if not (run / "our_info").is_dir():
        return False
    return not any(k in stages for k in ("wireframe_bundle", "wireframe_apply", "design_contract", "imagedeck_bundle")) \
        and not (run / "wireframe.json").is_file()


def _start06_next(run: Path, stages: dict[str, dict[str, Any]], rid: str, cleared, checkpoint_why) -> dict[str, Any] | None:
    import volume
    if not start06_applies(run, stages):
        return None
    if not cleared("refs_in"):
        try:
            import ref_table
            ref_table.seed_from_content(run)
        except Exception:
            pass
        return {
            "kind": "checkpoint", "checkpoint": "refs_in", "optional": True, "human": True,
            "why": checkpoint_why("refs_in",
                                  "06 시작 — 05까지는 가안이었다(간이덱 저장됨). 여기서부터 디자인이다. run 화면 06에서 ① 레퍼런스를 올리고"
                                  "(쓰임새는 AI가 쪽마다 추천 — 구조만·디자인만 쓸 파일은 표에서 한쪽을 끈다) "
                                  "② 「덱 제작 방식」을 정하고 ③ 「키 메시지 슬라이드」(AI 추천이 미리 골라짐, 3장까지)를 고른 뒤 다 정했어요 버튼. "
                                  "레퍼런스가 없으면 레퍼런스 없이 진행 버튼."
                                  + (f" [에이전트] 키 메시지 슬라이드 추천이 아직 없다 — {run / volume.STATEMENT_SUGGEST}에 "
                                     '{"items": {"장 번호": "이유 한 줄"}}(최대 3장) 또는 {"none": "이유"}로 적으면 화면에 추천으로 뜬다(고르는 것은 사람).'
                                     if volume.statement_missing(run) else "")),
            "command": "run 화면 06에서 다 정했어요 버튼 또는 레퍼런스 없이 진행 버튼 (실행 명령 아님)",
            "review": [str(run / "_uploads")],
        }
    try:
        if volume.statement_sync_needed(run):
            return {"kind": "command", "stage": "statement_insert", "command": f"{_py()} go --run {rid}",
                    "why": "사람이 06에서 고른 키 메시지 슬라이드를 장 앞에 넣는다(엔진이 넣는다 — 그 장의 요지 문장 그대로, 새 글 없음)."}
    except Exception:
        pass
    return None


_NOTICE_INST = re.compile(r"^-\s*공고 출처:.*?·\s*기관:\s*(.+?)\s*$", re.M)


def notice_institution(run: Path) -> str | None:
    p = run / "brief.md"
    if not p.is_file():
        return None
    try:
        head = p.read_text(encoding="utf-8", errors="replace")[:2000]
    except OSError:
        return None
    m = _NOTICE_INST.search(head)
    parts = [s.strip() for s in (m.group(1) if m else "").split("/") if s.strip() and s.strip() != "-"]

    parts = [s for s in parts if s != "직접수행"]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else f"{parts[1]}(소관: {parts[0]})"


def _our_info_next(run: Path, stages: dict[str, dict[str, Any]], mode: str | None, rid: str,
                   cleared, checkpoint_why) -> dict[str, Any] | None:
    import our_info
    if not our_info.applies(run, stages):
        return None
    oi = our_info.root(run)
    if not cleared("our_files"):
        return {
            "kind": "checkpoint", "checkpoint": "our_files", "optional": True, "human": True,
            "why": checkpoint_why("our_files",
                                  "우리 쪽 자료를 올려라 — run 화면 「우리 쪽 정보」에서 회사소개서·실적표·이력서 같은 파일과 "
                                  "메모(이번 사업 아이디어·꼭 넣을 내용)를 넣고 다 올렸어요 버튼. 자료가 없으면 자료 없이 진행 버튼 — "
                                  "그래도 AI가 모자란 것을 질문으로 묻는다.")
                   + ("" if __import__("auto_mode").load(run) else
                      " 진행 모드를 아직 고르지 않았다 — 같은 화면 「어떻게 진행할까요?」에서 자동·고급을 고르라고 사용자에게 함께 알린다(안 고르면 고급)."),
            "command": "run 화면에서 다 올렸어요 버튼 또는 자료 없이 진행 버튼 (실행 명령 아님)",
            "review": [str(oi)],
        }
    doc = our_info.load_questions(run)
    if doc is None:
        if "our_questions_bundle" not in stages:
            return {"kind": "command", "stage": "our_questions_bundle", "command": f"{_py()} go --run {rid}",
                    "why": "올린 자료와 공고의 글자를 뽑아 「모자란 것 질문」 프롬프트를 묶는다(0토큰)."}
        handoff = "secure" if mode == "secure" else "direct"
        who = "외부 LLM에 붙여넣고 결과를" if handoff == "secure" else "에이전트가 읽고"
        return {
            "kind": "llm", "for_stage": "our_questions_bundle", "handoff": handoff,
            "why": "「에이전트 차례」 공고와 올린 자료를 읽고, 이 공고를 쓰는 데 모자란 우리 쪽 정보만 질문으로 뽑는다 "
                   f"→ {oi / our_info.QUESTIONS} 저장 후 go.",
            "command": f"{oi / our_info.PROMPT} 를 {who} {oi / our_info.QUESTIONS} 로 저장 → go --run {rid}",
        }
    errs = our_info.validate(doc) or our_info.asked_problems(run, doc)
    if errs:
        return {
            "kind": "llm", "for_stage": "our_questions_bundle", "handoff": "secure" if mode == "secure" else "direct",
            "why": "「에이전트 차례」 questions.json을 고쳐라: " + "; ".join(errs[:4]),
            "command": f"{oi / our_info.PROMPT} 의 형식대로 {oi / our_info.QUESTIONS} 를 고쳐 저장 → go --run {rid}",
        }
    if not cleared("our_answers"):
        return {
            "kind": "checkpoint", "checkpoint": "our_answers", "optional": True, "human": True,
            "why": checkpoint_why("our_answers",
                                  f"AI가 뽑은 질문 {len(doc.get('questions') or [])}개에 답하라 — run 화면 「우리 쪽 정보」에서 답을 적고 "
                                  "저장한 뒤 답 다 했어요 버튼. 모르는 것은 비워 두면 「확인 필요」로 남는다(지어내지 않는다)."),
            "command": "run 화면에서 답 저장 → 답 다 했어요 버튼 (실행 명령 아님)",
            "review": [str(oi / our_info.QUESTIONS)],
        }
    return our_info.eligibility.step(run, rid)


def _message_map_next(
    run: Path, stages: dict[str, dict[str, Any]], mode: str | None, rid: str
) -> dict[str, Any] | None:
    mm = Path(run) / "message_map.json"
    if not mm.is_file():
        if "message_map_bundle" not in stages:
            return {
                "kind": "command",
                "why": "메시지맵부터 — 핵심 주장·전략 축을 정할 프롬프트를 아직 묶지 않았다.",
                "command": f"{_py()} go --run {rid}",
                "stage": "message_map_bundle",
            }
        handoff = "secure" if mode == "secure" else "direct"
        who = "외부 LLM에 붙여넣고 결과를" if handoff == "secure" else "에이전트가"
        return {
            "kind": "llm",
            "for_stage": "message_map",
            "why": "message_map.json이 없다 — 핵심 주장 1 + 전략 축 2~4 + 근거 슬롯(내용 결정 관문 산출물).",
            "handoff": handoff,
            "command": f"{Path(run) / 'message_map' / 'message_map_prompt.md'} 를 {who} {mm} 로 저장",
        }
    if "message_map" not in stages:
        return {
            "kind": "command",
            "why": "message_map.json이 있으나 아직 확인하지 않았다(핵심 주장 1개·전략 축 2~4개인지).",
            "command": f"{_py()} go --run {rid}",
            "stage": "message_map",
        }
    return None


def _next_step(
    state: dict[str, Any],
    stages: dict[str, dict[str, Any]],
    checkpoints: dict[str, dict[str, Any]],
    *,
    run: Path,
    render_input: Path | None,
) -> dict[str, Any]:
    rid = run.name
    mode = state.get("mode")

    route, wf_mode_img = render_route(run)
    is_image_route = route == "image_infographic"

    stale_human: dict[str, str] = {}

    def cleared(name: str) -> bool:
        cp = checkpoints.get(name, {}) or {}
        cleared_at = cp.get("cleared_at")
        if not cleared_at:
            return False
        if is_human(name) and cp.get("source") == "recorded":
            changed = is_stale(run, name, cleared_at)
            if changed:
                stale_human[name] = changed
                return False
        return True

    def checkpoint_why(name: str, why: str) -> str:
        changed = stale_human.get(name)
        if changed:
            why = f"[재무장] 확정 이후 산출물 변경({changed}) - 재검토 필요. {why}"
        note = _gate_note(run, name)
        if note:
            why = f"{why} {note}"
        return why

    if not cleared("start"):
        return {
            "kind": "checkpoint",
            "checkpoint": "start",
            "why": "입력·모드가 확정되지 않았다.",
            "command": f"{_py()} start --bid <공고번호> --mode secure|direct",
        }


    if "render" not in stages:
        if render_input is None:
            kind = (state.get("input") or {}).get("kind")


            if ((kind == "bid" or (kind == "brief" and notice_institution(run)))
                    and not cleared("research")
                    and not (run / "institution_research.json").is_file()):
                return {
                    "kind": "checkpoint",
                    "checkpoint": "research",
                    "optional": True,
                    "why": ("선택: 발주처 공개 조사로 '문서 밖 근거'(발주기관 미션·건학이념·특성화 → "
                            "제안 도입부에 직접 인용)와 브랜드 색(대표색 → 테마)을 확보할 수 있다. "
                            "안 해도 진행된다 — 건너뛰려면 --confirm."),
                    "command": f"{_py()} go --run {rid} --confirm   "
                               f"(또는 조사하려면: {_py()} research --run {rid} --bundle)",
                    "review": [str(run / "analysis") if kind == "bid" else str(run / "brief.md")],
                }
            oi_step = _our_info_next(run, stages, mode, rid, cleared, checkpoint_why)
            if oi_step is not None:
                return oi_step
            storyline_prompt_path = run / "storyline_prompt" / "storyline_prompt.md"


            mm_step = _message_map_next(run, stages, mode, rid)
            if mm_step is not None:
                return mm_step


            if "skeleton" not in stages:
                return {
                    "kind": "command",
                    "why": "메시지맵 확정 후 — message_map에 종속한 축별 슬라이드 「슬라이드 구성」을 더미로 역제안한다(0토큰).",
                    "command": f"{_py()} go --run {rid}",
                    "stage": "skeleton",
                }


            skel_file = run / "skeleton.json"
            t_skel = _parse((stages.get("skeleton") or {}).get("at"))
            if (not cleared("skeleton_review") and t_skel and skel_file.is_file()
                    and _parse(_mtime(skel_file)) > t_skel + dt.timedelta(seconds=2)):
                return {
                    "kind": "command",
                    "why": "skeleton.json이 미리보기보다 최신이다 — 고친 구성으로 미리보기(deck.html)를 다시 그린다.",
                    "command": f"{_py()} go --run {rid}",
                    "stage": "skeleton_refresh",
                }

            if not cleared("skeleton_review"):
                return {
                    "kind": "checkpoint",
                    "checkpoint": "skeleton_review",
                    "optional": True,
                    "human": True,
                    "why": checkpoint_why(
                        "skeleton_review",
                        "「슬라이드 구성」 초안을 검토하라(슬라이드 구성·축 배분) - 스토리라인은 이 구조를 채운다. "
                        "검토/건너뛰기는 대시보드에서.",
                    ),
                    "command": "대시보드에서 「슬라이드 구성」 검토 완료 또는 건너뛰기 (실행 명령 아님)",
                    "review": [str(run / "deck.html"), str(run / "skeleton.json")],
                }
            skel_note = "확정된 「슬라이드 구성」 구조를 채운다(역제안 확정 후 — 백지 창작 아님). "
            _t_sb = _parse((stages.get("storyline_bundle") or {}).get("at"))
            if (kind == "brief" and _t_sb and skel_file.is_file() and not (run / "storyline.json").is_file()
                    and _parse(_mtime(skel_file)) > _t_sb + dt.timedelta(seconds=2)):

                return {
                    "kind": "command",
                    "why": skel_note + "「슬라이드 구성」(skeleton.json)이 채움 프롬프트보다 최신이다 — 프롬프트를 다시 묶는다.",
                    "command": f"{_py()} go --run {rid}",
                    "stage": "storyline_bundle",
                }
            if kind == "brief" and "storyline_bundle" not in stages:

                return {
                    "kind": "command",
                    "why": skel_note + "브리프+「슬라이드 구성」에서 채움 프롬프트를 아직 번들하지 않았다.",
                    "command": f"{_py()} go --run {rid}",
                    "stage": "storyline_bundle",
                }
            if mode == "secure":

                if kind == "brief":
                    hint = f"{storyline_prompt_path} 를 외부 LLM에 붙여넣고 결과를 {run / 'storyline.json'} 로 저장"
                else:
                    hint = (f"분석카드 + {run / 'skeleton.json'} 를 외부 LLM에 붙여넣고 "
                            f"결과를 {run / 'storyline.json'} 로 저장")
                return {
                    "kind": "llm",
                    "for_stage": "storyline_bundle",
                    "why": skel_note + "스토리라인 입력이 없다 (secure 모드: 복붙 왕복).",
                    "handoff": "secure",
                    "command": hint,
                }
            source = str(storyline_prompt_path) if kind == "brief" else f"분석카드 + {run / 'skeleton.json'}"


            try:
                import company
                sel = company.load_selection(run)
                if sel and sel.get("company_id"):
                    source += f" + {company.profile_path(sel['company_id'])}(선택된 회사 프로필)"
            except Exception:
                pass
            return {
                "kind": "llm",
                "for_stage": "storyline_bundle",
                "why": skel_note + "스토리라인 입력이 없다 (direct 모드: 에이전트가 만든다).",
                "handoff": "direct",
                "command": f"에이전트가 {source} → {run / 'storyline.json'} 생성 → `{_py()} go --run {rid}`",
            }
        return {
            "kind": "command",
            "why": "스토리라인 입력이 있고 아직 렌더되지 않았다.",
            "command": f"{_py()} render --run {rid}",
            "stage": "render",
        }


    first_pass = (not (checkpoints.get("decision") or {}).get("cleared_at")
                  and not any(k in stages for k in ("wireframe_apply", "stage9_apply", "review_resolve")))
    if not cleared("decision") and first_pass:
        story = run / "storyline.json"
        t_render = _parse((stages.get("render") or {}).get("at"))
        _shown = (stages.get("render") or {}).get("story_sha")
        if story.is_file() and (_shown != file_sha(story) if _shown else
                                t_render and _parse(_mtime(story)) > t_render + dt.timedelta(seconds=2)):
            return {
                "kind": "command",
                "why": "storyline.json이 마지막 렌더보다 최신이다 — 고친 글로 검토 덱(deck.html)을 다시 그린다.",
                "command": f"{_py()} go --run {rid}",
                "stage": "render",
            }
    if not cleared("decision") and first_pass and not read_any_ack(run, "decision"):
        import claims
        _cl = claims.step(run, "secure" if mode == "secure" else "direct", _py())
        if _cl:
            return _cl
        import slide_text
        _st = slide_text.next_step(run, "secure" if mode == "secure" else "direct", _py())
        if _st:
            return _st
        import text_look
        _tl = text_look.step(run, "secure" if mode == "secure" else "direct", _py())
        if _tl:
            return _tl
    import volume
    _vol = volume.adjust_pending(run) if not cleared("decision") else []
    if _vol:
        return {
            "kind": "llm",
            "for_stage": "volume_adjust",
            "handoff": "secure" if mode == "secure" else "direct",
            "why": volume.adjust_why(_vol),
            "command": f"{run / 'storyline.json'} 고침 → `{_py()} go --run {rid}`",
        }
    import review
    _rv = review.next_step(run, mode, rid, _py()) if not cleared("decision") else None
    if _rv:
        return _rv
    if not cleared("decision"):
        return {
            "kind": "checkpoint",
            "checkpoint": "decision",
            "human": True,
            "why": checkpoint_why(
                "decision",
                "스토리라인·방향을 확정해야 디벨롭 루프로 넘어간다. "
                "대시보드에서 확정(ack)하면 다음 `go`가 design_brief.json을 결정론 기본값으로 만든다"
                "(그 파일이 편집 UI). 검토요망(창작경계 flag)도 이 화면에서 처리한다 - "
                "review_resolutions.json의 decision을 채우면 다음 `go`가 반영한다(비워두면 태그 유지). "
                "이후 남은 단계: [3]「슬라이드 배치」 잡기 > [4]디자인 입히기 > [4+]디자인 고도화 > [5]마무리·검토 "
                "(확정=방향·메시지를 정한 것이지, 시각 완성이 아니다 - 디자인은 뒤에서 계속 좋아진다).",
            ),
            "command": "대시보드에서 스토리라인·방향 확정 (실행 명령 아님)",
            "review": [str(run / "deck.html"), str(run / "gating_report.json"),
                       str(run / "review_resolutions.json"), str(run / "storyline.json"),
                       str(run / "message_map.json")],
        }


    resolutions = run / "review_resolutions.json"
    t_resolve = _parse(stages.get("review_resolve", {}).get("at"))
    if cleared("design"):
        t_resolve = t_resolve or _parse(stages.get("render", {}).get("at"))
    if not t_resolve:
        return {
            "kind": "command",
            "why": "검토요망 해소가 아직 적용되지 않았다 — 해소지 「슬라이드 구성」을 만들고 결정된 항목만 반영한다.",
            "command": f"{_py()} go --run {rid}",
            "stage": "review_resolve",
        }
    if resolutions.is_file() and _parse(_mtime(resolutions)) > t_resolve + dt.timedelta(seconds=2):
        return {
            "kind": "command",
            "why": "review_resolutions.json이 마지막 해소 적용보다 최신이다 — 사람의 결정을 덱에 반영한다.",
            "command": f"{_py()} go --run {rid}",
            "stage": "review_resolve",
        }


    start06 = _start06_next(run, stages, rid, cleared, checkpoint_why)
    if start06 is not None:
        return start06


    skip_wireframe = is_image_route and wf_mode_img == "off"
    if not skip_wireframe and not cleared("design"):
        wf_json = run / "wireframe.json"
        if "wireframe_apply" not in stages:
            if not wf_json.is_file():
                if "wireframe_bundle" not in stages:
                    return {
                        "kind": "command",
                        "why": "「슬라이드 배치」 잡기 — 슬라이드마다 요소 자리를 정할 프롬프트가 아직 없다(내용 확정 뒤 모양).",
                        "command": f"{_py()} go --run {rid}",
                        "stage": "wireframe_bundle",
                    }
                handoff = "secure" if mode == "secure" else "direct"
                who = "외부 LLM에 붙여넣고 결과를" if handoff == "secure" else "에이전트가"
                ref_step = _ref_table_next(run, rid, handoff, "06", "wireframe_apply")
                if ref_step is not None:
                    return ref_step
                import page_structure
                if page_structure.needed(run):
                    sp_prompt = run / page_structure.PROMPT_DIR / "prompt.md"
                    if not sp_prompt.is_file():
                        page_structure.write_prompt(run)
                    return {
                        "kind": "llm",
                        "for_stage": "wireframe_apply",
                        "why": "「에이전트 차례」 06 구조 읽기 — 배치를 짜기 전에, 올린 레퍼런스의 쪽 구조(제목줄 구성 · 장의 요지를 "
                               "제목 아래 부제로 두는지 본문 어디에 두는지 · 고정 자리)를 대표 쪽 기준으로 읽어 page_structure.json에 "
                               "적고 go. 부제 줄 유무는 추천만 한다(사람이 06 화면에서 고른다).",
                        "handoff": handoff,
                        "command": f"{sp_prompt} 대로 {run / page_structure.FILE} 저장 → go --run {rid}",
                    }
                if page_structure.awaiting_pick(run):
                    return {
                        "kind": "llm",
                        "for_stage": "wireframe_apply",
                        "awaiting_human": "structure",
                        "why": "「사람 차례」 06 구조 읽기가 나왔다 — 사람이 run 화면 06 「쪽 구조」에서 부제 줄 빼기/남기기를 "
                               "고르고(AI 추천이 미리 골라져 있음) 저장한 뒤 go. 에이전트는 그때까지 배정표·배치를 짜지 않는다.",
                        "handoff": handoff,
                        "command": f"run 화면 /run/{rid} 의 「쪽 구조」에서 고르기 (실행 명령 아님)",
                    }
                import ref_board
                _mk = ref_board.make_step(run, handoff, rid, _py())
                if _mk is not None:
                    return _mk
                if ref_board_awaiting(run):
                    return {
                        "kind": "llm",
                        "for_stage": "wireframe_apply",
                        "awaiting_human": "ref_board",
                        "why": "「사람 차례」 「레퍼런스 배정표」가 나왔고 아직 고르지 않았다 — 사람이 run 화면 06 「슬라이드별 제작 방식」 표의 「② 배치」에서 "
                               "추천대로(또는 슬라이드마다) 고르고 저장한 뒤 go. 에이전트는 그때까지 「슬라이드 배치」를 짜지 않는다.",
                        "handoff": handoff,
                        "command": f"run 화면 /run/{rid} 의 「슬라이드별 제작 방식」 표 「② 배치」에서 고르기 (실행 명령 아님)",
                    }
                import slide_form
                if (checkpoints.get("refs_in") or {}).get("cleared_at") and slide_form.load(run) is None and not ref_board.chosen_candidates(run) and slide_form.view(run):
                    return {
                        "kind": "llm",
                        "for_stage": "wireframe_apply",
                        "awaiting_human": "slide_form",
                        "why": "「사람 차례」 06 「슬라이드별 제작 방식」 — 슬라이드마다 무엇으로 만들지 사람이 run 화면에서 보고(AI 추천이 미리 골라져 있음) "
                               "저장한 뒤 go. 에이전트는 그때까지 「슬라이드 배치」를 짜지 않는다.",
                        "handoff": handoff,
                        "command": f"run 화면 /run/{rid} 의 「슬라이드별 제작 방식」에서 고르기 (실행 명령 아님)",
                    }

                if wireframe_prompt_stale(run, stages.get("wireframe_bundle")):
                    return {
                        "kind": "command",
                        "why": "프롬프트를 묶은 뒤 덱이나 고른 것(제작 방식·배치·레퍼런스)이 바뀌었다 — 지금 내용으로 「슬라이드 배치」 프롬프트를 다시 묶는다.",
                        "command": f"{_py()} go --run {rid}",
                        "stage": "wireframe_bundle",
                    }
                return {
                    "kind": "llm",
                    "for_stage": "wireframe_apply",
                    "why": "wireframe.json이 없다 — 에이전트가 슬라이드마다 메시지 유형(수치/비교/구조/성과/서사)을 보고 「슬라이드 배치」를 정해야 한다(내용은 그대로, 자리만).",
                    "handoff": handoff,
                    "command": f"{run / 'wireframe_prompt' / 'prompt.md'} 를 {who} {wf_json} 로 저장",
                }
            return {
                "kind": "command",
                "why": "wireframe.json이 있으나 아직 덱에 반영하지 않았다 — 「슬라이드 배치」를 반영해 색 없이 다시 찍는다.",
                "command": f"{_py()} go --run {rid}",
                "stage": "wireframe_apply",
            }
        else:

            _sha = (stages.get("wireframe_apply") or {}).get("wf_sha")
            if _sha and wf_json.is_file() and file_sha(wf_json) != _sha:
                return {
                    "kind": "command",
                    "why": "wireframe.json이 마지막 「슬라이드 배치」 적용보다 새롭다 — 고친 「슬라이드 배치」를 다시 적용한다(「슬라이드 배치」 검토가 다시 열린다).",
                    "command": f"{_py()} go --run {rid}",
                    "stage": "wireframe_apply",
                }


    wf_review_recorded = bool(
        ((state.get("checkpoints") or {}).get("wireframe_review") or {}).get("cleared_at")
    )
    if (
        not skip_wireframe
        and "wireframe_apply" in stages
        and ("design_brief" not in stages or wf_review_recorded)
        and not cleared("wireframe_review")
    ):
        return {
            "kind": "checkpoint",
            "checkpoint": "wireframe_review",
            "optional": True,
            "human": True,
            "why": checkpoint_why(
                "wireframe_review",
                "재조판된 무채 「슬라이드 배치」를 검토하라(frame×piece·배치) - 테마는 이 「슬라이드 배치」 위에 입혀진다. "
                "검토/건너뛰기는 대시보드에서.",
            ),
            "command": "대시보드에서 「슬라이드 배치」 검토 완료 또는 건너뛰기 (실행 명령 아님)",
            "review": [str(run / "deck.html"), str(run / "wireframe.json"),
                       str(run / "gating_report.json")],
        }


    if "design_brief" not in stages and not (run / "design_brief.json").is_file():
        return {
            "kind": "command",
            "why": "디자인 브리핑이 없다 — 의사결정 관문의 산출물(결정론 기본값).",
            "command": f"{_py()} go --run {rid}",
            "stage": "design_brief",
        }


    import design_contract
    _past_theme_gate = any(s in stages for s in DOWNSTREAM_OF_THEME_STAGES)
    if not _past_theme_gate:
        if "design_contract" not in stages and not design_contract.exists(run):
            return {
                "kind": "command",
                "why": "디자인 계약(design_contract.json)이 없다 — design_brief를 합쳐 이 run의 테마를 확정한다.",
                "command": f"{_py()} go --run {rid}",
                "stage": "design_contract",
            }
        if not cleared("theme_confirm"):
            ref_step = _ref_table_next(run, rid, "secure" if mode == "secure" else "direct", "07", "design_contract")
            if ref_step is not None:
                return ref_step
        import theme_plan
        if not cleared("theme_confirm") and theme_plan.needed(run):
            tp_prompt = run / theme_plan.PROMPT_DIR / "prompt.md"
            if not tp_prompt.is_file():
                theme_plan.write_prompt(run)
            return {
                "kind": "llm",
                "for_stage": "design_contract",
                "handoff": "secure" if mode == "secure" else "direct",
                "why": "「에이전트 차례」 07 테마 구성 계획 — 장 내용을 보고 테마 종류(1~4개: 표지·간지 전환 / 본문 / 핵심 메시지 "
                       "키 메시지 슬라이드 / 데이터 강조 등)와 종류마다 쓸 장·기준 레퍼런스 쪽을 theme_plan.json에 적고 go. 추천만 한다(사람이 07에서 고친다).",
                "command": f"{tp_prompt} 대로 {run / theme_plan.FILE} 저장 → go --run {rid}",
            }
        if not cleared("theme_confirm") and theme_plan.awaiting_pick(run):
            return {
                "kind": "llm",
                "for_stage": "design_contract",
                "awaiting_human": "theme_plan",
                "handoff": "secure" if mode == "secure" else "direct",
                "why": "「사람 차례」 07 테마 구성 계획이 나왔다 — 사람이 run 화면 07 「테마 구성」에서 보고(AI 추천이 미리 골라져 있음) "
                       "빼거나 장·레퍼런스 쪽을 고쳐 저장한 뒤 go. 에이전트는 그때까지 적용안을 짜지 않는다.",
                "command": f"run 화면 /run/{rid} 의 「테마 구성」에서 고르기 (실행 명령 아님)",
            }
        plan_err = run / "theme" / "plan_error.json"
        if not cleared("theme_confirm") and plan_err.is_file() and (run / "master_design.json").is_file() \
                and plan_err.stat().st_mtime >= (run / "master_design.json").stat().st_mtime:
            try:
                msg = json.loads(plan_err.read_text(encoding="utf-8")).get("error") or ""
            except (OSError, ValueError):
                msg = ""
            return {
                "kind": "llm", "for_stage": "design_contract", "handoff": "secure" if mode == "secure" else "direct",
                "why": f"「에이전트 차례」 테마 적용안(master_design.json)의 배경 계획을 엔진이 받지 못했다 — {msg[:1200]}. "
                       "고쳐 저장하고 go(07 견본은 지금 계획이 빠진 모습이라 사람에게 확정을 넘기지 않는다).",
                "command": f"{run / 'master_design.json'} 고쳐 저장 → go --run {rid}",
            }
        import theme_ref
        if not cleared("theme_confirm") and theme_ref.needs_redo(run):
            return {
                "kind": "llm",
                "for_stage": "design_contract",
                "handoff": "secure" if mode == "secure" else "direct",
                "why": "「에이전트 차례」 사람이 07에서 레퍼런스 반영 방식을 " + (
                       "「전부 반영 + 배경 그림」으로 골랐다 — 배경은 이미지 생성으로 레퍼런스의 띠·곡선 판·숫자 상자 칸·바탕 질감을 "
                       "글자 없이 그려 background_plan images에 적고, 그 그림에 맞춰 place(숫자 상자 자리 포함)를 선언한다. "
                       if theme_ref.load_mode(run) == "all_image" else
                       "「전부 반영」으로 골랐다 — CSS로 안 되는 모양(띠 숫자 상자·띠와 본문 판의 곡선 연결·바탕 장식)은 배경 그림"
                       "(이미지 생성)으로 그린다. ") +
                       "master_design_prompt.md의 「레퍼런스 장식 목록」대로 장식을 하나도 빼지 않고 옮겨 master_design.json"
                       "(reference_features 전부 「옮김」)과 theme/theme.css·배경 그림을 다시 만들고 go. 제목 단어 강조가 레퍼런스에 "
                       "있으면 title_emphasis로 옮긴다.",
                "command": f"{run / 'master_design_prompt.md'} 대로 {run / 'master_design.json'} 다시 저장 → go --run {rid}",
            }
        if not cleared("theme_confirm") and theme_ref_pending(run):

            return {
                "kind": "llm",
                "for_stage": "design_contract",
                "handoff": "secure" if mode == "secure" else "direct",
                "why": "「에이전트 차례」 「전체 디자인」 레퍼런스가 있다 — 테마 적용안을 먼저 만든다: master_design_prompt.md대로 레퍼런스의 "
                       "구조(배경 모양·제목 띠·대비·단락별 색)를 읽어 master_design.json(background_plan 포함)을 저장하고 go. "
                       "엔진 값으로 안 나오는 장식(띠 숫자 상자·띠와 본문 판의 부드러운 연결·바탕 장식·표지 배치)은 맞춤 테마로 "
                       "짠다 — CSS(theme/theme.css) 또는 배경 이미지(images + place), 섞어도 된다(프롬프트의 「맞춤 테마」). "
                       "사람이 「키 컬러」를 정했으면 강조색은 그 색을 쓴다. 적용하지 않기로 했으면 master_design.none 파일을 만들고 go.",
                "command": f"{run / 'master_design_prompt.md'} 대로 {run / 'master_design.json'} 저장 → go --run {rid}",
            }
        if not cleared("theme_confirm"):
            try:
                rep = theme_ref.css_report(run)
            except Exception:
                rep = None
            if rep and rep.get("unknown") and theme_ref.preview_fresh(run):
                bad = "; ".join(f"{x['sel']}({', '.join(x['names'])})" for x in rep["unknown"][:6])
                return {
                    "kind": "llm", "for_stage": "design_contract", "handoff": "secure" if mode == "secure" else "direct",
                    "why": f"「에이전트 차례」 맞춤 테마 CSS {len(rep['unknown'])}줄이 엔진에 없는 이름이라 적용되지 않았다 — {bad}. "
                           "master_design_prompt.md의 「맞춤 테마 CSS의 칸 이름」 목록의 이름으로 theme/theme.css를 고쳐 저장하고 go"
                           "(사람에게 확정을 넘기기 전에 — 지금 견본은 그 부분이 기본 모양이다).",
                    "command": f"{run / 'theme' / 'theme.css'} 고쳐 저장 → go --run {rid}",
                }
        if not cleared("theme_confirm"):
            import key_message
            if key_message.awaiting_pick(run) and not (run / "imagedeck_manifest.json").is_file():
                return {
                    "kind": "llm",
                    "for_stage": "design_contract",
                    "awaiting_human": "key_message",
                    "handoff": "secure" if mode == "secure" else "direct",
                    "why": "「사람 차례」 07 핵심 문장 모양 — 06에서 부제 줄을 빼 장마다 한 줄 요지가 본문으로 갔다. 사람이 run 화면 07 "
                           "「핵심 문장 모양」에서 셋 중 하나를 고른다(AI 추천이 미리 골라져 있음). 에이전트는 그때까지 기다린다.",
                    "command": f"run 화면 /run/{rid} 의 「핵심 문장 모양」에서 고르기 (실행 명령 아님)",
                }

            import ref_check
            rc_step = ref_check.step(run, "07", rid, "secure" if mode == "secure" else "direct")
            if rc_step is not None:
                return rc_step
        if not cleared("theme_confirm"):
            return {
                "kind": "checkpoint",
                "checkpoint": "theme_confirm",
                "optional": True,
                "human": True,
                "why": checkpoint_why(
                    "theme_confirm",
                    "테마(디자인 계약)를 확정하라 — 「키 컬러」는 run 화면 「레퍼런스와 룩」에서 고른다(레퍼런스에서 뽑은 "
                    "색 후보·테마·중립 — 고르면 다시 확정된다). 대표 슬라이드 이미지와 색 견본은 07_테마확정/산출물.html 에서 "
                    "보고, 차용/중립 출처·색·폰트·chrome/image 분리 내역은 "
                    "07_테마확정/design_contract_읽기.md 에서 확인. 기본값(중립 또는 브리프 승계) 그대로 "
                    "진행해도 된다. 검토 완료 또는 건너뛰기는 대시보드의 사람 결정만 허용한다.",
                ),
                "command": "대시보드에서 테마 확정 또는 건너뛰기 (실행 명령 아님)",
                "review": [str(run / design_contract.CONTRACT_NAME)],
            }


    if is_image_route and not cleared("design"):
        imgd_manifest = run / "imagedeck_manifest.json"


        _t_bundle = _parse(stages.get("imagedeck_bundle", {}).get("at"))
        _cp = run / design_contract.CONTRACT_NAME
        if _t_bundle and _cp.is_file() and imgd_manifest.is_file():
            _t_contract = dt.datetime.fromtimestamp(_cp.stat().st_mtime)
            if _t_contract > _t_bundle + dt.timedelta(seconds=2):
                if not cleared("theme_confirm"):
                    return {
                        "kind": "checkpoint", "checkpoint": "theme_confirm", "optional": True, "human": True,
                        "why": checkpoint_why("theme_confirm",
                                              "테마가 다시 확정됐다(「키 컬러」·테마 변경) — 새 색을 07에서 확인하라. "
                                              "확인하면 이미지·「맞춤 슬라이드」 프롬프트를 새 색으로 다시 묶는다."),
                        "command": "대시보드에서 테마 확정 또는 건너뛰기 (실행 명령 아님)",
                        "review": [str(_cp)],
                    }
                return {
                    "kind": "command",
                    "why": "테마 다시 확정 · 테마가 이미지 프롬프트보다 새롭다 — 이미지·「맞춤 슬라이드」 프롬프트를 새 색으로 다시 묶는다(08이 다시 열린다).",
                    "command": f"{_py()} imagedeck --run {rid} --bundle",
                    "stage": "imagedeck_bundle",
                }


        _rp = run / "imagedeck_refs" / "body" / "refs.json"
        if _t_bundle and _rp.is_file() and imgd_manifest.is_file() \
                and dt.datetime.fromtimestamp(_rp.stat().st_mtime) > _t_bundle + dt.timedelta(seconds=2):
            return {
                "kind": "command",
                "why": "레퍼런스 · 본문 레퍼런스(「이미지 화풍」·「상자 디자인」·「배치」)를 이미지 프롬프트를 묶은 뒤에 바꿨다 — 다시 묶는다(08이 다시 열린다). "
                       "이미 그린 슬라이드는 그대로다 — 바뀐 「이미지 화풍」으로 다시 그릴 슬라이드는 11에서 말한다.",
                "command": f"{_py()} imagedeck --run {rid} --bundle",
                "stage": "imagedeck_bundle",
            }
        if "imagedeck_bundle" not in stages or not imgd_manifest.is_file():
            ref_step = _ref_table_next(run, rid, "secure" if mode == "secure" else "direct", "08", "imagedeck_bundle")
            if ref_step is not None:
                return ref_step
            return {
                "kind": "command",
                "why": "이미지 · 슬라이드마다 이미지 프롬프트가 아직 없다 — 슬라이드마다 글과 테마로 프롬프트를 묶는다.",
                "command": f"{_py()} imagedeck --run {rid} --bundle",
                "stage": "imagedeck_bundle",
            }
        import trial
        tr_step = trial.step(run, rid, "secure" if mode == "secure" else "direct", _py())
        if tr_step is not None:
            return tr_step


        if not cleared("imagedeck_prompt_ack"):
            _um, _us = drawn_state(run, only="underlay")
            if _um:
                return {
                    "kind": "llm",
                    "for_stage": "imagedeck_bundle",
                    "why": (f"「배치 가안」 이미지 슬라이드 {len(_um)}장({', '.join(_um)})의 「맞춤 슬라이드」 「배치 가안」을 에이전트가 먼저 짤 차례다 — "
                            f"슬라이드마다 drawn_prompts/NN.md 프롬프트로 drawn/NN.html과 「그리기 설명」 drawn/NN.note.md를 쓴다. 다 찍히면 08이 「배치 가안」과 함께 열린다."),
                    "handoff": "secure" if mode == "secure" else "direct",
                    "command": (f"{run / 'drawn_prompts'} 의 프롬프트대로 {run / 'drawn'}/NN.html 작성 → "
                                f"`{_py()} go --run {rid}`"),
                }
            if _us:
                return {
                    "kind": "command",
                    "why": f"「배치 가안」 {', '.join(_us)}장 「맞춤 슬라이드」 「배치 가안」을 찍는다(08 확인 화면에 싣는다).",
                    "command": f"{_py()} imagedeck --run {rid} --drawn",
                    "stage": "imagedeck_drawn",
                    "folder": "08",
                }


        if not cleared("imagedeck_prompt_ack"):
            return {
                "kind": "checkpoint",
                "checkpoint": "imagedeck_prompt_ack",
                "human": True,
                "why": checkpoint_why(
                    "imagedeck_prompt_ack",
                    "이미지를 그리기 전에 슬라이드별 프롬프트(imagedeck_prompts/)와 레퍼런스 이미지를 "
                    "확인하라(슬라이드마다 붙은 이미지와 종류는 08 폴더의 산출물.html). "
                    "프롬프트·테마·레퍼런스를 고쳤으면 재번들(--bundle) 후 다시 확인. "
                    "레퍼런스는 run/imagedeck_refs/global(전체) 또는 slides/<NN>(슬라이드별)에 넣거나 "
                    "--ref로 지정 - 비어 있으면 design-assets/references/seed 시드가 기본 적용된다."),
                "command": "대시보드에서 이미지 프롬프트·레퍼런스 확인 (실행 명령 아님)",
                "review": [str(run / "imagedeck_prompts"),
                           str(run / "imagedeck_manifest.json")],
            }

        _dm, _ds = drawn_state(run)
        if _dm:
            return {
                "kind": "llm",
                "for_stage": "imagedeck_drawn",
                "why": (f"「맞춤 슬라이드」 {len(_dm)}장({', '.join(_dm)})을 에이전트가 짤 차례다 — 슬라이드마다 "
                        f"drawn_prompts/NN.md 프롬프트로 drawn/NN.html(한 장짜리 HTML/SVG)을 쓴다."),
                "handoff": "secure" if mode == "secure" else "direct",
                "command": (f"{run / 'drawn_prompts'} 의 프롬프트대로 {run / 'drawn'}/NN.html 작성 → "
                            f"`{_py()} go --run {rid}`"),
            }
        if _ds:
            return {
                "kind": "command",
                "why": f"「맞춤 슬라이드」 {', '.join(_ds)}장 HTML을 찍어 이미지 덱에 싣는다(이미지 모델 아님).",
                "command": f"{_py()} imagedeck --run {rid} --drawn",
                "stage": "imagedeck_drawn",
            }
        if not imagedeck_images_present(run):
            handoff = "secure" if mode == "secure" else "direct"
            if handoff == "secure":
                command = (f"외부 이미지 모델로 {run / 'imagedeck_prompts'}/ 의 각 프롬프트로 이미지를 그려 "
                           f"{run / 'imagedeck' / 'slides'}/ 에 저장(파일명=manifest out_name) → `{_py()} go --run {rid}`")
            else:
                command = f"{_py()} imagedeck --run {rid} --produce"
                try:
                    import imagedeck as _imgd
                    if _imgd.resolve_producer()["route"] == "session":
                        command = (f"`{_py()} imagedeck --run {rid} --produce`(지시 만들기) → "
                                   f"journey/09_이미지생성/{_imgd.SESSION_GUIDE_NAME}대로 에이전트가 직접 그려 "
                                   f"{_imgd.SESSION_OUT_DIR}/NN.png 저장 → "
                                   f"`{_py()} imagedeck --run {rid} --adopt {_imgd.SESSION_OUT_DIR}` → `{_py()} go --run {rid}`")
                except Exception:
                    pass


            _done, _total_img = imagedeck_progress(run)
            if _done:
                why = (f"이미지 · 이미지 {_done}/{_total_img}장 생성됨 — 나머지를 이어서 그려야 한다"
                       f"(재실행하면 아직 안 그린 슬라이드만 처리한다).")
            else:
                why = "이미지 · 생성한 이미지가 아직 없다 — 프롬프트 번들로 슬라이드별 PNG를 그려야 한다."
            try:
                import imagedeck as _imgf
                _bad = _imgf.produce_failures(run)
            except Exception:
                _bad = {}
            if _bad:
                why += " 지난번에 못 그린 슬라이드: " + " · ".join(f"{n}장({w})" for n, w in _bad.items()) + "."
            return {
                "kind": "llm",
                "for_stage": "imagedeck_produce",
                "why": why,
                "handoff": handoff,
                "command": command,
            }
        t_ic = _parse(stages.get("imagedeck_collect", {}).get("at"))
        t_ib = _parse(stages.get("imagedeck_bundle", {}).get("at"))

        t_ip = max([x for x in (_parse(stages.get("imagedeck_produce", {}).get("at")),
                                _parse(stages.get("imagedeck_drawn", {}).get("at"))) if x] or [None]) \
            if (stages.get("imagedeck_produce") or stages.get("imagedeck_drawn")) else None
        if "imagedeck_collect" not in stages or (t_ib and t_ic and t_ib > t_ic + dt.timedelta(seconds=2)) \
                or (t_ip and t_ic and t_ip > t_ic + dt.timedelta(seconds=2)):
            return {
                "kind": "command",
                "why": "이미지 · 생성한 이미지의 크기·빠진 슬라이드·파일 이름을 아직 확인하지 않았다 — 받아 확인할 차례.",
                "command": f"{_py()} imagedeck --run {rid} --collect",
                "stage": "imagedeck_collect",
            }
        if not (stages.get("imagedeck_collect") or {}).get("passed"):


            return {
                "kind": "llm",
                "for_stage": "imagedeck_collect",
                "why": "이미지 · 받아 확인했더니 문제가 있다(크기·빠진 슬라이드·파일 이름) — collect_report의 다시 그리기 안내대로 고친다.",
                "handoff": "direct" if mode != "secure" else "secure",
                "command": (f"{run / 'imagedeck' / 'collect_report.md'} 의 불합격 항목을 고쳐 "
                            f"{run / 'imagedeck' / 'slides'}/ 재저장 → `{_py()} imagedeck --run {rid} --collect`"),
            }
        if not cleared("imagedeck_ack"):
            import ref_check
            rc_step = ref_check.step(run, "11", rid, "secure" if mode == "secure" else "direct")
            if rc_step is not None:
                return rc_step

        if not cleared("imagedeck_ack"):
            return {
                "kind": "checkpoint",
                "checkpoint": "imagedeck_ack",
                "human": True,
                "why": checkpoint_why(
                    "imagedeck_ack",
                    "생성된 이미지 슬라이드를 정독하고(문구·수치·[예시]·누락 binds·금지 스타일) 판정하라. "
                    "에이전트 검수는 대시보드에서 선택(요청/스킵). 국소 교정은 이미지 재생성 후 재수거."),
                "command": "run 화면에서 슬라이드마다 판정 후 검토 완료 버튼 (실행 명령 아님)",
                "review": [str(run / "imagedeck" / "collect_report.md"), str(run / "imagedeck" / "slides")],
            }
        t_cc = _parse(stages.get("imagedeck_compose", {}).get("at"))
        if "imagedeck_compose" not in stages or (t_cc and t_ic and t_ic > t_cc + dt.timedelta(seconds=2)):
            return {
                "kind": "command",
                "why": "이미지 · 판정을 마친 이미지를 「슬라이드 프레임」(제목·로고 등)과 조립 — deck.images.html.",
                "command": f"{_py()} imagedeck --run {rid} --compose",
                "stage": "imagedeck_compose",
            }


    overrides = run / "design_overrides.json"
    if not is_image_route and "stage9_bundle" not in stages and not overrides.is_file():
        return {
            "kind": "command",
            "why": "디자인 입히기 — 프롬프트가 아직 없다.",
            "command": f"{_py()} stage9 --run {rid}",
            "stage": "stage9_bundle",
        }

    brief_file = run / "design_brief.json"
    t_bundle = _parse(stages.get("stage9_bundle", {}).get("at"))
    if brief_file.is_file() and t_bundle and not overrides.is_file():
        if _parse(_mtime(brief_file)) > t_bundle + dt.timedelta(seconds=2):
            return {
                "kind": "command",
                "why": "design_brief.json이 디자인 입히기 프롬프트보다 새롭다 - 고친 것을 담아 다시 묶는다.",
                "command": f"{_py()} stage9 --run {rid}",
                "stage": "stage9_bundle",
            }
    if not is_image_route and not overrides.is_file():
        handoff = "secure" if mode == "secure" else "direct"
        who = "외부 LLM에 붙여넣고 결과를" if handoff == "secure" else "에이전트가"
        return {
            "kind": "llm",
            "for_stage": "stage9_apply",
            "why": "design_overrides.json이 없다 - 에이전트가 디자인 입히기 판단을 할 차례다.",
            "handoff": handoff,
            "command": f"{run / 'stage9_design' / 'stage9_director_prompt.md'} 를 {who} {overrides} 로 저장",
        }

    t_apply = _parse(stages.get("stage9_apply", {}).get("at"))
    t_render = _parse(stages.get("render", {}).get("at"))
    if not is_image_route and (not t_apply or (t_render and t_render > t_apply + dt.timedelta(seconds=2))):
        return {
            "kind": "command",
            "why": "디자인 입히기 결과가 있으나 deck.html에 아직 반영하지 않았다 - 반영할 차례.",
            "command": f"{_py()} stage9 --run {rid} --apply",
            "stage": "stage9_apply",
        }


    if not is_image_route and not cleared("design"):
        spec_json = run / "design_spec.json"
        if "refine_handoff" not in stages:
            if not spec_json.is_file():
                if "refine_bundle" not in stages:
                    return {
                        "kind": "command",
                        "why": "디자인 다듬기 — 슬라이드마다 디자인 목표를 적을 프롬프트가 아직 없다(바로 디자인하지 않고 목표부터 적는다).",
                        "command": f"{_py()} go --run {rid}",
                        "stage": "refine_bundle",
                    }
                handoff = "secure" if mode == "secure" else "direct"
                who = "외부 LLM에 붙여넣고 결과를" if handoff == "secure" else "에이전트가"
                return {
                    "kind": "llm",
                    "for_stage": "refine_collect",
                    "why": "design_spec.json이 없다 — 에이전트가 슬라이드마다 디자인 목표(goal·treatment·image_kind·form_needs)를 글로 먼저 적어야 한다.",
                    "handoff": handoff,
                    "command": f"{run / 'refine_prompt' / 'prompt.md'} 를 {who} {spec_json} 로 저장",
                }
            if "refine_collect" not in stages:
                return {
                    "kind": "command",
                    "why": "design_spec.json이 있으나 아직 확인하지 않았고 모양 레퍼런스도 모으지 않았다 — 받아 확인할 차례.",
                    "command": f"{_py()} go --run {rid}",
                    "stage": "refine_collect",
                }


            if not cleared("design_refs"):
                return {
                    "kind": "checkpoint",
                    "checkpoint": "design_refs",
                    "optional": True,
                    "human": True,
                    "why": checkpoint_why(
                        "design_refs", "명세·형태 레퍼런스를 검토하고(완성 디자인보다 먼저·값싸게), 참고 자료가 "
                            "있으면 파일은 design_refs/ 폴더에·링크는 design_refs/refs.md에 넣어라. "
                            "검토 완료 또는 건너뛰기는 대시보드의 사람 결정만 허용한다."),
                    "command": f"{_py()} go --run {rid}",
                    "review": [str(run / "design_spec.json"), str(run / "design_refs")],
                }
            return {
                "kind": "command",
                "why": "디자인 목표·레퍼런스 확인이 끝났다 — 에이전트에게 넘길 실행 안내를 만든다(내용은 그대로, 바뀐 곳만 본다).",
                "command": f"{_py()} go --run {rid}",
                "stage": "refine_handoff",
            }


    if not is_image_route and not cleared("design"):
        review_md = run / "deck_review.md"
        review_prompt = run / "deck_review" / "deck_review_prompt.md"
        if not review_md.is_file():
            if "deck_review_bundle" not in stages and not review_prompt.is_file():
                return {
                    "kind": "command",
                    "why": "승인 전 덱 평가 프롬프트가 없다 — 평가가 디자인 관문의 판단 자료다.",
                    "command": f"{_py()} go --run {rid}",
                    "stage": "deck_review_bundle",
                }
            handoff = "secure" if mode == "secure" else "direct"
            who = "외부 LLM에 붙여넣고 결과를" if handoff == "secure" else "에이전트가"
            return {
                "kind": "llm",
                "for_stage": "deck_review",
                "why": "deck_review.md가 없다 — 승인 전 LLM 덱 평가가 필요하다.",
                "handoff": handoff,
                "command": f"{review_prompt} 를 {who} {review_md} 로 저장",
            }
        if "deck_review" not in stages:
            return {
                "kind": "command",
                "why": "deck_review.md가 있으나 아직 받아 확인하지 않았다.",
                "command": f"{_py()} go --run {rid}",
                "stage": "deck_review",
            }


    if not cleared("design"):
        if is_image_route:
            review = [str(run / "deck.images.html"), str(run / "imagedeck" / "collect_report.md")]
            why = ("완성 이미지 덱(deck.images.html)을 보고 승인/반려를 결정한다(이미지 정독은 imagedeck_ack에서 완료). "
                   "[자유 수정] 고칠 슬라이드가 있으면 사람이 채팅으로 말하고, 에이전트는 엔진 제약 없이 고친다 — 이미지로 다시 그리기·"
                   "HTML 직접 짜기·슬라이드 전체 교체 후 `freeedit --run " + rid + " --slide N --image|--html <파일> [--full] --why \"..\"`"
                   "(원본 보존 · 크기는 맞춰 넣고 경고만 · 조립이 다시 돼 이 관문이 다시 열린다).")
        else:
            review = [str(run / "deck.html"), str(run / "deck_review.md")]
            verdict = (stages.get("deck_review") or {}).get("verdict")
            why = ("완성 덱과 평가 리포트를 보고 승인/편집/반려를 결정한다."
                   + (f" (LLM 권고: {verdict})" if verdict else ""))
        return {
            "kind": "checkpoint",
            "checkpoint": "design",
            "human": True,
            "why": checkpoint_why("design", why),
            "command": f"{_py()} go --run {rid}   (대시보드 검토 완료 후)",
            "review": review,
        }

    ed_st = None
    if is_image_route:
        import editable_pptx
        ed_st = editable_pptx.status(run)
        ed_step = editable_pptx.step(run, rid, "secure" if mode == "secure" else "direct", _py())
        if ed_step:
            return ed_step
        if ed_st == "ready" and "approve" in stages:
            return {"kind": "command", "stage": "approve", "command": f"{_py()} ship --run {rid} --pptx",
                    "why": "13에서 고른 것이 정해졌다 — PPTX를 (다시) 만들 차례다. 사람이 13 화면의 PPTX 만들기 버튼을 누르거나 채팅으로 말하면 만든다."}
    if "approve" not in stages:
        return {"kind": "command", "stage": "approve", **({"substep": "edit_pick"} if ed_st == "pick" else {}),
                "why": ("12 확인은 끝났다 — PPTX는 아직 만들지 않았다. 출하는 사람이 정한다: 사용자가 PPTX를 원한다고 말하면 만든다"
                        + (" · 만들기 전에 본문을 PowerPoint에서 고칠 수 있게 할 슬라이드를 13 화면에서 고를 수 있다고 알린다(안 고르면 본문은 그림)" if ed_st == "pick" else "")
                        + (" (「확인 필요」가 남아 있으면 ship이 목록을 보인다)." if review_needed_total(run) else ".")),
                "command": f"{_py()} ship --run {rid} --pptx"}


    remaining = []
    if not (run / "deck.pptx").is_file():
        remaining.append("--pptx")
    if not remaining:
        return {"kind": "done", "why": "승인 완료. PPTX 파생물도 이미 만들었다.",
                "command": "(없음 — 더 만들 파생물 없음)"}
    return {"kind": "done", "why": "승인 완료.",
            "command": f"{_py()} ship --run {rid} {'|'.join(remaining)}   (선택: 남은 파생)"}


PROGRESS_BAR = ("공정 지도: [1]내용 만들기 > (2)내용 확정 > [3]「슬라이드 배치」 잡기 > "
                "[4]디자인 입히기 > [4+]디자인 고도화 > [5]마무리·검토")

PROGRESS_LABEL = {
    "1": "[1] 내용 만들기",
    "3": "[3] 「슬라이드 배치」 잡기",
    "4": "[4] 디자인 입히기",
    "4+": "[4+] 디자인 고도화",
    "5": "[5] 마무리·검토",
}

_REFINE_STAGES = ("refine_bundle", "refine_collect", "refine_handoff")
_STAGE9_STAGES = ("stage9_bundle", "stage9_apply")
_WIREFRAME_STAGES = ("wireframe_bundle", "wireframe_apply")


def progress_position(stages: dict[str, dict[str, Any]], checkpoints: dict[str, dict[str, Any]]) -> str:
    if "approve" in stages or bool((checkpoints.get("design") or {}).get("cleared_at")):
        return "5"
    if any(s in stages for s in _REFINE_STAGES) and "approve" not in stages:
        return "4+"
    if any(s in stages for s in _STAGE9_STAGES):
        return "4"
    if any(s in stages for s in _WIREFRAME_STAGES):
        return "3"
    if "design_brief" in stages:
        return "4"
    if bool((checkpoints.get("decision") or {}).get("cleared_at")):
        return "3"
    return "1"


def format_progress_bar(view: dict[str, Any]) -> list[str]:
    progress = view.get("progress") or {}
    label = progress.get("label")
    if not label:
        position = progress_position(view.get("stages", {}), view.get("checkpoints", {}))
        label = PROGRESS_LABEL.get(position, PROGRESS_LABEL["1"])
    return [PROGRESS_BAR, f"현재: ▶ {label}"]


def format_status(view: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.extend(format_progress_bar(view))
    lines.append(f"# run: {view['run_id']}")
    mode = view.get("mode") or "(미기록)"
    inp = view.get("input") or {}
    ref = f"{inp.get('kind')}={inp.get('ref')}" if inp else "(미기록)"
    lines.append(f"- 모드: {mode}   입력: {ref}")
    lines.append(f"- 상태 출처: {'pipeline_state.json' if view['has_state_file'] else '산출물 추론(레거시)'}")

    lines.append("\n## 완료 단계")
    done = view["stages"]
    if not done:
        lines.append("- (없음)")
    for stage in STAGE_ORDER:
        if stage not in done:
            continue
        e = done[stage]
        tag = "" if e.get("source") == "recorded" else f"  [추론: {e.get('evidence', '?')}]"
        lines.append(f"- [x] {STAGE_LABEL[stage]} — {e.get('at')}{tag}")

    lines.append("\n## 체크포인트")
    for name in CHECKPOINTS:
        cp = view["checkpoints"].get(name, {})
        at = cp.get("cleared_at")
        mark = "x" if at else " "
        tag = f"  [추론: {cp.get('evidence')} 존재]" if at and cp.get("source") == "inferred" else ""
        lines.append(f"- [{mark}] {CHECKPOINT_LABEL[name]}" + (f" — {at}{tag}" if at else ""))
    run_dir = Path(view.get("run_dir") or ".")

    def _auto_tag(name: str) -> str:
        ack = read_any_ack(run_dir, name)
        if ack and ack.get("via") == "auto":
            return "  [자동 통과 - 신호 깨끗]"
        return ""


    for name in OPTIONAL_CHECKPOINTS:
        cp = view["checkpoints"].get(name, {})
        at = cp.get("cleared_at")
        mark = "x" if at else " "
        state_tag = f" — {at}{_auto_tag(name)}" if at else " (아직 · 해당 단계에서 제안)"
        lines.append(f"- [{mark}] {CHECKPOINT_LABEL[name]}{state_tag}")

    if (view.get("render_route") or {}).get("route") == "image_infographic":
        for name in ROUTE_CHECKPOINTS:
            cp = view["checkpoints"].get(name, {})
            at = cp.get("cleared_at")
            mark = "x" if at else " "
            state_tag = f" — {at}{_auto_tag(name)}" if at else " (아직 · 이미지 관통 단계에서 제안)"
            lines.append(f"- [{mark}] {CHECKPOINT_LABEL[name]}{state_tag}")


    gv = view.get("gates") or {}
    lines.append("\n## 관문 프로파일")
    profile_line = f"- 프로파일: {gv.get('profile', 'full')}"
    if gv.get("overrides"):
        profile_line += f"  (개별 조정: {gv['overrides']})"
    lines.append(profile_line)
    lines.append("  full(기본)=전 관문 정지 · standard=회의 관문만 정지 · express=비스킵 2종도 조건부(신호 나쁘면 정지)")


    mm = view.get("message_map")
    if mm:
        lines.append("\n## 메시지맵 (의사결정 관문 승인 대상)")
        gov_flag = "" if mm["gating"]["governing_ok"] else "  [!] governing 위반(정확히 1개 아님)"
        lines.append(f"- 핵심 주장: {mm['governing_message'] or '(없음)'}{gov_flag}")
        for a in mm["axes"]:
            lines.append(f"- 축 [{a.get('id') or '?'}]: {a.get('message') or ''}")
        s = mm["gating"]["slots"]
        lines.append(f"- 근거 슬롯: filled={s['filled']} example={s['example']} empty={s['empty']}")


    if view.get("knowledge"):
        lines.append("\n## 지식 사용 (knowledge_ledger.json)")
        lines.extend(view["knowledge"])

    if view["warnings"]:
        lines.append("\n## 경고")
        for w in view["warnings"]:
            lines.append(f"- [!] {w}")

    try:
        import look
        ups = look.pending_uploads(Path(run_dir))
    except Exception:
        ups = []
    if ups:
        lines.append("\n## 사람이 웹에 올렸지만 아직 안 넣은 레퍼런스 — 에이전트: 쪽마다 보고 쓰임새를 추천하라")
        lines.append("- 1.46: 지금 단계와 상관없이 이 파일을 어디에 쓸지 **쓰임새 전부를 한 번에** 추천하라 — 06(「슬라이드 배치」)은 구성만 쓰지만 「이미지 화풍」·「상자 디자인」·「전체 디자인」·「맞춤 슬라이드」 참고도 지금 넣어 두면 07 테마·08 이미지프롬프트확인·09 이미지가 그대로 가져다 쓴다(06에서 안 쓴다고 빼지 말 것).")
        lines.append("- 1.46: 파일이 여럿이면 {\"files\": [{\"source\": …, \"pages\": …, \"note\": …}, …]}. 화면은 단계마다 그 칸만 연다(06 구성 · 07 「전체 디자인」·「상자 디자인」 · 08 「이미지 화풍」·「맞춤 슬라이드」 참고).")
        for u in ups:
            lines.append(f"- {u['path']}" + (f" ({u['pages']}쪽 · 썸네일 {u['thumbs_dir']})" if u["pages"] else ""))
        lines.append(f"- 추천은 {Path(run_dir) / 'ref_suggest.json'}에: {{\"source\": \"위 경로\", \"pages\": {{\"1\": [\"look\"], "
                     "\"4\": [\"layout\"]}, \"note\": \"한 줄\"}} (쓰임새 = look·layout·style·drawn·box, 쪽은 PDF 실제 쪽). "
                     "웹이 화면을 열 때 그 추천을 미리 칠해 보여 주고, 넣기는 사람이 누른다. "
                     " 「이미지 화풍」은 쪽째보다 삽화만 잘라야 잘 먹힌다 — 쪽 값에 {\"uses\": [...], \"crops\": [{\"x\": 0.05, \"y\": 0.3, "
                     "\"w\": 0.4, \"h\": 0.5, \"use\": \"style\", \"note\": \"사람 무리 삽화\"}]}로 네모(쪽 비율 0~1, 조금 넉넉히)를 적으면 "
                     "웹 썸네일에 네모가 그려지고 그 부분만 잘라 넣는다. "
                     " 카드 한 칸·「칸 제목」·하단 띠처럼 상자 모양을 이미지 슬라이드에 빌리고 싶으면 그 부분을 use \"box\"(상자)로 자른다 — "
                     "배치는 빌리지 않아 「슬라이드 배치」를 다시 정하지 않는다. 「이미지 화풍」 조각은 슬라이드마다 한 장의 「조각 모음」으로 묶여 붙는다.")

    web = web_decisions(run_dir)
    if web:
        lines.append("\n## 사람이 웹에서 남긴 것 (최근 순 — 에이전트는 이걸 읽고 이어 간다, 지난 관문을 다시 묻지 말 것)")
        lines.extend(f"- {w}" for w in web)

    step = view["next"]
    lines.append("\n## 다음")
    if step.get("kind") == "checkpoint" and is_human(step.get("checkpoint", "")):
        cp = step["checkpoint"]
        lines.append(f"- [사람 대기] waiting_human:{cp}")


        pending_ack = read_any_ack(run_dir, cp)
        if (pending_ack and pending_ack.get("via") in HUMAN_ACK_VIA
                and pending_ack.get("decision") in ("confirm", "skip")
                and not is_stale(run_dir, cp, pending_ack.get("at"))):
            lines.append(
                "  [ack 있음(대시보드/폴더 체크) — 다음 go가 소비] "
                f"via={pending_ack['via']} decision={pending_ack['decision']}"
            )
    lines.append(f"- 왜: {step['why']}")
    lines.append(f"- 다음 커맨드: {step['command']}")
    if step.get("kind") == "checkpoint" and is_human(step.get("checkpoint", "")):
        lines.append("- 사용자에게 안내할 말: 버튼을 누르면 웹이 다음 사람 차례나 에이전트 차례까지 알아서 이어 간다. "
                     "「마치면 알려 달라」·「마쳤나요」라고 하지 말고, 화면에 「에이전트 차례」가 뜨면 불러 달라고 한다.")
    for path in step.get("review", []):
        if Path(path).exists():
            lines.append(f"- 검토: {path}")
    check = human_check_path(run_dir, step)
    if check:

        lines.append(f"- 확인 표시(대시보드 대신): {check} 의 [ ]를 [x]로 바꾸고 go")
    return "\n".join(lines)


_WEB_CHOICE_FILES = {
    "look.json": "레퍼런스와 디자인(「키 컬러」·테마)",
    "slide_form.json": "슬라이드별 그리는 방식",
    "deck_form.json": "「덱 제작 방식」",
    "ref_board.json": "「레퍼런스 배정표」 선택",

    "volume_mode.json": "「분량 기준」", "volume_picks.json": "분량 조정(덜어내기·나누기)",
    "statement_picks.json": "키 메시지 슬라이드", "ref_table.json": "레퍼런스 표(쓰임·확정)",
    "structure_pick.json": "06 「쪽 구조」(부제 줄·쪽 역할)", "theme_plan_pick.json": "07 「테마 구성」",
    "theme_mode.json": "07 레퍼런스 반영 방식", "theme_check.json": "07 에이전트 자기 대조",
    "run_mode.json": "진행 모드(자동·고급)", "trial.json": "07 한 장 먼저 그려 보기",
    "key_message_pick.json": "07 핵심 문장 모양", "ref_check_07_pick.json": "07 레퍼런스와 다른 것(고치기·이대로)",
    "ref_check_11_pick.json": "11 레퍼런스와 다른 것(고치기·이대로)",
    "editable_pptx_pick.json": "13 고칠 수 있게 할 슬라이드", "editable_pptx_review.json": "13 PPT로 옮긴 결과 확인",
    "font_pick.json": "07 글꼴", "review_choice.json": "05 검토 의견(누가 검토)",
}


def web_decisions(run_dir, limit: int = 6) -> list[str]:
    run_dir = Path(run_dir)
    rows: list[tuple[str, str]] = []
    for name in HUMAN_CHECKPOINTS:
        a = read_ack(run_dir, name)
        if a:
            stale = " (그 뒤 결과물이 바뀌어 다시 확인 대기)" if is_stale(run_dir, name, a["at"]) else ""
            what = "확인" if a.get("decision") == "confirm" else "건너뜀"
            rows.append((a["at"][:19], f"{a['at'][5:16].replace('T', ' ')} 관문 {what}: {CHECKPOINT_LABEL.get(name, name)}{stale}"))
    try:
        import rewind
        for r in rewind.history(run_dir):
            t = str(r.get("at") or "")
            rows.append((t, f"{t[5:16].replace('T', ' ')} 되돌아감: {CHECKPOINT_LABEL.get(r.get('gate'), r.get('gate'))} "
                            f"(그 뒤 단계는 다시 거친다 · 이전 run은 runs/.rewind/{Path(run_dir).name}/{r.get('kept')}에 보관)"))
    except Exception:
        pass
    for f, label in _WEB_CHOICE_FILES.items():
        p = run_dir / f
        if p.is_file():
            t = dt.datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")
            rows.append((t, f"{t[5:16].replace('T', ' ')} 고름: {label} ({f})"))
    rows.sort(reverse=True)
    return [r[1] for r in rows[:limit]]


def human_check_path(run_dir, step: dict) -> "str | None":
    if not run_dir or step.get("kind") != "checkpoint" or not is_human(step.get("checkpoint", "")):
        return None
    try:
        import journey_check
        folder = journey_check._folder(Path(run_dir), step["checkpoint"])
    except Exception:
        return None
    return str(Path(folder) / journey_check.CHECK_NAME) if folder else None
