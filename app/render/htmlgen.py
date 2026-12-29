# -*- coding: utf-8 -*-
from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path
from typing import Any, Callable


def _image_slots_mod():
    try:
        from . import image_slots
    except ImportError:
        import image_slots
    return image_slots


def _compose_mod():
    try:
        from . import compose
    except ImportError:
        import compose
    return compose

ROOT = Path(__file__).resolve().parents[2]
PACKS = ROOT / "packs"
PACKS_EXCLUDED = ROOT / "packs_excluded"
SKINS = ROOT / "skins"


def _pack_dir(name: str) -> Path:
    base = PACKS / str(name)
    return base if base.is_dir() else PACKS_EXCLUDED / str(name)


try:
    from .text_coerce import as_text as _as_text, records as _coerced
except ImportError:
    from text_coerce import as_text as _as_text, records as _coerced


def _esc(x: Any) -> str:
    return html.escape(_as_text(x))


_ENUM_MARKER_RE = re.compile(r'^\s*(?:[①-⑳]️?|\(\d{1,2}\)|\d{1,2}[.)])\s*')


def _strip_enum_marker(s: Any) -> str:
    return _ENUM_MARKER_RE.sub("", str(s if s is not None else ""), count=1).lstrip()


TITLE_LEN_MD = 24
TITLE_LEN_SM = 40

_TITLE_FIT_CSS = """
    .slide__title.title--md { font-size: calc(var(--type-section) * .78); }
    .slide__title.title--sm { font-size: calc(var(--type-section) * .6); }
    .cover .slide__title.title--md { font-size: calc(var(--type-title) * .78); }
    .cover .slide__title.title--sm { font-size: calc(var(--type-title) * .6); }
"""


def _title_fit_class(title: Any) -> str:
    n = len(str(title or ""))
    if n > TITLE_LEN_SM:
        return " title--sm"
    if n > TITLE_LEN_MD:
        return " title--md"
    return ""


def _effective_title(slide: dict) -> str:
    t = slide.get("title")
    if t:
        return str(t)
    fields = slide.get("fields") or {}
    return str(fields.get("project_title") or "")


