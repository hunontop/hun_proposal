
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
JSON_FILENAME = "knowledge_gaps.json"
MD_FILENAME = "knowledge_gaps.md"
DEFAULT_STATUS = "미해결"
_KEY_SEP = "§"


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _md_escape(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ").strip()


def _md_unescape(text: str) -> str:
    return (text or "").replace("\\|", "|").strip()


def _key(slide_id: str, need: str) -> str:
    return f"{slide_id}{_KEY_SEP}{need}"


def _normalize(gap: Any, source: str) -> "dict | None":
    if not isinstance(gap, dict):
        return None
    slide_id = str(gap.get("slide_id") if gap.get("slide_id") is not None else "?")
    if "wanted" in gap:
        need = str(gap.get("wanted") or "").strip()
        why = ""
    elif gap.get("need") is not None:
        need = str(gap.get("need") or "").strip()
        why = str(gap.get("why") or "").strip()
    elif "kind" in gap or "id" in gap:
        need = f"{gap.get('kind') or '?'}:{gap.get('id') or '?'}"
        why = str(gap.get("why") or "").strip()
    else:
        need = json.dumps(gap, ensure_ascii=False, sort_keys=True)
        why = ""
    if not need:
        return None
    return {"slide_id": slide_id, "need": need, "why": why}


def _sort_key(entry: dict) -> tuple:
    sid = str(entry.get("slide_id") or "")
    try:
        sid_rank: tuple = (0, int(sid))
    except ValueError:
        sid_rank = (1, sid)
    return (sid_rank, entry.get("need") or "")


def _load_existing(run: Path) -> dict[str, dict]:
    p = run / JSON_FILENAME
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    out: dict[str, dict] = {}
    for e in data.get("entries") or []:
        if not isinstance(e, dict):
            continue
        key = e.get("key") or _key(str(e.get("slide_id")), str(e.get("need") or ""))
        out[key] = dict(e)
    return out


def _parse_md_statuses(run: Path) -> dict[str, str]:
    p = run / MD_FILENAME
    if not p.is_file():
        return {}
    statuses: dict[str, str] = {}
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 5:
            continue
        slide, need, _why, _source, status = cells[:5]
        if slide in ("slide", "---") or set(slide) <= {"-"}:
            continue
        key = _key(slide, _md_unescape(need))
        if status:
            statuses[key] = status
    return statuses


def render_md(run_id: str, entries: list[dict]) -> str:
    lines = [
        f"# 어휘 갭 로그 — {run_id}",
        "",
        "wireframe/refine 결정기가 \"카탈로그에 없다\"고 선언한 형태 요청을 그대로 기록한다. "
        "지어내지 않는다(Tier 자동분류 없음) — 처리상태(미해결/보류/신설함/새지식필요[Tier2])는 "
        "사람이 채운다. 기본값=미해결.",
        "",
        "| slide | need | why | source | 처리상태 |",
        "|---|---|---|---|---|",
    ]
    for e in entries:
        lines.append(
            f"| {e.get('slide_id', '')} | {_md_escape(e.get('need', ''))} | "
            f"{_md_escape(e.get('why', ''))} | {e.get('source', '')} | "
            f"{e.get('status') or DEFAULT_STATUS} |"
        )
    return "\n".join(lines) + "\n"


def _write(run: Path, entries: list[dict]) -> None:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run.name,
        "updated_at": _now(),
        "entries": entries,
    }


    p = run / JSON_FILENAME
    if p.is_file():
        try:
            prev = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            prev = None
        if isinstance(prev, dict) and prev.get("entries") == entries:
            payload["updated_at"] = prev.get("updated_at", payload["updated_at"])
    p.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (run / MD_FILENAME).write_text(render_md(run.name, entries), encoding="utf-8")


def record(run: "str | Path", gaps: list, source: str) -> dict:
    run = Path(run)
    existing = _load_existing(run)
    for key, status in _parse_md_statuses(run).items():
        if key in existing and status:
            existing[key]["status"] = status

    now = _now()
    added = 0
    for raw in gaps or []:
        norm = _normalize(raw, source)
        if norm is None:
            continue
        key = _key(norm["slide_id"], norm["need"])
        if key in existing:
            entry = existing[key]
            entry["last_seen_at"] = now
            srcs = {s for s in str(entry.get("source") or "").split(",") if s}
            srcs.add(source)
            entry["source"] = ",".join(sorted(srcs))
            if norm["why"] and not entry.get("why"):
                entry["why"] = norm["why"]
        else:
            existing[key] = {
                "key": key,
                "slide_id": norm["slide_id"],
                "need": norm["need"],
                "why": norm["why"],
                "source": source,
                "status": DEFAULT_STATUS,
                "first_seen_at": now,
                "last_seen_at": now,
            }
            added += 1

    if not existing:
        return {"entries": [], "added": 0, "path": None}

    entries = sorted(existing.values(), key=_sort_key)
    _write(run, entries)
    return {"entries": entries, "added": added, "path": str(run / MD_FILENAME)}


def _load_with_md_statuses(run: Path) -> dict[str, dict]:
    existing = _load_existing(run)
    for key, status in _parse_md_statuses(run).items():
        if key in existing and status:
            existing[key]["status"] = status
    return existing


def find(run: "str | Path", *, slide_id: "str | None" = None, need: "str | None" = None) -> list[dict]:
    existing = _load_with_md_statuses(Path(run))
    sid = None if slide_id is None else str(slide_id)
    out: list[dict] = []
    for entry in existing.values():
        if sid is not None and str(entry.get("slide_id")) != sid:
            continue
        if need and need not in str(entry.get("need") or ""):
            continue
        out.append(entry)
    return sorted(out, key=_sort_key)


def update_status(
    run: "str | Path", status: str, *, slide_id: "str | None" = None, need: "str | None" = None
) -> dict:
    run = Path(run)
    if slide_id is None and not need:
        raise ValueError("update_status: slide_id 또는 need 중 하나는 지정해야 한다")
    existing = _load_with_md_statuses(run)
    sid = None if slide_id is None else str(slide_id)
    matched: list[str] = []
    for key, entry in existing.items():
        if sid is not None and str(entry.get("slide_id")) != sid:
            continue
        if need and need not in str(entry.get("need") or ""):
            continue
        matched.append(key)
    for key in matched:
        existing[key]["status"] = status
    if matched:
        entries = sorted(existing.values(), key=_sort_key)
        _write(run, entries)
        return {"matched": matched, "updated": len(matched), "path": str(run / MD_FILENAME)}
    return {"matched": [], "updated": 0, "path": None}


def count_unresolved(run: "str | Path") -> int:
    p = Path(run) / JSON_FILENAME
    if not p.is_file():
        return 0
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    return sum(
        1 for e in data.get("entries") or []
        if isinstance(e, dict) and e.get("status") == DEFAULT_STATUS
    )


def sync_to_lane(run: "str | Path", repo_root: "Path | None" = None) -> "Path | None":
    run = Path(run)
    md_path = run / MD_FILENAME
    if not md_path.is_file():
        return None
    root = repo_root or Path(__file__).resolve().parents[2]
    gaps_dir = root / "design-assets" / "gaps"
    gaps_dir.mkdir(parents=True, exist_ok=True)
    dest = gaps_dir / f"{run.name}_{MD_FILENAME}"
    dest.write_text(md_path.read_text(encoding="utf-8"), encoding="utf-8")
    return dest
