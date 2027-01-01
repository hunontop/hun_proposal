# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import html
import json
import re
from pathlib import Path
from typing import Any

import chrome_tpl

MODE_FILE = "theme_mode.json"
MODES = {"recommend": "추천(에이전트가 고름)", "all": "전부 반영(방법은 에이전트가)",
         "all_image": "전부 반영 + 배경 그림(이미지 생성)"}
ALL_MODES = ("all", "all_image")
IMAGE_ROUTES = ("codex", "agy", "session")
DEFAULT_MODE = "recommend"
DECISIONS = ("옮김", "뺌")
HOWS = {"css": "CSS(theme.css)", "image": "배경 그림(이미지 생성)", "place": "숫자 상자 자리(place.number)",
        "title_emphasis": "제목 단어 강조", "palette": "색(배경 계획)", "engine": "엔진 기본값"}
MASTER = "master_design.json"
SCALE_MIN, SCALE_MAX = 1.0, 1.3


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def mode_path(run: Path) -> Path:
    return Path(run) / MODE_FILE


def load_mode(run: Path) -> str:
    try:
        m = json.loads(mode_path(run).read_text(encoding="utf-8")).get("mode")
    except (OSError, ValueError, AttributeError):
        return DEFAULT_MODE
    return m if m in MODES else DEFAULT_MODE


def save_mode(run: Path, mode: str, by: str = "dashboard") -> dict:
    if mode not in MODES:
        raise ValueError(f"반영 방식은 {', '.join(MODES)} 중 하나입니다")
    doc = {"_note": "사람 전속 기록 — run 화면 07에서 고른 레퍼런스 반영 방식. 에이전트가 대신 바꾸지 않는다.",
           "mode": mode, "by": by, "at": _now()}
    mode_path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def image_ready() -> tuple[bool, str]:
    try:
        import image_setup
        route = image_setup.chosen()
    except Exception:
        route = None
    if route in IMAGE_ROUTES:
        return True, ""
    if route == "manual":
        return False, "이미지 생성 방식이 「직접 붙여 그리기」라 배경 그림을 자동으로 그릴 수 없습니다 — 대시보드 「이미지 생성 방식」에서 codex·agy 등으로 바꾸면 쓸 수 있습니다"
    return False, "이미지 생성 방식을 아직 정하지 않았습니다 — 대시보드 「이미지 생성 방식」에서 먼저 정하세요"


def plan_images(doc: dict) -> list[str]:
    plan = (doc or {}).get("background_plan") or {}
    out = []
    for sh in (plan.get("shapes") or {}).values():
        if isinstance(sh, dict) and isinstance(sh.get("images"), dict):
            out += [str(v) for v in sh["images"].values() if v]
    return out


def _has_number_place(doc: dict) -> bool:
    plan = (doc or {}).get("background_plan") or {}
    return any(isinstance(sh, dict) and isinstance(sh.get("place"), dict) and sh["place"].get("number")
               for sh in (plan.get("shapes") or {}).values())


def _wants_number(doc: dict) -> bool:
    return any(isinstance(f, dict) and re.search(r"숫자|번호", str(f.get("what") or ""))
               for f in doc.get("reference_features") or [])


def image_mode_errors(doc: dict, run: Path) -> list[str]:
    errs = []
    imgs = plan_images(doc)
    if not imgs:
        errs.append("사람이 「전부 반영 + 배경 그림」을 골랐다 — background_plan의 모양에 images(이미지 생성으로 그린 배경 그림)가 "
                    "하나도 없다. 레퍼런스의 띠·곡선 판·숫자 상자·바탕 질감을 글자 없이 그린 배경 그림을 만들어 images에 적어라")
    for rel in imgs:
        q = Path(rel) if Path(rel).is_absolute() else Path(run) / rel
        if not q.is_file():
            errs.append(f"배경 그림 파일이 없다: {rel}")
    if _wants_number(doc) and not _has_number_place(doc):
        errs.append("레퍼런스의 숫자 상자를 목록에 적었는데 place.number(그림 속 숫자 상자 자리)가 없다 — 엔진이 단락 번호를 얹을 자리를 선언하라")
    return errs


