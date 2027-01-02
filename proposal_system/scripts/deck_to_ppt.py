# -*- coding: utf-8 -*-
from __future__ import annotations

import re
from pathlib import Path

ART_DIR = "imagedeck/pptx_art"
SECTION = "section.slide"
_OPEN_JS = r"""([i]) => {
 const S=[...document.querySelectorAll('section.slide')], n=S.length, me=S[i]; if(!me) return [n,null];
 document.body.replaceChildren(me); me.style.margin='0'; document.body.style.margin='0'; document.body.style.background='#fff';   // 반투명한 글은 이 바탕색과 섞인다 · 넘기기 부품은 스크립트가 없으면 안을 숨긴다
 for(const e of document.querySelectorAll('img')){ if(!e.src.startsWith('file:')||!e.naturalWidth) continue;
  e.setAttribute('data-file',decodeURIComponent(new URL(e.src).pathname));
  const r=e.getBoundingClientRect(); if(getComputedStyle(e).objectFit!=='contain'||!r.width||!r.height) continue;   // 그림은 칸이 아니라 보이는 크기로
  const k=Math.min(r.width/e.naturalWidth,r.height/e.naturalHeight), w=e.naturalWidth*k, h=e.naturalHeight*k;
  if(Math.abs(w-r.width)<1&&Math.abs(h-r.height)<1) continue;
  const o=document.createElement('span'); o.style.cssText=`display:block;flex:none;position:relative;width:${r.width}px;height:${r.height}px`; e.replaceWith(o); o.append(e);
  e.style.cssText+=`;position:absolute!important;margin:0!important;left:${(r.width-w)/2}px;top:${(r.height-h)/2}px;width:${w}px!important;height:${h}px!important`; }
 const c=document.querySelector('.body img.content'), r=c&&c.getBoundingClientRect(); return [n, r?[r.x,r.y,r.width,r.height]:null]; }"""


def themed(run: Path) -> bool:
    return any((Path(run) / "theme" / f).is_file() and (Path(run) / "theme" / f).read_text(encoding="utf-8").strip() for f in ("theme.css", "chrome.html"))


def blocked() -> str:
    import imagedeck
    rz = imagedeck._rasterize()
    return "" if rz.available() else str(rz.unavailable_reason() or "playwright가 없습니다")


def lost(run: Path) -> list[str]:
    import pipeline_state
    run = Path(run)
    if not themed(run) or not (run / "deck.pptx").is_file():
        return []
    rec = (pipeline_state.load(run).get("stages") or {}).get("approve") or {}
    if rec.get("pptx_mode") != "hybrid_imagedeck":
        return []
    if "theme_lost" in rec:
        return [str(x) for x in rec["theme_lost"] or []]
    return [] if (run / ART_DIR / "_deck.html").is_file() else ["1.93까지의 엔진이 처음 만든 PPTX다"]


def _local(url_path: str) -> str:
    return re.sub(r"^/(?=[A-Za-z]:)", "", url_path)


def read(run: Path, html_file: Path, count: int, w: int, h: int) -> "tuple[dict[int, dict], list[str]]":
    import html_to_ppt
    from playwright.sync_api import sync_playwright
    run = Path(run)
    art = run / ART_DIR
    art.mkdir(parents=True, exist_ok=True)
    flat = art / "_deck.html"
    text = re.sub(r"<script\b.*?</script>", "", Path(html_file).read_text(encoding="utf-8"), flags=re.S)
    flat.write_text(re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + f'<base href="{Path(html_file).resolve().parent.as_uri()}/">', text, count=1), encoding="utf-8")
    docs, notes = {}, []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            for i in range(count):
                page = browser.new_page(viewport={"width": w, "height": h})
                try:
                    got: list = []

                    def open_page() -> None:
                        page.goto(flat.resolve().as_uri())
                        page.wait_for_load_state("load")
                        page.evaluate("() => document.fonts.ready")
                        got[:] = page.evaluate(_OPEN_JS, [i])
                    open_page()
                    if got[0] != count:
                        return {}, [f"웹 덱의 슬라이드 수({got[0]})가 달라 맞춤 테마를 PPTX로 옮기지 못했다"]
                    doc = html_to_ppt.extract(page, open_page, SECTION, art, f"{i + 1:02d}")
                    for it in doc["items"]:
                        if it.get("file", "").startswith("/"):
                            it["file"] = _local(it["file"])
                    docs[i] = {**doc, "w": w, "h": h, "body": got[1]}
                except Exception as exc:
                    notes.append(f"{i + 1}번째 슬라이드의 맞춤 테마를 PPTX로 옮기지 못해 기본 모양으로 넣었다({type(exc).__name__})")
                finally:
                    page.close()
        finally:
            browser.close()
    return docs, notes


def place(slide, doc: dict, run: Path, unit: float, edited: "dict | None" = None) -> dict:
    import html_to_ppt
    items = doc["items"]
    body = doc.get("body")
    if edited and body:
        import editable_pptx
        near = lambda it: it["k"] == "img" and abs(it["x"] - body[0]) < 2 and abs(it["y"] - body[1]) < 2 and abs(it["w"] - body[2]) < 2
        cut = next((k for k, it in enumerate(items) if near(it)), None)
        if cut is not None:
            art = Path(run) / ART_DIR
            html_to_ppt.place(slide, {**doc, "items": items[:cut]}, art, U=unit)
            html_to_ppt.place_body(slide, edited, Path(run) / editable_pptx.DIR, ox=body[0] * unit, oy=body[1] * unit, U=unit)
            return html_to_ppt.place(slide, {**doc, "items": items[cut + 1:]}, art, U=unit)
    return html_to_ppt.place(slide, doc, Path(run) / ART_DIR, U=unit)