def _load(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


_EXAMPLE_CSS = """
    .example-badge { position: absolute; top: 2.2vh; left: 4vw; z-index: 5;
              background: #fff3cd; color: #7a5b00; border: 1px solid #e0b400; border-radius: 4px;
              padding: .2em .6em; font-size: var(--type-caption); font-weight: 700; letter-spacing: .04em; }
    .example-watermark { position: absolute; top: 50%; left: 50%; z-index: 0; pointer-events: none;
              white-space: nowrap;
              font-size: 8vw; font-weight: 800; color: rgba(224,180,0,.10);
              transform: translate(-50%, -50%) rotate(-18deg); letter-spacing: .1em; }"""


_BRAND_CSS = """
    .slide__brand { position: absolute; display: flex; align-items: center; gap: .5em; z-index: 5; }
    .slide__brand img { height: 3.2vh; width: auto; display: block; }
    .slide__brand span { font-size: var(--type-footer); }
    .slide__brand--proposer { left: 4vw; bottom: 3vh; color: var(--muted); }
    .slide__brand--client { left: 50%; bottom: 3vh; transform: translateX(-50%); color: rgba(255,255,255,.85); }
    .slide__brand--client img { height: 4vh; }"""


def _css_vars(tokens: dict) -> str:
    lines = []
    for k, v in (tokens.get("colors") or {}).items():
        lines.append(f"--c-{k.replace('_','-')}: #{v.lstrip('#')};")
    fonts = tokens.get("fonts") or {}
    fam = fonts.get("family", "Pretendard")
    lines.append(f'--font-family: "{fam}";')
    for k, v in (fonts.get("sizes") or {}).items():
        lines.append(f"--type-{k}: {v}pt;")
    return "\n      ".join(lines)


def _base_css(tokens: dict) -> str:

    colors = tokens.get("colors") or {}
    primary = "navy" if "navy" in colors else (next(iter(colors), "navy"))
    accent = "orange" if "orange" in colors else primary
    return f"""
    :root {{
      {_css_vars(tokens)}
      --primary: var(--c-{primary.replace('_','-')});
      --accent: var(--c-{accent.replace('_','-')}, var(--primary));
      --ink: var(--c-black, #111);
      --paper: var(--c-white, #fff);
      --muted: var(--c-gray-text, #595959);
      --line: var(--c-gray-line, #d5d5d5);
      /* B4 시맨틱 토큰(폴백 안전 — 미정의 스킨은 기존 값으로 degrade):
         --conclude=결론/리스크 강조(orange_deep 제한 배선) · --label=카드/KPI 라벨·서브헤더 */
      --conclude: var(--c-orange-deep, var(--accent));
      --label: var(--type-label, var(--type-small));
    }}
    * {{ box-sizing: border-box; }}
    html {{ scroll-snap-type: y mandatory; scroll-behavior: smooth; }}
    body {{
      margin: 0; color: var(--ink);
      font-family: var(--font-family), "Noto Sans KR", "Apple SD Gothic Neo", "Malgun Gothic", system-ui, sans-serif;
      background: #0d1f3a;
    }}
    .slide {{
      position: relative; width: 100vw; height: 100vh;
      scroll-snap-align: start; overflow: hidden;
      display: flex; flex-direction: column;
      padding: 5vh 6vw; background: var(--paper);
    }}
    .slide__bar {{ position: absolute; top: 0; left: 0; width: 36vw; height: .7vh; background: var(--accent); }}
    .slide__eyebrow {{ color: var(--accent); font-weight: 700; font-size: var(--type-small); letter-spacing: .04em; }}
    .slide__title {{ font-size: var(--type-section); font-weight: 800; color: var(--primary); margin: .3em 0 .1em; }}
    .slide__msg {{ font-size: var(--type-body); color: var(--muted); margin-bottom: 1em; }}
    .slide__body {{ font-size: var(--type-body); line-height: 1.6; }}
    .slide__body li {{ margin: .35em 0; }}
    .pagenum {{ position: absolute; right: 4vw; bottom: 3vh; color: var(--muted); font-size: var(--type-footer); }}
    /* 우측 상단 메타 라인(상단 크롬) — 팩 무관 기본 배치. 팩이 세부 조정. */
    .slide__meta {{ position: absolute; top: 2.2vh; right: 4vw; white-space: nowrap;
                    color: var(--muted); font-size: var(--type-caption); letter-spacing: .05em; }}
    .review {{ margin-top: auto; background: #fff4f4; border-left: 4px solid var(--c-red, #c00);
              padding: .6em .9em; font-size: var(--type-small); color: #a00; border-radius: 4px; }}
    .review b {{ color: #c00; }}
    /* 표지 */
    .cover {{ justify-content: center; background:
      linear-gradient(135deg, var(--c-section-cover, #1f3864), var(--primary)); color: #fff; }}
    .cover .slide__title {{ color: #fff; font-size: var(--type-title); }}
    .cover .slide__msg {{ color: #d6dce5; }}
    .cover.statement {{ align-items: center; text-align: center; }}
    .statement .st-text {{ font-size: calc(var(--type-title) * .82); font-weight: 800; line-height: 1.35; color: #fff;
      max-width: 82%; margin: 0 auto; word-break: keep-all; }}
    .statement .st-rule {{ width: 72px; height: 4px; background: rgba(255,255,255,.55); margin: 28px auto 0; border-radius: 2px; }}
    /* 카드 그리드 */
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(0,1fr)); gap: 1.2vw; margin-top: .6em; }}
    .card {{ border: 1px solid var(--line); border-radius: 8px; padding: 1em; background: #fafafa; }}
    .card h4 {{ margin: 0 0 .4em; color: var(--accent); font-size: var(--label); }}   /* B4: 카드 라벨 = label(14pt) */
    /* 데이터 장표 */
    .data {{ display: grid; grid-template-columns: 1.1fr 1fr; gap: 3vw; align-items: center; flex: 1; margin-top: .4em; }}
    .data .metric {{ color: var(--muted); font-size: var(--label); font-weight: 700; letter-spacing: .03em; margin-bottom: .3em; }}   /* B4: KPI 지표 라벨 = label */
    .bars {{ display: flex; gap: 4vw; align-items: flex-end; height: 44vh; padding: 0 2vw; border-bottom: 2px solid var(--line); }}
    .bar {{ flex: 1; max-width: 14vw; display: flex; flex-direction: column; justify-content: flex-end; text-align: center; align-self: stretch; }}
    .bar .val {{ font-size: 2.4vw; font-weight: 800; color: var(--primary); margin-bottom: .15em; }}
    .bar .fill {{ background: linear-gradient(var(--accent), color-mix(in srgb, var(--accent) 65%, var(--paper)));
                  border-radius: 8px 8px 0 0; min-height: 8px; }}
    .bar:first-child .fill {{ background: var(--c-gray-line, #ccc); }}
    .bar .lab {{ margin-top: .5em; font-size: var(--type-body); font-weight: 600; }}
    .interp {{ list-style: none; padding: 0; margin: 0; }}
    .interp li {{ border-left: 4px solid var(--accent); padding: .3em 0 .3em .8em; margin: .7em 0; }}
    /* 우선순위 매트릭스 */
    .matrix {{ display: grid; grid-template-columns: auto 1fr; gap: .5em; flex: 1; margin-top: .4em; }}
    .ytitle {{ writing-mode: vertical-rl; transform: rotate(180deg); text-align: center; color: var(--accent); font-weight: 700; }}
    .mgrid {{ display: grid; grid-template-columns: repeat(3, 1fr); grid-template-rows: repeat(3, 1fr); gap: .5em; }}
    .mcell {{ border: 1px dashed var(--line); border-radius: 8px; padding: .6em; display: flex; flex-wrap: wrap;
              gap: .4em; align-content: flex-start; }}
    .mcell.hot {{ background: color-mix(in srgb, var(--accent) 12%, var(--paper)); border-style: solid; border-color: var(--accent); }}
    .chip {{ background: var(--primary); color: #fff; border-radius: 999px; padding: .25em .7em; font-size: var(--type-caption, var(--type-small)); height: fit-content; }}
    .xtitle {{ grid-column: 2; text-align: center; color: var(--accent); font-weight: 700; margin-top: .2em; }}
    .axlab {{ display: flex; justify-content: space-around; color: var(--muted); font-size: var(--type-small); margin-top: .2em; }}
    /* 대비 */
    .twocol {{ display: grid; grid-template-columns: 1fr auto 1fr; gap: 1.5vw; align-items: center; margin-top: 1em; }}
    .twocol .col {{ border: 1px solid var(--line); border-radius: 8px; padding: 1em; }}
    .twocol .arrow {{ font-size: 3vw; color: var(--accent); }}
    /* 퍼널(전환 단계) — SVG 다이어그램 렌더러 */
    .funnel-layout {{ display: flex; flex-direction: column; gap: .8em; flex: 1; margin-top: .4em; min-height: 0; }}
    .funnel-svg {{ width: 100%; height: 20vh; flex: none; }}   /* flex 컬럼서 height:auto SVG가 0으로 붕괴 → 명시 height(viewBox+meet가 비율 유지) */
    .funnel-svg .fn-lab {{ fill: #fff; font-weight: 800; font-size: 26px; }}
    .funnel-svg .fn-metric {{ fill: #fff; opacity: .85; font-size: 15px; font-weight: 600; }}
    .funnel-details {{ list-style: none; padding: 0; margin: 0; display: grid; gap: .45em; }}
    .funnel-details li {{ border-left: 4px solid var(--accent); padding: .25em 0 .25em .8em; line-height: 1.5; }}
    .funnel-details b {{ color: var(--primary); }}
    .funnel-loop {{ border: 1px dashed var(--accent); border-radius: 8px; padding: .5em .8em; color: var(--conclude); font-weight: 700; }}
    /* 조직도 — SVG 계층 다이어그램 */
    .org-layout {{ display: flex; flex-direction: column; gap: .7em; flex: 1; margin-top: .4em; min-height: 0; }}
    .org-svg {{ width: 100%; height: auto; max-height: 34vh; }}
    .org-svg .org-top {{ fill: var(--primary); }}
    .org-svg .org-node {{ fill: var(--accent); }}
    .org-svg .org-line {{ stroke: var(--line); stroke-width: 2; fill: none; }}
    .org-svg .org-lab {{ fill: #fff; font-weight: 700; font-size: 22px; }}
    .org-svg .org-lab--top {{ font-size: 24px; font-weight: 800; }}
    .org-details {{ list-style: none; padding: 0; margin: 0; display: grid; gap: .4em; }}
    .org-details li {{ border-left: 4px solid var(--accent); padding: .2em 0 .2em .8em; line-height: 1.5; }}
    .org-details b {{ color: var(--primary); }}
    /* 케이스(사례) 카드 */
    .case-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(0,1fr)); gap: 1em; margin-top: .6em; flex: 1; align-content: start; }}
    .case-card {{ display: flex; gap: .7em; align-items: flex-start; border: 1px solid var(--line);
                  border-left: 5px solid var(--accent); border-radius: 8px; padding: 1em; background: #fafafa; line-height: 1.55; }}
    .case-mark {{ color: var(--accent); font-weight: 900; font-size: 1.3em; line-height: 1; }}
    .case-txt b {{ color: var(--primary); }}
    /* 정량 목표/지표 그리드 */
    .target-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(0,1fr)); gap: 1em; margin-top: .6em; flex: 1; align-content: start; }}
    .target-card {{ border: 1px solid var(--line); border-top: 4px solid var(--accent); border-radius: 8px; padding: 1em; background: #fff; }}
    .target-lab {{ color: var(--muted); font-size: var(--type-label); font-weight: 700; margin-bottom: .35em; }}
    .target-val {{ color: var(--primary); font-weight: 800; font-size: calc(var(--type-body) * 1.12); line-height: 1.4; }}
    /* 구 하우스 팩 전용 콘텐츠 위계 CSS는 별도 렌더러 플러그인 모듈로 이관(2026-07-12, W21-0 §7.5 — 하우스 스타일은 플러그인 소유) */
    /* 근거 이미지 보드 */
    .ib-grid {{ display: grid; gap: 1em; flex: 1; min-height: 0; margin-top: .5em; }}
    .ib-grid.ib-n1 {{ grid-template-columns: 1fr; }}
    .ib-grid.ib-n2, .ib-grid.ib-n4 {{ grid-template-columns: 1fr 1fr; }}
    .ib-grid.ib-n3 {{ grid-template-columns: 1fr 1fr 1fr; }}
    .ib-cell {{ margin: 0; display: flex; flex-direction: column; min-height: 0; }}
    .ib-cell img {{ width: 100%; flex: 1; min-height: 0; object-fit: contain; border: 1px solid var(--line); border-radius: 6px; background: #fff; }}
    .ib-cell figcaption {{ color: var(--muted); font-size: var(--type-small); margin-top: .35em; }}
    .ib-take {{ margin-top: .6em; font-weight: 700; color: var(--primary); }}
    .dump {{ white-space: pre-wrap; font-size: var(--type-small); color: var(--muted); }}
    .navhint {{ position: fixed; left: 1vw; bottom: 1vh; color: #8aa; font-size: 10px; z-index: 9; }}

    """


def _frame(inner: str, *, n: int, total: int, slide: dict, cls: str = "", meta: str = "",
           override: "dict | None" = None, slots_html: str = "", brand_html: str = "") -> str:


    review = ""

    example_el = ""
    if slide.get("example"):
        example_el = ('<div class="example-badge">⚠ 예시 데이터</div>'
                      '<div class="example-watermark">예시 데이터</div>')

    meta_el = f'<div class="slide__meta">{meta}</div>' if meta else ""


    ov = override or {}
    extra_cls = f' {_esc(ov.get("class", ""))}' if ov.get("class") else ""
    append_html = ov.get("append_html", "") or ""

    return (f'<section id="slide-{n}" class="slide {cls}{extra_cls}"><div class="slide__bar"></div>{example_el}{meta_el}'
            f'{inner}{append_html}{slots_html}{review}{brand_html}<div class="pagenum">{n:02d} / {total:02d}</div></section>')


def _head(slide: dict, claim: Any = None) -> str:
    eye = _esc(slide.get("role", ""))
    title_raw = slide.get("title", "")
    title = _esc(title_raw)
    fit_cls = _title_fit_class(title_raw)
    raw_msg = slide.get("key_message", "") or ""
    dup = claim is not None and str(claim).strip() == str(raw_msg).strip()
    msg = _esc(raw_msg)
    return (f'<div class="slide__eyebrow">{eye}</div>'
            f'<h2 class="slide__title{fit_cls}">{title}</h2>'
            + (f'<div class="slide__msg">{msg}</div>' if raw_msg and not dup else ""))


def r_cover(slide, f):
    title_raw = slide.get("title") or f.get("project_title", "")
    return (f'<div class="slide__eyebrow">{_esc(f.get("visual_subject",""))}</div>'
            f'<h1 class="slide__title{_title_fit_class(title_raw)}">{_esc(title_raw)}</h1>'
            f'<div class="slide__msg">{_esc(slide.get("key_message") or f.get("concept_message",""))}</div>'

            + ("".join(f'<div class="slide__info">{_esc(x)}</div>' for x in _body(slide)
                       if str(x).strip() and str(x).strip() not in (str(title_raw).strip(), str(slide.get("key_message") or "").strip()))))


def _body(slide):
    return slide.get("body") or []


def r_problem(slide, f):
    subs_src = f.get("sub_questions") or _body(slide)
    subs = "".join(f"<li>{_esc(q)}</li>" for q in subs_src)
    core_raw = f.get("core_question") or slide.get("key_message", "")
    core = _esc(core_raw)
    return _head(slide, core_raw) + (
        f'<div class="slide__body problem-layout">'
        f'<p class="problem-layout__claim">{core}</p>'
        f'<ul class="problem-layout__questions">{subs}</ul></div>'
    )


def r_summary(slide, f):
    pts = f.get("supporting_points") or _body(slide)

    cards = "".join(f'<div class="card"><h4>{i+1}</h4>{_esc(_strip_enum_marker(p))}</div>' for i, p in enumerate(pts))
    claim_raw = f.get("main_claim") or slide.get("key_message", "")
    claim = _esc(claim_raw)
    return _head(slide, claim_raw) + (
        f'<div class="slide__body summary-layout">'
        f'<p class="summary-layout__claim"><b>{claim}</b></p>'
        f'<div class="cards">{cards}</div></div>'
    )


def r_pillars(slide, f):
    pillars = f.get("pillars") or _body(slide)
    lines = f.get("one_line_per_pillar", [])
    cards = "".join(f'<div class="card"><h4>{_esc(p)}</h4>{_esc(lines[i] if i < len(lines) else "")}</div>' for i, p in enumerate(pillars))
    return _head(slide) + f'<div class="cards">{cards}</div>'


def _body_fallback(slide):
    items = "".join(f"<li>{_esc(b)}</li>" for b in _body(slide))
    return f'<div class="slide__body"><ul>{items}</ul></div>' if items else ""


def r_content(slide, f):
    return _head(slide) + _body_fallback(slide)


def r_data(slide, f):
    comp = f.get("comparison", [])


    vals = [c.get("value", 0) for c in comp] or [1]
    mx = max(vals) or 1
    bars = "".join(
        f'<div class="bar"><div class="val">{_esc(c.get("value",""))}</div>'
        f'<div class="fill" style="height:{int(92*c.get("value",0)/mx)}%"></div>'
        f'<div class="lab">{_esc(c.get("label",""))}</div></div>'
        for c in comp)
    interp = "".join(f"<li>{_esc(x)}</li>" for x in (f.get("interpretation") or _body(slide)))
    metric = _esc(f.get("metric", ""))
    if not comp:
        return _head(slide) + f'<div class="slide__body data-panel--text"><ul class="interp">{interp}</ul></div>'
    return _head(slide) + (
        f'<div class="data data-panel">'
        f'<div><div class="metric data-panel__caption">지표 · {metric}</div><div class="bars">{bars}</div></div>'
        f'<ul class="interp">{interp}</ul></div>')


def r_matrix(slide, f):
    if not f.get("items"):
        return _head(slide) + _body_fallback(slide)
    xa, ya = _esc(f.get("x_axis", "")), _esc(f.get("y_axis", ""))
    bands = ["low", "mid", "high"]
    cells: dict[tuple, list] = {}
    for it in f.get("items", []):
        cells.setdefault((it.get("y_band"), it.get("x_band")), []).append(it.get("name"))
    grid = ""
    for yb in ["high", "mid", "low"]:
        for xb in bands:
            names = cells.get((yb, xb), [])
            chips = "".join(f'<span class="chip">{_esc(n)}</span>' for n in names)
            hot = " hot" if (yb == "high" and xb == "low") else ""
            grid += f'<div class="mcell{hot}">{chips}</div>'
    return _head(slide) + (
        f'<div class="matrix"><div class="ytitle">{ya} ↑</div>'
        f'<div><div class="mgrid">{grid}</div>'
        f'<div class="axlab"><span>{xa} 낮음</span><span>높음 →</span></div></div></div>')


def r_contrast(slide, f):
    if not (f.get("as_is") or f.get("to_be")):

        return _head(slide) + (_targets_grid(_body(slide)) or _body_fallback(slide))
    def side(v):
        if isinstance(v, (list, tuple)):
            items = "".join(f"<li>{_esc(x)}</li>" for x in v if str(x).strip())
            return f"<ul>{items}</ul>"
        return f"<div>{_esc(v or '')}</div>"
    return _head(slide) + (f'<div class="twocol"><div class="col"><b>AS-IS</b>{side(f.get("as_is"))}</div>'
            f'<div class="arrow">→</div><div class="col"><b>TO-BE</b>{side(f.get("to_be"))}</div></div>'
            f'<p class="slide__msg">{_esc(f.get("transition_message",""))}</p>')


def _parse_funnel_body(body) -> list[dict]:
    stages = []
    for b in body or []:
        b = str(b)
        head, sep, rest = b.partition(":")
        if not sep:
            head, sep, rest = b.partition("：")
        if sep and "구간" in head:
            label = head.replace("구간", "").strip(" ·-—")
            if label:
                stages.append({"label": label, "detail": rest.strip()})
    return stages


def r_funnel(slide, f):
    stages = f.get("stages") or _parse_funnel_body(_body(slide))
    stages = [s for s in stages if isinstance(s, dict) and (s.get("label") or s.get("detail"))]
    if not stages:
        return r_content(slide, f)
    n = len(stages)
    W, H, gap, tip = 1000.0, 260.0, 12.0, 26.0
    seg_w = (W - gap * (n - 1)) / n
    if any(_em(_as_text(s.get(k, ""))) * px > seg_w - 2 * tip for s in stages for k, px in (("label", 26), ("metric", 15))):
        return r_content({**slide, "body": _body(slide) or [": ".join(x for x in (_as_text(s.get("label", "")), _as_text(s.get("detail", ""))) if x)
                                                            for s in stages]}, f)
    h_max, h_min = 210.0, 120.0
    parts = []
    for i, st in enumerate(stages):
        x = i * (seg_w + gap)
        frac = (i / (n - 1)) if n > 1 else 0.0
        h = h_max - (h_max - h_min) * frac
        y = (H - h) / 2
        notch = tip if i > 0 else 0.0
        pts = (f"{x:.0f},{y:.0f} {x + seg_w - tip:.0f},{y:.0f} {x + seg_w:.0f},{H/2:.0f} "
               f"{x + seg_w - tip:.0f},{y + h:.0f} {x:.0f},{y + h:.0f} {x + notch:.0f},{H/2:.0f}")
        pct = 100 - int(45 * frac)
        fill = f"color-mix(in srgb, var(--accent) {pct}%, var(--primary))"
        cx = x + (seg_w + notch - tip) / 2
        label = _esc(st.get("label", ""))
        metric = _esc(st.get("metric", ""))
        parts.append(f'<polygon points="{pts}" fill="{fill}"></polygon>'
                     f'<text x="{cx:.0f}" y="{H/2-4:.0f}" text-anchor="middle" class="fn-lab">{label}</text>'
                     + (f'<text x="{cx:.0f}" y="{H/2+22:.0f}" text-anchor="middle" class="fn-metric">{metric}</text>' if metric else ""))
    svg = (f'<svg class="funnel-svg" viewBox="0 0 {int(W)} {int(H)}" preserveAspectRatio="xMidYMid meet" '
           f'role="img" aria-label="전환 퍼널">' + "".join(parts) + "</svg>")
    details = "".join(f'<li><b>{_esc(st.get("label",""))}</b> {_esc(st.get("detail",""))}</li>'
                      for st in stages if st.get("detail"))
    loop = _esc(f.get("loop", ""))
    loop_html = f'<div class="funnel-loop">↻ {loop}</div>' if loop else ""
    return _head(slide) + (f'<div class="slide__body funnel-layout">{svg}'
                           f'<ul class="funnel-details">{details}</ul>{loop_html}</div>')


def _split_label(s) -> tuple[str, str]:
    s = _as_text(s)
    head, sep, rest = s.partition(":")
    if not sep:
        head, sep, rest = s.partition("：")
    return (head.strip(" ·-—"), rest.strip()) if sep else (s.strip(), "")


def _em(s: str) -> float:
    return sum(1.0 if ord(c) > 0x2E7F else 0.58 for c in s)


def _org_pairs(slide, f) -> list[tuple[str, str]]:
    def one(v):
        if isinstance(v, dict):
            rs = v.get("roles")
            det = v.get("description") or (", ".join(_as_text(r) for r in rs) if isinstance(rs, list) else rs) or ""
            return _as_text(v.get("name") or v.get("title") or v.get("label") or "").strip(), _as_text(det)
        return _split_label(v)
    lead, teams = f.get("lead"), f.get("teams")
    if lead and isinstance(teams, list) and teams:
        return [one(lead)] + [one(t) for t in teams]
    return [one(r) for r in (f.get("roles") or _body(slide))]


def r_org(slide, f):
    pairs = [p for p in _org_pairs(slide, f) if p[0]]
    W, H, bh = 1000.0, 240.0, 64.0
    bw = min(260.0, W / max(1, len(pairs) - 1) - 16)


    if not pairs or any(_em(l) * (24 if i == 0 else 22) > (260.0 if i == 0 else bw) - 16 for i, (l, _d) in enumerate(pairs)):
        return r_content(slide, f)
    top, kids = pairs[0], pairs[1:]
    ty, ky = 12.0, 150.0
    parts = [f'<svg class="org-svg" viewBox="0 0 {int(W)} {int(H)}" role="img" aria-label="조직도">',
             f'<rect x="{(W-260)/2:.0f}" y="{ty:.0f}" width="260" height="{bh:.0f}" rx="10" class="org-top"></rect>',
             f'<text x="{W/2:.0f}" y="{ty+bh/2+7:.0f}" text-anchor="middle" class="org-lab org-lab--top">{_esc(top[0])}</text>']
    if kids:
        n = len(kids)
        cxs = [W * (i + 0.5) / n for i in range(n)]
        mid_y = ty + bh + 30
        parts.append(f'<line x1="{W/2:.0f}" y1="{ty+bh:.0f}" x2="{W/2:.0f}" y2="{mid_y:.0f}" class="org-line"></line>')
        parts.append(f'<line x1="{min(cxs):.0f}" y1="{mid_y:.0f}" x2="{max(cxs):.0f}" y2="{mid_y:.0f}" class="org-line"></line>')
        for cx, (lab, _det) in zip(cxs, kids):
            parts.append(f'<line x1="{cx:.0f}" y1="{mid_y:.0f}" x2="{cx:.0f}" y2="{ky:.0f}" class="org-line"></line>')
            parts.append(f'<rect x="{cx-bw/2:.0f}" y="{ky:.0f}" width="{bw:.0f}" height="{bh:.0f}" rx="10" class="org-node"></rect>'
                         f'<text x="{cx:.0f}" y="{ky+bh/2+7:.0f}" text-anchor="middle" class="org-lab">{_esc(lab)}</text>')
    parts.append("</svg>")
    details = "".join(f'<li><b>{_esc(l)}</b> {_esc(d)}</li>' for l, d in pairs if d)
    return _head(slide) + f'<div class="slide__body org-layout">{"".join(parts)}<ul class="org-details">{details}</ul></div>'


def r_portfolio(slide, f):
    items = [_split_label(c) for c in (f.get("cases") or _body(slide)) if c]
    items = [p for p in items if p[0]]
    if not items:
        return r_content(slide, f)
    cards = "".join('<div class="case-card"><span class="case-mark">✓</span>'
                    f'<div class="case-txt">{("<b>"+_esc(l)+"</b> "+_esc(d)) if d else _esc(l)}</div></div>'
                    for l, d in items)
    return _head(slide) + f'<div class="slide__body case-grid">{cards}</div>'


def _targets_grid(body) -> str:
    pairs = [_split_label(b) for b in (body or [])]
    pairs = [p for p in pairs if p[0] and p[1]]
    if len(pairs) < 2:
        return ""
    cards = "".join(f'<div class="target-card"><div class="target-lab">{_esc(l)}</div>'
                    f'<div class="target-val">{_esc(v)}</div></div>' for l, v in pairs)
    return f'<div class="slide__body target-grid">{cards}</div>'


def r_closing(slide, f):
    com = f.get("commitments") or _body(slide)
    proof = f.get("proof_points", [])
    cards = "".join(f'<div class="card"><h4>{_esc(c)}</h4>{_esc(proof[i] if i < len(proof) else "")}</div>' for i, c in enumerate(com))
    return _head(slide) + f'<div class="cards">{cards}</div>'


_RENDER_RUN_DIR: "Path | None" = None
_IMG_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")


def _looks_like_path(v: Any) -> bool:
    t = str(v or "").strip()
    low = t.lower()
    return bool(t) and (low.endswith(_IMG_EXT) or (len(t) > 2 and t[1] == ":" and t[2] in "\\/")
                        or t.startswith(("/", "./", "../", "file:")))


def _img_src(path: str) -> str:
    import os
    raw = str(path).strip()
    if raw.startswith(("http://", "https://", "data:", "file:")):
        return raw
    p = Path(raw)
    if not p.is_absolute() and _RENDER_RUN_DIR is not None:
        p = _RENDER_RUN_DIR / p
    try:
        if _RENDER_RUN_DIR is not None:
            rel = os.path.relpath(p.resolve(), _RENDER_RUN_DIR.resolve())
            if not rel.startswith(".."):
                return Path(rel).as_posix()
        return p.resolve().as_uri()
    except (ValueError, OSError):
        return raw


def r_image_board(slide, f):
    imgs = f.get("images") or ([f["image"]] if f.get("image") else [])
    if isinstance(imgs, str):
        imgs = [imgs]
    caps = f.get("captions") or []
    if isinstance(caps, str):
        caps = [caps]
    cells = []
    for i, src in enumerate(imgs[:4]):
        cap = caps[i] if i < len(caps) else ""
        cells.append(f'<figure class="ib-cell"><img src="{_esc(_img_src(src))}" alt="{_esc(cap or slide.get("title") or "")}">'
                     + (f"<figcaption>{_esc(cap)}</figcaption>" if cap else "") + "</figure>")
    if not cells:
        return r_content(slide, f)
    take = f.get("takeaway") or ""
    take_html = f'<div class="ib-take">{_esc(take)}</div>' if take else ""
    return (_head(slide) + f'<div class="slide__body ib-grid ib-n{len(cells)}">{"".join(cells)}</div>'
            + take_html)


def _fallback_text_items(f: dict) -> list[str]:
    out: list[str] = []

    def walk(v, label=""):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(x, str(k))
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x, label)
        elif v not in (None, "") and not _looks_like_path(v):
            out.append(str(v))

    walk(f)
    return out


