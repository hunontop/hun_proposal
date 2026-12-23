# -*- coding: utf-8 -*-
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


CHROMIUM_INSTALL_HINT = "python -m playwright install chromium"

_BROWSER_PROBE: "tuple[bool, str] | None" = None


_PROBE_SNIPPET = (
    "import pathlib, sys\n"
    "from playwright.sync_api import sync_playwright\n"
    "with sync_playwright() as p:\n"
    "    exe = p.chromium.executable_path\n"
    "sys.stdout.write('1' if exe and pathlib.Path(exe).exists() else '0')\n"
)


def probe() -> "tuple[bool, str]":
    global _BROWSER_PROBE
    if _BROWSER_PROBE is not None:
        return _BROWSER_PROBE
    try:
        import playwright
    except Exception:
        _BROWSER_PROBE = (False, "playwright 미설치 — pip install -r requirements.txt")
        return _BROWSER_PROBE
    try:
        done = subprocess.run(
            [sys.executable, "-c", _PROBE_SNIPPET],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120,
        )
        ok = done.returncode == 0 and done.stdout.strip() == b"1"
        crashed = done.returncode != 0
    except Exception as exc:
        _BROWSER_PROBE = (False, f"playwright 드라이버 기동 실패 — {type(exc).__name__}")
        return _BROWSER_PROBE
    if crashed:
        _BROWSER_PROBE = (False, "playwright 드라이버 기동 실패 — 브라우저 계층 미측정")
    elif not ok:
        _BROWSER_PROBE = (
            False,
            "chromium 미설치 — playwright 패키지는 있으나 브라우저 바이너리가 없다. "
            f"설치: {CHROMIUM_INSTALL_HINT}",
        )
    else:
        _BROWSER_PROBE = (True, "playwright + chromium 사용 가능")
    return _BROWSER_PROBE


def available() -> bool:
    return probe()[0]


def unavailable_reason() -> str:
    ok, reason = probe()
    return "" if ok else reason


def html_to_png(html: str, out_png: str | Path, *, width_px: int = 1280,
                height_px: int = 720) -> Path:
    if not available():
        raise RuntimeError(
            "html_to_png requires playwright. Install: "
            "pip install playwright && playwright install chromium"
        )
    from playwright.sync_api import sync_playwright

    out = Path(out_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width_px, "height": height_px})
        page.set_content(html, wait_until="networkidle")
        page.screenshot(path=str(out), clip={"x": 0, "y": 0, "width": width_px, "height": height_px})
        browser.close()
    return out


def html_to_slide_pngs(html_path: str | Path, out_dir: str | Path, *,
                        selector: str = "section.slide",
                        width_px: int = 1280, height_px: int = 720) -> list[Path]:
    if not available():
        raise RuntimeError(
            "html_to_slide_pngs requires playwright. Install: "
            "pip install playwright && playwright install chromium"
        )
    from playwright.sync_api import sync_playwright

    src = Path(html_path).resolve()
    if not src.exists():
        raise FileNotFoundError(str(src))
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    paths: list[Path] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": width_px, "height": height_px})
        page.goto(src.as_uri())
        page.wait_for_load_state("networkidle")
        locator = page.locator(selector)
        count = locator.count()
        if count == 0:
            browser.close()
            raise RuntimeError(f"슬라이드 셀렉터({selector!r})가 {src}에서 0건 매치 — 병합 HTML이 맞는지 확인")
        for i in range(count):
            png = out / f"slide-{i + 1:02d}.png"
            locator.nth(i).screenshot(path=str(png))
            paths.append(png)
        browser.close()
    return paths
