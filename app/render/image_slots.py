# -*- coding: utf-8 -*-
from __future__ import annotations

import html as _html
import os
import re
from pathlib import Path
from typing import Any, Callable


Runner = Callable[[str, dict], str]

_GENERATABLE = ("mood", "conceptual", "evidence")
_EMBEDDABLE = ("mood", "conceptual", "evidence")
_RASTER_EXTS = (".png", ".jpg", ".jpeg")
_ASSET_EXTS = (".svg",) + _RASTER_EXTS


_VECTOR_FORMATS = ("svg",)
_RASTER_FORMATS = ("png", "jpg", "jpeg")
_GEN_FORMATS = _VECTOR_FORMATS + _RASTER_FORMATS
_ROLE_LABEL = {"mood": "MOOD", "conceptual": "CONCEPT", "evidence": "EVIDENCE"}


SLOT_CSS = """
/* stage9 이미지 슬롯(장식) — 배치는 #slide-N .dov-slot 오버라이드가 덮음 */
.dov-slot{position:relative;overflow:hidden;border-radius:.8vw;display:flex;align-items:flex-end}
.dov-slot svg{width:100%;height:100%;display:block}
.dov-slot img{width:100%;height:100%;display:block;object-fit:cover}
.dov-slot--ph{padding:1.2vw;min-height:14vh}
.dov-slot--mood{background:radial-gradient(120% 90% at 75% 15%,#171717,#050505);color:#cbb8a7}
.dov-slot--conceptual{background:var(--c-white,#fff);border:1.5px solid var(--c-gray-line,#e8e8e8)}
.dov-slot--evidence{background:repeating-linear-gradient(135deg,#f4f6f9,#f4f6f9 8px,#eceff3 8px,#eceff3 16px);border:1.5px dashed var(--c-gray-line,#cfd6df)}
.dov-slot__tag{position:absolute;top:.9vw;left:1vw;font-size:var(--type-caption,10px);letter-spacing:.16em;font-weight:800}
.dov-slot--mood .dov-slot__tag{color:var(--c-orange,#F37321)}
.dov-slot--conceptual .dov-slot__tag{color:var(--c-navy,#1E4A8C)}
.dov-slot--evidence .dov-slot__tag{color:#6b7684}
/* W27 D6: 생성된 evidence 위 가시 딱지("AI 생성 예시") — 기존 tag 문법 재사용, 우상단으로 구분. */
.dov-slot__tag--gen{left:auto;right:1vw;background:rgba(180,40,30,.92);color:#fff;
  padding:.15em .5em;border-radius:.3em;letter-spacing:.08em}
.dov-slot__cap{position:relative;font-size:var(--type-caption,10px);line-height:1.4;opacity:.9}
.dov-slot--conceptual .dov-slot__cap{color:var(--c-gray-text,#555)}
.dov-slot--evidence .dov-slot__cap{color:#6b7684}
/* 결정 6: 배경 레이어 — 풀블리드 기본 배치(디렉터 css가 덮음) + 가독성 스크림(treatment 실체) */
.dov-slot--bg{position:absolute;inset:0;z-index:0;border-radius:0}
/* W12(D2): 상단(메타·eyebrow 정보영역)과 하단(제목·메시지) 양끝을 보호하고 중앙은 이미지가
   읽히게 비운다 — 종전 하단 편중(0.15→0.55)이 상단 텍스트를 약하게 덮던 문제 보강. */
.dov-slot__scrim{position:absolute;inset:0;z-index:1;pointer-events:none;
  background:linear-gradient(180deg,rgba(5,5,5,.5) 0%,rgba(5,5,5,.22) 24%,rgba(5,5,5,.28) 60%,rgba(5,5,5,.62) 100%)}
/* 결정 6(가독성 계약): 배경 슬롯이 있으면 슬라이드 전경 콘텐츠(제목·본문·배지)를
   배경+스크림(z0/z1) 위로 올린다. 안 그러면 배경 이미지가 텍스트를 덮어 hero 제목이 사라진다. */
.slide:has(.dov-slot--bg) > *:not(.dov-slot--bg){position:relative;z-index:2}
.slide:has(.dov-slot--bg) .slide__title,
.slide:has(.dov-slot--bg) .slide__msg,
.slide:has(.dov-slot--bg) .slide__eyebrow,
.slide:has(.dov-slot--bg) .slide__meta{color:#fff;text-shadow:0 2px 14px rgba(0,0,0,.62)}
""".strip()


