#!/usr/bin/env python3
from __future__ import annotations

import colorsys
import json
import math
import re
from pathlib import Path
from typing import Any, Callable

import background_plan
import look

NEAR = 45
SAME = 12
_HEX6 = re.compile(r"(?<!&)#([0-9A-Fa-f]{6})(?![0-9A-Fa-f])")
_HEX3 = re.compile(r"(?<=[:,(\s])#([0-9A-Fa-f]{3})(?=\s*[;,)!}])")
_RGB = re.compile(r"(rgba?\(\s*)(\d{1,3})(\s*,\s*)(\d{1,3})(\s*,\s*)(\d{1,3})")


def _hls(hx: str) -> tuple:
    h, l, s = colorsys.rgb_to_hls(*[int(hx[i:i + 2], 16) / 255 for i in (0, 2, 4)])
    return h * 360, l, s


def _chroma(hx: str) -> int:
    v = [int(hx[i:i + 2], 16) for i in (0, 2, 4)]
    return max(v) - min(v)


def _lum(hx: str) -> float:
    v = [int(hx[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    v = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in v]
    return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]


def _gap(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def _paint(hue: float, sat: float, lum: float) -> str:
    lo, hi, out = 0.0, 1.0, "000000"
    for _ in range(20):
        mid = (lo + hi) / 2
        out = "%02X%02X%02X" % tuple(round(c * 255) for c in colorsys.hls_to_rgb((hue % 360) / 360, mid, min(1, sat)))
        lo, hi = (mid, hi) if _lum(out) < lum else (lo, mid)
    return out


def _main(colors: list[str]) -> "tuple[float, float] | None":
    cs = [(*_hls(c), _chroma(c)) for c in colors if _chroma(c) >= 24]
    if not cs:
        return None
    best = max(cs, key=lambda c: sum(o[3] for o in cs if _gap(o[0], c[0]) <= NEAR))
    grp = [c for c in cs if _gap(c[0], best[0]) <= NEAR]
    x = sum(math.cos(math.radians(c[0])) * c[3] for c in grp)
    y = sum(math.sin(math.radians(c[0])) * c[3] for c in grp)
    return math.degrees(math.atan2(y, x)) % 360, sum(c[2] * c[3] for c in grp) / sum(c[3] for c in grp)


def _hx(v: Any) -> str:
    return str(v or "").lstrip("#").upper()


def _pal_colors(pal: dict, keys: tuple) -> list[str]:
    return [_hx(c) for k in keys for c in (pal.get(k) if isinstance(pal.get(k), list) else [pal.get(k)])
            if re.fullmatch(r"[0-9A-F]{6}", _hx(c))]


def plan_main(plan: "dict | None") -> "tuple[float, float] | None":
    pals = [p for p in ((plan or {}).get("palettes") or {}).values() if isinstance(p, dict)]
    return _main([c for p in pals for c in _pal_colors(p, ("band",))]) \
        or _main([c for p in pals for c in _pal_colors(p, ("base", "title", "ink_deep", "accent", "line_strong"))])


def mapper(main: "tuple[float, float] | None", key: str) -> "Callable[[str], str] | None":
    key = _hx(key)
    if not main or not re.fullmatch(r"[0-9A-F]{6}", key):
        return None
    kh, _l, ks = _hls(key)
    gray = _chroma(key) < 14
    ratio = 0.0 if gray else min(1.25, ks / max(.05, main[1]))
    if _gap(main[0], kh) <= SAME and ratio >= .5:
        return None

    def go(hx: str) -> str:
        h, _, s = _hls(hx)
        if _chroma(hx) < 4 or _gap(h, main[0]) > NEAR:
            return hx
        return _paint(kh, s * ratio, _lum(hx))
    return go


def css_text(text: str, fn: "Callable[[str], str] | None") -> str:
    if not fn or not text:
        return text
    text = _HEX6.sub(lambda m: "#" + fn(m[1].upper()), text)
    text = _HEX3.sub(lambda m: (lambda six: m[0] if fn(six) == six else "#" + fn(six))("".join(c * 2 for c in m[1]).upper()), text)

    def rgb(m):
        v = [int(m[i]) for i in (2, 4, 6)]
        if max(v) > 255:
            return m[0]
        n = fn("%02X%02X%02X" % tuple(v))
        a = [int(n[i:i + 2], 16) for i in (0, 2, 4)]
        return f"{m[1]}{a[0]}{m[3]}{a[1]}{m[5]}{a[2]}"
    return _RGB.sub(rgb, text)


def _imaged(plan: dict) -> set:
    return {p for sh in (plan.get("shapes") or {}).values() if isinstance(sh, dict) for p in (sh.get("images") or {})}


def _legible(hx: str, on: list[str]) -> str:
    worst = lambda c: min(background_plan.contrast(c, b) for b in on)
    if not on or worst(hx) >= 2.5:
        return hx
    to = "#FFFFFF" if sum(_lum(b) for b in on) / len(on) < .4 else "#000000"
    for i in range(1, 11):
        c = look._mix("#" + hx, to, i / 10).lstrip("#")
        if worst(c) >= 2.5:
            return c
    return hx


def apply_plan(plan: dict, key: "str | None", scope: "str | None", point: "str | None") -> dict:
    main = plan_main(plan)
    fn = mapper(main, key) if key and scope == "all" else None
    if not fn and not point:
        return plan
    shapes = [s for s in (plan.get("shapes") or {}).values() if isinstance(s, dict)]
    dark = {str(n) for s in shapes if s.get("kind") == "dark" for n in background_plan.parse_slides(s.get("slides"))}
    skip = _imaged(plan)
    pals = {}
    for name, pal in (plan.get("palettes") or {}).items():
        if not isinstance(pal, dict) or name in skip:
            pals[name] = pal
            continue
        new = dict(pal)
        if fn:
            for k, v in pal.items():
                if k in ("reason", "slides"):
                    continue
                if isinstance(v, list):
                    new[k] = [fn(_hx(c)) if re.fullmatch(r"[0-9A-F]{6}", _hx(c)) else c for c in v]
                elif re.fullmatch(r"[0-9A-F]{6}", _hx(v)):
                    new[k] = fn(_hx(v))
        if point and main:
            on_dark = bool(dark & {str(n) for n in background_plan.parse_slides(pal.get("slides"))})
            on = _pal_colors(new, ("band",)) if on_dark else _pal_colors(new, ("base",))
            for k in ("accent", "line_strong"):
                c = _hx(pal.get(k))
                if not re.fullmatch(r"[0-9A-F]{6}", c):
                    continue
                off = _chroma(c) >= 24 and _gap(_hls(c)[0], main[0]) > NEAR
                if point == "none":
                    if off:
                        kh, _l, ks = _hls(_hx(key)) if key and scope == "all" else (main[0], 0, main[1])
                        new[k] = _paint(kh, ks, _lum(c))
                elif off or on_dark:
                    new[k] = _legible(_hx(point), on)
        pals[name] = new
    return {**plan, "palettes": pals}


def _raw_plan(run: Path) -> "dict | None":
    try:
        d = json.loads((Path(run) / "design_contract.json").read_text(encoding="utf-8"))
        return (d.get("chrome_contract") or {}).get(background_plan.PLAN_KEY)
    except (OSError, ValueError, AttributeError):
        return None


def choice(run: Path) -> dict:
    d = look.load(Path(run)) or {}
    return {"key": d.get("key"), "scope": d.get("scope") if d.get("key") else None, "point": d.get("point")}


def for_css(run: Path, text: str) -> "Callable[[str], str] | None":
    c = choice(run)
    if c["scope"] != "all":
        return None
    main = plan_main(_raw_plan(run)) or _main([m.upper() for m in _HEX6.findall(text)])
    return mapper(main, c["key"])


_COLOR_WORD = re.compile(r"#[0-9A-Fa-f]{6}\b|[가-힣]*(?:남색|파랑|파란|푸른|하늘색|초록|녹색|청록|빨강|빨간|붉은|주황|노랑|노란|보라|자주|갈색|분홍|회색|베이지)|네이비|블루|그린|레드|오렌지|옐로|퍼플|브라운|핑크|틸|민트|navy|blue|green|red|orange|purple", re.I)


def note(run: Path, look_text: str = "") -> str:
    if not _COLOR_WORD.search(look_text or ""):
        return ""
    c = choice(run)
    main = plan_main(_raw_plan(run))
    if c["scope"] != "all" or not mapper(main, c["key"] or ""):
        return ""
    return f" - 메인 색은 {c['key']} 계열이다(사람이 정함): 위 설명의 메인 색 이름·색 코드는 이 색으로 읽는다"


def status(run: Path) -> dict:
    plan = _raw_plan(run)
    main = plan_main(plan)
    c = choice(run)
    pals = [p for p in ((plan or {}).get("palettes") or {}).values() if isinstance(p, dict)]
    pts = [x for p in pals for x in _pal_colors(p, ("accent",))
           if main and _chroma(x) >= 24 and _gap(_hls(x)[0], main[0]) > NEAR]
    names = _imaged(plan or {})
    images = [n for n, s in ((plan or {}).get("shapes") or {}).items() if isinstance(s, dict) and set(s.get("images") or {}) & names]
    bands = [x for p in pals for x in _pal_colors(p, ("band",)) if main and _gap(_hls(x)[0], main[0]) <= NEAR]
    state = ("none" if not main else "accent" if c["scope"] != "all" else
             "moved" if mapper(main, c["key"] or "") else "same")
    return {"theme": bool(main), "main": "#" + max(bands, key=_chroma) if bands else None,
            "point": "#" + max(pts, key=pts.count) if pts else None, "images": images, "state": state}
