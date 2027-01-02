# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
LAST_SEARCH = HERE / "last_search.json"

from build_data import load_bids, items_to_bids, refresh_dday, CORE


sys.path.insert(0, str(HERE.parent / "app"))

sys.path.insert(0, str(HERE.parent / "proposal_system" / "scripts"))
import pipeline_state
import deck_form
import slide_form
import slide_text
import recolor
import look
import ref_table
import review_resolve
import design_contract
import ref_board
import page_structure
import key_message
import talk
import auto_mode
import trial
import editable_pptx
import ref_check
import theme_plan
import quickdeck
import substeps
import typo
import style_review
import journey_folders
import journey_check
import rewind
import eligibility
import relation
import our_info
import box_look
import km_draw
import theme_ref
import volume
import review
import imagedeck

INDEX = HERE / "index.html"
RUN_PAGE = HERE / "run.html"
FEEDBACK = HERE / "feedback.json"
HIDDEN_RUNS = HERE / "hidden_runs.json"
FOLD_IDLE_DAYS = 14
VALID_DECISIONS = {"go", "hold", "skip", ""}
VALID_ACK_DECISIONS = {"confirm", "skip"}
SKIPPABLE_ACK_GATES = ("design_refs", "skeleton_review", "wireframe_review", "theme_confirm",
                       "our_files", "our_answers", "refs_in")
ROOT = HERE.parent
RUNS = ROOT / "proposal_system" / "workspace" / "runs"


ANALYSIS = ROOT / "proposal_system" / "workspace" / "analysis"
ANALYSIS_LEGACY = CORE / "analysis"
SAFE_BID = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


SAFE_RUN = re.compile(r"^[\w.-]{1,120}$")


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


UPDATE: dict = {"state": "checking", "text": ""}


def _check_update() -> None:
    try:
        import version_check
        UPDATE.update(version_check.check())
    except Exception:
        UPDATE.update({"state": "unknown", "text": ""})
    if UPDATE.get("state") == "behind":
        print(f"[dashboard] {UPDATE['text']}")


def engine_status() -> dict:
    now_version = _engine_version()
    changed = now_version != STARTED_VERSION or _engine_mtime() > STARTED_MTIME + 1
    return {
        "version": STARTED_VERSION, "disk_version": now_version, "stale": changed, "update": dict(UPDATE),
        "root": str(ROOT),
        "message": ((f"엔진이 바뀌었습니다(켤 때 {STARTED_VERSION} → 지금 {now_version}). "
                     if now_version != STARTED_VERSION else
                     f"대시보드를 켠 뒤에 엔진 파일이 바뀌었습니다(엔진 {now_version}). ")
                    + "이 화면은 옛 코드로 돌고 있으니 대시보드를 껐다가 다시 켜 주세요.")
        if changed else "",
    }


GLOSSARY = HERE.parent / "docs" / "용어.md"