def slot_asset_path(run_dir: "str | Path", slide_key: "str | int", slot_id: str,
                    fmt: str = "svg") -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(slot_id))
    base = Path(run_dir) / "stage9_design" / "slots" / f"slide{slide_key}_{safe}"
    for ext in _ASSET_EXTS:
        p = base.with_name(base.name + ext)
        if p.exists():
            return p
    return base.with_name(base.name + "." + str(fmt).lstrip("."))


def extract_svg(text: str) -> "str | None":
    if not text:
        return None
    m = re.search(r"<svg\b[^>]*>.*?</svg>", text, flags=re.S | re.I)
    return m.group(0) if m else None


def _slot_layer(slot: "dict | None") -> str:
    return "background" if str((slot or {}).get("layer", "")).lower() == "background" else "foreground"


def _slot_open(slot: "dict | None", role: str, *, placeholder: bool = False) -> str:
    layer = _slot_layer(slot)
    classes = ["dov-slot"]
    if placeholder:
        classes.append("dov-slot--ph")
    classes.append(f"dov-slot--{role}")
    if layer == "background":
        classes.append("dov-slot--bg")
    attrs = [f'class="{" ".join(classes)}"', f'data-role="{role}"']
    if layer == "background":
        attrs.append('data-layer="background"')
        tr = str((slot or {}).get("treatment", "")).strip()
        if tr:
            attrs.append(f'data-treatment="{_html.escape(tr, quote=True)}"')
    return f'<div {" ".join(attrs)}>'


def _scrim_html(slot: "dict | None") -> str:
    if _slot_layer(slot) != "background":
        return ""
    return '<div class="dov-slot__scrim" aria-hidden="true"></div>'


def _placeholder_html(slot_or_role: "dict | str") -> str:
    slot = slot_or_role if isinstance(slot_or_role, dict) else {"role": slot_or_role}
    role = slot.get("role", "conceptual")
    r = role if role in _ROLE_LABEL else "conceptual"
    tag = _ROLE_LABEL[r]
    if r == "evidence":
        cap = "근거 자산 필요 · 자동생성 금지"
    elif r == "mood":
        cap = "무드 비주얼 슬롯"
    else:
        cap = "개념 비주얼 슬롯"
    return (f'{_slot_open(slot, r, placeholder=True)}{_scrim_html(slot)}'
            f'<span class="dov-slot__tag">{tag}</span>'
            f'<span class="dov-slot__cap">{cap}</span></div>')


def _generated_badge_html(slot: "dict | None") -> str:
    s = slot or {}
    if s.get("role") != "evidence" or not s.get("generated"):
        return ""
    if s.get("generated_resolved"):
        return ""
    return '<span class="dov-slot__tag dov-slot__tag--gen">AI 생성 예시</span>'


def render_slot_html(slot: dict, asset_svg: "str | None" = None,
                     asset_src: "str | None" = None) -> str:
    role = (slot or {}).get("role", "conceptual")


    tag = "" if _slot_layer(slot) == "background" else f'<span class="dov-slot__tag">{_ROLE_LABEL[role]}</span>'
    gen_badge = _generated_badge_html(slot)
    if role in _EMBEDDABLE:
        if asset_svg:
            svg = extract_svg(asset_svg) or ""
            if svg:
                return (f'{_slot_open(slot, role)}'
                        f'{tag}{gen_badge}{svg}'
                        f'{_scrim_html(slot)}</div>')
        if asset_src:
            src = _html.escape(str(asset_src).replace("\\", "/"), quote=True)
            alt = _html.escape(str(slot.get("prompt") or slot.get("id") or role))
            return (f'{_slot_open(slot, role)}'
                    f'{tag}{gen_badge}'
                    f'<img src="{src}" alt="{alt}"/>{_scrim_html(slot)}</div>')
    return _placeholder_html(slot if isinstance(slot, dict) else role)


def _find_slot_asset(slot: dict, slide_key: "str | int",
                     run_dir: "str | Path | None") -> "tuple[Path | None, str | None]":
    explicit = str((slot or {}).get("path") or "").strip()
    if explicit:
        cand = Path(explicit)
        tries = [cand] if cand.is_absolute() else (
            ([Path(run_dir) / cand] if run_dir is not None else []) + [cand])
        for t in tries:
            if t.exists():
                if cand.is_absolute() and run_dir is not None:
                    try:
                        src = os.path.relpath(t, run_dir).replace("\\", "/")
                    except ValueError:
                        src = t.as_uri()
                    return t, src
                return t, explicit.replace("\\", "/")
        return None, None
    if run_dir is None:
        return None, None
    p = slot_asset_path(run_dir, slide_key, slot.get("id", "slot"))
    if p.exists():
        return p, f"stage9_design/slots/{p.name}"
    return None, None