def r_statement(slide, f):
    text = f.get("section_title") or slide.get("title") or ""
    return f'<div class="st-text">{_esc(text)}</div><div class="st-rule"></div>'


def r_fallback(slide, f):
    items = [str(b) for b in (slide.get("body") or [])] + _fallback_text_items(f)
    lis = "".join(f"<li>{_esc(x)}</li>" for x in dict.fromkeys(items))
    return (_head(slide) +
            f'<div class="review">🔴 <b>미지원 템플릿:</b> {_esc(slide.get("template_id"))} (fallback)</div>'
            + (f'<div class="slide__body"><ul>{lis}</ul></div>' if lis else ""))


REGISTRY: dict[str, Callable] = {
    "cover": r_cover, "problem_intro": r_problem, "card_grid": r_summary,
    "data_chart": r_data, "contrast_diagram": r_contrast, "closing_matrix": r_closing,
    "funnel": r_funnel, "funnel_3stage": r_funnel,
    "org_roles": r_org, "org_chart": r_org,
    "portfolio_cases": r_portfolio, "portfolio_case": r_portfolio,
    "content": r_content,
    "image_board": r_image_board, "evidence_visual": r_image_board,

    "matrix_priority": r_matrix, "decision": r_matrix,

    "summary": r_summary, "strategy": r_pillars, "data": r_data,
    "contrast": r_contrast, "closing": r_closing, "problem_questions": r_problem,
}