def glossary_html() -> str:
    import html as _h
    try:
        md = GLOSSARY.read_text(encoding="utf-8")
    except OSError:
        md = "# 용어\n\n용어표 파일(docs/용어.md)이 없습니다."

    def inline(t: str) -> str:
        t = _h.escape(t)
        t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        return re.sub(r"`(.+?)`", r"<code>\1</code>", t)

    out, rows, ul = [], [], False
    for line in md.splitlines() + [""]:
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if not all(set(c) <= set("-: ") for c in cells):
                rows.append(cells)
            continue
        if rows:
            head, *body = rows
            out.append("<table><tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr>"
                       + "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body) + "</table>")
            rows = []
        if line.startswith("- "):
            if not ul:
                out.append("<ul>"); ul = True
            out.append(f"<li>{inline(line[2:])}</li>")
            continue
        if ul:
            out.append("</ul>"); ul = False
        if line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.startswith("# "):
            out.append(f"<h1>{inline(line[2:])}</h1>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    css = ("body{font-family:system-ui,'Malgun Gothic',sans-serif;margin:16px;color:#222;font-size:14px;line-height:1.55}"
           "h1{font-size:18px;margin:0 0 8px}h2{font-size:15px;margin:16px 0 6px}"
           "table{border-collapse:collapse;width:100%}th,td{border:1px solid #ddd;padding:5px 8px;text-align:left;vertical-align:top}"
           "th{background:#f3f5f9}td:first-child{white-space:nowrap;font-weight:600}")
    return f"<!doctype html><html lang='ko'><meta charset='utf-8'><title>용어</title><style>{css}</style><body>{''.join(out)}</body></html>"


def image_setup_view() -> dict:
    import image_setup
    chosen = image_setup.chosen()

    missing = chosen in image_setup.CLI_ROUTES and not image_setup.exe_for(chosen)
    return {"options": image_setup.options(), "chosen": chosen, "summary": image_setup.summary(), "missing": missing,
            "test_cmd": "python proposal_system/scripts/proposal_pipeline.py image-setup --test",
            "review": _review_setup_view()}


def _review_setup_view() -> dict:
    det = review.detect()
    s = review.load_setup()
    return {"options": [{"cli": c, "label": review.CLI_LABEL[c], "installed": bool(det.get(c)),
                         "chosen": s.get("cli") == c} for c in review.CLIS],
            "chosen": s.get("cli"), "test": s.get("test"), "eff": review.effective()}


def review_setup_save(cli) -> dict:
    try:
        review.save_setup(str(cli) if cli else None)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return image_setup_view()


def review_setup_test() -> dict:
    try:
        res = review.run_test()
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {**image_setup_view(), "tested": res}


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
    if LAST_SEARCH.exists():
        try:
            d = json.loads(LAST_SEARCH.read_text(encoding="utf-8"))
            bids = refresh_dday(d.get("bids", []))
            return _attach_pipeline_status(bids), {
                "query": d.get("query"), "days": d.get("days"), "ts": d.get("ts"),
                "notes": d.get("notes") or [], "sources": d.get("sources") or {},
                "expired": sum(1 for b in bids if b.get("expired")),
            }
        except (json.JSONDecodeError, OSError):
            pass
    bids = refresh_dday(load_bids())
    return _attach_pipeline_status(bids), {
        "query": None, "expired": sum(1 for b in bids if b.get("expired")),
    }


def _nara_search(query: str) -> "tuple[list, int | None, str | None]":
    import importlib.util
    import data_key
    key, _where = data_key.find_key()
    if not key:
        return [], None, "나라장터: 인증키가 없어 빠졌습니다 — 받는 법 = docs/처음_설정.md 「공고 검색 인증키」"
    spec = importlib.util.spec_from_file_location("_collector_run", CORE / "collector.py")
    col = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(col)
    except ImportError as e:
        return [], None, f"나라장터: 검색에 쓰는 파이썬 패키지가 없습니다({e.name}) — pip install -r requirements.txt"
    try:
        days, merged = col.collect_query(key, query)
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        if isinstance(e, ValueError) or status in (401, 403):
            return [], None, ("나라장터: 이 인증키를 받지 않았습니다 — 활용신청 직후면 1~2시간 뒤 다시, "
                              "「일반 인증키(Decoding)」인지 확인(docs/처음_설정.md)")
        msg = re.sub(r"serviceKey=[^&\s]+", "serviceKey=…", str(e))
        return [], None, f"나라장터: 연결 실패({type(e).__name__}: {msg[:160]})"
    con = col.init_db()
    try:
        new_rows = col.upsert(con, merged)
        col.write_digest(days, new_rows, len(merged), keyword_label=query)
    finally:
        con.close()
    bids = items_to_bids(merged)
    for b in bids:
        b["source"], b["source_label"] = "nara", "나라장터"
    return bids, days, None


def run_search(query: str) -> dict:
    import open_notices
    box: dict = {}
    th = threading.Thread(target=lambda: box.update(r=open_notices.search(query)), daemon=True)
    th.start()
    nara, days, nara_note = _nara_search(query)
    th.join(open_notices.TIMEOUT + 10)
    open_bids, notes = box.get("r") or ([], ["키 없는 네 곳: 응답이 늦어 이번엔 빠짐"])
    notes = ([nara_note] if nara_note else []) + list(notes)
    bids = _attach_pipeline_status(refresh_dday(nara + open_bids))
    counts: dict = {}
    for b in bids:
        counts[b.get("source_label") or "?"] = counts.get(b.get("source_label") or "?", 0) + 1
    out = {"query": query, "days": days, "count": len(bids), "ts": _now(), "bids": bids,
           "notes": notes, "sources": counts}
    LAST_SEARCH.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


def _load_analyzer():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_analyzer", CORE / "analyzer.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _clean(s):
    if not isinstance(s, str):
        return s
    return s.encode("utf-8", "ignore").decode("utf-8")


def run_analyze(bid_no: str) -> dict:
    import json as _json
    az = _load_analyzer()
    row = az.find_bid(bid_no)
    if not row:
        return {"error": f"공고 '{bid_no}' 를 DB에서 찾지 못함(검색으로 먼저 수집 필요)"}
    bno, raw_json = row
    raw = _json.loads(raw_json)
    body, manifest = az.combined_text(bno, raw)
    prompt = _clean(az.build_prompt(raw, body, manifest))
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
        "prompt": prompt,
        "card_exists": card is not None,
        "card_md": card,
    }


def save_card(bid_no: str, card_md: str) -> dict:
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
        raise FileNotFoundError(f"run을 찾지 못했습니다: {run_id} — 이 대시보드는 {RUNS} 를 봅니다(다른 폴더의 run이면 그 폴더의 대시보드를 따로 띄우세요)")
    return run


def write_checkpoint_ack(run_id, gate, decision, auto_go: bool = False) -> dict:
    run = _validated_run_dir(run_id)
    gate = str(gate or "").strip()
    decision = str(decision or "").strip().lower()
    if gate not in pipeline_state.HUMAN_CHECKPOINTS:
        raise RequestError("gate는 사람 전속 관문이어야 합니다")
    if decision not in VALID_ACK_DECISIONS:
        raise RequestError("decision은 confirm 또는 skip이어야 합니다")
    if decision == "skip" and gate not in SKIPPABLE_ACK_GATES:
        raise RequestError("이 관문은 건너뛸 수 없습니다")
    if gate == "decision" and pipeline_state.unseen_story(run):
        raise RequestError("원고가 바뀌었는데 화면의 덱은 바뀌기 전 글입니다 — 채팅에서 go를 쳐 덱을 다시 그린 뒤, 바뀐 글을 보고 확정해 주세요")
    ack_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="microseconds")
    ack = {"gate": gate, "decision": decision, "at": ack_at, "via": "dashboard"}
    path = pipeline_state.ack_path(run, gate)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(ack, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out = {"ok": True, "run_id": run.name, "ack": ack, "path": str(path)}
    if gate == "decision" and decision == "confirm":
        try:
            q = quickdeck.save(run)
            out["quickdeck"] = {"html": q["html"].name, "pdf": q["pdf"].name if q["pdf"] else None, "note": q["note"]}
        except Exception as exc:
            out["quickdeck"] = {"error": f"{type(exc).__name__}: {exc}"}
    if auto_go and not os.environ.get("AUTOPROPOSAL_NO_AUTO_GO"):


        try:
            start_go(run.name)
            out["go"] = "running"
        except RequestError as exc:
            out["go"] = "skip"
            out["go_why"] = str(exc)
    return out


def save_quickdeck(run_id) -> dict:
    run = _validated_run_dir(run_id)
    try:
        q = quickdeck.save(run)
    except FileNotFoundError as exc:
        raise RequestError(str(exc)) from exc
    where = f"run 폴더의 {quickdeck.DIRNAME}/"
    msg = f"간이덱을 저장했습니다 — {where}{q['html'].name}" + (f" · {q['pdf'].name}" if q["pdf"] else "")
    if q["note"]:
        msg += f" ({q['note']})"
    return {"ok": True, "next": msg, "quickdeck": quickdeck.view(run)}


def request_imagedeck_review(run_id) -> dict:
    run = _validated_run_dir(run_id)
    try:
        rep = imagedeck.review_scaffold(run)
    except imagedeck.ImagedeckError as exc:
        raise RequestError(str(exc))
    return {"ok": True, "run_id": run.name, "review_md": rep["out"], "slides": rep["slides"]}


def _find_analysis_file(filename: str) -> Path:
    new_path = ANALYSIS / filename
    if new_path.is_file():
        return new_path
    legacy_path = ANALYSIS_LEGACY / filename
    if legacy_path.is_file():
        return legacy_path
    return new_path


def _image_workorder(run: Path) -> "dict | None":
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
    try:
        nxt = pipeline_state.resolve(run).get("next") or {}
    except Exception:
        return None
    kind = nxt.get("kind")
    human_gate = None
    human_label = None
    human_acked = False
    human_skippable = False
    reopen = None
    if kind == "done":
        label = "완료 · PPTX까지 만들었습니다" if (run / "deck.pptx").is_file() else "12 확인 끝 · PPTX는 아직 안 만들었습니다"
    elif kind == "checkpoint":
        cp = nxt.get("checkpoint")
        human = pipeline_state.is_human(cp)
        ack = pipeline_state.read_ack(run, cp) if human else None
        if human:
            human_label = pipeline_state.CHECKPOINT_LABEL.get(cp, cp or "관문")
            if str(nxt.get("why") or "").startswith("[재무장]"):
                human_label = "다시 확인 · " + human_label
                reopen = pipeline_state.reopen_reason(nxt.get("why"))
            if not reopen and not (ack is not None):
                try:
                    import gates
                    dec = gates.decide(run, cp)
                    if dec.get("mode") == "auto" and dec.get("action") == "stop" and (dec.get("signal") or {}).get("reasons"):
                        reopen = ("보통은 자동으로 넘어가는 확인인데 이번엔 멈췄습니다 — "
                                  + "; ".join(dec["signal"]["reasons"]) + ". 보고 괜찮으면 검토 완료 버튼을 누르세요.")
                except Exception:
                    pass
            ack_stale = pipeline_state.is_stale(run, cp, ack["at"]) if ack is not None else None
            human_acked = ack is not None and ack_stale is None
            human_gate = None if human_acked else cp
            human_skippable = human_gate in SKIPPABLE_ACK_GATES
            label = ("검토 기록됨: " if human_acked else "검토 대기: ") + human_label
        else:
            opt = cp in getattr(pipeline_state, "OPTIONAL_CHECKPOINTS", ())
            label = ("선택 관문 대기: " if opt else "관문 대기: ") + pipeline_state.CHECKPOINT_LABEL.get(cp, cp or "관문")
    elif kind == "llm" and nxt.get("awaiting_human") == "ref_board":
        label = "「사람 차례」 · 아래 「슬라이드별 제작 방식」 표에서 슬라이드마다 「② 배치」를 고르고 저장합니다"
    elif kind == "llm" and nxt.get("awaiting_human") == "theme_plan":
        label = "「사람 차례」 · 07 「테마 구성」에서 테마 종류와 장을 보고 저장합니다"
    elif kind == "llm" and nxt.get("awaiting_human") in PICK_1_71:
        label = "「사람 차례」 · " + PICK_1_71[nxt["awaiting_human"]]
    elif kind == "llm" and nxt.get("awaiting_human") == "structure":
        label = "「사람 차례」 · 아래 「쪽 구조」에서 부제 줄 빼기/남기기를 고르고 저장합니다"
    elif kind == "llm" and nxt.get("awaiting_human") == "ref_table":
        label = "「사람 차례」 · 「레퍼런스 표」에서 지금 단계 칸을 보고 확정합니다"
    elif kind == "llm":
        label = "「에이전트 차례」 · 에이전트가 글·이미지를 만듭니다"
    elif kind == "command":
        stg = nxt.get("stage")
        label = ("웹 덱 완성 · PPTX는 선택" if stg == "approve" and auto_mode.on(run) else "12 확인 끝 · PPTX는 아직 안 만들었습니다" if stg == "approve"
                 else "진행 중 · 다음: " + pipeline_state.STAGE_LABEL.get(stg, stg or "다음 단계"))
    else:
        label = "상태 미상"
    workorder = _image_workorder(run) if human_gate == "design_refs" else None
    return {
        "label": label, "cli": nxt.get("command"), "kind": kind,
        "human_gate": human_gate, "human_label": human_label, "human_acked": human_acked, "reopen": reopen,
        "human_skippable": human_skippable,
        "awaiting_human": nxt.get("awaiting_human") if kind == "llm" else None,
        "image_workorder": workorder,
    }


def _attach_pipeline_status(bids: list) -> list:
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


def _brief_title(ref) -> str:
    if not ref:
        return ""
    for base in (ROOT / "proposal_system", ROOT):
        p = base / str(ref)
        if p.is_file():
            try:
                for line in p.read_text(encoding="utf-8").splitlines()[:5]:
                    if line.startswith("# "):
                        return line[2:].strip()[:120]
            except OSError:
                pass
            return ""
    return ""

_NOTICE_RUN = re.compile(r"^gen_(bizinfo|nipa|kocca|smtech)-")


def _hidden_runs() -> set:
    try:
        d = json.loads(HIDDEN_RUNS.read_text(encoding="utf-8"))
        return {str(x) for x in (d.get("hidden") or [])}
    except (OSError, ValueError, AttributeError):
        return set()


def hide_run(run_id, hide=True) -> dict:
    run = _validated_run_dir(run_id)
    hidden = _hidden_runs()
    (hidden.add if hide else hidden.discard)(run.name)
    HIDDEN_RUNS.write_text(json.dumps({"hidden": sorted(hidden)}, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "run": run.name, "hidden": bool(hide)}


def brief_runs() -> list:
    hidden = _hidden_runs()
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
        if _NOTICE_RUN.match(run.name):
            continue
        summ = _run_status_summary(run) or {}
        try:
            idle = (datetime.now().timestamp() - (run / "pipeline_state.json").stat().st_mtime) / 86400
        except OSError:
            idle = 0.0
        is_hidden = run.name in hidden
        done = summ.get("kind") == "done"
        out.append({
            "id": f"run:{run.name}", "kind": "brief", "bid_no": run.name,
            "bid_name": f"[브리프] {_brief_title(inp.get('ref')) or Path(str(inp.get('ref') or run.name)).name}",
            "inst_name": "브리프로 시작한 run", "budget_label": "-", "dday": "진행", "close_dt": "",
            "detail_url": "", "has_card": False, "has_deck": False, "deck_url": None,
            "run_name": run.name, "stage_label": summ.get("label"), "next_cli": summ.get("cli"),
            "human_gate": summ.get("human_gate"), "human_label": summ.get("human_label"),
            "human_acked": summ.get("human_acked", False), "human_skippable": summ.get("human_skippable", False),
            "hidden": is_hidden, "done": done, "idle_days": int(idle),
            "folded": is_hidden or done or idle >= FOLD_IDLE_DAYS,
            "check_path": pipeline_state.human_check_path(
                run, {"kind": "checkpoint", "checkpoint": summ.get("human_gate")}) if summ.get("human_gate") else None,
        })
    return out


_SERVE_TYPES = {".html": "text/html; charset=utf-8", ".png": "image/png", ".jpg": "image/jpeg",
                ".jpeg": "image/jpeg", ".webp": "image/webp", ".svg": "image/svg+xml",
                ".md": "text/plain; charset=utf-8", ".json": "application/json; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}


def run_file(run_id: str, rel: str) -> "tuple[bytes, str]":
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


    return f"/runs/{quote(run.name)}/{quote(rel)}?v={Path(path).stat().st_mtime_ns // 1_000_000}"


HUMAN_REVIEW = "imagedeck/human_review.json"
SLIDE_VERDICTS = {"ok": "맞음", "fix": "고칠 곳 있음", "": "안 봄"}


def _json_or(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _theme_view(run: Path) -> "dict | None":
    meta = _json_or(run / imagedeck.THEME_PREVIEW_DIRNAME / "meta.json", None)
    if not isinstance(meta, dict) or not meta.get("items"):
        return None
    folder = run / imagedeck.THEME_PREVIEW_DIRNAME
    items = [{"url": _rel_url(run, folder / str(i.get("file"))), "label": i.get("label") or "",
              "title": i.get("title") or "", "background": i.get("background") or "", "n": i.get("n")}
             for i in meta["items"] if isinstance(i, dict)]
    contract = design_contract.load(run) or {}
    from_ref = bool((contract.get("chrome_contract") or {}).get("background_plan")) and (run / imagedeck.MASTER_DESIGN_NAME).is_file()
    return {"items": [i for i in items if i["url"]],
            "from_ref": from_ref,
            "sheet_url": _rel_url(run, folder / "_sheet.html"),
            "css": theme_ref.css_report(run),
            "warnings": [str(w) for w in (meta.get("warnings") or [])],
            "contract_url": _rel_url(run, journey_folders.folder_path(run, "07") / "design_contract_읽기.md")}


PICK_1_71 = {
    "eligibility": "참가 자격이 없어 이 공고에는 낼 수 없습니다. 연습으로 계속할지 정합니다",
    "slide_form": "아래 「슬라이드별 제작 방식」 표에서 슬라이드마다 무엇으로 만들지 보고(AI 추천이 미리 골라져 있음) 저장합니다",
    "key_message": "07 「핵심 문장 모양」에서 셋 중 하나를 고르고 저장합니다(AI 추천이 미리 골라져 있음)",
    "ref_check_07": "07 「레퍼런스와 다른 것」에서 항목마다 「고치기 / 이대로 두기」를 고르고 저장합니다",
    "ref_check_11": "11 「레퍼런스와 다른 것」에서 항목마다 「고치기 / 이대로 두기」를 고르고 저장합니다",
    "editable_review": "13 「옮긴 결과 확인」에서 슬라이드마다 「이대로 쓰기 / 고치기 / 그림으로 두기」를 정합니다",
    "trial": "「먼저 그린 한 장」을 보고 「이대로 나머지 그리기 / 테마로 돌아가기」를 정합니다",
    "auto_trouble": "자동 진행을 멈췄습니다 — 아래 이유를 보고 다시 시도하거나 고급 모드로 바꿉니다",
}


def _past_12(run: Path) -> bool:
    return journey_folders._current_folder_key({"next": pipeline_state.resolve(run).get("next") or {}}) in ("13", "14")


def _idle(run: Path) -> None:
    if (_GO_JOBS.get(run.name) or {}).get("state") == "running":
        raise RequestError("지금 진행 중입니다 - 끝난 뒤에 정해 주세요")


def set_run_mode(run_id, mode) -> dict:
    run = _validated_run_dir(run_id)
    try:
        doc = auto_mode.set_mode(run, str(mode or ""), manual=[])
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "next": f"{auto_mode.MODES[doc['mode']]}로 진행합니다"}


def auto_retry(run_id) -> dict:
    run = _validated_run_dir(run_id)
    if not auto_mode.on(run):
        raise RequestError("자동 모드가 아닙니다")
    auto_mode.retry(run)
    return {"ok": True, "next": "다시 시도합니다"}


def auto_change(run_id, key) -> dict:
    run = _validated_run_dir(run_id)
    _idle(run)
    key = str(key or "")
    gate = auto_mode.BACK.get(key)
    if not gate or not auto_mode.on(run):
        raise RequestError("여기서 바꿀 수 있는 것이 아닙니다")
    mine = {key} | ({"slide_form", "ref_board"} if key in ("slide_form", "ref_board") else set()) if gate != "theme_confirm" else set()
    keep = set(auto_mode.load(run).get("manual") or [])
    try:
        rewind.rewind(run, gate)
    except rewind.RewindError as exc:
        raise RequestError(str(exc)) from exc
    auto_mode.set_mode(run, "auto", manual=sorted(keep | mine))
    return {"ok": True, "next": f"「{auto_mode.WHAT[key][1]}」 — 직접 고르세요. 나머지는 자동으로 이어 갑니다"}


def set_trial(run_id, n=None, decision=None) -> dict:
    run = _validated_run_dir(run_id)
    try:
        if decision == "ok":
            trial.accept(run)
            return {"ok": True, "next": "이대로 나머지를 그립니다"}
        if (run / imagedeck.MANIFEST_NAME).is_file() and any((run / imagedeck.SLIDES_DIR).glob("*.png")):
            raise RequestError("이미 이미지를 그리기 시작했습니다")
        trial.pick(run, str(n or "") or None)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "next": f"{n}장을 먼저 그려 봅니다" if n else "한꺼번에 그립니다"}


def _trial_view(run: Path) -> "dict | None":
    try:
        v = trial.view(run)
    except Exception:
        return None
    v["image"] = _safe_url(run, v["image"]) if v["image"] else None
    return v


def set_editable_pick(run_id, chosen) -> dict:
    run = _validated_run_dir(run_id)
    _idle(run)
    if not _past_12(run):
        raise RequestError("12 완성 덱 승인이 끝난 뒤에 고릅니다")
    try:
        doc = editable_pptx.save_picks(run, chosen if isinstance(chosen, dict) else {})
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    n = sum(v == "edit" for v in doc["items"].values())
    return {"ok": True, "next": f"정했습니다 — {n}장을 고칠 수 있게 바꿉니다" if n else "정했습니다 — 모두 그림 그대로 둡니다"}


def set_editable_review(run_id, chosen) -> dict:
    run = _validated_run_dir(run_id)
    _idle(run)
    try:
        fix = editable_pptx.save_reviews(run, chosen if isinstance(chosen, dict) else {})
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    if editable_pptx.status(run) == "ready":
        start_ship(run.name)
        return {"ok": True, "go": "running", "next": "정했습니다 — PPTX를 만듭니다"}
    return {"ok": True, "next": f"정했습니다 — {fix}장은 에이전트가 고칩니다. 채팅에 “{run.name} run go”" if fix else "정했습니다"}


def start_ship(run_id) -> dict:
    run = _validated_run_dir(run_id)
    if not _past_12(run):
        raise RequestError("12 완성 덱 승인이 끝난 뒤에 만듭니다")
    if editable_pptx.status(run) not in ("ready", "done"):
        raise RequestError("먼저 13에서 고칠 수 있게 할 슬라이드를 정해 주세요")
    if auto_mode.on(run) and pipeline_state.read_ack(run, "design") is None:
        write_checkpoint_ack(run_id, "design", "confirm")
    return _start_job(run, ["ship", "--run", run.name, "--pptx"])


def _editable_view(run: Path) -> "dict | None":
    try:
        v = editable_pptx.view(run)
    except Exception as exc:
        return {"error": f"읽지 못했습니다: {type(exc).__name__}: {exc}"}
    for r in (v or {}).get("rows") or []:
        r["image"] = _safe_url(run, r["image"])
        if r.get("result"):
            r["result"]["shot"] = _safe_url(run, r["result"]["shot"])
    if v:
        v["pptx_url"] = _rel_url(run, run / "deck.pptx")
        import deck_to_ppt
        no = deck_to_ppt.blocked() if deck_to_ppt.themed(run) else ""
        v["theme_warn"] = f"이 컴퓨터에서는 07에서 정한 맞춤 테마(바탕 무늬·제목 크기·쪽 번호 모양)를 PPTX로 옮길 수 없어 기본 모양으로 나옵니다 — {no}" if no else ""
        v["theme_lost"] = [] if no else deck_to_ppt.lost(run)
    return v


def set_key_message(run_id, form) -> dict:
    run = _validated_run_dir(run_id)
    if (_GO_JOBS.get(run.name) or {}).get("state") == "running":
        raise RequestError("지금 진행 중입니다 - 끝난 뒤에 정해 주세요")
    if not key_message.applies(run):
        raise RequestError("06에서 부제 줄을 뺀 덱에서만 고릅니다(요지가 제목 아래에 있습니다)")
    if (run / imagedeck.MANIFEST_NAME).is_file():
        raise RequestError("이미 이 모양으로 이미지 프롬프트를 묶었습니다 - 바꾸려면 07의 🔓 다시 열기 버튼으로 되돌아가세요")
    try:
        doc = key_message.save_pick(run, str(form or ""))
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "next": f"「{key_message.FORMS[doc['form']]['label']}」로 정했습니다" + _rerender_theme(run)}


def set_ref_check(run_id, rnd, chosen) -> dict:
    run = _validated_run_dir(run_id)
    if rnd not in ref_check.PICK or ref_check.status(run, rnd) not in ("pick", "fix"):
        raise RequestError("지금은 고를 항목이 없습니다 - 화면을 새로고침해 주세요")
    try:
        ref_check.save_picks(run, rnd, chosen if isinstance(chosen, dict) else {})
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    n = sum(1 for v in (chosen or {}).values() if v == "fix")
    return {"ok": True, "next": f"저장했습니다 — {n}개를 고칩니다" if n else "저장했습니다 — 모두 이대로 둡니다"}


def _ref_check_view(run: Path, rnd: str) -> "dict | None":
    v = ref_check.view(run, rnd)
    for i in (v or {}).get("items") or []:
        for k in ("ref_img", "out_img"):
            i[k] = _safe_url(run, i[k]) if i[k] else None
    return v


def _theme_ref_view(run: Path) -> "dict | None":
    if not theme_ref.has_refs(run):
        return None
    g = run / "imagedeck_refs" / "global"
    refs = [{"url": _rel_url(run, p), "name": p.stem.lstrip("_")}
            for p in sorted(g.iterdir()) if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")] if g.is_dir() else []
    ok, why = theme_ref.image_ready()
    doc = _json_or(run / imagedeck.MASTER_DESIGN_NAME, {}) or {}
    bgs = [{"url": _safe_url(run, b), "name": Path(b).name} for b in theme_ref.plan_images(doc if isinstance(doc, dict) else {})]
    return {"mode": theme_ref.load_mode(run), "modes": theme_ref.MODES, "features": theme_ref.feature_rows(run),
            "box_look": box_look.rows(run),
            "key_message": theme_ref.key_message(run),
            "key_spot": page_structure.spot(run)["where"] if page_structure.drop(run) else "",
            "redo": theme_ref.needs_redo(run), "refs": [r for r in refs if r["url"]],
            "image_ok": ok, "image_why": why, "backgrounds": [b for b in bgs if b["url"]],

            "self_on": theme_ref.self_check_on(run), "self": theme_ref.self_check_rows(run),
            "self_pending": ref_check.status(run, "07") == "check" and not key_message.awaiting_pick(run),
            "chrome_choice": theme_ref.chrome_choice(run),
            "typo": typo.view(run),
            "chrome": bool(imagedeck.chrome_tpl.load(run)[0]), "chrome_probs": imagedeck.chrome_tpl.load(run)[1]}


_VOL_CAPACITY = None


def _volume_view(run: Path) -> dict:
    global _VOL_CAPACITY
    if _VOL_CAPACITY is None:
        _VOL_CAPACITY = imagedeck._capacity_chars(1664, 760, 22)
    rec, why = volume.recommend_mode(run)
    has_story = (run / "storyline.json").is_file()
    return {"mode": volume.load_mode(run), "modes": volume.MODES, "help": volume.MODE_HELP, "sources": volume.SOURCES,
            "rec": rec, "rec_why": why, "picks_label": volume.PICKS,
            "rows": volume.rows(run, _VOL_CAPACITY) if has_story else [],
            "slide_text": slide_text.view(run),
            "pending": [x["n"] for x in volume.adjust_pending(run)]}


def _review05_view(run: Path) -> dict:
    s = review.load_setup()
    secure = (pipeline_state.load(run) or {}).get("mode") == "secure" if hasattr(pipeline_state, "load") else False
    res = review.load_result(run)
    return {"choice": review.load_choice(run), "choices": review.CHOICES, "cli": s.get("cli"), "eff": review.effective(),
            "cli_label": review.CLI_LABEL.get(s.get("cli") or "", ""), "cli_ok": bool((s.get("test") or {}).get("ok")),
            "secure": secure, "result": res, "picks": review.load_picks(run),
            "pending": len(review.apply_pending(run)), "has_story": (run / "storyline.json").is_file(),
            "stray": review.stray_changes(run),
            "detected": _review_detected() if not s.get("cli") else []}


_REVIEW_DETECTED: "list | None" = None


def _review_detected() -> list:
    global _REVIEW_DETECTED
    if _REVIEW_DETECTED is None:
        try:
            _REVIEW_DETECTED = [review.CLI_LABEL.get(k, k) for k, v in review.detect().items() if v]
        except Exception:
            _REVIEW_DETECTED = []
    return _REVIEW_DETECTED


def set_review_choice(run_id, by) -> dict:
    run = _validated_run_dir(run_id)
    v = _review05_view(run)
    try:
        review.save_choice(run, str(by or ""), secure=v["secure"])
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    if by == "none":
        return {"ok": True, "next": "검토 의견을 받지 않습니다"}
    if by == "paste":
        return {"ok": True, "next": "아래 「프롬프트 복사」 → 다른 AI(ChatGPT·Gemini 등)에 붙여넣기 → 받은 답을 「답 붙여넣기」 칸에 넣으세요"}
    who = f"{v['cli_label']}(새 세션)" if by == "cli" else "지금 대화의 에이전트"
    return {"ok": True, "next": f"{who}가 검토합니다 — 에이전트에게 “{run.name} run go”라고 하면 검토 의견이 여기 뜹니다"}


def set_review_picks(run_id, picks) -> dict:
    run = _validated_run_dir(run_id)
    if not isinstance(picks, dict):
        raise RequestError("picks는 {항목 번호: apply|ignore}")
    doc = review.save_picks(run, picks)
    n = sum(1 for v in doc["picks"].values() if v == "apply")
    return {"ok": True, "next": (f"반영 {n}개 — 에이전트에게 “{run.name} run go”라고 하면 고친 뒤 05를 다시 보여 드립니다"
                                 if n else "모두 무시하기로 했습니다 — 05를 확정하면 됩니다")}


def review_paste_prompt(run_id) -> dict:
    run = _validated_run_dir(run_id)
    if not (run / "storyline.json").is_file():
        raise RequestError("아직 덱 내용(storyline)이 없습니다")
    text = review.paste_prompt(run)
    f = run / review.PROMPT_FILE
    return {"ok": True, "chars": len(text), "url": _rel_url(run, f), "file": f"{run.name}/{review.PROMPT_FILE}",
            "line": review.PASTE_LINE, "download": f"검토파일_{run.name}.md"}


def review_paste_answer(run_id, text, source) -> dict:
    run = _validated_run_dir(run_id)
    try:
        res = review.save_pasted(run, str(text or ""), str(source or ""))
    except ValueError as exc:
        raise RequestError(f"답을 읽지 못했습니다 — {exc}. AI에게 「답하는 꼴」의 JSON 하나만 다시 달라고 하세요")
    return {"ok": True, "next": f"의견 {len(res['items'])}개를 받았습니다 — 항목마다 반영/무시를 고르세요" if res["items"]
            else "짚을 것이 없다는 답입니다 — 05를 확정하면 됩니다"}


def review_again(run_id) -> dict:
    run = _validated_run_dir(run_id)
    review.request_again(run)
    return {"ok": True, "next": f"지난 의견을 보관했습니다 — 에이전트에게 “{run.name} run go”라고 하면 지금 글로 다시 검토합니다"}


def set_volume_mode(run_id, mode) -> dict:
    run = _validated_run_dir(run_id)
    try:
        volume.save_mode(run, str(mode or ""))
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    story = (run / "storyline.json").is_file()
    return {"ok": True, "mode": mode,
            "next": f"분량 기준을 「{volume.MODES[mode]}」으로 정했습니다 — "
                    + ("05 검사가 이 기준으로 다시 잽니다" if story else "내용을 만들 때 이 기준을 프롬프트에 싣습니다")}


def set_volume_picks(run_id, picks, statements=None) -> dict:
    run = _validated_run_dir(run_id)
    if not isinstance(picks, dict):
        raise RequestError("picks는 {장 번호: trim|split|keep}")
    doc = volume.save_picks(run, picks)
    todo = [n for n, v in doc["picks"].items() if v in ("trim", "split")]
    parts = [f"덜어내기·나누기 {len(todo)}장"] if todo else []
    nxt = (f"정했습니다 — {' · '.join(parts)}. 에이전트에게 “{run.name} run go”라고 하면 글을 고친 뒤 05를 다시 보여 드립니다"
           if parts else "정했습니다 — 고칠 장이 없습니다")
    return {"ok": True, "next": nxt}


def restore_draft(run_id) -> dict:
    run = _validated_run_dir(run_id)
    if (_run_status_summary(run) or {}).get("human_gate") != "decision":
        raise RequestError("05 「내용 확인」에서만 되돌릴 수 있습니다")
    try:
        slide_text.restore(run)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "next": "원고 그대로 되돌렸습니다 — 덱을 다시 그립니다"}


def set_statement_picks(run_id, statements) -> dict:
    run = _validated_run_dir(run_id)
    if not isinstance(statements, dict):
        raise RequestError("statements는 {장 번호: true|false}")
    if (run / "wireframe.json").is_file():
        raise RequestError("「슬라이드 배치」를 짠 뒤에는 키 메시지 슬라이드를 바꾸지 않습니다(장 번호가 배치에 묶여 있음) — 06 시작으로 되돌아가세요")
    try:
        sdoc = volume.save_statements(run, statements)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    on = [n for n, v in sdoc["picks"].items() if v]
    return {"ok": True, "next": (f"키 메시지 슬라이드 {len(on)}장({', '.join(on)}장 앞)을 골랐습니다 — 06 시작을 마치면 엔진이 넣습니다"
                                 if on else "키 메시지 슬라이드 없이 갑니다"), "statements": volume.statement_view(run)}


def set_ref_kinds(run_id, name, kinds) -> dict:
    run = _validated_run_dir(run_id)
    name = Path(str(name or "")).name
    if not name:
        raise RequestError("파일 이름이 필요합니다")
    try:
        ks = ref_table.set_kinds(run, name, kinds if isinstance(kinds, list) else [])
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "next": f"{name}: " + "·".join(ref_table.KINDS[k] for k in ks)}


