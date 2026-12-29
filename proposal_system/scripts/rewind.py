# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path
from typing import Any

DIRNAME = ".rewind"
LOG = "log.json"
SKIP = {DIRNAME, "checkpoint_ack", "journey", ".go.lock", ".producing"}

GATE_ORDER = ["our_files", "our_answers", "skeleton_review", "decision", "refs_in", "wireframe_review", "theme_confirm",
              "imagedeck_prompt_ack", "imagedeck_ack", "design"]


class RewindError(ValueError):
    pass


def root(run: Path) -> Path:
    run = Path(run)
    return run.parent / DIRNAME / run.name


def _gate_folder() -> dict[str, str]:
    import journey_folders
    import pipeline_state
    return {g: f for g, f in journey_folders.CHECKPOINT_FOLDER.items() if g in pipeline_state.HUMAN_CHECKPOINTS}


def _copy_run(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for p in src.iterdir():
        if p.name in SKIP or p.name.startswith("_보관_"):
            continue
        if p.is_dir():
            shutil.copytree(p, dst / p.name, copy_function=shutil.copy2)
        else:
            shutil.copy2(p, dst / p.name)


def snapshot(run: Path, gate: str) -> Path | None:
    run = Path(run)
    folder = _gate_folder().get(gate)
    if not folder:
        return None
    base = root(run)
    tmp = base / f".tmp_{gate}"
    if tmp.exists():
        shutil.rmtree(tmp)
    _copy_run(run, tmp / "run")
    (tmp / "meta.json").write_text(json.dumps(
        {"gate": gate, "folder": folder, "at": dt.datetime.now().isoformat(timespec="seconds")},
        ensure_ascii=False, indent=1), encoding="utf-8")
    final = base / gate
    if final.exists():
        shutil.rmtree(final)
    tmp.replace(final)
    return final


def points(run: Path) -> dict[str, dict[str, Any]]:
    base = root(run)
    out: dict[str, dict[str, Any]] = {}
    if not base.is_dir():
        return out
    for d in base.iterdir():
        meta = d / "meta.json"
        if not d.is_dir() or not meta.is_file() or not (d / "run").is_dir():
            continue
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if m.get("gate") and m.get("folder"):
            out[str(m["gate"])] = {"folder": str(m["folder"]), "at": m.get("at")}
    return out


def rewind(run: Path, gate: str) -> dict[str, Any]:
    run = Path(run)
    pt = points(run).get(str(gate))
    if not pt:
        raise RewindError("이 자리의 되돌림 지점이 없습니다 — 이 기능이 생기기 전에 지나간 단계는 채팅으로 말해 주세요")
    folder = pt["folder"]
    pt = {**pt, "gate": str(gate)}
    src = root(run) / pt["gate"] / "run"
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    keep = root(run) / f"_보관_{stamp}"
    keep.mkdir(parents=True)
    for p in list(run.iterdir()):
        if p.name != DIRNAME:
            shutil.move(str(p), str(keep / p.name))
    _copy_run(src, run)


    up_old = keep / "_uploads"
    if up_old.is_dir():
        (run / "_uploads").mkdir(exist_ok=True)
        for f in up_old.iterdir():
            if f.is_file() and not (run / "_uploads" / f.name).exists():
                shutil.copy2(f, run / "_uploads" / f.name)

    before = GATE_ORDER[:GATE_ORDER.index(gate)] if gate in GATE_ORDER else []
    old_acks = keep / "checkpoint_ack"
    if old_acks.is_dir():
        for a in old_acks.glob("*.json"):
            if a.stem in before:
                (run / "checkpoint_ack").mkdir(exist_ok=True)
                shutil.copy2(a, run / "checkpoint_ack" / a.name)
    log = root(run) / LOG
    try:
        rows = json.loads(log.read_text(encoding="utf-8")) if log.is_file() else []
    except (OSError, ValueError):
        rows = []
    rows.append({"at": dt.datetime.now().isoformat(timespec="seconds"), "folder": folder,
                 "gate": pt["gate"], "kept": keep.name})
    log.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"folder": folder, "gate": pt["gate"], "kept": str(keep)}


def history(run: Path) -> list[dict[str, Any]]:
    log = root(run) / LOG
    try:
        return json.loads(log.read_text(encoding="utf-8")) if log.is_file() else []
    except (OSError, ValueError):
        return []
