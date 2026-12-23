# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

DIR = "free_edit"
LOG = "log.jsonl"


class FreeEditError(ValueError):
    pass


def _dir(run: Path) -> Path:
    return Path(run) / DIR


def override(run: "Path | None", n: Any) -> "tuple[str, Path] | None":
    if run is None:
        return None
    d = _dir(run)
    full, body = d / f"{n}_full.png", d / f"{n}.png"
    if full.is_file():
        return "full", full
    if body.is_file():
        return "body", body
    return None


def _manifest(run: Path) -> dict:
    try:
        return json.loads((Path(run) / "imagedeck_manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FreeEditError("그림 덱 묶음(imagedeck_manifest.json)이 없다 — 자유 수정은 덱이 완성된 뒤에 한다") from exc


def _entry(run: Path, n: Any) -> dict:
    for s in _manifest(run).get("slides") or []:
        if str(s.get("n")) == str(n):
            return s
    raise FreeEditError(f"{n}장은 덱에 없다")


def _canvas(run: Path) -> tuple[int, int]:
    man = _manifest(run)
    exp = man.get("export") or {}
    return int(exp.get("w") or 1920), int(exp.get("h") or 1080)


def _fit(src: Path, w: int, h: int, dst: Path) -> list[str]:
    from PIL import Image
    im = Image.open(src).convert("RGB")
    warn = []
    if im.size != (w, h):
        r = min(w / im.width, h / im.height)
        nw, nh = max(1, round(im.width * r)), max(1, round(im.height * r))
        if abs(im.width / im.height - w / h) > .02:
            warn.append(f"그림 비율({im.width}x{im.height})이 자리({w}x{h})와 달라 가운데 맞추고 남는 곳을 채웠다")
        else:
            warn.append(f"크기를 {im.width}x{im.height} → {w}x{h}로 맞췄다")
        bg = Image.new("RGB", (w, h), im.getpixel((0, 0)))
        bg.paste(im.resize((nw, nh), Image.LANCZOS), ((w - nw) // 2, (h - nh) // 2))
        im = bg
    dst.parent.mkdir(parents=True, exist_ok=True)
    im.save(dst)
    return warn


def _target(run: Path, n: Any, full: bool) -> tuple[Path, int, int]:
    e = _entry(run, n)
    if full or e.get("render") == "html" or not e.get("expected_px"):
        w, h = _canvas(run)
        return _dir(run) / f"{n}_full.png", w, h
    px = e["expected_px"]
    return _dir(run) / f"{n}.png", int(px["w"]), int(px["h"])


def _log(run: Path, rec: dict) -> None:
    d = _dir(run)
    d.mkdir(parents=True, exist_ok=True)
    with (d / LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps({**rec, "at": dt.datetime.now().isoformat(timespec="seconds")}, ensure_ascii=False) + "\n")


def apply_image(run: Path, n: Any, image: "str | Path", *, full: bool = False, why: str = "") -> dict:
    src = Path(str(image).strip().strip('"'))
    if not src.is_file():
        raise FreeEditError(f"그림이 없다: {src}")
    dst, w, h = _target(run, n, full)
    other = _dir(run) / (f"{n}.png" if dst.name.endswith("_full.png") else f"{n}_full.png")
    if other.is_file():
        other.unlink()
    warn = _fit(src, w, h, dst)
    _log(run, {"n": str(n), "kind": "full" if dst.name.endswith("_full.png") else "body", "source": str(src),
               "why": why, "warnings": warn})
    return {"n": str(n), "file": str(dst), "warnings": warn}


def apply_html(run: Path, n: Any, html: "str | Path", *, full: bool = False, why: str = "") -> dict:
    src = Path(str(html).strip().strip('"'))
    if not src.is_file():
        raise FreeEditError(f"HTML이 없다: {src}")
    dst, w, h = _target(run, n, full)
    from playwright.sync_api import sync_playwright
    shot = _dir(run) / f"_{n}_shot.png"
    shot.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.goto(src.resolve().as_uri())
        pg.wait_for_load_state("networkidle")
        pg.screenshot(path=str(shot))
        b.close()
    res = apply_image(run, n, shot, full=dst.name.endswith("_full.png"), why=why or f"HTML {src.name}")
    shot.unlink(missing_ok=True)
    return res


def revert(run: Path, n: Any) -> bool:
    gone = False
    for f in (_dir(run) / f"{n}.png", _dir(run) / f"{n}_full.png"):
        if f.is_file():
            f.unlink()
            gone = True
    if gone:
        _log(run, {"n": str(n), "kind": "revert"})
    return gone


def listing(run: Path) -> list[dict]:
    last: dict[str, dict] = {}
    p = _dir(run) / LOG
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            last[str(r.get("n"))] = r
    out = []
    for n, r in last.items():
        ov = override(run, n)
        if ov:
            out.append({"n": n, "kind": ov[0], "file": str(ov[1]), "why": r.get("why") or "", "at": r.get("at"),
                        "warnings": r.get("warnings") or []})
    return sorted(out, key=lambda x: int(x["n"]) if x["n"].isdigit() else 0)