def _structure_view(run: Path) -> "dict | None":
    v = page_structure.view(run)
    if v and v.get("roles"):
        for r in v["roles"]:
            r["thumbs"] = [u for u in (_safe_url(run, t) for t in r.get("thumbs") or []) if u]
    return v


def set_theme_plan(run_id, themes) -> dict:
    run = _validated_run_dir(run_id)
    if theme_plan.load(run) is None:
        raise RequestError("아직 테마 구성 계획이 없습니다 — 에이전트에게 go라고 하면 내용을 보고 제안합니다")
    if not isinstance(themes, list):
        raise RequestError("themes는 목록이어야 합니다")
    try:
        doc = theme_plan.save_pick(run, themes)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    on = [t for t in doc["themes"] if t["on"]]
    return {"ok": True, "next": f"테마 {len(on)}종으로 정했습니다(" + " · ".join(f"{t['name']} {t['slides']}장" for t in on)
            + f"). 에이전트에게 “{run.name} run go”라고 하면 이 구성으로 테마를 짭니다"}


def set_structure_roles(run_id, roles) -> dict:
    run = _validated_run_dir(run_id)
    if page_structure.load(run) is None:
        raise RequestError("아직 구조 읽기가 없습니다")
    if not isinstance(roles, dict):
        raise RequestError("roles는 {역할: 쪽 번호} 꼴이어야 합니다")
    try:
        got = page_structure.save_roles(run, roles)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "roles": got, "next": "쪽 역할을 고쳤습니다 — " + " · ".join(
        f"{page_structure.ROLES[k]} {v}쪽" for k, v in got.items()) + ". 07 테마는 이 쪽들을 기준으로 짭니다"}


def set_structure_pick(run_id, subtitle) -> dict:
    run = _validated_run_dir(run_id)
    if page_structure.load(run) is None:
        raise RequestError("아직 구조 읽기가 없습니다 — 에이전트에게 go라고 하면 레퍼런스에서 쪽 구조를 읽어 옵니다")
    try:
        page_structure.save_pick(run, str(subtitle or ""))
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    if subtitle == "drop":
        sp = page_structure.spot(run)
        return {"ok": True, "next": f"부제 줄을 뺍니다 — 장마다 요지는 본문 「핵심 문장」({sp['where']})으로 갑니다. "
                                    f"에이전트에게 “{run.name} run go”라고 하면 이 구조로 배정표·배치를 짭니다"}
    return {"ok": True, "next": f"부제 줄을 남깁니다(지금처럼 제목 아래 한 줄 요지) — 에이전트에게 “{run.name} run go”"}


def _rerender_theme(run: Path) -> str:
    if not design_contract.path(run).is_file():
        return ""
    try:
        imagedeck.render_theme_preview(run, image_route=pipeline_state.render_route(run)[0] == "image_infographic")
        return " - 07 견본을 다시 찍었습니다"
    except Exception as exc:
        return f" - 견본을 다시 찍지 못했습니다({str(exc)[:80]})"


def font_recheck(run_id) -> dict:
    run = _validated_run_dir(run_id)
    t = typo.load(run)
    if not t:
        raise RequestError("아직 글자 설계가 없습니다 — 에이전트가 07 적용안을 쓰면 생깁니다")
    try:
        fams = typo.recheck(run)
    except Exception as exc:
        raise RequestError(f"설치된 글꼴을 읽지 못했습니다: {str(exc)[:120]}") from exc
    want = (t.get("install") or {}).get("name") or t["family"]
    got = typo.match(run, want) or typo.match(run, t["family"])
    msg = (f"설치된 한글 글꼴 {len(fams)}개를 다시 읽었습니다 — 「{got}」을 찾았습니다" if got else
           f"설치된 한글 글꼴 {len(fams)}개를 다시 읽었지만 「{want}」은 없습니다 — 설치한 글꼴 이름을 아래 칸에 직접 넣어 보세요")
    return {"ok": True, "installed": bool(got), "next": msg + (_rerender_theme(run) if got else "")}


def font_set(run_id, family) -> dict:
    run = _validated_run_dir(run_id)
    if not typo.load(run):
        raise RequestError("아직 글자 설계가 없습니다 — 에이전트가 07 적용안을 쓰면 생깁니다")
    name = str(family or "").strip()
    if not name:
        raise RequestError("글꼴 이름을 넣어 주세요")
    if not typo.families(run):
        typo.recheck(run)
    got = typo.match(run, name)
    if not got:
        near = [f for f in typo.families(run) if typo.norm(name)[:3] in typo.norm(f)][:5]
        raise RequestError(f"「{name}」은 이 컴퓨터에 설치된 한글 글꼴에서 찾지 못했습니다"
                           + (f" — 비슷한 것: {', '.join(near)}" if near else " — 설치했다면 「설치했어요 — 다시 확인」을 먼저 누르세요"))
    try:
        typo.save_pick(run, family=got)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "family": got, "next": f"「{got}」으로 씁니다" + _rerender_theme(run)}


def font_pick_fallback(run_id) -> dict:
    run = _validated_run_dir(run_id)
    t = typo.load(run)
    if not t:
        raise RequestError("아직 글자 설계가 없습니다")
    typo.save_pick(run)
    return {"ok": True, "next": f"대체 글꼴 「{t['fallback']}」로 진행합니다" + _rerender_theme(run)}


def set_theme_check(run_id, on) -> dict:
    run = _validated_run_dir(run_id)
    if not theme_ref.has_refs(run):
        raise RequestError("「전체 디자인」 레퍼런스가 없어 대조할 것이 없습니다")
    theme_ref.save_self_check(run, bool(on))
    if not on:
        return {"ok": True, "next": "자기 대조를 껐습니다"}
    return {"ok": True, "next": (f"자기 대조를 켰습니다 — 견본이 찍혀 있으면 에이전트에게 “{run.name} run go”라고 하세요. "
                                 "에이전트가 고른 레퍼런스 쪽과 견본을 나란히 보고 다른 점을 한 번 고친 뒤 여기 표로 보여 줍니다")}


def set_theme_mode(run_id, mode) -> dict:
    run = _validated_run_dir(run_id)
    if (_GO_JOBS.get(run.name) or {}).get("state") == "running":
        raise RequestError("지금 진행 중입니다 - 끝난 뒤에 정해 주세요")
    if not theme_ref.has_refs(run):
        raise RequestError("「전체 디자인」·「상자 디자인」 레퍼런스가 없어 고를 것이 없습니다")
    if mode == "all_image":
        ok, why = theme_ref.image_ready()
        if not ok:
            raise RequestError(why)
    try:
        theme_ref.save_mode(run, str(mode or ""))
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    if mode == "all_image" and theme_ref.needs_redo(run):
        nxt = (f"「전부 반영 + 배경 그림」으로 정했습니다 — 에이전트에게 “{run.name} run go”라고 하면 레퍼런스의 띠·곡선 판·숫자 상자를 "
               "배경 그림으로 새로 그려 맞춥니다(이미지 생성 사용량이 듭니다)")
    elif mode == "all_image":
        nxt = "「전부 반영 + 배경 그림」으로 정했습니다 — 지금 적용안이 이미 배경 그림으로 모든 장식을 옮겼습니다"
    elif mode == "all" and theme_ref.needs_redo(run):
        nxt = f"「전부 반영」으로 정했습니다 — 에이전트에게 “{run.name} run go”라고 하면 레퍼런스 장식을 빠짐없이 옮겨 테마를 다시 짭니다"
    elif mode == "all":
        nxt = "「전부 반영」으로 정했습니다 — 지금 적용안이 이미 모든 장식을 옮겼습니다"
    else:
        nxt = "「추천」으로 정했습니다 — 지금 적용안을 그대로 씁니다"
    return {"ok": True, "mode": mode, "next": nxt}


