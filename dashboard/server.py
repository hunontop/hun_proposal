# -*- coding: utf-8 -*-
"""실공고 선별 대시보드 — 로컬 서버 (Python stdlib, 무의존).

기능: 수집된 실공고를 표시(A0 모니터링 요원 층) → 사용자가 Go/Hold/Skip + 메모를 남긴다
(이 결정은 실행 트리거가 아니라 **메모**로만 저장됨, feedback.json). 착수(A1)는 클릭이 아니라
공고 카드의 고유번호 복사 버튼 → Claude 채팅에 붙여넣기가 실행 통로다(R8, 2026-07-21).
실행:  python dashboard/server.py   (기본 http://127.0.0.1:8754)
       python dashboard/server.py --port 9000

피드백 스키마(feedback.json):
  { "<bid_no>": {"decision": "go|hold|skip", "memo": "...", "updated_at": "ISO"}, ... }
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
LAST_SEARCH = HERE / "last_search.json"

from build_data import load_bids, items_to_bids, refresh_dday, CORE  # noqa: E402  (path 보강 후 import)

# app/ 엔진 모듈(전부 stdlib만 사용 — 대시보드 무의존 원칙 유지).
sys.path.insert(0, str(HERE.parent / "app"))

sys.path.insert(0, str(HERE.parent / "proposal_system" / "scripts"))
import pipeline_state  # noqa: E402  (현황 표시 — 상태머신 resolve로 다음 단계/이어가기 CLI 노출)
import deck_form  # noqa: E402  (마찰 74 덱 형태 — run 화면에서 고른다)
import ref_board  # noqa: E402  (마찰 73 레퍼런스 장 표 — run 화면에서 후보를 고른다)
import style_review  # noqa: E402  (마찰 61 문체 교정안 — run 화면에서 한 번에 답한다)
import journey_folders  # noqa: E402  (여정 폴더 — run 화면의 여정 목록)
import journey_check  # noqa: E402  (관문별 검토_체크.md — 폴더 체크와 웹 버튼은 같은 급 통로)
import imagedeck  # noqa: E402  (W28 이미지 라우트 — imagedeck_ack 카드의 검수 scaffold 생성)

INDEX = HERE / "index.html"
RUN_PAGE = HERE / "run.html"   # 1.14: run 하나의 여정·체크·선택을 웹에서(md 체크와 병행)
FEEDBACK = HERE / "feedback.json"
VALID_DECISIONS = {"go", "hold", "skip", ""}
VALID_ACK_DECISIONS = {"confirm", "skip"}
SKIPPABLE_ACK_GATES = ("design_refs", "skeleton_review", "wireframe_review", "theme_confirm")
ROOT = HERE.parent
RUNS = ROOT / "proposal_system" / "workspace" / "runs"
# NORTHSTAR 결정 13(W25): 분석카드/프롬프트 산출물을 workspace/analysis로 통합(run들과 나란히).
# 쓰기는 새 위치만(az.ANALYSIS_DIR도 동일하게 이전됨). 읽기는 새 위치 우선 + 레거시(vendor) 폴백.
ANALYSIS = ROOT / "proposal_system" / "workspace" / "analysis"
ANALYSIS_LEGACY = CORE / "analysis"
SAFE_BID = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
# 마찰 58: 브리프로 시작한 run은 이름에 한글이 들어간다(예: lecture-예시강의-시험1220). run 이름은
# 글자·숫자(유니코드)·점·밑줄·하이픈만 — 경로 구분자는 여전히 막는다(아래 부모 폴더 검사도 그대로).
SAFE_RUN = re.compile(r"^[\w.-]{1,120}$")


# 마찰 55: 서버는 엔진 모듈을 시작할 때 한 번만 읽는다. 켜 둔 채 엔진을 올리면 옛 코드로 돈다.
# 시작 시각의 엔진 버전과 파일 시각을 적어 두고, 화면이 물을 때마다 비교해 「다시 켜 주세요」를 띄운다.
_ENGINE_GLOBS = ("dashboard/*.py", "dashboard/index.html", "proposal_system/scripts/*.py",
                 "app/*.py", "app/render/*.py")


def _engine_version() -> str:
    try:
        return (HERE.parent / "VERSION").read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        return "?"


def _engine_mtime() -> float:
    latest = 0.0
    for pattern in _ENGINE_GLOBS:
        for f in HERE.parent.glob(pattern):
            try:
                latest = max(latest, f.stat().st_mtime)
            except OSError:
                pass
    return latest


STARTED_VERSION = _engine_version()
STARTED_MTIME = _engine_mtime()


def engine_status() -> dict:
    """지금 디스크의 엔진이 서버를 켠 뒤에 바뀌었는지(마찰 55)."""
    now_version = _engine_version()
    changed = now_version != STARTED_VERSION or _engine_mtime() > STARTED_MTIME + 1
    return {
        "version": STARTED_VERSION, "disk_version": now_version, "stale": changed,
        "message": ((f"엔진이 바뀌었습니다(켤 때 {STARTED_VERSION} → 지금 {now_version}). "
                     if now_version != STARTED_VERSION else
                     f"대시보드를 켠 뒤에 엔진 파일이 바뀌었습니다(엔진 {now_version}). ")
                    + "이 화면은 옛 코드로 돌고 있으니 대시보드를 껐다가 다시 켜 주세요.")
        if changed else "",
    }


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def load_feedback() -> dict:
    if FEEDBACK.exists():
        try:
            data = json.loads(FEEDBACK.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {}
            for entry in data.values():
                if isinstance(entry, dict):
                    entry.setdefault("reviewed", False)
            return data
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_feedback(data: dict) -> None:
    FEEDBACK.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def current_bids() -> tuple[list, dict]:
    """마지막 검색 결과가 있으면 그것을, 없으면 digest 기반 기본 목록을 반환."""
    if LAST_SEARCH.exists():
        try:
            d = json.loads(LAST_SEARCH.read_text(encoding="utf-8"))
            bids = refresh_dday(d.get("bids", []))
            return _attach_pipeline_status(bids), {
                "query": d.get("query"), "days": d.get("days"), "ts": d.get("ts"),
                "expired": sum(1 for b in bids if b.get("expired")),
            }
        except (json.JSONDecodeError, OSError):
            pass
    bids = refresh_dday(load_bids())
    return _attach_pipeline_status(bids), {
        "query": None, "expired": sum(1 for b in bids if b.get("expired")),
    }


def run_search(query: str) -> dict:
    """AND/OR 불리언 쿼리로 라이브 수집 → DB 적재 → 대시보드 bid 목록 반환."""
    import datetime as _dt
    import importlib.util

    spec = importlib.util.spec_from_file_location("_collector_run", CORE / "collector.py")
    col = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(col)  # type: ignore

    env = col.load_env(str(CORE / ".env"))
    key = env.get("DATA_GO_KR_API_KEY", "")
    if not key or "여기에" in key:
        return {"error": "API 키 미설정 (.env DATA_GO_KR_API_KEY)"}

    days, merged = col.collect_query(key, query)
    con = col.init_db()
    try:
        new_rows = col.upsert(con, merged)
        col.write_digest(days, new_rows, len(merged), keyword_label=query)
    finally:
        con.close()
    bids = _attach_pipeline_status(items_to_bids(merged))
    out = {"query": query, "days": days, "count": len(bids),
           "ts": _now(), "bids": bids}
    LAST_SEARCH.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def _load_analyzer():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_analyzer", CORE / "analyzer.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore
    return mod


def _clean(s):
    """surrogate(과거 인코딩 손실 적재분)·인코딩 불가 문자 제거 — UTF-8 안전화."""
    if not isinstance(s, str):
        return s
    return s.encode("utf-8", "ignore").decode("utf-8")


def run_analyze(bid_no: str) -> dict:
    """stage 2(첨부 다운/파싱) + stage 3(분석 프롬프트 조립). 분석카드(있으면) 동봉.

    카드(.md)는 LLM 세션이 생성 — 여기서는 결정적 백본만 돌리고 카드 존재 여부를 알린다.
    """
    import json as _json
    az = _load_analyzer()
    row = az.find_bid(bid_no)
    if not row:
        return {"error": f"공고 '{bid_no}' 를 DB에서 찾지 못함(검색으로 먼저 수집 필요)"}
    bno, raw_json = row
    raw = _json.loads(raw_json)
    body, manifest = az.combined_text(bno, raw)            # stage 2: 다운로드+파싱(네트워크)
    prompt = _clean(az.build_prompt(raw, body, manifest))  # stage 3: 프롬프트
    safe = bno.replace("/", "_")
    az.os.makedirs(az.ANALYSIS_DIR, exist_ok=True)
    prompt_path = Path(az.ANALYSIS_DIR) / f"{safe}_프롬프트.txt"
    prompt_path.write_text(prompt, encoding="utf-8")
    card_path = Path(az.ANALYSIS_DIR) / f"{safe}_분석카드.md"
    card = card_path.read_text(encoding="utf-8") if card_path.exists() else None
    facts = az.deterministic_facts(raw)
    return {
        "bid_no": bno,
        "bid_name": _clean(raw.get("bidNtceNm")),
        "facts": [{"k": k, "v": _clean(v)} for k, v in facts],
        "manifest": [_clean(m) for m in manifest],
        "attachments": len(manifest),
        "prompt_path": str(prompt_path),
        "prompt_chars": len(prompt),
        "prompt": prompt,                 # 사람이 LLM에 붙여넣을 프롬프트 전문
        "card_exists": card is not None,
        "card_md": card,
    }


def save_card(bid_no: str, card_md: str) -> dict:
    """사람이 LLM에서 받은 분석카드(.md)를 저장."""
    az = _load_analyzer()
    safe = bid_no.replace("/", "_")
    az.os.makedirs(az.ANALYSIS_DIR, exist_ok=True)
    path = Path(az.ANALYSIS_DIR) / f"{safe}_분석카드.md"
    path.write_text(_clean(card_md), encoding="utf-8")
    return {"ok": True, "bid_no": bid_no, "path": str(path), "chars": len(card_md)}


class RequestError(ValueError):
    pass


def _validated_bid_no(value) -> str:
    bid_no = str(value or "").strip()
    safe = bid_no.replace("/", "_").replace("\\", "_")
    if not bid_no or not SAFE_BID.fullmatch(safe) or ".." in safe:
        raise RequestError("bid_no는 영문, 숫자, 점, 밑줄, 하이픈만 사용할 수 있습니다")
    return safe


def _validated_run_dir(value) -> Path:
    run_id = str(value or "").strip()
    if not run_id or not SAFE_RUN.fullmatch(run_id) or ".." in run_id:
        raise RequestError("run_id는 글자, 숫자, 점, 밑줄, 하이픈만 사용할 수 있습니다")
    run = (RUNS / run_id).resolve()
    if run.parent != RUNS.resolve():
        raise RequestError("안전하지 않은 run 경로입니다")
    if not run.is_dir():
        raise FileNotFoundError(f"run을 찾지 못했습니다: {run_id}")
    return run


def write_checkpoint_ack(run_id, gate, decision) -> dict:
    """사람 전속 관문 ack 기록 — **대시보드만 쓴다**(파이프라인·세션은 생성 금지, W27 D4)."""
    run = _validated_run_dir(run_id)
    gate = str(gate or "").strip()
    decision = str(decision or "").strip().lower()
    if gate not in pipeline_state.HUMAN_CHECKPOINTS:
        raise RequestError("gate는 사람 전속 관문이어야 합니다")
    if decision not in VALID_ACK_DECISIONS:
        raise RequestError("decision은 confirm 또는 skip이어야 합니다")
    if decision == "skip" and gate not in SKIPPABLE_ACK_GATES:
        raise RequestError("이 관문은 건너뛸 수 없습니다")
    ack_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="microseconds")
    ack = {"gate": gate, "decision": decision, "at": ack_at, "via": "dashboard"}
    path = pipeline_state.ack_path(run, gate)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"ok": True, "run_id": run.name, "ack": ack, "path": str(path)}


def request_imagedeck_review(run_id) -> dict:
    """W28 Q2 [Claude 검수 요청] — 장별 정본 대조표(imagedeck_review.md)를 결정론 생성한다.

    대시보드는 LLM을 부르지 않는다 — scaffold만 만든다(세션 Claude가 이미지 Read 후 채움).
    사람이 '바로 정독'을 택하면 이 버튼을 안 누르고 검토 완료(imagedeck_ack)로 직행하면 된다.
    """
    run = _validated_run_dir(run_id)
    try:
        rep = imagedeck.review_scaffold(run)
    except imagedeck.ImagedeckError as exc:
        raise RequestError(str(exc))
    return {"ok": True, "run_id": run.name, "review_md": rep["out"], "slides": rep["slides"]}


def _find_analysis_file(filename: str) -> Path:
    """분석카드/프롬프트 읽기: 새 위치(workspace/analysis) 우선, 없으면 레거시(vendor) 폴백.

    쓰기는 항상 새 위치(ANALYSIS)만 사용한다 — 이 함수는 읽기 전용 조회다.
    """
    new_path = ANALYSIS / filename
    if new_path.is_file():
        return new_path
    legacy_path = ANALYSIS_LEGACY / filename
    if legacy_path.is_file():
        return legacy_path
    return new_path


def _image_workorder(run: Path) -> "dict | None":
    """design_spec.json → 이미지 분업 지시서 요약 (W27 P2 — 검토 대기 카드에 표면화).

    사람이 검토 시점에 봐야 할 수급 분담: user_asset(사람 제공)·client_asset(발주처 자산)·
    web_sample(웹 검색)·codex_gen(생성 큐)·none(사유 있는 생략). 실패는 삼킨다(부가 정보).
    """
    try:
        spec = json.loads((run / "design_spec.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    default_route = {"evidence": "user_asset", "mood": "codex_gen", "conceptual": "codex_gen"}
    routes: dict[str, list[str]] = {}
    none_n = 0
    for ent in spec.get("slides") or []:
        if not isinstance(ent, dict):
            continue
        kind = ent.get("image_kind")
        sid = str(ent.get("slide_id") or "?")
        if kind == "none":
            none_n += 1
            continue
        if kind not in ("evidence", "mood", "conceptual"):
            continue
        route = ent.get("source_route") or default_route[kind]
        routes.setdefault(route, []).append(sid)
    if not routes and not none_n:
        return None
    return {
        "user_asset": routes.get("user_asset", []),
        "client_asset": routes.get("client_asset", []),
        "web_sample": routes.get("web_sample", []),
        "codex_gen": routes.get("codex_gen", []),
        "none": none_n,
    }


def _run_status_summary(run: Path) -> "dict | None":
    """run의 상태머신 현황 한 줄 + 이어가기 CLI (대시보드→CLI 핸드오프 · 이후엔 현황 표시).

    엔진 신규 로직 없음 — pipeline_state.resolve의 next를 사람이 읽는 라벨로 옮기기만 한다.
    실패는 삼킨다(현황은 부가 정보 — bids 목록을 막지 않는다).
    """
    try:
        nxt = pipeline_state.resolve(run).get("next") or {}
    except Exception:
        return None
    kind = nxt.get("kind")
    human_gate = None
    human_label = None
    human_acked = False
    human_skippable = False
    if kind == "done":
        label = "완료 · ship 단계"
    elif kind == "checkpoint":
        cp = nxt.get("checkpoint")
        human = pipeline_state.is_human(cp)
        ack = pipeline_state.read_ack(run, cp) if human else None
        if human:
            human_label = pipeline_state.CHECKPOINT_LABEL.get(cp, cp or "관문")
            if str(nxt.get("why") or "").startswith("[재무장]"):
                human_label = "[재무장] " + human_label
            ack_stale = pipeline_state.is_stale(run, cp, ack["at"]) if ack is not None else None
            human_acked = ack is not None and ack_stale is None
            human_gate = None if human_acked else cp
            human_skippable = human_gate in SKIPPABLE_ACK_GATES
            label = ("검토 기록됨: " if human_acked else "검토 대기: ") + human_label
        else:
            opt = cp in getattr(pipeline_state, "OPTIONAL_CHECKPOINTS", ())
            label = ("선택 관문 대기: " if opt else "관문 대기: ") + pipeline_state.CHECKPOINT_LABEL.get(cp, cp or "관문")
    elif kind == "llm":
        label = "LLM 산출 대기 (핸드오프)"
    elif kind == "command":
        stg = nxt.get("stage")
        label = "진행 중 · 다음: " + pipeline_state.STAGE_LABEL.get(stg, stg or "다음 단계")
    else:
        label = "상태 미상"
    workorder = _image_workorder(run) if human_gate == "design_refs" else None
    return {
        "label": label, "cli": nxt.get("command"), "kind": kind,
        "human_gate": human_gate, "human_label": human_label, "human_acked": human_acked,
        "human_skippable": human_skippable,
        "image_workorder": workorder,
    }


def _attach_pipeline_status(bids: list) -> list:
    """공고 경로를 allowlist 문자로 제한해 분석카드/생성덱 존재 상태를 붙인다.

    run이 시작됐으면 상태머신 현황(다음 단계 라벨)과 **이어가기 CLI 명령**도 붙인다 —
    대시보드에서 시작해 자연스럽게 CLI로 넘어가고, 이후 대시보드는 현황을 보여주는 흐름."""
    enriched = []
    for source in bids:
        bid = dict(source)
        raw_bid = str(bid.get("bid_no") or bid.get("id") or "").strip()
        safe_bid = raw_bid.replace("/", "_").replace("\\", "_")
        if SAFE_BID.fullmatch(safe_bid) and ".." not in safe_bid:
            card = _find_analysis_file(f"{safe_bid}_분석카드.md").resolve()
            deck = (RUNS / f"gen_{safe_bid}" / "deck.html").resolve()
            bid["has_card"] = (
                card.parent in (ANALYSIS.resolve(), ANALYSIS_LEGACY.resolve())
                and card.is_file()
            )
            expected_run = (RUNS / f"gen_{safe_bid}").resolve()
            bid["has_deck"] = (
                deck.parent == expected_run
                and expected_run.parent == RUNS.resolve()
                and deck.is_file()
            )
            bid["deck_url"] = f"/generated/gen_{safe_bid}/deck.html" if bid["has_deck"] else None
            # 현황 + 이어가기 CLI (run이 시작된 공고만). 실패해도 목록은 그대로.
            bid["run_name"] = None
            bid["stage_label"] = None
            bid["next_cli"] = None
            bid["human_gate"] = None
            bid["human_label"] = None
            bid["human_acked"] = False
            if expected_run.is_dir() and expected_run.parent == RUNS.resolve():
                bid["run_name"] = f"gen_{safe_bid}"
                summ = _run_status_summary(expected_run)
                if summ:
                    bid["stage_label"] = summ["label"]
                    bid["next_cli"] = summ["cli"]
                    bid["human_gate"] = summ["human_gate"]
                    bid["human_label"] = summ["human_label"]
                    bid["human_acked"] = summ["human_acked"]
                    bid["human_skippable"] = summ.get("human_skippable", False)
                    bid["image_workorder"] = summ.get("image_workorder")
        else:
            bid["has_card"] = False
            bid["has_deck"] = False
            bid["deck_url"] = None
            bid["run_name"] = None
            bid["stage_label"] = None
            bid["next_cli"] = None
            bid["human_gate"] = None
            bid["human_label"] = None
            bid["human_acked"] = False
        enriched.append(bid)
    return enriched


def brief_runs() -> list:
    """마찰 58⑵: 브리프로 시작한 run(공고 목록에 없다)을 카드 모양으로 — 현황·사람 관문 버튼을 보이게.

    `_tmp_`로 시작하는 시험 사본은 뺀다. 실패한 run은 조용히 건너뛴다(목록은 부가 정보).
    """
    out = []
    if not RUNS.is_dir():
        return out
    for run in sorted(RUNS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not run.is_dir() or run.name.startswith(("_tmp", ".")) or not SAFE_RUN.fullmatch(run.name):
            continue
        try:
            state = pipeline_state.load(run)
        except Exception:
            continue
        inp = state.get("input") or {}
        if inp.get("kind") != "brief":
            continue
        summ = _run_status_summary(run) or {}
        out.append({
            "id": f"run:{run.name}", "kind": "brief", "bid_no": run.name,
            "bid_name": f"[브리프] {Path(str(inp.get('ref') or run.name)).name}",
            "inst_name": "브리프로 시작한 run", "budget_label": "-", "dday": "진행", "close_dt": "",
            "detail_url": "", "has_card": False, "has_deck": False, "deck_url": None,
            "run_name": run.name, "stage_label": summ.get("label"), "next_cli": summ.get("cli"),
            "human_gate": summ.get("human_gate"), "human_label": summ.get("human_label"),
            "human_acked": summ.get("human_acked", False), "human_skippable": summ.get("human_skippable", False),
            "check_path": pipeline_state.human_check_path(
                run, {"kind": "checkpoint", "checkpoint": summ.get("human_gate")}) if summ.get("human_gate") else None,
        })
    return out


# ---------------------------------------------------------------------------
# 1.14 run 화면 — 여정을 웹에서 보고 체크·선택한다(md 파일 체크와 같은 급 통로, 둘 중 먼저 온 쪽).
# ---------------------------------------------------------------------------

_SERVE_TYPES = {".html": "text/html; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml",
                ".md": "text/plain; charset=utf-8", ".json": "application/json; charset=utf-8",
                ".css": "text/css; charset=utf-8"}


def run_file(run_id: str, rel: str) -> "tuple[bytes, str]":
    """run 폴더 안의 파일만 내준다(경로 탈출 차단). 반환 (내용, Content-Type)."""
    run = _validated_run_dir(run_id)
    target = (run / rel).resolve()
    if run.resolve() not in target.parents or not target.is_file():
        raise FileNotFoundError(rel)
    ctype = _SERVE_TYPES.get(target.suffix.lower())
    if ctype is None:
        raise RequestError("내줄 수 없는 파일 종류입니다")
    return target.read_bytes(), ctype


def _rel_url(run: Path, path: "Path | None") -> "str | None":
    if not path or not Path(path).is_file():
        return None
    from urllib.parse import quote
    rel = Path(path).resolve().relative_to(run.resolve()).as_posix()
    return f"/runs/{quote(run.name)}/{quote(rel)}"


def run_summary(run_id: str) -> dict:
    """run 화면 한 장에 필요한 것 전부 — 현황·덱 형태·여정·레퍼런스 장 표·문체 교정안."""
    run = _validated_run_dir(run_id)
    summ = _run_status_summary(run) or {}
    gate = summ.get("human_gate")
    try:
        nxt = pipeline_state.resolve(run).get("next") or {}
    except Exception:
        nxt = {}
    current_key = journey_check.GATE_FOLDER_KEY.get(nxt.get("checkpoint") or "")
    journey = []
    for key, name in journey_folders.FOLDERS.items():
        folder = journey_folders.folder_path(run, key)
        gate_here = next((g for g, k in journey_check.GATE_FOLDER_KEY.items() if k == key), None)
        chk = journey_check.read(run, gate_here) if gate_here else None
        journey.append({
            "key": key, "name": name.split("_", 1)[-1], "exists": folder.is_dir(),
            "current": key == current_key,
            "view_url": _rel_url(run, folder / journey_folders.OUTPUT_VIEW_NAME),
            "guide_url": _rel_url(run, folder / journey_folders.MANUAL_NAME),
            "check_url": _rel_url(run, folder / journey_check.CHECK_NAME),
            "check_done": bool(chk and (chk.get("review_done") or chk.get("skip_done"))),
            "gate": gate_here,
        })
    board = None
    try:
        doc = ref_board.load(run)
    except ref_board.RefBoardError:
        doc = None
    if doc:
        titles = {str(s.get("n")): s.get("title") for s in ref_board._slides(run)}
        chosen = {str(k): v for k, v in (doc.get("chosen") or {}).items()}
        view = journey_folders.folder_path(run, "06") / ref_board.VIEW_NAME
        board = {"view_url": _rel_url(run, view) or _rel_url(run, run / ref_board.DIRNAME / ref_board.VIEW_NAME),
                 "slides": [{"n": str(e.get("n")), "title": titles.get(str(e.get("n")), ""),
                             "recommended": e.get("recommended"), "chosen": chosen.get(str(e.get("n"))),
                             "candidates": [{"key": str(c.get("key")),
                                             "approach": ref_board.APPROACHES.get(c.get("approach"), c.get("approach")),
                                             "why": c.get("why") or ""} for c in e.get("candidates") or []]}
                            for e in doc.get("slides") or [] if isinstance(e, dict)]}
    style = None
    story = run / "storyline.json"
    if story.is_file():
        try:
            items = style_review.awaiting_answer(run, story)
        except Exception:
            items = None
        if items:
            style = {"items": [{"no": i, "id": it["id"], "before": it["before"], "after": it["after"],
                                "reason": it.get("reason") or ""} for i, it in enumerate(items, 1)]}
    df = deck_form.load(run)
    return {
        "run": run.name, "engine": engine_status(),
        "status": {"label": summ.get("label"), "next_cli": summ.get("cli"), "human_gate": gate,
                   "human_label": summ.get("human_label"), "human_skippable": summ.get("human_skippable", False),
                   "human_acked": summ.get("human_acked", False),
                   "check_path": pipeline_state.human_check_path(run, {"kind": "checkpoint", "checkpoint": gate})
                   if gate else None},
        "deck_form": {"value": df, "text": deck_form.describe(df),
                      "draw_options": deck_form.DRAW, "ask": deck_form.ASK},
        "journey": journey, "overview_url": _rel_url(run, journey_folders.journey_root(run) / journey_folders.OVERVIEW_NAME),
        "deck_url": _rel_url(run, run / "deck.html"), "images_url": _rel_url(run, run / "deck.images.html"),
        "final_url": _rel_url(run, run / "deck.final.html"),
        "ref_board": board, "style": style, "skeleton": _skeleton_view(run),
    }


def set_deck_form(run_id, draw, motion) -> dict:
    run = _validated_run_dir(run_id)
    try:
        doc = deck_form.record(run, str(draw or ""), motion, by="dashboard")
    except deck_form.DeckFormError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "deck_form": doc, "text": deck_form.describe(doc)}


PIPELINE = ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py"


def _pipeline(*argv: str, timeout: int = 180) -> "subprocess.CompletedProcess":
    """엔진 CLI를 따로 띄워 돌린다(서버가 켜 둔 옛 모듈이 아니라 디스크의 엔진으로 — 마찰 55와 같은 이유)."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, str(PIPELINE), *argv], cwd=str(ROOT), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)


