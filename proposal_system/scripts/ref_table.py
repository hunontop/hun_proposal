from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import look

FILE = "ref_table.json"
COLUMNS = [("layout", "06"), ("look", "07"), ("style", "08"), ("box", "08"), ("drawn", "08")]
STAGE_USES = {"06": ["layout"], "07": ["look"], "08": ["style", "box", "drawn"], "11": ["style", "box", "drawn"]}
STAGE_NAME = {"06": "06 뼈대", "07": "07 테마", "08": "08 그림 지시문", "11": "11 정독"}
ASK = "레퍼런스 추천해줘"


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def load(run: Path) -> dict:
    try:
        doc = json.loads((Path(run) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    doc.setdefault("added", {})
    doc.setdefault("confirmed", {})
    return doc


def _save(run: Path, doc: dict) -> None:
    (Path(run) / FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _key(name: str, page: int, use: str) -> str:
    return f"{name}|{page}|{use}"


def suggestions(run: Path) -> list[dict]:
    p = Path(run) / look.SUGGEST_FILE
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = doc.get("files") if isinstance(doc, dict) and isinstance(doc.get("files"), list) else [doc]
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        sg = _norm_one(it)
        if sg:
            out.append(sg)
    return out


def _norm_one(it: dict) -> "dict | None":
    src = str(it.get("source") or "").strip().strip('"')
    if not src:
        return None
    pages: dict[str, list[str]] = {}
    crops: dict[str, list[dict]] = {}
    for k, v in (it.get("pages") or {}).items():
        if not str(k).isdigit():
            continue
        if isinstance(v, dict):
            cs = []
            for c in (v.get("crops") or []):
                nc = look._norm_crops([c]) if isinstance(c, dict) else []
                if nc:
                    cs.append({**nc[0], "use": c.get("use") if c.get("use") in look.USES else "style"})
            if cs:
                crops[str(int(k))] = cs
            v = list(v.get("uses") or []) + [c["use"] for c in cs]
        if isinstance(v, list):
            us = list(dict.fromkeys(u for u in v if u in look.USES))
            if us:
                pages[str(int(k))] = us
    uses = [u for u in it.get("uses") or [] if u in look.USES]
    if not pages and not uses:
        return None
    return {"source": src, "name": Path(src).name, "pages": pages, "uses": uses, "crops": crops,
            "note": str(it.get("note") or ""), "exists": Path(src).is_file()}


def _uploads(run: Path) -> list[Path]:
    d = Path(run) / look.UPLOAD_DIR
    if not d.is_dir():
        return []
    dec = look.declined_uploads(run)
    return [f for f in sorted(d.iterdir())
            if f.is_file() and f.suffix.lower() in look._IMG + (".pdf",) and f.name not in dec]


def unsuggested(run: Path) -> list[Path]:
    have = {s["name"] for s in suggestions(run)}
    return [f for f in _uploads(run) if f.name not in have]


def rows(run: Path) -> list[dict]:
    run = Path(run)
    doc = load(run)
    sgs = {s["name"]: s for s in suggestions(run)}
    files = {f.name: f for f in _uploads(run)}
    for n, s in sgs.items():
        if n not in files and s["exists"]:
            files[n] = Path(s["source"])
    out = []
    for name, f in files.items():
        sg = sgs.get(name)
        is_pdf = f.suffix.lower() == ".pdf"
        added_pages = {int(k.split("|")[1]) for k in doc["added"] if k.split("|")[0] == name}
        if is_pdf:
            pages = sorted({int(p) for p in (sg or {}).get("pages", {})} | (added_pages - {0}))
        else:
            pages = [0]
        thumbs = []
        if is_pdf and pages:
            try:
                thumbs = look.page_thumbs(run, str(f)).get("thumbs") or []
            except Exception:
                thumbs = []
        if not pages:
            out.append({"source": str(f), "name": name, "page": None, "thumb": None, "cells": {},
                        "crops": {}, "pending": True})
            continue
        for pg in pages:
            recs = (sg or {}).get("pages", {}).get(str(pg)) if is_pdf else (sg or {}).get("uses")
            cells = {}
            for use, _st in COLUMNS:
                if _key(name, pg, use) in doc["added"]:
                    cells[use] = "added"
                elif recs and use in recs:
                    cells[use] = "rec"
            crops: dict[str, list] = {}
            for c in (sg or {}).get("crops", {}).get(str(pg), []):
                crops.setdefault(c["use"], []).append(c)
            thumb = None
            if is_pdf and 0 < pg <= len(thumbs):
                thumb = thumbs[pg - 1]
            elif not is_pdf and f.parent == run / look.UPLOAD_DIR:
                thumb = f"{look.UPLOAD_DIR}/{name}"
            out.append({"source": str(f), "name": name, "page": pg, "thumb": thumb, "cells": cells,
                        "crops": crops, "pending": sg is None})
    return out


def column_state(run: Path, stage: "str | None") -> dict[str, str]:
    doc = load(run)
    open_uses = STAGE_USES.get(stage or "", [])
    out = {}
    for use, st in COLUMNS:
        if use in open_uses:
            out[use] = "open"
        elif use in doc["confirmed"] or (stage and stage.isdigit() and int(stage) > int(st)):
            out[use] = "done"
        else:
            out[use] = "later"
    return out


def view(run: Path, stage: "str | None") -> dict:
    cs = column_state(run, stage)
    return {"columns": [{"use": u, "label": look.USE_SHORT[u], "stage": st, "stage_name": STAGE_NAME.get(st, st),
                         "state": cs[u]} for u, st in COLUMNS],
            "rows": rows(run), "unsuggested": [f.name for f in unsuggested(run)],
            "confirmed": load(run)["confirmed"], "ask": ASK, "stage": stage}


def waiting(run: Path, uses: list[str]) -> "str | None":
    if unsuggested(run):
        return "suggest"
    doc = load(run)
    for r in rows(run):
        for u in uses:
            if u not in doc["confirmed"] and r["cells"].get(u) == "rec":
                return "confirm"
    return None


def confirm(run: Path, uses: list[str], picks: list[dict]) -> dict:
    run = Path(run)
    doc = load(run)
    by = {(r["name"], r["page"]): r for r in rows(run)}
    done, errs = [], []
    for p in picks or []:
        use = p.get("use")
        if use not in uses:
            continue
        r = by.get((str(p.get("name")), p.get("page")))
        if not r or r["page"] is None:
            continue
        k = _key(r["name"], r["page"], use)
        if k in doc["added"]:
            continue
        try:
            look.add_ref(run, r["source"], use, pages=str(r["page"]) if r["page"] else "",
                         crops=r["crops"].get(use) or None)
        except look.LookError as exc:
            errs.append(f"{r['name']} {r['page']}쪽: {exc}")
            continue
        doc["added"][k] = _now()
        done.append(k)
    for u in uses:
        doc["confirmed"][u] = _now()
    _save(run, doc)
    return {"added": done, "errors": errs, "confirmed": uses}


def reopen(run: Path, uses: list[str]) -> None:
    doc = load(run)
    for u in uses:
        doc["confirmed"].pop(u, None)
    _save(run, doc)