def _norm_path(p: str) -> str:
    return str(p or "").replace("\\", "/").lower()


def _safe_url(run: Path, p: str) -> "str | None":
    if not p:
        return None
    q = Path(p)
    if not q.is_absolute():
        q = run / q
    try:
        return _rel_url(run, q)
    except ValueError:
        return None


def _ref_role(norm: str) -> str:
    if "/imagedeck_refs/global/" in norm:
        return "look"
    if "/layout_pool/" in norm or "/imagedeck_refs/slides/" in norm:
        return "layout"
    if "/_sheets/box" in norm:
        return "box"
    if "/style" in norm:
        return "style"
    if "/seed/" in norm:
        return "seed"
    return ""


def _prompts_view(run: Path) -> "dict | None":
    man = _json_or(run / imagedeck.MANIFEST_NAME, None)
    if not isinstance(man, dict) or not man.get("slides"):
        return None
    by_n = imagedeck._storyline_by_n(run)

    route = imagedeck.resolve_producer()["route"]
    try:
        import codex_runner
        default = codex_runner.IMAGE_MODEL
    except Exception:
        default = "기본 모델"
    plan = imagedeck.load_model_plan(run)
    plan_unused = route != "codex" and bool(plan["slides"] or plan["by_kind"])
    rows = []
    for s in man["slides"]:
        if not isinstance(s, dict):
            continue
        n = s.get("n")
        title = (by_n.get(str(n)) or {}).get("title") or ""
        if s.get("render") == "html":
            rows.append({"n": n, "title": title, "html_only": True, "kind": s.get("deck_class") or ""})
            continue
        if s.get("render") == "html_form":
            rows.append({"n": n, "title": title, "html_only": True,
                         "kind": "슬라이드별 선택: " + slide_form.CHOICES.get(s.get("form_choice"), "「템플릿 슬라이드」")})
            continue
        model, src = imagedeck.model_for(run, n, default, plan) if route == "codex" else (imagedeck.producer_label(route), "")

        refs, seen = [], set()
        for r in s.get("body_refs") or []:
            if isinstance(r, dict):
                pth = str(r.get("path") or "")
                seen.add(_norm_path(pth))
                refs.append({"file": r.get("file") or Path(pth).name, "roles": r.get("roles") or [],
                             "note": r.get("note") or "", "url": _safe_url(run, pth)})
        und = _norm_path(str((s.get("underlay") or {}).get("png") or "")) if isinstance(s.get("underlay"), dict) else ""
        for x in s.get("references") or []:
            k = _norm_path(str(x))
            if k in seen or (und and k.endswith(und)) or "imagedeck_refs/underlay/" in k:
                continue
            seen.add(k)
            refs.append({"file": Path(str(x)).name, "roles": [_ref_role(k)], "note": "", "url": _safe_url(run, str(x))})
        rows.append({"n": n, "variant": s.get("variant") or "", "title": title, "model": model, "model_src": src,
                     "background": s.get("background") or "", "refs": refs,
                     "frame_attached": bool(s.get("frame_attached")),
                     "underlay": ({"via": "「맞춤 슬라이드」" if s["underlay"].get("via") == "drawn" else "「템플릿 슬라이드」",
                                   "url": _rel_url(run, run / str(s["underlay"].get("png") or ""))}
                                  if isinstance(s.get("underlay"), dict) else None),
                     "missing": list(s.get("missing_binds") or []), "flags": list(s.get("flags") or []),
                     "knowledge_missing": list(((s.get("knowledge_carried") or {}).get("missing")) or []),
                     "note": s.get("drawing_note"),
                     "px": s.get("expected_px") or {},
                     "prompt_url": _rel_url(run, run / str(s.get("prompt_file") or ""))
                     if s.get("prompt_file") else None})
    return {"rows": rows, "model_note": "슬라이드별로 정해 둔 모델은 이 방식에서 쓰이지 않습니다(codex에서만 적용)." if plan_unused else "",
            "indicator_url": _rel_url(run, journey_folders.folder_path(run, "08") / "디자인지표_읽기.md")}


def _session_review(run: Path) -> dict:
    p = run / imagedeck.REVIEW_MD
    out: dict = {}
    if not p.is_file():
        return out
    cur = None
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"## 장 (\d+)([a-z]?) - ", line)
        if m:
            cur = m.group(1) + m.group(2)
            out[cur] = {"verdict": "", "note": ""}
            continue
        if cur and line.startswith("- verdict:"):
            v = line.split(":", 1)[1].strip()
            out[cur]["verdict"] = "" if v.startswith("__") else v.split()[0]
        elif cur and line.startswith("- 지적"):
            out[cur]["note"] = line.split(":", 1)[1].strip() if ":" in line else ""
    return out


def _free_edit_view(run: Path) -> list[dict]:
    try:
        import free_edit
        rows = free_edit.listing(run)
    except Exception:
        return []
    man = _json_or(run / imagedeck.MANIFEST_NAME, {}) or {}
    by_n = {str(s.get("n")): s for s in man.get("slides") or [] if isinstance(s, dict)}
    out = []
    for r in rows:
        e = by_n.get(r["n"]) or {}
        orig = run / imagedeck.SLIDES_DIR / str(e.get("out_name") or "") if e.get("out_name") else None
        out.append({**r, "after_url": _rel_url(run, Path(r["file"])),
                    "before_url": _rel_url(run, orig) if orig and orig.is_file() and r["kind"] == "body" else None})
    return out


def revert_free_edit(run_id, n) -> dict:
    run = _validated_run_dir(run_id)
    if (_GO_JOBS.get(run.name) or {}).get("state") == "running":
        raise RequestError("지금 진행 중입니다 - 끝난 뒤에 해 주세요")
    proc = _pipeline("freeedit", "--run", run.name, "--slide", str(n), "--revert", timeout=300)
    if proc.returncode != 0:
        raise RequestError((proc.stdout or proc.stderr)[-300:])
    return {"ok": True, "next": f"{n}장을 원본으로 되돌리고 다시 조립했습니다 - 12에서 다시 확인해 주세요"}


def _style_refs_urls(run: Path, n, entry: "dict | None" = None) -> list[str]:
    e = entry or {}
    if e.get("render") == "html_form":
        return []
    try:
        import body_refs
        if "body_refs" in e:
            files = [r["file"] for r in e.get("body_refs") or [] if "style" in (r.get("roles") or [])]
        else:
            files = [r["file"] for r in body_refs.for_slide(run, n)[0] if "style" in r["roles"]]
        return [u for u in (_rel_url(run, run / body_refs.BODY_DIR / f) for f in files) if u]
    except Exception:
        return []


def _style_refs_stale(run: Path, entry: dict, img: Path) -> str:
    if entry.get("render") == "html_form":
        return ""
    try:
        import body_refs
        rp = run / body_refs.BODY_DIR / body_refs.REFS_FILE
        if rp.is_file() and rp.stat().st_mtime > img.stat().st_mtime + 1:
            return ("이 이미지는 지금 레퍼런스를 넣기 전에 그려졌습니다 — 바뀐 「이미지 화풍」으로 다시 그리려면 채팅에 "
                    f"“{entry.get('n')}장 다시 그려”라고 말하세요")
    except Exception:
        pass
    return ""


def _color_stale(run: Path, entry: dict, img: Path) -> str:
    cp = run / "design_contract.json"
    try:
        if cp.is_file() and img.is_file() and cp.stat().st_mtime > img.stat().st_mtime + 1:
            return (f"이 슬라이드는 지금 「키 컬러」로 바꾸기 전에 그려졌습니다(옛 색) — 새 색으로 다시 그리려면 채팅에 "
                    f"“{entry.get('n')}장 다시 그려”라고 말하세요")
    except OSError:
        pass
    return ""


def _km_view(run: Path, entry: dict, img: Path) -> "dict | None":
    v = km_draw.info(run, img) if entry.get("render") != "html_form" and page_structure.drop(run) else None
    return {"state": v["state"], "why": v.get("why") or "", "missing": list(v.get("missing") or [])} if v and v.get("state") in km_draw.STATES else None


def _slides_view(run: Path) -> "dict | None":
    man = _json_or(run / imagedeck.MANIFEST_NAME, None)
    if not isinstance(man, dict) or not man.get("slides"):
        return None
    by_n = imagedeck._storyline_by_n(run)
    human = _json_or(run / HUMAN_REVIEW, {}).get("slides") or {}
    session = _session_review(run)
    rows, fix = [], []
    for s in man["slides"]:
        if not isinstance(s, dict) or s.get("render") == "html":
            continue
        img = run / imagedeck.SLIDES_DIR / str(s.get("out_name") or "")
        if not img.is_file():
            continue
        key = f"{s.get('n')}{s.get('variant') or ''}"
        slide = by_n.get(str(s.get("n"))) or {}
        h = human.get(key) or {}
        redrawn = bool(h.get("verdict")) and img.stat().st_mtime > float(h.get("image_mtime") or 0) + 1
        verdict = "" if redrawn else (h.get("verdict") or "")
        if verdict == "fix":
            fix.append(str(s.get("n")))
        fields = [{"key": k, "text": v if isinstance(v, str) else
                   (" · ".join(str(x) for x in v) if isinstance(v, list) and all(isinstance(x, (str, int, float)) for x in v)
                    else json.dumps(v, ensure_ascii=False))}
                  for k, v in (slide.get("fields") or {}).items()]
        rows.append({"key": key, "n": s.get("n"), "title": slide.get("title") or "",
                     "message": slide.get("message") or "", "fields": fields,

                     "key_in_body": page_structure.drop(run) and s.get("render") == "html_form" and not page_structure.said(run, slide) and not imagedeck._closing_text_only(s, slide),
                     "key_over": page_structure.drop(run) and s.get("render") != "html_form" and not s.get("km_said") and not km_draw.in_image(run, img),
                     "key_img": _km_view(run, s, img),
                     "text_only": imagedeck._closing_text_only(s, slide),
                     "relation": relation.look_line(run, s.get("n")),
                     "flags": list(s.get("flags") or []), "missing": list(s.get("missing_binds") or []),
                     "image_url": _rel_url(run, img), "verdict": verdict, "note": h.get("note") or "",
                     "redrawn": redrawn, "session": session.get(key) or {},
                     "style_refs": _style_refs_urls(run, s.get("n"), s),
                     "style_stale": _style_refs_stale(run, s, img),
                     "color_stale": _color_stale(run, s, img)})
    if not rows:
        return None
    only = ",".join(dict.fromkeys(fix))
    return {"rows": rows, "seen": sum(1 for r in rows if r["verdict"]), "fix": len(fix),
            "color_stale": [r["n"] for r in rows if r["color_stale"]],
            "redo_cli": f"python proposal_system/scripts/proposal_pipeline.py imagedeck --run {run.name} "
                        f"--produce --redo --only {only}" if only else None}


def set_slide_verdict(run_id, key, verdict, note) -> dict:
    run = _validated_run_dir(run_id)
    key = str(key or "").strip()
    verdict = str(verdict or "").strip()
    if verdict not in SLIDE_VERDICTS:
        raise RequestError("판정은 ok(맞음) · fix(고칠 곳 있음) · 빈 값(안 봄) 중 하나")
    view = _slides_view(run) or {"rows": []}
    row = next((r for r in view["rows"] if r["key"] == key), None)
    if row is None:
        raise RequestError(f"이미지가 있는 슬라이드가 아닙니다: {key}")
    note = str(note or "").strip()[:1000]
    if verdict == "fix" and not note:
        raise RequestError("고칠 곳을 한 줄 적어 주세요(어디가 어떻게 틀렸는지)")
    p = run / HUMAN_REVIEW
    doc = _json_or(p, {})
    if not isinstance(doc, dict):
        doc = {}
    doc["_note"] = "사람 전속 — 에이전트는 이 판정을 대신 채우지 않는다(검토_체크.md와 같은 급)"
    slides = doc.setdefault("slides", {})
    img = run / imagedeck.SLIDES_DIR / unquote(row["image_url"].split("?", 1)[0].rsplit("/", 1)[-1])
    if verdict:
        slides[key] = {"verdict": verdict, "note": note, "at": _now(), "by": "dashboard",
                       "image_mtime": img.stat().st_mtime if img.is_file() else 0}
    else:
        slides.pop(key, None)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    after = _slides_view(run) or {}
    return {"ok": True, "seen": after.get("seen"), "fix": after.get("fix"), "redo_cli": after.get("redo_cli")}


def _deck_slides(run: Path) -> list:
    try:
        doc = json.loads((run / "deck.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [{"n": i, "id": str(s.get("slide_id") or i), "title": s.get("title") or "", "key": s.get("key_message") or "",
             "role": s.get("role") or "", "template_id": s.get("template_id") or "", "body": len(s.get("body") or [])}
            for i, s in enumerate((doc.get("slides") or []) if isinstance(doc, dict) else [], 1) if isinstance(s, dict)]


def _substeps_view(run: Path, key, nxt: dict) -> "dict | None":
    v = substeps.view(key, nxt)
    for it in (v or {}).get("items") or []:
        if it["key"] == "review" and it["state"] == "done" and not review.load_choice(run):
            it["state"], it["label"] = "skip", "검토 의견 — 안 고름"
    if v and key == "04" and not eligibility.unmet(run):
        v["items"] = [it for it in v["items"] if it["key"] != "eligibility" or it["state"] == "now"]
    if v and key == "06" and not ref_board.board_path(run).is_file() and not ref_board.pool(run):
        v["items"] = [it for it in v["items"] if it["key"] != "ref_board_make"]
    if v and key in ("07", "11"):
        gone = {"key_message"} if not key_message.applies(run) else set()
        if not ref_check.picks(run, key):
            gone.add("ref_check")
        if key == "11" and not ref_check.applies(run, "11"):
            gone.add("ref_check_agent")
        v["items"] = [it for it in v["items"] if it["key"] not in gone or it["state"] == "now"]
    if v and auto_mode.on(run):
        mine = {"our_files", "our_answers", "eligibility", "decision", "theme_confirm", "trial", "edit_pick", "edit_review"}
        for it in v["items"]:
            if it["who"] == "human" and it["key"] not in mine and not (it["state"] == "now" and (nxt.get("awaiting_human") or nxt.get("kind") == "checkpoint")):
                it["who"], it["who_label"] = "engine", "자동"
    if v and key == "08" and not trial.load(run):
        v["items"] = [it for it in v["items"] if it["key"] not in ("trial_make", "trial")]
    return v


def _preview_view(run: Path) -> dict:
    try:
        image_route = pipeline_state.render_route(run)[0] == "image_infographic"
    except Exception:
        image_route = False
    cands = []
    if image_route:
        for name, label in (("deck.images.html", "완성 이미지 덱"), (imagedeck.PREVIEW_HTML, "조립 미리보기")):
            f = run / name
            if f.is_file():
                cands.append((f.stat().st_mtime, f, label))
    if cands:
        mt, f, label = max(cands)
        return {"url": _rel_url(run, f), "mtime": int(mt), "kind": "assembled", "label": label}
    f = run / "deck.html"
    if f.is_file():
        return {"url": _rel_url(run, f), "mtime": int(f.stat().st_mtime), "kind": "review", "label": "검토 덱"}
    return {"url": None, "mtime": None, "kind": None, "label": ""}