def _load_plugin_layouts(pack_names: "list[str] | None" = None) -> "tuple[dict, str]":
    import importlib
    import sys
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    reg = dict(REGISTRY)
    extra_css = ""
    mod_names = [f"layouts_{n}" for n in reversed(pack_names or [])] + ["layouts_core"]
    seen: set[str] = set()
    for mod_name in mod_names:
        if mod_name in seen:
            continue
        seen.add(mod_name)
        mod = None
        for cand in (mod_name, f"render.{mod_name}"):
            try:
                mod = importlib.import_module(cand)
                break
            except Exception:
                continue
        if mod is None:
            continue


        if hasattr(mod, "_as_text"):
            mod._as_text = _as_text
        for name, fn in (getattr(mod, "LAYOUTS", {}) or {}).items():
            reg.setdefault(name, fn)
        extra_css += getattr(mod, "CSS", "") or ""
    return reg, extra_css


try:
    from .viewer import NAV_JS as _NAV_JS
except ImportError:
    from viewer import NAV_JS as _NAV_JS


def _catalog_names(catalog: "str | list[str] | None") -> list[str]:
    if catalog is None:
        return sorted(p.name for p in PACKS.iterdir() if p.is_dir())
    if isinstance(catalog, str):
        return [catalog]
    return list(catalog)