def pick_ref_board(run_id, spec) -> dict:
    run = _validated_run_dir(run_id)
    try:
        chosen = ref_board.pick(run, str(spec or ""))
        folder = journey_folders.folder_path(run, "06")
        ref_board.apply(run, folder if folder.is_dir() else None)
    except ref_board.RefBoardError as exc:
        raise RequestError(str(exc)) from exc
    # 1.15: 뼈대가 아직 없으면 고른 방식·스케치가 실린 뼈대 지시문을 바로 다시 만든다(세션이 그것으로 뼈대를 정한다).
    if (run / "deck.json").is_file() and not (run / "wireframe.json").is_file():
        proc = _pipeline("wireframe", "--bundle", "--run", run.name)
        if proc.returncode != 0:
            return {"ok": True, "chosen": chosen,
                    "next": "골랐습니다. 뼈대 지시문은 다시 만들지 못했습니다: " + (proc.stderr or proc.stdout)[-300:]}
        return {"ok": True, "chosen": chosen, "rebundled": True,
                "next": "골랐습니다. 뼈대 지시문에 반영했습니다 — 세션에게 「go」라고 하면 이 선택으로 뼈대를 정합니다."}
    if (run / "wireframe.json").is_file():
        return {"ok": True, "chosen": chosen,
                "next": "골랐습니다. 뼈대가 이미 있어 그대로입니다 — 바꾼 장을 다시 정하려면 세션에게 알려 주세요."}
    return {"ok": True, "chosen": chosen, "next": "골랐습니다. 뼈대 단계에서 쓰입니다."}