def _sketch_css(run: Path) -> str:
    return page_structure.BODY_MSG_CSS if page_structure.drop(run) else ""


def run_summary(run_id: str) -> dict:
    run = _validated_run_dir(run_id)
    summ = _run_status_summary(run) or {}
    gate = summ.get("human_gate")
    try:
        nxt = pipeline_state.resolve(run).get("next") or {}
    except Exception:
        nxt = {}

    current_key = (journey_check.GATE_FOLDER_KEY.get(nxt.get("checkpoint") or "")
                   or journey_folders._current_folder_key({"next": nxt}))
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
        frames = ref_board._frame_labels()
        view = journey_folders.folder_path(run, "06") / ref_board.VIEW_NAME
        board = {"view_url": _rel_url(run, view) or _rel_url(run, run / ref_board.DIRNAME / ref_board.VIEW_NAME),
                 "css": _sketch_css(run),
                 "slides": [{"n": str(e.get("n")), "title": titles.get(str(e.get("n")), ""),
                             "recommended": e.get("recommended"), "chosen": chosen.get(str(e.get("n"))),

                             "candidates": [{"key": str(c.get("key")), "kind": c.get("approach"),
                                             "approach": ref_board.screen_label(c, frames),
                                             "thumb": _safe_url(run, ref_board.ref_path(run, c) or ""),
                                             "sketch": ref_board.sketch_doc(c) if c.get("layout_html") else "",
                                             "why": ("⚠ 원고가 적은 관계가 보이지 않는 배치 · " if c.get("relation_kept") is False else "") + (c.get("why") or "")} for c in e.get("candidates") or []]}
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
                   "awaiting_human": summ.get("awaiting_human"),
                   "check_path": pipeline_state.human_check_path(run, {"kind": "checkpoint", "checkpoint": gate})
                   if gate else None},
        "slide_form": slide_form.view(run),
        "key_forms": key_message.view(run),
        "ref_check": {k: _ref_check_view(run, k) for k in ref_check.PICK},
        "relations": {n: relation.dropped_line(r) for n, r in relation.rows(run).items() if r["state"] == "dropped"},
        "eligibility": eligibility.view(run),
        "auto": auto_mode.view(run, nxt, current_key), "trial": _trial_view(run),
        "editable": _editable_view(run) if current_key in ("13", "14") else None,
        "theme_plan": theme_plan.view(run),
        "structure": _structure_view(run),
        "ref_table": ref_table.view(run, current_key),
        "substeps": _substeps_view(run, current_key, nxt),
        "saved": _saved_marks(run),
        "theme_saved": _theme_saved(run),
        "final_gaps": review_resolve.final_gaps(run) if gate == "design" else [],
        "review": _review_view(run, gate, nxt),
        "look": {**look.view(run, SKINS_DIR), "refs": look.list_refs(run),
                 "recolor": recolor.status(run),
                 "frozen": design_contract.path(run).is_file()},


        "skip_06": pipeline_state.render_route(run) == ("image_infographic", "off"),
        "deck_form": {"value": df, "text": deck_form.describe(df), "allow": deck_form.allowed(run),
                      "allow_labels": deck_form.ALLOW,
                      "draw_options": deck_form.DRAW, "ask": deck_form.ASK},
        "journey": journey, "overview_url": _rel_url(run, journey_folders.journey_root(run) / journey_folders.OVERVIEW_NAME),
        "deck_url": _rel_url(run, run / "deck.html"),

        "deck_mtime": int((run / "deck.html").stat().st_mtime) if (run / "deck.html").is_file() else None,
        "preview": _preview_view(run),
        "images_url": _rel_url(run, run / "deck.images.html"),
        "final_url": _rel_url(run, run / "deck.final.html"),
        "deck_slides": _deck_slides(run),
        "ref_board": board, "style": style, "skeleton": _skeleton_view(run),
        "rewind": {g: {**pt, "label": pipeline_state.CHECKPOINT_LABEL.get(g, g)}
                   for g, pt in rewind.points(run).items()},
        "our_info": (our_info.view(run) if (our_info.root(run).is_dir() or gate in pipeline_state.INPUT_CHECKPOINTS)
                     else None),
        "reading": {"theme": _theme_view(run), "prompts": _prompts_view(run), "slides": _slides_view(run)},
        "theme_ref": _theme_ref_view(run),
        "volume": _volume_view(run),
        "review05": _review05_view(run),
        "quickdeck": quickdeck.view(run),
        "statements": volume.statement_view(run) if (run / "storyline.json").is_file() else None,
        "free_edit": _free_edit_view(run),
        "go": {**_go_next(run), "running": (_GO_JOBS.get(run.name) or {}).get("state") == "running"},
    }


SKINS_DIR = ROOT / "skins"


def add_reference(run_id, path, use, pages=None, to=None, note=None, crops=None) -> dict:
    run = _validated_run_dir(run_id)
    try:
        got = look.add_ref(run, str(path or ""), str(use or ""), pages=pages or "", to=str(to or "all"),
                           note=str(note or ""), crops=crops)
    except (look.LookError, ValueError) as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, **got, "next": f"{len(got['files'])}개를 「{look.USE_SHORT.get(got['use'], got['use'])}」으로 넣었습니다"
            + (" (슬라이드는 06 「슬라이드별 제작 방식」 표의 「② 배치」가 찾습니다)" if got.get("pool") else "")
            + _style_limit_note(run, got)
            + (" - 이미지 프롬프트에는 다음 번들 때 반영됩니다" if (run / imagedeck.MANIFEST_NAME).is_file() else "")}


def _style_limit_note(run: Path, got: dict) -> str:
    if got.get("use") != "style":
        return ""
    try:
        import body_refs
        allst = [i for i in body_refs.load(run)["items"] if "style" in (i.get("roles") or []) and i.get("slides") == "all"]
    except Exception:
        return ""
    if len(allst) <= body_refs.MAX_PER_ROLE:
        return ""
    keep = ", ".join(i["file"] for i in allst[:body_refs.MAX_PER_ROLE])
    return (f" - 주의: 「이미지 화풍」은 슬라이드마다 {body_refs.MAX_PER_ROLE}장까지만 붙습니다(지금 {len(allst)}장 → 앞의 {keep}만 쓰임). "
            "가장 닮게 하고 싶은 쪽만 남기고 나머지는 빼 주세요(삽화가 큰 쪽이 잘 먹힙니다)")


def upload_reference(run_id, name, data_b64, kind=None) -> dict:
    import base64
    run = _validated_run_dir(run_id)
    try:
        data = base64.b64decode(str(data_b64 or "").split(",")[-1], validate=False)
        f = look.save_upload(run, str(name or ""), data)
        th = look.page_thumbs(run, str(f))
        if kind in ref_table.KINDS:
            ref_table.set_kinds(run, f.name, [kind])
    except (look.LookError, ValueError) as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "path": str(f), **th,
            "next": f"올렸습니다: {f.name}" + (f" ({th['pages']}쪽)" if th["pages"] else "")
            + f" — 쓰임새는 AI가 추천합니다: 다 올렸으면 채팅에 「{ref_table.ASK}」(06 시작이면 「다 정했어요」 버튼)"}


def _review_mode(run: Path) -> str:
    return "resolve" if pipeline_state.read_ack(run, "decision") is None else "accept"


def _review_view(run: Path, gate, nxt: dict) -> dict:
    where = "05" if gate == "decision" else ("ship" if nxt.get("kind") == "done" or nxt.get("stage") == "approve" else None)
    items = review_resolve.open_items(run, undecided=where == "ship") if where else []
    return {"where": where, "open": items, "mode": _review_mode(run)}


def review_waive(run_id) -> dict:
    run = _validated_run_dir(run_id)
    if _review_mode(run) == "resolve":
        n = review_resolve.waive_all(run)
        return {"ok": True, "n": n, "next": f"「확인 필요」 {n}건을 이대로 넘깁니다 — 다음 진행 때 그 자리 줄을 빼고 다시 그립니다"}
    n = review_resolve.accept_all(run)
    return {"ok": True, "n": n, "next": f"「확인 필요」 {n}건을 이대로 확정했습니다 — 덱은 그대로이고, 다시 묻지 않습니다"}


def review_fill(run_id, slide_id, tag, fact) -> dict:
    run = _validated_run_dir(run_id)
    fact = str(fact or "").strip()
    if not fact:
        raise RequestError("채울 내용을 적어 주세요")
    if _review_mode(run) != "resolve":
        raise RequestError("내용확정(05) 뒤에는 여기서 채우지 않습니다 - 채팅에 고칠 내용을 말하세요")
    try:
        review_resolve.fill(run, slide_id, str(tag or ""), fact)
    except KeyError as exc:
        raise RequestError("그 항목을 찾지 못했습니다 - 새로고침해 주세요") from exc
    return {"ok": True, "next": "채웠습니다 — 다음 진행 때 본문에 넣어 다시 그립니다"}


def ref_table_confirm(run_id, picks) -> dict:
    run = _validated_run_dir(run_id)
    try:
        nxt = pipeline_state.resolve(run).get("next") or {}
    except Exception:
        nxt = {}
    key = (journey_check.GATE_FOLDER_KEY.get(nxt.get("checkpoint") or "")
           or journey_folders._current_folder_key({"next": nxt}))
    uses = ref_table.STAGE_USES.get(key or "")
    if not uses:
        raise RequestError("지금 단계에선 레퍼런스 칸을 고르지 않습니다(06 「배치」 · 07 「전체 디자인」·「상자 디자인」 · 08 「이미지 화풍」·「맞춤 슬라이드 참고」)")
    if not isinstance(picks, list):
        raise RequestError("picks는 목록이어야 합니다")
    if ref_table.unsuggested(run):
        raise RequestError("새로 올린 파일의 쓰임새를 AI가 아직 추천하지 않았습니다 — 추천이 들어온 뒤(체크된 채 뜹니다) 확정하세요")
    got = ref_table.confirm(run, uses, picks)
    names = "·".join(look.USE_SHORT[u] for u in uses)

    have = {u: 0 for u in uses}
    for r in ref_table.rows(run):
        for u in uses:
            if r["cells"].get(u) == "added":
                have[u] += 1
    per = " · ".join(f"「{look.USE_SHORT[u]}」 {have[u]}개" for u in uses)
    msg = (f"「{names}」 확정 — 새로 {len(got['added'])}개 넣음, 지금 {per}"
           )
    if got["errors"]:
        msg += " · 못 넣은 것: " + "; ".join(got["errors"][:3])
    return {"ok": True, **got, "next": msg}


def _ref_done_guard(run: Path, use: str) -> None:
    try:
        nxt = pipeline_state.resolve(run).get("next") or {}
    except Exception:
        return
    key = (journey_check.GATE_FOLDER_KEY.get(nxt.get("checkpoint") or "")
           or journey_folders._current_folder_key({"next": nxt}))
    if ref_table.column_state(run, key).get(use) == "done":
        st = dict(ref_table.COLUMNS).get(use, "")
        raise RequestError(f"「{look.USE_SHORT.get(use, use)}」 칸은 {st}에서 확정이 끝났습니다 - 바꾸려면 {st} 단계 화면의 🔓 다시 열기 버튼으로 되돌아가세요")


def ref_table_drop(run_id, name, page, use) -> dict:
    run = _validated_run_dir(run_id)
    _ref_done_guard(run, str(use or ""))
    n = ref_table.drop(run, str(name or ""), page or 0, str(use or ""))
    if not n:
        raise RequestError("그 칸에 넣은 것이 없습니다 - 새로고침해 주세요")
    return {"ok": True, "next": f"「{look.USE_SHORT.get(str(use), use)}」에서 뺐습니다"}


def ref_table_drop_legacy(run_id, use, key) -> dict:
    run = _validated_run_dir(run_id)
    _ref_done_guard(run, str(use or ""))
    try:
        ref_table.drop_legacy(run, str(use or ""), str(key or ""))
    except (look.LookError, ValueError) as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "next": "뺐습니다"}


def ref_table_crop(run_id, name, page, use, crops) -> dict:
    run = _validated_run_dir(run_id)
    if use not in ref_table.REGION_USES:
        raise RequestError("영역은 「이미지 화풍」·「상자 디자인」 칸만 고칩니다")
    if crops != "whole" and not isinstance(crops, list):
        raise RequestError("crops는 네모 목록이거나 whole이어야 합니다")
    ref_table.set_crops(run, str(name or ""), page or 0, use, crops)
    return {"ok": True, "next": "영역을 저장했습니다 — 칸을 체크하고 확정하면 이 영역으로 넣습니다"}


def ref_table_page(run_id, name, page) -> dict:
    run = _validated_run_dir(run_id)
    try:
        pg = int(page)
    except (TypeError, ValueError) as exc:
        raise RequestError("쪽 번호가 필요합니다") from exc
    ref_table.add_page(run, Path(str(name or "")).name, pg)
    return {"ok": True, "next": f"{pg}쪽을 표에 더했습니다"}


def ref_upload_path(run_id, path, kind=None) -> dict:
    run = _validated_run_dir(run_id)
    src = Path(str(path or "").strip().strip('"'))
    if not src.is_file():
        raise RequestError(f"파일이 없습니다: {src}")
    try:
        f = look.save_upload(run, src.name, src.read_bytes())
        if kind in ref_table.KINDS:
            ref_table.set_kinds(run, f.name, [kind])
    except look.LookError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "path": str(f), "next": f"올렸습니다: {f.name} — 쓰임새는 AI가 추천합니다(다 올렸으면 채팅에 「{ref_table.ASK}」, 06 시작이면 「다 정했어요」 버튼)"}


def ref_table_drop_file(run_id, name) -> dict:
    run = _validated_run_dir(run_id)
    name = Path(str(name or "")).name
    if not name or not (run / look.UPLOAD_DIR / name).is_file():
        raise RequestError("그 파일이 올린 목록에 없습니다")
    look.decline_upload(run, name)
    return {"ok": True, "next": f"{name}을(를) 표에서 뺐습니다"}


def reference_page_big(run_id, path, page) -> dict:
    run = _validated_run_dir(run_id)
    try:
        rel = look.page_big(run, str(path or ""), int(page or 1))
    except (look.LookError, ValueError, RuntimeError) as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "url": _rel_url(run, run / rel)}


def reference_pages(run_id, path) -> dict:
    run = _validated_run_dir(run_id)
    try:
        return {"ok": True, **look.page_thumbs(run, str(path or ""))}
    except (look.LookError, ValueError, RuntimeError) as exc:
        raise RequestError(str(exc)) from exc


def drop_reference(run_id, use, key) -> dict:
    run = _validated_run_dir(run_id)
    try:
        look.drop_ref(run, str(use or ""), str(key or ""))
    except (look.LookError, ValueError) as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True}


