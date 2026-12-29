# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "proposal_system" / "vendor" / "proposal_core"
DB = CORE / "bids.db"


DIGEST_DIR = ROOT / "proposal_system" / "workspace" / "digest"
DIGEST_DIR_LEGACY = CORE / "digest"


def _digest_candidates() -> list[Path]:
    files: list[Path] = []
    if DIGEST_DIR.exists():
        files.extend(DIGEST_DIR.glob("*.md"))
    if DIGEST_DIR_LEGACY.exists():
        files.extend(DIGEST_DIR_LEGACY.glob("*.md"))
    return files


def _digit(s: str) -> str:
    return re.sub(r"[^0-9]", "", s or "")


def _latest_digest() -> Path | None:
    files = sorted(_digest_candidates())
    return files[-1] if files else None


def _safe_text(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        if "\ufffd" in value:
            return False
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return False
        return True
    if isinstance(value, (list, tuple)):
        return all(_safe_text(item) for item in value)
    if isinstance(value, dict):
        return all(_safe_text(k) and _safe_text(v) for k, v in value.items())
    return True


def _parse_digest(path: Path) -> list[dict]:
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 5:
            continue
        dday, close, name, inst, budget = cells[:5]
        if dday == "D-day":
            continue
        if all(set(c) <= {"-"} for c in cells[:5]):
            continue
        rows.append({
            "dday": dday,
            "close_dt": close,
            "bid_name": name,
            "inst_name": inst,
            "budget_label": budget,
            "budget_num": _digit(budget),
        })
    return rows


def _db_by_budget() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    if not DB.exists():
        return out
    con = sqlite3.connect(str(DB))
    try:
        for bid_no, budget, url, close in con.execute(
            "SELECT bid_no, budget, detail_url, close_dt FROM bids"
        ):
            key = _digit(budget)
            out.setdefault(key, []).append({
                "bid_no": bid_no,
                "detail_url": url,
                "db_close_dt": close,
            })
    finally:
        con.close()
    return out


def items_to_bids(items: list[dict]) -> list[dict]:
    import datetime as _dt
    import importlib.util


    spec = importlib.util.spec_from_file_location("_collector", CORE / "collector.py")
    col = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(col)
    except Exception:
        col = None

    now = _dt.datetime.now()
    rows = []
    for it in items:
        close = it.get("bidClseDt") or ""
        if col:
            label, order = col.dday(col.parse_close(close), now)
            budget = col.fmt_budget(it.get("asignBdgtAmt") or it.get("presmptPrce"))
        else:
            label, order, budget = "-", 10**9, (it.get("asignBdgtAmt") or "-")
        bid_no = (it.get("bidNtceNo") or "") + "-" + (it.get("bidNtceOrd") or "")
        rows.append({
            "dday": ("🔴 " if 0 <= order <= 3 else "") + label,
            "close_dt": close or "-",
            "bid_name": it.get("bidNtceNm") or "",
            "inst_name": it.get("ntceInsttNm") or "-",
            "budget_label": budget,
            "budget_num": _digit(str(it.get("asignBdgtAmt") or it.get("presmptPrce") or "")),
            "bid_no": bid_no,
            "detail_url": it.get("bidNtceDtlUrl") or it.get("bidNtceUrl") or "",
            "id": bid_no,
            "_order": order,
        })
    rows.sort(key=lambda r: r["_order"])
    for r in rows:
        r.pop("_order", None)
    return rows


def dday_label(close: str, now) -> tuple[str, float]:
    import datetime as _dt
    try:
        text = (close or "")[:16]
        close_dt = _dt.datetime.strptime(text + " 23:59" if len(text) == 10 else text, "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return "-", float(10**9)
    delta = close_dt - now
    secs = delta.total_seconds()
    if secs < 0:
        return "마감", float(10**8) - secs
    days = delta.days + (1 if delta.seconds else 0)
    label = "D-DAY" if days == 0 else f"D-{days}"
    return ("🔴 " if days <= 3 else "") + label, secs


def refresh_dday(bids: list[dict], now=None) -> list[dict]:
    import datetime as _dt
    now = now or _dt.datetime.now()
    keyed = []
    for i, b in enumerate(bids):
        label, key = dday_label(b.get("close_dt") or "", now)
        if label != "-":
            b["dday"] = label
        b["expired"] = label == "마감"
        keyed.append((key if label != "-" else float(10**9) + i, i, b))
    keyed.sort(key=lambda t: (t[0], t[1]))
    return [b for _, _, b in keyed]


def load_bids() -> list[dict]:
    digest = None
    rows = []
    for candidate in sorted(_digest_candidates(), key=lambda p: p.name, reverse=True):
        parsed = _parse_digest(candidate)
        if parsed:
            digest, rows = candidate, parsed
            break
    if digest is None:
        return _load_bids_from_db()
    db = _db_by_budget()

    used: dict[str, int] = {}
    for i, r in enumerate(rows):
        key = r["budget_num"]
        cands = db.get(key, [])
        idx = used.get(key, 0)
        match = cands[idx] if idx < len(cands) else (cands[0] if cands else None)
        used[key] = idx + 1
        r["bid_no"] = match["bid_no"] if match else f"UNKNOWN-{i:02d}"
        r["detail_url"] = match["detail_url"] if match else ""
        r["id"] = r["bid_no"]
        r["digest_date"] = digest.stem
    return rows


def _load_bids_from_db(limit: int = 100) -> list[dict]:
    if not DB.exists():
        return []
    con = sqlite3.connect(str(DB))
    try:
        records = con.execute(
            """
            SELECT bid_no, bid_name, inst_name, budget, close_dt, detail_url, notice_dt
              FROM bids
             ORDER BY CASE WHEN close_dt IS NULL OR close_dt='' THEN 1 ELSE 0 END,
                      close_dt ASC, notice_dt DESC, bid_no ASC
             LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        con.close()
    now = dt.datetime.now()
    rows = []
    for bid_no, name, inst, budget, close, url, notice in records:
        values = (bid_no, name, inst, budget, close, url, notice)
        if not _safe_text(values):
            continue
        try:
            close_dt = dt.datetime.strptime((close or "")[:16], "%Y-%m-%d %H:%M")
            delta = close_dt - now
            days = delta.days + (1 if delta.total_seconds() >= 0 and delta.seconds else 0)
            dday = "D-DAY" if days == 0 else (f"D-{days}" if days > 0 else "마감")
        except (TypeError, ValueError):
            dday = "-"
        rows.append({
            "dday": dday,
            "close_dt": close or "-",
            "bid_name": name or "",
            "inst_name": inst or "-",
            "budget_label": budget or "-",
            "budget_num": _digit(str(budget or "")),
            "bid_no": bid_no,
            "detail_url": url or "",
            "id": bid_no,
            "digest_date": "bids.db",
        })
    return rows


if __name__ == "__main__":
    import json
    bids = load_bids()
    print(f"loaded {len(bids)} bids")
    matched = sum(1 for b in bids if not b["bid_no"].startswith("UNKNOWN"))
    print(f"bid_no matched: {matched}/{len(bids)}")
    print(json.dumps(bids[:2], ensure_ascii=False, indent=1))