def start_bid_run(bid_no) -> dict:
    """1.16(사용자 정책 변경 2026-12-21): 웹에서는 공고 카드의 「착수」 클릭으로도 run을 시작한다.

    채팅에 번호를 붙여 넣는 길도 그대로다. 이미 시작한 공고면 그 run 화면을 돌려준다.
    """
    safe = _validated_bid_no(bid_no)
    name = f"gen_{safe}"
    from urllib.parse import quote
    url = f"/run/{quote(name)}"
    if (RUNS / name).is_dir():
        return {"ok": True, "run": name, "url": url, "existed": True, "next": "이미 시작한 공고입니다 - run 화면으로 갑니다."}
    proc = _pipeline("start", "--bid", safe, "--mode", "direct", "--selected-by", "dashboard")
    if proc.returncode != 0 or not (RUNS / name).is_dir():
        raise RequestError("착수하지 못했습니다: " + (proc.stderr or proc.stdout)[-400:])
    return {"ok": True, "run": name, "url": url,
            "next": f"착수했습니다. 세션(Claude)에게 「{name} run go」라고 하면 이어 갑니다."}


def list_runs() -> list:
    """run 화면의 run 고르기 목록 — 최근 것부터(시험 사본 _tmp 제외)."""
    out = []
    if not RUNS.is_dir():
        return out
    for run in sorted(RUNS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not run.is_dir() or run.name.startswith(("_", ".")) or not (run / "pipeline_state.json").is_file():
            continue
        try:
            inp = pipeline_state.load(run).get("input") or {}
        except Exception:
            inp = {}
        out.append({"run": run.name, "kind": inp.get("kind") or "?"})
    return out


def _skeleton_view(run: Path) -> "dict | None":
    p = run / "skeleton.json"
    if not p.is_file():
        # 골격 전(메시지맵 단계 등)이라도 브리프에 장 목록이 있으면 그것이 골격이 된다 — 미리 보여 준다(1.11·1.16).
        brief = run / "brief.md"
        if brief.is_file():
            import skeleton as _sk
            outline = _sk.outline_from_brief(brief.read_text(encoding="utf-8"))
            if outline:
                return {"scenario": _sk.OUTLINE_SCENARIO, "editable": False, "planned": True,
                        "slides": [{"src": i, "section": "", "title": o["title"], "message": o.get("message", ""),
                                    "template_id": "image_board" if o.get("capture") else "", "example": False,
                                    "bullets": len(o.get("bullets") or [])} for i, o in enumerate(outline, 1)]}
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    slides = [s for s in doc.get("slides") or [] if isinstance(s, dict)]
    return {"scenario": (doc.get("meta") or {}).get("scenario"),
            "editable": not (run / "storyline.json").is_file(),
            "slides": [{"src": s.get("n"), "section": s.get("section") or "", "title": s.get("title") or "",
                        "message": s.get("message") or "", "template_id": s.get("template_id") or "",
                        "example": bool(s.get("example")), "bullets": len(s.get("bullets") or [])} for s in slides]}


def save_skeleton(run_id, rows) -> dict:
    """1.16: run 화면에서 고친 골격(빼기·순서·제목·핵심·추가)을 skeleton.json에 쓴다 — 사람의 편집.

    내용(storyline)이 생기기 전에만 받는다. 고친 장은 원래 장의 나머지(예시 칸·메모)를 지닌다. 새 장은 빈 예시 장.
    저장 뒤 go를 한 번 돌려 미리보기(deck.html)를 고친 구성으로 다시 그린다(골격은 다시 만들지 않는다, 1.9.1).
    """
    run = _validated_run_dir(run_id)
    p = run / "skeleton.json"
    if not p.is_file():
        raise RequestError("아직 골격(skeleton.json)이 없습니다")
    if (run / "storyline.json").is_file():
        raise RequestError("이미 내용(storyline)이 만들어졌습니다 - 골격 대신 내용을 고쳐야 합니다")
    if not isinstance(rows, list) or not rows:
        raise RequestError("장이 하나도 없습니다")
    doc = json.loads(p.read_text(encoding="utf-8"))
    by_src = {s.get("n"): s for s in doc.get("slides") or [] if isinstance(s, dict)}
    out = []
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            raise RequestError("장 형식이 잘못됐습니다")
        title = str(r.get("title") or "").strip()
        if not title:
            raise RequestError(f"{i}번째 장에 제목이 없습니다")
        base = dict(by_src.get(r.get("src")) or {"bullets": [], "example": True, "flag": ["실데이터로 교체 필요"]})
        base.update({"n": i, "title": title, "message": str(r.get("message") or "").strip(),
                     "section": str(r.get("section") or "").strip()})
        out.append(base)
    (run / "skeleton.web_bak.json").write_text(p.read_text(encoding="utf-8"), encoding="utf-8")
    doc["slides"] = out
    doc.setdefault("meta", {})["edited_on_web"] = _now()
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    proc = _pipeline("render", "--run", run.name, "--storyline", str(p), "--skeleton")
    redrawn = proc.returncode == 0
    return {"ok": True, "slides": len(out), "redrawn": redrawn,
            "next": ("저장하고 미리보기를 다시 그렸습니다." if redrawn else
                     "저장했습니다. 미리보기는 다음 go에서 다시 그립니다.")}


BRIEFS = ROOT / "proposal_system" / "workspace" / "briefs"   # 1.15 웹에서 붙여 넣은 브리프


def start_brief_run(name, text, mode="direct") -> dict:
    """1.15: 웹에서 브리프를 붙여 넣어 run을 시작한다(공고 착수는 종전대로 채팅 — R8).

    브리프는 workspace/briefs/<이름>.md에 저장하고 `start --brief`를 돌린다. 이후 공정(go)은 세션이 잇는다.
    """
    name = str(name or "").strip()
    text = str(text or "")
    if not name or not SAFE_RUN.fullmatch(name) or ".." in name or name.startswith(("_", ".")):
        raise RequestError("run 이름은 글자·숫자·점·밑줄·하이픈으로(맨 앞에 _ · . 금지)")
    if len(text.strip()) < 20:
        raise RequestError("브리프가 너무 짧습니다 - 무엇을 만들지 몇 줄이라도 적어 주세요")
    if mode not in pipeline_state.MODES:
        raise RequestError(f"모드는 {', '.join(pipeline_state.MODES)} 중 하나")
    if (RUNS / name).exists():
        raise RequestError(f"이미 있는 run 이름입니다: {name}")
    BRIEFS.mkdir(parents=True, exist_ok=True)
    brief = BRIEFS / f"{name}.md"
    brief.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    proc = _pipeline("start", "--brief", str(brief), "--mode", mode, "--run-name", name, "--selected-by", "dashboard")
    if proc.returncode != 0 or not (RUNS / name).is_dir():
        raise RequestError("시작하지 못했습니다: " + (proc.stderr or proc.stdout)[-400:])
    from urllib.parse import quote
    return {"ok": True, "run": name, "url": f"/run/{quote(name)}",
            "next": f"시작했습니다. 이제 세션(Claude)에게 「{name} run go」라고 하면 이어 갑니다."}


def pick_style(run_id, pick) -> dict:
    run = _validated_run_dir(run_id)
    story = run / "storyline.json"
    if not story.is_file():
        raise RequestError("storyline.json이 없습니다")
    try:
        rep = style_review.apply_pick(run, story, str(pick or ""))
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "applied": [i["id"] for i in rep["applied"]], "skipped": rep["skipped"],
            "total": rep["total"]}