def set_look(run_id, choice) -> dict:
    run = _validated_run_dir(run_id)
    if (_GO_JOBS.get(run.name) or {}).get("state") == "running":
        raise RequestError("지금 진행 중입니다 - 끝난 뒤에 정해 주세요")
    def _snap():
        ov = _json_or(run / look.OVERRIDES, {}) or {}
        br = _json_or(run / "design_brief.json", {}) or {}
        acc = str((ov.get("colors") or {}).get("accent") or look.key_color(run) or "").lstrip("#").upper()
        cc = (design_contract.load(run) or {}).get("chrome_contract") or {}
        return (acc, (br.get("skin") or {}).get("value"), json.dumps(cc.get("background_plan"), sort_keys=True),
                imagedeck.theme_css(run), look.point_color(run))
    if isinstance(choice, dict) and choice.get("kind") == "cover":
        try:
            doc = look.set_cover(run, choice.get("tone") or None)
        except look.LookError as exc:
            raise RequestError(str(exc)) from exc
        msg = "표지 밝기를 정했습니다"
        if design_contract.path(run).is_file():
            try:
                imagedeck.render_theme_preview(run, image_route=pipeline_state.render_route(run)[0] == "image_infographic")
                msg += " - 07 테마 미리보기를 새 표지로 다시 찍었습니다(아래 테마 미리보기)"
            except Exception as exc:
                msg += f" - 미리보기를 다시 찍지 못했습니다({str(exc)[:80]}) - 다음 진행 때 다시 찍힙니다"
        return {"ok": True, "look": doc, "next": msg}
    before = _snap()
    try:
        doc = look.record(run, choice if isinstance(choice, dict) else {}, skins_dir=SKINS_DIR)
    except look.LookError as exc:
        raise RequestError(str(exc)) from exc
    msg = "정했습니다"
    if design_contract.path(run).is_file() and _snap() == before:
        return {"ok": True, "look": doc, "next": "저장했습니다 - 지금 견본과 같은 색이라 견본을 다시 찍지 않습니다"}
    if design_contract.path(run).is_file():
        proc = _pipeline("go", "--run", run.name, "--refreeze-contract", timeout=300)
        if proc.returncode != 0:
            raise RequestError("정했지만 테마를 다시 확정하지 못했습니다: " + (proc.stderr or proc.stdout)[-300:])
        try:
            nxt = pipeline_state.resolve(run).get("next") or {}
        except Exception:
            nxt = {}
        if nxt.get("checkpoint") == "theme_confirm":
            msg = "정했고 테마를 다시 확정했습니다 - 07 테마확정에서 새 색을 확인해 주세요"
            if (run / imagedeck.MANIFEST_NAME).is_file():
                msg += "(이미지 단계는 다음 진행 때 새 색으로 다시 묶습니다)"
        elif nxt.get("kind") == "done" or "승인" in str(nxt.get("why") or ""):
            msg = ("계약에는 새 색을 넣었지만 이 run은 이미 승인돼 공정이 다시 열리지 않습니다 - "
                   "새 색으로 다시 만들려면 새 run에서 정해 주세요")
        else:
            msg = "정했고 테마를 다시 확정했습니다 - 다음 진행에서 새 색이 반영됩니다"
        rc = recolor.status(run)
        if rc["state"] == "moved":
            msg += " · 배경과 제목 띠도 이 색 계열로 옮겼습니다"
        elif rc["state"] == "same":
            msg += " · 테마가 이미 이 색 계열이라 배경은 그대로입니다"
        if rc["images"] and rc["state"] == "moved":
            msg += f" · 배경이 이미지인 곳({', '.join(rc['images'])})은 색이 바뀌지 않습니다 - AI에게 배경을 다시 그려 달라고 해 주세요"
    else:
        msg = "정했습니다 - 테마를 확정할 때 이 색이 들어갑니다"
    return {"ok": True, "look": doc, "next": msg}


def set_slide_form(run_id, picks) -> dict:
    run = _validated_run_dir(run_id)
    if not isinstance(picks, dict):
        raise RequestError("picks는 {장 번호: {draw: image|html|drawn, motion: true|false}} 꼴이어야 한다")
    try:
        got = slide_form.record(run, picks, by="dashboard")
    except slide_form.SlideFormError as exc:
        raise RequestError(str(exc)) from exc
    route = {"image_infographic": "이미지 슬라이드가 있어 이미지 경로로 만든다(나머지 슬라이드는 검토 덱에서 찍어 섞는다)",
             "html_editable": "이미지 슬라이드가 없어 HTML 경로로 만든다"}.get(got["route"], "")
    return {"ok": True, "saved": got["saved"], "route": got["route"],
            "next": f"{got['saved']}장을 정했습니다. {route}".strip()
                    + (" 「슬라이드 배치」는 이미 있어 그대로입니다 — 바꾼 슬라이드의 배치를 다시 정하려면 에이전트에게 알려 주세요."
                       if (run / "wireframe.json").is_file() and not (run / "ref_board.json").is_file() else "")}


def set_deck_form(run_id, draw, motion, allow=None) -> dict:
    run = _validated_run_dir(run_id)
    try:
        if allow is not None:
            doc = deck_form.record_allow(run, allow, by="dashboard")
            return {"ok": True, "deck_form": doc, "text": deck_form.describe(doc)}
        doc = deck_form.record(run, str(draw or ""), motion, by="dashboard")
    except deck_form.DeckFormError as exc:
        raise RequestError(str(exc)) from exc
    return {"ok": True, "deck_form": doc, "text": deck_form.describe(doc)}


PIPELINE = ROOT / "proposal_system" / "scripts" / "proposal_pipeline.py"


def _pipeline(*argv: str, timeout: int = 180) -> "subprocess.CompletedProcess":
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([sys.executable, str(PIPELINE), *argv], cwd=str(ROOT), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)


_GO_JOBS: dict = {}
_GO_LOCK = threading.Lock()
GO_TIMEOUT = 1800
def _produce_who() -> str:
    try:
        import image_setup
        c = image_setup.chosen()
    except Exception:
        c = None
    if c in ("codex", "agy"):
        return f"이미지 생성은 {c} 사용량을 씁니다"
    if c == "manual":
        return "이미지는 사람이 프롬프트를 웹 이미지 도구에 붙여 그립니다"
    return "이미지 생성은 에이전트가 맡습니다"


_NOT_BY_GO = (" --produce", " ship --run")


AFTER_SAVE = {"/api/restore-draft", "/api/theme-plan", "/api/structure-pick", "/api/ref-table-confirm", "/api/volume-picks", "/api/statement-picks",
              "/api/ref-board-pick", "/api/slide-form", "/api/review-picks", "/api/review-choice", "/api/theme-mode",
              "/api/style-pick", "/api/theme-check", "/api/font-pick", "/api/font-set", "/api/look", "/api/deck-form",
              "/api/key-message", "/api/ref-check", "/api/editable-pick", "/api/run-mode", "/api/auto-change", "/api/auto-retry", "/api/trial"}


SAVED_FILES = {
    "volSec": ("volume_mode.json", "volume_picks.json"), "stSec": ("statement_picks.json",), "formSec": ("deck_form.json",),
    "structSec": ("structure_pick.json",), "sfSec": ("slide_form.json", "ref_board.json"), "revSec": ("review_choice.json",),
    "styleSec": ("style_review/pick.json",), "themeSec": ("theme_plan_pick.json", "look.json", "theme_mode.json"),
    "keySec11": ("look.json",), "lookSec": ("ref_table.json",),
}


def _saved_marks(run: Path) -> dict:
    out = {}
    for sec, names in SAVED_FILES.items():
        ts = [p.stat().st_mtime for p in (run / n for n in names) if p.is_file()]
        if sec == "lookSec":
            ts = ts if ref_table.confirmed_now(run) else []
        if ts:
            out[sec] = datetime.fromtimestamp(max(ts)).strftime("%H:%M")
    q = quickdeck.files(run)
    if q.get("html"):
        out["quickSec"] = datetime.fromtimestamp(q["html"].stat().st_mtime).strftime("%H:%M")
    return out


def _theme_saved(run: Path) -> dict:
    def hm(doc) -> str:
        at = str(doc.get("at") or "") if isinstance(doc, dict) else ""
        return at[11:16] if len(at) >= 16 else ""
    lk = _json_or(run / "look.json", {})
    lk = lk if isinstance(lk, dict) else {}
    out = {"key": hm(lk) if lk.get("kind") else "", "cover": hm(lk.get("cover")),
           "tplan": hm(_json_or(run / "theme_plan_pick.json", {})), "tref": hm(_json_or(run / "theme_mode.json", {})),
           "kmsg": hm(_json_or(run / key_message.PICK_FILE, {})), "rchk": hm(_json_or(run / ref_check.PICK["07"], {}))}
    return {k: v for k, v in out.items() if v}


def _after_save(run_id, res: dict) -> dict:
    try:
        run = _validated_run_dir(run_id)
        n = _go_next(run)
    except Exception:
        return res
    base = re.sub(r"\s*[—-]?\s*(이제\s*)?에이전트에게 “[^”]*”(라고 하(면|세요)[^.·]*)?\.?", "", str(res.get("next") or "")).rstrip(" .—-·")
    if n.get("can") and not n.get("confirm") and n.get("label") != "▶ 확인한 대로 이어 가기" \
            and not os.environ.get("AUTOPROPOSAL_NO_AUTO_GO"):
        try:
            start_go(run.name)
            res["go"] = "running"
            hint = f"이어서 「{str(n.get('label') or '').lstrip('▶ ')}」을 진행합니다(따로 누를 것 없음)"
        except RequestError:
            hint = ""
    elif n.get("who") == "session":
        hint = f"다음은 에이전트 차례 — 채팅에 “{run.name} run go”"
    elif n.get("who") in ("pick", "human"):
        hint = "다음은 사람 차례 — " + str(n.get("why") or "").replace("「사람 차례」입니다 - ", "")
    else:
        hint = ""
    res["next"] = (base + (" · " + hint if hint else "")) if base else hint
    return res


def _ship_turn(run: Path, cmd: str) -> dict:
    try:
        ed = editable_pptx.status(run)
    except Exception:
        ed = None
    if ed == "ready" or (ed == "pick" and not (run / "deck.pptx").is_file()):
        return {"can": False, "who": "ship", "command": cmd, "say": f"「{run.name} PPTX 만들어줘」", "web": ed,
                "why": ("고른 것이 모두 정해졌습니다 - 13의 PPTX 만들기 버튼을 누르세요." if ed == "ready"
                        else "웹 덱이 완성됐습니다. PPTX는 원할 때 만듭니다." if auto_mode.on(run) else "12 확인은 끝났고, PPTX는 아직 만들지 않았습니다.")}
    if (run / "deck.pptx").is_file():
        return {"can": False, "who": "done", "pptx": True, "command": "",
                "why": "PPTX까지 만들었습니다 - 더 할 일이 없습니다. 12 확인을 다시 한 뒤라면 채팅에서 PPTX를 다시 만들어 달라고 하세요."}
    return {"can": False, "who": "ship", "command": cmd, "say": f"「{run.name} PPTX 만들어줘」",
            "why": "12 확인은 끝났고, PPTX는 아직 만들지 않았습니다."}


def _go_next(run: Path) -> dict:
    lk = run / ".go.lock"
    try:
        if lk.is_file() and time.time() - lk.stat().st_mtime < 900 and (_GO_JOBS.get(run.name) or {}).get("state") != "running":
            return {"can": False, "who": "session", "busy": True, "why": "지금 에이전트(채팅)의 go가 진행 중입니다 - 끝나면 이 화면이 다음 할 일을 보여 줍니다."}
    except OSError:
        pass
    if imagedeck.producing(run):
        return {"can": False, "who": "session", "busy": True, "drawing": True, "note": imagedeck.producing_note(run), "why": "지금 이미지를 그리고 있습니다 - 끝나면 이 화면이 다음 할 일을 보여 줍니다."}
    try:
        nxt = pipeline_state.resolve(run).get("next") or {}
    except Exception as exc:
        return {"can": False, "who": "error", "why": f"상태를 읽지 못했습니다: {exc}"}
    summ = _run_status_summary(run) or {}
    kind = nxt.get("kind")
    cmd = str(nxt.get("command") or "")
    say = f"「{run.name} run go」"
    if kind == "done":
        return _ship_turn(run, cmd)
    if kind == "llm" and str(nxt.get("why") or "").startswith("「에이전트 차례」 「전체 디자인」 레퍼런스"):
        return {"can": False, "who": "session", "say": say,
                "why": "「에이전트 차례」입니다 - 에이전트가 레퍼런스에서 테마 적용안(배경 모양·제목 띠·색)을 읽어 올 차례입니다 - 채팅에 go라고 치세요."}
    if kind == "llm" and nxt.get("awaiting_human") == "ref_table":
        return {"can": False, "who": "pick",
                "why": "「사람 차례」입니다 - 「레퍼런스 표」의 지금 단계 칸에 AI 추천이 체크돼 있습니다. 보고 고친 뒤 "
                       "칸 아래 확정 버튼을 누르면 다음으로 갑니다(안 쓰면 체크를 풀고 확정)."}
    if kind == "llm" and nxt.get("awaiting_human") == "theme_plan":
        return {"can": False, "who": "pick",
                "why": "「사람 차례」입니다 - 07 「테마 구성」에서 테마 종류와 장을 보고(AI 추천이 미리 골라져 있음) 저장한 뒤 다음으로 갑니다."}
    if kind == "llm" and nxt.get("awaiting_human") in PICK_1_71:
        return {"can": False, "who": "pick", "why": "「사람 차례」입니다 - " + PICK_1_71[nxt["awaiting_human"]] + "."}
    if kind == "llm" and nxt.get("awaiting_human") == "structure":
        return {"can": False, "who": "pick",
                "why": "「사람 차례」입니다 - 아래 「쪽 구조」에서 부제 줄 빼기/남기기를 고르고 저장한 뒤 다음으로 갑니다."}
    if kind == "llm" and nxt.get("awaiting_human") == "ref_board":
        return {"can": False, "who": "pick",
                "why": "「사람 차례」입니다 - 아래 「슬라이드별 제작 방식」 표에서 「② 배치」를 고르고 저장한 뒤 다음으로 갑니다."}
    if kind == "llm":
        return {"can": False, "who": "session",
                "why": "「에이전트 차례」입니다 - 위 파란 띠대로 채팅에 go라고 치세요.", "say": say,
                "detail": nxt.get("why") or ""}
    if kind == "checkpoint":
        cp = nxt.get("checkpoint") or ""
        if pipeline_state.is_human(cp):
            if summ.get("human_acked"):
                return {"can": True, "confirm": False, "label": "▶ 확인한 대로 이어 가기",
                        "why": "확인이 기록됐습니다 - 이어 갈 수 있습니다."}
            btn = {"our_files": "다 올렸어요 버튼(또는 자료 없이 진행 버튼)",
                   "our_answers": "답 다 했어요 버튼(또는 답 없이 진행 버튼)"}.get(cp, "검토 완료 버튼" + ("(또는 건너뛰기)" if summ.get("human_skippable") else ""))
            return {"can": False, "who": "human",
                    "why": f"사람 확인 차례입니다 - 위 {btn}을 먼저 눌러 주세요."}
        if cp == "research":
            inst = pipeline_state.notice_institution(run)
            who = f"「{inst}」" if inst else "발주처"
            return {"can": True, "confirm": True, "label": "조사 없이 진행", "say": f"{run.name} 발주처 조사해줘",
                    "why": (f"선택: {who}의 공개 자료(미션·사업 방향·대표색)를 찾아 제안 도입부와 색에 씁니다. "
                            "하려면 채팅에 아래 말을 에이전트에게 하고, 안 하면 조사 없이 진행 버튼을 누르세요.")}
        label = pipeline_state.CHECKPOINT_LABEL.get(cp, cp)
        return {"can": True, "confirm": True, "label": "이 관문 넘기고 진행",
                "why": f"건너뛸 수 있는 「확인 관문」({label})에서 멈춰 있습니다 - 넘기고 이어 갑니다."}
    if kind == "command" and any(k in cmd for k in _NOT_BY_GO):
        if "--produce" not in cmd:
            return _ship_turn(run, cmd)
        who = _produce_who()
        return {"can": False, "who": "session", "why": f"{who} - 에이전트에게 맡기거나 터미널에서 돌려 주세요.",
                "command": cmd, "say": say}

    step = pipeline_state.STAGE_LABEL.get(str(nxt.get("stage") or ""), "")
    return {"can": True, "confirm": False, "label": f"▶ {step}" if step else "다음 단계 진행", "step": step,
            "why": (summ.get("label") or "다음 단계").replace("진행 중 · ", "")}