def has_refs(run: Path) -> bool:
    run = Path(run)
    g = run / "imagedeck_refs" / "global"
    if g.is_dir() and any(p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") for p in g.iterdir()):
        return True
    try:
        items = json.loads((run / "imagedeck_refs" / "body" / "refs.json").read_text(encoding="utf-8")).get("items") or []
    except (OSError, ValueError, AttributeError):
        return False
    return any("box" in (i.get("roles") or []) for i in items if isinstance(i, dict))


def _master(run: Path) -> dict | None:
    try:
        d = json.loads((Path(run) / MASTER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def needs_redo(run: Path) -> bool:
    run = Path(run)
    mode = load_mode(run)
    if mode not in ALL_MODES:
        return False
    mp = run / MASTER
    if not mp.is_file() or (run / "master_design.none").is_file():
        return False
    if mp.stat().st_mtime < mode_path(run).stat().st_mtime:
        return True
    doc = _master(run) or {}
    feats = doc.get("reference_features")
    if not isinstance(feats, list) or not feats or any(isinstance(f, dict) and f.get("decision") != "옮김" for f in feats):
        return True
    return mode == "all_image" and bool(image_mode_errors(doc, run))


def validate_features(doc: dict, run: Path) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    feats = doc.get("reference_features")
    if feats is None:
        if has_refs(run):
            errors.append("reference_features 없음 — 레퍼런스에서 본 장식(띠·연결부·숫자 상자·제목 꾸밈·상자 모양·바탕 장식)을 "
                          "하나씩 적고 옮김/뺌을 밝혀라(프롬프트 「레퍼런스 장식 목록」)")
        return errors, warnings
    if not isinstance(feats, list) or not feats:
        return ["reference_features는 장식 항목의 배열이어야 한다(비어 있으면 안 된다)"], warnings
    mode = load_mode(run)
    for i, f in enumerate(feats, 1):
        if not isinstance(f, dict):
            errors.append(f"reference_features {i}번이 객체가 아니다")
            continue
        what = str(f.get("what") or "").strip()
        tag = f"reference_features {i}번({what or '?'})"
        if not what:
            errors.append(f"{tag}: what(무슨 장식인지) 없음")
        dec = f.get("decision")
        if dec not in DECISIONS:
            errors.append(f"{tag}: decision은 {'/'.join(DECISIONS)} 중 하나")
            continue
        if dec == "옮김":
            hows = f.get("how") if isinstance(f.get("how"), list) else [f.get("how")]
            bad = [h for h in hows if h not in HOWS]
            if bad or not hows:
                errors.append(f"{tag}: how는 {', '.join(HOWS)} 중에서(여러 개면 배열)")
        else:
            if not str(f.get("reason") or "").strip():
                errors.append(f"{tag}: 뺀 이유(reason) 없음")
            if mode in ALL_MODES:
                errors.append(f"{tag}: 사람이 「전부 반영」을 골랐다 — 뺄 수 없다. 옮기는 방법(how)을 정해 다시 짜라")
    if mode == "all_image":
        errors += image_mode_errors(doc, run)
    errors += key_message_errors(doc, run)
    import box_look
    errors += box_look.errors(doc, run)
    return errors, warnings


def _msg_dropped(run: Path) -> bool:
    try:
        import page_structure
        return page_structure.drop(Path(run))
    except Exception:
        return False


def key_message_errors(doc: dict, run: Path) -> list[str]:
    if not (has_refs(run) and _msg_dropped(run)):
        return []
    k = doc.get("key_message")
    if not isinstance(k, dict):
        return ["key_message 없음 — 06에서 부제 줄을 빼 요지가 본문의 핵심 문장 줄로 갔다. 그 줄의 자리(where)·모양(shape)·"
                "출처(from: reference 또는 new)를 적어라(프롬프트 「핵심 문장 줄」)"]
    errs = [f"key_message.{x} 없음" for x in ("where", "shape") if not str(k.get(x) or "").strip()]
    import key_message as _km
    if k.get("form") not in _km.FORMS:
        errs.append("key_message.form은 " + " · ".join(f"{a}({b['label']})" for a, b in _km.FORMS.items()) + " 중 레퍼런스에 가장 가까운 것")
    if k.get("from") not in ("reference", "new"):
        errs.append("key_message.from은 reference(레퍼런스에 있는 모양) 또는 new(새로 정한 모양)")
    elif k["from"] == "reference" and not str(k.get("pages") or "").strip():
        errs.append("key_message.pages 없음 — 레퍼런스 몇 쪽의 모양인지")
    elif k["from"] == "new" and not str(k.get("reason") or "").strip():
        errs.append("key_message.reason 없음 — 레퍼런스 모양을 쓰지 않고 새로 정한 이유")
    return errs


def key_message(run: Path) -> "dict | None":
    k = (_master(Path(run)) or {}).get("key_message")
    if not isinstance(k, dict) or not _msg_dropped(run) or not str(k.get("where") or "").strip():
        return None
    return {x: str(k.get(x) or "").strip() for x in ("form", "where", "shape", "from", "pages", "reason")}


def feature_rows(run: Path) -> list[dict]:
    doc = _master(run) or {}
    out = []
    for f in doc.get("reference_features") or []:
        if not isinstance(f, dict):
            continue
        hows = f.get("how") if isinstance(f.get("how"), list) else ([f.get("how")] if f.get("how") else [])
        out.append({"what": str(f.get("what") or ""), "pages": str(f.get("pages") or ""),
                    "decision": f.get("decision") or "", "how": [HOWS.get(h, str(h)) for h in hows],
                    "reason": str(f.get("reason") or "")})
    return out


def validate_title_emphasis(doc: dict) -> list[str]:
    te = doc.get("title_emphasis")
    if te is None:
        return []
    if not isinstance(te, dict):
        return ["title_emphasis는 객체여야 한다"]
    errs = []
    c = te.get("color")
    if c is not None and not re.fullmatch(r"#?[0-9a-fA-F]{6}", str(c)):
        errs.append("title_emphasis.color는 RRGGBB(또는 null)")
    s = te.get("scale", 1.0)
    if not isinstance(s, (int, float)) or not SCALE_MIN <= float(s) <= SCALE_MAX:
        errs.append(f"title_emphasis.scale은 {SCALE_MIN}~{SCALE_MAX}")
    if not isinstance(te.get("bold", False), bool):
        errs.append("title_emphasis.bold는 true/false")
    w = te.get("words")
    if not isinstance(w, dict) or not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in w.values()):
        errs.append('title_emphasis.words는 {"장 번호": ["단어", ...]}')
    if c is None and not te.get("bold") and float(s if isinstance(s, (int, float)) else 1) == 1.0:
        errs.append("title_emphasis: 색·굵게·크기 중 하나는 켜야 강조가 보인다")
    return errs


def load_title_emphasis(run: Path) -> dict | None:
    te = (_master(run) or {}).get("title_emphasis")
    return te if isinstance(te, dict) and not validate_title_emphasis({"title_emphasis": te}) else None


def emphasis_style(te: dict) -> str:
    parts = []
    c = te.get("color")
    if c:
        parts.append(f"color:#{str(c).lstrip('#')}")
    if te.get("bold"):
        parts.append("font-weight:900")
    s = float(te.get("scale") or 1.0)
    if s != 1.0:
        parts.append(f"font-size:{s:g}em")
    return ";".join(parts)


def title_html(title: str, n: Any, te: dict | None) -> str:
    t = str(title or "")
    words = [w for w in ((te or {}).get("words") or {}).get(str(n), []) if w and w in t]
    if not words:
        return html.escape(t)
    pat = re.compile("|".join(re.escape(w) for w in sorted(set(words), key=len, reverse=True)))
    style = emphasis_style(te)
    out, i = [], 0
    for m in pat.finditer(t):
        out.append(html.escape(t[i:m.start()]))
        out.append(f'<span class="t-em" style="{style}">{html.escape(m.group())}</span>')
        i = m.end()
    out.append(html.escape(t[i:]))
    return "".join(out)


CSS_NAMES = [
    ("맞춤 제목줄·바닥줄", ".ck-h.ck-custom · .ck-f.ck-custom — theme/chrome.html 틀 안의 이름은 에이전트가 지은 것(그 이름도 걸린다)"),
    ("제목줄", ".ck-h(제목 영역) · .ck-h .badge(단락 이름표) · .ck-h .title(제목) · .ck-h .subtitle(부제) · "
              ".ck-h .t-em(제목 강조 단어) · .ck-h .logo · 띠 위 제목줄 = .ck-h.on-band .bd-label · .bd-num · .bd-title · .bd-sub"),
    ("바닥줄", ".ck-f · .ck-f .proj(덱 이름) · .ck-f .page(쪽 번호)"),
    ("핵심 문장(06에서 부제 줄을 뺐을 때 본문 위 요지 줄)", ".slide .slide__msg"),
    ("바탕", ".slide(장) · .slide.cover · .slide.toc · .slide.divider · .inner(장 바탕) · .content(본문 자리)"),
    ("표지", ".cv-inner · .cv-label · .cv-title · .cv-rule"),
    ("키 메시지 슬라이드", ".slide.statement .inner(바탕) · .st-inner · .st-text(문장) · .st-rule(위아래 선)"),
    ("목차", ".toc-grid · .toc-item · .toc-item .num · .toc-item .tt"),
    ("상자(「템플릿·맞춤 슬라이드」의 칸)", ".compose(칸 묶음) · .cslot(칸 하나) · .cslot__tab(칸 제목) · .cp-text(칸 글) · "
     ".cp-pillar__col · .cp-pillar__n · .cp-pillar__label · .cp-pillar__line · .compose table th · td"),
]
CSS_NAMES_BLOCK = ("\n### 맞춤 테마 CSS의 칸 이름 — 이 이름만 걸린다\n"
                   "엔진 화면의 실제 이름이다. 여기 없는 이름(예: `.sec`·`.kicker`·`.sub`)으로 쓰면 아무 데도 걸리지 않고 조용히 무시된다. "
                   "07 견본을 찍은 뒤 엔진이 줄마다 실제로 걸렸는지 검사해 화면에 알린다.\n"
                   + "".join(f"- {k}: {v}\n" for k, v in CSS_NAMES))

_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_CSS_RULE = re.compile(r"([^{}@]+)\{[^{}]*\}")
_CLASS = re.compile(r"\.([A-Za-z_][\w-]*)")
_HTML_CLASS = re.compile(r"""class\s*=\s*\\?["']([^"'{}<>]*)""")


def _classes_in(text: str) -> set[str]:
    out: set[str] = set()
    for m in _HTML_CLASS.finditer(text):
        out.update(m.group(1).split())
    return out


def _engine_vocab() -> set[str]:
    root = Path(__file__).resolve().parents[2]
    out: set[str] = set()
    for f in (root / "proposal_system" / "scripts" / "imagedeck.py", root / "app" / "render" / "compose.py",
              root / "app" / "render" / "htmlgen.py"):
        try:
            t = f.read_text(encoding="utf-8")
        except OSError:
            continue
        out |= _classes_in(t)
        out |= set(re.findall(r"\.([a-z][\w-]*)\s*[{,.:>\[ ]", t))
    for k, v in CSS_NAMES:
        out |= set(_CLASS.findall(v))
    return out


def css_report(run: Path) -> "dict | None":
    run = Path(run)
    css = run / "theme" / "theme.css"
    if not css.is_file():
        return None
    try:
        text = _CSS_COMMENT.sub("", css.read_text(encoding="utf-8"))
    except OSError:
        return None
    corpus: set[str] = set()
    for f in (run / "theme_preview" / "_sheet.html", run / "deck.html", run / "deck.images.html"):
        try:
            corpus |= _classes_in(f.read_text(encoding="utf-8"))
        except OSError:
            pass
    vocab = _engine_vocab() | corpus
    unknown, absent, n = [], [], 0
    for m in _CSS_RULE.finditer(text):
        for sel in m.group(1).split(","):
            sel = " ".join(sel.split())
            names = _CLASS.findall(re.sub(r":not\([^)]*\)", "", sel))
            if not sel or not names:
                continue
            n += 1
            miss = [c for c in names if c not in corpus]
            if not miss:
                continue
            bad = [c for c in miss if c not in vocab]
            (unknown if bad else absent).append({"sel": sel, "names": bad or miss})
    return {"checked": n, "unknown": unknown, "absent": absent}


def prompt_block(run: Path) -> str:
    mode = load_mode(run)
    head = ("\n\n### 레퍼런스 장식 목록 — 반드시 적는다\n"
            "레퍼런스(「전체 디자인」 쪽·「상자 디자인」 영역)에서 본 장식을 **하나씩** `reference_features`에 적는다. "
            "띠 모양·띠와 본문 판의 연결(곧은 선인지 곡선·둥근 판인지)·띠 왼쪽 숫자 상자·제목 글자 꾸밈(단어 색·굵기·크기)·"
            "소제목 띠(알약 모양 등)·상자 모양·바탕 장식·표지 배치를 빠짐없이 본다. 항목마다:\n"
            '`{"what": "띠 왼쪽 큰 숫자 상자", "pages": "6", "decision": "옮김", "how": ["image", "place"]}` 또는 '
            '`{"what": "...", "pages": "...", "decision": "뺌", "reason": "왜 뺐는지"}`\n'
            f"- how: {' · '.join(f'`{k}`={v}' for k, v in HOWS.items())}\n"
            "- 엔진 값(띠 색·원호)으로 안 나오는 모양(곡선 연결부·숫자 상자·바탕 장식)은 `image`(배경 그림, 이미지 생성) 또는 "
            "`css`로 옮긴다 — 「기존 슬라이드 프레임을 쓴다」는 옮긴 것이 아니다.\n"
            "- 사람은 07 화면에서 이 목록을 표로 보고, 레퍼런스와 견본을 나란히 본다.\n")
    if mode == "all_image":
        head += ("\n**⚠ 사람이 「전부 반영 + 배경 그림」을 골랐다** — 목록의 장식을 **모두 옮기고**, 배경은 **이미지 생성으로 그린다**: "
                 "레퍼런스의 띠 모양·띠와 본문 판의 연결(곡선·둥근 판)·숫자 상자 칸·바탕 질감을 캔버스 크기 그대로, **글자 없이** "
                 "(제목 자리·숫자 상자 안·본문 판은 비워) 그려 background_plan 모양의 `images`에 적는다. 그 그림에 맞춰 `header_h`·"
                 "`body_margin`·`place`(title_x, 숫자 상자가 있으면 number)를 선언한다. 그림이 없거나 숫자 상자 자리가 빠지면 엔진이 "
                 "적용하지 않고 돌려보낸다. CSS는 상자·카드 같은 세부에만 쓴다.\n")
    elif mode == "all":
        head += ("\n**⚠ 사람이 「전부 반영」을 골랐다** — 목록의 장식을 **모두 옮긴다**. `decision: \"뺌\"`이 하나라도 있으면 "
                 "엔진이 적용하지 않고 돌려보낸다. 이미지 생성이 필요한 장식은 배경 그림으로 그린다(글자 없이, 자리만 비움).\n")
    else:
        head += ("\n반영 방식: **추천** — 옮길 것은 에이전트가 고른다. 다만 뺀 것은 이유와 함께 남긴다"
                 "(사람이 보고 「전부 반영」으로 바꾸면 다시 짠다).\n")
    import box_look
    head += box_look.prompt_block(run)
    if _msg_dropped(run):
        head += ("\n### 핵심 문장 줄 — 반드시 적는다\n"
                 "06에서 부제 줄을 빼 장마다 한 줄 요지가 본문의 「핵심 문장 줄」로 갔다. 레퍼런스가 요지를 두는 **자리와 모양**을 보고 정한다. "
                 "여기 적은 자리·모양이 견본과 「맞춤 슬라이드」 프롬프트의 유일한 기준이고, `.slide__msg` CSS는 이 모양과 같아야 한다.\n"
                 '`"key_message": {"form": "below", "where": "카드 아래", "shape": "연한 바탕 위 큰 결론 글", "from": "reference", "pages": "4, 12"}` — '
                 "form은 셋 중 가장 가까운 것: `below`(카드 아래 결론) · `band`(본문 위 띠) · `big`(본문 위 큰 글자). **추천이다 — 사람이 07에서 고른다**. "
                 "레퍼런스에 그런 줄이 없어 새로 정했으면 `\"from\": \"new\"`와 `\"reason\"`(왜). 없는 모양을 옮겼다고 적지 않는다.\n"
                 "엔진이 form대로 「템플릿 슬라이드」와 그림 장의 자리(맨 위·맨 아래)를 잡는다 — CSS로 자리를 옮기지 않는다.\n")
    head += CSS_NAMES_BLOCK
    head += chrome_tpl.prompt_block()
    try:
        import page_structure
        head += page_structure.theme_block(run)
        import theme_plan
        head += theme_plan.prompt_block(run)
        import typo
        head += typo.prompt_block(run)
    except Exception:
        pass
    head += ("\n### 제목 단어 강조(선택) — 레퍼런스 제목이 핵심 단어만 다른 색·굵기·크기로 쓰면\n"
             '`"title_emphasis": {"color": "5EE6C0", "bold": true, "scale": 1.1, "words": {"6": ["청년", "지역"]}}` — '
             f"color(RRGGBB 또는 null)·bold·scale({SCALE_MIN}~{SCALE_MAX}) 중 필요한 것만 켠다. words는 장 번호마다 "
             "그 장 제목에 실제로 있는 단어(제목 글은 바꾸지 않는다 — 엔진이 띠 제목에서 그 단어만 꾸민다). "
             "강조색은 띠 바탕 위에서 읽혀야 한다.\n")
    return head


CHECK_FILE = "theme_check.json"
SELF_FILE = "theme/self_check.json"
VERDICTS = ("같음", "고침", "비슷함", "다름", "레퍼런스에 없음")


def self_check_on(run: Path) -> bool:
    try:
        return bool(json.loads((Path(run) / CHECK_FILE).read_text(encoding="utf-8")).get("on"))
    except (OSError, ValueError, AttributeError):
        return True


def save_self_check(run: Path, on: bool, by: str = "dashboard") -> dict:
    doc = {"_note": "사람 전속 기록 — run 화면 07에서 켠 「에이전트 자기 대조」. 에이전트가 대신 바꾸지 않는다.",
           "on": bool(on), "by": by, "at": _now()}
    (Path(run) / CHECK_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def preview_fresh(run: Path) -> bool:
    run = Path(run)
    meta = _mtime(run / "theme_preview" / "meta.json")
    srcs = [run / "theme" / "theme.css", run / chrome_tpl.FILE, run / MASTER, run / "design_contract.json"]
    return bool(meta) and meta >= max(_mtime(x) for x in srcs)


def self_check_rows(run: Path) -> "dict | None":
    try:
        doc = json.loads((Path(run) / SELF_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    items = [i for i in (doc.get("items") or []) if isinstance(i, dict)] if isinstance(doc, dict) else []
    if not isinstance(doc, dict):
        return None
    return {"pages": str(doc.get("reference_pages") or ""), "summary": str(doc.get("summary") or ""),
            "judge": doc.get("judge") if doc.get("judge") in ("other", "self") else "",
            "items": [{"what": str(i.get("what") or ""), "reference": str(i.get("reference") or ""),
                       "sample": str(i.get("sample") or ""),
                       "verdict": i.get("verdict") if i.get("verdict") in VERDICTS else "다름",
                       "fix": str(i.get("fix") or i.get("reason") or "")} for i in items]}


SELF_CHECK_WHY = ("「에이전트 차례」 07 「에이전트 자기 대조」(기본 켜짐) — 사람에게 보이기 전에, 고른 「전체 디자인」 쪽"
                  "(imagedeck_refs/global/)과 07 견본(theme_preview/theme_*.png)을 **나란히 보고** 다른 점을 찾는다: "
                  "제목줄 구조(이름표·번호·제목·부제의 배치와 모양) · 띠/바탕 · 상자(카드·칸 제목) · 바닥줄 · 색 자리 · "
                  "**핵심 문장 줄**(06에서 부제 줄을 뺐으면 반드시 — 견본의 「핵심 문장 줄」 표시가 있는 줄). "
                  "master_design.json에 「옮김」으로 적은 장식은 하나씩 확인한다 — 레퍼런스에 그 모양이 정말 있는가, 견본에 그렇게 나왔는가. "
                  "레퍼런스에 없는데 옮겼다고 적은 것은 「레퍼런스에 없음」이다. "
                  "판정은 **만든 쪽이 아닌 눈**이 한다: 하위 에이전트나 새 세션을 열 수 있으면 레퍼런스 그림과 견본 그림만 주고(만든 이의 설명·"
                  "master_design.json은 주지 않는다) 판정을 받아 judge를 other로, 열 수 없으면 스스로 보고 self로 적는다. "
                  "사람이 일부러 바꾼 것(키 컬러·표지 밝기·부제 줄 빼기)은 다름으로 세지 않는다. "
                  "핵심 문장의 자리와 모양은 사람이 07에서 골랐다 — 레퍼런스와 다르다고 바꾸지 말고, 고른 모양이 견본에 제대로 나왔는지만 본다. "
                  "다른 것은 theme/theme.css·theme/chrome.html·master_design.json을 고쳐 맞춘다(여러 쪽 모양을 섞지 말고 고른 쪽 기준). "
                  "결과를 theme/self_check.json에 적고 go — "
                  '{"reference_pages": "9", "judge": "other", "items": [{"what": "단락 이름표", "reference": "굵은 글자 + 작은 원 번호", '
                  '"sample": "긴 둥근 알약", "verdict": "고침", "fix": "chrome.html에 번호 원을 따로 두고 알약을 뺐다"}], '
                  '"summary": "한 줄 요약"} — verdict는 같음·고침·비슷함·다름·레퍼런스에 없음(못 고친 것은 이유와 함께 — 사람이 「고치기 / 이대로 두기」를 고른다). '
                  "다른 것이든 같은 것이든 항목마다 조각의 자리를 적는다(사람 화면이 나란히 보인다): "
                  '"ref": {"page": 12, "box": [왼쪽, 위, 너비, 높이]}, "out": {"n": 4, "box": [...]} — box는 그 그림에 대한 비율(0~1), 조금 넉넉히, '
                  'n은 견본의 장 번호. 레퍼런스 파일이 여럿이면 ref에 "file"도. go가 견본을 다시 찍는다.')


def chrome_choice(run: Path) -> "dict | None":
    try:
        import page_structure
        s = page_structure.chrome_use(Path(run))
        if s:
            return s
    except Exception:
        pass
    c = (_master(Path(run)) or {}).get("chrome_choice")
    if not isinstance(c, dict) or c.get("use") not in ("engine", "custom"):
        return None
    return {"use": c["use"], "reason": str(c.get("reason") or "")}
