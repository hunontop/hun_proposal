# -*- coding: utf-8 -*-
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
PACKS = ROOT / "packs"
PACKS_EXCLUDED = ROOT / "packs_excluded"


def _pack_dir(name: str) -> Path:
    base = PACKS / name
    return base if base.is_dir() else PACKS_EXCLUDED / name


class Pack:

    def __init__(self, name: str):
        base = _pack_dir(name)
        self.name = name
        self.tokens: dict[str, Any] = _load(base / "tokens.json")
        templates = _load(base / "templates.json")

        items = templates.get("templates", templates) if isinstance(templates, dict) else templates
        self.templates: dict[str, dict] = {t["id"]: t for t in items}

    def template(self, template_id: str) -> dict | None:
        return self.templates.get(template_id)


def _load(path: Path) -> Any:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _cascade_tokens(base: dict, skins: "list | None") -> dict:
    from copy import deepcopy
    from .htmlgen import _deep_merge, _resolve_skin

    merged = deepcopy(base or {})
    for src in (skins or []):
        _deep_merge(merged, _resolve_skin(src))
    return merged


class Deck:

    def __init__(self, pack: str | Pack, skins: "list | None" = None,
                 mode: str = "native"):
        self.pack = pack if isinstance(pack, Pack) else Pack(pack)
        self.skins = skins
        self.mode = mode or "native"

        self.tokens = _cascade_tokens(self.pack.tokens, skins)
        self._prs = None
        self.warnings: list[str] = []

    def _ensure_prs(self):
        if self._prs is None:
            from pptx import Presentation
            from pptx.util import Inches

            prs = Presentation()
            layout = self.tokens.get("layout", {})
            prs.slide_width = Inches(layout.get("slide_w_in", 13.333))
            prs.slide_height = Inches(layout.get("slide_h_in", 7.5))
            self._prs = prs
        return self._prs

    def add_slide(self, slide: dict):
        from . import renderers

        prs = self._ensure_prs()
        tid = slide.get("template_id")
        tdef = self.pack.template(tid or "")
        rname = (tdef or {}).get("renderer")
        role = slide.get("role", "")
        matched = renderers.REGISTRY.get(rname) or renderers.REGISTRY.get(role)
        fn: Callable = matched or renderers.REGISTRY["content"]
        sid = slide.get("slide_id")
        if tdef:
            missing = [k for k in tdef.get("required_fields", []) if k not in (slide.get("fields") or {})]
            if missing:
                self.warnings.append(f"slide {sid} ({tid}): required_fields 누락 {missing}")

        is_cover = matched is renderers.REGISTRY.get("cover")
        if matched is None and not is_cover:
            self.warnings.append(
                f"slide {sid} ({tid}): 적합 네이티브 렌더러 없음"
                f"(renderer={rname!r}/role={role!r}) → generic 렌더 (밋밋)"
            )
        fn(prs, self.tokens, slide, dict(slide.get("fields") or {}))

        reason = slide.pop("_fallback_reason", None)
        if reason and matched is not None:
            self.warnings.append(
                f"slide {sid} ({tid}): 네이티브 렌더러가 {reason} → generic 폴백 (밋밋)"
            )
        return self

    def add(self, template_id: str, **fields):
        slide = {"template_id": template_id, "role": "", "fields": fields}
        for k in ("title", "key_message", "body"):
            if k in fields:
                slide[k] = fields[k]
        return self.add_slide(slide)

    def render_deck(self, deck: dict):
        for s in deck.get("slides", []):
            self.add_slide(s)
        return self

    def save(self, out_path: str | Path):
        prs = self._ensure_prs()
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        prs.save(str(out_path))
        return out_path


def add_specs(deck: dict, pack: str, out_path: str | Path,
              skins: "list | None" = None, mode: str = "native") -> dict:
    mode = (mode or "native").lower()
    d = Deck(pack, skins=skins, mode=mode)
    if mode in ("image", "hybrid"):
        from . import rasterize
        if not rasterize.available():
            d.warnings.append(
                f"pptx-mode={mode} 요청됐으나 HTML→PNG 래스터라이저(playwright) 미설치 "
                f"→ native로 폴백. 활성화하려면 'pip install playwright && playwright install chromium'."
            )
            mode = "native"; d.mode = "native"
    d.render_deck(deck).save(out_path)
    return {"out": str(out_path), "warnings": d.warnings, "mode": mode}


def images_to_pptx(image_paths: "list", pack: str, out_path: str | Path,
                    skins: "list | None" = None, notes: "list | None" = None) -> dict:
    from pptx import Presentation
    from pptx.util import Inches
    from . import pptx_primitives as prim

    p = Pack(pack)
    tokens = _cascade_tokens(p.tokens, skins)
    layout = tokens.get("layout", {})
    w_in = layout.get("slide_w_in", 13.333)
    h_in = layout.get("slide_h_in", 7.5)

    prs = Presentation()
    prs.slide_width = Inches(w_in)
    prs.slide_height = Inches(h_in)
    for i, img in enumerate(image_paths):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        prim.add_picture(slide, img, 0, 0, width=w_in, height=h_in)
        if notes and i < len(notes) and str(notes[i] or "").strip():
            slide.notes_slide.notes_text_frame.text = str(notes[i])

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(out))
    return {
        "out": str(out), "mode": "image", "slides": len(image_paths),
        "warnings": ["이미지 PPTX: 텍스트 편집 불가·스크린리더 접근성 없음·native 대비 파일 용량 증가"],
    }
