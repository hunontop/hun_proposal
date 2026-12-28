from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import look

FILE = "ref_table.json"
COLUMNS = [("layout", "06"), ("look", "07"), ("box", "07"), ("style", "08"), ("drawn", "08")]
REGION_USES = ("style", "box")

STAGE_USES = {"06": ["layout", "look", "box", "style", "drawn"], "07": ["look", "box"], "08": ["style", "drawn"], "11": ["style"]}

KINDS = {"structure": "구조용", "design": "디자인용"}
KIND_USES = {"structure": {"layout"}, "design": {"look", "box", "style", "drawn"}}
STAGE_NAME = {"06": "06 슬라이드배치", "07": "07 테마확정", "08": "08 이미지프롬프트확인", "11": "11 슬라이드정독"}
ASK = "레퍼런스 추천해줘"
TO_HINT = "특정 슬라이드에만 쓰려면 채팅에 말하세요 (예: “업무보고 8쪽 배치를 5장에만”)"


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def load(run: Path) -> dict:
    try:
        doc = json.loads((Path(run) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    if not isinstance(doc, dict):
        doc = {}
    for k, v in (("refs", []), ("confirmed", {}), ("crops", {}), ("extra_pages", {}), ("kinds", {}), ("seeded", [])):
        doc.setdefault(k, v)
    return doc


def _save(run: Path, doc: dict) -> None:
    (Path(run) / FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _k(name: str, page: Any, use: str) -> str:
    return f"{name}|{int(page or 0)}|{use}"


def kinds_of(doc: dict, name: str) -> list[str]:
    ks = [k for k in (doc.get("kinds") or {}).get(name) or [] if k in KINDS]
    return ks or list(KINDS)


def allowed_uses(doc: dict, name: str) -> set[str]:
    out: set[str] = set()
    for k in kinds_of(doc, name):
        out |= KIND_USES[k]
    return out


def set_kinds(run: Path, name: str, kinds: list[str]) -> list[str]:
    ks = [k for k in dict.fromkeys(kinds or []) if k in KINDS]
    if not ks:
        raise ValueError("구조용·디자인용 중 하나는 골라야 합니다")
    doc = load(run)
    name = Path(str(name)).name
    doc["kinds"][name] = ks
    doc["kinds_by_human"] = sorted({*(doc.get("kinds_by_human") or []), name})
    _save(run, doc)
    return ks


def auto_kinds(doc: dict, name: str) -> bool:
    return bool((doc.get("kinds") or {}).get(name)) and name in _seed_names(doc) and name not in (doc.get("kinds_by_human") or [])


def _seed_names(doc: dict) -> set[str]:
    return {str(x) for x in doc.get("seeded_names") or []} | {str(x) for x in doc.get("seeded") or []}


def seed_from_content(run: Path) -> list[str]:
    run = Path(run)
    try:
        import our_info
        files = our_info.list_content(run)
    except Exception:
        return []
    doc = load(run)
    added = []
    for f in files:
        if f.suffix.lower() not in look._IMG + (".pdf",) or f.name in doc["seeded"]:
            continue
        try:
            up = look.save_upload(run, f.name, f.read_bytes())
        except Exception:
            continue
        doc = load(run)
        doc["seeded"].append(f.name)
        doc["kinds"][up.name] = ["structure"]
        doc["seeded_names"] = sorted({*(doc.get("seeded_names") or []), up.name})
        _save(run, doc)
        added.append(up.name)
    return added


def record(run: Path, source: "str | Path", page: Any, use: str, crops: "list | None", handles: list[dict]) -> None:
    run = Path(run)
    doc = load(run)
    name = Path(str(source)).name
    doc["refs"].append({"name": name, "source": str(source), "page": int(page or 0), "use": use,
                        "crops": crops or None, "handles": handles, "at": _now()})
    _save(run, doc)


def _recorded(doc: dict) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for r in doc["refs"]:
        out.setdefault(_k(r["name"], r["page"], r["use"]), []).append(r)
    return out


def drop(run: Path, name: str, page: Any, use: str) -> int:
    run = Path(run)
    doc = load(run)
    k = _k(name, page, use)
    hit = [r for r in doc["refs"] if _k(r["name"], r["page"], r["use"]) == k]
    for r in hit:
        for h in r.get("handles") or []:
            try:
                look.drop_ref(run, h["use"], str(h["key"]))
            except Exception:
                pass
    doc = load(run)
    doc["refs"] = [r for r in doc["refs"] if _k(r["name"], r["page"], r["use"]) != k]
    _save(run, doc)
    return len(hit)


def drop_legacy(run: Path, use: str, key: str) -> None:
    look.drop_ref(Path(run), use, key)


def set_crops(run: Path, name: str, page: Any, use: str, crops: "list | str") -> None:
    doc = load(run)
    doc["crops"][_k(name, page, use)] = "whole" if crops == "whole" else look._norm_crops(crops)
    _save(run, doc)


def add_page(run: Path, name: str, page: int) -> None:
    doc = load(run)
    pages = set(doc["extra_pages"].get(name) or [])
    pages.add(int(page))
    doc["extra_pages"][name] = sorted(pages)
    _save(run, doc)


def suggestions(run: Path) -> list[dict]:
    p = Path(run) / look.SUGGEST_FILE
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = doc.get("files") if isinstance(doc, dict) and isinstance(doc.get("files"), list) else [doc]
    return [sg for it in items if isinstance(it, dict) and (sg := _norm_one(it))]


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
    have = {s["name"] for s in suggestions(run)} | {r["name"] for r in load(run)["refs"]}
    return [f for f in _uploads(run) if f.name not in have]


def _region(doc: dict, sg_crops: dict, rec: "list[dict] | None", name: str, page: int, use: str) -> "list | str | None":
    k = _k(name, page, use)
    if k in doc["crops"]:
        return doc["crops"][k]
    for r in rec or []:
        if r.get("crops"):
            return r["crops"]
    cs = [{x: c[x] for x in ("x", "y", "w", "h", "note") if x in c} for c in sg_crops.get(str(page), []) if c["use"] == use]
    return cs or None


def rows(run: Path) -> list[dict]:
    run = Path(run)
    doc = load(run)
    recs = _recorded(doc)
    sgs = {s["name"]: s for s in suggestions(run)}
    files: dict[str, Path] = {f.name: f for f in _uploads(run)}
    for n, s in sgs.items():
        if n not in files and s["exists"]:
            files[n] = Path(s["source"])
    for r in doc["refs"]:
        if r["name"] not in files and Path(r["source"]).is_file():
            files[r["name"]] = Path(r["source"])
    out = []
    for name, f in files.items():
        sg = sgs.get(name)
        is_pdf = f.suffix.lower() == ".pdf"
        if is_pdf:
            pages = sorted({int(p) for p in (sg or {}).get("pages", {})} | set(doc["extra_pages"].get(name) or [])
                           | {r["page"] for r in doc["refs"] if r["name"] == name and r["page"]})
        else:
            pages = [0]
        thumbs, npages = [], 0
        if is_pdf:
            try:
                th = look.page_thumbs(run, str(f))
                thumbs, npages = th.get("thumbs") or [], th.get("pages") or 0
            except Exception:
                pass
        if not pages:
            out.append({"source": str(f), "name": name, "page": None, "thumb": None, "cells": {}, "regions": {}, "kinds": kinds_of(doc, name),
                        "pending": sg is None, "pdf": is_pdf, "npages": npages, "thumbs": thumbs})
            continue
        ok_uses = allowed_uses(doc, name)
        for pg in pages:
            sugg = (sg or {}).get("pages", {}).get(str(pg)) if is_pdf else (sg or {}).get("uses")
            cells, regions, hidden = {}, {}, []
            for use, _st in COLUMNS:
                rec = recs.get(_k(name, pg, use))
                if rec:
                    cells[use] = "added"
                elif use not in ok_uses:
                    cells[use] = "na"
                    if sugg and use in sugg:
                        hidden.append(use)
                elif sugg and use in sugg:
                    cells[use] = "rec"
                if use in REGION_USES:
                    regions[use] = _region(doc, (sg or {}).get("crops", {}), rec, name, pg, use)
            if is_pdf:
                thumb = thumbs[pg - 1] if 0 < pg <= len(thumbs) else None
            else:
                try:
                    thumb = f.relative_to(run).as_posix()
                except ValueError:
                    thumb = None
            out.append({"source": str(f), "name": name, "page": pg, "thumb": thumb, "cells": cells, "regions": regions,
                        "kinds": kinds_of(doc, name), "hidden": hidden,
                        "pending": sg is None and not any(c == "added" for c in cells.values()),
                        "pdf": is_pdf, "npages": npages, "thumbs": thumbs if is_pdf else []})
    return out


def legacy(run: Path) -> list[dict]:
    run = Path(run)
    known = {(h["use"], str(h["key"])) for r in load(run)["refs"] for h in r.get("handles") or []}
    lst = look.list_refs(run)
    out = []
    for x in lst.get("pool") or []:
        if ("pool", x["file"]) not in known:
            out.append({"use": "layout", "drop_use": "pool", "key": x["file"], "label": x["file"], "img": x["path"]})
    for x in lst.get("look") or []:
        if ("look", x["file"]) not in known:
            out.append({"use": "look", "drop_use": "look", "key": x["file"], "label": x["file"], "img": x["path"]})
    for x in lst.get("body") or []:
        roles = x.get("roles") or []
        use = "layout" if "layout" in roles else "box" if "box" in roles else "style"
        if not any((u, str(x.get("id"))) in known for u in ("layout", "style", "box")):
            out.append({"use": use, "drop_use": use, "key": str(x.get("id")), "label": x.get("file") or "",
                        "img": f"imagedeck_refs/body/{x.get('file')}"})
    for x in lst.get("drawn") or []:
        if ("drawn", x.get("file")) not in known:
            out.append({"use": "drawn", "drop_use": "drawn", "key": x.get("file"), "label": x.get("file"),
                        "img": f"drawn/_refs/{x.get('file')}"})
    return out


def column_state(run: Path, stage: "str | None") -> dict[str, str]:
    doc = load(run)
    open_uses = STAGE_USES.get(stage or "", [])
    out = {}
    for use, st in COLUMNS:
        if use in open_uses:
            out[use] = "open"
        elif use in confirmed_now(run) or (stage and stage.isdigit() and int(stage) > int(st)):
            out[use] = "done"
        else:
            out[use] = "later"
    return out


def view(run: Path, stage: "str | None") -> dict:
    cs = column_state(run, stage)
    return {"columns": [{"use": u, "label": look.USE_SHORT[u], "stage": st, "stage_name": STAGE_NAME.get(st, st),
                         "state": cs[u], "region": u in REGION_USES} for u, st in COLUMNS],
            "rows": rows(run), "legacy": legacy(run), "unsuggested": [f.name for f in unsuggested(run)],
            "hidden": hidden_recs(run),
            "confirmed": confirmed_now(run), "ask": ASK, "to_hint": TO_HINT, "stage": stage,
            "kinds": KINDS, "kind_uses": {k: sorted(v) for k, v in KIND_USES.items()}}


def hidden_recs(run: Path) -> list[dict]:
    doc, out = load(run), {}
    for r in rows(run):
        for u in r.get("hidden") or []:
            e = out.setdefault(r["name"], {"name": r["name"], "uses": [], "n": 0, "auto": auto_kinds(doc, r["name"]),
                                           "off": [k for k in KINDS if k not in kinds_of(doc, r["name"])]})
            e["n"] += 1
            if u not in e["uses"]:
                e["uses"].append(u)
    return list(out.values())


def _sugg_at(run: Path) -> str:
    p = Path(run) / look.SUGGEST_FILE
    try:
        return dt.datetime.fromtimestamp(p.stat().st_mtime).astimezone().isoformat(timespec="seconds")
    except OSError:
        return ""


def reconfirm(run: Path) -> list[str]:
    doc, at = load(run), _sugg_at(run)
    return [u for u, t in (doc["confirmed"] or {}).items() if at and str(t) < at]


def confirmed_now(run: Path) -> dict:
    re_ = set(reconfirm(run))
    return {u: t for u, t in (load(run)["confirmed"] or {}).items() if u not in re_}


def waiting(run: Path, uses: list[str]) -> "str | None":
    if unsuggested(run):
        return "suggest"
    done, doc = confirmed_now(run), load(run)
    for r in rows(run):
        for u in uses:
            if u not in done and (r["cells"].get(u) == "rec"
                                  or u in (r.get("hidden") or []) and auto_kinds(doc, r["name"])):
                return "confirm"
    return None


def confirm(run: Path, uses: list[str], picks: list[dict]) -> dict:
    run = Path(run)
    by = {(r["name"], r["page"]): r for r in rows(run)}
    done, errs = [], []
    for p in picks or []:
        use = p.get("use")
        if use not in uses:
            continue
        r = by.get((str(p.get("name")), p.get("page")))
        if not r or r["page"] is None or r["cells"].get(use) in ("added", "na"):
            continue
        region = r["regions"].get(use) if use in REGION_USES else None
        crops = region if isinstance(region, list) and region else None
        try:
            look.add_ref(run, r["source"], use, pages=str(r["page"]) if r["page"] else "", crops=crops)
        except look.LookError as exc:
            errs.append(f"{r['name']} {r['page'] or ''}쪽: {exc}")
            continue
        done.append(_k(r["name"], r["page"], use))
    doc = load(run)
    for u in uses:
        doc["confirmed"][u] = _now()
    _save(run, doc)
    return {"added": done, "errors": errs, "confirmed": uses}


def reopen(run: Path, uses: list[str]) -> None:
    doc = load(run)
    for u in uses:
        doc["confirmed"].pop(u, None)
    _save(run, doc)
