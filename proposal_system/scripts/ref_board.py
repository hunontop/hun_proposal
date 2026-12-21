# -*- coding: utf-8 -*-
"""레퍼런스 장 표 — 장마다 알맞은 「만드는 방식」을 추천받고 사람이 그림으로 보고 고른다 (마찰 73, 1.12).

왜: 지금까지는 엔진에 미리 만들어 둔 틀(frame×piece 카탈로그)이 사실상 레퍼런스처럼 작용해, 장마다
그 틀에 내용을 채워 넣는 쪽으로 흘렀다. 사용자 원문(2026-12-21): 「미리 만들어둔 틀도 일종의
레퍼런스와 동등한 레벨의 레퍼런스로 생각하면서 각 장마다 적절한 방식을 추천하는 방식이 더 좋지
않겠냐」 「지금은 너무 토큰 절약에 집착하다보니 엔진에 과다하게 의존하고 있는데 결국 이미지로 만들기
전의 레퍼런스로 만드는 것이나 마찬가지」 「손으로 그린 스타일도 마음에 들었으니까 그 방식도 함께
고려」. 확인 방식은 「간단하게 html로 레이아웃을 그려서 바로 사람이 확인할 수 있는 구조」.

그래서 방식 넷을 **같은 급의 후보**로 둔다(어느 것도 기본값이 아니다):
  catalog   — 엔진에 미리 만든 틀(frame×piece)
  reference — 사람이 준 레퍼런스(PDF 쪽·그림)의 구성
  bespoke   — 이 장만을 위해 그때그때 짠다(lecture 방식)
  handdrawn — 손으로 그린 그림 스타일
레퍼런스는 단계마다 다를 수 있다 — 이 표는 **뼈대(배치) 단계**의 결정이고, 테마(07)·그림(09)은 각자
레퍼런스를 따로 받는다. 손그림처럼 그림 단계에 닿는 선택만 그림 지시문에 한 줄로 이어진다.

흐름(토큰은 세션이 쓴다, 엔진은 결정론):
  refboard --bundle → ref_board/prompt.md (장 글 + 쓸 수 있는 레퍼런스 목록 + 틀 어휘 + 스키마)
  세션이 ref_board.json 작성(장마다 후보 a·b, 각 후보에 배치 스케치 HTML)
  refboard --apply → 검사 + 06 폴더 「레퍼런스_장표.html」(후보 스케치를 16:9로 나란히)
  사람에게 채팅으로 한 번 묻는다(「추천대로」 / 「2장은 b」) → refboard --pick rec|2=b,5=a
  고른 방식·스케치가 뼈대 지시문의 그 장 아래에 실린다(다시 묶음). 고르지 않은 장은 종전대로.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
from pathlib import Path
from typing import Any

APPROACHES = {
    "catalog": "미리 만든 틀(엔진 카탈로그 frame×piece)",
    "reference": "준 레퍼런스의 구성(PDF 쪽·그림)",
    "bespoke": "이 장만을 위해 그때그때 짠다(lecture 방식)",
    "handdrawn": "손으로 그린 그림 스타일",
}
DIRNAME = "ref_board"
PROMPT_NAME = "prompt.md"
BOARD_FILE = "ref_board.json"
VIEW_NAME = "레퍼런스_장표.html"
MAX_HTML = 20000
_BAD_HTML = re.compile(r"<\s*script|javascript:|\son\w+\s*=|<\s*iframe|<\s*object|<\s*embed|https?://", re.I)


class RefBoardError(ValueError):
    pass


def board_path(run: Path) -> Path:
    return Path(run) / BOARD_FILE


def load(run: Path) -> "dict | None":
    p = board_path(run)
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RefBoardError(f"{BOARD_FILE}을 읽지 못했다: {exc}") from exc
    return doc if isinstance(doc, dict) else None


def _save(run: Path, doc: dict) -> None:
    board_path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _slides(run: Path) -> list[dict]:
    try:
        doc = json.loads((Path(run) / "storyline.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in doc.get("slides") or [] if isinstance(s, dict) and s.get("n") is not None]


def inventory(run: Path) -> list[dict]:
    """이 run에서 쓸 수 있는 레퍼런스 — [{id, path, kind, note}]. id는 ref_board.json의 ref 값이다."""
    run = Path(run)
    out: list[dict] = []
    try:
        import body_refs  # sibling, 지연 임포트
        for it in body_refs.load(run)["items"]:
            out.append({"id": f"body{it.get('id')}", "path": str(run / body_refs.BODY_DIR / it["file"]),
                        "kind": "본문 레퍼런스(" + "·".join(it.get("roles") or []) + ")",
                        "note": it.get("note") or ""})
    except Exception:
        pass
    refs = run / "imagedeck_refs"
    for sub, label in (("global", "전체 레퍼런스"), ("slides", "장별 레퍼런스")):
        base = refs / sub
        if base.is_dir():
            for f in sorted(base.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    out.append({"id": f"{sub}/{f.relative_to(base).as_posix()}", "path": str(f),
                                "kind": label, "note": ""})
    return out


def _catalog_summary() -> str:
    try:
        import sys
        render = Path(__file__).resolve().parents[2] / "app" / "render"
        if str(render) not in sys.path:
            sys.path.insert(0, str(render))
        import wireframe  # type: ignore
        return wireframe._vocab_summary()
    except Exception as exc:  # pragma: no cover - 안내 층
        return f"(틀 어휘를 읽지 못했다: {exc})"


_SCHEMA = """{
  "slides": [
    {"n": 2, "recommended": "a",
     "candidates": [
       {"key": "a", "approach": "bespoke", "ref": null,
        "why": "확률로 다음 말을 고르는 과정이 주인공 - 단계 셋을 왼쪽에서 오른쪽으로 크게",
        "layout_html": "<div style=\\"position:absolute;left:120px;top:260px;width:500px;height:520px;border:3px solid #888\\">1단계 …</div> …"},
       {"key": "b", "approach": "catalog", "ref": "flow_seq + text_block",
        "why": "엔진의 흐름 틀로도 충분하다 - 빠르고 일관된다", "layout_html": "…"}
     ]}
  ]
}"""


def build_prompt(run: Path) -> str:
    slides = _slides(run)
    if not slides:
        raise RefBoardError("storyline.json에 장이 없다 - 내용을 먼저 확정하라.")
    inv = inventory(run)
    parts = [
        "# 레퍼런스 장 표 — 장마다 만드는 방식 추천 (뼈대 단계)", "",
        "장마다 **어떤 방식으로 이 장을 만들지** 후보 둘(a·b)을 추천하라. 방식 넷은 **같은 급**이다 — "
        "엔진에 미리 만든 틀이 기본값이 아니다. 장의 내용(관계·강조·분량)과 레퍼런스의 특징을 보고 고른다.",
        "",
        "## 방식",
        *[f"- `{k}`: {v}" for k, v in APPROACHES.items()],
        "- `bespoke`는 미리 만든 틀에 기대지 않고 이 장 글에 맞춰 배치를 새로 짠다(lecture 덱처럼).",
        "- `handdrawn`은 배치를 짜되 그림은 손으로 그린 선·옅은 채색으로 간다는 뜻이다(그림 단계로 이어진다).",
        "- `reference`는 아래 목록의 레퍼런스 하나를 `ref`에 id로 적는다. `catalog`는 `ref`에 frame(+piece)를 적는다.",
        "",
        "## 규칙",
        "- 후보 둘은 될 수 있으면 **다른 방식**으로 낸다. 장마다 `recommended`에 더 나은 쪽을 적는다.",
        "- `layout_html`은 1920×1080 화면의 **배치 스케치**다: `position:absolute` 상자 몇 개, 인라인 style만, "
        "회색 선과 옅은 면. 글은 **그 장에 있는 말만** 짧게(새 내용 금지). 스크립트·외부 주소·그림 파일 금지.",
        "- 제목 줄(위 160px 정도)은 틀이 그리므로 스케치는 그 아래 본문 자리만 채운다.",
        "- `why`는 한 줄로, 내용과 레퍼런스의 어떤 특징 때문에 이 방식인지 적는다.",
        *([x] if (x := _motion_line(run)) else []),
        "",
        "## 쓸 수 있는 레퍼런스 (`reference`의 ref = id)",
        *([f"- `{r['id']}` — {r['kind']} · {r['path']}" + (f" (메모: {r['note']})" if r["note"] else "")
           for r in inv] or ["- (없다 — reference 방식은 쓰지 않는다)"]),
        "",
        "## 미리 만든 틀 어휘 (`catalog`)",
        _catalog_summary(),
        "",
        f"## 출력 — run 루트의 `{BOARD_FILE}`",
        "```json", _SCHEMA, "```",
        "",
        "## 장",
    ]
    for s in slides:
        parts.append(f"### {s.get('n')}. {s.get('title') or ''}")
        if s.get("message"):
            parts.append(f"핵심: {s['message']}")
        for b in s.get("bullets") or []:
            parts.append(f"- {b}")
        if s.get("fields"):
            parts.append("fields: " + json.dumps(s["fields"], ensure_ascii=False)[:600])
        if s.get("form_intent"):
            parts.append(f"형태 의도: {s['form_intent']}")
        parts.append("")
    return "\n".join(parts)


def _motion_line(run: Path) -> str:
    try:
        import deck_form  # sibling, 지연 임포트
        return deck_form.ref_board_line(run)
    except Exception:
        return ""


def write_prompt(run: Path) -> Path:
    out = Path(run) / DIRNAME / PROMPT_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_prompt(run), encoding="utf-8")
    return out


def validate(run: Path, doc: Any) -> "tuple[list[str], list[str]]":
    """(오류, 경고). 오류가 있으면 표를 그리지 않는다."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(doc, dict) or not isinstance(doc.get("slides"), list):
        return [f"{BOARD_FILE}에 slides 배열이 없다"], []
    known = {str(s.get("n")) for s in _slides(run)}
    inv = {r["id"] for r in inventory(run)}
    seen = set()
    for ent in doc["slides"]:
        n = str((ent or {}).get("n"))
        if n not in known:
            errors.append(f"장 {n}: storyline에 없는 장")
            continue
        if n in seen:
            errors.append(f"장 {n}: 두 번 나온다")
        seen.add(n)
        cands = ent.get("candidates") or []
        if not cands:
            errors.append(f"장 {n}: 후보가 없다")
        keys = [str(c.get("key")) for c in cands if isinstance(c, dict)]
        if ent.get("recommended") not in keys:
            warnings.append(f"장 {n}: recommended가 후보 key가 아니다 - 첫 후보를 추천으로 본다")
        for c in cands:
            k = str(c.get("key"))
            if c.get("approach") not in APPROACHES:
                errors.append(f"장 {n}{k}: approach는 {', '.join(APPROACHES)} 중 하나")
            if c.get("approach") == "reference" and str(c.get("ref")) not in inv:
                errors.append(f"장 {n}{k}: ref 「{c.get('ref')}」는 레퍼런스 목록에 없다")
            h = str(c.get("layout_html") or "")
            if not h.strip():
                errors.append(f"장 {n}{k}: layout_html(배치 스케치)이 없다")
            elif len(h) > MAX_HTML:
                errors.append(f"장 {n}{k}: layout_html이 너무 길다({len(h)}자 > {MAX_HTML})")
            elif _BAD_HTML.search(h):
                errors.append(f"장 {n}{k}: layout_html에 스크립트·이벤트·외부 주소·내장 객체가 있다")
    missing = sorted(known - seen, key=lambda x: (len(x), x))
    if missing:
        warnings.append(f"후보가 없는 장: {', '.join(missing)} - 그 장은 종전대로 뼈대가 정한다")
    return errors, warnings


def _sketch(c: dict) -> str:
    inner = ('<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;width:1920px;height:1080px;'
             'position:relative;font:28px/1.35 "Malgun Gothic",sans-serif;background:#fff;color:#333}'
             '.ttl{position:absolute;left:64px;top:40px;right:64px;height:110px;border-bottom:2px solid #ccc;'
             'color:#999;font-size:26px}</style></head><body><div class="ttl">제목 줄(틀)</div>'
             + str(c.get("layout_html") or "") + "</body></html>")
    return (f'<div class="sk"><iframe sandbox="" srcdoc="{html.escape(inner, quote=True)}" '
            'width="1920" height="1080" loading="lazy"></iframe></div>')


def render_view(run: Path, doc: dict) -> str:
    by_n = {str(s.get("n")): s for s in _slides(run)}
    chosen = {str(k): v for k, v in (doc.get("chosen") or {}).items()}
    rows = []
    for ent in sorted(doc.get("slides") or [], key=lambda e: int(str(e.get("n"))) if str(e.get("n")).isdigit() else 0):
        n = str(ent.get("n"))
        s = by_n.get(n) or {}
        rec = ent.get("recommended")
        cells = []
        for c in ent.get("candidates") or []:
            k = str(c.get("key"))
            tags = []
            if k == rec:
                tags.append('<span class="tag rec">AI 추천</span>')   # 사람이 바꿔도 이 표시는 남는다
            if chosen.get(n) == k:
                tags.append('<span class="tag pick">고름</span>')
            elif n not in chosen and k == rec:
                tags.append('<span class="tag pick">기본 선택(확정 전)</span>')
            ref = f'<div class="ref">레퍼런스: {html.escape(str(c.get("ref")))}</div>' if c.get("ref") else ""
            cells.append(f'<div class="cand"><div class="hd"><b>{html.escape(n)}{html.escape(k)}</b> · '
                         f'{html.escape(APPROACHES.get(c.get("approach"), str(c.get("approach"))))} {"".join(tags)}</div>'
                         f'{_sketch(c)}<div class="why">{html.escape(str(c.get("why") or ""))}</div>{ref}</div>')
        rows.append(f'<section><h2>{html.escape(n)}. {html.escape(str(s.get("title") or ""))}</h2>'
                    f'<p class="msg">{html.escape(str(s.get("message") or ""))}</p>'
                    f'<div class="cands">{"".join(cells)}</div></section>')
    return ("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><title>레퍼런스 장 표</title><style>"
            "body{font-family:'Malgun Gothic',sans-serif;margin:24px;background:#f6f6f4;color:#222}"
            "section{background:#fff;border:1px solid #ddd;border-radius:10px;padding:14px 18px;margin:0 0 16px}"
            "h2{font-size:18px;margin:0 0 4px}.msg{color:#666;margin:0 0 10px}"
            ".cands{display:flex;gap:16px;flex-wrap:wrap}.cand{width:500px;max-width:100%}"
            ".hd{font-size:14px;margin-bottom:6px}.tag{font-size:12px;padding:1px 8px;border-radius:9px;margin-left:4px}"
            ".rec{background:#e8f0fe;color:#1a56b8}.pick{background:#e6f4ea;color:#1e7b34}"
            ".sk{width:480px;height:270px;overflow:hidden;border:1px solid #bbb;background:#fff}"
            ".sk iframe{border:0;transform:scale(.25);transform-origin:0 0}"
            ".why{font-size:13px;margin-top:6px}.ref{font-size:12px;color:#777;word-break:break-all}"
            "</style></head><body><h1>레퍼런스 장 표 — 장마다 만드는 방식</h1>"
            "<p>방식 넷(미리 만든 틀 · 준 레퍼런스 · 그때그때 짜기 · 손그림)은 같은 급의 후보다. "
            "보고 Claude에게 채팅으로 「추천대로」 또는 「2장은 b, 5장은 a」처럼 답하면 된다. "
            "고른 방식과 스케치가 뼈대 지시문으로 간다.</p>"
            + "".join(rows) + "</body></html>")


def apply(run: Path, folder: "Path | None") -> dict:
    """검사하고 표를 그린다. 반환 {view, errors, warnings}."""
    doc = load(run)
    if doc is None:
        raise RefBoardError(f"{BOARD_FILE}이 없다 - refboard --bundle의 지시문으로 먼저 만들어라")
    errors, warnings = validate(run, doc)
    if errors:
        return {"view": None, "errors": errors, "warnings": warnings}
    out_dir = Path(folder) if folder else Path(run) / DIRNAME
    out_dir.mkdir(parents=True, exist_ok=True)
    view = out_dir / VIEW_NAME
    view.write_text(render_view(run, doc), encoding="utf-8")
    return {"view": view, "errors": [], "warnings": warnings}


def pick(run: Path, spec: str) -> dict:
    """「rec」(추천대로) · 「2=b,5=a」 · 「all=a」. 적힌 장만 바꾸고 나머지 선택은 둔다."""
    doc = load(run)
    if doc is None:
        raise RefBoardError(f"{BOARD_FILE}이 없다")
    errors, _ = validate(run, doc)
    if errors:
        raise RefBoardError("표에 오류가 있다 - refboard --apply로 먼저 고쳐라: " + errors[0])
    ents = {str(e.get("n")): e for e in doc["slides"]}
    chosen = {str(k): v for k, v in (doc.get("chosen") or {}).items()}
    spec = str(spec or "").strip()
    if spec in ("rec", "추천대로", "추천"):
        for n, e in ents.items():
            keys = [str(c.get("key")) for c in e.get("candidates") or []]
            chosen[n] = e.get("recommended") if e.get("recommended") in keys else keys[0]
    else:
        for part in re.split(r"[,\s]+", spec):
            if not part:
                continue
            n, sep, k = part.partition("=")
            if not sep:
                raise RefBoardError(f"「{part}」 - 장=후보(예: 2=b) · all=a · rec 로 적어라")
            targets = list(ents) if n == "all" else [n]
            for t in targets:
                if t not in ents:
                    raise RefBoardError(f"장 {t}: 표에 없는 장")
                keys = [str(c.get("key")) for c in ents[t].get("candidates") or []]
                if k not in keys:
                    raise RefBoardError(f"장 {t}: 후보 「{k}」가 없다(있는 것: {', '.join(keys)})")
                chosen[t] = k
    doc["chosen"] = chosen
    doc["picked_at"] = dt.datetime.now().isoformat(timespec="seconds")
    _save(run, doc)
    return chosen


def chosen_candidates(run: Path) -> dict[str, dict]:
    """{장 번호: 고른 후보}. 표가 없거나 고르지 않았으면 빈 사전."""
    try:
        doc = load(run)
    except RefBoardError:
        return {}
    if not doc:
        return {}
    ents = {str(e.get("n")): e for e in doc.get("slides") or [] if isinstance(e, dict)}
    out = {}
    for n, k in (doc.get("chosen") or {}).items():
        for c in (ents.get(str(n)) or {}).get("candidates") or []:
            if str(c.get("key")) == str(k):
                out[str(n)] = c
    return out


def skeleton_block(c: dict, inv: "dict[str, str] | None" = None) -> str:
    """뼈대 지시문의 그 장 아래에 싣는 줄."""
    ap = c.get("approach")
    lines = [f"**레퍼런스 장 표에서 사람이 고른 방식: {APPROACHES.get(ap, ap)}** — {c.get('why') or ''}"]
    if ap == "catalog":
        lines.append(f"어휘의 frame×piece로 이 스케치에 가장 가까운 조합을 고른다(사람이 적어 둔 틀: {c.get('ref') or '-'}).")
    elif ap == "reference":
        path = (inv or {}).get(str(c.get("ref")), str(c.get("ref")))
        lines.append(f"레퍼런스 {path} 를 열어 보고 배치·관계·강조 순서를 따른다(글·색·그림체는 빌리지 않는다).")
    elif ap in ("bespoke", "handdrawn"):
        lines.append("미리 만든 틀에 억지로 맞추지 말고 아래 스케치의 배치를 따른다. 어휘에 맞는 조합이 없으면 "
                     "가장 가까운 것을 고르고 catalog_gap에 선언하고 notes에 스케치와 다른 점을 적는다.")
    if ap == "handdrawn":
        lines.append("그림은 손으로 그린 선과 옅은 채색으로 간다(그림 단계에 전달된다).")
    lines += ["배치 스케치(1920×1080, 제목 줄 아래 본문 자리):", "```html", str(c.get("layout_html") or ""), "```"]
    return "\n".join(lines)


def layout_notes(run: Path) -> dict[str, str]:
    inv = {r["id"]: r["path"] for r in inventory(run)}
    return {n: skeleton_block(c, inv) for n, c in chosen_candidates(run).items()}


def image_note(run: Path, n: Any) -> "str | None":
    """그림 지시문 art_note 자리에 붙이는 한 줄(손그림·그때그때 짜기를 고른 장만)."""
    c = chosen_candidates(run).get(str(n))
    if not c:
        return None
    if c.get("approach") == "handdrawn":
        return ("레퍼런스 장 표 결정(사람 선택): 손으로 그린 그림 스타일 — 선은 손으로 그은 듯 약간 흔들리고 "
                f"채색은 옅게. {c.get('why') or ''}").strip()
    if c.get("approach") == "bespoke":
        return f"레퍼런스 장 표 결정(사람 선택): 이 장만을 위해 짠 배치 — {c.get('why') or ''}".strip()
    return None
