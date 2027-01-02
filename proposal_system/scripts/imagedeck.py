
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import struct
from pathlib import Path
from typing import Any, Callable

import sys as _sys
_sys.path.insert(0, str(Path(__file__).resolve().parent))
import body_refs
import codex_usage
import capture_slides
import box_look
import scene
import image_look
import km_draw
import key_message
import look
import slide_form
import free_edit
import diagram
import volume
import recolor
import background_plan
import theme_ref
import chrome_tpl
import page_structure
import typo as typoset
import design_contract
import gates
import design_knowledge_cards
import drawing_note
import knowledge_ledger

SCHEMA_VERSION = 1

PROMPTS_DIR = "imagedeck_prompts"


PROMPTS_LOCAL_DIR = "imagedeck_prompts_local"
SLIDES_DIR = "imagedeck/slides"
MANIFEST_NAME = "imagedeck_manifest.json"
COLLECT_NAME = "imagedeck_collect.json"
COLLECT_MD = "imagedeck/collect_report.md"
COMPOSE_HTML = "deck.images.html"


DECK_OVERRIDES_NAME = "deck_overrides.json"


_DECK_OVERRIDE_KEYS_A = ("style_variant", "background_image")
_DECK_OVERRIDE_KEYS_B = ("chrome_override", "deck_class")
_DECK_OVERRIDE_ALLOWED_KEYS = set(_DECK_OVERRIDE_KEYS_A) | set(_DECK_OVERRIDE_KEYS_B)


DECK_PREVIEW_DIRNAME = "deck_preview"


_LOW_SCORE_VERDICTS = ("밋밋", "발산추천")


FORBIDDEN_STYLE = ["olive", "green", "photorealism", "3D", "watermark", "dark full background"]


_TEMPLATE_CLASS_MAP = {
    "cover_slide": "cover", "cover": "cover",
    "toc": "toc", "index": "toc", "table_of_contents": "toc",
    "agenda": "toc",
    "divider": "divider", "section_divider": "divider", "chapter": "divider",
}


class ImagedeckError(Exception):
    pass


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_skin(name_or_path: str, skins_dir: Path) -> Path:
    p = Path(name_or_path)
    if p.suffix == ".json" and p.exists():
        return p
    cand = skins_dir / f"{Path(name_or_path).stem}.json"
    if cand.exists():
        return cand
    if p.exists():
        return p
    raise ImagedeckError(f"스킨을 찾을 수 없다: {name_or_path} (본 곳: {cand})")