def resolve_slots_html(image_slots: "list | None", slide_key: "str | int",
                       run_dir: "str | Path | None") -> str:
    if not image_slots:
        return ""
    parts: list[str] = []
    for slot in image_slots:
        if not isinstance(slot, dict):
            continue
        asset_svg = None
        asset_src = None
        role = slot.get("role", "conceptual")
        if role in _EMBEDDABLE:
            p, src = _find_slot_asset(slot, slide_key, run_dir)
            if p is not None:
                if p.suffix.lower() == ".svg":
                    try:
                        asset_svg = p.read_text(encoding="utf-8")
                    except OSError:
                        asset_svg = None
                else:
                    asset_src = src
        parts.append(render_slot_html(slot, asset_svg, asset_src))
    return "".join(parts)


def has_any_slots(overrides: "dict | None") -> bool:
    for ov in ((overrides or {}).get("slides") or {}).values():
        if isinstance(ov, dict) and ov.get("image_slots"):
            return True
    return False


_DEFAULT_PALETTE = "네이비 #1E4A8C · 틸 #156082 · 오렌지 #F37321(강조 10% 이내) · 그레이 #E8E8E8 · 블랙 #050505"

_NO_EMOJI = "이모지(emoji)·유니코드 픽토그램·폰트 아이콘 금지 — 순수 도형/이미지로만 그린다."

_FILL_INSTRUCTION_SVG = (
    "너는 제안서 슬라이드의 **장식용 비주얼**을 SVG로 그리는 아트 디렉터다.\n"
    "규칙(엄수):\n"
    "1) 출력은 **오직 하나의 <svg>…</svg>** 마크업. 설명·코드펜스·다른 텍스트 금지.\n"
    "2) viewBox=\"0 0 800 600\", 반응형(width/height 미지정 또는 100%).\n"
    "3) **문자(text) 요소 금지** — 순수 도형·그라데이션·라인만(슬라이드 본문 텍스트를 재생하지 말 것, SSOT).\n"
    "   " + _NO_EMOJI + "\n"
    "4) 팔레트(스킨 토큰): {palette}.\n"
    "5) 연출(treatment)을 반영: 무드=어둡게·흐릿·저대비 / 개념=밝고 선명한 다이어그램형.\n"
)

_FILL_INSTRUCTION_RASTER = (
    "너는 제안서 슬라이드의 **장식용 비주얼**을 {fmt_up} 이미지로 만드는 아트 디렉터다.\n"
    "규칙(엄수):\n"
    "1) **내장 image generation 도구를 사용하라. 스크립트 드로잉(System.Drawing, PIL, matplotlib 등) 금지.**\n"
    "2) 결과 이미지를 **{fmt_up}** 포맷으로 [저장 경로]에 파일로 저장하라. 다른 출력은 저장한 경로 한 줄만.\n"
    "   (사진풍·풀블리드 배경은 jpg 가 용량상 유리하다 — 지정된 포맷을 그대로 지켜라.)\n"
    "3) **이미지 안에 문자(텍스트) 금지** — 슬라이드 본문을 재생하지 말 것(SSOT). " + _NO_EMOJI + "\n"
    "4) 팔레트 기조(스킨 토큰): {palette}.\n"
    "5) 연출(treatment)을 반영: 무드=어둡게·흐릿·저대비 / 개념=밝고 선명한 다이어그램형.\n"
)


def _palette_text(palette: "dict | str | None") -> str:
    if isinstance(palette, str) and palette.strip():
        return palette.strip()
    if isinstance(palette, dict) and palette:
        parts = [f"{k} {v}" for k, v in palette.items() if v]
        if parts:
            return " · ".join(parts)
    return _DEFAULT_PALETTE


def _slot_format(slot: dict) -> str:
    fmt = str((slot or {}).get("format", "")).lower().lstrip(".")
    return fmt if fmt in _GEN_FORMATS else "svg"


def _is_raster(fmt: str) -> bool:
    return fmt in _RASTER_FORMATS