def _load_catalog(catalog: "str | list[str] | None") -> dict[str, dict]:
    names = _catalog_names(catalog)
    tmap: dict[str, dict] = {}
    for name in names:
        templates = _load(_pack_dir(name) / "templates.json")
        items = templates.get("templates", templates) if isinstance(templates, dict) else templates
        for t in (items or []):
            if isinstance(t, dict) and t.get("id"):
                tmap[t["id"]] = t
    return tmap


def _deep_merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def _resolve_skin(src: "dict | str | Path") -> dict:
    if isinstance(src, dict):
        return src
    p = Path(src)
    if p.suffix == ".json" and p.exists():
        return _load(p)
    skin_file = SKINS / f"{src}.json"
    if skin_file.exists():
        return _load(skin_file)
    return _load(_pack_dir(src) / "tokens.json")


def _cascade_skins(skins: "list | None") -> dict:
    merged: dict = {}
    for src in (skins or []):
        _deep_merge(merged, _resolve_skin(src))
    return merged


_LOGO_MIME = {".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def _brand_logo_data_uri(path: str, run_dir: "Path | None", warnings: list, label: str) -> "str | None":
    p = Path(path)
    candidates = [p] if p.is_absolute() else [ROOT / p]
    if not p.is_absolute() and run_dir is not None:
        candidates.append(run_dir / p)
    for cand in candidates:
        if cand.is_file():
            mime = _LOGO_MIME.get(cand.suffix.lower(), "image/png")
            data = base64.b64encode(cand.read_bytes()).decode("ascii")
            return f"data:{mime};base64,{data}"
    warnings.append(f"brand: {label} 파일 없음: {path} (로고=실자산 필수, 생성 금지 - 이름 텍스트로만 표기)")
    return None


def _brand_mark_html(name: "str | None", logo_path: "str | None", css_cls: str,
                      run_dir: "Path | None", warnings: list, label: str) -> str:
    if not name and not logo_path:
        return ""
    img_html = ""
    if logo_path:
        src = _brand_logo_data_uri(logo_path, run_dir, warnings, label)
        if src:
            img_html = f'<img src="{src}" alt="{_esc(name or "")}">'
    name_html = f"<span>{_esc(name)}</span>" if name else ""
    return f'<div class="slide__brand {css_cls}">{img_html}{name_html}</div>'


def _brand_applies(placement_value: "str | None", cls: str) -> bool:
    if placement_value == "all":
        return True
    if placement_value == "cover":
        return cls == "cover"
    return False


def render(deck: dict, catalog: "str | list[str] | None" = None,
           skins: "list | None" = None, out_path: "str | Path | None" = None,
           *, body_class: "str | None" = None, overrides: "dict | None" = None) -> dict:
    tokens = _cascade_skins(skins)
    _names = _catalog_names(catalog)
    tmap = _load_catalog(catalog)

    reg, plugin_css = _load_plugin_layouts(_names)
    slides = deck.get("slides", [])
    total = len(slides)
    _coerced.clear()
    review_notes: list[str] = []
    meta_line = _esc((deck.get("meta") or {}).get("project", ""))
    warnings: list[str] = []
    out_sections = []

    ov_all = overrides or {}
    ov_slides = ov_all.get("slides") or {}
    ov_css_parts: list[str] = []
    if ov_all.get("global_css"):
        ov_css_parts.append(str(ov_all["global_css"]))

    _run_dir = Path(out_path).parent if out_path else None
    global _RENDER_RUN_DIR
    _RENDER_RUN_DIR = _run_dir
    _img_mod = _image_slots_mod()
    if _img_mod.has_any_slots(ov_all):
        ov_css_parts.append(_img_mod.SLOT_CSS)

    brand = tokens.get("brand") or {}
    brand_used = False
    proposer_mark_html = client_mark_html = ""
    placement_client = placement_proposer = None
    if any(brand.get(k) for k in ("client_name", "client_logo", "proposer_name", "proposer_logo")):
        placement = brand.get("placement") or {}
        placement_client = placement.get("client", "cover")
        placement_proposer = placement.get("proposer", "all")
        proposer_mark_html = _brand_mark_html(
            brand.get("proposer_name"), brand.get("proposer_logo"), "slide__brand--proposer",
            _run_dir, warnings, "proposer_logo")
        client_mark_html = _brand_mark_html(
            brand.get("client_name"), brand.get("client_logo"), "slide__brand--client",
            _run_dir, warnings, "client_logo")
    for n, s in enumerate(slides, 1):
        fields = dict(s.get("fields") or {})
        _coerced.clear()
        if s.get("frame") or s.get("preset"):


            cls = ""
            try:
                inner = _compose_mod().render_slide(s, warnings)
            except Exception as exc:
                warnings.append(
                    f"slide {s.get('slide_id')}: compose 렌더 실패({type(exc).__name__}: {exc}) → fallback"
                )
                inner = r_fallback(s, fields)
        elif fields.get("statement"):
            cls = "cover statement"
            inner = r_statement(s, fields)
        else:
            tid = s.get("template_id")
            tdef = tmap.get(tid) if tid else None


            rname = (tdef or {}).get("renderer")
            fn = reg.get(rname) or reg.get(tid or "") or reg.get(s.get("role", ""))
            if fn is None and not tid:

                fn = reg["content"]
            cls = "cover" if (s.get("role") == "cover" or rname == "cover") else ""
            if fn is None:
                warnings.append(f"slide {s.get('slide_id')}: '{tid}' 미지원 → fallback")
                inner = r_fallback(s, fields)
            else:
                try:
                    inner = fn(s, fields)
                except Exception as exc:
                    warnings.append(
                        f"slide {s.get('slide_id')}: '{rname or tid}' 렌더 실패({type(exc).__name__}: {exc}) → fallback"
                    )
                    inner = r_fallback(s, fields)


        for msg in dict.fromkeys(_coerced):
            warnings.append(f"slide {s.get('slide_id')}: fields shape 불일치 — {msg}")
        _coerced.clear()
        review_notes.extend(_compose_mod().drain_notes())

        sid_key = str(s.get("slide_id", ""))
        matched_key = sid_key if sid_key in ov_slides else (str(n) if str(n) in ov_slides else sid_key)
        ov = ov_slides.get(sid_key) or ov_slides.get(str(n)) or {}
        if ov.get("css"):
            ov_css_parts.append(f"/* slide-{n} */\n{ov['css']}")
        slots_html = ""
        if ov.get("image_slots"):
            slots_html = _img_mod.resolve_slots_html(ov.get("image_slots"), matched_key, _run_dir)
        brand_html = ""
        if proposer_mark_html and _brand_applies(placement_proposer, cls):
            brand_html += proposer_mark_html
        if client_mark_html and _brand_applies(placement_client, cls):
            brand_html += client_mark_html
        if brand_html:
            brand_used = True
        out_sections.append(_frame(inner, n=n, total=total, slide=s, cls=cls, meta=meta_line,
                                   override=ov, slots_html=slots_html, brand_html=brand_html))

    title = _esc((deck.get("meta") or {}).get("project", "제안 덱"))
    body_attr = f' class="pack-{body_class}"' if body_class else ""
    ov_css = ("\n" + "\n".join(ov_css_parts)) if ov_css_parts else ""

    example_css = _EXAMPLE_CSS if any(s.get("example") for s in slides) else ""

    compose_css = _compose_mod().CSS if any(s.get("frame") for s in slides) else ""

    brand_css = _BRAND_CSS if brand_used else ""


    title_fit_used = any(_title_fit_class(_effective_title(s)) for s in slides)
    title_fit_css = _TITLE_FIT_CSS if title_fit_used else ""
    doc = (f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
           f'<meta name="viewport" content="width=device-width, initial-scale=1">'
           f'<title>{title}</title><style>{_base_css(tokens)}{plugin_css}{compose_css}{ov_css}{example_css}{brand_css}{title_fit_css}</style></head><body{body_attr}>'
           + "".join(out_sections) + _NAV_JS + "</body></html>")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(doc, encoding="utf-8")
    report = {"out": str(out), "slides": total, "warnings": warnings, "bytes": len(doc.encode("utf-8"))}
    if review_notes:
        report["review_notes"] = review_notes
    return report


def render_html(deck: dict, pack_name: str, out_path: str | Path,
                overrides: "dict | None" = None, skins: "list | None" = None) -> dict:
    others = sorted(p.name for p in PACKS.iterdir() if p.is_dir() and p.name != pack_name)
    return render(
        deck,
        catalog=others + [pack_name],
        skins=[pack_name] + list(skins or []),
        out_path=out_path,
        body_class=pack_name if pack_name == "house_a" else None,
        overrides=overrides,
    )


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 4:
        print("사용: python app/render/htmlgen.py <deck.json> <pack> <out.html> [design_overrides.json]")
        raise SystemExit(1)
    _ov = _load(Path(sys.argv[4])) if len(sys.argv) > 4 else None
    rep = render_html(_load(Path(sys.argv[1])), sys.argv[2], sys.argv[3], overrides=_ov)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