def _slug(text: str, n: int) -> str:
    text = (text or "").strip()
    text = re.sub(r"[\[\]()（）]", "", text)
    text = re.sub(r'[\s/\\:·，,.—–?*"<>|]+', "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    text = text[:40] if text else f"slide{n}"
    return text or f"slide{n}"


def canvas_dims(skin: dict) -> dict:
    export = skin.get("export") or skin.get("canvas") or {}
    w = int(export.get("width") or export.get("w") or 0)
    h = int(export.get("height") or export.get("h") or 0)
    if not (w and h):
        raise ImagedeckError(
            "스킨에 export.width/height(또는 canvas)가 없다 - 캔버스 역산 불가. "
            "원인: 부분 스킨(colors/brand뿐인 기관 스킨 등)을 design_contract 없이 --skin으로 "
            "직접 지정했을 가능성이 높다. 조치: (a) design_contract.json이 있으면 그걸 쓰게 "
            "--skin을 빼거나, (b) `go`로 계약을 동결(중립 위 딥머지)한 뒤 다시 시도하거나, "
            "(c) design_contract.json이 낡았다면 `go --refreeze-contract`로 재동결하라."
        )
    chrome = skin.get("chrome") or {}
    header_h = int(chrome.get("header_h") or 0)
    footer_h = int(chrome.get("footer_h") or 0)
    gen_h = h - header_h - footer_h
    if gen_h <= 0:
        raise ImagedeckError(
            f"「슬라이드 프레임」 밴드 합({header_h}+{footer_h})이 캔버스 높이({h}) 이상이다 - 스킨 chrome 확인."
        )
    return {
        "export": {"w": w, "h": h},
        "chrome": {"header_h": header_h, "footer_h": footer_h},
        "gen_canvas": {"w": w, "h": gen_h},
    }


def slide_class(slide: dict, skin: dict) -> str:
    classes = skin.get("slide_classes") or {}
    if not classes:
        return "content"
    explicit = slide.get("deck_class")
    if explicit in classes:
        return str(explicit)
    mapped = _TEMPLATE_CLASS_MAP.get(str(slide.get("template_id") or ""))
    if mapped in classes:
        return mapped
    return "content"


def resolve_slide_layout(skin: dict, dims: dict, slide: dict) -> dict:
    classes = skin.get("slide_classes") or {}
    cls = slide_class(slide, skin)
    spec = classes.get(cls) or {}
    ch = skin.get("chrome") or {}
    header_h = int(spec.get("header_h", ch.get("header_h") or 0))
    footer_h = int(spec.get("footer_h", ch.get("footer_h") or 0))
    if spec.get("header") is False:
        header_h = 0
    footer_flag = spec.get("footer", True)
    overlay_footer = footer_flag == "overlay"
    if footer_flag is False or overlay_footer:
        footer_h = 0

    bg = (slide.get("_background") or {}) if classes else {}
    if bg.get("header_h") and spec.get("header") is not False and cls not in ("cover", "divider"):
        header_h = int(bg["header_h"])

    if skin.get("_structure_header_h") and spec.get("header") is not False and cls not in ("cover", "divider") and header_h:
        header_h = int(skin["_structure_header_h"])
    if classes:
        ov = slide.get("chrome_override") or {}
        header_h = int(ov.get("header_h", header_h))
        footer_h = int(ov.get("footer_h", footer_h))


    frame_w = 0
    if classes:
        frame_w = int(((ch.get("frame") or {}).get("width")) or 0)
        if spec.get("frame") is False:
            frame_w = 0

    body_m = {}
    if classes:
        body_m = dict(ch.get("body_margin") or {})
        if "body_margin" in spec:
            body_m = dict(spec.get("body_margin") or {})
        if bg.get("body_margin"):
            body_m.update(bg["body_margin"])
    bx = int(body_m.get("x", body_m.get("left", 0)) or 0)
    btop = int(body_m.get("top", 0) or 0)
    bbot = int(body_m.get("bottom", 0) or 0)
    image_mode = str(spec.get("image", "body")) if classes else "body"


    fc = slide.get("form_choice")
    if fc == "image" and image_mode == "none":
        image_mode = "full"


    exp = dims["export"]
    if image_mode == "none":
        expected = None
    elif image_mode == "full":
        expected = {"w": exp["w"] - 2 * frame_w, "h": exp["h"] - 2 * frame_w}
    else:
        gen_w = exp["w"] - 2 * frame_w - 2 * bx
        gen_h = exp["h"] - header_h - footer_h - 2 * frame_w - btop - bbot
        if gen_h <= 0 or gen_w <= 0:
            raise ImagedeckError(
                f"장 {slide.get('n')}: 「슬라이드 프레임」({header_h}+{footer_h})+프레임({frame_w}x2)"
                f"+본문여백(x{bx}/t{btop}/b{bbot})이 캔버스({exp['w']}x{exp['h']})를 초과.")
        expected = {"w": gen_w, "h": gen_h}
    return {"cls": cls, "image": image_mode,
            "chrome": {"header_h": header_h, "footer_h": footer_h},
            "frame_w": frame_w,
            "body_margin": {"x": bx, "top": btop, "bottom": bbot},
            "expected_px": expected, "overlay_footer": overlay_footer}


def _wf_by_id(wireframe: dict | None) -> dict:
    if not wireframe:
        return {}
    return {str(s.get("slide_id")): s for s in (wireframe.get("slides") or [])}


def resolve_wireframe(wf_by_id: dict, n: Any, mode: str) -> tuple[dict | None, str]:
    slide = wf_by_id.get(str(n))
    if mode == "off":
        return None, "off"
    if mode == "on":
        return (slide, "on") if slide else (None, "on_no_match")

    return (slide, "auto_on") if slide else (None, "auto_off")


NOTES_FILE = "imagedeck/notes.json"


def notes_mode(run: Path) -> str:
    try:
        v = json.loads((Path(run) / NOTES_FILE).read_text(encoding="utf-8")).get("bullets")
    except (OSError, ValueError, AttributeError):
        v = None
    return "all" if v == "all" else "missing"


def _norm(text: str) -> str:
    return re.sub(r"[\s'\"‘’“”.,·:;!?()\-]+", "", str(text))


def _speaker_note(slide: dict, entry: dict, mode: str) -> tuple[str, int]:
    bullets = _flag_texts(slide.get("bullets"))
    shown = [slide.get("title"), slide.get("message")] + [
        x for x in capture_slides._strings(slide.get("fields")) if not re.search(r"\.(png|jpe?g|webp)$", x, re.I)]
    cap = entry.get("capture") or {}
    shown += (cap.get("key") or []) + (cap.get("list") or [])
    blob = _norm(" ".join(str(x) for x in shown if x))
    missing = [b for b in bullets if _norm(b) and _norm(b) not in blob]
    lines = missing if mode == "missing" else bullets
    parts = []
    if lines:
        head = "화면에 없는 본문" if mode == "missing" else "본문"
        parts.append(head + "\n" + "\n".join(f"- {b}" for b in lines))
    memo = [str(slide.get("note") or "").strip(), volume.memo(slide)]
    if any(memo):
        parts.append("메모\n" + "\n".join(x for x in memo if x))
    return "\n\n".join(parts), len(missing)


def storyline_notes(run: Path) -> "list[str]":
    try:
        doc = json.loads((Path(run) / "storyline.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    mode = notes_mode(run)
    return [_speaker_note(s, {}, mode)[0] for s in doc.get("slides") or [] if isinstance(s, dict)]


FINAL_HTML = "deck.final.html"


def bind_html(run: Path) -> dict:
    run = Path(run)
    src = run / "deck.html"
    if not src.is_file():
        raise ImagedeckError("deck.html 없음 - HTML 검토 덱이 먼저 있어야 한다")
    manifest = _load_json(run / MANIFEST_NAME) if (run / MANIFEST_NAME).is_file() else {}
    rules, bound, missing = [], [], []
    for s in (manifest or {}).get("slides") or []:
        if s.get("render") == "html":
            continue
        img = run / SLIDES_DIR / s["out_name"]
        if not img.is_file():
            missing.append(s["n"])
            continue
        url = f"{SLIDES_DIR}/{s['out_name']}"
        scope = f"#slide-{s['n']}"
        boxes = ", ".join(f"{scope} {sel}" for sel in _FRAME_BODY_SELECTORS)
        kids = ", ".join(f"{scope} {sel} > *" for sel in _FRAME_BODY_SELECTORS)
        rules.append(f'{boxes} {{ background: url("{url}") center / contain no-repeat !important; }}\n'
                     f"{kids} {{ visibility: hidden !important; }}")
        bound.append(s["n"])
    page = src.read_text(encoding="utf-8")
    style = ("<style id=\"final-bind\">/* 생산한 본문 그림을 본문 자리에(imagedeck --bind-html) */\n"
             + "\n".join(rules) + "\n</style>")
    page = page.replace("</head>", style + "\n</head>", 1) if "</head>" in page else style + page
    out = run / FINAL_HTML
    out.write_text(page, encoding="utf-8")
    return {"out": str(out), "bound": bound, "missing": missing}


def _flag_texts(value: Any) -> list[str]:
    items = value if isinstance(value, (list, tuple)) else [value]
    return [str(x).strip() for x in items if x not in (None, "") and str(x).strip()]


def _resolved_tags(run: Path, slides: "list[dict] | None" = None) -> dict[str, set]:
    try:
        import review_resolve
        doc = review_resolve.load(Path(run)) or {}
    except Exception:
        return {}
    out: dict[str, set] = {}
    rows = [(str(s.get("n")), s.get("title"), _flag_texts(s.get("flag")) if s.get("flag") else []) for s in slides or []]
    for it in doc.get("items") or []:
        if isinstance(it, dict) and it.get("decision") in review_resolve._RESOLVING and it.get("tag"):
            out.setdefault(str(it.get("slide_id")), set()).add(str(it["tag"]).strip())
            moved = review_resolve.locate(it, rows)
            if moved is not None:
                out.setdefault(str(moved), set()).add(str(it["tag"]).strip())
    return out


def _drop_resolved(slides: list[dict], resolved: dict[str, set]) -> list[dict]:
    if not resolved:
        return slides
    out = []
    for s in slides:
        gone = resolved.get(str(s.get("n")))
        fl = s.get("flag")
        if not gone or not fl:
            out.append(s)
            continue
        left = [t for t in _flag_texts(fl) if t not in gone]
        new = {k: v for k, v in s.items() if k != "flag"}
        if left:
            new["flag"] = left if isinstance(fl, (list, tuple)) else left[0]
        out.append(new)
    return out


def _flags_of(slide: dict) -> list[str]:
    flags: list[str] = []
    if slide.get("example"):
        flags.append("[예시]")


    blob = json.dumps(slide, ensure_ascii=False)
    for token in ("[예시]",):
        if token in blob and token not in flags:
            flags.append(token)
    return flags


def _deck_fields(run: Path, n: Any) -> dict:
    try:
        deck = json.loads((Path(run) / "deck.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for s in deck.get("slides") or []:
        if str(s.get("slide_id") or s.get("n")) == str(n):
            return dict(s.get("fields") or {})
    return {}


_PHOTOREAL = re.compile(r"photo[- ]?real|실사|사진 같|사진처럼|사진풍|hyper[- ]?real", re.I)


def _missing_binds(wf_slide: dict | None, fields: dict) -> tuple[list[str], list[str]]:
    have, missing = [], []
    if not wf_slide:
        return have, missing
    for slot in wf_slide.get("slots") or []:
        b = slot.get("binds")
        if not b:
            continue
        for key in ([b] if isinstance(b, str) else list(b)):
            if key in (fields or {}):
                have.append(key)
            else:
                missing.append(key)
    return have, missing


CHAR_AREA_FACTOR = 1.95

SPLIT_CONFIDENCE_MARGIN = 1.15


def _slide_text_chars(slide: dict) -> int:
    parts: list[str] = []
    msg = slide.get("message")
    if isinstance(msg, str):
        parts.append(msg)
    for b in (slide.get("bullets") or []):
        if isinstance(b, str):
            parts.append(b)

    def _walk(v: Any) -> None:
        if isinstance(v, str):
            if "[예시]" not in v and "예시 데이터" not in v:
                parts.append(v)
        elif isinstance(v, dict):
            if v.get("is_example") is True:
                return
            for k, x in v.items():
                if isinstance(k, str) and (k.startswith("_") or k == "is_example"):
                    continue
                _walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                _walk(x)

    _walk(slide.get("fields") or {})
    return sum(len(p) for p in parts if p and p.strip())


def _capacity_chars(body_w: int, body_h: int, min_font_px: int) -> int:
    if min_font_px <= 0 or body_w <= 0 or body_h <= 0:
        return 0
    area = body_w * body_h
    return int(area / ((min_font_px ** 2) * CHAR_AREA_FACTOR))


def _needs_split(slide: dict, layout: dict, chrome_skin: dict) -> tuple[bool, dict]:
    exp = layout.get("expected_px") or {}
    min_font = int((chrome_skin.get("typography") or {}).get("minimum_body_size", 22))
    capacity = _capacity_chars(int(exp.get("w") or 0), int(exp.get("h") or 0), min_font)
    chars = _slide_text_chars(slide)
    detail = {"chars": chars, "capacity_at_min_font": capacity, "min_font_px": min_font}
    need = capacity > 0 and chars > capacity * SPLIT_CONFIDENCE_MARGIN
    return need, detail


def _split_list_value(value: Any) -> "tuple[Any, Any] | None":
    if not isinstance(value, list) or len(value) < 2:
        return None
    mid = (len(value) + 1) // 2
    return value[:mid], value[mid:]


def _split_slide_content(slide: dict) -> "tuple[dict, dict, list[str]] | None":
    fields = slide.get("fields") if isinstance(slide.get("fields"), dict) else {}
    bullets = slide.get("bullets") if isinstance(slide.get("bullets"), list) else []
    notes: list[str] = []
    did_split = False

    a_fields, b_fields = dict(fields), dict(fields)
    for key, value in fields.items():
        parts = _split_list_value(value)
        if parts is None:
            continue
        a_fields[key], b_fields[key] = parts
        did_split = True
        notes.append(f"fields.{key}({len(value)}건->{len(parts[0])}/{len(parts[1])})")

    a_bullets, b_bullets = list(bullets), list(bullets)
    bparts = _split_list_value(bullets)
    if bparts is not None:
        a_bullets, b_bullets = bparts
        did_split = True
        notes.append(f"bullets({len(bullets)}건->{len(bparts[0])}/{len(bparts[1])})")

    if not did_split:
        return None

    slide_a = dict(slide)
    slide_a["fields"] = a_fields
    slide_a["bullets"] = a_bullets
    slide_b = dict(slide)
    slide_b["fields"] = b_fields
    slide_b["bullets"] = b_bullets
    return slide_a, slide_b, notes


_LOCAL_OVERLAY_README = """\
# 프롬프트 오버레이 (imagedeck_prompts_local/) — R6

이 폴더는 **사람 편집물의 정본**이다. `imagedeck --bundle`은 이 폴더 안의 NN.md를 절대 만들지도
지우지도 않는다(이 README만 최초 1회 만든다).

## 쓰는 법

- `imagedeck_prompts/`에 생성된 프롬프트와 **같은 파일명**으로 파일을 만든다.
  예: `05.md`(장 5), A/B 실험 장은 `05A.md`/`05B.md`.
- 그 안에 이 장 이미지 생성에 추가로 넣고 싶은 지시를 자유 형식으로 적는다.
- 다음 `imagedeck --bundle` 때 `imagedeck_prompts/05.md` 말미에
  "## 사람 추가 지시(오버레이 — imagedeck_prompts_local/05.md)" 구획으로 자동 병합된다.
- 정본이 이 폴더 쪽이므로, 몇 번을 재번들해도(스킨을 바꾸든 wireframe 모드를 바꾸든) 오버레이는
  항상 다시 붙는다 — 지우려면 이 폴더의 파일을 지우거나 비워라.

## B2 관문(08_이미지프롬프트확인)과의 관계

프롬프트·레퍼런스를 확인했는데 기대와 다르면, 프롬프트 자체를 고치는 것이 아니라 **여기에
지시를 추가**한다(JOURNEY.md B2). 장별 wireframe 적용 여부(on/off)는 오버레이가 아니라
`imagedeck --bundle --wireframe-mode`(전역) 또는 storyline의 장별 설정이 담당한다.
"""


def _ensure_prompts_local_dir(run: Path) -> None:
    d = run / PROMPTS_LOCAL_DIR
    d.mkdir(parents=True, exist_ok=True)
    readme = d / "README.md"
    if not readme.is_file():
        readme.write_text(_LOCAL_OVERLAY_README, encoding="utf-8")


def _load_overlay(run: Path, fname: str) -> str | None:
    p = run / PROMPTS_LOCAL_DIR / fname
    if not p.is_file():
        return None
    try:
        text = p.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text or None


def _merge_overlay(body: str, run: Path, fname: str) -> tuple[str, bool]:
    overlay = _load_overlay(run, fname)
    if overlay is None:
        return body, False
    block = (
        f"\n\n## 사람 추가 지시(오버레이 — {PROMPTS_LOCAL_DIR}/{fname})\n\n"
        f"{overlay}\n"
    )
    return body + block, True


def _design_verdicts(run: Path) -> dict[str, str]:
    brief_path = run / "design_brief.json"
    if not brief_path.is_file():
        return {}
    try:
        brief = _load_json(brief_path)
    except (OSError, ValueError):
        return {}
    rhythm = ((brief or {}).get("page_rhythm") or {}).get("slides") or []
    out: dict[str, str] = {}
    for r in rhythm:
        if not isinstance(r, dict) or r.get("slide_id") is None:
            continue
        verdict = r.get("verdict")
        if verdict:
            out[str(r["slide_id"])] = str(verdict)
    return out


def _design_signal_block(verdict: str | None) -> str | None:
    if verdict not in _LOW_SCORE_VERDICTS:
        return None
    return (
        f"\n\n## 디자인 지표(review_badges 채점 — R9, 축A 보완)\n\n"
        f"- 이 장의 채점: **{verdict}**(내용이 얇다고 판정됨 — A5 회의 라운드 신호 재활용).\n"
        f"- 배경 이미지 생성을 적극 권장한다. 디자인지식(무드/배경 레퍼런스)을 적극 적용해 "
        f"이 장의 시각적 임팩트를 보강하라(내용이 얇을수록 디자인으로 보완).\n"
    )


_EMPHASIS_VALUE = "hero"


def _emphasis_signal_block(slide: dict) -> str | None:
    if slide.get("emphasis") != _EMPHASIS_VALUE:
        return None
    return (
        "\n\n## 디자인 지표 — 강조 축B (A5 확정)\n\n"
        "- 이 장은 A5(내용 동결) 회의에서 **디자인 강조(hero) 장으로 확정**됐다(review_badges "
        "채점과 무관 — 의도된 저밀도이므로 thin 판정 대상이 아니다).\n"
        "- 의도적 저밀도를 유지하라(메시지를 한 줄로) — 디자인지식 `챕터-간지-여백` 카드의 "
        "조작적 정의: \"여백=전환 신호, 채우지 말 것\".\n"
        "- 무드/풀블리드 배경 이미지 생성을 권장한다. 텍스트 존은 한 모서리에만 배치하라.\n"
        "- 배경은 \"있는 듯 없는 듯\" 하게 하라 — 디자인지식 `강조색-하나-나머지-무채색` "
        "카드의 조작적 정의: 배경은 절제하고 본문 가독을 최우선하라.\n"
    )


_PROMPT_WORKING_KEYS = frozenset({
    "visual", "form_intent", "art_note", "evidence", "render", "render_note",
    "deck_class", "supports_axis",
    "claims", "statement",
    "form_choice", "form_choice_rec",
    "_background",
    "_para_no",
    "note",
})


_WF_WORKING_KEYS = frozenset({
    "flow", "layout_ref", "notes", "catalog_gap", "variation_reason", "knowledge_cards", "principles",
    "layout_group", "selected_by", "diagram", "drawing_note",
})

_PROMPT_TEMPLATE = """\
# 이미지 프롬프트 - {label} (장 {n}{variant_tag})

> 결정론 조립(imagedeck bundle). 이 파일 = 이미지 생성 입력.
> 생성 캔버스: **{gen_w} x {gen_h} px** (최종 {exp_w} x {exp_h}에서 「슬라이드 프레임」 header {header_h}/footer {footer_h} 역산).
> wireframe 모드: **{wf_mode}** (판정: {wf_res}).

```text
Use case: infographic-diagram
Asset type: Korean proposal slide image

Source of truth (storyline slide - 정본, 변경 금지):
{storyline_json}

Wireframe mode:
{wf_mode}

Layout contract (wireframe slide):
{wireframe_json}

{design_section}
{art_note_block}
{reference_block}

Primary request:
Create one new slide from the storyline content.
Preserve all Korean text, dates, numbers, filenames, and these flags verbatim: {flags}

Slide scope:
{class_note}

Layout:
{layout_instruction}

Illustration:
{illustration_line}

Constraints:
{constraints_block}
```

## 바인딩 점검
{binds_block}

## 저장 경로
- `{slides_dir}/{out_name}` (반환 px = {gen_w} x {gen_h} 정확히. 불일치 = collect 불합격)
"""


_TEXT_INTEGRITY_CONSTRAINTS = """\
- no duplicate rendering of the same sentence or phrase (같은 문장·구절 두 번 그리지 말 것)
- no mid-sentence truncation (문장 중간 절단 금지)
- all text must fit fully inside its card/frame (텍스트는 카드/프레임 안에 완전히)
- no stray strokes or orphan fragments (잔여 획·고아 조각 금지)
- Korean glyphs required — no tofu boxes or question-mark substitution (한글 글리프 필수, 네모·물음표 대체 금지)"""


_HTML_TEXT_RULE = ("- the slide title and key message are added above the image by HTML — do not write them again inside the image "
                   "(제목·핵심 메시지 문장을 그림 안에 다시 쓰지 말 것)")
_CONSTRAINTS = """\
- exact {gen_w} x {gen_h} px (생성 캔버스 - 「슬라이드 프레임」은 HTML이 조립, 이미지에 그리지 말 것)
- no invented facts, numbers, or achievements
- no omitted bound fields{missing_note}
- no font shrinking below {min_font}px (그 하한까지는 축소 허용 - 그래도 넘치면 A/B 장 분할: {slugA}/{slugB})
- no watermark
""" + _HTML_TEXT_RULE + "\n" + _TEXT_INTEGRITY_CONSTRAINTS


def _chrome_brief(chrome_skin: dict, layout: dict, measured: dict | None = None) -> str:
    typo = chrome_skin.get("typography") or {}
    sizes = typo.get("sizes") or {}
    badge_px = sizes.get("section_badge", 22)
    title_px = sizes.get("title", 44)

    src_note = ""
    if measured:
        badge_px = measured.get("badge_px") or badge_px
        title_px = measured.get("title_px") or title_px
        src_note = "(실제 HTML 실측)"
    ch = layout["chrome"]
    if layout["image"] == "full":
        return ("이 장은 전체 캔버스를 그린다(deck_class=full_image) - 「슬라이드 프레임」(HTML)은 하단 반투명 "
                "오버레이 푸터(프로젝트명·페이지) 하나뿐이다. 표지·제목 영역까지 네가 자유롭게 "
                "디자인하는 히어로 장이다.")
    if ch["header_h"] > 0 or ch["footer_h"] > 0:
        text = (f"완성 슬라이드에서 네 이미지 위에는 섹션 배지({badge_px}px)·제목({title_px}px 볼드){src_note}이"
                + (", 아래에는 푸터 띠가 HTML로 얹힌다." if ch["footer_h"] > 0 else " HTML로 얹힌다.")
                + " 너는 이 디자인의 일부다 - 이 타이포·구조와 어울리게 본문을 꾸며라.")
        return text
    return "이 장은 「슬라이드 프레임」(HTML) 없이 캔버스 전체를 그린다 - 자유롭게 전체 구도를 디자인하라."


def _brand_notice(chrome_skin: dict) -> str | None:
    colors = chrome_skin.get("colors") or {}
    hexes = [colors[k] for k in ("navy", "orange") if colors.get(k)]
    if not hexes:
        return None
    return "이 기관의 브랜드 색: " + "·".join(f"#{c}" for c in hexes) + " (쓰라/마라 강제 없음 - 고지만)."


def _freedom_line(chrome_skin: dict) -> str:
    min_size = (chrome_skin.get("typography") or {}).get("minimum_body_size", 22)
    return (f"색·서브 컬러·배경 연출·컬러 아이콘은 자유다(위 「슬라이드 프레임」과 시각적으로 조화를 이루는 "
            f"선에서). 글씨 크기는 필요하면 하한 {min_size}px까지 축소를 허용한다(전면 금지 아님).")


def _hierarchy_line(chrome_skin: dict, layout: dict, measured: dict | None = None) -> str | None:
    ch = layout["chrome"]
    if layout["image"] == "full" or not ch.get("header_h"):
        return None
    typo = chrome_skin.get("typography") or {}
    title_px = (measured or {}).get("title_px") or (typo.get("sizes") or {}).get("title", 44)
    min_size = typo.get("minimum_body_size", 22)
    biggest = max(min_size, round(title_px * 0.8))
    target = max(min_size, round(title_px * 0.5))
    return (f"글자 위계: 본문 그림 속 가장 큰 글자도 제목({title_px}px)보다 작게(≤{biggest}px), "
            f"일반 본문은 약 {target}px - 본문 글씨가 위에 얹히는 제목보다 커지면 위계가 뒤집힌다.")


def _behavior_limits_summary(image_skin: dict) -> str | None:
    keep = {k: image_skin[k] for k in ("content_limits", "overflow_policy") if image_skin.get(k)}
    if not keep:
        return None


    pol = keep.get("overflow_policy")
    if isinstance(pol, dict) and isinstance(pol.get("never"), list) and "shrink_font" in pol["never"]:
        keep["overflow_policy"] = {**pol, "never": [x for x in pol["never"] if x != "shrink_font"]}
    return json.dumps(keep, ensure_ascii=False, indent=2)


def _run_rules_line(rules) -> str | None:
    if not rules:
        return None
    if isinstance(rules, str):
        body = rules.strip()
    elif isinstance(rules, list):
        body = "\n".join(f"  - {str(x).strip()}" for x in rules if str(x).strip())
    elif isinstance(rules, dict):
        rows = []
        for k, v in rules.items():
            if str(k).startswith("_"):
                continue
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False)
            rows.append(f"  - {k}: {v}")
        body = "\n".join(rows)
    else:
        body = str(rules)
    if not body:
        return None
    sep = "\n" if "\n" in body or body.startswith("  -") else " "
    return "이 run의 생성 규칙(사람이 적은 것 - 지킨다):" + sep + body


def _plain_base(run: "Path | None", chrome_skin: dict, background: "dict | None") -> "str | None":
    bg = str((chrome_skin.get("colors") or {}).get("bg") or "").lstrip("#").upper()
    frame = ((chrome_skin.get("chrome") or {}).get("frame") or {}).get("image")
    if background or run is None or frame or not re.fullmatch(r"[0-9A-F]{6}", bg) or theme_css(Path(run)).strip():
        return None
    return bg


def _design_section(chrome_skin: dict, image_skin: dict, layout: dict,
                     art_look: str | None = None, measured: dict | None = None,
                     background: dict | None = None, run_rules=None, base: "str | None" = None) -> str:
    lines = ["Art direction (본문 이미지는 틀에 끼워지는 본문 - 색·타이포·배치 정본은 「슬라이드 프레임」(HTML)이다):",
             "- " + _chrome_brief(chrome_skin, layout, measured)]
    if background and layout["image"] == "body":
        lines += ["- " + x for x in background_plan.prompt_lines(background, layout["chrome"]["header_h"])]
    elif base and layout["image"] == "body":
        lines.append(f"- 그림 둘레의 바탕색은 #{base}이다. 가장자리까지 이 색 하나로 두고 다른 색으로 물들이지 않는다.")
    notice = _brand_notice(chrome_skin)
    if notice:
        lines.append("- " + notice)


    if art_look:
        lines.append(f"- 확정 룩(마스터 시안, 07_테마확정): {art_look}")
    limits = _behavior_limits_summary(image_skin)
    if limits:
        lines.append("- 분량/넘침 한계(행동 규칙 - 디자인 아님):\n" + limits)
    rules_line = _run_rules_line(run_rules)
    if rules_line:
        lines.append("- " + rules_line)
    hierarchy = _hierarchy_line(chrome_skin, layout, measured)
    if hierarchy:
        lines.append("- " + hierarchy)
    lines.append("- " + _freedom_line(chrome_skin))
    return "\n".join(lines)


_REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_REFS_DIR = _REPO_ROOT / "design-assets" / "references" / "seed"

_REF_EXTS = ("*.png", "*.jpg", "*.jpeg")


def _slide_ref_dirname(n: Any) -> str:
    return f"{int(n):02d}" if str(n).isdigit() else str(n)


def _scan_ref_images(d: Path) -> list[str]:
    if not d.is_dir():
        return []
    found: list[str] = []
    for pat in _REF_EXTS:
        found.extend(sorted(str(p) for p in d.glob(pat)))
    return found


def resolve_slide_refs(run: Path, n: Any, cls: str | None = None) -> tuple[list[str], str]:
    run = Path(run)
    slide_dir = run / "imagedeck_refs" / "slides" / _slide_ref_dirname(n)
    found = _scan_ref_images(slide_dir)
    if found:
        return found, "slide"
    global_dir = run / "imagedeck_refs" / "global"
    found = _scan_ref_images(global_dir)
    if found:
        return found, "global"
    if cls:
        preview_png = run / "imagedeck_refs" / DECK_PREVIEW_DIRNAME / f"{cls}.png"
        if preview_png.is_file():
            return [str(preview_png)], "deck_preview"
    found = _scan_ref_images(SEED_REFS_DIR)
    if found:
        return found, "seed"
    return [], "none"


_REF_ROLE_LABELS = (
    "Image 1: strict card-infographic design-language reference",
    "Image 2: approved color and series reference",
)


_ILLUS_DEFAULT = ("If an art note above names a style, follow it.\n"
                  "Otherwise use the default style: clean flat illustrations with simple, even lines and soft multiple "
                  "colors that sit well with the deck's accent color, objects in their natural colors, on a bright background.")
_ILLUS_REF = ("Follow the look / drawing-style references above for drawing style, finish and palette - a reference given "
              "by the person wins over any default style (3D, photo or flat, whatever the reference shows). "
              "Borrow only the look, never their text or content.")


def _illustration_line(ref_set: "dict | None") -> str:
    rs = ref_set or {}
    human_design = bool(rs.get("design")) and rs.get("design_source") in ("global", "slide", "cli")
    human_style = any("style" in (r.get("roles") or []) for r in rs.get("body") or [] if isinstance(r, dict))
    return _ILLUS_REF if (human_design or human_style) else _ILLUS_DEFAULT


def _reference_block_set(ref_set: dict) -> str:
    frame = ref_set.get("frame") or []
    design = ref_set.get("design") or []
    dsrc = ref_set.get("design_source")
    body = ref_set.get("body") or []
    draft = ref_set.get("draft") or []
    if not draft and not ref_set.get("underlay") and not frame and not body and not design:
        return ("자립 지시(레퍼런스 없음): 위 art direction(「슬라이드 프레임」 브리핑)이 시각 언어의 기준이다.")
    lines = ["Reference roles:"]
    idx = 0
    for r in draft:
        idx += 1
        lines.append(capture_slides.REF_LINE.format(i=idx, path=r))
    def _sketch_line(r: str) -> str:
        src = "「맞춤 슬라이드」" if ref_set.get("underlay_via") == "drawn" else "엔진 조판"
        looks = "위 레퍼런스" if (body or design) else "확정 룩"
        return (
            f"- Image {idx} (「배치 가안」 - 배치만 정답, 이 장의 {src}에서 겉모양을 지운 스케치): 칸의 위치·순서·"
            f"크기 비율·묶음과 글만 그대로 가져온다(새 글·새 칸을 만들지 않는다). **디자인이 아니다** - 점선은 칸의 경계를 알리는 "
            f"표시일 뿐이니 점선·흰 바탕·민무늬를 그리지 말고, 모든 칸·칸 머리·아이콘·삽화·질감·색을 {looks}와 색 규칙으로 새로 입힌다. "

            f"뜻이 다른 칸(사람/AI/코드 같은 주체, 단계)은 색 규칙대로 서로 다른 색을 준다. 「삽화:」라고 적힌 자리에는 그 삽화를 그리고 그 말은 "
            f"쓰지 않는다. "

            f"둥근 점선(원·알약 모양의 큰 칸)은 그 칸이 둥글다는 뜻이다 - 상자 모양 설명과 달라도 네모로 바꾸지 말고 둥글게 그린다. "
            + km_draw.PAINTED +
            f"「배치 가안」의 빈 여백(위아래가 빈 띠, 글이 적어 휑한 칸)과 점선 빈 네모는 정답이 아니다 - 칸의 순서·개수·글은 "
            f"지키되 캔버스를 고르게 채우고, 빈 자리에는 그 칸의 글에 맞는 삽화·아이콘을 넣는다(빈 상자로 그리지 마라): {r}")

    for r in frame:
        idx += 1
        if ref_set.get("frame_source") == "frame_html":
            lines.append(
                f"- Image {idx} (완성 틀 - 이 장의 실제 HTML 슬라이드, 본문 자리는 회색 점선 빈칸): "
                f"머리 띠·제목·푸터·배경은 HTML이 그대로 얹는다. 네가 그릴 것은 그 빈칸 안뿐이다 - "
                f"빈칸의 비율·여백에 맞추고, 색·글자 위계는 이 틀과 어울리게 하라: {r}")
        else:
            lines.append(
                f"- Image {idx} (deck preview - 이 이미지가 끼워질 완성 틀): 「슬라이드 프레임」(헤더/푸터)·배경·"
                f"장식까지 다 그려진 실제 슬라이드다. 본문 자리만 비어 있다(placeholder) - 그 색·타이포·"
                f"분위기를 기준 삼아, 그 틀 안에 자연스럽게 어울리는 본문을 그려라: {r}")
    lines += body_refs.image_lines(body, idx + 1, has_skeleton=bool(ref_set.get("has_skeleton")),
                                   has_palette=bool(ref_set.get("has_palette")), box_text=ref_set.get("box_text") or "", box_color=ref_set.get("box_color") or "")
    idx += len(body)
    layout_owner = f"Image {len(draft) + 1} 틀과 아래 Layout" if frame else "아래 Layout"
    for i, r in enumerate(design):
        idx += 1
        if dsrc in ("seed", "cli"):
            label = _REF_ROLE_LABELS[i] if i < len(_REF_ROLE_LABELS) else "additional reference"
            label = label.split(": ", 1)[-1]
            tag = " (기본값 - 교체 가능)" if dsrc == "seed" else ""
            lines.append(f"- Image {idx}: {label}: {r}{tag}")
        elif _is_strict_ref(r):
            lines.append(
                f"- Image {idx} (디자인 레퍼런스 - 엄격): 이 시각 언어(색·카드·장식·아이콘 스타일)를 "
                f"가깝게 따라라. 글자·내용은 베끼지 마라(배치는 {layout_owner}이 정한다): {r}")
        else:
            lines.append(
                f"- Image {idx} (디자인 레퍼런스 - 룩만 빌린다): 색감·장식·상자/띠 처리 같은 표현 방식을 "
                f"필요한 곳에만 참고하라. 배치·글자·내용은 베끼지 마라(배치는 {layout_owner}이 정한다): {r}")
    for r in ref_set.get("underlay") or []:
        idx += 1
        lines.append(_sketch_line(r))
    return "\n".join(lines)


def _attach_order(ref_set: dict) -> list[str]:
    return ((ref_set.get("draft") or []) + (ref_set.get("frame") or []) + [r["path"] for r in ref_set.get("body") or []]
            + (ref_set.get("design") or []) + (ref_set.get("underlay") or []))


MASTER_PROMPT_NAME = "master_design_prompt.md"
MASTER_DESIGN_NAME = "master_design.json"
DENSITY_VALUES = ("standard", "spacious", "dense")
_MASTER_AXIS_LABELS = ("발주처축", "자사축", "주제축")


def _master_institution_block(run: Path, skins_dir: Path) -> str:
    render_dir = _REPO_ROOT / "app" / "render"
    if str(render_dir) not in _sys.path:
        _sys.path.insert(0, str(render_dir))
    res = None
    ir_mod = None
    try:
        import institution_research as ir_mod
        res = ir_mod.load(run)
    except Exception:
        pass
    lines = ["### (1) 발주처 브랜드 — institution_research.json + 등록 스킨 + 자산"]
    if res is None:
        lines.append(
            "(institution_research.json 없음 — `research --bundle/--apply`로 먼저 조사하면 "
            "브랜드색·로고·직인용 후보가 여기 채워진다. 없어도 진행 가능하다 — 자사/주제 축으로 대체.)"
        )
    else:
        lines.append(ir_mod.render_for_prompt(res))
        applied = (res.get("_applied_skin") or {}).get("skin_id")
        if applied:
            lines.append(f"- 등록 스킨: {Path(skins_dir) / f'{applied}.json'} (render --skins {applied})")
    client_assets = Path(run) / "assets" / "client"
    if client_assets.is_dir():
        files = sorted(p.name for p in client_assets.glob("*")
                       if p.is_file() and p.name.lower() != "readme.md")
        if files:
            lines.append(f"- 발주처 자산({client_assets}): {', '.join(files)}")
    return "\n".join(lines)


def _master_company_selection(run: Path) -> dict | None:
    try:
        import company
        return company.load_selection(run)
    except Exception:
        return None


def _master_company_block(run: Path) -> str:
    lines = ["### (2) 자사 아이덴티티 — 선택된 제안사 프로필의 assets·요지"]
    sel = _master_company_selection(run)
    if not sel or not sel.get("company_id"):
        lines.append(
            "(선택된 제안사 프로필 없음 — `start --company <id>`로 연결하거나 `company --list`로 "
            "창고를 확인하라. 없어도 진행 가능하다 — 발주처/주제 축으로 대체.)"
        )
        return "\n".join(lines)
    import company
    cid = sel["company_id"]
    profile = company.load(cid)
    if profile is None:
        lines.append(f"(제안사 프로필 선택됨: {cid} — profile.json 아직 없음. `company --bundle --id {cid}`)")
        return "\n".join(lines)
    lines.append(company.render_for_prompt(profile))
    assets = company.assets_dir(cid)
    if assets.is_dir():
        files = sorted(p.name for p in assets.glob("*")
                       if p.is_file() and p.name.lower() != "readme.md")
        if files:
            lines.append(f"- 자사 자산({assets}): {', '.join(files)}")
    return "\n".join(lines)


def _master_subject_title(run: Path) -> str | None:
    analysis_dir = Path(run) / "analysis"
    if analysis_dir.is_dir():
        cards = sorted(analysis_dir.glob("*_분석카드.md"))
        if cards:
            try:
                first_line = cards[0].read_text(encoding="utf-8", errors="replace").splitlines()[0]
            except OSError:
                first_line = ""
            if "—" in first_line:
                title = first_line.split("—", 1)[1].strip()
                if title:
                    return title
    brief_path = Path(run) / "brief.md"
    if brief_path.is_file():
        for ln in brief_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.strip():
                return ln.strip().lstrip("#").strip()
    return None


def _master_subject_block(run: Path) -> str:
    run = Path(run)
    lines = ["### (3) 주제 — 공고명·핵심 메시지"]
    title = _master_subject_title(run)
    lines.append(f"- 공고명/제목: {title or f'(미상 — run명 {run.name}으로 대체)'}")
    gov = None
    try:
        import message_map
        mm = message_map.load(run)
        if mm is not None:
            gov = message_map.governing_text(mm)
    except Exception:
        mm = None
    if gov:
        lines.append(f"- 핵심 메시지(governing, message_map): {gov}")
    else:
        lines.append("- 핵심 메시지: (아직 message_map 없음 — 있으면 다음 번들부터 자동 동봉)")
    return "\n".join(lines)


def resolve_master_refs(run: Path) -> tuple[list[str], str]:
    run = Path(run)
    global_dir = run / "imagedeck_refs" / "global"
    found = _scan_ref_images(global_dir)
    if found:
        return found, "global"
    found = _scan_ref_images(SEED_REFS_DIR)
    if found:
        return found, "seed"
    return [], "none"


def _master_reference_block(run: Path) -> str:
    lines = ["### (4) 레퍼런스 — 3계층(run 전체 > 시드) 경로 목록"]
    refs, source = resolve_master_refs(run)
    if not refs:
        lines.append("(레퍼런스 없음 — 자립 지시로 진행하되, 확정 시안을 이후 시리즈 레퍼런스로 등록한다.)")
    else:
        tag = " (기본값 - 교체 가능)" if source == "seed" else ""
        lines.append(f"- 출처: {source}{tag}")
        lines.extend(f"  - {r}" for r in refs)
    return "\n".join(lines)


def _master_box_block(run: Path) -> str:
    try:
        import body_refs
        items = [i for i in body_refs.load(run)["items"] if "box" in (i.get("roles") or [])]
    except Exception:
        items = []
    if not items:
        return ""
    lines = ["", "", "### 상자 레퍼런스 (07 — 덱 전체의 카드·칸 머리·띠 모양)",
             "아래 그림의 상자 **모양과 색 자리**를 맞춤 테마(`theme/theme.css`)의 카드·칸 머리·띠에 옮겨라 — 테두리 유무와 굵기, "
             "그림자, 모서리, 칸 머리 모양·질감, 어느 부분에 색이 들어가는지. 색 자체는 빌리지 않고 색 가족 변수로 둔다(아래 「색 가족과 상자」)."]
    lines += [f"- {Path(run) / body_refs.BODY_DIR / i['file']}" + (f" — {i['note']}" if i.get("note") else "") for i in items]
    return "\n".join(lines)


_MASTER_KNOWLEDGE_BLOCK = """### (5) 디자인지식 pull — 능동 조회(자동 주입 아님)
`pull-knowledge/디자인지식/`을 능동 조회하라(wireframe·디자인 고도화 루프와 같은 기존 pull
프로토콜 — 필드가 요구할 때 세션이 직접 검색해 인용한다, 자동 배선 아님). 특히 배경·여백·
강조색 판단의 근거 카드(예: `챕터-간지-여백`·`강조색-하나-나머지-무채색`)를 찾아 무드·배경
방향을 정하는 근거로 삼아라. 카드가 없으면 지어내지 말고 없다고 명시하라(catalog_gap과 같은
정직화 원칙). 디자인을 점검하는 스킬이 있으면 활용해 시안을 스스로
비평·정련하라."""


_MASTER_PROMPT_TEMPLATE = """# 마스터 디자인 시안 프롬프트 (imagedeck --master-bundle)

> 자기완결 브리핑 — 이 파일 하나만으로 마스터 시안(공통 배경 + 「슬라이드 프레임」 조립 + 대표 장 1~2개 실물)을
> 만들 수 있어야 한다. **내용(storyline) 유무와 무관하게 동작한다** — storyline이 아직 없으면
> 대표 장 시안은 표지 + 샘플 본문(가상 제목·불릿)으로 만든다(내용 의존 금지 — 디자인 선행 루트).

## 입력함(복합 브리핑)

{institution_block}

{company_block}

{subject_block}

{reference_block}

{knowledge_block}

## 지시

0. 레퍼런스가 있으면 **구조를 읽어 온다** — 배경 모양(전폭 제목 띠·짙은 간지·밝은 본문), 대비, 무엇이
   바뀔 때 색이 바뀌는지(단락·장 종류). 색은 레퍼런스에서 읽은 값을 적용안으로 내되, 사람이 「레퍼런스와 룩」에서 키
   컬러를 정했으면 강조색은 그 색을 쓴다. 사람은 07에서 이 적용안을 그림으로 보고, 색·모양을 바꾸고 싶으면 채팅으로
   말한다 — 그러면 이 파일(master_design.json)을 고쳐 다시 go 하면 07에 다시 보인다.
1. 위 다섯 요소를 종합해 시각적 축을 판단하라: 발주처 브랜드가 강하면 **발주처축**, 자사
   아이덴티티가 강하면 **자사축**, 둘 다 약하고 주제가 뚜렷하면 **주제축**.
2. 축이 하나로 수렴하지 않고 갈리면(예: 발주처 색과 자사 색이 충돌) **복수 후보안**을 제시하라
   ({axis_labels} 중 갈리는 축 전부 — 후보마다 look 서술 한 문단 + 대표 장 시안 1장). 최종 선택은
   회의(대시보드/채팅)에서 사람이 한다 — 세션이 임의로 하나를 확정하지 않는다.
3. 산출물:
   - **전 장 공유 배경 PNG**(선택 — 필요하면 생성하라. 이미지 생성 능력으로, 코드 드로잉 금지):
     캔버스 전체 크기(위 캔버스 px와 동일), 그 위에 헤더·본문·푸터 텍스트가 얹혀도 읽히도록
     **저대비·여백 중심**(진한 무늬·강한 대비 지양 — 본문을 방해하지 않는 것이 최우선). 확정하면
     `background`에 경로를 적는다(모든 장이 공유 — chrome_contract.chrome.frame.image로 동결).
   - **코너 장식 후보**(선택 — 필요하면 1개 이상): 이미지 생성 능력으로만 그린다(코드 드로잉
     금지). **투명 배경 선호**(PNG 알파 채널 — 코너에 자연스럽게 얹히도록). 투명 배경이 어려우면
     위 배경색과 맞춘 사각 이미지로 폴백해도 된다(폴백 여부는 사람이 판단). 확정하면
     `decor_slots`에 위치별로 적는다(chrome_contract.decor_slots로 동결 — 코너 장식 등 배경 외
     자산).
   - 「슬라이드 프레임」 조립(헤더·푸터·프레임이 배경/색과 어울리는지) 시안.
   - 대표 장 1~2개 실물 시안 이미지(표지 + 샘플 본문 1장 — 내용 확정 전이면 가상 제목/불릿,
     확정 후면 실제 스토리라인 1장을 써도 된다).
   - `{master_design_name}`(스키마는 아래) — 후보가 여럿이면 최종 선택 1건만 기록한다(선택
     근거는 chosen_axis·sources에 남긴다).

## `{master_design_name}` 스키마

```json
{{
  "look": "무드·색·삽화 방향을 문장으로 서술 (예: '따뜻하고 부드럽게. 손그림풍 플랫 선화, 강조색 하나만 채도 높게'). **슬라이드 바탕의 색·무늬·곡면은 배경 계획에만 적는다**(그림 지시문에 실리면 본문 그림이 바탕을 또 그린다). **상자 모양(모서리·테두리·칸 머리·결론 띠)은 여기 적지 않는다** — 「상자 디자인」 레퍼런스가 있으면 box_look에 따로 적는다",
  "density": "standard | spacious | dense",
  "assets": ["대표 장 시안 이미지 경로(run 상대 또는 절대), ..."],
  "background": "전 장 공유 배경 PNG 경로(선택 — run 상대 또는 절대, 캔버스 전체 크기)",
  "decor_slots": [
    {{"id": "corner", "image": "코너 장식 PNG 경로(run 상대 또는 절대)", "anchor": "top-right",
      "offset_x": 0, "offset_y": 0, "width": 120, "opacity": 1.0}}
  ],
  "chosen_axis": "발주처축 | 자사축 | 주제축 | null",
  "sources": ["이 판단에 쓴 입력 요소(예: institution_research.json, companies/<id>/profile.json, seed 레퍼런스)"],
  "knowledge_used": {{"cards": ["반영한 지식 카드 슬러그", "..."],
                       "web": [{{"url": "https://...", "purpose": "용도 한 줄"}}]}}
}}
```

- `density`: standard(기본 분량 밴드 유지) · spacious(여백형 — 밴드보다 적은 글자 지향) ·
  dense(밀집형 — 밴드보다 많은 정보 지향). standard가 아니고 스토리라인이 이미 있으면 상류에
  "분량 밴드 재조정 → A5 부분 재생성 권장" 경고가 표면화된다(차단 아님).
- `assets`는 실재하는 파일이어야 한다(`--master-apply`가 존재 검증).
- `background`·`decor_slots`는 **둘 다 선택**이다(생략하면 기존 「슬라이드 프레임」 그대로 — 계약 바이트 동일).
  지정하면 `--master-apply`가 디자인 타임 1회 생성 → 사람 검수를 거친 것으로 보고 그대로
  `chrome_contract`에 동결한다(이후 모든 장의 compose가 이 배경·장식을 그린다 — 재생성 없이
  재사용). `decor_slots[].anchor`는 `top-left`/`top-right`/`bottom-left`/`bottom-right` 중
  하나, `image`·`width`는 필수(둘 다 파일 실재 검증). `image`·`background`는 실재하는 파일이어야
  한다(`--master-apply`가 검증).

## 적용

시안이 정해지면 저장 후:
`python proposal_system/scripts/proposal_pipeline.py imagedeck --master-apply --file <{master_design_name} 경로> --run {run_name}`
"""


def _plan_slides(run: Path, skin: dict | None = None) -> tuple[list[dict], dict[str, str]]:
    run = Path(run)
    if not (run / "storyline.json").is_file():
        return [], {}
    if skin is None:
        skin = (design_contract.load(run) or {}).get("chrome_contract") or {}
    slides, _ = _apply_deck_overrides((_load_json(run / "storyline.json") or {}).get("slides") or [], run)
    return slides, background_plan.classes_of(slides, lambda s: slide_class(s, skin))


def background_plan_applies(run: Path) -> bool:
    import pipeline_state
    if pipeline_state.render_route(Path(run))[0] != "image_infographic":
        return False
    skin = (design_contract.load(run) or {}).get("chrome_contract") or {}
    return bool(skin.get("slide_classes")) and bool(_plan_slides(run, skin)[0])


def _background_sections(run: Path) -> str:
    slides, classes = _plan_slides(run)
    wf = run / "wireframe.json"
    return "\n\n".join(["\n---\n\n# 배경 계획", background_plan.content_block(
        slides, classes, _load_json(wf) if wf.is_file() else None),
        background_plan.reference_block(run),
        background_plan.plan_prompt(run.name, MASTER_DESIGN_NAME)])


def build_master_prompt(run: Path, *, skins_dir: Path) -> str:
    run = Path(run)
    profile = gates.load_config(run)["profile"]
    _kb = (_MASTER_KNOWLEDGE_BLOCK if knowledge_ledger.local_dir() is None
           else "### (5) 디자인지식\n배경·여백·강조색을 정한 근거를 아래 카드에서 찾는다. 맞는 카드가 없으면 지어내지 말고 없다고 적는다.")
    knowledge_block = _kb + "\n\n" + knowledge_ledger.handoff_block(
        run, "master_design", profile
    )
    text = _MASTER_PROMPT_TEMPLATE.format(
        institution_block=_master_institution_block(run, skins_dir),
        company_block=_master_company_block(run),
        subject_block=_master_subject_block(run),
        reference_block=_master_reference_block(run),
        knowledge_block=knowledge_block,
        axis_labels="/".join(_MASTER_AXIS_LABELS),
        master_design_name=MASTER_DESIGN_NAME,
        run_name=run.name,
    )
    text = text + "\n\n" + THEME_VOCAB
    text = text + _master_box_block(run)
    if theme_ref.has_refs(run):
        text = text + theme_ref.prompt_block(run) + _structure_sample()
    return text + _background_sections(run) if background_plan_applies(run) else text


def master_bundle(run: Path, *, skins_dir: Path) -> dict:
    run = Path(run)
    prompt = build_master_prompt(run, skins_dir=skins_dir)
    out = run / MASTER_PROMPT_NAME
    out.write_text(prompt, encoding="utf-8")
    refs, refs_source = resolve_master_refs(run)
    sel = _master_company_selection(run)
    return {
        "prompt": str(out),
        "institution_present": (run / "institution_research.json").is_file(),
        "company_present": bool(sel and sel.get("company_id")),
        "refs_source": refs_source,
        "refs_count": len(refs),
        "content_present": (run / "storyline.json").is_file(),
        "background_plan": background_plan_applies(run),
    }


def validate_master_design(doc: Any, run: Path) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(doc, dict):
        return {"errors": ["master_design.json이 객체가 아니다"], "warnings": []}
    look = doc.get("look")
    if not look or not isinstance(look, str) or not look.strip():
        errors.append("look 없음 — 무드·색·배경 방향 서술은 필수다")
    density = doc.get("density", "standard")
    if density not in DENSITY_VALUES:
        errors.append(f"density={density!r} — {DENSITY_VALUES} 중 하나여야 한다")
    assets = doc.get("assets") or []
    if not isinstance(assets, list):
        errors.append("assets가 배열이 아니다")
    else:
        if not assets and not doc.get(background_plan.PLAN_KEY):
            warnings.append("assets 비어있음 — 대표 장 시안 이미지 없이 확정한다(권장하지 않음)")
        for a in assets:
            p = Path(a)
            if not p.is_absolute():
                p = Path(run) / a
            if not p.is_file():
                errors.append(f"assets 파일 없음: {a}")
    chosen_axis = doc.get("chosen_axis")
    if chosen_axis is not None and chosen_axis not in _MASTER_AXIS_LABELS:
        warnings.append(
            f"chosen_axis={chosen_axis!r} — 관례 어휘{_MASTER_AXIS_LABELS} 밖(자유 서술 허용, 표면화만)"
        )


    background = doc.get("background")
    if background is not None:
        if not isinstance(background, str) or not background.strip():
            errors.append("background가 문자열이 아니다")
        else:
            p = Path(background)
            if not p.is_absolute():
                p = Path(run) / background
            if not p.is_file():
                errors.append(f"background 파일 없음: {background}")


    decor_slots = doc.get("decor_slots")
    if decor_slots is not None:
        if not isinstance(decor_slots, list):
            errors.append("decor_slots가 배열이 아니다")
        else:
            for i, slot in enumerate(decor_slots):
                if not isinstance(slot, dict):
                    errors.append(f"decor_slots[{i}]가 객체가 아니다")
                    continue
                slot_id = str(slot.get("id") or f"decor{i}")
                anchor = slot.get("anchor")
                if anchor not in _DECOR_ANCHORS:
                    errors.append(
                        f"decor_slots '{slot_id}': anchor 미지원({anchor!r}) — "
                        f"{list(_DECOR_ANCHORS)} 중 하나여야 한다"
                    )
                image = slot.get("image")
                if not image:
                    errors.append(f"decor_slots '{slot_id}': image 경로 없음")
                else:
                    p = Path(str(image))
                    if not p.is_absolute():
                        p = Path(run) / image
                    if not p.is_file():
                        errors.append(f"decor_slots '{slot_id}': 이미지 없음({image})")
                if not slot.get("width"):
                    errors.append(f"decor_slots '{slot_id}': width 없음")

    _fe, _fw = theme_ref.validate_features(doc, Path(run))
    errors += _fe
    warnings += _fw
    errors += theme_ref.validate_title_emphasis(doc)

    plan = doc.get(background_plan.PLAN_KEY)
    if plan is not None:
        skin = (design_contract.load(Path(run)) or {}).get("chrome_contract") or {}
        if not skin.get("slide_classes"):
            errors.append("배경 계획은 디자인 계약(design_contract.json)이 있어야 적용된다 - 먼저 go로 동결하라")
        else:
            slides, classes = _plan_slides(Path(run), skin)
            refs = bool(background_plan.load_sources(Path(run))
                        or _scan_ref_images(Path(run) / "imagedeck_refs" / "global"))
            e, w = background_plan.validate(plan, Path(run), slides, classes, refs)
            errors += [f"배경 계획: {x}" for x in e]
            warnings += [f"배경 계획 확인: {x}" for x in w]
            if not e:
                try:
                    for s in background_plan.attach(slides, {**skin, background_plan.PLAN_KEY: plan}):
                        resolve_slide_layout(skin, canvas_dims(skin), s)
                except ImagedeckError as exc:
                    errors.append(f"배경 계획: {exc}")
        if re.search(r"\d\s*장|간지|표지|단락마다|단락별", str(look or "")):
            warnings.append("배경 계획 확인: look은 모든 본문 그림 프롬프트에 실린다 - 특정 장이나 간지 이야기는 "
                            "배경 계획으로 옮기고 전체에 공통인 분위기만 남겨라")
        if background:
            warnings.append("background(전 장 공유 배경)는 배경 계획이 있으면 쓰이지 않는다")
    return {"errors": errors, "warnings": warnings}


def register_master_refs(run: Path, assets: list[str]) -> list[str]:
    import shutil
    run = Path(run)
    dest_dir = run / "imagedeck_refs" / "global"
    dest_dir.mkdir(parents=True, exist_ok=True)
    registered: list[str] = []
    for a in assets or []:
        src = Path(a)
        if not src.is_absolute():
            src = run / a
        if not src.is_file():
            continue


        name = src.name if _is_strict_ref(src.name) else f"{src.stem}.strict{src.suffix}"
        dest = dest_dir / name
        if dest.exists() and dest.resolve() != src.resolve():
            stem, suf = Path(name).stem, src.suffix
            i = 1
            while (dest_dir / f"{stem}_master{i}{suf}").exists():
                i += 1
            dest = dest_dir / f"{stem}_master{i}{suf}"
        if dest.resolve() != src.resolve():
            shutil.copy2(src, dest)
        registered.append(str(dest.relative_to(run)))
    return registered


MASTER_ASSETS_DIR = "imagedeck/design_assets"


def register_master_assets(run: Path, *, background: str | None,
                            decor_slots: list[dict] | None) -> tuple[str | None, list[dict]]:
    import shutil
    run = Path(run)
    dest_dir = run / MASTER_ASSETS_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)

    def _copy_in(rel: str) -> str:
        src = Path(rel)
        if not src.is_absolute():
            src = run / rel
        if not src.is_file():
            return rel
        dest = dest_dir / src.name
        if dest.exists() and dest.resolve() != src.resolve():
            stem, suf = src.stem, src.suffix
            i = 1
            while (dest_dir / f"{stem}_m{i}{suf}").exists():
                i += 1
            dest = dest_dir / f"{stem}_m{i}{suf}"
        if dest.resolve() != src.resolve():
            shutil.copy2(src, dest)
        return str(dest.relative_to(run)).replace("\\", "/")

    bg_rel = _copy_in(background) if background else None
    resolved_decor: list[dict] = []
    for slot in decor_slots or []:
        s = dict(slot)
        if s.get("image"):
            s["image"] = _copy_in(str(s["image"]))
        resolved_decor.append(s)
    return bg_rel, resolved_decor


def _class_note(layout: dict) -> str:
    ch = layout["chrome"]
    if layout["image"] == "full":
        return ("FULL canvas image (deck_class=full_image, edge-to-edge hero) - draw the complete "
                "slide including the title area. HTML adds only a translucent footer overlay "
                "(project name, page number) on top - do not reserve space for it.")
    if ch["header_h"] > 0 or ch["footer_h"] > 0:
        bm = layout.get("body_margin") or {}
        margin_note = ""
        if any(bm.get(k) for k in ("x", "top", "bottom")):
            margin_note = (f" Draw content EDGE-TO-EDGE on the canvas - do NOT add outer "
                           f"margins/padding; the HTML slot reserves consistent margins "
                           f"(left/right {bm.get('x', 0)}px, top {bm.get('top', 0)}px, "
                           f"bottom {bm.get('bottom', 0)}px) for every page.")
        return ("BODY ONLY (hybrid chrome). Do NOT draw: section badge, slide title, subtitle, "
                "page number, logos, chrome bands, or flag ribbons ([예시]/[검토요망] banners) - "
                "the HTML chrome renders all of those. In-body text stays verbatim, including "
                "[예시] prefixes inside cards. The bottom summary band (outputs) IS body content - "
                "draw it when bound." + margin_note)
    return "Full canvas (no HTML chrome) - draw the complete slide."


def _flow_lines(flow: Any) -> list[str]:
    kind = flow.get("kind") if isinstance(flow, dict) else None
    if kind == "build":
        return ["Reading flow: 변화·수치·원리가 주인공인 장이다. 도표(또는 장면) 하나가 화면을 이끌게 하라.",
                "- 변화의 끝 모습 한 장으로 단순하게 그린다.",

                "- 크고 작음·많고 적음은 막대 길이나 크기로 **보여 줘라**. 다만 정본에 없는 숫자·눈금 글자는 적지 마라.",
                "- 장식 삽화로 도표를 가리지 않는다."]
    if kind == "reveal":
        return ["Reading flow: 글 한 덩어리만 남기는 장이다. 나머지는 여백으로 둔다.",
                "- 여백도 비운 흰 종이가 아니다. 바탕은 다른 장의 칸과 같은 옅은 색으로 캔버스 전체를 채운다."]
    return []


def _layout_instruction(wf_slide: dict | None, slide: dict) -> str:
    if wf_slide:
        frame = wf_slide.get("frame", "?")
        slots = wf_slide.get("slots") or []
        principles = wf_slide.get("principles") or []
        lines = [f"Frame: {frame}"]
        for slot in slots:
            piece = slot.get("piece", "?")
            size = slot.get("size", "?")
            bind = slot.get("binds") or slot.get("data") or "-"
            lines.append(f"- slot: piece={piece} size={size} binds/data={bind}")
        if principles:
            lines.append("Principles: " + " | ".join(str(p) for p in principles))
        lines += _flow_lines(wf_slide.get("flow"))
        return "\n".join(lines)

    tid = slide.get("template_id") or "executive_summary"
    return (f"No wireframe. Infer layout from storyline template_id='{tid}' and fields.\n"
            f"Template mapping: executive_summary=주장+3~4근거카드 | portfolio_cases=사례카드+지표 | "
            f"strategy_pillars=동일크기 3카드 | process_steps=번호단계+화살표 | "
            f"data_interpretation=수치비교+해석 | org_roles=조직연결.")


def _one_prompt(slide: dict, wf_slide: dict | None, wf_mode: str, wf_res: str,
                image_skin: dict, chrome_skin: dict, full_skin: bool, dims: dict,
                refs: list[str], refs_source: str, n: Any, variant: str | None,
                slug: str, layout: dict, art_look: str | None = None,
                ref_set: dict | None = None, measured: dict | None = None,
                run: Path | None = None) -> tuple[str, dict]:
    fields = slide.get("fields") or {}
    have, missing = _missing_binds(wf_slide, fields)
    if missing and run is not None:
        dfields = _deck_fields(run, n)
        if any(k in dfields for k in missing):
            fields = {**dfields, **fields}
            have, missing = _missing_binds(wf_slide, fields)
    flags = _flags_of(slide)
    gen = layout["expected_px"]
    exp = dims["export"]
    ch = layout["chrome"]
    variant_tag = f" [{variant}]" if variant else ""
    out_name = f"{int(n):02d}{variant or ''}_{slug}.png" if str(n).isdigit() else f"{n}{variant or ''}_{slug}.png"

    missing_note = ""
    if missing:
        missing_note = (f"\n- these slots have no content — leave them out and do not draw any placeholder, tag or "
                        f"'[검토요망]' text in the image (내용 없는 칸은 그리지 말 것): {', '.join(missing)}")
    binds_lines = []
    for k in have:
        binds_lines.append(f"- OK  {k}: {json.dumps(fields.get(k), ensure_ascii=False)[:80]}")
    for k in missing:
        binds_lines.append(f"- (내용 없음 — 그리지 말 것)  {k}")
    binds_block = "\n".join(binds_lines) if binds_lines else "- (binds 없음 - storyline 직접 출력)"


    background = slide.get("_background")
    if background:

        measured = None
        if background["kind"] == "band" and ch["header_h"]:
            brand = _brand(run) if run else {}
            t = _band_text(slide, ch["header_h"], exp["w"] - 2 * layout["frame_w"],
                           bool(brand.get("proposer_logo")), brand.get("proposer_name") or "")
            measured = {"badge_px": 20, "title_px": t["title_px"]}
    if art_look and layout["image"] == "body" and (background or _plain_base(run, chrome_skin, background)):
        art_look = box_look.without_slide_bg(art_look)
    if art_look and any("box" in r["roles"] for r in (ref_set or {}).get("body") or []):
        art_look = (box_look.look_only(art_look) + " 상자의 모양은 아래 「상자 디자인」 레퍼런스가 정한다").strip()

    if art_look and any("style" in r["roles"] for r in (ref_set or {}).get("body") or []):
        art_look = (f"{art_look} - 이 장에는 본문 「이미지 화풍」 레퍼런스가 있다: 선·아이콘·삽화를 그리는 방식은 그 레퍼런스가 "
                    "먼저이고, 이 룩에서는 색과 분위기만 참고한다")
    if art_look and run is not None:
        art_look += recolor.note(Path(run), art_look)
    run_rules = None
    if run is not None:
        meta_c = (design_contract.load(Path(run)) or {}).get("meta") or {}
        if "run_generation_rules" in meta_c:
            run_rules = meta_c["run_generation_rules"]
        else:
            ov_path = Path(run) / design_contract.RUN_OVERRIDES_NAME
            try:
                run_rules = (json.loads(ov_path.read_text(encoding="utf-8")) or {}).get("generation_rules") \
                    if ov_path.is_file() else None
            except (OSError, ValueError, AttributeError):
                run_rules = None
    if background and run is not None and (background.get("colors") or {}).get("accent") and look.key_color(run):

        background = {**background, "colors": {k: v for k, v in background["colors"].items() if k != "accent"}}
    design_section = _design_section(chrome_skin, image_skin, layout, art_look, measured, background,
                                     run_rules, _plain_base(run, chrome_skin, background))
    if ref_set is None:
        ref_set = {"frame": [], "frame_source": None, "design": list(refs or []),
                   "design_source": refs_source if refs_source in ("seed", "cli", "slide", "global") else None,
                   "source": refs_source}
        if refs_source == "deck_preview":
            ref_set.update(frame=list(refs or []), frame_source="deck_preview", design=[], design_source=None)


    min_font = (chrome_skin.get("typography") or {}).get("minimum_body_size", 22)
    constraints_block = _CONSTRAINTS.format(
        gen_w=gen["w"], gen_h=gen["h"], missing_note=missing_note, min_font=min_font,
        slugA=f"{n}A_{slug}.png", slugB=f"{n}B_{slug}.png")


    knowledge_carry = design_knowledge_cards.carry_knowledge(
        (wf_slide or {}).get("knowledge_cards") if wf_slide else None
    )


    slide_public = {k: v for k, v in slide.items() if k not in _PROMPT_WORKING_KEYS}
    km_meta, km_said = None, False
    _art_note = str(slide.get("art_note") or "").strip()

    _followed = str(((wf_slide or {}).get("layout_ref") or {}).get("followed") or "").strip()
    if _followed and (ref_set or {}).get("body"):
        _art_note = "\n".join(x for x in (_art_note, f"「배치」 레퍼런스를 「슬라이드 배치」에 반영한 점: {_followed}") if x)
    if run is not None:
        try:
            import ref_board
            _rb = ref_board.image_note(Path(run), n)
        except Exception:
            _rb = None
        if _rb:
            _art_note = "\n".join(x for x in (_art_note, _rb) if x)
        if page_structure.said(run, slide):
            km_said = True
            _art_note = "\n".join(x for x in (_art_note, page_structure.SAID_LINE) if x)
            slide_public.pop("message", None)
        _km = page_structure.image_line(Path(run), slide, sketch=bool((ref_set or {}).get("underlay")))
        if _km and (ref_set or {}).get("draft"):
            _km = page_structure.body_line(Path(run), slide, overlay=True)
        elif _km:
            km_meta = {"line": _km, "overlay_line": page_structure.body_line(Path(run), slide, overlay=True), "overlay_rule": _HTML_TEXT_RULE}
            constraints_block = constraints_block.replace(_HTML_TEXT_RULE, km_draw.TITLE_ONLY)
        if _km:
            _art_note = "\n".join(x for x in (_art_note, _km) if x)
        _ty = typoset.image_line(Path(run))
        if _ty:
            _art_note = "\n".join(x for x in (_art_note, _ty) if x)
    art_note_block = (
        f"\nArt-direction note (storyline art_note — 의도 참고. 색·형태 결정값은 design contract가 우선):\n"
        f"{_art_note}\n" if _art_note else ""
    )
    body = _PROMPT_TEMPLATE.format(
        label=slide.get("title") or f"장 {n}",
        n=n, variant_tag=variant_tag,
        gen_w=gen["w"], gen_h=gen["h"], exp_w=exp["w"], exp_h=exp["h"],
        header_h=ch["header_h"], footer_h=ch["footer_h"],
        wf_mode=wf_mode, wf_res=wf_res,
        art_note_block=art_note_block,
        illustration_line=_illustration_line(ref_set) + "\n" + scene.prompt_lines(run, json.dumps(slide_public, ensure_ascii=False)),
        storyline_json=json.dumps(slide_public, ensure_ascii=False, indent=2),
        wireframe_json=(json.dumps({k: v for k, v in wf_slide.items() if k not in _WF_WORKING_KEYS},
                                   ensure_ascii=False, indent=2) if wf_slide else "none"),
        design_section=design_section,
        reference_block=_reference_block_set(ref_set),
        flags=(", ".join(flags) if flags else "(없음)"),
        class_note=_class_note(layout),
        layout_instruction=_layout_instruction(wf_slide, slide) + (
            "\n\n" + _dg if (_dg := diagram.image_block(diagram.for_slide(Path(run), n), bool((ref_set or {}).get("underlay"))) if run is not None else "") else ""),
        constraints_block=constraints_block,
        binds_block=binds_block,
        slides_dir=SLIDES_DIR, out_name=out_name,
    )
    d_note = drawing_note.load(run, n, wf_slide, ref_set.get("underlay_via"))
    body = drawing_note.put(body, d_note)
    if run is not None:
        _kc = look.prompt_block(run, kind="image")
        if _kc:
            body += "\n\n" + _kc + "\n"

    meta = {
        "n": n, "slug": slug, "variant": variant,
        "out_name": out_name,
        "expected_px": {"w": gen["w"], "h": gen["h"]},
        "deck_class": layout["cls"],
        "image_scope": layout["image"],
        "chrome": dict(layout["chrome"]),
        "frame_w": layout["frame_w"],
        "body_margin": dict(layout["body_margin"]),
        "wireframe_applied": wf_slide is not None,
        "wireframe_resolution": wf_res,
        "binds": have, "missing_binds": missing,
        "flags": flags,
        "full_skin": full_skin,
        "references": refs,
        "references_source": refs_source,

        "references_frame_source": ref_set.get("frame_source"),
        "frame_attached": bool(ref_set.get("frame_attached")),
        "references_design_source": ref_set.get("design_source"),
        "frame_measured": bool(measured),


        "knowledge_carried": {
            "cards": len([c for c in knowledge_carry["cards"] if c.get("found")]),
            "images": len(knowledge_carry["images"]),
            "missing": knowledge_carry["missing"],
        },
        "drawing_note": drawing_note.meta(d_note),
    }
    if km_meta:
        meta["km"] = km_meta
    if km_said:
        meta["km_said"] = True
    if background:
        meta["background"] = background["id"]
    if ref_set.get("body"):
        meta["body_refs"] = [{k: r[k] for k in ("file", "path", "roles", "note", "scope")} for r in ref_set["body"]]
    return body, meta


def _load_deck_overrides(run: Path) -> dict:
    path = run / DECK_OVERRIDES_NAME
    if not path.exists():
        return {}
    try:
        data = _load_json(path)
    except (OSError, json.JSONDecodeError) as e:
        raise ImagedeckError(f"{DECK_OVERRIDES_NAME} 파싱 실패: {e}") from e
    return data or {}


def _apply_deck_overrides(slides: list[dict], run: Path) -> tuple[list[dict], list[dict]]:
    slides = slide_form.apply(slides, run)
    overrides = _load_deck_overrides(run).get("slides") or {}
    if not overrides:
        return slides, []
    remaining = {str(k): v for k, v in overrides.items()}
    applied: list[dict] = []
    out: list[dict] = []
    for slide in slides:
        n = slide.get("n")
        ov = remaining.pop(str(n), None)
        if not ov:
            out.append(slide)
            continue
        bad = [k for k in ov if k not in _DECK_OVERRIDE_ALLOWED_KEYS]
        if bad:
            raise ImagedeckError(
                f"{DECK_OVERRIDES_NAME} 장 {n}: 허용되지 않는 키 {bad} - "
                f"허용 키는 {sorted(_DECK_OVERRIDE_ALLOWED_KEYS)}뿐이다(콘텐츠 필드는 storyline "
                "재동결(go)로 바꾸라 - 이 채널은 마무리 타임 디자인 미세조정 전용이다)."
            )
        new_slide = dict(slide)
        keys_applied: list[str] = []
        category = "a"
        if "style_variant" in ov:
            new_slide["style_variant"] = ov["style_variant"]
            keys_applied.append("style_variant")
        if "background_image" in ov:
            fields = dict(new_slide.get("fields") or {})
            fields["background_image"] = ov["background_image"]
            new_slide["fields"] = fields
            keys_applied.append("fields.background_image")
        if "chrome_override" in ov:
            merged = dict(new_slide.get("chrome_override") or {})
            merged.update(ov["chrome_override"] or {})
            new_slide["chrome_override"] = merged
            keys_applied.append("chrome_override")
            category = "b"
        if "deck_class" in ov:
            new_slide["deck_class"] = ov["deck_class"]
            keys_applied.append("deck_class")
            category = "b"
        out.append(new_slide)
        applied.append({"n": n, "category": category, "keys": keys_applied})
    if remaining:
        raise ImagedeckError(
            f"{DECK_OVERRIDES_NAME}: storyline에 없는 장 번호 {sorted(remaining)} - 오타를 "
            "확인하라(장 번호는 storyline.json의 slides[].n과 일치해야 한다)."
        )
    return out, applied


def bundle(run: Path, skin_path: "Path | None" = None, wireframe_mode: str = "auto",
           refs: list[str] | None = None, ab_slides: set | None = None) -> dict:
    run = Path(run)
    storyline_path = run / "storyline.json"
    if not storyline_path.exists():
        raise ImagedeckError(f"storyline.json 없음: {storyline_path} (먼저 go로 스토리라인 확정)")
    storyline = _load_json(storyline_path)
    slides = storyline.get("slides") or []
    if not slides:
        raise ImagedeckError("storyline.slides가 비어 있다.")


    slides, deck_overrides = _apply_deck_overrides(slides, run)
    slides = _drop_resolved(slides, _resolved_tags(run, slides))

    wf_path = run / "wireframe.json"
    wireframe = _load_json(wf_path) if wf_path.exists() else None
    wf_by_id = _wf_by_id(wireframe)

    contract = design_contract.load(run)
    if contract is not None:
        chrome_skin = contract.get("chrome_contract") or {}
        image_skin = contract.get("image_contract") or {}
        skin_label = (contract.get("meta") or {}).get("source") or "design_contract"
        skin_path_out: str | None = None


        full_skin = design_contract.is_full_skin(contract)


        art_look = (contract.get("art_direction") or {}).get("look")
    else:
        if skin_path is None:
            raise ImagedeckError(
                "design_contract.json도 skin_path도 없다 - go(B1)가 계약을 동결하거나 --skin을 지정하라."
            )
        chrome_skin = _load_json(skin_path)
        image_skin = chrome_skin
        skin_label = Path(skin_path).stem
        skin_path_out = str(skin_path)
        full_skin = True
        art_look = None
    slides = background_plan.attach(slides, chrome_skin)
    lost = background_plan.unassigned(slides, chrome_skin)
    if lost:
        raise ImagedeckError(
            f"배경이 정해지지 않은 장: {background_plan.fmt_slides(lost)} - 배경 계획 뒤에 장이 바뀌었다. "
            f"{MASTER_DESIGN_NAME}의 background_plan에 이 장을 넣고 imagedeck --master-apply를 다시 하라.")
    dims = canvas_dims(chrome_skin)
    cli_refs = refs or []
    frame_attach = load_frame_attach(run)
    ab_slides = ab_slides or set()

    prompts_dir = run / PROMPTS_DIR
    prompts_dir.mkdir(parents=True, exist_ok=True)

    for old in prompts_dir.glob("*.md"):
        old.unlink()
    _ensure_prompts_local_dir(run)
    verdicts = _design_verdicts(run)

    body_items = body_refs.load(run)["items"]
    body_notes: list[str] = list(body_refs.unreflected(run, wireframe).values()) if wireframe else []
    capture_notes: list[str] = []
    html_form_entries: list = []
    manifest_slides = []
    overflow_splits: list[dict] = []
    hasher = hashlib.sha256()
    for slide in slides:
        n = slide.get("n")
        slug = _slug(slide.get("title", ""), n)
        layout = resolve_slide_layout(chrome_skin, dims, slide)
        if layout["image"] == "none":
            if any(i["slides"] != "all" and str(n) in i["slides"] for i in body_items):
                body_notes.append(f"장 {n}: 본문 그림이 없는 장이라 본문 레퍼런스를 쓰지 않았다")


            manifest_slides.append({
                "n": n, "slug": slug, "variant": None,
                "render": "html", "deck_class": layout["cls"],
                "image_scope": "none", "chrome": dict(layout["chrome"]),
                "frame_w": layout["frame_w"],
                "flags": _flags_of(slide),
                "design_verdict": verdicts.get(str(n)),
                "design_signal_injected": False,
                "emphasis_signal_injected": False,
                "overlay_merged": False,
                "knowledge_carried": None,
            })
            if slide.get("_background"):
                manifest_slides[-1]["background"] = slide["_background"]["id"]
            continue
        is_manual_ab = n in ab_slides or str(n) in {str(x) for x in ab_slides}
        if slide.get("form_choice") in slide_form.HTML_LIKE:


            out_name = f"{int(n):02d}_{slug}.png" if str(n).isdigit() else f"{n}_{slug}.png"
            exp_px = layout["expected_px"] or {"w": dims["export"]["w"], "h": dims["export"]["h"]}
            _scope = layout["image"] if layout["image"] in ("body", "full") else "full"
            entry = {"n": n, "slug": slug, "variant": None, "out_name": out_name,
                     "render": "html_form", "form_choice": slide["form_choice"],
                     "expected_px": dict(exp_px), "deck_class": layout["cls"], "image_scope": _scope,
                     "chrome": dict(layout["chrome"]), "frame_w": layout["frame_w"],
                     "body_margin": dict(layout["body_margin"]), "flags": _flags_of(slide),
                     "design_verdict": verdicts.get(str(n)), "design_signal_injected": False,
                     "emphasis_signal_injected": False, "overlay_merged": False, "knowledge_carried": None}
            fname = f"{int(n):02d}.md" if str(n).isdigit() else f"{n}.md"
            if slide["form_choice"] == "drawn":

                body = _drawn_prompt_body(run, slide, n, exp_px, chrome_skin, wf_slide=resolve_wireframe(wf_by_id, n, wireframe_mode)[0])
                dp = run / slide_form.DRAWN_PROMPTS
                dp.mkdir(parents=True, exist_ok=True)
                (dp / fname).write_text(body, encoding="utf-8")
                entry["prompt_file"] = f"{slide_form.DRAWN_PROMPTS}/{fname}"
                entry["drawn_file"] = f"{slide_form.DRAWN_DIR}/{slide_form.drawn_name(n)}"
            else:
                body = (f"# {n}장 — {slide_form.CHOICES.get(slide['form_choice'], 'HTML 조판')}\n\n이 장은 이미지 모델이 "
                        "그리지 않는다. 검토 덱(deck.html)의 이 장을 그대로 찍어 싣는다(run 화면에서 장마다 고른 그리는 방식).\n")
                (prompts_dir / fname).write_text(body, encoding="utf-8")
                entry["prompt_file"] = f"{PROMPTS_DIR}/{fname}"
            entry["form_motion"] = bool(slide.get("form_motion"))
            hasher.update(body.encode("utf-8"))
            html_form_entries.append((slide, entry))
            manifest_slides.append(entry)
            continue

        wf_cap, wf_cap_res = resolve_wireframe(wf_by_id, n, wireframe_mode)
        bg_ = slide.get("_background") or {}
        colors_ = _slide_colors(chrome_skin, slide)
        capture = capture_slides.plan(
            run, slide, wf_cap, colors=colors_, base=(bg_.get("base") or [colors_.get("bg") or "F8F7F4"])[-1],
            family=(chrome_skin.get("typography") or {}).get("family") or "Pretendard")
        if capture:
            _, meta = _one_prompt(slide, wf_cap, wireframe_mode, wf_cap_res, image_skin, chrome_skin, full_skin,
                                  dims, [], "capture", n, None, slug, layout, run=run)
            meta.update(render="capture", capture=capture, design_verdict=verdicts.get(str(n)),
                        design_signal_injected=False, emphasis_signal_injected=False, overlay_merged=False)
            capture_notes += capture_slides.draw(run, [meta], _rasterize())["notes"]
        redraw = bool(capture) and capture_slides.mode(run, n) == "ai"
        panel = capture_slides.panel(run, meta["out_name"]) if redraw else None
        if redraw and not panel:
            redraw = False
            capture_notes.append(f"장 {n}: 다시 그릴 글 영역이 없어(또는 초안을 못 만들어) AI로 그리지 않는다")
        if capture and not redraw:
            fname = f"{int(n):02d}.md" if str(n).isdigit() else f"{n}.md"
            body = capture_slides.note_md(meta)
            (prompts_dir / fname).write_text(body, encoding="utf-8")
            hasher.update(body.encode("utf-8"))
            meta["prompt_file"] = f"{PROMPTS_DIR}/{fname}"
            manifest_slides.append(meta)
            if any(i["slides"] != "all" and str(n) in i["slides"] for i in body_items):
                body_notes.append(f"장 {n}: 실제 캡처를 쓰는 장이라 본문 레퍼런스를 쓰지 않았다")
            if _load_overlay(run, fname):
                capture_notes.append(f"장 {n}: {PROMPTS_LOCAL_DIR}/{fname}의 추가 지시는 캡처 장에 쓰이지 않는다")
            continue

        slide_variants: list[tuple[str | None, dict, str]]
        content_split = False
        split_notes: list[str] = []
        split_skip_reason: str | None = None
        if redraw:
            slide_variants = [(None, capture_slides.whole_slide(slide, None)[0], wireframe_mode)]
        elif is_manual_ab:
            slide_variants = [("A", slide, "off"), ("B", slide, "on")]
        else:

            need_split, split_detail = _needs_split(slide, layout, chrome_skin)
            if need_split:
                split = _split_slide_content(slide)
                if split is not None:
                    slide_a, slide_b, split_notes = split
                    content_split = True
                    slide_variants = [("A", slide_a, wireframe_mode), ("B", slide_b, wireframe_mode)]
                    overflow_splits.append({
                        "n": n, "reason": "; ".join(split_notes), **split_detail,
                    })
                else:
                    split_skip_reason = (
                        f"분량({split_detail['chars']}자)이 하한 폰트 용량 추정치"
                        f"({split_detail['capacity_at_min_font']}자)을 초과했지만 분할 가능한 "
                        "리스트형 fields/bullets가 없어 분할을 포기했다(단일 필드/스칼라뿐)."
                    )
                    slide_variants = [(None, slide, wireframe_mode)]
            else:
                slide_variants = [(None, slide, wireframe_mode)]
        for variant, v_slide, mode in slide_variants:
            wf_slide, wf_res = resolve_wireframe(wf_by_id, n, mode)
            wf_raw = wf_slide
            if redraw:
                wf_slide = capture_slides.whole_slide(slide, wf_slide)[1]


            ref_set = resolve_slide_ref_set(
                run, n, None if slide.get("_background") else layout["cls"],
                attach_frame=(frame_attach == "all" or str(n) in frame_attach))
            if cli_refs:
                ref_set.update(design=list(cli_refs), design_source="cli", source="cli")
            if body_items:
                mine, over = body_refs.for_slide(run, n, body_items)
                if over:
                    body_notes.append(f"장 {n}: 종류마다 {body_refs.MAX_PER_ROLE}장까지라 "
                                      f"붙이지 않은 그림이 있다: {', '.join(over)}")

                if any("style" in r["roles"] for r in mine) and ref_set["design_source"] in ("global", "seed"):
                    ref_set.update(design=[], design_source=None, source="body")
                ref_set.update(body=mine, has_skeleton=wf_slide is not None,
                               has_palette=bool(slide.get("_background")))
            if redraw:
                ref_set["draft"] = [str(run / capture_slides.ENGINE_DIR / meta["out_name"])]
            _via = slide.get("form_via") if slide.get("form_via") in slide_form.VIAS and not redraw else None
            ref_set["box_color"] = look.box_color_line(run)
            ref_set["box_text"] = box_look.lines(run) if any("box" in r["roles"] for r in ref_set.get("body") or []) else ""
            if _via:
                ref_set["body"] = sorted(ref_set.get("body") or [], key=lambda r: "box" not in r["roles"])
                ref_set["underlay"] = [str(run / slide_form.UNDERLAY_DIR / slide_form.underlay_name(n))]
                ref_set["underlay_via"] = _via
            slide_refs = _attach_order(ref_set)
            refs_source = ref_set["source"]
            body, meta = _one_prompt(v_slide, wf_slide, mode, wf_res, image_skin, chrome_skin,
                                     full_skin, dims, slide_refs, refs_source, n, variant, slug, layout,
                                     art_look=art_look, ref_set=ref_set,
                                     measured=load_frame_measure(run, n), run=run)

            meta.setdefault("body_refs", [])
            if _via:
                meta["underlay"] = {"via": _via, "png": f"{slide_form.UNDERLAY_DIR}/{slide_form.underlay_name(n)}",
                                    **({"src": f"{slide_form.DRAWN_DIR}/{slide_form.drawn_name(n)}"} if _via == "drawn" else {})}
                if _via == "drawn" and variant in (None, "A"):
                    _dp = run / slide_form.DRAWN_PROMPTS
                    _dp.mkdir(parents=True, exist_ok=True)
                    _dfn = f"{int(n):02d}.md" if str(n).isdigit() else f"{n}.md"
                    _dbody = slide_form.UNDERLAY_NOTE + "\n" + _drawn_prompt_body(run, slide, n, meta["expected_px"], chrome_skin, box=False, wf_slide=wf_raw, note=True)
                    (_dp / _dfn).write_text(_dbody, encoding="utf-8")
                    meta["underlay"]["prompt_file"] = f"{slide_form.DRAWN_PROMPTS}/{_dfn}"
            fname = f"{int(n):02d}{variant or ''}.md" if str(n).isdigit() else f"{n}{variant or ''}.md"
            if redraw:

                draft = str(capture_slides.panel_draft(run, meta["out_name"]))
                p_slide, p_wf = capture_slides.ai_slide(slide, wf_raw)
                p_body, p_meta = _one_prompt(
                    p_slide, p_wf, mode, wf_res, image_skin, chrome_skin, full_skin, dims, [draft] + slide_refs[1:],
                    refs_source, n, None, slug, {**layout, "expected_px": {"w": panel[2], "h": panel[3]}},
                    art_look=art_look, ref_set={**ref_set, "draft": [draft]}, run=run)
                p_file = f"{capture_slides.PANEL_DIR}/{fname}"
                (run / p_file).write_text(
                    p_body.replace(f"{SLIDES_DIR}/{meta['out_name']}", f"{capture_slides.PANEL_DIR}/{meta['out_name']}")
                    + capture_slides.ai_block({**meta, "capture": capture}), encoding="utf-8")
                meta.update(render="capture", capture=capture,
                            panel={"px": {"w": panel[2], "h": panel[3]}, "prompt_file": p_file,
                                   "references": p_meta["references"]})
                body = body.replace(f"{SLIDES_DIR}/{meta['out_name']}", f"{capture_slides.RAW_DIR}/{meta['out_name']}")
                body += capture_slides.whole_block(run, meta)
            if content_split:


                other = "B" if variant == "A" else "A"
                body += (
                    f"\n\n## 사전 분할 안내(bundle 결정론 분할)\n\n"
                    f"이 장은 분량 초과({split_notes})로 2장(A/B)으로 사전 분할됐다. 이 프롬프트는 "
                    f"{variant}편(전체 2장 중 1장)이다 - 나머지 절반은 별도 프롬프트({other}편)에서 "
                    "생성한다. 여기 담긴 콘텐츠만 그려라(나머지를 추측해 채우지 말 것).\n"
                )


            verdict = verdicts.get(str(n))
            signal_block = _design_signal_block(verdict)
            if signal_block:
                body += signal_block
            meta["design_verdict"] = verdict
            meta["design_signal_injected"] = bool(signal_block)


            emphasis_block = _emphasis_signal_block(v_slide)
            if emphasis_block:
                body += emphasis_block
            meta["emphasis_signal_injected"] = bool(emphasis_block)


            body, overlay_merged = _merge_overlay(body, run, fname)
            meta["overlay_merged"] = overlay_merged

            if content_split:
                meta["content_split"] = True
                meta["split_reason"] = "; ".join(split_notes)
            if split_skip_reason:
                meta["overflow_split_skipped"] = True
                meta["overflow_split_skip_reason"] = split_skip_reason

            (prompts_dir / fname).write_text(body, encoding="utf-8")
            hasher.update(body.encode("utf-8"))
            meta["prompt_file"] = f"{PROMPTS_DIR}/{fname}"
            manifest_slides.append(meta)
            if _PHOTOREAL.search(body):
                capture_notes.append(f"[경고] 장 {n}: 프롬프트에 사진 같은 표현(photorealism)이 들어 있다 - "
                                     f"의도한 것인지 08 이미지프롬프트확인에서 봐 주세요({PROMPTS_DIR}/{fname})")

    if html_form_entries:
        capture_notes += _draw_html_forms(run, html_form_entries, slides)
    project = (storyline.get("meta") or {}).get("project") or run.name
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now(),
        "skin": skin_label,
        "skin_path": skin_path_out,

        "design_contract": contract is not None,
        "wireframe_mode": wireframe_mode,
        "wireframe_present": wireframe is not None,
        "export": dims["export"],
        "chrome": dims["chrome"],
        "gen_canvas": dims["gen_canvas"],
        "classes_enabled": bool(chrome_skin.get("slide_classes")),


        "references": cli_refs,
        "full_skin": full_skin,
        "project": project,
        "bundle_hash": "sha256:" + hasher.hexdigest(),


        "overflow_splits": overflow_splits,


        "deck_overrides_applied": [d["n"] for d in deck_overrides],
        "deck_overrides": deck_overrides,
        **({"capture_notes": capture_notes} if capture_notes else {}),
        **({"body_ref_notes": list(dict.fromkeys(body_notes))} if body_notes else {}),
        "slides": manifest_slides,
    }
    (run / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run / SLIDES_DIR).mkdir(parents=True, exist_ok=True)
    if any(m.get("underlay") for m in manifest_slides):
        try:
            manifest["underlay_notes"] = shoot_underlays(run)["notes"]
        except Exception as exc:
            manifest["underlay_notes"] = [f"「배치 가안」 찍기 실패: {exc}"]
    return manifest


_PRODUCE_INSTRUCTION = """

## 실행 지시 (Codex 단발 위임)
- **이미지 생성 능력으로 그려라.** 코드 드로잉 금지 - SVG/HTML/CSS/PIL/matplotlib로 도형을
  조립해 래스터하는 방식은 평면적인 벡터 룩이 되어 불합격이다.
- 레퍼런스 이미지는 **이 프롬프트에 첨부돼 있다**(첨부 순서 = Reference roles의 Image 번호).
  각 그림의 역할(틀/디자인/엄격)대로 따르고, 그 디자인 언어(일러스트 질감·
  아이콘 디테일·카드 구성·색 시리즈)를 따르라. 아이콘·일러스트는 단순 기호가 아니라
  디테일 있는 삽화로.
- PNG를 **정확히 {w}x{h} px**로 `{rel_out}` (현재 작업 디렉터리 기준)에 저장하라.
  생성 px가 다르면 저장 전에 맞춰라(내용 훼손 없는 리샘플 허용 - 최종 px가 계약).
- 텍스트는 정본 그대로(오탈자 = 불합격), 디자인 계약(색·타이포·금지 스타일) 준수.
- 완료 후 저장 경로만 한 줄 출력하라.
"""


TRIAL_DIR = "imagedeck_trial"


def trial_slides_dir(model: str) -> str:
    return f"{TRIAL_DIR}/{re.sub(r'[^A-Za-z0-9._-]+', '_', model)}"


def trial_compare(run: Path, rel_dir: str, names: list[str]) -> list[Path]:
    from PIL import Image
    out: list[Path] = []
    for name in names:
        pair = [Path(run) / SLIDES_DIR / name, Path(run) / rel_dir / name]
        if not all(p.is_file() for p in pair):
            continue
        ims = [Image.open(p).convert("RGB") for p in pair]
        sheet = Image.new("RGB", (max(i.width for i in ims), sum(i.height for i in ims) + 24), "#808080")
        sheet.paste(ims[0], (0, 0))
        sheet.paste(ims[1], (0, ims[0].height + 24))
        dest = Path(run) / rel_dir / f"비교_{name}"
        sheet.save(dest)
        out.append(dest)
    return out


_BODY_REF_INSTRUCTION = ("- 본문 레퍼런스는 위 공통 지시보다 먼저다: 「이미지 화풍」 그림에서는 그리는 방식만, 「배치」 이미지에서는 "
                         "배치만 따르고 나머지는 가져오지 마라.\n")


def _redraw_capture(run: Path, s: dict, runner, final: Path, prefix: str, notify, lock=None) -> "str | None":
    def delegate(prompt_file: str, refs: list, px: dict, rel: str) -> "Path | None":
        drawn = run / (prefix + rel)
        drawn.parent.mkdir(parents=True, exist_ok=True)
        drawn.unlink(missing_ok=True)
        prompt = (run / prompt_file).read_text(encoding="utf-8").replace(rel, prefix + rel) \
            + _PRODUCE_INSTRUCTION.format(w=px["w"], h=px["h"], rel_out=prefix + rel) \
            + (_BODY_REF_INSTRUCTION if s.get("body_refs") else "")
        runner(prompt, {"slide": s["n"], "out": str(drawn), "expected_px": px,
                        "images": [r for r in refs if Path(r).is_file()], **(s.get("_meta_extra") or {})})
        return drawn if drawn.is_file() and png_dims(drawn) == (px["w"], px["h"]) else None

    name, exp, panel = s["out_name"], s["expected_px"], s["panel"]
    notify(f"[gen ] 장 {s['n']} {name} (실제 캡처 장 - 글과 둘레를 다시 그린다) ...")
    drawn = delegate(s["prompt_file"], s.get("references") or [], exp, f"{capture_slides.RAW_DIR}/{name}")
    where = capture_slides.plates(run, s, drawn) if drawn else None
    if where:
        capture_slides.insert_capture(s, drawn, where, final)
        how = "whole"
    else:
        notify(f"[캡처] 장 {s['n']} " + ("캡처 자리를 침범했다" if drawn else "그림이 없거나 크기가 다르다")
               + " - 글 영역만 따로 다시 그린다")
        drawn = delegate(panel["prompt_file"], panel["references"], panel["px"], f"{capture_slides.PANEL_DIR}/{name}")
        if not drawn:
            return "글 영역 그림이 없거나 크기가 다르다"
        capture_slides.assemble(run, s, drawn, final)
        how = "panel"
    if not prefix:
        if lock:
            with lock:
                capture_slides.keep_ai(run, s, final, how)
        else:
            capture_slides.keep_ai(run, s, final, how)
    return None


MODEL_PLAN = "imagedeck/model_plan.json"


RICH_MESSAGE_TYPES = ("서사",)
KIND_LABEL = {"simple": "간단한 배치(표·목록·흐름)", "rich": "그림 비중 큰 장"}


def slide_kind(run: Path, n) -> "str | None":
    wf = _load_json(Path(run) / "wireframe.json") if (Path(run) / "wireframe.json").is_file() else {}
    for e in (wf or {}).get("slides") or []:
        if str(e.get("slide_id")) == str(n) and e.get("message_type"):
            return "rich" if e["message_type"] in RICH_MESSAGE_TYPES else "simple"
    return None


def load_model_plan(run: Path) -> dict:
    p = Path(run) / MODEL_PLAN
    doc = _load_json(p) if p.is_file() else {}
    return {"by_kind": dict((doc or {}).get("by_kind") or {}), "slides": dict((doc or {}).get("slides") or {})}


def set_model_plan(run: Path, specs: "list[str]") -> dict:
    plan = load_model_plan(run)
    for spec in specs:
        spec = str(spec).strip()
        if spec == "clear":
            plan = {"by_kind": {}, "slides": {}}
            continue
        key, sep, model = spec.partition("=")
        key, model = key.strip(), model.strip()
        if not sep or not key or not model:
            raise ImagedeckError(f"--slide-model 「{spec}」 - 장번호=모델 · simple=모델 · rich=모델 · clear 중 하나로")
        if key in KIND_LABEL:
            plan["by_kind"][key] = model
            continue
        for part in key.split(","):
            part = part.strip()
            if not part.isdigit():
                raise ImagedeckError(f"--slide-model 「{spec}」 - 「{part}」은 장 번호가 아니다")
            plan["slides"][part] = model
    p = Path(run) / MODEL_PLAN
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(plan, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return plan


def model_for(run: Path, n, default: str, plan: "dict | None" = None) -> "tuple[str, str]":
    plan = plan if plan is not None else load_model_plan(run)
    if str(n) in plan["slides"]:
        return plan["slides"][str(n)], "장 지정"
    kind = slide_kind(run, n)
    if kind and kind in plan["by_kind"]:
        return plan["by_kind"][kind], KIND_LABEL[kind]
    return default, "기본값"


PREV_DIR = "imagedeck/slides_prev"


def set_aside(run: Path, only: "set") -> "list[str]":
    run = Path(run)
    if not only:
        raise ImagedeckError("--redo는 --only로 장을 지정해야 한다(전체를 한꺼번에 다시 그리지 않는다)")
    manifest = _load_json(run / MANIFEST_NAME)
    want = {str(x) for x in only}
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    moved = []
    for s in manifest.get("slides", []):
        if s.get("render") == "html" or str(s.get("n")) not in want:
            continue
        src = run / SLIDES_DIR / s["out_name"]
        if src.is_file():
            dst = run / PREV_DIR / f"{Path(s['out_name']).stem}.{stamp}{src.suffix}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.replace(dst)
            moved.append(s["out_name"])
    return moved


def put_back(run: Path, moved: "list[str]") -> "list[str]":
    import glob
    run, back = Path(run), []
    for name in moved:
        out = run / SLIDES_DIR / name

        prev = [p for p in (run / PREV_DIR).glob(f"{glob.escape(out.stem)}.*{out.suffix}") if re.fullmatch(r"\d{8}-\d{6}", p.stem[len(out.stem) + 1:])]
        if not out.exists() and prev:
            max(prev, key=lambda p: p.stem).replace(out)
            back.append(name)
    return back


PRODUCE_LOG = "imagedeck/produce_log.jsonl"


PRODUCING = ".producing"
PRODUCING_STALE_S = 1900


BEAT_S = 60
LIMIT_WAIT_MAX_S = 6 * 3600


def wait_until(until: float, tell, sleep=None, clock=None) -> None:
    import time as _t
    sleep, clock = sleep or _t.sleep, clock or _t.time
    while (left := until - clock()) > 0:
        tell(f"[한도] 기다리는 중 - 약 {int(left // 60) + 1}분 남음")
        sleep(min(600, left))


def producing_note(run: Path) -> str:
    try:
        return (Path(run) / PRODUCING).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def producing(run: Path) -> bool:
    try:
        return __import__("time").time() - (Path(run) / PRODUCING).stat().st_mtime < PRODUCING_STALE_S
    except OSError:
        return False


def produce(run: Path, runner, only: "set | None" = None, progress=None, out_rel: str = SLIDES_DIR, *,
            jobs: int = 1, gate=None, on_limit: "str | None" = None, log_meta: "dict | None" = None, default_model: "str | None" = None) -> dict:
    run = Path(run)
    manifest_path = run / MANIFEST_NAME
    if not manifest_path.exists():
        raise ImagedeckError(f"{MANIFEST_NAME} 없음 - 먼저 imagedeck --bundle")
    manifest = _load_json(manifest_path)
    slides_dir = run / out_rel
    slides_dir.mkdir(parents=True, exist_ok=True)
    only_s = {str(x) for x in only} if only else None
    notify = progress or (lambda _msg: None)
    if any(x.get("underlay") for x in manifest.get("slides") or []):
        try:
            for _m in shoot_underlays(run)["notes"]:
                notify(f"[「배치 가안」] {_m}")
        except Exception as exc:
            notify(f"[「배치 가안」] 찍기 실패: {exc}")

    report = {"generated": [], "skipped": [], "failed": [], "waiting": [], "why": {}}
    todo = []
    for s in manifest.get("slides", []):
        if s.get("render") == "html":
            continue
        if only_s and str(s["n"]) not in only_s:
            continue
        if (slides_dir / s["out_name"]).exists():
            report["skipped"].append(s["out_name"])
            continue
        todo.append(s)
    import threading
    from concurrent.futures import ThreadPoolExecutor
    lock = threading.Lock()
    log_path = run / PRODUCE_LOG
    usage: dict = {}
    limits: dict[str, float] = {}

    plan = load_model_plan(run)
    use_plan = default_model is not None and (plan["slides"] or plan["by_kind"])

    def one(s: dict) -> None:
        start = _now()
        t0 = __import__("time").time()
        part = {"generated": [], "skipped": [], "failed": [], "waiting": []}
        meta_extra = {}
        if use_plan:
            meta_extra["model"] = model_for(run, s["n"], default_model, plan)[0]
        _produce_one(run, {**s, "_meta_extra": meta_extra}, runner, out_rel, slides_dir, part, notify, lock)
        whys = part.pop("why", {})
        if "limit" in part:
            limits[s["out_name"]] = part.pop("limit")
        result = next((k for k, v in part.items() if v), "failed")
        with lock:
            report["why"].update(whys)
            for k, v in part.items():
                report[k] += v
            if out_rel == SLIDES_DIR or log_meta:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with log_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"n": s["n"], "out_name": s["out_name"], "result": result, "started": start,
                                        "seconds": round(__import__("time").time() - t0, 1), "out_rel": out_rel,
                                        "usage_before": usage.get("now"), **(log_meta or {}), **meta_extra,
                                        **({"why": whys[s["out_name"]]} if whys.get(s["out_name"]) else {})},
                                       ensure_ascii=False) + "\n")

    jobs = max(1, int(jobs or 1))
    size = max(4, jobs) if gate else len(todo) or 1
    busy = run / PRODUCING

    DRAWING = "지금 이미지를 그리고 있습니다"
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(BEAT_S):
            try:
                os.utime(busy)
            except OSError:
                pass

    def tell(msg: str, note: str) -> None:
        busy.write_text(note, encoding="utf-8")
        notify(msg)

    def drawing(s: dict) -> None:
        name, tries = s["out_name"], 0
        while True:
            one(s)
            left = limits.pop(name, None)
            if left is None or not on_limit:
                return
            tries += 1
            if on_limit == "stop" or left < 0 or left > LIMIT_WAIT_MAX_S or tries > 3:
                why = ("사람이 멈추기를 골랐다" if on_limit == "stop" else "풀리는 시각을 알 수 없다" if left < 0 else
                       "풀리기까지 너무 오래 걸린다" if left > LIMIT_WAIT_MAX_S else "기다린 뒤에도 한도가 풀리지 않았다")
                raise codex_usage.UsageStop(f"{report['why'].get(name) or '사용 한도를 다 썼다'} ({why}). 장 {s['n']}부터 남았다")
            with lock:
                report["failed"] = [x for x in report["failed"] if x != name]
                report["why"].pop(name, None)
            until = __import__("time").time() + left + 90
            at = f"{dt.datetime.fromtimestamp(until):%H:%M}"
            tell(f"[한도] 사용 한도가 찼다 - {at}까지 기다렸다가 장 {s['n']}부터 이어 그린다", f"사용 한도가 차서 기다리고 있습니다. {at}에 {s['n']}번부터 이어 그립니다")
            wait_until(until, notify)
            busy.write_text(DRAWING, encoding="utf-8")

    busy.write_text(DRAWING, encoding="utf-8")
    beater = threading.Thread(target=beat, daemon=True)
    beater.start()
    try:
        for i in range(0, len(todo), size):
            batch = todo[i:i + size]
            if gate:
                usage["now"] = gate([s["n"] for s in batch])
            if jobs == 1:
                for s in batch:
                    drawing(s)
            else:
                with ThreadPoolExecutor(max_workers=jobs) as pool:
                    list(pool.map(drawing, batch))
    finally:
        stop.set()
        beater.join(5)
        busy.unlink(missing_ok=True)
    return report