def _go_worker(run: Path, job: dict, confirm: bool, args: "list[str] | None" = None) -> None:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    argv = [sys.executable, str(PIPELINE)] + (args or ["go", "--run", run.name] + (["--confirm"] if confirm else []))
    lines: list = job["lines"]
    try:
        proc = subprocess.Popen(argv, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", env=env)
        job["pid"] = proc.pid
        def _expire():
            job["timed_out"] = True
            proc.kill()
        timer = threading.Timer(GO_TIMEOUT, _expire)
        timer.start()
        try:
            for line in proc.stdout:
                lines.append(line.rstrip("\n"))
                if len(lines) > 400:
                    del lines[:len(lines) - 400]
            rc = proc.wait()
        finally:
            timer.cancel()
            proc.stdout.close()
        job["rc"] = rc
        if job.get("timed_out"):
            lines.append(f"[웹] {GO_TIMEOUT // 60}분 안에 끝나지 않아 멈췄습니다.")
    except Exception as exc:
        job["rc"] = -1
        lines.append(f"[웹] 실행하지 못했습니다: {type(exc).__name__}: {exc}")
    job["state"] = "done"
    job["ended"] = _now()


def start_go(run_id) -> dict:
    run = _validated_run_dir(run_id)
    nxt = _go_next(run)
    if not nxt.get("can"):
        raise RequestError(nxt.get("why") or "지금은 진행할 수 없습니다")
    confirm = bool(nxt.get("confirm"))
    with _GO_LOCK:
        job = _GO_JOBS.get(run.name)
        if job and job.get("state") == "running":
            raise RequestError("이미 진행 중입니다 - 끝날 때까지 기다려 주세요")
        job = {"state": "running", "started": _now(), "lines": [], "confirm": confirm}
        _GO_JOBS[run.name] = job
    threading.Thread(target=_go_worker, args=(run, job, confirm), daemon=True).start()
    return {"ok": True, "state": "running"}


TURN_FREE = {"/api/go", "/api/run-mode", "/api/ref-pages", "/api/ref-page-big", "/api/ref-table-page", "/api/review-paste-prompt", "/api/review-setup", "/api/review-test",
             "/api/font-recheck", "/api/quickdeck-save", "/api/run-hide", "/api/start-brief", "/api/start-bid", "/api/start-notice"}
EDIT_GRACE_S = 20
UPLOADS = {"/api/ref-upload", "/api/our-upload"}
_EDIT_AT: dict = {}


class TurnLocked(RequestError):
    pass


def check_turn(path: str, run_id, unlock: bool = False, more: bool = False) -> None:
    if path in TURN_FREE:
        return
    run = _validated_run_dir(run_id)
    n = _go_next(run)
    if (_GO_JOBS.get(run.name) or {}).get("state") == "running" or n.get("busy"):
        raise TurnLocked("저장하지 않았습니다 - 지금 AI가 이 run을 진행하고 있습니다. 끝나면 열립니다")
    now, (at, kind) = time.monotonic(), _EDIT_AT.get(run.name, (-1e9, ""))
    follows = now - at <= EDIT_GRACE_S and path != "/api/ack" and (kind == "more" or (kind == "upload" and path in UPLOADS))
    if n.get("who") == "session" and not (unlock and path != "/api/ack") and not follows:
        raise TurnLocked("저장하지 않았습니다 - AI가 일할 차례라 잠겨 있습니다. 꼭 고쳐야 하면 맨 위 파란 띠에서 잠금을 푸세요")
    _EDIT_AT[run.name] = (now, "more" if more else "upload" if path in UPLOADS else "")


def _start_job(run: Path, args: "list[str]") -> dict:
    with _GO_LOCK:
        if (_GO_JOBS.get(run.name) or {}).get("state") == "running":
            raise RequestError("이미 진행 중입니다 - 끝날 때까지 기다려 주세요")
        job = {"state": "running", "started": _now(), "lines": [], "confirm": False}
        _GO_JOBS[run.name] = job
    threading.Thread(target=_go_worker, args=(run, job, False, args), daemon=True).start()
    return {"ok": True, "state": "running", "go": "running"}


def go_status(run_id) -> dict:
    run = _validated_run_dir(run_id)
    job = _GO_JOBS.get(run.name) or {}
    out = {"state": job.get("state") or "idle", "started": job.get("started"), "ended": job.get("ended"),
           "rc": job.get("rc"), "log": list(job.get("lines") or [])[-60:]}
    if out["state"] != "running":
        out["next"] = _go_next(run)
    return out


def pick_ref_board(run_id, spec) -> dict:
    run = _validated_run_dir(run_id)
    try:
        chosen = ref_board.pick(run, str(spec or ""))
        switched = ref_board.sync_slide_form(run)
        folder = journey_folders.folder_path(run, "06")
        ref_board.apply(run, folder if folder.is_dir() else None)
    except ref_board.RefBoardError as exc:
        raise RequestError(str(exc)) from exc
    sw = (f" {', '.join(switched)}장은 「맞춤 슬라이드」로 바꿨습니다(레퍼런스 배치를 따르도록)." if switched else "")

    if (run / "deck.json").is_file() and not (run / "wireframe.json").is_file():
        proc = _pipeline("wireframe", "--bundle", "--run", run.name)
        if proc.returncode != 0:
            return {"ok": True, "chosen": chosen,
                    "next": "골랐습니다. 「슬라이드 배치」 프롬프트는 다시 만들지 못했습니다: " + (proc.stderr or proc.stdout)[-300:]}
        return {"ok": True, "chosen": chosen, "rebundled": True, "switched": switched,
                "next": "골랐습니다." + sw + " 「슬라이드 배치」 프롬프트에 반영했습니다 — 에이전트에게 “go”라고 하면 이 선택으로 「슬라이드 배치」를 정합니다."}
    if (run / "wireframe.json").is_file():
        return {"ok": True, "chosen": chosen, "switched": switched,
                "next": "골랐습니다." + sw + " 「슬라이드 배치」가 이미 있어 그대로입니다 — 바꾼 슬라이드를 다시 정하려면 에이전트에게 알려 주세요."}
    return {"ok": True, "chosen": chosen, "switched": switched, "next": "골랐습니다." + sw + " 「슬라이드 배치」 단계에서 쓰입니다."}


def start_bid_run(bid_no) -> dict:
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
            "next": f"착수했습니다. 에이전트에게 “{name} run go”라고 하면 이어 갑니다."}


def start_notice_run(bid_no) -> dict:
    import open_notices
    safe = _validated_bid_no(bid_no)
    name = f"gen_{safe}"
    from urllib.parse import quote
    url = f"/run/{quote(name)}"
    if (RUNS / name).is_dir():
        return {"ok": True, "run": name, "url": url, "existed": True, "next": "이미 시작한 공고입니다 - run 화면으로 갑니다."}
    try:
        found = json.loads(LAST_SEARCH.read_text(encoding="utf-8")).get("bids") or []
    except (OSError, ValueError):
        found = []
    bid = next((b for b in found if b.get("bid_no") == safe and b.get("source") in open_notices.SOURCES), None)
    if not bid:
        raise RequestError("마지막 검색 결과에서 이 공고를 찾지 못했습니다 - 다시 검색한 뒤 착수하세요")
    BRIEFS.mkdir(parents=True, exist_ok=True)
    files = BRIEFS / f"{name}_files"
    detail = open_notices.fetch_detail(bid, files)

    def rel(p):
        try:
            return Path(p).resolve().relative_to(ROOT).as_posix()
        except ValueError:
            return str(p)
    detail["locked"] = [p for p in detail["files"] if our_info.is_locked(p)]
    brief = BRIEFS / f"{name}.md"
    brief.write_text(open_notices.brief_text(bid, detail, rel), encoding="utf-8")
    proc = _pipeline("start", "--brief", str(brief), "--mode", "direct", "--run-name", name, "--selected-by", "dashboard")
    if proc.returncode != 0 or not (RUNS / name).is_dir():
        raise RequestError("착수하지 못했습니다: " + (proc.stderr or proc.stdout)[-400:])
    got = f"본문 {'받음' if detail['body'] else '못 받음'} · 첨부 {len(detail['files'])}개"
    if detail["locked"]:
        got += f" · {', '.join(Path(p).name for p in detail['locked'])}은 잠긴 문서라 앞부분만 읽힙니다. 나머지는 AI가 원문 「바로보기」에서 옮깁니다"
    return {"ok": True, "run": name, "url": url, "brief": rel(brief),
            "next": f"착수했습니다({got}). 에이전트에게 “{name} run go”라고 하면 이어 갑니다."}


def rewind_run(run_id, gate) -> dict:
    run = _validated_run_dir(run_id)
    if (_GO_JOBS.get(run.name) or {}).get("state") == "running":
        raise RequestError("다음 단계가 진행 중입니다 - 끝난 뒤에 되돌아가세요")
    try:
        r = rewind.rewind(run, str(gate or ""))
    except rewind.RewindError as exc:
        raise RequestError(str(exc)) from exc
    label = pipeline_state.CHECKPOINT_LABEL.get(r["gate"], r["gate"])
    return {"ok": True, **r, "next": f"「{label}」로 되돌아갔습니다. 고친 뒤 확인을 누르면 그 뒤 단계를 다시 거칩니다."}


def _our_kind(kind) -> str:
    return "content" if str(kind or "") == "content" else "own"


def our_upload(run_id, name, data, kind=None) -> dict:
    run = _validated_run_dir(run_id)
    try:
        out = our_info.save_upload(run, name, data, _our_kind(kind))
    except our_info.OurInfoError as exc:
        raise RequestError(str(exc)) from exc
    v = our_info.view(run)
    return {"ok": True, "name": out.name, "files": v["files"], "content_files": v["content_files"]}


def our_drop(run_id, name, kind=None) -> dict:
    run = _validated_run_dir(run_id)
    ok = our_info.drop_file(run, name, _our_kind(kind))
    v = our_info.view(run)
    return {"ok": ok, "files": v["files"], "content_files": v["content_files"]}


def our_save(run_id, memo, answers, elig=None) -> dict:
    run = _validated_run_dir(run_id)
    if memo is not None:
        our_info.save_memo(run, memo)
    saved = None
    if answers is not None:
        try:
            saved = our_info.save_answers(run, answers if isinstance(answers, dict) else {}, elig if isinstance(elig, dict) else None)
        except our_info.OurInfoError as exc:
            raise RequestError(str(exc)) from exc
    return {"ok": True, "answered": len(saved or {}) if saved is not None else None}


def practice_go(run_id) -> dict:
    run = _validated_run_dir(run_id)
    try:
        eligibility.save_pick(run)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    out = {"ok": True, "next": "연습으로 계속합니다 — 낼 수 없다는 안내는 끝까지 화면에 남습니다"}
    if not os.environ.get("AUTOPROPOSAL_NO_AUTO_GO"):
        try:
            start_go(run.name)
            out["go"] = "running"
        except RequestError as exc:
            out["go_why"] = str(exc)
    return out


def list_runs() -> list:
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
    deck = _deck_slides(run) if (run / "storyline.json").is_file() else []
    if deck:
        return {"scenario": (doc.get("meta") or {}).get("scenario"), "editable": False, "from_deck": True,
                "slides": [{"src": s["n"], "section": s["role"], "title": s["title"], "message": s["key"],
                            "template_id": s["template_id"], "example": False, "bullets": s["body"]} for s in deck]}
    return {"scenario": (doc.get("meta") or {}).get("scenario"),
            "editable": not (run / "storyline.json").is_file(),
            "uncovered": our_info.uncovered_criteria(run),
            "kinds": talk.view(run), "edited": bool((doc.get("meta") or {}).get("edited_on_web")),
            "slides": [{"src": s.get("n"), "section": s.get("section") or "", "title": s.get("title") or "",
                        "message": s.get("message") or "", "template_id": s.get("template_id") or "",
                        "example": bool(s.get("example")), "overlaps": s.get("overlaps") or "", "bullets": len(s.get("bullets") or [])} for s in slides]}


def save_skeleton(run_id, rows) -> dict:
    run = _validated_run_dir(run_id)
    p = run / "skeleton.json"
    if not p.is_file():
        raise RequestError("아직 골격(skeleton.json)이 없습니다")
    if (run / "storyline.json").is_file():
        raise RequestError("이미 내용(storyline)이 만들어졌습니다 - 「슬라이드 구성」 대신 내용을 고쳐야 합니다")
    if not isinstance(rows, list) or not rows:
        raise RequestError("슬라이드가 하나도 없습니다")
    doc = json.loads(p.read_text(encoding="utf-8"))
    by_src = {s.get("n"): s for s in doc.get("slides") or [] if isinstance(s, dict)}
    out = []
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            raise RequestError("슬라이드 형식이 잘못됐습니다")
        title = str(r.get("title") or "").strip()
        if not title:
            raise RequestError(f"{i}번째 슬라이드에 제목이 없습니다")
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


