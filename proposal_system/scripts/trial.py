# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

FILE = "trial.json"


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load(run: Path) -> dict:
    d = _json(Path(run) / FILE)
    return d if isinstance(d, dict) and d.get("n") else {}


def _save(run: Path, doc: dict) -> None:
    doc = {"_note": "사람 전속 기록 — 07 「한 장 먼저 그려 보기」. 에이전트가 대신 고르지 않는다.", **doc, "at": dt.datetime.now().isoformat(timespec="seconds")}
    (Path(run) / FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def candidates(run: Path) -> list[dict]:
    import slide_form
    v = slide_form.view(run) or {"rows": []}
    return [{"n": r["n"], "title": r["title"]} for r in v["rows"] if ((r["chosen"] or r["effective"] or r["recommended"]) or {}).get("draw") == "image"]


def pick(run: Path, n: "str | None") -> None:
    if not n:
        (Path(run) / FILE).unlink(missing_ok=True)
        return
    if str(n) not in {c["n"] for c in candidates(run)}:
        raise ValueError(f"{n}장은 이미지로 그리는 슬라이드가 아닙니다")
    _save(run, {"n": str(n), "decision": None})


def accept(run: Path) -> None:
    d = load(run)
    if not d:
        raise ValueError("먼저 그려 본 슬라이드가 없습니다")
    _save(run, {"n": d["n"], "decision": "ok"})


def _entry(run: Path) -> "dict | None":
    d = load(run)
    if not d or d.get("decision"):
        return None
    man = _json(Path(run) / "imagedeck_manifest.json") or {}
    return next((s for s in man.get("slides") or [] if isinstance(s, dict) and str(s.get("n")) == str(d["n"])
                 and s.get("render") not in ("html", "html_form") and s.get("out_name")), None)


def active(run: Path) -> bool:
    return _entry(run) is not None


def image(run: Path) -> "Path | None":
    d = load(run)
    man = _json(Path(run) / "imagedeck_manifest.json") or {}
    for s in man.get("slides") or []:
        if d and isinstance(s, dict) and str(s.get("n")) == str(d["n"]) and s.get("out_name"):
            p = Path(run) / "imagedeck" / "slides" / s["out_name"]
            return p if p.is_file() else None
    return None


def step(run: Path, rid: str, handoff: str, py: str) -> "dict | None":
    run, e = Path(run), _entry(run)
    if e is None:
        return None
    import pipeline_state
    n, base = str(e["n"]), {"folder": "08", "handoff": handoff}
    missing, stale = pipeline_state.drawn_state(run, only="underlay")
    if n in missing:
        return {**base, "kind": "llm", "for_stage": "imagedeck_bundle", "substep": "trial_make",
                "why": f"「에이전트 차례」 한 장 먼저 그려 보기 — 사람이 {n}장을 먼저 보기로 했다. 그 장의 「배치 가안」만 drawn_prompts의 프롬프트로 짠다(나머지는 사람이 보고 난 뒤).",
                "command": f"{run / 'drawn_prompts'} 의 {n}장 프롬프트대로 {run / 'drawn'}/NN.html 작성 → {py} go --run {rid}"}
    if n in stale:
        return {**base, "kind": "command", "stage": "imagedeck_drawn", "why": f"먼저 그려 볼 {n}장의 「배치 가안」을 찍는다.", "command": f"{py} imagedeck --run {rid} --drawn"}
    if image(run) is None:
        import imagedeck
        bad = imagedeck.produce_failures(run).get(n)
        return {**base, "kind": "llm", "for_stage": "imagedeck_produce", "substep": "trial_make",
                "why": f"「에이전트 차례」 한 장 먼저 그려 보기 — {n}장 이미지 **한 장만** 그린다(다른 장은 그리지 않는다)." + (f" 지난번에 그리지 못했다: {bad}." if bad else ""),
                "command": f"{py} imagedeck --run {rid} --produce --only {n} → {py} go --run {rid}"}
    return {**base, "kind": "llm", "for_stage": "imagedeck_bundle", "awaiting_human": "trial",
            "why": f"「사람 차례」 먼저 그려 본 {n}장을 보고 정한다 — 이대로 나머지 그리기 / 테마로 돌아가기. 에이전트는 대신 고르지 않는다.",
            "command": f"run 화면 /run/{rid} 의 「한 장 먼저 보기」에서 정하기 (실행 명령 아님)"}


def view(run: Path) -> dict:
    d, c = load(run), candidates(run)
    return {"candidates": c, "n": d.get("n"), "decision": d.get("decision"), "count": len(c), "image": str(image(run)) if image(run) else None,
            "title": next((x["title"] for x in c if x["n"] == d.get("n")), "")}