def produce_failures(run: Path) -> dict[str, str]:
    last: dict[str, dict] = {}
    try:
        for line in (Path(run) / PRODUCE_LOG).read_text(encoding="utf-8").splitlines():
            d = json.loads(line)
            if d.get("out_rel") == SLIDES_DIR:
                last[str(d.get("out_name"))] = d
    except (OSError, ValueError, AttributeError):
        pass
    return {str(d.get("n")): str(d.get("why") or "이유를 알 수 없다") for name, d in last.items()
            if d.get("result") == "failed" and not (Path(run) / SLIDES_DIR / name).is_file()}


_BG_LINE = re.compile(r"그림 둘레의 바탕색은 #([0-9A-Fa-f]{6})")


def _match_background(img: Path, prompt: str) -> str:
    m = _BG_LINE.search(prompt)
    if not m:
        return ""
    from PIL import Image, ImageChops, ImageDraw
    want = tuple(int(m[1][i:i + 2], 16) for i in (0, 2, 4))
    try:
        with Image.open(img) as im:
            pic = im.convert("RGB")
        w, h = pic.size
        edge = [p for box in ((0, 0, w, 2), (0, h - 2, w, h), (0, 0, 2, h), (w - 2, 0, w, h)) for p in pic.crop(box).getdata()]
        got = tuple(sorted(c)[len(c) // 2] for c in zip(*edge))
        shift = [a - b for a, b in zip(want, got)]
        off = max(map(abs, shift))
        if off < 2:
            return ""
        name = "#%02X%02X%02X" % got
        if off > 24 or sum(max(abs(a - b) for a, b in zip(p, got)) <= 8 for p in edge) < len(edge) * .85:
            return f"바탕색이 {name}로 지시한 #{m[1].upper()}와 다르다 - 11에서 본문 자리의 경계가 보이는지 살핀다"
        r, g, b = ImageChops.difference(pic, Image.new("RGB", (w, h), got)).split()
        near = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v <= 8 else 0)
        field = Image.new("L", (w + 2, h + 2), 255)
        field.paste(near, (1, 1))
        ImageDraw.floodfill(field, (0, 0), 128)
        mask = field.crop((1, 1, w + 1, h + 1)).point(lambda v: 255 if v == 128 else 0)
        moved = pic.point([min(255, max(0, v + s)) for s in shift for v in range(256)])
        Image.composite(moved, pic, mask).save(img, format="PNG")
        return f"바탕색을 {name}에서 지시한 #{m[1].upper()}로 맞췄다"
    except (OSError, ValueError):
        return ""


def _produce_one(run: Path, s: dict, runner, out_rel: str, slides_dir: Path, report: dict, notify, lock) -> None:
    out = slides_dir / s["out_name"]
    redraw = s.get("render") == "capture" and capture_slides.mode(run, s["n"]) == "ai" \
        and bool(s.get("panel"))
    if s.get("render") == "capture" and not redraw and out_rel != SLIDES_DIR:
        report["skipped"].append(s["out_name"])
        return
    if s.get("render") == "html_form":


        report["skipped" if out.exists() else "waiting"].append(s["out_name"])
        if not out.exists():
            why = ("맞춤 슬라이드라 이미지로 그리지 않는다 - drawn/NN.html을 짜고 go(또는 imagedeck --drawn)"
                   if s.get("form_choice") == "drawn" else
                   "템플릿 슬라이드라 이미지로 그리지 않는다 - imagedeck --bundle을 다시 하면 검토 덱에서 찍는다")
            report.setdefault("why", {})[s["out_name"]] = why
            notify(f"[아직] 장 {s['n']} {why}")
        return
    if out.exists():
        report["skipped"].append(s["out_name"])
        return
    if s.get("render") == "capture" and not redraw:
        with lock:
            got = capture_slides.draw(run, [s], _rasterize())
        report["generated" if out.exists() else "failed"].append(s["out_name"])
        notify(f"[캡처] 장 {s['n']} " + ("초안을 그대로 쓴다" if out.exists() else "; ".join(
            got["notes"]) or "AI용 프롬프트가 아직 없다 - imagedeck --bundle부터 다시 하라"))
        return
    exp = s["expected_px"]
    if redraw:
        try:
            why = _redraw_capture(run, s, runner, out, "" if out_rel == SLIDES_DIR else f"{out_rel}/", notify, lock)
        except (OSError, ValueError) as exc:
            why = f"{type(exc).__name__}: {exc}"
        report["failed" if why else "generated"].append(s["out_name"])
        notify(f"[FAIL] 장 {s['n']} {why} (재실행하면 이 장을 다시 위임한다)" if why
               else f"[ok  ] 장 {s['n']} 실측={png_dims(out)}")
        return
    drawn_rel = f"{out_rel}/{s['out_name']}"
    prompt = (run / s["prompt_file"]).read_text(encoding="utf-8")
    if out_rel != SLIDES_DIR:
        prompt = prompt.replace(f"{SLIDES_DIR}/", f"{out_rel}/")
    prompt += _PRODUCE_INSTRUCTION.format(
        w=exp["w"], h=exp["h"], rel_out=drawn_rel)
    if s.get("body_refs"):
        prompt += _BODY_REF_INSTRUCTION
    notify(f"[gen ] 장 {s['n']} {s['out_name']} ({exp['w']}x{exp['h']}) ...")


    slide = _storyline_by_n(run).get(str(s["n"])) or {}
    km = s.get("km") if isinstance(s.get("km"), dict) and page_structure.drop(run) else None
    why, note = "", ""
    ul = s.get("underlay") if isinstance(s.get("underlay"), dict) else {}
    sketch = km_draw.sketch_texts(run / ul["src"]) if ul.get("src") else []
    body_texts = [x for x in sketch if km_draw._norm(x) != km_draw._norm(slide.get("message"))]
    prompt += km_draw.text_list(body_texts)
    prompt += image_look.redraw_note(run, s["n"])
    prompt += image_look.human_note(run, f"{s['n']}{s.get('variant') or ''}", s["out_name"])
    prev = image_look.prev_image(run, f"{s['n']}{s.get('variant') or ''}", s["out_name"])
    if prev:
        prompt += image_look.PREV_LINE
        notify(f"[앞 그림] 장 {s['n']} 앞 그림을 함께 주고 적은 곳만 고치게 한다")

    def draw(text: str, reserve: dict) -> "tuple[int, int] | None":
        nonlocal why
        m = {"slide": s["n"], "out": str(out), "expected_px": exp,
             "images": [r for r in [*(s.get("references") or []), *([str(prev)] if prev and image_look.PREV_LINE in text else [])] if Path(r).is_file()], "reserve": reserve, **(s.get("_meta_extra") or {})}
        runner(text, m)
        why = str(m.get("error") or "")
        if m.get("limit_reset_s") is not None and not out.exists():
            report["limit"] = m["limit_reset_s"]
        bg = _match_background(out, prompt) if out.exists() else ""
        if bg:
            notify(f"[바탕] 장 {s['n']} {bg}")
        if out.exists() and _same_ratio_resize(out, exp):
            notify(f"[크기] 장 {s['n']} 비율이 같아 {exp['w']}x{exp['h']}로 맞췄다")
        return png_dims(out) if out.exists() else None

    dims = draw(prompt, {} if km or s.get("km_said") else page_structure.overlay_reserve(run, slide))
    if km:
        ask = getattr(runner, "read", None)
        reader = (lambda p: ask(p, km_draw.READ_PROMPT)) if ask else None
        for turn in (1, 2):
            if dims != (exp["w"], exp["h"]):
                break
            state, note, got = km_draw.check(reader, out, str(slide.get("message") or ""))
            if state != "wrong":
                lost = km_draw.missing(sketch, got)
                with lock:
                    km_draw.record(run, out, s["n"], state, note, lost)
                if lost:
                    notify(f"[빠진 글] 장 {s['n']} 가안에 있는 글 {len(lost)}개를 이미지에서 못 찾았다: " + " / ".join(x[:30] for x in lost[:4]) + " - 11에서 사람이 본다")
                break
            notify(f"[핵심 문장] 장 {s['n']} {note} - " + ("다시 그린다" if turn == 1 else "이 장은 문장 자리를 비우고 그려 엔진이 얹는다"))
            aside = run / PREV_DIR / f"{out.stem}.{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}-{turn}{out.suffix}"
            aside.parent.mkdir(parents=True, exist_ok=True)
            out.replace(aside)
            if turn == 1:
                dims = draw(prompt + f"\n- 앞서 그린 그림은 {note}. 핵심 문장을 글자 하나하나 확인하며 그대로 그린다.\n", {})
            else:
                dims = draw(km_draw.to_overlay(prompt.replace(image_look.PREV_LINE, ""), km), page_structure.overlay_reserve(run, slide))
                if dims == (exp["w"], exp["h"]):
                    lost = km_draw.missing(body_texts, km_draw.read(reader, out))
                    with lock:
                        km_draw.record(run, out, s["n"], "overlay", note, lost)
    if dims == (exp["w"], exp["h"]):
        report["generated"].append(s["out_name"])
        notify(f"[ok  ] 장 {s['n']} 실측={dims}")
    else:


        rejected = _reject_artifact(out) if out.exists() else None
        report["failed"].append(s["out_name"])
        why = why or ("이미지 크기가 맞지 않는다" if dims else "이미지가 나오지 않았다")
        report.setdefault("why", {})[s["out_name"]] = why
        tail = f" - 불량본 보존: {rejected.name} (재실행하면 이 장을 다시 위임한다)" if rejected else ""
        notify(f"[FAIL] 장 {s['n']} {why} · 실측={dims} (기대 {exp['w']}x{exp['h']}){tail}")


def _same_ratio_resize(path: Path, exp: dict) -> bool:
    d = png_dims(path)
    if not d or d == (exp["w"], exp["h"]) or d[0] < exp["w"] * .75 or abs(d[0] * exp["h"] / (d[1] * exp["w"]) - 1) > .005:
        return False
    try:
        from PIL import Image
        with Image.open(path) as im:
            fit = im.convert("RGB").resize((exp["w"], exp["h"]), Image.LANCZOS)
        fit.save(path)
        return True
    except Exception:
        return False


def is_rejected(path: Path) -> bool:
    return path.stem.rsplit(".", 1)[-1].startswith("rejected") and "." in path.stem


def _reject_artifact(path: Path) -> "Path | None":
    base = path.with_suffix(f".rejected{path.suffix}")
    target, i = base, 2
    while target.exists():
        target = path.with_suffix(f".rejected{i}{path.suffix}")
        i += 1
    try:
        path.rename(target)
    except OSError:
        return None
    return target


MANUAL_GUIDE_NAME = "이미지_수동생산_가이드.md"


JOURNEY_09_DIRNAME = "journey/09_이미지생성"
_ADOPT_SRC_EXTS = (".png", ".jpg", ".jpeg", ".webp")


_ADOPT_NAME_RE = re.compile(r"^0*(\d+)\s*([A-Za-z]?)(?:[._\-\s(]|$)")


def detect_producers() -> dict:
    return {"codex": shutil.which("codex"), "agy": shutil.which("agy")}


PRODUCERS = ("auto", "codex", "agy", "session", "manual")
SESSION_GUIDE_NAME = "이미지_세션생산_지시.md"
SESSION_OUT_DIR = "imagedeck/_session_out"


def producer_setting() -> str:
    try:
        import image_setup
        if image_setup.chosen():
            return image_setup.chosen()
    except Exception:
        pass
    try:
        cfg = json.loads((Path(__file__).resolve().parents[1] / "config" / "pipeline.config.json")
                         .read_text(encoding="utf-8"))
        v = str(((cfg.get("image") or {}).get("producer")) or "auto").strip().lower()
    except (OSError, ValueError, AttributeError):
        v = "auto"
    return v if v in PRODUCERS else "auto"


def resolve_producer(choice: "str | None" = None) -> dict:
    setting = (choice or producer_setting()).lower()
    det = detect_producers()
    if setting in ("codex", "agy"):
        ok = det.get(setting) or _saved_exe(setting)
        return {"setting": setting, "route": setting if ok else "manual",
                "why": f"설정={setting}" + ("" if ok else f" · 그런데 {setting} CLI가 감지되지 않아 수동으로 간다"
                                                         " - 설치한 뒤 `image-setup`로 다시 찾기")}
    if setting in ("session", "manual"):
        return {"setting": setting, "route": setting, "why": f"설정={setting}"}
    return {"setting": "auto", "route": "codex" if det.get("codex") else "manual",
            "why": "자동: codex CLI " + ("감지 → codex" if det.get("codex") else "미감지 → 수동(에이전트가 직접 그리려면 설정을 session으로)")}


PRODUCER_LABEL = {"codex": "codex", "agy": "agy(CLI 기본 모델)", "session": "에이전트의 이미지 도구",
                  "manual": "사람이 웹 이미지 도구에 붙여 그리기"}


def producer_label(route: str) -> str:
    return PRODUCER_LABEL.get(route, route)


def _saved_exe(route: str) -> "str | None":
    try:
        import image_setup
        d = image_setup.load()
    except Exception:
        return None
    exe = d.get("exe") if d.get("route") == route else None
    return exe if exe and Path(exe).is_file() else None


def _session_guide_path(run: Path) -> Path:
    return Path(run) / JOURNEY_09_DIRNAME / SESSION_GUIDE_NAME


def write_session_guide(run: Path) -> Path:
    run = Path(run)
    manifest_path = run / MANIFEST_NAME
    if not manifest_path.exists():
        raise ImagedeckError(f"{MANIFEST_NAME} 없음 - 먼저 imagedeck --bundle")
    manifest = _load_json(manifest_path)
    slides_dir = run / SLIDES_DIR
    todo = [s for s in manifest.get("slides", []) if s.get("render") not in ("html", "html_form")
            and not (s.get("render") == "capture" and capture_slides.mode(run, s["n"]) != "ai")]
    out_dir = run / SESSION_OUT_DIR
    lines = [
        "<!-- 자동 생성 — 편집 금지. imagedeck --produce(설정 session) 때마다 다시 만들어진다. -->",
        "# 이미지 생성 지시 — 세션 에이전트가 직접 그린다",
        "",
        "이 run은 그림을 **지금 공정을 모는 에이전트가 자기 그림 도구로** 그리도록 설정돼 있다"
        "(`proposal_system/config/pipeline.config.json` → `image.producer: \"session\"`).",
        "",
        "- 그림 도구는 에이전트마다 다르다: Codex는 자체 그림 생성, Gemini·agy는 그림 생성 하위 에이전트, "
        "Claude는 사용자가 연결해 둔 그림 CLI·MCP(예: agy). **그림 도구가 없으면 멈추고 사람에게 알린다** — "
        "설정을 `manual`(사람이 복붙)이나 `codex`로 바꾸자고 제안한다.",
        "- 프롬프트는 **고치지 않는다** — 장마다 `imagedeck_prompts/NN.md` 전체를 그대로 넘긴다. "
        "아래 「첨부」의 그림 파일은 **실제로 첨부**한다(경로 글자만 적으면 모델이 보지 않는다).",
        f"- 결과는 **`{SESSION_OUT_DIR}/`** 에 장 번호로 시작하는 이름으로 저장한다(예: `05.png`, A/B 장은 `05A.png`). "
        "`imagedeck/slides/`에 직접 쓰지 않는다 — 크기 맞춤·이름 붙이기·배치는 엔진이 한다.",
        "- 프롬프트 안의 「저장 경로」 문구는 엔진 자동 생산용이니 무시하고 위 폴더에 저장한다.",
        "- 한 장씩 그리고 저장했는지 확인한 뒤 다음 장으로. 몇 장만 먼저 그려 사람에게 보여 줘도 된다.",
        "- 프롬프트에 「핵심 문장」이 있으면 그림을 **직접 열어** 그 문장이 글자 그대로 한 번 들어갔는지 본다. 틀렸으면 한 번 다시 그리고, "
        "그래도 틀리면 그대로 두고 사람에게 어느 장인지 알린다.",
        "- 첨부한 「배치 가안」 스케치에 있는 글은 원문에 없는 것까지 **모두** 그린다. 칸을 빼거나 합치지 않는다.",
        "",
        "## 다 그린 뒤 (명령 두 줄)",
        "",
        f"1. `python proposal_system/scripts/proposal_pipeline.py imagedeck --adopt {SESSION_OUT_DIR} --run {run.name}`",
        f"2. `python proposal_system/scripts/proposal_pipeline.py go --run {run.name}` (수거 검증 → 11 정독)",
        "",
        "## 장별",
        "",
        "| 장 | 프롬프트 | 첨부(그림 파일) | 크기(px) | 저장 이름 | 지금 |",
        "|---|---|---|---|---|---|",
    ]
    for s in todo:
        exp = s.get("expected_px") or {}
        refs = [r for r in (s.get("references") or []) if Path(r).is_file()]
        ref_txt = "<br>".join(f"`{Path(r).relative_to(run).as_posix() if str(r).startswith(str(run)) else r}`"
                              for r in refs) or "없음"
        key = f"{int(s['n']):02d}{s.get('variant') or ''}" if str(s["n"]).isdigit() else f"{s['n']}{s.get('variant') or ''}"
        lines.append(f"| {s['n']}{s.get('variant') or ''} | `{s.get('prompt_file') or '-'}` | {ref_txt} | "
                     f"{exp.get('w')}x{exp.get('h')} | `{SESSION_OUT_DIR}/{key}.png` | {_slide_asset_status(slides_dir, s)} |")
    redo = [(s, *image_look.redo(run, s)) for s in todo if not (slides_dir / s["out_name"]).exists()]
    redo = [(s, note, prev) for s, note, prev in redo if note]
    if redo:
        lines += ["", "## 다시 그리는 장", "", "프롬프트 뒤에 아래 글을 그대로 붙이고, 앞 그림이 있으면 **맨 마지막에 첨부**한다."]
        for s, note, prev in redo:
            lines += ["", f"### {s['n']}{s.get('variant') or ''}장" + (f" — 앞 그림 `{prev.relative_to(run).as_posix()}`" if prev else ""),
                      (note + (image_look.PREV_LINE if prev else "")).strip().replace("## ", "#### ")]
    skipped = len(manifest.get("slides", [])) - len(todo)
    if skipped:
        lines += ["", f"> 나머지 {skipped}장(표지·목차·HTML 조판·「맞춤 슬라이드」·실제 캡처)은 그리지 않는다 — 엔진이 찍거나 조립한다."]
    lines.append("")
    out = _session_guide_path(run)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    out_dir.mkdir(parents=True, exist_ok=True)
    return out


def _manual_guide_path(run: Path) -> Path:
    return Path(run) / JOURNEY_09_DIRNAME / MANUAL_GUIDE_NAME


def _slide_asset_status(slides_dir: Path, s: dict) -> str:
    p = slides_dir / s["out_name"]
    if not p.exists():
        return "없음"
    dims = png_dims(p)
    if dims is None:
        return "있음(PNG 아님 - 변환 필요)"
    exp = s.get("expected_px") or {}
    if dims == (int(exp.get("w") or 0), int(exp.get("h") or 0)):
        return "OK"
    return f"있음(px 불일치 {dims[0]}x{dims[1]})"


def write_manual_guide(run: Path) -> Path:
    run = Path(run)
    manifest_path = run / MANIFEST_NAME
    if not manifest_path.exists():
        raise ImagedeckError(f"{MANIFEST_NAME} 없음 - 먼저 imagedeck --bundle")
    manifest = _load_json(manifest_path)
    slides_dir = run / SLIDES_DIR
    image_slides = [s for s in manifest.get("slides", []) if s.get("render") != "html"]
    html_n = len(manifest.get("slides", [])) - len(image_slides)

    lines = [
        "<!-- 자동 생성 — 편집 금지. --produce(codex 미감지)/--manual-guide/--adopt 때마다 다시 만들어진다. -->",
        "> ⚠️ 자동 생성 — 상태 열은 생성 시점 실측이다. 이미지를 넣은 뒤 다시 만들면(--adopt가 자동 갱신) 최신이 된다.",
        "",
        "# 이미지 수동 생산 가이드 (codex CLI 없이)",
        "",
        "codex/agy CLI가 없어도 제안서 이미지를 만들 수 있다 — 파이프라인의 계약은",
        "\"정확한 px의 PNG가 정해진 파일명으로 `imagedeck/slides/`에 존재\"뿐이다.",
        "",
        "## 절차 (5단계)",
        "",
        "1. **프롬프트 열기** — `imagedeck_prompts/NN.md`(아래 표의 프롬프트 열). "
        "장별 추가 지시가 있으면 `imagedeck_prompts_local/NN.md`(오버레이)에 적고 재번들.",
        "2. **복붙 생성** — 이미지 생성이 되는 LLM(ChatGPT·Gemini 등)에 프롬프트 전체를 붙여넣는다.",
        "   - 프롬프트의 **Reference roles에 나열된 레퍼런스 이미지 파일을 채팅에 직접 첨부**하라"
        "(경로 문자열만으로는 웹 LLM이 읽지 못한다).",
        "   - \"저장 경로에 저장하라\"류 문구는 CLI용이니 무시한다(다운로드로 대체).",
        "3. **다운로드·모으기** — 생성 이미지를 한 폴더에 모은다. **파일명은 장 번호로 시작**하게"
        "(예: `05.png`, A/B 장은 `05A.png`) — 확장자는 png/jpg/webp 무엇이든 된다.",
        "4. **수거 헬퍼(adopt)** — 아래 한 줄이 PNG 변환·기대 px 리사이즈·최종 파일명 개명·배치를 다 한다"
        "(Pillow 필요: `pip install Pillow`):",
        "",
        f"   `python proposal_system/scripts/proposal_pipeline.py imagedeck --adopt <모은폴더> --run {run.name}`",
        "",
        f"5. **검증·조합** — `imagedeck --collect --run {run.name}` (px 실측·커버리지) → 통과 후 "
        f"`imagedeck --compose --run {run.name}`. 특정 장만 다시 만들려면 새 이미지를 같은 장 번호로 "
        "폴더에 넣고 --adopt를 다시 실행하면 교체된다.",
        "",
        "## 장별 목록",
        "",
        "| 장 | 프롬프트 | 최종 파일명 | 기대 px | 상태 |",
        "|---|---|---|---|---|",
    ]
    for s in image_slides:
        exp = s.get("expected_px") or {}
        lines.append(
            f"| {s['n']}{s.get('variant') or ''} | "
            + ("그리지 않는다(검토 덱의 이 장을 찍는다 - 장별로 고른 방식)" if s.get("render") == "html_form"
               else "그리지 않는다(실제 캡처 장 - 엔진이 조립)"
               if s.get("render") == "capture" and capture_slides.mode(run, s["n"]) != "ai"
               else f"`{s.get('prompt_file') or '-'}`") + " | "
            f"`{s['out_name']}` | {exp.get('w')}x{exp.get('h')} | {_slide_asset_status(slides_dir, s)} |"
        )
    if html_n:
        lines.append("")
        lines.append(f"> HTML 전용 장 {html_n}개(표지·목차·간지)는 프롬프트가 없다 — compose가 렌더한다(생성 불필요).")
    lines.append("")
    out = _manual_guide_path(run)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def _adopt_targets(manifest: dict) -> dict[str, dict]:
    targets: dict[str, dict] = {}
    for s in manifest.get("slides", []):
        if s.get("render") == "html":
            continue
        key = f"{s['n']}{(s.get('variant') or '').upper()}"
        targets[str(key)] = s
    return targets


def adopt(run: Path, src: Path, only: "set | None" = None) -> dict:
    run = Path(run)
    manifest_path = run / MANIFEST_NAME
    if not manifest_path.exists():
        raise ImagedeckError(f"{MANIFEST_NAME} 없음 - 먼저 imagedeck --bundle")
    src = Path(src)
    if not src.is_dir():
        raise ImagedeckError(f"adopt 소스 폴더가 없다: {src}")
    try:
        from PIL import Image
        if str(_REPO_ROOT / "app") not in _sys.path:
            _sys.path.insert(0, str(_REPO_ROOT / "app"))
        import image_fit
    except ImportError as e:
        raise ImagedeckError(
            "adopt는 Pillow가 필요하다(PNG 변환·정확 px 리사이즈가 본체) - pip install Pillow"
        ) from e

    manifest = _load_json(manifest_path)
    targets = _adopt_targets(manifest)
    by_out_name = {s["out_name"]: s for s in targets.values()}
    by_n = _storyline_by_n(run)
    only_s = {str(x) for x in only} if only else None
    slides_dir = run / SLIDES_DIR
    slides_dir.mkdir(parents=True, exist_ok=True)

    report: dict[str, list] = {"adopted": [], "replaced": [], "unmatched": [], "failed": []}
    for f in sorted(src.iterdir()):
        if not f.is_file() or f.suffix.lower() not in _ADOPT_SRC_EXTS:
            continue
        s = by_out_name.get(f.name)
        if s is None:
            m = _ADOPT_NAME_RE.match(f.stem)
            if m:
                s = targets.get(f"{int(m.group(1))}{m.group(2).upper()}")
        if s is None:
            report["unmatched"].append(f.name)
            continue
        if only_s and str(s["n"]) not in only_s:
            continue
        exp = s.get("expected_px") or {}
        w, h = int(exp.get("w") or 0), int(exp.get("h") or 0)
        if not (w and h):
            report["failed"].append(f"{f.name}: manifest에 expected_px 없음")
            continue
        out = slides_dir / s["out_name"]
        existed = out.exists()
        try:
            with Image.open(f) as img:
                inside = isinstance(s.get("km"), dict) and page_structure.drop(run)
                image_fit.fit(img, w, h, **({} if inside or s.get("km_said") else page_structure.overlay_reserve(run, by_n.get(str(s["n"])) or {}))).save(out, format="PNG")
                if inside:
                    km_draw.record(run, out, s["n"], "unread", "이 방식은 이미지의 글자를 자동으로 확인하지 못한다")
                where = (capture_slides.plates(run, s, out)
                         if s.get("panel") and capture_slides.mode(run, s["n"]) == "ai" else None)
                if where:

                    capture_slides.insert_capture(s, out, where, out)
                    capture_slides.keep_ai(run, s, out, "whole")
        except (OSError, ValueError) as e:
            report["failed"].append(f"{f.name}: {e}")
            continue
        report["replaced" if existed else "adopted"].append(s["out_name"])
    report["missing"] = [
        s["out_name"] for s in targets.values() if not (slides_dir / s["out_name"]).exists()
    ]
    write_manual_guide(run)
    return report


def png_dims(path: Path) -> tuple[int, int] | None:
    with open(path, "rb") as f:
        head = f.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", head[16:24])
    return int(w), int(h)


EDGE_BAND_PX = 12

EDGE_INK_RATIO_BAD = 0.35
MARGIN_X_PX_DEFAULT = 64
MARGIN_Y_PX_DEFAULT = 24
MARGIN_INK_RATIO_BAD = 0.30
BG_SAMPLE_TOLERANCE = 24


FONT_BREAKAGE_GLYPH_W_PX = (6, 90)
FONT_BREAKAGE_GLYPH_H_MIN_PX = 8
FONT_BREAKAGE_MIN_GLYPHS = 6
FONT_BREAKAGE_DUP_RATIO_BAD = 0.6


def _pil_available() -> bool:
    try:
        import PIL
        return True
    except Exception:
        return False


def _corner_bg_rgb(img) -> tuple[int, int, int]:
    w, h = img.size
    pts = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)]
    px = [img.getpixel(p) for p in pts]
    px = [(p if isinstance(p, tuple) else (p, p, p))[:3] for p in px]
    return tuple(sum(c[i] for c in px) // len(px) for i in range(3))


def _ink_ratio(img, box: tuple[int, int, int, int], bg: tuple[int, int, int],
              tol: int = BG_SAMPLE_TOLERANCE) -> float:
    l, t, r, b = box
    l, t = max(0, int(l)), max(0, int(t))
    r, b = min(img.width, int(r)), min(img.height, int(b))
    if r <= l or b <= t:
        return 0.0
    data = img.crop((l, t, r, b)).getdata()
    total = len(data)
    if not total:
        return 0.0
    ink = sum(
        1 for p in data
        if abs(p[0] - bg[0]) > tol or abs(p[1] - bg[1]) > tol or abs(p[2] - bg[2]) > tol
    )
    return round(ink / total, 3)


def _font_breakage_heuristic(img, bg: tuple[int, int, int], tol: int = BG_SAMPLE_TOLERANCE) -> dict:
    w, h = img.size
    r0, g0, b0 = bg
    data = img.getdata()
    ink = [1 if (abs(p[0] - r0) > tol or abs(p[1] - g0) > tol or abs(p[2] - b0) > tol) else 0
           for p in data]
    row_counts = [sum(ink[y * w:(y + 1) * w]) for y in range(h)]
    band_rows = [y for y, c in enumerate(row_counts) if c > 0]
    bands: list[tuple[int, int]] = []
    if band_rows:
        start = prev = band_rows[0]
        for y in band_rows[1:]:
            if y - prev > 2:
                bands.append((start, prev + 1))
                start = y
            prev = y
        bands.append((start, prev + 1))

    lo, hi = FONT_BREAKAGE_GLYPH_W_PX
    max_ratio = 0.0
    checked_bands = 0
    for (y0, y1) in bands:
        if y1 - y0 < FONT_BREAKAGE_GLYPH_H_MIN_PX:
            continue
        col_has = []
        for x in range(w):
            has = False
            for y in range(y0, y1):
                if ink[y * w + x]:
                    has = True
                    break
            col_has.append(has)
        segs = []
        x = 0
        while x < w:
            if col_has[x]:
                x0 = x
                while x < w and col_has[x]:
                    x += 1
                segs.append((x0, x))
            else:
                x += 1
        glyphs = [(a, b) for a, b in segs if lo <= (b - a) <= hi]
        if len(glyphs) < FONT_BREAKAGE_MIN_GLYPHS:
            continue
        checked_bands += 1
        counts: dict = {}
        for gx0, gx1 in glyphs:
            bm = tuple(tuple(ink[y * w + gx0:y * w + gx1]) for y in range(y0, y1))
            counts[bm] = counts.get(bm, 0) + 1
        dup = sum(v for v in counts.values() if v > 1)
        ratio = dup / len(glyphs)
        if ratio > max_ratio:
            max_ratio = ratio
    return {
        "checked_bands": checked_bands,
        "max_dup_ratio": round(max_ratio, 3),
        "dup_ratio_bad": FONT_BREAKAGE_DUP_RATIO_BAD,
        "suspect": max_ratio >= FONT_BREAKAGE_DUP_RATIO_BAD,
    }


def pixel_heuristics(path: Path, *, margin_x: int = MARGIN_X_PX_DEFAULT,
                     margin_y: int = MARGIN_Y_PX_DEFAULT, edge_px: int = EDGE_BAND_PX) -> dict:
    if not _pil_available():
        return {"available": False}
    try:
        from PIL import Image
        with Image.open(path) as im:
            img = im.convert("RGB")
            w, h = img.size
            bg = _corner_bg_rgb(img)
            edge = {
                "top": _ink_ratio(img, (0, 0, w, edge_px), bg),
                "bottom": _ink_ratio(img, (0, h - edge_px, w, h), bg),
                "left": _ink_ratio(img, (0, 0, edge_px, h), bg),
                "right": _ink_ratio(img, (w - edge_px, 0, w, h), bg),
            }
            margin = {
                "top": _ink_ratio(img, (0, 0, w, margin_y), bg),
                "bottom": _ink_ratio(img, (0, h - margin_y, w, h), bg),
                "left": _ink_ratio(img, (0, 0, margin_x, h), bg),
                "right": _ink_ratio(img, (w - margin_x, 0, w, h), bg),
            }

            font_breakage = _font_breakage_heuristic(img, bg)
    except Exception as exc:
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"}
    flags: list[str] = []
    if any(v >= EDGE_INK_RATIO_BAD for v in edge.values()):
        flags.append("edge_ink_high")
    if any(v >= MARGIN_INK_RATIO_BAD for v in margin.values()):
        flags.append("margin_ink_high")
    if font_breakage["suspect"]:
        flags.append("font_breakage_suspect")
    return {
        "available": True,
        "bg_sample_rgb": list(bg),
        "edge_band_px": edge_px, "edge_ink_ratio_bad": EDGE_INK_RATIO_BAD, "edge_ink_ratio": edge,
        "margin_zone_px": {"x": margin_x, "y": margin_y}, "margin_ink_ratio_bad": MARGIN_INK_RATIO_BAD,
        "margin_ink_ratio": margin,
        "font_breakage": font_breakage,
        "flags": flags,
    }


def collect(run: Path) -> dict:
    run = Path(run)
    manifest_path = run / MANIFEST_NAME
    if not manifest_path.exists():
        raise ImagedeckError(f"{MANIFEST_NAME} 없음 - 먼저 imagedeck --bundle")
    manifest = _load_json(manifest_path)
    slides_dir = run / SLIDES_DIR
    exp = manifest.get("gen_canvas") or {}
    exp_w, exp_h = int(exp.get("w", 0)), int(exp.get("h", 0))

    results = []
    ok_count = 0
    image_total = 0
    for s in manifest.get("slides", []):
        if s.get("render") == "html":

            results.append({"n": s["n"], "variant": None, "deck_class": s.get("deck_class"),
                            "status": "html", "flags": s.get("flags", []), "missing_binds": []})
            continue
        image_total += 1
        out_name = s["out_name"]
        p = slides_dir / out_name

        sexp = s.get("expected_px") or {}
        s_w, s_h = int(sexp.get("w") or exp_w), int(sexp.get("h") or exp_h)
        entry = {"n": s["n"], "variant": s.get("variant"), "out_name": out_name,
                 "expected_px": {"w": s_w, "h": s_h}, "deck_class": s.get("deck_class"),
                 "flags": s.get("flags", []),
                 "missing_binds": s.get("missing_binds", [])}
        if not p.exists():
            entry.update(status="missing", reason=f"파일 없음: {SLIDES_DIR}/{out_name}")
            results.append(entry)
            continue
        dims = png_dims(p)
        if dims is None:
            entry.update(status="not_png", reason="PNG 헤더 아님")
            results.append(entry)
            continue
        w, h = dims
        entry["actual_px"] = {"w": w, "h": h}


        bm = s.get("body_margin") or {}
        px_heur = pixel_heuristics(
            p,
            margin_x=int(bm.get("x") or MARGIN_X_PX_DEFAULT),
            margin_y=int(bm.get("top") or MARGIN_Y_PX_DEFAULT),
        )
        entry["pixel_heuristics"] = px_heur
        if (w, h) != (s_w, s_h):
            entry.update(status="px_mismatch",
                         reason=f"기대 {s_w}x{s_h} != 실측 {w}x{h}",
                         regen_instruction=(f"장 {s['n']}{s.get('variant') or ''} 재생성: "
                                            f"정확히 {s_w}x{s_h} px, 텍스트만 유지."))
            results.append(entry)
            continue
        entry.update(status="ok")
        ok_count += 1
        results.append(entry)

    total = image_total
    pil_available = _pil_available()
    pixel_warn = [
        r for r in results
        if (r.get("pixel_heuristics") or {}).get("available") and (r["pixel_heuristics"].get("flags"))
    ]
    report = {
        "schema_version": SCHEMA_VERSION,
        "collected_at": _now(),
        "bundle_hash": manifest.get("bundle_hash"),
        "gen_canvas": exp,
        "coverage": {"ok": ok_count, "total": total},
        "flagged_slides": [r for r in results if r.get("flags") or r.get("missing_binds")],


        "pixel_heuristics_available": pil_available,
        "pixel_warnings": len(pixel_warn),
        "slides": results,
        "pass": ok_count == total and total > 0,
    }
    if not pil_available:
        report["pixel_heuristics_note"] = (
            "PIL(Pillow) 미설치 - 픽셀 휴리스틱 우아 강등(미측정, 'ok' 아님). "
            "설치하려면: pip install Pillow."
        )
    (run / COLLECT_NAME).write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (run / COLLECT_MD).parent.mkdir(parents=True, exist_ok=True)
    (run / COLLECT_MD).write_text(_collect_md(report), encoding="utf-8")


    try:
        review_scaffold(run)
    except ImagedeckError:
        pass
    return report


def _collect_md(report: dict) -> str:
    cov = report["coverage"]
    lines = [f"# imagedeck 수거 검증 (px 실측)",
             "",
             f"- 커버리지: {cov['ok']}/{cov['total']}",
             f"- 생성 캔버스: {report['gen_canvas'].get('w')} x {report['gen_canvas'].get('h')}",
             f"- 판정: {'PASS' if report['pass'] else 'FAIL'}",
             ]

    if report.get("pixel_heuristics_available"):
        lines.append(f"- 픽셀 휴리스틱 경고: {report.get('pixel_warnings', 0)}건(warn 등급 - fail 아님, 눈으로 확인 요망)")
    else:
        lines.append(f"- 픽셀 휴리스틱: {report.get('pixel_heuristics_note', '미측정')}")
    lines.append("")
    for r in report["slides"]:
        tag = r["status"].upper()
        if r["status"] == "html":
            lines.append(f"- [HTML] 장 {r['n']} ({r.get('deck_class')}) - compose가 렌더(이미지 검증 제외)")
            continue
        line = f"- [{tag}] 장 {r['n']}{r.get('variant') or ''} `{r['out_name']}`"
        if r.get("reason"):
            line += f" - {r['reason']}"
        lines.append(line)
        if r.get("flags"):
            lines.append(f"    flag 보존 확인 필요: {', '.join(r['flags'])}")
        if r.get("missing_binds"):
            lines.append(f"    누락 binds([검토요망]): {', '.join(r['missing_binds'])}")
        px_flags = ((r.get("pixel_heuristics") or {}).get("flags")) or []
        if px_flags:
            lines.append(f"    [WARN] 픽셀 휴리스틱: {', '.join(px_flags)}(오탐 여지 있음 - 직접 확인)")
    return "\n".join(lines) + "\n"


def _brand(run: Path) -> dict:
    brief_path = run / "design_brief.json"
    if not brief_path.exists():
        return {}
    try:
        return (_load_json(brief_path) or {}).get("brand") or {}
    except (OSError, json.JSONDecodeError):
        return {}


PREVIEW_HTML = "deck.preview.html"


def _web_paths(html: str, run: Path, out: Path) -> str:
    import os
    prefix = Path(run).resolve().as_uri().rstrip("/") + "/"
    rel = os.path.relpath(Path(run).resolve(), Path(out).resolve().parent).replace("\\", "/")
    rel = "" if rel == "." else rel.rstrip("/") + "/"
    return html.replace(prefix, rel)


def _logo_src(logo: str | None, run: Path) -> str | None:
    if not logo:
        return None
    p = Path(logo)
    if not p.is_absolute():
        p = run / logo
    if not p.exists():
        return None
    return p.resolve().as_uri()


def _select_final_slides(slides: list[dict]) -> list[dict]:
    by_slide: dict = {}
    for s in slides:
        by_slide.setdefault(s["n"], []).append(s)
    chosen: list[dict] = []
    for n in sorted(by_slide, key=lambda x: (str(x).zfill(3))):
        cands = by_slide[n]
        if any(c.get("content_split") for c in cands):
            chosen.extend(sorted(cands, key=lambda c: (c.get("variant") or "")))
            continue
        pick = next((c for c in cands if c.get("variant") is None), None) \
            or next((c for c in cands if c.get("variant") == "A"), None) \
            or cands[0]
        chosen.append(pick)
    return chosen


def _resolve_chrome_skin(run: Path, manifest: dict) -> dict:
    if manifest.get("design_contract"):
        contract = design_contract.load(run)
        if contract is not None:
            return contract.get("chrome_contract") or {}
    sp = manifest.get("skin_path")
    if sp and Path(sp).is_file():
        try:
            return _load_json(Path(sp))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def compose_preview(run: Path) -> "dict | None":
    run = Path(run)
    if not (run / MANIFEST_NAME).is_file():
        return None
    try:
        return compose(run, out=run / PREVIEW_HTML)
    except Exception:
        return None


def para_numbers(slides: list[dict], classes: dict[str, str]) -> dict[str, int]:
    body = [s for s in slides if classes.get(str(s.get("n"))) not in ("cover", "toc")
            and not (s.get("fields") or {}).get("statement")]
    own = {}
    for s in body:
        no = chrome_tpl.title_no(s.get("section")) or chrome_tpl.title_no(s.get("title"))
        m = re.match(r"\d+", no)
        if m:
            own[str(s.get("n"))] = int(m.group(0))
    if own:
        return own
    return {str(n): i for i, p in enumerate(background_plan.paragraphs(body, classes), 1) for n in p["ns"]}


def _mark_said(slides: list[dict]) -> list[dict]:
    flat = lambda v: " ".join(str(v or "").split())
    return [{**b, "_sub_said": True} if a and (a.get("fields") or {}).get("statement") and flat(b.get("message"))
            and flat(a.get("title")) == flat(b.get("message")) else b for a, b in zip([None, *slides], slides)]


def _closing_text_only(entry: dict, slide: dict) -> bool:
    return (entry.get("render") == "html_form" and entry.get("form_choice") == "html"
            and str(slide.get("template_id") or "") in ("closing_thanks", "closing")
            and not slide.get("bullets") and not slide.get("fields"))


def _closing_full(run: Path, slide: dict) -> bool:
    return not slide.get("_background") and not theme_css(Path(run)).strip()


def _closing_html(slide: dict, project: str) -> str:
    msg = str(slide.get("message") or "")
    return (f'<div class="end-inner"><div class="end-title">{_esc(slide.get("title") or "감사합니다")}</div><div class="cv-rule"></div>'
            + (f'<div class="end-msg">{_esc(msg)}</div>' if msg else "") + f'<div class="cv-meta">{_esc(project)}</div></div>')


def compose(run: Path, out: "Path | None" = None) -> dict:
    run = Path(run)
    manifest_path = run / MANIFEST_NAME
    if not manifest_path.exists():
        raise ImagedeckError(f"{MANIFEST_NAME} 없음 - 먼저 imagedeck --bundle")
    manifest = _load_json(manifest_path)
    slides_dir = run / SLIDES_DIR
    exp = manifest.get("export") or {}
    ch = manifest.get("chrome") or {}
    header_h = int(ch.get("header_h") or 0)
    footer_h = int(ch.get("footer_h") or 0)
    W, H = int(exp.get("w", 0)), int(exp.get("h", 0))
    project = manifest.get("project") or run.name


    skin = _resolve_chrome_skin(run, manifest)
    if manifest.get("classes_enabled") and skin.get("slide_classes"):
        return _compose_hybrid(run, manifest, skin, out=out)

    brand = _brand(run)
    client_logo = _logo_src(brand.get("client_logo"), run)
    proposer_logo = _logo_src(brand.get("proposer_logo"), run)
    placement = brand.get("placement") or {}
    client_on = placement.get("client", "cover")
    proposer_on = placement.get("proposer", "all")


    chosen = _select_final_slides(manifest.get("slides", []))

    total = len(chosen)
    used, missing = 0, []
    slide_html = []
    for idx, s in enumerate(chosen, start=1):
        img = slides_dir / s["out_name"]
        section = ""
        is_cover = idx == 1
        show_client = client_logo and (client_on == "all" or (client_on == "cover" and is_cover))
        show_proposer = proposer_logo and (proposer_on == "all" or (proposer_on == "cover" and is_cover))
        header = ""
        if header_h > 0:
            header = (f'<header class="chrome-h" style="height:{header_h}px">'
                      f'<span class="proj">{_esc(project)}</span>'
                      f'<span class="page">{idx} / {total}</span></header>')
        footer = ""
        if footer_h > 0:
            logos = ""
            if show_client:
                logos += f'<img class="logo client" src="{client_logo}" alt="client">'
            if show_proposer:
                logos += f'<img class="logo proposer" src="{proposer_logo}" alt="proposer">'
            footer = (f'<footer class="chrome-f" style="height:{footer_h}px">{logos}</footer>')
        if img.exists():
            used += 1
            body = f'<img class="content" src="{img.resolve().as_uri()}" alt="slide {s["n"]}">'
        else:
            missing.append(s["out_name"])
            body = (f'<div class="content missing">이미지 없음: {SLIDES_DIR}/{_esc(s["out_name"])}'
                    f'<br>(imagedeck --collect 로 확인)</div>')
        slide_html.append(
            f'<section class="slide" style="width:{W}px;height:{H}px">'
            f'{header}<div class="body" style="height:{H-header_h-footer_h}px">{body}</div>{footer}'
            f'</section>')

    _so, _sc, _scss = _stage_wrap(W, H)
    html = _COMPOSE_SHELL.format(
        project=_esc(project), W=W, H=H,
        slides="\n".join(slide_html), stage_open=_so, stage_close=_sc, stage_css=_scss)
    out = Path(out) if out else run / COMPOSE_HTML
    out.write_text(_web_paths(html, run, out), encoding="utf-8")
    return {"out": str(out), "slides": total, "images_used": used, "missing": missing,
            "chrome": {"header_h": header_h, "footer_h": footer_h}}


def _esc(text: Any) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


_VAR_MAP = [("ink", "--ink", "16324C"), ("ink_deep", "--ink-deep", "0F2438"),
            ("accent", "--accent", "E8590C"), ("bg", "--bg", "F8F7F4"),
            ("gray_text", "--gray", "5C6470"), ("line", "--line", "DDE1E6"),
            ("line_strong", "--line-strong", "C9D1DA")]


def _hexcolor(value: Any, default: str) -> str:
    c = str(value or default)
    return c if c.startswith("#") else "#" + c


def _variant_style(skin: dict, slide: dict) -> str:
    name = slide.get("style_variant")
    if slide.get("_background"):
        colors = slide["_background"]["colors"]
    else:
        if not name:
            return ""
        var = (skin.get("variants") or {}).get(str(name))
        if not isinstance(var, dict):
            return ""
        colors = var.get("colors") or {}
    decls = []
    for key, cssvar, _d in _VAR_MAP:
        if key in colors:
            decls.append(f"{cssvar}:{_hexcolor(colors[key], _d)}")
    return ";".join(decls)


def _flag_pills(flags: list[str]) -> str:
    pills = []
    for f in flags:
        label = str(f).strip("[]")
        if label != "예시":
            continue
        cls = "flag example" if label == "예시" else "flag"
        pills.append(f'<span class="{cls}">{_esc(label)}</span>')
    return f'<div class="flags">{"".join(pills)}</div>' if pills else ""


def _bg_layer(slide: dict, run: Path) -> str:
    src = _logo_src((slide.get("fields") or {}).get("background_image"), run)
    if not src:
        return ""
    return (f'<div class="bg" style="background-image:url({src})"></div>'
            '<div class="scrim light"></div>')


_DECOR_ANCHORS = {
    "top-left": ("top", "left"),
    "top-right": ("top", "right"),
    "bottom-left": ("bottom", "left"),
    "bottom-right": ("bottom", "right"),
}


def _resolve_decor_slots(skin: dict, cls: str, run: Path, warnings: list[str]) -> list[dict]:
    slots = skin.get("decor_slots")
    if not isinstance(slots, list) or not slots:
        return []
    cls_spec = (skin.get("slide_classes") or {}).get(cls) or {}
    if cls_spec.get("decor") is False:
        return []
    resolved: list[dict] = []
    for slot in slots:
        if not isinstance(slot, dict):
            continue
        slot_id = str(slot.get("id") or "decor")
        anchor = str(slot.get("anchor") or "")
        if anchor not in _DECOR_ANCHORS:
            warnings.append(f"decor_slots '{slot_id}': anchor 미지원({anchor!r}) - 건너뜀")
            continue
        image = slot.get("image")
        if not image:
            warnings.append(f"decor_slots '{slot_id}': image 경로 없음 - 건너뜀")
            continue
        width = slot.get("width")
        if not width:
            warnings.append(f"decor_slots '{slot_id}': width 없음 - 건너뜀")
            continue
        p = Path(str(image))
        if not p.is_absolute():
            p = run / image
        if not p.is_file():
            warnings.append(f"decor_slots '{slot_id}': 이미지 없음({image}) - 건너뜀")
            continue
        opacity = slot.get("opacity")
        try:
            op = float(opacity) if opacity is not None else 1.0
        except (TypeError, ValueError):
            op = 1.0
        op = min(1.0, max(0.0, op))
        resolved.append({
            "id": slot_id, "path": p, "anchor": anchor,
            "offset_x": int(slot.get("offset_x") or 0),
            "offset_y": int(slot.get("offset_y") or 0),
            "width": int(width), "opacity": op,
        })
    return resolved


def _decor_layer_html(skin: dict, cls: str, run: Path, warnings: list[str]) -> str:
    resolved = _resolve_decor_slots(skin, cls, run, warnings)
    if not resolved:
        return ""
    parts = []
    for d in resolved:
        v_side, h_side = _DECOR_ANCHORS[d["anchor"]]
        style = (f'position:absolute;{v_side}:{d["offset_y"]}px;{h_side}:{d["offset_x"]}px;'
                 f'width:{d["width"]}px;opacity:{d["opacity"]};pointer-events:none')
        parts.append(f'<img class="decor" src="{d["path"].resolve().as_uri()}" '
                     f'alt="{_esc(d["id"])}" style="{style}">')
    return "".join(parts)


def _section_order(slides: list) -> list:
    seen = []
    for s in slides:
        sec = s.get("section")
        if sec and sec not in seen:
            seen.append(sec)
    return seen


def _chrome_header(slide: dict, hh: int, proposer_logo: str | None,
                   proposer_name: str, flags: list[str]) -> str:
    if hh <= 0:
        return ""
    badge = f'<span class="badge">{_esc(slide.get("section"))}</span>' if slide.get("section") else ""
    title = f'<div class="title">{theme_ref.title_html(slide.get("title") or "", slide.get("n"), slide.get("_title_em"))}</div>'
    subtitle = f'<div class="subtitle">{_esc(slide.get("message"))}</div>' if slide.get("message") else ""
    if proposer_logo:
        logo = f'<div class="logo"><img src="{proposer_logo}" alt="proposer"></div>'
    elif proposer_name:
        logo = f'<div class="proposer-name">{_esc(proposer_name)}</div>'
    else:
        logo = ""
    return (f'<header class="ck-h" style="height:{hh}px">'
            f'{badge}{title}{subtitle}{logo}{_flag_pills(flags)}</header>')


def plain_header_need(slide: dict, title_px: int = 44, sub: bool = True) -> int:
    need = 24 + round(title_px * 1.15) + 20
    if slide.get("section"):
        need += 42 + 14
    if slide.get("message") and sub:
        need += 8 + 25
    return need


def short_header_slides(pairs: "list[tuple[int, dict, int]]", title_px: int = 44,
                        sub: bool = True) -> "tuple[list[int], int]":
    short, need_max = [], 0
    for n, slide, hh in pairs:
        if hh <= 0:
            continue
        need = plain_header_need(slide, title_px, sub)
        if hh < need:
            short.append(n)
            need_max = max(need_max, need)
    return short, need_max


def short_header_warning(short: list, need: int, hh: int) -> str:
    return (f"제목 영역이 모자란 장: {background_plan.fmt_slides(short)} - 높이 {hh}px에 이름표·제목·부제가 "
            f"다 들어가려면 {need}px 이상이 필요하다. 부제가 구분선 아래로 밀려 본문과 겹친다 - "
            "스킨 chrome.header_h나 run의 design_contract_overrides.json으로 높이를 올리거나 부제를 줄여라")


def _band_text(slide: dict, hh: int, inner_w: int, has_logo: bool, proposer_name: str) -> dict:
    reserve = 250 if has_logo else (400 if proposer_name else 64)
    width = inner_w - 64 - reserve
    return {**background_plan.band_layout(hh, label=bool(slide.get("section")), sub=bool(slide.get("message")),
                                          title=str(slide.get("title") or ""), width=width), "width": width}


def _band_header(slide: dict, hh: int, inner_w: int, proposer_logo: str | None,
                 proposer_name: str, flags: list[str]) -> str:
    if hh <= 0:
        return ""
    place = (slide.get("_background") or {}).get("place") or {}
    tx = int(place.get("title_x") or 64)
    show_label = place.get("label", True) is not False
    s2 = slide if show_label else {**slide, "section": ""}
    t = _band_text(s2, hh, inner_w - (tx - 64), bool(proposer_logo), proposer_name)
    lx = f"left:{tx}px;" if tx != 64 else ""
    parts = []
    num = place.get("number")
    if num and slide.get("_para_no"):
        parts.append(f'<div class="bd-num" style="position:absolute;left:{num["x"]}px;top:{num["y"]}px;width:{num["w"]}px;'
                     f'height:{num["h"]}px;display:flex;align-items:center;justify-content:center;font-weight:800;'
                     f'font-size:{int(num["h"] * .62)}px;color:#{num.get("color") or "FFFFFF"}">{int(slide["_para_no"])}</div>')
    if t["label_y"] is not None:
        parts.append(f'<div class="bd-label" style="{lx}top:{t["label_y"]}px">{_esc(s2["section"])}</div>')
    parts.append(f'<div class="bd-title" style="{lx}top:{t["title_y"]}px;width:{t["width"]}px;'
                 f'font-size:{t["title_px"]}px;line-height:{t["title_h"]}px">'
                 f'{theme_ref.title_html(slide.get("title") or "", slide.get("n"), slide.get("_title_em"))}</div>')
    if t["sub_y"] is not None:
        parts.append(f'<div class="bd-sub" style="{lx}top:{t["sub_y"]}px">{_esc(slide["message"])}</div>')
    if proposer_logo:
        parts.append(f'<div class="logo"><img src="{proposer_logo}" alt="proposer"></div>')
    elif proposer_name:
        parts.append(f'<div class="proposer-name">{_esc(proposer_name)}</div>')
    return (f'<header class="ck-h on-band" style="height:{hh}px">{"".join(parts)}{_flag_pills(flags)}</header>')


def _background_picture(run: Path, bg: dict, W: int, H: int, band_h: int) -> Path:
    try:
        return background_plan.ensure_picture(run, bg, width=W, height=H, band_h=band_h)
    except background_plan.BackgroundPlanError as exc:
        raise ImagedeckError(str(exc)) from exc


def _plan_stale(skin: dict, slide: dict, entry: dict) -> str | None:
    lay = resolve_slide_layout(skin, canvas_dims(skin), slide)
    if lay["image"] != "body" or "body_margin" not in entry:
        return None
    if lay["chrome"] == (entry.get("chrome") or {}) and lay["body_margin"] == entry["body_margin"]:
        return None
    return f"장 {entry.get('n')}: 배경의 본문 자리가 번들 뒤에 바뀌었다 - imagedeck --bundle부터 다시 하라"


def _undrawn(entry: dict) -> str:
    return (f"장 {entry.get('n')}: 이 장 종류({entry.get('deck_class')})의 본문은 조립기가 그리지 못한다 - "
            "제목 띠만 있고 본문이 비어 있다(본문 그림 장으로 바꾸거나 HTML로 따로 만들어라)")


def _dark_colors(bg: dict) -> dict:
    return {k: bg["title"] for k in ("ink", "ink_deep", "accent", "gray_text", "line_strong")}


_COVER_TONE_CSS = """
  .slide.cover.cv-dark .inner { background:linear-gradient(135deg, var(--cv-a) 0%, var(--cv-b) 70%); }
  .slide.cover.cv-dark .scrim { background:var(--cv-scrim); }
  .slide.cover.cv-light .inner { background:var(--bg); color:var(--ink-deep); }
  .slide.cover.cv-light .inner::before { content:""; position:absolute; left:0; top:0; bottom:0; width:28px;
    background:var(--cv-b); z-index:1; }
  .slide.cover.cv-light .scrim { background:rgba(255,255,255,.78); }
  .slide.cover.cv-light .cv-label, .slide.cover.cv-light .cv-meta, .slide.cover.cv-light .cv-info { color:var(--gray); }
"""

_PLAN_CSS = """
  .slide.planned .inner, .slide.planned .ck-h, .slide.planned .ck-f { background:transparent; }
  .ck-h.on-band { padding:0; border-bottom:0; color:var(--bt); }
  .on-band .bd-label, .on-band .bd-title, .on-band .bd-sub { position:absolute; left:64px; white-space:nowrap; }
  .on-band .bd-label { font-size:20px; line-height:24px; font-weight:600; opacity:.88; }
  .on-band .bd-title { font-weight:800; white-space:normal; }
  .on-band .bd-sub { font-size:21px; line-height:28px; font-weight:500; opacity:.94; }
  .ck-h.on-band .proposer-name { color:var(--bt); top:24px; }
  .ck-h.on-band .logo { top:20px; }
  .ck-h.on-band .logo img { background:rgba(255,255,255,.92); padding:6px 10px; border-radius:6px; }
  .ck-h.on-band .flags { top:auto; bottom:12px; }
  .slide.planned.on-dark .dv-ghost { color:rgba(255,255,255,.1); }
  .slide.cover.planned.on-light .inner { color:var(--ink-deep); }
  .slide.statement:where(.on-light) .inner { background:transparent !important; }
  .slide.statement:where(.on-light) .st-inner { color:var(--ink-deep); }
  .slide.cover.planned.on-light .cv-label, .slide.cover.planned.on-light .cv-meta, .slide.cover.planned.on-light .cv-info { color:var(--gray); }
"""


def _chrome_footer(fh: int, client_logo: str | None, project: str,
                   proposer_name: str, page: str) -> str:
    if fh <= 0:
        return ""
    logo = f'<img class="logo" src="{client_logo}" alt="client">' if client_logo else ""
    co = f'<span class="sep">|</span><span>{_esc(proposer_name)}</span>' if proposer_name else ""
    return (f'<footer class="ck-f" style="height:{fh}px">{logo}'
            f'<span class="proj">{_esc(project)}</span>{co}'
            f'<span class="page">{page}</span></footer>')


def _cover_label(slide: dict, meta: dict, run: "Path | None") -> tuple[str, str]:
    fields = slide.get("fields") or {}
    bid_no = fields.get("bid_no") or meta.get("bid_no") or meta.get("bid") or ""
    kind = None
    if run is not None:
        try:
            import pipeline_state
            kind = ((pipeline_state.load(run) or {}).get("input") or {}).get("kind")
        except Exception:
            kind = None
    if bid_no or kind == "bid" or kind is None and not (slide.get("message") or fields.get("concept_message")):
        return "PROPOSAL", str(bid_no)
    return str(fields.get("concept_message") or slide.get("message") or ""), ""


def _cover_html(slide: dict, meta: dict, run: Path, project: str, proposer_name: str,
                client_logo: str | None, proposer_logo: str | None,
                decor_html: str = "") -> str:
    fields = slide.get("fields") or {}
    bid_no = fields.get("bid_no") or meta.get("bid_no") or meta.get("bid") or ""
    date = fields.get("date") or meta.get("date") or ""
    title = slide.get("title") or fields.get("project_title") or project
    bg_src = _logo_src(fields.get("background_image"), run)
    bg = (f'<div class="bg" style="background-image:url({bg_src})"></div><div class="scrim"></div>'
          if bg_src else "")
    _lab, _no = _cover_label(slide, meta, run)
    label = _esc(_lab) + (f' · <span class="no">{_esc(_no)}</span>' if _no else "")
    meta_line = " · ".join(_esc(x) for x in (date, proposer_name) if x)

    info = "".join(f"<div>{_esc(x)}</div>" for x in (slide.get("bullets") or []) if isinstance(x, str) and x.strip())
    logos = "".join(f'<img src="{src}" alt="logo">'
                    for src in (client_logo, proposer_logo) if src)
    logos_html = f'<div class="cv-logos">{logos}</div>' if logos else ""

    return (f'{bg}{decor_html}<div class="cv-inner"><div class="cv-label">{label}</div>'
            f'<div class="cv-title">{_esc(title)}</div><div class="cv-rule"></div>'
            + (f'<div class="cv-info">{info}</div>' if info else "")
            + (f'<div class="cv-meta">{meta_line}</div>' if meta_line else "")
            + f'</div>{logos_html}')


def _toc_items(slide: dict, all_slides: list) -> list:
    fields = slide.get("fields") or {}
    items = fields.get("items")
    rows = []
    if isinstance(items, list) and items:
        for i, it in enumerate(items, start=1):
            if isinstance(it, dict):
                rows.append((str(it.get("no") or i).zfill(2),
                             str(it.get("title") or ""),
                             str(it.get("sub") or it.get("subtitle") or "")))
            else:
                rows.append((str(i).zfill(2), str(it), ""))
    else:
        for i, sec in enumerate(_section_order(all_slides), start=1):
            rows.append((str(i).zfill(2), str(sec), ""))
    return rows


def _structure_sample() -> str:
    dummy = {"n": 9, "section": "2-3. 단락 이름", "title": "제목 글", "message": "한 줄 요지"}
    toc_slides = [{"n": 2, "template_id": "agenda"}, {"n": 3, "section": "1. 단락 하나"}, {"n": 4, "section": "2. 단락 둘"}]
    try:
        hdr = _chrome_header(dummy, 184, None, "제안사", [])
        toc = _toc_html({"n": 2}, toc_slides)
        ftr = _chrome_footer(80, None, "덱 이름", "", "09 / 13")
    except Exception:
        return ""
    return ("\n### 엔진이 실제로 그리는 구조 — CSS는 이 구조에 맞춰 쓴다\n"
            "기본 CSS 요점: `.ck-h` 세로로 쌓기(padding 24px 64px 0, 제목 44px·부제 21px) · `.toc-grid` 2열 격자"
            "(gap 34px 56px, padding 56px 110px, 세로 가운데) · `.toc-item` 가로(번호 상자 56px + 글, 세로 가운데) · "
            "`.ck-f` 가로(덱 이름 왼쪽 · 쪽 번호 오른쪽). 구조 자체가 레퍼런스와 다르면 CSS로 비틀지 말고 "
            "theme/chrome.html 틀(header·footer·toc)로 짠다.\n"
            f"```html\n<!-- 제목줄 -->\n{hdr}\n<!-- 목차 본문 -->\n{toc}\n<!-- 바닥줄 -->\n{ftr}\n```\n"
            "적용한 뒤에는 07 견본(theme_preview/theme_*.png)을 열어 레퍼런스와 나란히 보고 마친다 — 「검사 0건」은 이름 검사일 뿐 "
            "눈으로 본 결과가 아니다(글 정렬·빈 자리·크기 비례는 그림으로만 보인다).\n")


def _toc_html(slide: dict, all_slides: list, item_tpl: str = "") -> str:
    rows = _toc_items(slide, all_slides)
    cells = []
    if item_tpl:
        for no, tt, ts in rows:
            cells.append(f'<div class="toc-item toc-custom">{chrome_tpl.toc_html(item_tpl, str(no), str(tt), str(ts or ""))}</div>')
        return f'<div class="toc-grid toc-custom-grid">{"".join(cells)}</div>'
    for no, tt, ts in rows:
        sub = f'<div class="ts">{_esc(ts)}</div>' if ts else ""
        cells.append(f'<div class="toc-item"><div class="num">{_esc(no)}</div>'
                     f'<div><div class="tt">{_esc(tt)}</div>{sub}</div></div>')
    return f'<div class="toc-grid">{"".join(cells)}</div>'


def _statement_html(slide: dict) -> str:
    fields = slide.get("fields") or {}
    text = fields.get("section_title") or slide.get("title") or ""
    return (f'<div class="st-inner"><div class="st-rule"></div><div class="st-text">{_esc(text)}</div>'
            f'<div class="st-rule"></div></div>')


def _divider_html(slide: dict, all_slides: list) -> str:
    fields = slide.get("fields") or {}
    if fields.get("statement"):
        return _statement_html(slide)
    sec = slide.get("section")
    order = _section_order(all_slides)
    no = fields.get("no") or ((order.index(sec) + 1) if sec in order else "")
    no_txt = str(no).zfill(2) if str(no).isdigit() else str(no)
    label = fields.get("label") or (f"SECTION {no_txt}" if no_txt else (sec or ""))
    sub = slide.get("message") or fields.get("sub") or ""
    ghost = f'<div class="dv-ghost">{_esc(no_txt)}</div>' if no_txt else ""
    return (f'{ghost}<div class="dv-inner"><div class="dv-label">{_esc(label)}</div>'
            f'<div class="dv-title">{_esc(slide.get("title") or sec or "")}</div>'
            + (f'<div class="dv-sub">{_esc(sub)}</div>' if sub else "")
            + '<div class="dv-rule"></div></div>')


def _compose_hybrid(run: Path, manifest: dict, skin: dict, *, out: "Path | None" = None,
                    body_placeholder: "Callable[[dict], str] | None" = None) -> dict:
    slides_dir = run / SLIDES_DIR
    exp = manifest.get("export") or {}
    W, H = int(exp.get("w", 0)), int(exp.get("h", 0))
    project = manifest.get("project") or run.name
    cover_tone_used = False

    try:
        storyline = _load_json(run / "storyline.json")
    except (OSError, json.JSONDecodeError):
        storyline = {}
    meta = storyline.get("meta") or {}
    all_slides = storyline.get("slides") or []


    all_slides, deck_overrides = _apply_deck_overrides(all_slides, run)
    all_slides = _drop_resolved(all_slides, _resolved_tags(run, all_slides))
    all_slides = background_plan.attach(all_slides, skin)
    try:
        _pno = para_numbers(all_slides, background_plan.classes_of(all_slides, lambda s: slide_class(s, skin)))
        all_slides = [{**s, "_para_no": _pno.get(str(s.get("n")))} for s in all_slides]
    except Exception:
        pass
    _own_msg = ".slide__msg" in theme_css(run) and not key_message.overriding(run)
    _te = theme_ref.load_title_emphasis(run)
    if _te:
        all_slides = [{**s, "_title_em": _te} for s in all_slides]
    all_slides = _mark_said(all_slides)
    lost_bg = background_plan.unassigned(all_slides, skin)
    by_n = {str(s.get("n")): s for s in all_slides}

    brand = _brand(run)
    client_logo = _logo_src(brand.get("client_logo"), run)
    proposer_logo = _logo_src(brand.get("proposer_logo"), run)
    proposer_name = brand.get("proposer_name") or ""
    placement = brand.get("placement") or {}
    client_on = placement.get("client", "all")
    proposer_on = placement.get("proposer", "all")


    chosen = _select_final_slides(manifest.get("slides", []))


    frame_spec = (skin.get("chrome") or {}).get("frame") or {}
    frame_color = _hexcolor((skin.get("colors") or {}).get(frame_spec.get("color") or "", "")
                            or frame_spec.get("color"), "E8590C")

    frame_image = _logo_src(frame_spec.get("image"), run)


    _ctpl, _cprobs = chrome_tpl.load(run)

    _drop_sub = page_structure.drop(run)

    def _header(slide: dict, hh: int, logo: str | None, name: str, flags: list[str]) -> str:
        if _drop_sub or slide.get("_sub_said"):
            slide = {**slide, "message": ""}
        if _ctpl.get("header") and hh > 0:
            prop = (f'<img class="logo" src="{logo}" alt="proposer">' if logo else _esc(name))
            inner_h = chrome_tpl.header_html(_ctpl["header"], slide,
                                             theme_ref.title_html(slide.get("title") or "", slide.get("n"), slide.get("_title_em")), prop)
            return f'<header class="ck-h ck-custom" style="height:{hh}px">{inner_h}{_flag_pills(flags)}</header>'
        if (slide.get("_background") or {}).get("kind") == "band":
            return _band_header(slide, hh, W - 2 * fw, logo, name, flags)
        return _chrome_header(slide, hh, logo, name, flags)

    def _footer(fh: int, client_logo_: "str | None", project_: str, name: str, page_: str) -> str:
        if _ctpl.get("footer") and fh > 0:
            cl = f'<img class="logo" src="{client_logo_}" alt="client">' if client_logo_ else ""
            return (f'<footer class="ck-f ck-custom" style="height:{fh}px">'
                    + chrome_tpl.footer_html(_ctpl["footer"], project=project_, proposer=name, page=page_, client_logo=cl)
                    + "</footer>")
        return _chrome_footer(fh, client_logo_, project_, name, page_)

    total = len(chosen)
    used, missing = 0, []
    html_slides = 0
    sections = []
    warnings: list[str] = []
    if lost_bg:
        warnings.append(f"배경이 정해지지 않은 장: {background_plan.fmt_slides(lost_bg)} - 종전 틀로 그렸다")
    warnings += [f"맞춤 제목줄·바닥줄: {p_} - 그 부분은 엔진 기본으로 그렸다" for p_ in _cprobs]
    mode, notes, moved = notes_mode(run), [], []
    hdr_pairs: list = []
    for idx, s in enumerate(chosen, start=1):
        cls = s.get("deck_class") or "content"
        slide = by_n.get(str(s["n"])) or {}
        if slide:
            s = {**s, "flags": _flags_of(slide)}
        note, n_moved = _speaker_note(slide, s, mode) if slide else ("", 0)
        notes.append(note)
        if n_moved:
            moved.append((s["n"], n_moved))
        page = s.get("page_label") or f"{idx:02d} / {total:02d}"
        vstyle = _variant_style(skin, slide)
        fw = int(s.get("frame_w") or 0)
        style = (f"width:{W}px;height:{H}px;padding:{fw}px"
                 + (f";{vstyle}" if vstyle else ""))
        ch = s.get("chrome") or {}
        hh, fh = int(ch.get("header_h") or 0), int(ch.get("footer_h") or 0)

        style += f";--hh:{hh}px;--fh:{fh}px" + (f";--para:'{int(slide['_para_no'])}'" if slide.get("_para_no") else "") \
            + (f";--n:'{int(s['n'])}'" if str(s.get("n")).isdigit() else "")
        if cls in ("content", "toc") and (slide.get("_background") or {}).get("kind") != "band":
            hdr_pairs.append((s["n"], slide or s, hh))
        cls_spec = (skin.get("slide_classes") or {}).get(cls) or {}
        bg_layer = _bg_layer(slide, run)

        decor_html = _decor_layer_html(skin, cls, run, warnings)

        bg = slide.get("_background")
        plan_cls = ""
        if bg and s.get("image_scope") != "full":
            stale = _plan_stale(skin, slide, s)
            if stale:
                warnings.append(stale)
            plan_cls = " planned " + {"band": "has-band", "plain": "on-light", "dark": "on-dark"}[bg["kind"]]
            style += f';--bt:#{bg["title"]}'
            if bg["kind"] == "dark":
                style += "".join(f";{v}:#{_dark_colors(bg)[k]}" for k, v, _d in _VAR_MAP
                                 if k in _dark_colors(bg) and cls == "divider")
            if not (slide.get("fields") or {}).get("background_image"):
                pic = _background_picture(run, bg, W, H, fw + hh).resolve().as_uri()
                style += f";background-image:url({pic});background-size:100% 100%"

        _fe = free_edit.override(run, s.get("n")) if body_placeholder is None else None
        if _fe and _fe[0] == "full":
            used += 1
            sections.append(f'<section class="slide full free-edited" style="{style}"><div class="inner"><div class="body">'
                            f'<img class="content" src="{_fe[1].resolve().as_uri()}" alt="slide {s.get("n")} (자유 수정)">'
                            f'</div></div></section>')
            continue
        if s.get("render") == "html":
            html_slides += 1
            if cls == "cover":
                sc = client_on in ("all", "cover") and client_logo or None
                sp_ = proposer_on in ("all", "cover") and proposer_logo or None
                inner = _cover_html(slide, meta, run, project, proposer_name, sc, sp_,
                                    decor_html)
                body_cls = "slide cover"
                _cv = None if plan_cls else look.cover_style(run, _REPO_ROOT / "skins")
                if _cv:
                    body_cls += " " + _cv["cls"]
                    style += _cv["vars"]
                    cover_tone_used = True
            elif cls == "toc":
                inner = (bg_layer + decor_html
                         + _header(slide, hh, proposer_logo if proposer_on == "all" else None,
                                   proposer_name, s.get("flags") or [])
                         + _toc_html(slide, all_slides, _ctpl.get("toc", ""))
                         + _footer(fh, client_logo if client_on == "all" else None,
                                          project, proposer_name, page))
                body_cls = "slide toc"
            elif bg and bg["kind"] == "band":

                warnings.append(_undrawn(s))
                inner = (decor_html + _header(slide, hh, proposer_logo if proposer_on == "all" else None,
                                              proposer_name, s.get("flags") or [])
                         + '<div class="body"></div>'
                         + _footer(fh, client_logo if client_on == "all" else None,
                                          project, proposer_name, page))
                body_cls = "slide"
            else:
                inner = (bg_layer + decor_html + _divider_html(slide, all_slides)
                         + ("" if (slide.get("fields") or {}).get("statement") else
                            _footer(fh or int((skin.get("chrome") or {}).get("footer_h") or 0),
                                    None, project, proposer_name, page)))
                body_cls = "slide divider" + (" statement" if (slide.get("fields") or {}).get("statement") else "")
            sections.append(f'<section class="{body_cls}{plan_cls}" style="{style}">'
                            f'<div class="inner">{inner}</div></section>')
            continue

        img = (_fe[1] if _fe and _fe[0] == "body" else slides_dir / s["out_name"])
        if _closing_text_only({**s, "render": "html_form", "form_choice": "html"} if body_placeholder is not None and s.get("form_choice") in (None, "html") else s, slide) and not _fe \
                and (body_placeholder is not None or img.exists()):
            used += body_placeholder is None
            if _closing_full(run, slide):
                _cv = look.cover_style(run, _REPO_ROOT / "skins")
                if _cv:
                    style += _cv["vars"]
                    cover_tone_used = True
                sections.append(f'<section class="slide cover closing{" " + _cv["cls"] if _cv else ""}" style="{style}"><div class="inner">'
                                f'{decor_html}{_closing_html(slide, project)}</div></section>')
                continue
            _km = str(slide.get("message") or "")
            slide = {**slide, "_sub_said": True}
            img_html = '<div class="km-end">' + (f'<div class="slide__msg">{_esc(_km)}</div>' if _km else "") + "</div>"
        elif body_placeholder is not None:
            img_html = body_placeholder(slide)
        elif img.exists():
            used += 1
            img_html = f'<img class="content" src="{img.resolve().as_uri()}" alt="slide {s["n"]}">'

            _kmo = "" if s.get("render") == "html_form" or s.get("km_said") else page_structure.overlay_msg(run, slide, slides_dir / s["out_name"])
            if _kmo:
                img_html = (f'<div class="content km-wrap" style="position:relative;padding:0">'
                            f'<img src="{img.resolve().as_uri()}" alt="slide {s["n"]}" style="width:100%;height:100%;display:block">'
                            f'<div class="km-over{" km-own" if _own_msg else ""}"><div class="slide__msg">{_esc(_kmo)}</div></div></div>')
        else:
            missing.append(s["out_name"])
            img_html = (f'<div class="content missing">이미지 없음: {SLIDES_DIR}/{_esc(s["out_name"])}'
                        f'<br>(imagedeck --collect 로 확인)</div>')

        if s.get("image_scope") == "full":
            overlay = ""
            if cls_spec.get("footer") == "overlay":
                overlay = (f'<div class="overlay-f"><span>{_esc(project)}</span>'
                           f'<span class="page">{page}</span></div>')
            sections.append(f'<section class="slide full" style="{style}"><div class="inner">'
                            f'{decor_html}<div class="body">{img_html}</div>{overlay}</div></section>')
        else:
            header = _header(slide, hh, proposer_logo if proposer_on == "all" else None,
                             proposer_name, s.get("flags") or [])
            footer = _footer(fh, client_logo if client_on == "all" else None,
                                    project, proposer_name, page)
            bm = s.get("body_margin") or {}
            body_style = (f'padding:{int(bm.get("top") or 0)}px {int(bm.get("x") or 0)}px '
                          f'{int(bm.get("bottom") or 0)}px')

            outer_bg = _logo_src((slide.get("fields") or {}).get("background_image"), run) \
                or (None if bg else frame_image)
            sec_style, inner_open = style, '<div class="inner">'
            if outer_bg:
                sec_style += (f";background-image:url({outer_bg});"
                              "background-size:cover;background-position:center")
                inner_open = '<div class="inner" style="background:transparent">'
            sections.append(f'<section class="slide{plan_cls}" style="{sec_style}">{inner_open}{decor_html}'
                            f'{header}<div class="body" style="{body_style}">{img_html}</div>'
                            f'{footer}</div></section>')

    typo = skin.get("typography") or {}
    family = typo.get("family") or "Pretendard"
    colors = skin.get("colors") or {}
    root_vars = ";".join(f"{cssvar}:{_hexcolor(colors.get(key), d)}" for key, cssvar, d in _VAR_MAP)
    root_vars += ";" + look.family_decls(_hexcolor(colors.get("accent"), "E8590C")) + look.point_decl(run) + look.whole_decls(run)
    _so, _sc, _scss = _stage_wrap(W, H, enabled=body_placeholder is None)
    if skin.get(background_plan.PLAN_KEY):
        _scss += _PLAN_CSS
    if cover_tone_used:
        _scss += _COVER_TONE_CSS
    if body_placeholder is not None:
        try:
            _scss += _compose_mod().CSS + _BOX_SAMPLE_CSS + page_structure.body_msg_css(run)
        except Exception:
            pass
    _scss += chrome_tpl.EMPTY_CSS
    _scss += (".km-end{width:100%;height:100%;display:flex;align-items:center;justify-content:center}"
              ".km-end .slide__msg{font-size:34px;font-weight:800;line-height:1.4;text-align:center;color:var(--ink);word-break:keep-all}")
    if page_structure.drop(run):
        _scss += page_structure.OVERLAY_CSS + key_message.css(run)
    _scss += typoset.css(run, skin.get("_structure_title_px"))
    _scss += theme_css(run)

    if _sc and _viewer_mod():
        _block = _viewer_mod().speaker_notes_block(notes)
        _sc = _sc.replace("</deck-stage>", "</deck-stage>" + _block, 1) if "</deck-stage>" in _sc else _block + _sc
    html = _HYBRID_SHELL.format(project=_esc(project), root_vars=root_vars, family=family,
                                frame_color=frame_color,
                                slides="\n".join(sections), stage_open=_so, stage_close=_sc, stage_css=_scss)
    out = Path(out) if out else run / COMPOSE_HTML
    out.write_text(_web_paths(html, run, out), encoding="utf-8")
    ch0 = manifest.get("chrome") or {}


    short, need = short_header_slides(hdr_pairs, int(skin.get("_structure_title_px") or 44), not page_structure.drop(run))
    if short:
        warnings.append(short_header_warning(short, need, min(h for n, _s, h in hdr_pairs if n in short)))
    warnings = list(dict.fromkeys(warnings))
    return {"out": str(out), "slides": total, "images_used": used, "missing": missing,
            "html_slides": html_slides, "warnings": warnings, "notes_moved": moved, "notes_mode": mode,
            "chrome": {"header_h": int(ch0.get("header_h") or 0),
                       "footer_h": int(ch0.get("footer_h") or 0)},

            "deck_overrides_applied": [d["n"] for d in deck_overrides],
            "deck_overrides": deck_overrides}


_HYBRID_SHELL = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>{project} - 이미지 덱</title>
<style>
  :root {{ {root_vars}; }}
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{ background:#222; font-family:'{family}','Noto Sans KR','Malgun Gothic',sans-serif; }}
  /* 레이어 구조: .slide(padding=바깥 프레임 띠, 배경=띠 색) > .inner(실면) > [.bg 배경층] > 크롬/본문.
     띠는 오버레이가 아니라 inset - 안쪽 전체(크롬+이미지 px)가 bundle 역산으로 함께 줄어든다. */
  .slide {{ position:relative; margin:0 auto 12px; background:{frame_color}; overflow:hidden; }}
  .inner {{ position:relative; width:100%; height:100%; background:var(--bg); overflow:hidden;
    display:flex; flex-direction:column; }}
  .bg {{ position:absolute; inset:0; background-size:cover; background-position:center; }}
  .scrim.light {{ position:absolute; inset:0; background:rgba(248,247,244,.82); }}
  /* 크롬 헤더: 섹션배지 - 제목 - 부제, 로고 우상단(고정틀), flag 딱지.
     하단 구분선 2px + 숨통(헤더 184px 기준 부제 아래 ~25px) - 2026-07-20 검토 반영 */
  .ck-h {{ flex:none; position:relative; padding:24px 64px 0; background:var(--bg);
    border-bottom:2px solid var(--line-strong); }}
  .ck-h .badge {{ display:inline-block; background:var(--badge, var(--ink)); color:var(--on-badge, #fff); font-size:22px;
    font-weight:700; padding:8px 26px; border-radius:6px; letter-spacing:.06em; }}
  .ck-h .title {{ font-size:44px; font-weight:800; color:var(--ink-deep); margin-top:14px;
    line-height:1.15; }}
  .ck-h .subtitle {{ font-size:21px; color:var(--gray); margin-top:8px; font-weight:500; }}
  .ck-h .logo {{ position:absolute; top:30px; right:64px; height:52px; }}
  .ck-h .logo img {{ height:52px; width:auto; }}
  .ck-h .proposer-name {{ position:absolute; top:38px; right:64px; font-size:20px;
    font-weight:700; color:var(--ink); }}
  .flags {{ position:absolute; right:64px; top:96px; display:flex; gap:8px; }}
  .flag {{ font-size:16px; font-weight:700; padding:4px 14px; border-radius:999px;
    background:#FFF1E6; color:#C4441C; border:1px solid #F5C6A5; }}
  .flag.example {{ background:#EEF3F9; color:#3A5A80; border-color:#C6D4E4; }}
  /* 본문 = 생성 이미지 */
  .body {{ flex:1; display:flex; align-items:center; justify-content:center; min-height:0; }}
  .content {{ display:block; width:100%; height:100%; object-fit:contain; }}
  .content.missing {{ color:#a33; font-size:20px; font-weight:500; text-align:center;
    display:flex; flex-direction:column; justify-content:center; }}
  /* 크롬 푸터: 발주처 로고 - 프로젝트명 - 제안사명 | 페이지 */
  .ck-f {{ flex:none; position:relative; display:flex; align-items:center; padding:0 64px;
    background:var(--bg); border-top:2px solid var(--line-strong);
    font-size:18px; color:var(--gray); }}
  .ck-f .logo {{ height:34px; width:auto; margin-right:18px; }}
  .ck-f .proj {{ font-weight:700; color:var(--ink); }}
  .ck-f .sep {{ margin:0 14px; color:var(--line); }}
  .ck-f .page {{ margin-left:auto; font-weight:700; color:var(--ink); letter-spacing:.08em; }}
  /* full_image: 이미지 전체 + 오버레이 푸터 */
  .slide.full .inner {{ display:block; }}
  .slide.full .body {{ position:absolute; inset:0; }}
  .overlay-f {{ position:absolute; left:0; right:0; bottom:0; height:64px; z-index:5;
    background:linear-gradient(transparent, rgba(15,36,56,.55)); display:flex;
    align-items:center; padding:0 64px; color:#fff; font-size:18px; }}
  .overlay-f .page {{ margin-left:auto; font-weight:700; letter-spacing:.08em; }}
  /* cover */
  .slide.cover .inner {{ display:block; color:#fff;
    background:linear-gradient(135deg, var(--ink-deep) 0%, var(--ink) 70%); }}
  .cover .scrim {{ position:absolute; inset:0; background:rgba(15,36,56,.55); }}
  .cv-inner {{ position:absolute; left:110px; bottom:96px; z-index:2; }}
  .cv-label {{ font-size:22px; letter-spacing:.28em; font-weight:700; color:rgba(255,255,255,.75); }}
  .cv-label .no {{ color:var(--accent); }}
  .cv-title {{ font-size:76px; font-weight:800; line-height:1.18; margin-top:26px; word-break:keep-all; overflow-wrap:break-word; text-wrap:balance; }}
  .cv-rule {{ width:120px; height:4px; background:var(--accent); margin-top:38px; }}
  .cv-info {{ margin-top:34px; font-size:24px; line-height:1.6; color:rgba(255,255,255,.92); }}
  .cv-meta {{ margin-top:44px; font-size:22px; color:rgba(255,255,255,.85); }}
  .cv-logos {{ position:absolute; right:96px; bottom:88px; display:flex; gap:20px; z-index:2; }}
  .cv-logos img {{ height:52px; width:auto; background:rgba(255,255,255,.92);
    padding:6px 10px; border-radius:6px; }}
  /* 1.87 끝인사(배경 계획이 없는 덱) — 표지와 같은 바탕, 가운데 인사 */
  .end-inner {{ position:absolute; inset:0; z-index:2; display:flex; flex-direction:column; align-items:center; justify-content:center;
    text-align:center; padding:0 180px; }}
  .end-title {{ font-size:104px; font-weight:800; line-height:1.2; word-break:keep-all; }}
  .slide__msg, .km-over {{ word-break:keep-all; text-wrap:balance; }}  /* 한 낱말만 다음 줄에 남지 않게 */
  .closing .cv-rule {{ background:rgba(255,255,255,.7); }}
  .closing.cv-light .cv-rule {{ background:var(--accent); }}
  .end-msg {{ margin-top:38px; font-size:34px; font-weight:600; line-height:1.45; word-break:keep-all; }}
  /* toc */
  .toc-grid {{ flex:1; position:relative; display:grid; grid-template-columns:1fr 1fr;
    gap:34px 56px; padding:56px 110px; align-content:center; min-height:0; }}
  .toc-item {{ display:flex; gap:24px; align-items:center;
    border-bottom:1px solid var(--line); padding-bottom:26px; }}
  .toc-item .num {{ width:56px; height:56px; border-radius:12px; background:var(--badge, var(--ink));
    color:var(--on-badge, #fff); display:flex; align-items:center; justify-content:center;
    font-size:26px; font-weight:800; flex:none; }}
  .toc-item .tt {{ font-size:28px; font-weight:700; color:var(--ink-deep); }}
  .toc-item .ts {{ font-size:19px; color:var(--gray); margin-top:6px; }}
  /* divider(간지): 대형 숫자 워터마크 + 좌하단 섹션, 푸터만 */
  .slide.divider .inner {{ display:block; }}
  /* 1.59 키 메시지 슬라이드 — 기본은 짙은 바탕 한 문장(맞춤 테마 .slide.statement가 이긴다) */
  .slide.statement .inner {{ background: radial-gradient(ellipse 70% 60% at 50% 110%, color-mix(in srgb, var(--accent) 35%, transparent), rgba(0,0,0,0) 70%),
    linear-gradient(160deg, var(--st-a, var(--ink-deep)), var(--st-b, var(--ink))) !important; display:flex !important; align-items:center; justify-content:center; }}
  .slide.statement .st-inner {{ width:78%; text-align:center; color:#fff; }}
  .slide.statement .st-text {{ font-size:64px; font-weight:800; line-height:1.3; letter-spacing:-0.02em; word-break:keep-all; text-wrap:balance; }}
  .slide.statement .st-rule {{ width:120px; height:4px; margin:36px auto; background:var(--accent); border-radius:999px; }}
  .dv-ghost {{ position:absolute; right:-30px; top:-60px; font-size:560px; font-weight:800;
    color:rgba(22,50,76,.06); line-height:1; }}
  .dv-inner {{ position:absolute; left:110px; bottom:190px; }}
  .dv-label {{ font-size:24px; letter-spacing:.26em; color:var(--accent); font-weight:800; }}
  .dv-title {{ font-size:64px; font-weight:800; color:var(--ink-deep); margin-top:22px; }}
  .dv-sub {{ font-size:23px; color:var(--gray); margin-top:16px; }}
  .dv-rule {{ width:96px; height:4px; background:var(--ink); margin-top:34px; }}
  .slide.divider .ck-f {{ position:absolute; left:0; right:0; bottom:0; }}
{stage_css}
</style></head><body>
{stage_open}
{slides}
{stage_close}
</body></html>
"""


def _viewer_mod():
    try:
        from render import viewer
    except ImportError:
        import sys as _s
        _s.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
        try:
            from render import viewer
        except ImportError:
            return None
    return viewer


def _stage_wrap(width: int, height: int, *, enabled: bool = True) -> "tuple[str, str, str]":
    if not enabled:
        return ("", "", "")
    viewer = _viewer_mod()
    if viewer is None:
        return ("", "", "")
    return (viewer.stage_open(width, height), viewer.stage_close(), viewer.STAGE_CSS)


def _drawn_prompt_body(run: Path, slide: dict, n: Any, exp_px: dict, chrome_skin: dict, box: bool = True,
                       wf_slide: "dict | None" = None, note: bool = False) -> str:
    early = drawing_note.parse(str((wf_slide or {}).get("drawing_note") or ""))["text"]
    return slide_form.drawn_prompt(
        slide, n=n, w=int(exp_px["w"]), h=int(exp_px["h"]),

        colors={**(chrome_skin.get("colors") or {}),
                **(((slide.get("_background") or {}).get("colors")) or {}),
                **({"band": " > ".join((slide.get("_background") or {}).get("band") or [])}
                   if (slide.get("_background") or {}).get("band") else {})},
        layout_refs=_drawn_layout_refs(run, n),
        family=(chrome_skin.get("typography") or {}).get("family") or "Pretendard",
        motion=bool(slide.get("form_motion")),
        key_msg=page_structure.body_line(run, slide),
        refs=look.drawn_refs_for(run, n),
        cards_block=design_knowledge_cards.reference_block(design_knowledge_cards.carry_knowledge((wf_slide or {}).get("knowledge_cards"))),
        note_block=drawing_note.ask(n, early) if note else "",
        color_block=diagram.drawn_block(diagram.for_slide(run, n)) + ("\n" if diagram.for_slide(run, n) else "") + look.prompt_block(run) + (
            "\n\n## 이 덱의 맞춤 테마(겉모양 — theme/theme.css)\n이 장도 같은 카드·칸 머리·번호 상자·강조 처리를 따른다. "
            "필요한 규칙을 이 장의 <style>에 옮겨 쓴다(선택자 이름은 이 장에 맞게 바꿔도 된다).\n```css\n"
            + theme_css(run).strip() + "\n```" if theme_css(run) else "")
        + (f"\n\n## 상자 모양(「상자 디자인」 레퍼런스에서 읽은 것)\n{box_look.lines(run)}. 「없음」은 만들지 않는다."
           if box and box_look.load(run) else ""))


def _draw_html_forms(run: Path, pairs: list, slides: list[dict]) -> list[str]:
    drawn = [(s, e) for s, e in pairs if e.get("form_choice") == "drawn"]
    pairs = [(s, e) for s, e in pairs if e.get("form_choice") != "drawn"]
    notes: list[str] = shoot_drawn(run, [e for _s, e in drawn])["notes"] if drawn else []
    if not pairs:
        return notes
    deck = Path(run) / "deck.html"
    if not deck.is_file():
        return notes + [f"장 {e['n']}: 검토 덱(deck.html)이 없어 HTML 조판 장을 찍지 못했다 - go로 검토 덱을 먼저 그려라"
                        for _s, e in pairs]
    rz = _rasterize()
    if not rz.available():
        return notes + [f"HTML 조판 장 {', '.join(str(e['n']) for _s, e in pairs)}: "
                        f"{rz.unavailable_reason() or 'playwright 미설치'} - 찍지 못했다"]
    import tempfile
    order = {id(s): i for i, s in enumerate(slides, 1)}
    by_size: dict[tuple, list] = {}
    for s, e in pairs:
        px = e["expected_px"]
        by_size.setdefault((int(px["w"]), int(px["h"])), []).append((s, e))
    out_dir = Path(run) / SLIDES_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    for (w, h), group in by_size.items():
        with tempfile.TemporaryDirectory() as tmp:
            try:
                body_only = any(e.get("image_scope") == "body" for _s, e in group)
                shots = _shoot_review_deck(deck, Path(tmp), w, h, body_only=body_only,
                                           extra_css=review_deck_css(run)) if rz is _rasterize_real() \
                    else rz.html_to_slide_pngs(deck, tmp, width_px=w, height_px=h)
            except Exception as exc:
                notes.append(f"HTML 조판 장 찍기 실패({w}x{h}): {exc}")
                continue
            for s, e in group:
                pos = order.get(id(s)) or (int(e["n"]) if str(e["n"]).isdigit() else 0)
                if not (1 <= pos <= len(shots)):
                    notes.append(f"장 {e['n']}: 검토 덱에 {pos}번째 장이 없다 - 찍지 못했다")
                    continue
                shutil.copyfile(shots[pos - 1], out_dir / e["out_name"])
    return notes


DRAWN_COLORS = "imagedeck/drawn_colors.json"


def _drawn_problems(run: Path, n: Any, src: Path) -> list[str]:
    text, p = src.read_text(encoding="utf-8"), diagram.for_slide(run, n)
    probs = slide_form.check_drawn(text, {"--point"} if look.point_color(run) else None)
    if p:
        try:
            s = next((x for x in _load_json(run / "storyline.json").get("slides") or [] if str(x.get("n")) == str(n)), {})
        except (OSError, ValueError, AttributeError):
            s = {}
        probs += diagram.html_problems(text, p, str(s.get("message") or ""))
    return probs


def _drawn_accent(run: Path) -> str:
    try:
        key = look.key_color(run)
        if not key:
            key = (((design_contract.load(run) or {}).get("chrome_contract") or {}).get("colors") or {}).get("accent")
        a, p = look.family(str(key or "")).get("--accent", ""), look.point_color(run)
        return f"{a}|{p}" if a and p else a
    except Exception:
        return ""


def _open_drawn(page: Any, src: Path, accent: str) -> None:
    page.goto(src.resolve().as_uri())
    accent, _, point = accent.partition("|")

    css = "html,body{margin:0;padding:0}"
    if accent:
        css += ":root{--accent:" + accent + ";" + look.family_decls(accent) + (";--point:" + point if point else "") + "}"
    page.evaluate("css => { const s = document.createElement('style'); s.textContent = css; document.head.prepend(s); }", css)
    page.wait_for_load_state("networkidle")


_ART_MEMO_JS = """() => [...document.querySelectorAll('section.slide *')].filter(e => {
  const s = getComputedStyle(e); return ['Top','Right','Bottom','Left'].some(k => s['border'+k+'Style'] === 'dashed' && parseFloat(s['border'+k+'Width']) > 0); })
  .map(e => (e.innerText || '').replace(/\\s+/g, ' ').trim()).filter(t => t && t.length <= 30)"""


def art_memo_problems(texts: "list[str]", slide: dict) -> list[str]:
    have = km_draw._norm(json.dumps({k: v for k, v in (slide or {}).items() if k not in ("notes", "art_note", "claims")}, ensure_ascii=False))
    bad = [t for t in dict.fromkeys(texts) if not t.startswith("삽화") and km_draw._norm(t) and km_draw._norm(t) not in have]
    return [f"점선 칸의 삽화 메모에 「삽화:」가 없다({', '.join(bad[:6])}) — 그대로 두면 이미지에 글자로 찍힌다. `삽화: {bad[0]}`처럼 적는다"] if bad else []


def _relation_problems(run: Path, n: Any, page: Any) -> list[str]:
    import relation
    kinds = [x["kind"] for x in diagram.for_slide(run, n) if x["kind"] in relation.KINDS]
    return relation.shape_problems(kinds, page.evaluate(relation.MEASURE_JS)) if kinds else []


def _drawn_color_changed(run: Path, n: Any) -> bool:
    try:
        was = (_load_json(run / DRAWN_COLORS) or {}).get(str(n))
    except (OSError, ValueError):
        return False
    return bool(was) and was != _drawn_accent(run)


def shoot_drawn(run: Path, entries: "list[dict] | None" = None) -> dict:
    run = Path(run)
    entries_given = entries
    if entries is None:
        man = _load_json(run / MANIFEST_NAME) or {}
        entries = [s for s in man.get("slides") or [] if s.get("render") == "html_form"
                   and s.get("form_choice") == "drawn"]
    rep = {"shot": [], "missing": [], "bad": {}, "notes": []}
    todo = []
    for e in entries:
        src = run / (e.get("drawn_file") or f"{slide_form.DRAWN_DIR}/{slide_form.drawn_name(e['n'])}")
        out = run / SLIDES_DIR / e["out_name"]
        if not src.is_file():
            rep["missing"].append(str(e["n"]))
            continue
        probs = _drawn_problems(run, e["n"], src)
        if probs:
            rep["bad"][str(e["n"])] = probs
            rep["notes"].append(f"「맞춤 슬라이드」 {e['n']}장: " + " · ".join(probs))
            continue
        if out.is_file() and out.stat().st_mtime >= src.stat().st_mtime and not _drawn_color_changed(run, e["n"]):
            continue
        todo.append((e, src, out))
    if entries_given is None:
        ul = shoot_underlays(run, only_via="drawn")
        rep["shot"] += [f"{x}(「배치 가안」)" for x in ul["shot"]]
        rep["missing"] += [x for x in ul["missing"] if x not in rep["missing"]]
        rep["bad"].update(ul["bad"])
        rep["notes"] += [x for x in ul["notes"] if "아직 없다" not in x]
        rep["notes"] += drawing_note.apply(run)
    if rep["missing"]:
        rep["notes"].append(f"「맞춤 슬라이드」 {', '.join(rep['missing'])}장: drawn/NN.html이 아직 없다 - 에이전트 차례"
                            f"({slide_form.DRAWN_PROMPTS}/의 프롬프트로 짠다)")
    if not todo:
        return rep
    rz = _rasterize()
    if not rz.available():
        rep["notes"].append(f"「맞춤 슬라이드」 찍기: {rz.unavailable_reason() or 'playwright 미설치'}")
        return rep
    accent = _drawn_accent(run)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for e, src, out in todo:
            w, h = int(e["expected_px"]["w"]), int(e["expected_px"]["h"])
            page = browser.new_page(viewport={"width": w, "height": h})
            _open_drawn(page, src, accent)
            lost = _relation_problems(run, e["n"], page)
            if lost:
                rep["bad"][str(e["n"])] = lost
                rep["notes"].append(f"「맞춤 슬라이드」 {e['n']}장: " + " · ".join(lost))
                page.close()
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(out), clip={"x": 0, "y": 0, "width": w, "height": h})
            page.close()
            rep["shot"].append(str(e["n"]))
        browser.close()
    try:
        old = _load_json(run / DRAWN_COLORS) if (run / DRAWN_COLORS).is_file() else {}
    except (OSError, ValueError):
        old = {}
    (run / DRAWN_COLORS).parent.mkdir(parents=True, exist_ok=True)
    (run / DRAWN_COLORS).write_text(json.dumps({**old, **{str(e["n"]): accent for e, _s, _o in todo}}, indent=1), encoding="utf-8")
    return rep


def _wf_of(run: Path, n: Any) -> dict:
    try:
        return next((s for s in _load_json(run / "wireframe.json").get("slides") or [] if str(s.get("slide_id")) == str(n)), {})
    except (OSError, ValueError, AttributeError):
        return {}


def shoot_underlays(run: Path, only_via: "str | None" = None) -> dict:
    run = Path(run)
    man = _load_json(run / MANIFEST_NAME) or {}
    rep: dict = {"shot": [], "missing": [], "bad": {}, "notes": []}
    ents = [e for e in man.get("slides") or [] if isinstance(e.get("underlay"), dict)
            and (only_via is None or e["underlay"].get("via") == only_via)]
    seen: set = set()
    todo_d, todo_h = [], []
    for e in ents:
        n = str(e["n"])
        if n in seen:
            continue
        seen.add(n)
        ul = e["underlay"]
        out = run / ul["png"]
        if ul.get("via") == "drawn":
            src = run / (ul.get("src") or f"{slide_form.DRAWN_DIR}/{slide_form.drawn_name(n)}")
            if not src.is_file():
                rep["missing"].append(n)
                continue
            probs = _drawn_problems(run, n, src) + ((drawing_note.load(run, n, _wf_of(run, n), "drawn") or {}).get("problems") or [])
            if probs:
                rep["bad"][n] = probs
                rep["notes"].append(f"「배치 가안」(「맞춤 슬라이드」) {n}장: " + " · ".join(probs))
                continue
            if not out.is_file() or out.stat().st_mtime < drawing_note.newest(src, run, n):
                todo_d.append((e, src, out))
        else:
            deck = run / "deck.html"
            if not deck.is_file():
                rep["notes"].append(f"장 {n}: 검토 덱(deck.html)이 없어 「배치 가안」(「템플릿 슬라이드」)을 찍지 못했다")
                continue
            if not out.is_file() or out.stat().st_mtime < deck.stat().st_mtime:
                todo_h.append((e, out))
    if rep["missing"]:
        rep["notes"].append(f"「배치 가안」(「맞춤 슬라이드」) {', '.join(rep['missing'])}장: drawn/NN.html이 아직 없다 - 에이전트 차례"
                            f"({slide_form.DRAWN_PROMPTS}/의 프롬프트로 짠다)")
    if not todo_d and not todo_h:
        return rep
    rz = _rasterize()
    if not rz.available():
        rep["notes"].append(f"「배치 가안」 찍기: {rz.unavailable_reason() or 'playwright 미설치'}")
        return rep
    if todo_d:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser, _km_style = p.chromium.launch(), None
            for e, src, out in todo_d:
                w, h = int(e["expected_px"]["w"]), int(e["expected_px"]["h"])
                page = browser.new_page(viewport={"width": w, "height": h})
                _open_drawn(page, src, _drawn_accent(run))
                memo = art_memo_problems(page.evaluate(_ART_MEMO_JS), _storyline_by_n(run).get(str(e["n"])) or {})
                memo += _relation_problems(run, e["n"], page)
                if memo:
                    rep["bad"][str(e["n"])] = memo
                    rep["notes"].append(f"「배치 가안」(「맞춤 슬라이드」) {e['n']}장: " + " · ".join(memo))
                    page.close()
                    continue
                if out.name.endswith(slide_form.SKETCH):
                    if _km_style is None:
                        _km_style = key_message.painted(run, browser, review_deck_css(run), w, h)
                    _sl = _storyline_by_n(run).get(str(e["n"])) or {}
                    msg = "" if page_structure.said(run, _sl) else str(_sl.get("message") or "")
                    if page.evaluate(box_look.SKETCH_JS, {"texts": [msg], "style": _km_style}) == 0 and _km_style and msg:
                        rep["notes"].append(f"「배치 가안」 {e['n']}장: 핵심 문장을 가안에서 찾지 못해 띠를 칠하지 않았다 — 문장을 한 칸에 글자 그대로 둔다")
                out.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(out), clip={"x": 0, "y": 0, "width": w, "height": h})
                page.close()
                rep["shot"].append(str(e["n"]))
            browser.close()
    if todo_h:
        import tempfile
        order = [str(s.get("n")) for s in (_load_json(run / "storyline.json") or {}).get("slides") or []]
        by_size: dict = {}
        for e, out in todo_h:
            px = e["expected_px"]
            by_size.setdefault((int(px["w"]), int(px["h"]), e.get("image_scope") == "body"), []).append((e, out))
        for (w, h, body_only), group in by_size.items():
            sketch = all(o.name.endswith(slide_form.SKETCH) for _e, o in group)
            with tempfile.TemporaryDirectory() as tmp:
                try:
                    shots = _shoot_review_deck(run / "deck.html", Path(tmp), w, h, body_only=body_only,
                                               extra_css=review_deck_css(run),
                                               **({"js": box_look.SKETCH_JS, "js_arg": {
                                                   "texts": [str(s.get("message") or "") for s in _storyline_by_n(run).values()],
                                                   "style": key_message.painted(run, None, review_deck_css(run), w, h)}} if sketch else {}))
                except Exception as exc:
                    rep["notes"].append(f"「배치 가안」(「템플릿 슬라이드」) 찍기 실패({w}x{h}): {exc}")
                    continue
                for e, out in group:
                    pos = order.index(str(e["n"])) + 1 if str(e["n"]) in order else 0
                    if not 1 <= pos <= len(shots):
                        rep["notes"].append(f"장 {e['n']}: 검토 덱에 그 장이 없다 - 「배치 가안」을 찍지 못했다")
                        continue
                    out.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(shots[pos - 1], out)
                    rep["shot"].append(str(e["n"]))
    return rep


def drawn_stale(run: Path) -> "list[str]":
    run = Path(run)
    man = _load_json(run / MANIFEST_NAME) if (run / MANIFEST_NAME).is_file() else {}
    out = []
    for e in (man or {}).get("slides") or []:
        if e.get("render") != "html_form" or e.get("form_choice") != "drawn":
            continue
        src = run / (e.get("drawn_file") or f"{slide_form.DRAWN_DIR}/{slide_form.drawn_name(e['n'])}")
        png = run / SLIDES_DIR / e["out_name"]
        if src.is_file() and (not png.is_file() or png.stat().st_mtime < src.stat().st_mtime
                              or _drawn_color_changed(run, e["n"])):
            out.append(str(e["n"]))
    return out


def _rasterize_real():
    try:
        from render import rasterize as rz
        return rz
    except ImportError:
        return None


_BODY_ONLY_CSS = """
.navhint,.slide__bar,.slide__meta,.slide__eyebrow,.slide__title,.slide__msg,.pagenum{display:none!important}
.slide{padding:2vh 1vw!important;justify-content:center!important}
.slide *{flex-grow:0!important}
.slide .compose,.slide [class*="__row"],.slide [class*="grid"]{align-items:start!important;align-content:start!important}
.slide .compose{grid-template-rows:none!important;height:auto!important}
.slide [class*="__col"],.slide .card,.slide .col,.slide .cslot{height:auto!important;min-height:0!important}
.slide td,.slide th{word-break:keep-all;overflow-wrap:anywhere}
"""


_BODY_FIT_JS = """() => {
  for (const s of document.querySelectorAll('section.slide')) {
    const kids = [...s.children].filter(c => getComputedStyle(c).display !== 'none');
    if (!kids.length) continue;
    const w = document.createElement('div'); w.className = '__fit';
    w.style.cssText = 'width:100%;flex:0 0 auto';
    // 1.71: 묶으면 CSS order가 듣지 않는다 — 「카드 아래 결론」(order 99)은 실제로 맨 뒤에 넣는다
    const late = c => +getComputedStyle(c).order >= 1;
    s.insertBefore(w, kids[0]); [...kids.filter(c => !late(c)), ...kids.filter(late)].forEach(c => w.appendChild(c));
    s.style.justifyContent = 'center'; s.style.alignItems = 'center';
    const sr = s.getBoundingClientRect(), r = w.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    // 폭은 이미 꽉 차 있으니 높이로 배율을 정한다(zoom 안의 % 폭은 화면 폭 그대로 — 글만 k배로 커지고 다시 짜인다)
    let k = Math.min(1.8, (sr.height * 0.80) / r.height);
    if (k <= 1.05) continue;
    w.style.zoom = k;
    for (let i = 0; i < 8 && w.getBoundingClientRect().height > sr.height * 0.92; i++) {   // 다시 짜서 넘치면 줄인다
      k = k * 0.92; w.style.zoom = k;
    }
    w.style.margin = 'auto 0';
  }
}"""


THEME_CSS = "theme/theme.css"
_THEME_CSS_MAX = 40_000
_THEME_CSS_BAD = re.compile(r"@import|javascript:|expression\s*\(|</?\s*(script|style)|url\(\s*['\"]?\s*https?:", re.I)

THEME_VOCAB = """### 맞춤 테마 — 엔진 테마로 안 나오는 레퍼런스 룩은 세션이 그 run만을 위해 짠다
「맞춤 슬라이드」가 「엔진 틀 대신 에이전트가 짠 장」이듯, 맞춤 테마는 「엔진 테마(띠 색·바탕 색·원호) 대신 세션이 짠 테마」다.
레퍼런스의 띠 장식(큰 숫자 상자)·띠와 본문 판의 부드러운 연결·바탕 장식·표지 배치·상자 모양처럼 엔진 값으로 안 나오는 것이
있으면 맞춤 테마를 짠다. 도구는 **같은 급의 둘** — 섞어도 된다:
- **CSS**(`theme/theme.css`): 상자·둥근 판·그라데이션·빛 번짐처럼 모양이 단순한 장식. 고치기 쉽고 색 가족 변수를
  쓰면 키 컬러를 따라간다. ← 아래 예시처럼.
- **배경 그림**(배경 계획 `images` + `place`): 일러스트·사진 질감처럼 CSS로 흉내 내기 어려운 장식. 아래 배경 계획 절의
  「배경 그림 방식」.
저장하고 go 하면 07 견본에 실제 장으로 보인다(표지·그림 장 자리·HTML 조판 장 한 장). 사람이 채팅으로 고쳐 달라면 고치고 다시 go.

색 가족과 상자 (키 컬러를 바꾸면 상자 전체가 같은 가족으로 따라가게)
- 강조색에서 나온 색은 **색 코드(#…) 대신 변수만** 쓴다: `var(--accent)` 강조 · `var(--accent-strong)` 진한 톤(칸 머리 바탕·제목 글자)
  · `var(--accent-soft)` 옅은 톤(카드 바탕) · `var(--accent-line)` 선 톤(테두리·구분선) · `var(--on-accent)` 진한 바탕 위 글자.
  무채색(흰·회·검)과 레퍼런스 고유의 장식색(예: 남색 띠처럼 키 컬러와 무관한 색)만 색 코드로 쓴다.
- **상자 레퍼런스(07에서 고른 것)가 상자의 모양과 색 자리를 정한다** — 테두리 유무·굵기, 그림자, 모서리, 칸 머리 모양과 질감,
  그리고 **어느 부분에 색이 들어가는지**(예: 칸 머리만 진한 톤, 테두리는 회색). 그 자리에 맞는 가족 변수를 쓴다.
  상자 레퍼런스가 없으면 엔진 기본(테두리 없이 칸 머리 글자만 진한 톤)을 둔다 — 테두리를 일부러 더하지 않는다.

CSS 규칙
- **칸의 자리·크기·순서는 바꾸지 않는다** — 본문 칸(`.body` 안)·HTML 조판 장의 칸을 옮기거나 없애지 않는다(움직이는 덱과 글 넘침
  검사가 그 칸 구조에 기대고 있다). 그 밖은 자유: 바탕(`.inner` background), 장식 덧붙임(`::before`/`::after` — 본문 판·숫자 상자
  ·빛 번짐), 제목 글 위치(띠 안 `left`), 색·테두리·모서리·그림자·굵기. 장식을 깔면 `.inner > .ck-h, .inner > .body, .inner > .ck-f`에
  `position:relative; z-index:1`을 줘서 글이 장식 위로 오게 한다.
- 엔진이 장마다 붙이는 값: `--hh`(제목 줄·띠 높이) · `--fh`(꼬리 높이) · `--para`(단락 번호 문자열 — `content: var(--para)`)
  · `--n`(장 번호 문자열). **단락이 하나뿐인 덱이면 `--para`는 모든 장이 「1」**이다 — 그때 숫자 상자는 `--n`을 쓰거나 숨기고,
  어느 쪽인지 사람에게 말한다.
- 배경 계획 띠(`.slide.planned`)의 띠는 배경 그림으로 깔린다 — `.inner`에 바탕을 칠하면 띠를 덮으니, 띠도 바탕 층에 같이 그린다
  (`linear-gradient(...) top left / 100% var(--hh) no-repeat`).
- 외부 주소·@import·스크립트 금지. 40KB 이내. 그림 장은 CSS를 못 읽는다(색 값으로만 닮는다).

쓸 수 있는 자리(선택자)
- 조립 덱: `.slide .inner`(장 바탕) · `.slide.cover .inner`·`.cv-inner`·`.cv-label`·`.cv-title`·`.cv-rule`·`.cv-info`(정보 줄)·`.cv-meta`(표지)
  · `.toc-item`·`.toc-item .num`·`.toc-item .tt`(목차) · `.slide.divider .inner`·`.dv-title`·`.dv-ghost`(간지)
  · `.ck-h`·`.ck-h .title`(기본 제목 줄) · `.ck-h.on-band`·`.bd-label`(띠 윗줄 = 단락 이름)·`.bd-title`·`.bd-sub`(띠 제목) · `.body`(본문 자리)
  · `.ck-f`(꼬리)
- HTML 조판 장(본문만 찍힌다): `.compose` · `.cslot`·`.cslot__tab` · `.cp-pillar__col`·`.cp-pillar__n`·`.cp-pillar__label`
  · `.cp-flow__stage`·`.cp-flow__label`·`.cp-flow__arrow` · `.cp-contrast__reject`·`.cp-contrast__adopt` · `.cp-conn__node` · `.cp-cmp`
  · `table`·`thead th`·`td` · `.cp-text`

예시(정부 업무보고풍 — 띠 숫자 상자·둥근 본문 판·빛 번짐·가운데 표지. 값은 레퍼런스에서 다시 정한다):
```css
.slide:not(.cover):not(.divider) .inner{ background:
  linear-gradient(90deg,#0A1670,#081269 60%,#0E1F86) top left / 100% var(--hh) no-repeat,
  radial-gradient(ellipse 55% 60% at 92% 100%, rgba(98,160,240,.38), rgba(98,160,240,0) 70%),
  linear-gradient(180deg,#EAF3FD,#DCEBFB) !important; }
.slide:not(.cover):not(.divider) .inner::before{ content:""; position:absolute; z-index:0; left:40px; right:40px;
  top:calc(var(--hh) - 6px); bottom:calc(var(--fh) + 14px); background:#fff; border-radius:30px;
  box-shadow:0 10px 30px rgba(8,18,105,.10); }
.slide .inner > .ck-h, .slide .inner > .body, .slide .inner > .ck-f{ position:relative; z-index:1; }
.ck-h.on-band .bd-label{ display:none; }
.ck-h.on-band .bd-title, .ck-h.on-band .bd-sub{ left:176px; }
.ck-h.on-band::before{ content:var(--para); position:absolute; left:48px; top:22px; width:100px; height:100px;
  display:flex; align-items:center; justify-content:center; background:linear-gradient(160deg,#2A55C9,#14309A);
  color:#fff; border-radius:10px; font-size:64px; font-weight:800; }
.slide.cover .cv-inner{ left:0; right:0; bottom:auto; top:38%; text-align:center; }
```
"""


def check_theme_css(text: str) -> list[str]:
    probs = []
    if len(text.encode("utf-8")) > _THEME_CSS_MAX:
        probs.append(f"맞춤 테마 CSS가 {_THEME_CSS_MAX // 1000}KB를 넘는다")
    if _THEME_CSS_BAD.search(text):
        probs.append("맞춤 테마 CSS에 외부 주소·@import·스크립트가 있다")
    return probs


def theme_css(run: "Path | None") -> str:
    if run is None:
        return ""
    p = Path(run) / THEME_CSS
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return ""
    if check_theme_css(text):
        return ""
    return "\n/* 맞춤 테마(theme/theme.css) */\n" + recolor.css_text(text, recolor.for_css(Path(run), text)) + "\n"


def _drawn_layout_refs(run: Path, n: Any) -> list[dict]:
    out: list[dict] = []
    try:
        import ref_board
        c = ref_board.chosen_candidates(Path(run)).get(str(n))
        if c and c.get("ref") and c.get("approach") in ("reference", "bespoke"):
            inv = {r["id"]: r["path"] for r in ref_board.inventory(Path(run))}
            p = inv.get(str(c["ref"]))
            if p:
                out.append({"path": str(Path(p).relative_to(Path(run))) if str(p).startswith(str(run)) else p,
                            "why": f"레퍼런스 장 표에서 고른 배치 — {c.get('why') or ''}".strip()})
    except Exception:
        pass
    try:
        for it in body_refs.load(Path(run))["items"]:
            if "layout" in (it.get("roles") or []) and isinstance(it.get("slides"), list) and str(n) in it["slides"]:
                out.append({"path": f"{body_refs.BODY_DIR}/{it['file']}", "why": it.get("note") or "이 장에 붙인 「배치」 레퍼런스"})
    except Exception:
        pass
    return out


def _contract_accent_css(run: Path) -> str:
    try:
        c = design_contract.load(run) or {}
        colors = (c.get("chrome_contract") or {}).get("colors") or {}
        acc = str(colors.get("accent") or "").lstrip("#")
    except Exception:
        acc = ""
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", acc):
        return ""
    a = "#" + acc


    return (f":root{{--accent:{a};--c-section-default:{a};{look.family_decls(a)}{look.point_decl(run)}}}"
            f".cp-pillar__n,.cp-agenda__n,.card h4,.twocol b,.cp-flow__n{{color:var(--accent-strong)!important}}"
            f"table thead th{{background:var(--accent-strong)!important;color:var(--on-accent)!important}}")


def review_deck_css(run: Path) -> str:
    return _contract_accent_css(run) + page_structure.body_msg_css(run) + typoset.css(run) + theme_css(run) + page_structure.said_css(run)


def _shoot_review_deck(deck: Path, out: Path, w: int, h: int, body_only: bool = False,
                       extra_css: str = "", js: str = "", js_arg: Any = None) -> list[Path]:
    from playwright.sync_api import sync_playwright
    paths: list[Path] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": w, "height": h})
        page.goto(Path(deck).resolve().as_uri())
        page.wait_for_load_state("networkidle")
        page.add_style_tag(content=(_BODY_ONLY_CSS if body_only else ".navhint{display:none!important}") + extra_css)
        if body_only:
            page.evaluate(_BODY_FIT_JS)
        if js:
            page.evaluate(js, js_arg)
        loc = page.locator("section.slide")
        for i in range(loc.count()):
            png = out / f"slide-{i + 1:02d}.png"
            loc.nth(i).screenshot(path=str(png))
            paths.append(png)
        browser.close()
    return paths


def _rasterize():
    try:
        from render import rasterize as rz
    except ImportError:
        import sys as _s
        _s.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
        from render import rasterize as rz
    return rz


def _preview_dummy_slide(cls: str) -> dict:
    return {"n": "P", "title": "덱 프리뷰 - 본문 예시 제목", "message": "부제 예시 텍스트",
            "section": "SAMPLE", "deck_class": cls, "fields": {}, "flags": []}


def _preview_placeholder_html(cls: str) -> str:
    return (f'<div class="content placeholder" style="display:flex;align-items:center;'
            f'justify-content:center;width:100%;height:100%;'
            f'border:3px dashed rgba(120,120,120,.5);background:rgba(120,120,120,.06);'
            f'font-size:26px;font-weight:700;color:rgba(90,90,90,.55)">'
            f'[본문 이미지 자리 - {_esc(cls)}]</div>')


def _preview_section(cls: str, chrome_skin: dict, dims: dict, run: Path,
                     frame_image: str | None, warnings: list[str]) -> "tuple[str, dict] | None":
    dummy = _preview_dummy_slide(cls)
    layout = resolve_slide_layout(chrome_skin, dims, dummy)
    if layout["image"] == "none":
        return None
    exp = dims["export"]
    W, H = exp["w"], exp["h"]
    fw = layout["frame_w"]
    style = f"width:{W}px;height:{H}px;padding:{fw}px"
    hh, fh = layout["chrome"]["header_h"], layout["chrome"]["footer_h"]
    decor_html = _decor_layer_html(chrome_skin, cls, run, warnings)
    placeholder = _preview_placeholder_html(cls)
    if layout["image"] == "full":
        overlay = ""
        cls_spec = (chrome_skin.get("slide_classes") or {}).get(cls) or {}
        if cls_spec.get("footer") == "overlay":
            overlay = ('<div class="overlay-f"><span>DECK PREVIEW</span>'
                       '<span class="page">-- / --</span></div>')
        section = (f'<section class="slide full" style="{style}"><div class="inner">'
                  f'{decor_html}<div class="body">{placeholder}</div>{overlay}</div></section>')
    else:
        header = _chrome_header(dummy, hh, None, "", [])
        footer = _chrome_footer(fh, None, "DECK PREVIEW", "", "-- / --")
        bm = layout["body_margin"]
        body_style = f'padding:{bm["top"]}px {bm["x"]}px {bm["bottom"]}px'
        sec_style, inner_open = style, '<div class="inner">'
        if frame_image:
            sec_style += (f";background-image:url({frame_image});"
                          "background-size:cover;background-position:center")
            inner_open = '<div class="inner" style="background:transparent">'
        section = (f'<section class="slide" style="{sec_style}">{inner_open}{decor_html}'
                  f'{header}<div class="body" style="{body_style}">{placeholder}</div>'
                  f'{footer}</div></section>')
    return section, layout


def render_deck_preview(run: Path) -> dict:
    run = Path(run)
    contract = design_contract.load(run)
    if contract is None:
        raise ImagedeckError(
            "design_contract.json 없음 - 계약이 동결되지 않았다. "
            "먼저 go로 디자인 계약을 동결하라."
        )
    chrome_skin = contract.get("chrome_contract") or {}
    dims = canvas_dims(chrome_skin)
    classes = chrome_skin.get("slide_classes") or {}
    if not classes:
        raise ImagedeckError(
            "chrome_contract.slide_classes 없음 - 장 클래스 선언이 없는 계약이라 덱 프리뷰를 "
            "만들 클래스가 없다(slide_classes를 선언한 스킨 전용, 하이브리드 「슬라이드 프레임」)."
        )
    rz = _rasterize()
    if not rz.available():


        try:
            reason = rz.unavailable_reason()
        except AttributeError:
            reason = ""
        raise ImagedeckError(
            (reason or "playwright 미설치 - 덱 프리뷰 렌더에는 HTML->PNG 수단이 필요하다.")
            + " | 덱 프리뷰(--preview)는 이 수단이 없으면 건너뛰지 않고 멈춘다(우아 강등 아님 - "
              "레퍼런스가 조용히 시드로 내려가면 결과가 왜 달라졌는지 안 보인다). "
              "설치: pip install playwright && python -m playwright install chromium "
              "(2026-07-24 정식 채택 결정, CONTEXT/DECK_FIRST_DESIGN.md §4-1)."
        )

    out_dir = run / "imagedeck_refs" / DECK_PREVIEW_DIRNAME
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in _scan_ref_images(out_dir):
        Path(old).unlink()

    frame_spec = (chrome_skin.get("chrome") or {}).get("frame") or {}
    frame_image = _logo_src(frame_spec.get("image"), run)
    typo = chrome_skin.get("typography") or {}
    family = typo.get("family") or "Pretendard"
    colors = chrome_skin.get("colors") or {}
    root_vars = ";".join(f"{cssvar}:{_hexcolor(colors.get(key), d)}" for key, cssvar, d in _VAR_MAP)
    root_vars += ";" + look.family_decls(_hexcolor(colors.get("accent"), "E8590C")) + look.point_decl(run) + look.whole_decls(run)
    frame_color = _hexcolor((colors.get(frame_spec.get("color") or "")) or frame_spec.get("color"),
                            "E8590C")

    warnings: list[str] = []
    rendered: list[dict] = []
    skipped: list[str] = []
    exp = dims["export"]
    for cls in classes:
        result = _preview_section(cls, chrome_skin, dims, run, frame_image, warnings)
        if result is None:
            skipped.append(cls)
            continue
        section_html, layout = result
        html = _HYBRID_SHELL.format(project=_esc("Deck Preview"), root_vars=root_vars,
                                    family=family, frame_color=frame_color, slides=section_html,
                                    stage_open="", stage_close="", stage_css="")
        out_png = out_dir / f"{cls}.png"
        rz.html_to_png(html, out_png, width_px=exp["w"], height_px=exp["h"])
        rendered.append({"class": cls, "image_scope": layout["image"], "out": str(out_png)})

    warnings = list(dict.fromkeys(warnings))
    return {"out_dir": str(out_dir), "rendered": rendered, "skipped_classes": skipped,
            "warnings": warnings}


THEME_PREVIEW_DIRNAME = "theme_preview"
_THEME_CLASS_LABEL = {"cover": "표지", "toc": "목차", "divider": "간지(장 구분)",
                      "content": "본문 장", "full_image": "전체 이미지 장",
                      "evidence": "실물 장", "html": "조판 장", "ending": "마무리 장"}
_THEME_COLOR_LABEL = {"ink": "대표색", "ink_deep": "제목색", "accent": "강조색", "bg": "바탕색",
                      "gray_text": "보조 글자색", "line": "구분선색"}


def theme_swatches(contract: dict) -> list[dict]:
    out: list[dict] = []
    chrome = (contract.get("chrome_contract") or {}).get("colors") or {}
    image = (contract.get("image_contract") or {}).get("colors") or {}
    merged = {**image, **chrome}
    for key in [k for k in _THEME_COLOR_LABEL if k in merged] + \
            [k for k in merged if k not in _THEME_COLOR_LABEL and k not in
             ("paper", "black", "white", "line_strong")]:
        hx = str(merged[key] or "").lstrip("#")
        if re.fullmatch(r"[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3}", hx):
            out.append({"key": key, "label": _THEME_COLOR_LABEL.get(key, key), "hex": "#" + hx})
    return out


def _compose_mod():
    render = Path(__file__).resolve().parents[2] / "app" / "render"
    if str(render) not in _sys.path:
        _sys.path.insert(0, str(render))
    import compose
    return compose


_BOX_SAMPLE_CSS = """
.box-sample { width:100%; display:flex; flex-direction:column; gap:10px; font-size:24px; }
.box-sample .bs-cap { font-size:18px; opacity:.7; }
.box-sample .compose { margin-top:0; }
"""


def _theme_box_sample() -> str:
    try:
        cm = _compose_mod()
        left = cm.p_text_block({"body": ["칸 글 견본 — 표·목록·수치가 이런 상자에 담깁니다", "맞춤 테마의 상자 모양이 그대로 보입니다"]})
        right = cm.p_pillar_card({"pillars": [{"label": "기둥 하나", "line": "한 줄 요지"},
                                              {"label": "기둥 둘", "line": "한 줄 요지"},
                                              {"label": "기둥 셋", "line": "한 줄 요지"}]})
    except Exception:
        return ""
    return ('<div class="box-sample"><div class="bs-cap">상자 견본 — 「템플릿·맞춤 슬라이드」의 칸에 이 디자인이 쓰입니다</div>'
            '<div class="compose compose--split_v cols-2 rend-boxed">'
            f'<div class="cslot cslot--auto has-tab"><div class="cslot__tab">칸 제목</div>{left}</div>'
            f'<div class="cslot cslot--auto has-tab"><div class="cslot__tab">세 기둥</div>{right}</div>'
            "</div></div>")


def _theme_body_placeholder(swatches: list[dict], key_msg: str = "", box: bool = True, below: bool = False) -> str:
    chips = "".join(
        f'<div style="text-align:center"><div style="width:96px;height:72px;border-radius:10px;'
        f'border:1px solid rgba(0,0,0,.15);background:{s["hex"]}"></div>'
        f'<div style="margin-top:8px;font-size:18px;font-weight:700">{_esc(s["label"])}</div>'
        f'<div style="font-size:15px;opacity:.7">{_esc(s["hex"])}</div></div>' for s in swatches[:7])

    msg = ('<div style="align-self:stretch"><div style="font-size:16px;font-weight:700;opacity:.75;margin-bottom:6px">'
           '↓ 핵심 문장 줄(본문에 실제로 들어가는 모양)</div>'
           f'<div class="slide__msg">{_esc(key_msg)}</div></div>' if key_msg else "")
    return ('<div class="content" style="display:flex;flex-direction:column;align-items:center;'
            'justify-content:center;gap:22px;padding:22px 36px;border:3px dashed rgba(120,120,120,.5);color:#555;'
            'box-sizing:border-box;width:100%;height:100%;flex:1">'
            + ("" if below else msg)
            + '<div style="font-size:22px;font-weight:700">그림 장은 이 자리에 본문 그림이 들어갑니다 · 그림이 쓸 색</div>'
            f'<div style="display:flex;gap:24px">{chips}</div>{_theme_box_sample() if box else ""}{msg if below else ""}</div>')


def _theme_targets(slides: list, skin: dict) -> list[tuple[int, dict, str]]:
    picked: dict[int, tuple[int, dict, str]] = {}
    seen: set[str] = set()
    longest: "tuple[int, dict, str] | None" = None
    for idx, s in enumerate(slides, start=1):
        cls = slide_class(s, skin)
        key = (s.get("_background") or {}).get("id") or cls
        if key not in seen:
            seen.add(key)
            picked[idx] = (idx, s, cls)
        if cls == "content" and (longest is None or
                                 len(str(s.get("title") or "")) > len(str(longest[1].get("title") or ""))):
            longest = (idx, s, cls)
    if longest:
        picked.setdefault(longest[0], longest)
    return [picked[i] for i in sorted(picked)]


def _theme_signature(run: Path, image_route: bool) -> dict:
    sig: dict[str, Any] = {"image_route": image_route}
    try:
        sig["engine"] = (_REPO_ROOT / "VERSION").read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        pass
    names = ["design_contract.json", "storyline.json", "deck_overrides.json", "design_brief.json",
             "look.json", THEME_CSS, "slide_form.json", chrome_tpl.FILE,
             typoset.STATE_FILE, typoset.PICK_FILE, page_structure.FILE, page_structure.PICK_FILE, "master_design.json",
             key_message.PICK_FILE]
    for name in names + ([] if image_route else ["deck.html"]):
        p = run / name
        if p.is_file():
            st = p.stat()
            sig[name] = [st.st_mtime_ns, st.st_size]
    return sig


def _theme_html_shots(run: Path, skin: dict, dims: dict, slides: list, picks: list) -> dict[str, str]:
    deck = Path(run) / "deck.html"
    if not picks or not deck.is_file():
        return {}
    rz = _rasterize()
    if not rz.available() or rz is not _rasterize_real():
        return {}
    out: dict[str, str] = {}
    shot_dir = Path(run) / THEME_PREVIEW_DIRNAME / "_html"
    shot_dir.mkdir(parents=True, exist_ok=True)
    import tempfile
    for pos, s in picks:
        lay = resolve_slide_layout(skin, dims, s)
        px = lay.get("expected_px") or {"w": dims["export"]["w"], "h": dims["export"]["h"]}
        try:
            with tempfile.TemporaryDirectory() as tmp:
                shots = _shoot_review_deck(deck, Path(tmp), int(px["w"]), int(px["h"]),
                                           body_only=lay["image"] == "body",
                                           extra_css=review_deck_css(run))
                if 1 <= pos <= len(shots):
                    dst = shot_dir / f"{int(pos):02d}.png"
                    shutil.copyfile(shots[pos - 1], dst)
                    out[str(s.get("n"))] = dst.resolve().as_uri()
        except Exception:
            continue
    return out


_TITLES_JS = """s => { const o = s.getBoundingClientRect(), k = o.width / (s.offsetWidth || o.width);
  return [...s.querySelectorAll('.st-text,.cv-title,.end-title,.dv-title,.bd-title,.ck-h .title')].map(e => { const r = e.getBoundingClientRect();
    return {t: e.textContent.trim(), c: getComputedStyle(e).color, b: [r.left - o.left, r.top - o.top, r.right - o.left, r.bottom - o.top]}; })
    .filter(x => x.t && x.b[2] > x.b[0] && x.b[3] > x.b[1]); }"""
FAINT = 2.5


def _faint(png: Path, titles: list[dict]) -> "list[tuple[str, float]]":
    from PIL import Image
    out = []
    lum = lambda c: sum(w * (v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4) for w, v in zip((.2126, .7152, .0722), (x / 255 for x in c)))
    with Image.open(png) as im:
        im = im.convert("RGB")
        for t in titles:
            m = re.match(r"rgba?\((\d+), (\d+), (\d+)(?:, ([\d.]+))?\)", str(t.get("c") or ""))
            x0, y0, x1, y1 = (round(v) for v in t["b"])
            box = (max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1))
            if not m or float(m.group(4) or 1) < .5 or box[2] - box[0] < 8 or box[3] - box[1] < 8:
                continue
            small, me = im.crop(box), lum(tuple(int(m.group(i)) for i in (1, 2, 3)))
            small.thumbnail((400, 60))
            seen = sorted((max(v, me) + .05) / (min(v, me) + .05) for v in (lum(c) for n, c in small.getcolors(1 << 20) for _ in range(n)))
            r = seen[int(len(seen) * .7)]
            if r < FAINT:
                out.append((t["t"], r))
    return out


def render_theme_preview(run: Path, *, image_route: bool) -> dict:
    run = Path(run)
    if typoset.load(run) and not typoset.state(run):
        try:
            typoset.recheck(run)
        except Exception:
            pass
    contract = design_contract.load(run)
    if contract is None:
        raise ImagedeckError("design_contract.json 없음 - 먼저 go로 디자인 계약을 동결하라.")
    out_dir = run / THEME_PREVIEW_DIRNAME
    meta_path = out_dir / "meta.json"
    sig = _theme_signature(run, image_route)
    if meta_path.is_file():
        try:
            old = json.loads(meta_path.read_text(encoding="utf-8"))
            if old.get("signature") == sig and old.get("items") and all(
                    (out_dir / i["file"]).is_file() for i in old["items"]):
                return {**old, "out_dir": str(out_dir), "reused": True}
        except (OSError, ValueError, KeyError, TypeError):
            pass
    rz = _rasterize()
    if not rz.available():
        raise ImagedeckError(rz.unavailable_reason() or "playwright 미설치")
    skin = contract.get("chrome_contract") or {}
    dims = canvas_dims(skin)
    W, H = dims["export"]["w"], dims["export"]["h"]
    storyline = _load_json(run / "storyline.json")
    slides = storyline.get("slides") or []
    if image_route:
        slides, _ = _apply_deck_overrides(slides, run)
        slides = background_plan.attach(slides, skin)
        try:
            slides = slide_form.apply(slides, run)
        except Exception:
            pass
    targets = _theme_targets(slides, skin)
    html_shots: dict[str, str] = {}
    if image_route:
        _is_html = lambda s: s.get("form_choice") in ("html", "motion") and slide_class(s, skin) == "content"
        _html_pos = [(i, s) for i, s in enumerate(slides, 1) if _is_html(s)]
        if _html_pos and not any(_is_html(s) for _i, s, _c in targets):
            i0, s0 = _html_pos[0]
            targets = sorted(targets + [(i0, s0, "content")], key=lambda t: t[0])
        html_shots = _theme_html_shots(run, skin, dims, slides, [(i, s) for i, s, _c in targets if _is_html(s)])
    if not targets:
        raise ImagedeckError("storyline.json에 장이 없다 - 미리보기로 찍을 장이 없다.")
    preview_warnings: list[str] = [f"맞춤 제목줄·바닥줄: {p_}" for p_ in chrome_tpl.load(run)[1]]
    if image_route:
        pairs = [(s.get("n"), s, int(resolve_slide_layout(skin, dims, s)["chrome"]["header_h"] or 0))
                 for s in slides if slide_class(s, skin) in ("content", "toc")
                 and (s.get("_background") or {}).get("kind") != "band"]
        short, need = short_header_slides(pairs, int(skin.get("_structure_title_px") or 44), not page_structure.drop(run))
        if short:
            preview_warnings.append(short_header_warning(
                short, need, min(h for n, _s, h in pairs if n in short)))
    out_dir.mkdir(parents=True, exist_ok=True)
    for old_png in out_dir.glob("theme_*.png"):
        old_png.unlink()
    if image_route:
        entries = []
        for idx, s, cls in targets:
            lay = resolve_slide_layout(skin, dims, s)
            entries.append({"n": s.get("n"), "deck_class": cls, "frame_w": lay["frame_w"],
                            "chrome": lay["chrome"], "body_margin": lay["body_margin"],
                            "image_scope": lay["image"], "out_name": f"{idx:02d}.png",
                            "render": "html" if lay["image"] == "none" else "image", "form_choice": s.get("form_choice"),
                            "page_label": f"{idx:02d} / {len(slides):02d}"})
        project = (storyline.get("meta") or {}).get("project") or run.name
        source = out_dir / "_sheet.html"
        _compose_hybrid(run, {"export": dims["export"], "project": project, "slides": entries}, skin,
                        out=source, body_placeholder=lambda s: (
                            f'<img class="content" src="{html_shots[str(s.get("n"))]}" alt="">' if str(s.get("n")) in html_shots
                            else _theme_body_placeholder(
                                background_plan.swatches(s["_background"], _THEME_COLOR_LABEL) if s.get("_background")
                                else theme_swatches(contract),
                                key_msg=str(s.get("message") or "") if page_structure.drop(run) and not page_structure.said(run, s) else "",
                                box=slide_class(s, skin) == "content", below=key_message.form(run) == "below")))
    else:
        source = run / "deck.html"
        if not source.is_file():
            raise ImagedeckError("deck.html 없음 - 미리보기로 찍을 덱이 없다.")
    items: list[dict] = []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": W, "height": H})
        page.goto(source.resolve().as_uri())
        page.wait_for_load_state("networkidle")
        if not image_route:
            page.add_style_tag(content=".navhint{display:none !important}")
        for pos, (idx, s, cls) in enumerate(targets):
            loc = (page.locator("section.slide").nth(pos) if image_route
                   else page.locator(f'[id="slide-{s.get("n")}"]'))
            if not loc.count():
                continue
            name = f"theme_{idx:02d}_{cls}.png"

            over = loc.locator(".ck-custom").evaluate_all(
                "els => els.filter(e => e.scrollHeight > e.clientHeight + 2 || e.scrollWidth > e.clientWidth + 2)"
                ".map(e => e.tagName.toLowerCase())")
            for tag in dict.fromkeys(over):
                preview_warnings.append(f"맞춤 {'제목줄' if tag == 'header' else '바닥줄'}이 {s.get('n')}장에서 정해진 자리를 넘친다 "
                                        "- theme/chrome.html·theme.css에서 글 크기·줄 수를 줄인다")
            loc.screenshot(path=str(out_dir / name))
            preview_warnings += [f"{s.get('n')}장의 「{t[:20]}」 글자색이 바탕과 비슷해 읽기 어렵다(대비 {r:.1f}) - 글자색이나 바탕을 바꾼다"
                                 for t, r in _faint(out_dir / name, loc.evaluate(_TITLES_JS))]
            items.append({"file": name, "n": s.get("n"), "class": cls,
                          "label": _THEME_CLASS_LABEL.get(cls, cls), "title": s.get("title") or "",
                          **({"background": s["_background"]["id"]} if s.get("_background") else {})})
        browser.close()
    if not items:
        raise ImagedeckError("대표 장을 한 장도 찍지 못했다 - deck.html과 storyline.json의 장 번호가 다르다.")
    doc = {"signature": sig, "image_route": image_route, "items": items, "created_at": _now(),
           "warnings": preview_warnings}
    meta_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**doc, "out_dir": str(out_dir), "reused": False}


FRAMES_DIRNAME = "frames"

_FRAME_BODY_SELECTORS = (".compose", ".dov-slot", ".slide__body")


def _frame_ref_path(run: Path, n: Any) -> Path:
    return Path(run) / "imagedeck_refs" / FRAMES_DIRNAME / f"{_slide_ref_dirname(n)}.png"


def load_frame_measure(run: Path, n: Any) -> dict | None:
    p = _frame_ref_path(run, n).with_suffix(".json")
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _is_strict_ref(path: str) -> bool:
    stem = Path(path).stem.lower()
    return "strict" in re.split(r"[._\-\s]+", stem)


FRAME_ATTACH_FILE = "frame_attach.json"


def load_frame_attach(run: Path) -> "set[str] | str":
    p = Path(run) / "imagedeck_refs" / FRAME_ATTACH_FILE
    if not p.is_file():
        return set()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    if data.get("all"):
        return "all"
    return {str(x) for x in data.get("slides") or []}


def save_frame_attach(run: Path, spec: str, reason: str = "") -> "set[str] | str":
    spec = (spec or "").strip().lower()
    p = Path(run) / "imagedeck_refs" / FRAME_ATTACH_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    if spec in ("", "none", "off"):
        data: dict = {"all": False, "slides": []}
    elif spec in ("all", "on"):
        data = {"all": True, "slides": []}
    else:
        data = {"all": False, "slides": [x.strip() for x in spec.split(",") if x.strip()]}
    if reason:
        data["reason"] = reason
    data["updated_at"] = _now()
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return load_frame_attach(run)


def resolve_slide_ref_set(run: Path, n: Any, cls: str | None = None,
                          attach_frame: bool = False) -> dict:
    run = Path(run)
    frame: list[str] = []
    frame_source = None
    fp = _frame_ref_path(run, n)
    if fp.is_file():
        frame, frame_source = [str(fp)], "frame_html"
    elif cls:
        preview_png = run / "imagedeck_refs" / DECK_PREVIEW_DIRNAME / f"{cls}.png"
        if preview_png.is_file():
            frame, frame_source = [str(preview_png)], "deck_preview"
    design: list[str] = []
    design_source = None
    found = _scan_ref_images(run / "imagedeck_refs" / "slides" / _slide_ref_dirname(n))
    if found:
        design, design_source = found, "slide"
    else:
        found = _scan_ref_images(run / "imagedeck_refs" / "global")
        if found:
            design, design_source = found, "global"
    if not frame and not design:
        found = _scan_ref_images(SEED_REFS_DIR)
        if found:
            design, design_source = found, "seed"
    attached = bool(frame) and bool(attach_frame)
    if design_source in ("slide", "global"):
        source = design_source
    elif attached:
        source = frame_source
    elif frame_source:
        source = "frame_text"
    else:
        source = design_source or "none"
    return {"frame": frame if attached else [], "frame_source": frame_source,
            "frame_attached": attached, "design": design,
            "design_source": design_source, "source": source}


_FRAME_CAPTURE_JS = """
(args) => {
  const [n, bodySel] = args;
  const sec = document.querySelector('#slide-' + n);
  if (!sec) return {found: false};
  const px = (el) => el ? parseFloat(getComputedStyle(el).fontSize) : null;
  const bodies = [];
  for (const s of bodySel) sec.querySelectorAll(s).forEach(el => bodies.push(el));
  return {found: true, bodies: bodies.length,
          title_px: px(sec.querySelector('.slide__title')),
          badge_px: px(sec.querySelector('.slide__eyebrow')),
          slide_w: sec.getBoundingClientRect().width,
          slide_h: sec.getBoundingClientRect().height};
}
"""


def render_frame_refs(run: Path, only: "list | None" = None) -> dict:
    run = Path(run)
    deck = run / "deck.html"
    if not deck.is_file():
        raise ImagedeckError("deck.html 없음 - 틀을 찍을 HTML 덱이 없다(먼저 render/stage9로 deck.html을 만들어라).")
    contract = design_contract.load(run)
    if contract is None:
        raise ImagedeckError("design_contract.json 없음 - 캔버스 크기를 알 수 없다(먼저 go로 계약을 동결하라).")
    exp = canvas_dims(contract.get("chrome_contract") or {})["export"]
    rz = _rasterize()
    if not rz.available():
        try:
            reason = rz.unavailable_reason()
        except AttributeError:
            reason = ""
        raise ImagedeckError((reason or "playwright 미설치")
                             + " | 틀 레퍼런스(--frame-refs)는 브라우저 캡처가 필요하다. "
                               "설치: pip install playwright && python -m playwright install chromium")
    targets: list = []
    mpath = run / MANIFEST_NAME
    if mpath.is_file():
        try:
            m = json.loads(mpath.read_text(encoding="utf-8"))
            targets = list(dict.fromkeys(s.get("n") for s in m.get("slides") or []
                                         if s.get("render") != "html" and s.get("n") is not None))
        except (OSError, json.JSONDecodeError):
            targets = []
    if not targets:
        sp = run / "storyline.json"
        sl = _load_json(sp) if sp.is_file() else {}
        targets = [s.get("n") for s in sl.get("slides") or [] if s.get("n") is not None]
    if only:
        want = {str(x) for x in only}
        targets = [t for t in targets if str(t) in want]
    out_dir = run / "imagedeck_refs" / FRAMES_DIRNAME
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[dict] = []
    skipped: list[dict] = []
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": exp["w"], "height": exp["h"]})
        page.goto(deck.resolve().as_uri())
        page.wait_for_load_state("networkidle")
        for n in targets:
            info = page.evaluate(_FRAME_CAPTURE_JS, [str(n), list(_FRAME_BODY_SELECTORS)])
            if not info.get("found"):
                skipped.append({"n": n, "reason": f"deck.html에 #slide-{n}이 없다"})
                continue
            if not info.get("bodies"):
                skipped.append({"n": n, "reason": "본문 컨테이너(.compose/.dov-slot/.slide__body)가 없다 - 비울 자리를 모른다"})
                continue
            scope = f"#slide-{n}"
            sels = ",".join(f"{scope} {s}" for s in _FRAME_BODY_SELECTORS)
            kids = ",".join(f"{scope} {s}>*" for s in _FRAME_BODY_SELECTORS)
            css = (f"{kids}{{visibility:hidden !important}}"
                   f"{sels}{{background:#F5F5F4 !important;border:2px dashed #B8B8B8 !important;"
                   "border-radius:0 !important;box-shadow:none !important;position:relative}"
                   ".navhint{display:none !important}")
            handle = page.add_style_tag(content=css)
            page.wait_for_timeout(150)
            out_png = _frame_ref_path(run, n)
            page.locator(scope).screenshot(path=str(out_png))
            handle.evaluate("el => el.remove()")

            scale = (exp["w"] / info["slide_w"]) if info.get("slide_w") else 1.0
            measure = {"title_px": round(info["title_px"] * scale) if info.get("title_px") else None,
                       "badge_px": round(info["badge_px"] * scale) if info.get("badge_px") else None,
                       "canvas": {"w": exp["w"], "h": exp["h"]},
                       "source": "deck.html", "captured_at": _now()}
            out_png.with_suffix(".json").write_text(
                json.dumps(measure, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            rendered.append({"n": n, "out": str(out_png), **{k: measure[k] for k in ("title_px", "badge_px")}})
        browser.close()
    return {"out_dir": str(out_dir), "rendered": rendered, "skipped": skipped}


def import_pdf_refs(run: Path, pdf: str | Path, pages: list[int], target: str = "global",
                    strict: bool = False, zoom: float = 2.0) -> list[str]:
    run = Path(run)
    src = Path(pdf)
    if not src.is_file():
        raise ImagedeckError(f"PDF 없음: {src}")
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            raise ImagedeckError("PDF 페이지를 그림으로 바꿀 pymupdf가 없다. 설치: pip install pymupdf")
    if not pages:
        raise ImagedeckError("--pages가 비었다 - 들일 쪽 번호를 쉼표로 적어라(예: --pages 3,7).")
    dest = (run / "imagedeck_refs" / "global" if str(target) == "global"
            else run / "imagedeck_refs" / "slides" / _slide_ref_dirname(target))
    dest.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w가-힣\-]+", "_", src.stem).strip("_") or "ref"
    out: list[str] = []
    doc = pymupdf.open(str(src))
    try:
        for pg in pages:
            if pg < 1 or pg > doc.page_count:
                raise ImagedeckError(f"{src.name}은 {doc.page_count}쪽이다 - {pg}쪽은 없다.")
            pix = doc[pg - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
            name = f"{stem}_p{pg:02d}{'.strict' if strict else ''}.png"
            pix.save(str(dest / name))
            out.append(str((dest / name).relative_to(run)))
    finally:
        doc.close()
    background_plan.register_source(run, src, pages)
    return out


COMPOSE_PPTX = "deck.images.pptx"


def _prim():
    try:
        from render import pptx_primitives as prim
    except ImportError:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
        from render import pptx_primitives as prim
    return prim


def _slide_colors(skin: dict, slide: dict) -> dict:
    colors = {k: str(v).lstrip("#") for k, v in (skin.get("colors") or {}).items()
              if isinstance(v, str)}
    if slide.get("_background"):
        colors.update(slide["_background"]["colors"])
        return colors
    name = slide.get("style_variant")
    var = (skin.get("variants") or {}).get(str(name)) if name else None
    if isinstance(var, dict):
        for k, v in (var.get("colors") or {}).items():
            colors[k] = str(v).lstrip("#")
    return colors


def _ghost_color(bg: "dict | None") -> str:
    if not bg or bg["kind"] != "dark":
        return "E9EAEB"
    hx = bg["band"][-1]
    return "".join("%02X" % round(int(hx[i:i + 2], 16) * .9 + 25.5) for i in (0, 2, 4))


def _fill_alpha(shape, alpha: float) -> None:
    try:
        from pptx.oxml.ns import qn
        from lxml import etree
        clr = shape.fill._xPr.find(qn("a:solidFill")).find(qn("a:srgbClr"))
        etree.SubElement(clr, qn("a:alpha")).set("val", str(int(alpha * 100000)))
    except Exception:
        pass


def _picture_alpha(picture, alpha: float) -> None:
    try:
        from pptx.oxml.ns import qn
        from lxml import etree
        blip = picture._element.blipFill.find(qn("a:blip"))
        etree.SubElement(blip, qn("a:alphaModFix")).set("amt", str(int(alpha * 100000)))
    except Exception:
        pass


def _decor_pptx(sl, px, W: int, H: int, fw: int, resolved: list[dict]) -> None:
    from pptx.util import Emu
    for d in resolved:
        width_px = d["width"]
        dims = png_dims(d["path"])
        if dims and dims[0]:
            height_px = width_px * dims[1] / dims[0]
        else:
            height_px = width_px
        anchor = d["anchor"]
        if anchor == "top-left":
            x, y = fw + d["offset_x"], fw + d["offset_y"]
        elif anchor == "top-right":
            x, y = W - fw - d["offset_x"] - width_px, fw + d["offset_y"]
        elif anchor == "bottom-left":
            x, y = fw + d["offset_x"], H - fw - d["offset_y"] - height_px
        else:
            x, y = W - fw - d["offset_x"] - width_px, H - fw - d["offset_y"] - height_px
        pic = sl.shapes.add_picture(str(d["path"]), Emu(int(px(x) * 914400)),
                                    Emu(int(px(y) * 914400)),
                                    width=Emu(int(px(width_px) * 914400)),
                                    height=Emu(int(px(height_px) * 914400)))
        if d["opacity"] < 1.0:
            _picture_alpha(pic, d["opacity"])


def _weighted_fonts(prs) -> None:
    import html_to_ppt
    from pptx.oxml.ns import qn
    for sl in prs.slides:
        for rp in sl._element.iter(qn("a:rPr")):
            faces = [f for f in (rp.find(qn("a:latin")), rp.find(qn("a:ea"))) if f is not None and str(f.get("typeface") or "") == "Gmarket Sans TTF"]
            if faces:
                name, _b = html_to_ppt.face("Gmarket Sans TTF", 700 if rp.get("b") == "1" else 500)
                rp.set("b", "0")
                for f in faces:
                    f.set("typeface", name)


def _rows_of(text: str, size: float, width: float) -> int:
    em = lambda s: sum(1.0 if ord(ch) > 0x2E7F else .28 if ch in " .,·'!:;" else .56 for ch in s)
    n, at = 1, 0.0
    for w in text.split():
        need = em(w) * size
        if at and at + .28 * size + need > width:
            n, at = n + 1, need
        else:
            at += (.28 * size if at else 0) + need
    return n


def _even_width(text: str, size: float, width: float) -> float:
    n = _rows_of(text, size, width)
    if n < 2:
        return width
    w = width
    while w - 20 > width / 3 and _rows_of(text, size, w - 20) == n:
        w -= 20
    return min(width, w * 1.05)


def compose_pptx(run: Path) -> dict:
    run = Path(run)
    manifest_path = run / MANIFEST_NAME
    if not manifest_path.exists():
        raise ImagedeckError(f"{MANIFEST_NAME} 없음 - 먼저 imagedeck --bundle")
    manifest = _load_json(manifest_path)
    if not manifest.get("classes_enabled"):
        raise ImagedeckError("compose_pptx는 slide_classes 스킨(하이브리드) 전용 - "
                             "레거시 스킨은 ship --pptx-mode image를 쓰라.")

    skin = _resolve_chrome_skin(run, manifest)

    prim = _prim()
    from pptx import Presentation
    from pptx.util import Emu

    exp = manifest.get("export") or {}
    W, H = int(exp.get("w", 1920)), int(exp.get("h", 1080))
    S = prim.EMU_W_IN / W

    def px(v: float) -> float:
        return v * S

    def pt(v: float) -> float:


        return round(v * S * 72, 1)

    try:
        storyline = _load_json(run / "storyline.json")
    except (OSError, json.JSONDecodeError):
        storyline = {}
    meta = storyline.get("meta") or {}
    all_slides = storyline.get("slides") or []


    all_slides, deck_overrides = _apply_deck_overrides(all_slides, run)
    all_slides = _drop_resolved(all_slides, _resolved_tags(run, all_slides))
    all_slides = _mark_said(background_plan.attach(all_slides, skin))
    lost_bg = background_plan.unassigned(all_slides, skin)
    by_n = {str(s.get("n")): s for s in all_slides}
    project = manifest.get("project") or run.name

    brand = _brand(run)
    client_logo = brand.get("client_logo")
    proposer_logo = brand.get("proposer_logo")
    client_logo_p = Path(client_logo) if client_logo else None
    if client_logo_p and not client_logo_p.is_absolute():
        client_logo_p = run / client_logo
    proposer_logo_p = Path(proposer_logo) if proposer_logo else None
    if proposer_logo_p and not proposer_logo_p.is_absolute():
        proposer_logo_p = run / proposer_logo
    client_logo_p = client_logo_p if (client_logo_p and client_logo_p.is_file()) else None
    proposer_logo_p = proposer_logo_p if (proposer_logo_p and proposer_logo_p.is_file()) else None
    proposer_name = brand.get("proposer_name") or ""
    family = (skin.get("typography") or {}).get("family") or "Pretendard"

    frame_spec = (skin.get("chrome") or {}).get("frame") or {}
    frame_color_name = frame_spec.get("color") or "accent"


    chosen = _select_final_slides(manifest.get("slides", []))

    prs = Presentation()
    prs.slide_width = Emu(int(prim.EMU_W_IN * 914400))
    prs.slide_height = Emu(int(prim.EMU_H_IN * 914400))
    slides_dir = run / SLIDES_DIR
    total = len(chosen)
    used, missing = 0, []
    html_native = 0
    warnings: list[str] = []
    if lost_bg:
        warnings.append(f"배경이 정해지지 않은 장: {background_plan.fmt_slides(lost_bg)} - 종전 틀로 그렸다")
    mode, moved = notes_mode(run), []
    import editable_pptx
    ed_ok, edited = editable_pptx.approved(run), []

    import deck_to_ppt
    web: dict = {}
    theme_lost: list[str] = []
    if deck_to_ppt.themed(run):
        no = deck_to_ppt.blocked()
        if no:
            theme_lost.append(f"맞춤 테마(theme.css)를 PPTX로 옮기지 못해 기본 모양으로 넣었다 - {no}")
        else:
            try:
                art = run / deck_to_ppt.ART_DIR
                art.mkdir(parents=True, exist_ok=True)
                flat = compose(run, out=art / "_web.html")
                web, _wn = deck_to_ppt.read(run, Path(flat["out"]), total, W, H)
                theme_lost += _wn
            except Exception as exc:
                web = {}
                theme_lost.append(f"맞춤 테마(theme.css)를 PPTX로 옮기지 못해 기본 모양으로 넣었다 - {type(exc).__name__}: {str(exc)[:120]}")
        warnings += theme_lost
    whole = look.whole_colors(run)
    hx = lambda v: str(v).lstrip("#")

    def _flags_pptx(sl, fw, y, flags):

        fx = W - fw - 64
        for f in reversed(flags or []):
            label = str(f).strip("[]")
            pw = 30 + int(len(label) * 16 * 1.05)
            fx -= pw + 8
            fill, txt = ("EEF3F9", "3A5A80") if label == "예시" else ("FFF1E6", "C4441C")
            prim.add_rounded(sl, px(fx), px(y), px(pw), px(30), fill=fill)
            prim.add_text(sl, px(fx), px(y), px(pw), px(30), label, size=pt(16),
                          color=txt, family=family, bold=True, align="center", anchor="middle")

    def _band_header_pptx(sl, fw, hh, slide_data, flags, color):
        t = _band_text(slide_data, hh, W - 2 * fw, bool(proposer_logo_p), proposer_name)
        x = px(fw + 64)
        if t["label_y"] is not None:
            prim.add_text(sl, x, px(fw + t["label_y"]), px(t["width"]), px(24), str(slide_data["section"]),
                          size=pt(20), color=color, family=family, bold=True, anchor="middle")
        prim.add_text(sl, x, px(fw + t["title_y"]), px(t["width"]), px(t["title_h"]),
                      slide_data.get("title") or "", size=pt(t["title_px"]), color=color,
                      family=family, bold=True, anchor="middle")
        if t["sub_y"] is not None:
            prim.add_text(sl, x, px(fw + t["sub_y"]), px(W - 2 * fw - 128), px(28), slide_data["message"],
                          size=pt(21), color=color, family=family, anchor="middle")
        if proposer_logo_p:
            sl.shapes.add_picture(str(proposer_logo_p), Emu(int(px(W - fw - 64 - 170) * 914400)),
                                  Emu(int(px(fw + 20) * 914400)), height=Emu(int(px(52) * 914400)))
        elif proposer_name:
            prim.add_text(sl, px(W - fw - 64 - 320), px(fw + 20), px(320), px(30), proposer_name,
                          size=pt(20), color=color, family=family, bold=True, align="right")
        _flags_pptx(sl, fw, fw + hh - 42, flags)

    drop_sub = page_structure.drop(run)

    def _cover_bg_pptx(sl, c, cv):
        if cv["tone"] == "light":
            prim.add_rect(sl, 0, 0, prim.EMU_W_IN, prim.EMU_H_IN, fill=c("bg", "FFFFFF"))
            prim.add_rect(sl, 0, 0, px(28), prim.EMU_H_IN, fill=hx(cv["b"]))
        else:
            prim.add_gradient(sl, 0, 0, prim.EMU_W_IN, prim.EMU_H_IN,
                              [(0.0, hx(cv["a"])), (0.7, hx(cv["b"])), (1.0, hx(cv["b"]))], angle=45.0)

    def _chrome_header_pptx(sl, colors, fw, hh, slide_data, flags):
        c = colors.get
        if drop_sub or slide_data.get("_sub_said"):
            slide_data = {**slide_data, "message": ""}
        if hh <= 0:
            return
        bg_ = slide_data.get("_background") or {}
        if bg_.get("kind") == "band":
            _band_header_pptx(sl, fw, hh, slide_data, flags, bg_["title"])
            return
        sec = slide_data.get("section")
        if sec:
            bw = max(118, 52 + int(len(str(sec)) * 22 * 1.05))
            prim.add_rounded(sl, px(fw + 64), px(fw + 26), px(bw), px(44),
                             fill=hx(whole["badge"]) if whole else c("section_badge", c("ink", "16324C")))
            prim.add_text(sl, px(fw + 64), px(fw + 26), px(bw), px(44), str(sec),
                          size=pt(22), color=hx(whole.get("on_badge", "FFFFFF")), family=family, bold=True,
                          align="center", anchor="middle")

        right_reserve = 250 if proposer_logo_p else (400 if proposer_name else 64)
        title = slide_data.get("title") or ""
        tw = W - 2 * fw - 64 - right_reserve

        tsize = 44
        for cand in (44, 36, 30):
            tsize = cand
            if len(title) * cand <= tw:
                break
        prim.add_text(sl, px(fw + 64), px(fw + 78), px(tw), px(58), title,
                      size=pt(tsize), color=c("ink_deep", "0F2438"),
                      family=family, bold=True)
        if slide_data.get("message"):

            prim.add_text(sl, px(fw + 64), px(fw + 146), px(W - 2 * fw - 128), px(30),
                          slide_data.get("message"), size=pt(21),
                          color=c("gray_text", "5C6470"), family=family)
        if proposer_logo_p:
            sl.shapes.add_picture(str(proposer_logo_p), Emu(int(px(W - fw - 64 - 170) * 914400)),
                                  Emu(int(px(fw + 30) * 914400)),
                                  height=Emu(int(px(52) * 914400)))
        elif proposer_name:
            prim.add_text(sl, px(W - fw - 64 - 320), px(fw + 34), px(320), px(30),
                          proposer_name, size=pt(20), color=c("ink", "16324C"),
                          family=family, bold=True, align="right")
        _flags_pptx(sl, fw, fw + 96, flags)
        prim.add_line(sl, px(fw), px(fw + hh), px(W - fw), px(fw + hh),
                      color=c("line_strong", "C9D1DA"), width_pt=1.5)

    def _chrome_footer_pptx(sl, colors, fw, fh, page, with_client=True):
        c = colors.get
        if fh <= 0:
            return
        fy = H - fw - fh
        prim.add_line(sl, px(fw), px(fy), px(W - fw), px(fy),
                      color=c("line_strong", "C9D1DA"), width_pt=1.5)
        tx = fw + 64
        if with_client and client_logo_p:
            sl.shapes.add_picture(str(client_logo_p), Emu(int(px(tx) * 914400)),
                                  Emu(int(px(fy + (fh - 34) / 2) * 914400)),
                                  height=Emu(int(px(34) * 914400)))
            tx += 128
        label = project + (f"   |   {proposer_name}" if proposer_name else "")
        prim.add_text(sl, px(tx), px(fy), px(W - fw - 300 - tx), px(fh), label,
                      size=pt(18), color=c("ink", "16324C"), family=family,
                      bold=True, anchor="middle")
        prim.add_text(sl, px(W - fw - 64 - 220), px(fy), px(220), px(fh), page,
                      size=pt(18), color=c("ink", "16324C"), family=family,
                      bold=True, align="right", anchor="middle")

    for idx, s in enumerate(chosen, start=1):
        cls = s.get("deck_class") or "content"
        slide_data = by_n.get(str(s["n"])) or {}
        if slide_data:
            s = {**s, "flags": _flags_of(slide_data)}
        note, n_moved = _speaker_note(slide_data, s, mode) if slide_data else ("", 0)
        if n_moved:
            moved.append((s["n"], n_moved))
        colors = _slide_colors(skin, slide_data)
        c = colors.get
        page = f"{idx:02d} / {total:02d}"
        ch = s.get("chrome") or {}
        hh, fh = int(ch.get("header_h") or 0), int(ch.get("footer_h") or 0)
        fw = int(s.get("frame_w") or 0)
        sl = prim.blank_slide(prs)
        if note:
            sl.notes_slide.notes_text_frame.text = note
        _fe = free_edit.override(run, s.get("n"))
        if _fe and _fe[0] == "full":
            used += 1
            sl.shapes.add_picture(str(_fe[1]), Emu(0), Emu(0), width=Emu(int(px(W) * 914400)),
                                  height=Emu(int(px(H) * 914400)))
            continue

        if idx - 1 in web:
            _key = str(s["n"]) + (str(s.get("variant") or "") if s.get("content_split") else "")
            deck_to_ppt.place(sl, web[idx - 1], run, 914400 * S, ed_ok.get(_key))
            if s.get("render") == "html" or _closing_text_only(s, slide_data):
                html_native += 1
            elif _key in ed_ok:
                edited.append(_key)
            elif (slides_dir / str(s.get("out_name") or "")).is_file():
                used += 1
            else:
                missing.append(s["out_name"])
            continue


        fields = slide_data.get("fields") or {}

        bg = slide_data.get("_background")
        plan_pic = None
        if bg and s.get("image_scope") != "full":
            stale = _plan_stale(skin, slide_data, s)
            if stale:
                warnings.append(stale)
            if not fields.get("background_image"):
                plan_pic = str(_background_picture(run, bg, W, H, fw + hh))
            if bg["kind"] == "dark" and cls == "divider":
                colors = {**colors, **_dark_colors(bg)}
                c = colors.get
        outer_bg = fields.get("background_image") or (None if bg else frame_spec.get("image"))
        outer_bg_p = None
        if outer_bg and cls not in ("cover",):
            p = Path(outer_bg)
            outer_bg_p = (p if p.is_absolute() else run / outer_bg)
            outer_bg_p = outer_bg_p if outer_bg_p.is_file() else None
        if plan_pic:
            sl.shapes.add_picture(plan_pic, 0, 0, width=prs.slide_width, height=prs.slide_height)
        elif outer_bg_p and cls == "content":
            sl.shapes.add_picture(str(outer_bg_p), 0, 0,
                                  width=prs.slide_width, height=prs.slide_height)
            prim.add_rect(sl, px(fw), px(fw), px(W - 2 * fw), px(hh),
                          fill=c("bg", "F8F7F4"))
            if fh > 0:
                prim.add_rect(sl, px(fw), px(H - fw - fh), px(W - 2 * fw), px(fh),
                              fill=c("bg", "F8F7F4"))
        else:
            if fw > 0:
                prim.add_rect(sl, 0, 0, prim.EMU_W_IN, prim.EMU_H_IN,
                              fill=c(frame_color_name, c("accent", "E8590C")))
            prim.add_rect(sl, px(fw), px(fw), px(W - 2 * fw), px(H - 2 * fw),
                          fill=c("bg", "F8F7F4"))


        decor_slots = _resolve_decor_slots(skin, cls, run, warnings)
        if cls != "cover":
            _decor_pptx(sl, px, W, H, fw, decor_slots)

        if cls == "cover":
            html_native += 1
            bg_p = None
            if fields.get("background_image"):
                p = Path(fields["background_image"])
                bg_p = p if p.is_absolute() else run / fields["background_image"]
                bg_p = bg_p if bg_p.is_file() else None
            if bg_p:
                sl.shapes.add_picture(str(bg_p), 0, 0,
                                      width=prs.slide_width, height=prs.slide_height)
                scrim = prim.add_rect(sl, 0, 0, prim.EMU_W_IN, prim.EMU_H_IN,
                                      fill=c("ink_deep", "0F2438"))
                _fill_alpha(scrim, 0.55)
            cv = look.cover_hex(run, _REPO_ROOT / "skins", c("ink_deep", "0F2438"), c("ink", "16324C"))
            if not bg_p and not plan_pic:
                _cover_bg_pptx(sl, c, cv)
            _decor_pptx(sl, px, W, H, fw, decor_slots)
            light = bg["kind"] == "plain" if plan_pic else cv["tone"] == "light" and not bg_p
            bid_no = fields.get("bid_no") or meta.get("bid_no") or meta.get("bid") or ""
            _lab, _no = _cover_label(slide_data, meta, run)
            label = _lab + (f" · {_no}" if _no else "")
            _ct = str(slide_data.get("title") or project)
            info = [str(x).strip() for x in slide_data.get("bullets") or [] if isinstance(x, str) and x.strip()]
            _dn = 38 * len(info) + (16 if info else 0)
            _up = _dn + 100 * (sum(max(1, -(-len(ln) * 76 * .86 // (W - 400))) for ln in _ct.splitlines()) - 1)
            prim.add_text(sl, px(110), px(H - 380 - _up), px(W - 400), px(34), label,
                          size=pt(22), color=c("gray_text", "5C6470") if light else hx(look._mix(cv["a"], "#FFFFFF", .8)), family=family, bold=True)
            tb = prim.add_textbox(sl, px(110), px(H - 336 - _up), px(W - 400), px(120 + _up - _dn))
            for i, line in enumerate(str(slide_data.get("title") or project).splitlines()):
                prim.write_para(tb.text_frame, line, size=pt(76),
                                color=c("ink_deep", "0F2438") if light else "FFFFFF",
                                family=family, bold=True, first=(i == 0))
            prim.add_rect(sl, px(110), px(H - 196 - _dn), px(120), px(4),
                          fill=c("accent", "E8590C"))
            for i, line in enumerate(info):
                prim.add_text(sl, px(110), px(H - 172 - _dn + 38 * i), px(W - 400), px(34), line, size=pt(24),
                              color=c("ink_deep", "0F2438") if light else "F4F6F9", family=family)
            date = fields.get("date") or meta.get("date") or ""
            meta_line = " · ".join(x for x in (date, proposer_name) if x)
            if meta_line:
                prim.add_text(sl, px(110), px(H - 160), px(W - 400), px(30), meta_line,
                              size=pt(22), color=c("gray_text", "5C6470") if light else "E7EBF0",
                              family=family)
            lx = W - 96
            for lp in (proposer_logo_p, client_logo_p):
                if lp:
                    lx -= 190
                    sl.shapes.add_picture(str(lp), Emu(int(px(lx) * 914400)),
                                          Emu(int(px(H - 140) * 914400)),
                                          height=Emu(int(px(52) * 914400)))
            continue

        if cls == "toc":
            html_native += 1
            _chrome_header_pptx(sl, colors, fw, hh, slide_data, s.get("flags") or [])
            rows = _toc_items(slide_data, all_slides)
            x0, col_gap = fw + 110, 56
            col_w = (W - 2 * fw - 220 - col_gap) / 2

            lines_ = -(-len(rows) // 2)
            row_h = 117
            y0 = fw + hh + max(20, (H - 2 * fw - hh - fh - (lines_ * 83 + (lines_ - 1) * 34)) / 2)
            for i, (no, tt, ts) in enumerate(rows):
                cx = x0 + (i % 2) * (col_w + col_gap)
                cy = y0 + (i // 2) * row_h
                prim.add_rounded(sl, px(cx), px(cy), px(56), px(56), fill=hx(whole["badge"]) if whole else c("ink", "16324C"))
                prim.add_text(sl, px(cx), px(cy), px(56), px(56), no, size=pt(26),
                              color=hx(whole.get("on_badge", "FFFFFF")), family=family, bold=True,
                              align="center", anchor="middle")
                prim.add_text(sl, px(cx + 80), px(cy - 4 if ts else cy), px(col_w - 80), px(36 if ts else 56), tt,
                              size=pt(28), color=c("ink_deep", "0F2438"),
                              family=family, bold=True, anchor="middle")
                if ts:
                    prim.add_text(sl, px(cx + 80), px(cy + 34), px(col_w - 80), px(26), ts,
                                  size=pt(19), color=c("gray_text", "5C6470"), family=family)
                prim.add_line(sl, px(cx), px(cy + 82), px(cx + col_w),
                              px(cy + 82), color=c("line", "DDE1E6"), width_pt=0.75)
            _chrome_footer_pptx(sl, colors, fw, fh, page)
            continue

        if s.get("render") == "html" and bg and bg["kind"] == "band":
            html_native += 1
            warnings.append(_undrawn(s))
            _chrome_header_pptx(sl, colors, fw, hh, slide_data, s.get("flags") or [])
            _chrome_footer_pptx(sl, colors, fw, fh, page)
            continue

        if s.get("render") == "html" and fields.get("statement"):
            html_native += 1
            if not plan_pic:
                _a, _b = (hx(whole["st_a"]), hx(whole["st_b"])) if whole else (c("ink_deep", "0F2438"), c("ink", "16324C"))
                prim.add_gradient(sl, 0, 0, prim.EMU_W_IN, prim.EMU_H_IN, [(0.0, _a), (1.0, _b)], angle=70.0)
            text = str(fields.get("section_title") or slide_data.get("title") or "")
            size = 64 if len(text) <= 80 else 52
            rows_ = _rows_of(text, size, W * .78)
            half = rows_ * size * 1.3 / 2
            wide = _even_width(text, size, W * .78)
            prim.add_text(sl, px((W - wide) / 2), px(H / 2 - half), px(wide), px(half * 2), text, size=pt(size), color=c("ink_deep", "0F2438") if bg and bg["kind"] == "plain" else "FFFFFF",

                          family=family, bold=True, align="center", anchor="middle")
            for yy in (H / 2 - half - 40, H / 2 + half + 36):
                prim.add_rect(sl, px(W / 2 - 60), px(yy), px(120), px(4), fill=c("accent", "FFFFFF"))
            continue

        if s.get("render") == "html":
            html_native += 1
            order = _section_order(all_slides)
            sec = slide_data.get("section")
            no = fields.get("no") or ((order.index(sec) + 1) if sec in order else "")
            no_txt = str(no).zfill(2) if str(no).isdigit() else str(no)
            if no_txt:
                prim.add_text(sl, px(W - 900), px(-60), px(880), px(760), no_txt,
                              size=pt(560), color=_ghost_color(bg), family=family,
                              bold=True, align="right")
            label = fields.get("label") or (f"SECTION {no_txt}" if no_txt else (sec or ""))
            prim.add_text(sl, px(110), px(H - 390), px(W - 400), px(34), label,
                          size=pt(24), color=c("accent", "E8590C"), family=family, bold=True)
            prim.add_text(sl, px(110), px(H - 346), px(W - 400), px(80),
                          slide_data.get("title") or sec or "", size=pt(64),
                          color=c("ink_deep", "0F2438"), family=family, bold=True)
            sub = slide_data.get("message") or fields.get("sub") or ""
            if sub:
                prim.add_text(sl, px(110), px(H - 250), px(W - 400), px(32), sub,
                              size=pt(23), color=c("gray_text", "5C6470"), family=family)
            prim.add_rect(sl, px(110), px(H - 190), px(96), px(4), fill=c("ink", "16324C"))
            _chrome_footer_pptx(sl, colors, fw, fh or
                                int((skin.get("chrome") or {}).get("footer_h") or 0),
                                page, with_client=False)
            continue


        img = _fe[1] if _fe and _fe[0] == "body" else slides_dir / s["out_name"]
        epx = s.get("expected_px") or {}
        if s.get("image_scope") == "full":
            if img.exists():
                used += 1
                sl.shapes.add_picture(str(img), Emu(int(px(fw) * 914400)),
                                      Emu(int(px(fw) * 914400)),
                                      width=Emu(int(px(W - 2 * fw) * 914400)),
                                      height=Emu(int(px(H - 2 * fw) * 914400)))
            else:
                missing.append(s["out_name"])
            band = prim.add_rect(sl, px(fw), px(H - fw - 64), px(W - 2 * fw), px(64),
                                 fill=c("ink_deep", "0F2438"))
            _fill_alpha(band, 0.55)
            prim.add_text(sl, px(fw + 64), px(H - fw - 64), px(W - 2 * fw - 400), px(64),
                          project, size=pt(18), color="FFFFFF", family=family,
                          anchor="middle")
            prim.add_text(sl, px(W - fw - 64 - 220), px(H - fw - 64), px(220), px(64),
                          page, size=pt(18), color="FFFFFF", family=family,
                          bold=True, align="right", anchor="middle")
            continue

        bm = s.get("body_margin") or {}
        bx, btop = int(bm.get("x") or 0), int(bm.get("top") or 0)
        closing = _closing_text_only(s, slide_data) and not _fe
        if closing and _closing_full(run, slide_data):
            html_native += 1
            cv = look.cover_hex(run, _REPO_ROOT / "skins", c("ink_deep", "0F2438"), c("ink", "16324C"))
            _cover_bg_pptx(sl, c, cv)
            _decor_pptx(sl, px, W, H, fw, decor_slots)
            fg = c("ink_deep", "0F2438") if cv["tone"] == "light" else "FFFFFF"
            for yy, h_, t_, sz, b_ in ((H / 2 - 190, 140, str(slide_data.get("title") or "감사합니다"), 104, True),
                                       (H / 2 + 30, 110, str(slide_data.get("message") or ""), 34, True), (H / 2 + 150, 34, project, 22, False)):
                if t_:
                    prim.add_text(sl, px(180), px(yy), px(W - 360), px(h_), t_, size=pt(sz), color=fg, family=family, bold=b_, align="center", anchor="middle")
            prim.add_rect(sl, px(W / 2 - 60), px(H / 2 - 20), px(120), px(4), fill=c("accent", "E8590C") if cv["tone"] == "light" else "E6D9DC" if whole else "D9DEE5")
            continue
        if closing:
            slide_data = {**slide_data, "_sub_said": True}
        _chrome_header_pptx(sl, colors, fw, hh, slide_data, s.get("flags") or [])
        ed_key = str(s["n"]) + (str(s.get("variant") or "") if s.get("content_split") else "")
        if closing:
            html_native += 1
            if slide_data.get("message"):
                _dk = (slide_data.get("_background") or {}).get("kind") == "dark"
                prim.add_text(sl, px(fw + bx), px(fw + hh + btop), px(int(epx.get("w") or 0)), px(int(epx.get("h") or 0)), str(slide_data["message"]),
                              size=pt(34), color="FFFFFF" if _dk else c("ink", "16324C"), family=family, bold=True, align="center", anchor="middle")
        elif ed_key in ed_ok:
            import html_to_ppt
            doc, E = ed_ok[ed_key], 914400 * S
            html_to_ppt.place_body(sl, doc, run / editable_pptx.DIR, ox=(fw + bx) * E, oy=(fw + hh + btop) * E, U=E)
            edited.append(ed_key)
        elif img.exists():
            used += 1
            sl.shapes.add_picture(str(img), Emu(int(px(fw + bx) * 914400)),
                                  Emu(int(px(fw + hh + btop) * 914400)),
                                  width=Emu(int(px(int(epx.get("w") or 0)) * 914400)),
                                  height=Emu(int(px(int(epx.get("h") or 0)) * 914400)))

            _kmo = "" if s.get("render") == "html_form" or _fe or s.get("km_said") else page_structure.overlay_msg(run, slide_data, slides_dir / s["out_name"])
            if _kmo:
                _oh, _ow = page_structure.OVERLAY_H, int(epx.get("w") or 0)
                _form = key_message.form(run)
                _oy = fw + hh + btop + (int(epx.get("h") or 0) - _oh if _form == "below" else 0)
                _bar = _form == "band"
                _fill_alpha(prim.add_rect(sl, px(fw + bx), px(_oy), px(_ow), px(_oh), fill="FFFFFF"), .94)
                if _bar:
                    prim.add_rect(sl, px(fw + bx), px(_oy), px(8), px(_oh), fill=c("accent", "1B7A88"))
                prim.add_text(sl, px(fw + bx + 32), px(_oy), px(_ow - 64), px(_oh), _kmo, size=pt(30), color="1A1A1A", family=family,
                              bold=True, align="left" if _bar else "center", anchor="middle")
        else:
            missing.append(s["out_name"])
            prim.add_rect(sl, px(fw + bx), px(fw + hh + btop),
                          px(int(epx.get("w") or 100)), px(int(epx.get("h") or 100)),
                          fill="EDEFF2")
            prim.add_text(sl, px(fw + bx), px(fw + hh + btop + 40),
                          px(int(epx.get("w") or 100)), px(40),
                          f"이미지 없음: {SLIDES_DIR}/{s['out_name']}", size=pt(20),
                          color="AA3333", family=family, align="center")
        _chrome_footer_pptx(sl, colors, fw, fh, page)

    _weighted_fonts(prs)
    out = run / COMPOSE_PPTX
    prs.save(str(out))
    warnings = list(dict.fromkeys(warnings))
    return {"out": str(out), "slides": total, "images_used": used, "missing": missing,
            "html_native": html_native, "editable_chrome": True, "editable_body": edited, "warnings": warnings, "theme_lost": theme_lost,
            "notes_moved": moved, "notes_mode": mode,

            "deck_overrides_applied": [d["n"] for d in deck_overrides],
            "deck_overrides": deck_overrides}


REVIEW_MD = "imagedeck_review.md"


def _storyline_by_n(run: Path) -> dict:
    try:
        sl = _load_json(run / "storyline.json")
    except (OSError, json.JSONDecodeError):
        return {}
    return {str(s.get("n")): s for s in (sl.get("slides") or [])}


_KNOWLEDGE_RECORD_HEADER = "## 지식 사용 기록 (원장 — 다음 go가 이 섹션을 수거한다)"


def _knowledge_check_lines(run: Path) -> list[str]:
    profile = gates.load_config(run)["profile"]
    if profile == "express":
        return []
    lines = [
        "## 지식 대조 (사람 전속 확인 — 에이전트 대리 금지, 검토_체크.md와 동일 등급)",
        "완성 렌더를 아래 지식 계열 기준으로 역검사하라(pull 프로토콜 — 폴더 검색로 "
        "능동 조회, 자동 주입 아님):",
    ]
    folders = knowledge_ledger.pull_folders("imagedeck_review")
    root = knowledge_ledger.local_dir()
    if root is not None:
        lines[1] = f"완성 렌더를 `{root.name}/` 폴더의 카드에 비춰 다시 본다(필요한 카드만 열어 읽는다):"
        folders = [f for f in folders if (root / f).is_dir()]
        lines += [f"- [ ] `{root.name}/{f}/` 기준으로 다시 보기(덱 전체 흐름·강조·위계)" for f in folders] \
            or ["- [ ] (비춰 볼 카드가 아직 없음)"]
    elif folders:
        for f in folders:
            lines.append(f"- [ ] `pull-knowledge/{f}/` 기준 역검사(덱 전체 흐름·강조·위계가 카드와 정합하는지)")
    else:
        lines.append("- [ ] (config knowledge_stages.imagedeck_review에 pull 폴더가 설정되지 않음)")
    if profile == "full":
        lines.append(
            "- [ ] (full 프로파일) 장별 샘플링 심화 — 위 대조를 장마다 개별 수행하고, "
            "이상 있는 장은 해당 장 '지적' 칸에 근거 카드 슬러그를 남겨라(표본 생략 금지)."
        )
    lines.append("")
    lines.append(_KNOWLEDGE_RECORD_HEADER)
    lines.append("- cards: (사용한 카드 슬러그를 쉼표로 나열 — 없으면 '없음')")
    lines.append("- web:")
    lines.append("  - (형식: `URL — 용도 한 줄` 한 줄에 하나씩 — 없으면 '없음' 한 줄)")
    lines.append("")
    return lines


_CARDS_LINE_RE = re.compile(r"^\s*-\s*cards:\s*(.+)$", re.MULTILINE)
_WEB_ITEM_RE = re.compile(r"^\s*-\s*(https?://\S+)\s*(?:[-—]+\s*(.*))?$", re.MULTILINE)


def collect_review_knowledge(run: Path) -> dict:
    run = Path(run)
    path = run / REVIEW_MD
    if not path.is_file():
        return {"found": False, "recorded": False}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {"found": False, "recorded": False}
    if _KNOWLEDGE_RECORD_HEADER not in text:
        return {"found": False, "recorded": False}
    block = text.split(_KNOWLEDGE_RECORD_HEADER, 1)[1]
    next_header = block.find("\n## ")
    if next_header != -1:
        block = block[:next_header]
    cards: list[str] = []
    m = _CARDS_LINE_RE.search(block)
    if m:
        raw = m.group(1).strip()

        if raw and raw not in ("없음", "(없음)") and not (raw.startswith("(") and raw.endswith(")")):
            cards = [c.strip() for c in raw.split(",") if c.strip()]
    web: list[dict] = []
    for wm in _WEB_ITEM_RE.finditer(block):
        web.append({"url": wm.group(1).strip(), "purpose": (wm.group(2) or "").strip()})
    if not cards and not web:
        return {"found": True, "recorded": False, "errors": []}
    ku = {"knowledge_used": {"cards": cards, "web": web}}
    errors, warnings = knowledge_ledger.validate_knowledge_used(ku, "imagedeck_review")
    if errors:
        return {"found": True, "recorded": False, "errors": errors, "warnings": warnings}
    knowledge_ledger.record(run, "imagedeck_review", {"cards": cards, "web": web}, source_file=str(path))
    return {"found": True, "recorded": True, "cards": cards, "web": web, "errors": [], "warnings": warnings}


def review_scaffold(run: Path) -> dict:
    run = Path(run)
    mp = run / MANIFEST_NAME
    if not mp.is_file():
        raise ImagedeckError(f"{MANIFEST_NAME} 없음 - 먼저 imagedeck --bundle")
    manifest = _load_json(mp)
    by_n = _storyline_by_n(run)

    collect = None
    cp = run / COLLECT_NAME
    if cp.is_file():
        try:
            collect = _load_json(cp)
        except (OSError, json.JSONDecodeError):
            collect = None

    lines = ["# 이미지 슬라이드 검수 (에이전트 대조 · 사람 판정)", "",
             "> 각 이미지를 Read로 열어 아래 '정본'과 대조하라. 자동 OCR 금지 - 눈으로 확인.",
             "> verdict: ok(정본 일치) / fix(오탈자·수치 오류·누락) / style(금지 스타일 위반).",
             f"> 금지 스타일: {', '.join(FORBIDDEN_STYLE)}", ""]
    collect_by_key: dict = {}
    if collect:
        cov = collect.get("coverage") or {}
        lines.append(f"- 수거 검증: {cov.get('ok')}/{cov.get('total')} "
                     f"· 판정 {'PASS' if collect.get('pass') else 'FAIL'}")
        if collect.get("pixel_heuristics_available"):
            lines.append(f"- 픽셀 휴리스틱 경고(warn 등급 - fail 아님): {collect.get('pixel_warnings', 0)}건")
        lines.append("")
        for r in collect.get("slides", []):
            collect_by_key[(str(r.get("n")), r.get("variant") or "")] = r
    lines.extend(_knowledge_check_lines(run))
    for s in manifest.get("slides", []):
        n = s.get("n")
        variant = s.get("variant") or ""
        slide = by_n.get(str(n)) or {}
        if s.get("render") == "html":
            lines.append(f"## 장 {n} - {_esc(slide.get('title', ''))} (HTML 전용 장 - {s.get('deck_class')})")
            lines.append("- 이미지 검수 대상 아님 - compose 산출(deck.images.html)에서 「슬라이드 프레임」·문구를 확인.")
            lines.append("")
            continue
        lines.append(f"## 장 {n}{variant} - {_esc(slide.get('title', ''))}")
        lines.append(f"- 이미지: `{SLIDES_DIR}/{s.get('out_name')}`")
        if s.get("content_split"):
            lines.append(f"- ⚠️ 사전 분할: {s.get('split_reason') or ''} — 나머지 절반은 다른 variant 참고.")
        px_flags = ((collect_by_key.get((str(n), variant)) or {}).get("pixel_heuristics") or {}).get("flags") or []
        if px_flags:
            lines.append(f"- ⚠️ 픽셀 휴리스틱 경고: {', '.join(px_flags)}(오탐 여지 있음 - 직접 확인 요망).")
        ch = s.get("chrome") or {}
        if s.get("image_scope") == "body" and (int(ch.get("header_h") or 0) > 0
                                               or int(ch.get("footer_h") or 0) > 0):
            lines.append("- 「슬라이드 프레임」 분리: 섹션배지·제목·부제·페이지·flag 배너가 이미지 안에 "
                         "**없어야** 한다(「슬라이드 프레임」(HTML)이 그림 - 중복이면 fix). 본문 텍스트의 [예시] 접두는 보존.")
        title = slide.get("title")
        message = slide.get("message")
        if title:
            lines.append(f"- 정본 제목: {title}")
        if message:
            lines.append(f"- 정본 메시지: {message}")
        fields = slide.get("fields") or {}
        if fields:
            for k, v in fields.items():
                lines.append(f"- 정본 field `{k}`: {json.dumps(v, ensure_ascii=False)[:120]}")
        if s.get("flags"):
            lines.append(f"- 보존 필수 flag(이미지에 그대로 있어야 함): {', '.join(s['flags'])}")
        if s.get("missing_binds"):
            lines.append(f"- [검토요망] 누락 binds(빈칸 아닌 표시여야): {', '.join(s['missing_binds'])}")
        lines.append("- verdict: __ (ok/fix/style)")
        lines.append("- 지적(있으면 정확한 위치·올바른 문구): ")
        lines.append("")
    (run / REVIEW_MD).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"out": str(run / REVIEW_MD), "slides": len(manifest.get("slides", []))}


def _needs_copy(src: Path, dst: Path) -> bool:
    if not dst.exists():
        return True
    ss, ds = src.stat(), dst.stat()
    return ss.st_size != ds.st_size or int(ss.st_mtime) > int(ds.st_mtime)


def export_outputs(run: Path, dest: Path) -> dict:
    import shutil
    run = Path(run)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)

    candidates: list[tuple[Path, Path]] = []
    slides_src = run / SLIDES_DIR
    if slides_src.is_dir():
        for p in sorted(slides_src.glob("*.png")):
            if is_rejected(p):
                continue
            candidates.append((p, Path(SLIDES_DIR) / p.name))
    for name in (MANIFEST_NAME, COMPOSE_HTML, COMPOSE_PPTX):
        p = run / name
        if p.is_file():
            candidates.append((p, Path(name)))

    copied: list[str] = []
    skipped: list[str] = []
    for src, rel in candidates:
        dst = dest / rel
        if _needs_copy(src, dst):
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(str(rel))
        else:
            skipped.append(str(rel))

    return {
        "dest": str(dest),
        "copied": copied,
        "skipped": skipped,
        "total": len(candidates),
    }


_COMPOSE_SHELL = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><title>{project} - 이미지 덱</title>
<style>
  * {{ margin:0; padding:0; box-sizing:border-box; }}
  body {{ background:#222; }}
  .slide {{ position:relative; margin:0 auto 12px; background:#fff; overflow:hidden; }}
  .chrome-h {{ display:flex; align-items:center; justify-content:space-between;
    padding:0 32px; background:#1F3864; color:#fff; font:600 22px/1 'Malgun Gothic',sans-serif; }}
  .chrome-h .page {{ opacity:.75; font-weight:400; font-size:18px; }}
  .body {{ display:flex; align-items:center; justify-content:center; }}
  .content {{ display:block; width:100%; height:100%; object-fit:contain; }}
  .content.missing {{ color:#a33; font:500 20px 'Malgun Gothic',sans-serif; text-align:center;
    display:flex; flex-direction:column; justify-content:center; }}
  .chrome-f {{ display:flex; align-items:center; justify-content:flex-end; gap:24px;
    padding:0 32px; background:#f4f4f4; }}
  .chrome-f .logo {{ max-height:70%; width:auto; }}
{stage_css}
</style></head><body>
{stage_open}
{slides}
{stage_close}
</body></html>
"""