def set_structure_kind(run_id, kind) -> dict:
    run = _validated_run_dir(run_id)
    p = run / "skeleton.json"
    if not p.is_file():
        raise RequestError("아직 「슬라이드 구성」이 없습니다")
    if (run / "storyline.json").is_file():
        raise RequestError("이미 내용이 만들어졌습니다 - 04로 되돌아간 뒤에 바꿀 수 있습니다")
    try:
        talk.save_pick(run, str(kind or ""))
        doc = talk.build(run)
    except ValueError as exc:
        raise RequestError(str(exc)) from exc
    old = json.loads(p.read_text(encoding="utf-8"))
    doc["meta"]["project"] = (old.get("meta") or {}).get("project") or doc["meta"]["project"]
    (run / "skeleton.web_bak.json").write_text(json.dumps(old, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    proc = _pipeline("render", "--run", run.name, "--storyline", str(p), "--skeleton")
    return {"ok": True, "slides": len(doc["slides"]),
            "next": f"「{talk.KINDS[talk.kind(run)]}」 {len(doc['slides'])}장으로 바꿨습니다." + ("" if proc.returncode == 0 else " 미리보기는 다음 go에서 다시 그립니다.")}


BRIEFS = ROOT / "proposal_system" / "workspace" / "briefs"


def start_brief_run(name, text, mode="direct", files=None) -> dict:
    name = str(name or "").strip()
    text = str(text or "")
    if not name or not SAFE_RUN.fullmatch(name) or ".." in name or name.startswith(("_", ".")):
        raise RequestError("run 이름은 글자·숫자·점·밑줄·하이픈으로(맨 앞에 _ · . 금지)")
    files = [f for f in (files or []) if isinstance(f, dict) and f.get("name") and f.get("data")]
    if len(text.strip()) < 20 and not files:
        raise RequestError("브리프가 너무 짧습니다 - 무엇을 만들지 몇 줄이라도 적거나, 시작 자료(PDF·HWP·PPT 등)를 올려 주세요")
    if mode not in pipeline_state.MODES:
        raise RequestError(f"모드는 {', '.join(pipeline_state.MODES)} 중 하나")
    if (RUNS / name).exists():
        raise RequestError(f"이미 있는 run 이름입니다: {name}")
    BRIEFS.mkdir(parents=True, exist_ok=True)
    brief = BRIEFS / f"{name}.md"
    if files:
        text = _brief_with_files(name, text, files)
    brief.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    proc = _pipeline("start", "--brief", str(brief), "--mode", mode, "--run-name", name, "--selected-by", "dashboard")
    if proc.returncode != 0 or not (RUNS / name).is_dir():
        raise RequestError("시작하지 못했습니다: " + (proc.stderr or proc.stdout)[-400:])
    from urllib.parse import quote
    return {"ok": True, "run": name, "url": f"/run/{quote(name)}",
            "next": f"시작했습니다. 이제 에이전트에게 “{name} run go”라고 하면 이어 갑니다."}


def _brief_with_files(name: str, text: str, files: list) -> str:
    import base64
    d = BRIEFS / f"{name}_files"
    d.mkdir(parents=True, exist_ok=True)
    lines, bodies = [], []
    for f in files[:10]:
        try:
            fname = our_info._safe_name(str(f["name"]))
        except our_info.OurInfoError as exc:
            raise RequestError(f"{f['name']}: {exc}") from exc
        raw = base64.b64decode(str(f["data"]).split(",", 1)[-1], validate=False)
        if not raw or len(raw) > our_info.MAX_UPLOAD:
            raise RequestError(f"{fname}: 비었거나 너무 큽니다(최대 {our_info.MAX_UPLOAD // 1024 // 1024}MB)")
        out = d / fname
        out.write_bytes(raw)
        lines.append(f"- {out.resolve().relative_to(ROOT).as_posix()}")
        got, note = our_info.extract_text(out)
        got = (got or "").encode("utf-8", "ignore").decode("utf-8").strip()
        head = f"### {fname}" + (f"\n({note})" if note else "")
        bodies.append(f"{head}\n\n{got[:15000]}" + ("\n(…길어서 여기까지 — 원본은 위 경로)" if len(got) > 15000 else "") if got else head)
    title = text.strip() or f"# {name}\n\n(시작 자료로 시작 — 무엇을 만들지는 자료와 이어지는 질문에서 정한다)"
    return (title.rstrip() + "\n\n## 시작 자료(올린 파일)\n" + "\n".join(lines)
            + "\n\n## 시작 자료에서 뽑은 글자\n\n" + "\n\n".join(bodies) + "\n")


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
    safe_bid = _validated_bid_no(bid_no)
    run_dir = (RUNS / f"gen_{safe_bid}").resolve()
    if run_dir.parent != RUNS.resolve():
        raise RequestError("안전하지 않은 run 경로입니다")
    if not run_dir.is_dir():
        raise FileNotFoundError(f"출력 폴더를 찾지 못했습니다: gen_{safe_bid}")

    if sys.platform == "win32":
        try:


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

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/bids":
            bids, meta = current_bids()
            meta["engine"] = engine_status()
            self._json(200, {"bids": bids, "feedback": load_feedback(), "meta": meta,
                             "brief_runs": brief_runs()})
        elif path == "/help/terms":
            self._send(200, glossary_html().encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/image-setup":
            self._json(200, image_setup_view())
        elif path == "/api/feedback":
            self._json(200, load_feedback())
        elif path.startswith("/run/"):
            self._send(200, RUN_PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/go-status":
            from urllib.parse import parse_qs
            q = parse_qs(urlparse(self.path).query)
            try:
                self._json(200, go_status((q.get("id") or [""])[0]))
            except RequestError as e:
                self._json(400, {"error": str(e)})
            except FileNotFoundError as e:
                self._json(404, {"error": str(e)})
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

    def do_POST(self):
        if self.path not in (
            "/api/feedback", "/api/search", "/api/analyze", "/api/card",
            "/api/open-folder", "/api/ack", "/api/imagedeck-review",
            "/api/deck-form", "/api/ref-board-pick", "/api/style-pick", "/api/start-brief",
            "/api/start-bid", "/api/skeleton", "/api/structure-kind", "/api/practice-go", "/api/go", "/api/slide-verdict", "/api/slide-form",
            "/api/ref-add", "/api/ref-drop", "/api/look", "/api/theme-mode", "/api/theme-check", "/api/key-message", "/api/ref-check", "/api/editable-pick", "/api/editable-review", "/api/ship-pptx", "/api/run-mode", "/api/auto-retry", "/api/auto-change", "/api/trial", "/api/structure-pick", "/api/structure-roles", "/api/theme-plan", "/api/font-recheck", "/api/font-pick", "/api/font-set", "/api/volume-mode", "/api/volume-picks", "/api/restore-draft", "/api/review-choice", "/api/review-picks", "/api/review-again", "/api/review-paste-prompt", "/api/review-paste", "/api/review-setup", "/api/review-test", "/api/ref-upload", "/api/ref-pages", "/api/free-revert",
            "/api/ref-page-big", "/api/ref-table-confirm", "/api/ref-file-drop", "/api/review-waive", "/api/review-fill", "/api/ref-table-drop", "/api/ref-table-legacy-drop", "/api/ref-table-crop", "/api/ref-table-page", "/api/ref-upload-path", "/api/start-notice", "/api/our-upload", "/api/our-drop", "/api/quickdeck-save", "/api/ref-kinds", "/api/statement-picks", "/api/our-save", "/api/run-hide", "/api/rewind", "/api/image-setup",
        ):
            self._json(404, {"error": "not found"})
            return
        try:
            n = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except (ValueError, json.JSONDecodeError):
            self._json(400, {"error": "bad json"})
            return
        if self.path == "/api/image-setup":
            import image_setup
            try:
                image_setup.save(str(payload.get("route") or ""))
            except ValueError as e:
                self._json(400, {"error": str(e)})
                return
            self._json(200, image_setup_view())
            return
        if self.path == "/api/ack":
            try:
                check_turn(self.path, payload.get("run_id"))
                self._json(200, write_checkpoint_ack(
                    payload.get("run_id"), payload.get("gate"), payload.get("decision"), auto_go=True,
                ))
            except TurnLocked as e:
                self._json(409, {"error": str(e), "locked": True})
            except RequestError as e:
                self._json(400, {"error": str(e)})
            except FileNotFoundError as e:
                self._json(404, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": f"ack 기록 실패: {type(e).__name__}: {e}"})
            return
        run_actions = {
            "/api/deck-form": lambda: set_deck_form(payload.get("run_id"), payload.get("draw"), payload.get("motion"),
                                                    payload.get("allow")),
            "/api/slide-form": lambda: set_slide_form(payload.get("run_id"), payload.get("picks")),
            "/api/ref-add": lambda: add_reference(payload.get("run_id"), payload.get("path"), payload.get("use"),
                                                  payload.get("pages"), payload.get("to"), payload.get("note"),
                                                  payload.get("crops")),
            "/api/ref-drop": lambda: drop_reference(payload.get("run_id"), payload.get("use"), payload.get("key")),
            "/api/ref-upload": lambda: upload_reference(payload.get("run_id"), payload.get("name"), payload.get("data"), payload.get("kind")),
            "/api/ref-kinds": lambda: set_ref_kinds(payload.get("run_id"), payload.get("name"), payload.get("kinds")),
            "/api/statement-picks": lambda: set_statement_picks(payload.get("run_id"), payload.get("statements")),
            "/api/ref-table-confirm": lambda: ref_table_confirm(payload.get("run_id"), payload.get("picks")),
            "/api/ref-file-drop": lambda: ref_table_drop_file(payload.get("run_id"), payload.get("name")),
            "/api/review-waive": lambda: review_waive(payload.get("run_id")),
            "/api/ref-table-drop": lambda: ref_table_drop(payload.get("run_id"), payload.get("name"), payload.get("page"), payload.get("use")),
            "/api/ref-table-legacy-drop": lambda: ref_table_drop_legacy(payload.get("run_id"), payload.get("use"), payload.get("key")),
            "/api/ref-table-crop": lambda: ref_table_crop(payload.get("run_id"), payload.get("name"), payload.get("page"), payload.get("use"), payload.get("crops")),
            "/api/ref-table-page": lambda: ref_table_page(payload.get("run_id"), payload.get("name"), payload.get("page")),
            "/api/ref-upload-path": lambda: ref_upload_path(payload.get("run_id"), payload.get("path"), payload.get("kind")),
            "/api/review-fill": lambda: review_fill(payload.get("run_id"), payload.get("slide_id"), payload.get("tag"), payload.get("fact")),
            "/api/free-revert": lambda: revert_free_edit(payload.get("run_id"), payload.get("n")),
            "/api/ref-pages": lambda: reference_pages(payload.get("run_id"), payload.get("path")),
            "/api/ref-page-big": lambda: reference_page_big(payload.get("run_id"), payload.get("path"), payload.get("page")),
            "/api/look": lambda: set_look(payload.get("run_id"), payload.get("choice")),
            "/api/theme-mode": lambda: set_theme_mode(payload.get("run_id"), payload.get("mode")),
            "/api/theme-check": lambda: set_theme_check(payload.get("run_id"), payload.get("on")),
            "/api/structure-pick": lambda: set_structure_pick(payload.get("run_id"), payload.get("subtitle")),
            "/api/structure-roles": lambda: set_structure_roles(payload.get("run_id"), payload.get("roles")),
            "/api/key-message": lambda: set_key_message(payload.get("run_id"), payload.get("form")),
            "/api/ref-check": lambda: set_ref_check(payload.get("run_id"), payload.get("round"), payload.get("picks")),
            "/api/editable-pick": lambda: set_editable_pick(payload.get("run_id"), payload.get("picks")),
            "/api/editable-review": lambda: set_editable_review(payload.get("run_id"), payload.get("picks")),
            "/api/run-mode": lambda: set_run_mode(payload.get("run_id"), payload.get("mode")),
            "/api/auto-retry": lambda: auto_retry(payload.get("run_id")),
            "/api/auto-change": lambda: auto_change(payload.get("run_id"), payload.get("key")),
            "/api/trial": lambda: set_trial(payload.get("run_id"), payload.get("n"), payload.get("decision")),
            "/api/ship-pptx": lambda: start_ship(payload.get("run_id")),
            "/api/theme-plan": lambda: set_theme_plan(payload.get("run_id"), payload.get("themes")),
            "/api/font-recheck": lambda: font_recheck(payload.get("run_id")),
            "/api/font-pick": lambda: font_pick_fallback(payload.get("run_id")),
            "/api/font-set": lambda: font_set(payload.get("run_id"), payload.get("family")),
            "/api/restore-draft": lambda: restore_draft(payload.get("run_id")),
            "/api/volume-mode": lambda: set_volume_mode(payload.get("run_id"), payload.get("mode")),
            "/api/volume-picks": lambda: set_volume_picks(payload.get("run_id"), payload.get("picks"), payload.get("statements")),
            "/api/review-choice": lambda: set_review_choice(payload.get("run_id"), payload.get("by")),
            "/api/review-picks": lambda: set_review_picks(payload.get("run_id"), payload.get("picks")),
            "/api/review-again": lambda: review_again(payload.get("run_id")),
            "/api/review-paste-prompt": lambda: review_paste_prompt(payload.get("run_id")),
            "/api/review-paste": lambda: review_paste_answer(payload.get("run_id"), payload.get("text"), payload.get("source")),
            "/api/review-setup": lambda: review_setup_save(payload.get("cli")),
            "/api/review-test": lambda: review_setup_test(),
            "/api/ref-board-pick": lambda: pick_ref_board(payload.get("run_id"), payload.get("spec")),
            "/api/style-pick": lambda: pick_style(payload.get("run_id"), payload.get("pick")),
            "/api/start-brief": lambda: start_brief_run(payload.get("name"), payload.get("text"),
                                                        payload.get("mode") or "direct", payload.get("files")),
            "/api/start-bid": lambda: start_bid_run(payload.get("bid_no")),
            "/api/start-notice": lambda: start_notice_run(payload.get("bid_no")),
            "/api/quickdeck-save": lambda: save_quickdeck(payload.get("run_id")),
            "/api/our-upload": lambda: our_upload(payload.get("run_id"), payload.get("name"), payload.get("data"), payload.get("kind")),
            "/api/our-drop": lambda: our_drop(payload.get("run_id"), payload.get("name"), payload.get("kind")),
            "/api/rewind": lambda: rewind_run(payload.get("run_id"), payload.get("gate")),
            "/api/run-hide": lambda: hide_run(payload.get("run_id"), bool(payload.get("hide", True))),
            "/api/our-save": lambda: our_save(payload.get("run_id"), payload.get("memo"), payload.get("answers"), payload.get("eligibility")),
            "/api/practice-go": lambda: practice_go(payload.get("run_id")),
            "/api/structure-kind": lambda: set_structure_kind(payload.get("run_id"), payload.get("kind")),
            "/api/skeleton": lambda: save_skeleton(payload.get("run_id"), payload.get("slides")),
            "/api/go": lambda: start_go(payload.get("run_id")),
            "/api/slide-verdict": lambda: set_slide_verdict(payload.get("run_id"), payload.get("key"),
                                                            payload.get("verdict"), payload.get("note")),
        }
        if self.path in run_actions:
            try:
                check_turn(self.path, payload.get("run_id"), bool(payload.get("unlock")), bool(payload.get("more")))
                res = run_actions[self.path]()
                if self.path in AFTER_SAVE and isinstance(res, dict) and res.get("ok") and not payload.get("more"):
                    res = _after_save(payload.get("run_id"), res)
                self._json(200, res)
            except TurnLocked as e:
                self._json(409, {"error": str(e), "locked": True})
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
            except Exception as e:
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

    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8754)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    threading.Thread(target=_check_update, daemon=True).start()
    n = len(load_bids())
    print(f"[dashboard] {n} bids · http://{args.host}:{args.port}  (feedback → {FEEDBACK})")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[dashboard] stopped")


if __name__ == "__main__":
    main()