def build_fill_prompt(slot: dict, target_path: "str | Path | None" = None,
                      palette: "dict | str | None" = None) -> str:
    role = slot.get("role", "conceptual")
    fmt = _slot_format(slot)
    raster = _is_raster(fmt)
    subject = str(slot.get("prompt", "")).strip() or "추상 개념 비주얼"
    treatment = str(slot.get("treatment", "")).strip()
    is_bg = str((slot or {}).get("layer", "")).lower() == "background"
    pal = _palette_text(palette)
    if is_bg:
        mode = ("배경(background): 텍스트가 위에 올라갈 풀블리드 배경 — 중앙·하단(제목/메시지)은 "
                "저대비·여백감 있게, **상단(메타·eyebrow 정보영역)도 저대비로 비워 둔다**(가독성 확보)")
    elif role == "mood":
        mode = "무드(mood): 어두운 배경, 흐릿·저대비, 분위기"
    else:
        mode = "개념(conceptual): 밝은 배경, 선명한 개념 다이어그램/도형"
    base = (_FILL_INSTRUCTION_RASTER.format(fmt_up=fmt.upper(), palette=pal) if raster
            else _FILL_INSTRUCTION_SVG.format(palette=pal))
    lines = [base, f"\n[역할] {mode}", f"[주제] {subject}"]
    if treatment:
        lines.append(f"[연출] {treatment}")
    if raster:
        if target_path is not None:
            lines.append(f"[저장 경로] {target_path}")
        lines.append(f"\n이제 {fmt.upper()} 파일을 [저장 경로]에 저장하고 경로만 출력하라.")
    else:
        lines.append("\n이제 <svg>만 출력하라.")
    return "\n".join(lines)


def fill_images(overrides: dict, run_dir: "str | Path", *, tier: int,
                runner: "Runner | None" = None,
                allow_generate: "bool | None" = None,
                palette: "dict | str | None" = None) -> dict:
    report = {"generated": [], "cached": [], "skipped_evidence": [],
              "skipped_no_prompt": [], "degraded": []}
    can_generate = (tier >= 2) if allow_generate is None else bool(allow_generate)
    slides = (overrides or {}).get("slides") or {}
    for key, ov in slides.items():
        if not isinstance(ov, dict):
            continue
        for slot in ov.get("image_slots") or []:
            if not isinstance(slot, dict):
                continue
            sid = f"slide{key}:{slot.get('id', 'slot')}"
            role = slot.get("role", "conceptual")
            if role not in _GENERATABLE:
                report["degraded"].append(sid)
                continue
            fmt = _slot_format(slot)
            path = slot_asset_path(run_dir, key, slot.get("id", "slot"), fmt=fmt)
            if path.exists():
                report["cached"].append(sid)
                continue


            if not str(slot.get("prompt", "")).strip():
                report["skipped_no_prompt"].append(sid)
                continue
            if not can_generate or runner is None:
                report["degraded"].append(sid)
                continue
            meta = {"slot": sid, "role": role, "format": fmt, "target_path": str(path)}
            if _is_raster(fmt):
                path.parent.mkdir(parents=True, exist_ok=True)
                runner(build_fill_prompt(slot, target_path=path, palette=palette), meta)

                if path.exists() and path.stat().st_size > 0:
                    report["generated"].append(sid)
                    slot["generated"] = True
                else:
                    report["degraded"].append(sid)
                continue
            out = runner(build_fill_prompt(slot, palette=palette), meta)
            svg = extract_svg(out or "")
            if not svg:
                report["degraded"].append(sid)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(svg, encoding="utf-8")
            report["generated"].append(sid)
            slot["generated"] = True
    return report


def compute_image_provenance(overrides: dict, run_dir: "str | Path | None" = None) -> dict:
    counts = {
        "total": 0, "generated": 0, "generated_evidence": 0,
        "generated_evidence_unresolved": 0, "web_sample": 0, "web_sample_sourced": 0,
        "real_asset": 0, "placeholder": 0,
    }
    slides = (overrides or {}).get("slides") or {}
    for key, ov in slides.items():
        if not isinstance(ov, dict):
            continue
        for slot in ov.get("image_slots") or []:
            if not isinstance(slot, dict):
                continue
            counts["total"] += 1
            role = slot.get("role", "conceptual")
            generated = bool(slot.get("generated"))
            if generated:
                counts["generated"] += 1
                if role == "evidence":
                    counts["generated_evidence"] += 1
                    if not slot.get("generated_resolved"):
                        counts["generated_evidence_unresolved"] += 1

            route = str(slot.get("source_route") or "").strip()
            has_url = bool(str(slot.get("source_url") or "").strip())
            if route == "web_sample" or (not route and has_url):
                counts["web_sample"] += 1
                if has_url:
                    counts["web_sample_sourced"] += 1

            if generated:
                continue
            has_asset = False
            if run_dir is not None:
                p, _src = _find_slot_asset(slot, key, run_dir)
                has_asset = p is not None
            elif str(slot.get("path") or "").strip():
                has_asset = True
            if has_asset:
                counts["real_asset"] += 1
            elif run_dir is not None:
                counts["placeholder"] += 1
    return counts
