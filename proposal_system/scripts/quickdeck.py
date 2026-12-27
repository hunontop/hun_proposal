# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import re
import shutil
import sys
from pathlib import Path

DIRNAME = "간이덱"


def folder(run: Path) -> Path:
    return Path(run) / DIRNAME


def _title(run: Path) -> str:
    html = Path(run) / "deck.html"
    t = ""
    try:
        m = re.search(r"<title>(.*?)</title>", html.read_text(encoding="utf-8", errors="replace")[:4000], re.S)
        t = (m.group(1) if m else "").strip()
    except OSError:
        pass
    t = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", t or Path(run).name)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:60] or Path(run).name


def files(run: Path) -> dict:
    d = folder(run)
    out = {"html": None, "pdf": None, "at": None, "stale": False}
    if not d.is_dir():
        return out
    for p in sorted(d.iterdir()):
        if p.suffix == ".html":
            out["html"] = p
        elif p.suffix == ".pdf":
            out["pdf"] = p
    if out["html"]:
        out["at"] = dt.datetime.fromtimestamp(out["html"].stat().st_mtime).astimezone().isoformat(timespec="seconds")
        src = Path(run) / "deck.html"
        out["stale"] = src.is_file() and src.stat().st_mtime > out["html"].stat().st_mtime + 1
    return out


def _rasterize():
    try:
        from render import rasterize as rz
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
        from render import rasterize as rz
    return rz


def _pdf(html: Path, out: Path) -> str:
    try:
        rz = _rasterize()
        if not rz.available():
            return "PDF를 찍는 도구(playwright·chromium)가 없어 HTML만 저장했습니다"
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(viewport={"width": 1600, "height": 900})
            page.goto(html.resolve().as_uri(), wait_until="load")
            page.add_style_tag(content=".navhint{display:none!important}")
            page.emulate_media(media="screen")
            page.pdf(path=str(out), width="1600px", height="900px", print_background=True,
                     margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
            browser.close()
        return ""
    except Exception as exc:
        return f"PDF를 찍지 못했습니다({type(exc).__name__}) — HTML은 저장했습니다"


def save(run: Path, pdf: bool = True) -> dict:
    run = Path(run)
    src = run / "deck.html"
    if not src.is_file():
        raise FileNotFoundError("검토 덱(deck.html)이 아직 없습니다 — 05 「슬라이드마다 글」을 찍은 뒤에 저장할 수 있습니다")
    d = folder(run)
    d.mkdir(parents=True, exist_ok=True)
    for old in d.iterdir():
        if old.is_file() and old.suffix in (".html", ".pdf"):
            old.unlink()
    name = _title(run) + "_간이덱"
    html = d / f"{name}.html"
    shutil.copyfile(src, html)
    note, pdf_path = "", None
    if pdf:
        pdf_path = d / f"{name}.pdf"
        note = _pdf(html, pdf_path)
        if note or not pdf_path.is_file():
            pdf_path = None
    return {"html": html, "pdf": pdf_path, "note": note}


def view(run: Path) -> dict:
    f = files(run)
    rel = lambda p: p.relative_to(Path(run)).as_posix() if p else None
    return {"html": rel(f["html"]), "pdf": rel(f["pdf"]), "at": f["at"], "stale": f["stale"],
            "can": (Path(run) / "deck.html").is_file(), "folder": DIRNAME}