def open_output_folder(bid_no) -> dict:
    """검증된 공고의 기존 run 디렉터리를 호스트 파일 탐색기로 연다."""
    safe_bid = _validated_bid_no(bid_no)
    run_dir = (RUNS / f"gen_{safe_bid}").resolve()
    if run_dir.parent != RUNS.resolve():
        raise RequestError("안전하지 않은 run 경로입니다")
    if not run_dir.is_dir():
        raise FileNotFoundError(f"출력 폴더를 찾지 못했습니다: gen_{safe_bid}")

    if sys.platform == "win32":
        try:
            # explorer.exe는 폴더를 정상적으로 열고도 1로 끝날 수 있어 기다리거나
            # 종료코드를 성공 판정에 사용하지 않고 프로세스 시작만 확인한다.
            subprocess.Popen(
                ["explorer.exe", str(run_dir)],
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as explorer_error:
            startfile = getattr(os, "startfile", None)
            if startfile is None:
                raise RuntimeError(f"Windows 파일 탐색기를 시작할 수 없습니다: {explorer_error}") from explorer_error
            try:
                startfile(str(run_dir))
            except OSError as startfile_error:
                raise RuntimeError(
                    f"Windows 파일 탐색기를 시작할 수 없습니다: {startfile_error}"
                ) from startfile_error
        return {"ok": True, "path": str(run_dir)}

    commands = ("open", "xdg-open") if sys.platform == "darwin" else ("xdg-open", "open")
    launch_errors = []
    for command in commands:
        executable = shutil.which(command)
        if not executable:
            continue
        try:
            subprocess.Popen(
                [executable, str(run_dir)],
                shell=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return {"ok": True, "path": str(run_dir)}
        except OSError as exc:
            launch_errors.append(f"{command}: {exc}")
    detail = "; ".join(launch_errors) or "xdg-open/open 실행 파일 없음"
    raise RuntimeError(f"파일 탐색기를 시작할 수 없습니다: {detail}")


class Handler(BaseHTTPRequestHandler):
    def _send(
        self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
        headers: dict | None = None,
    ) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):  # noqa: N802
        path = unquote(urlparse(self.path).path)
        if path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/bids":
            bids, meta = current_bids()
            meta["engine"] = engine_status()
            self._json(200, {"bids": bids, "feedback": load_feedback(), "meta": meta,
                             "brief_runs": brief_runs()})
        elif path == "/api/feedback":
            self._json(200, load_feedback())
        elif path.startswith("/run/"):
            self._send(200, RUN_PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/runs":
            self._json(200, {"runs": list_runs()})
        elif path == "/api/run":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                self._json(200, run_summary((q.get("id") or [""])[0]))
            except RequestError as e:
                self._json(400, {"error": str(e)})
            except FileNotFoundError as e:
                self._json(404, {"error": str(e)})
        elif path.startswith("/runs/"):
            parts = path.split("/", 3)
            try:
                if len(parts) < 4:
                    raise FileNotFoundError(path)
                body, ctype = run_file(parts[2], parts[3])
                self._send(200, body, ctype)
            except RequestError as e:
                self._json(403, {"error": str(e)})
            except FileNotFoundError:
                self._json(404, {"error": "not found"})
        elif re.fullmatch(
            r"/generated/gen_[A-Za-z0-9._-]{1,100}/deck\.(?:html|pptx)", path
        ):
            run_name = path.split("/")[2]
            artifact_name = path.rsplit("/", 1)[-1]
            deck = (RUNS / run_name / artifact_name).resolve()
            expected_parent = (RUNS / run_name).resolve()
            if deck.parent != expected_parent or expected_parent.parent != RUNS.resolve():
                self._json(403, {"error": "unsafe path"})
            elif deck.is_file():
                if artifact_name == "deck.pptx":
                    self._send(
                        200, deck.read_bytes(),
                        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                        {"Content-Disposition": f'attachment; filename="{run_name}_deck.pptx"'},
                    )
                else:
                    self._send(200, deck.read_bytes(), "text/html; charset=utf-8")
            else:
                self._json(404, {"error": "generated deck not found"})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        if self.path not in (
            "/api/feedback", "/api/search", "/api/analyze", "/api/card",
            "/api/open-folder", "/api/ack", "/api/imagedeck-review",
            "/api/deck-form", "/api/ref-board-pick", "/api/style-pick", "/api/start-brief",
            "/api/start-bid", "/api/skeleton",
        ):
            self._json(404, {"error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "bad json"})
            return
        if self.path == "/api/ack":
            try:
                self._json(200, write_checkpoint_ack(
                    payload.get("run_id"), payload.get("gate"), payload.get("decision"),
                ))
            except RequestError as e:
                self._json(400, {"error": str(e)})
            except FileNotFoundError as e:
                self._json(404, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"ack 기록 실패: {type(e).__name__}: {e}"})
            return
        run_actions = {
            "/api/deck-form": lambda: set_deck_form(payload.get("run_id"), payload.get("draw"), payload.get("motion")),
            "/api/ref-board-pick": lambda: pick_ref_board(payload.get("run_id"), payload.get("spec")),
            "/api/style-pick": lambda: pick_style(payload.get("run_id"), payload.get("pick")),
            "/api/start-brief": lambda: start_brief_run(payload.get("name"), payload.get("text"),
                                                        payload.get("mode") or "direct"),
            "/api/start-bid": lambda: start_bid_run(payload.get("bid_no")),
            "/api/skeleton": lambda: save_skeleton(payload.get("run_id"), payload.get("slides")),
        }
        if self.path in run_actions:   # 1.14 run 화면의 선택(사람이 웹에서 누른 것)
            try:
                self._json(200, run_actions[self.path]())
            except RequestError as e:
                self._json(400, {"error": str(e)})
            except FileNotFoundError as e:
                self._json(404, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"{type(e).__name__}: {e}"})
            return
        if self.path == "/api/imagedeck-review":
            try:
                self._json(200, request_imagedeck_review(payload.get("run_id")))
            except RequestError as e:
                self._json(400, {"error": str(e)})
            except FileNotFoundError as e:
                self._json(404, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"검수 scaffold 생성 실패: {type(e).__name__}: {e}"})
            return
        if self.path == "/api/open-folder":
            try:
                self._json(200, open_output_folder(payload.get("bid_no")))
            except RequestError as e:
                self._json(400, {"error": str(e)})
            except FileNotFoundError as e:
                self._json(404, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"출력 폴더 열기 실패: {type(e).__name__}: {e}"})
            return
        if self.path == "/api/search":
            query = (payload.get("q") or "").strip()
            if not query:
                self._json(400, {"error": "검색어(q)가 필요합니다"})
                return
            try:
                result = run_search(query)
            except Exception as e:  # 네트워크/파싱 오류를 사용자에게 전달
                self._json(502, {"error": f"수집 실패: {type(e).__name__}: {e}"})
                return
            code = 200 if "error" not in result else 400
            result["feedback"] = load_feedback()
            self._json(code, result)
            return
        if self.path == "/api/analyze":
            bid_no = (payload.get("bid_no") or "").strip()
            if not bid_no:
                self._json(400, {"error": "bid_no가 필요합니다"})
                return
            try:
                result = run_analyze(bid_no)
            except Exception as e:
                self._json(502, {"error": f"분석 실패: {type(e).__name__}: {e}"})
                return
            self._json(200 if "error" not in result else 400, result)
            return
        if self.path == "/api/card":
            bid_no = (payload.get("bid_no") or "").strip()
            card_md = payload.get("card_md")
            if not bid_no or not (card_md or "").strip():
                self._json(400, {"error": "bid_no와 card_md(붙여넣은 분석카드)가 필요합니다"})
                return
            try:
                self._json(200, save_card(bid_no, card_md))
            except Exception as e:
                self._json(500, {"error": f"카드 저장 실패: {type(e).__name__}: {e}"})
            return
        bid_no = (payload.get("bid_no") or "").strip()
        decision = (payload.get("decision") or "").strip().lower()
        memo = payload.get("memo")
        reviewed = payload.get("reviewed")
        if not bid_no or decision not in VALID_DECISIONS:
            self._json(400, {"error": "bid_no required; decision must be go/hold/skip/''"})
            return
        if "reviewed" in payload and not isinstance(reviewed, bool):
            self._json(400, {"error": "reviewed must be boolean"})
            return
        fb = load_feedback()
        entry = fb.get(bid_no, {})
        if not isinstance(entry, dict):
            entry = {}
        if "decision" in payload:
            entry["decision"] = decision
        if memo is not None:
            entry["memo"] = str(memo)
        if "reviewed" in payload:
            entry["reviewed"] = reviewed
        else:
            entry.setdefault("reviewed", False)
        entry["updated_at"] = _now()
        fb[bid_no] = entry
        save_feedback(fb)
        self._json(200, {"ok": True, "bid_no": bid_no, "entry": entry})

    def log_message(self, *a):  # quiet
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8754)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    n = len(load_bids())
    print(f"[dashboard] {n} bids · http://{args.host}:{args.port}  (feedback → {FEEDBACK})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[dashboard] stopped")


if __name__ == "__main__":
    main()
