# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
from pathlib import Path
from urllib.parse import quote
from typing import Any

import relation

APPROACHES = {
    "catalog": "미리 만든 틀(엔진 카탈로그 frame×piece — 그림·「맞춤 슬라이드」의 「배치 가안」)",
    "reference": "준 레퍼런스의 구성(PDF 쪽·그림)",
    "bespoke": "이 장만을 위해 그때그때 짠다(「맞춤 슬라이드」)",
}
LEGACY_APPROACH = {"handdrawn": "bespoke"}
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
    if not isinstance(doc, dict):
        return None
    for s in doc.get("slides") or []:
        for c in (s.get("candidates") or []) if isinstance(s, dict) else []:
            if isinstance(c, dict) and c.get("approach") in LEGACY_APPROACH:
                c["approach"] = LEGACY_APPROACH[c["approach"]]
    return doc


def _save(run: Path, doc: dict) -> None:
    board_path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def _slides(run: Path) -> list[dict]:
    try:
        doc = json.loads((Path(run) / "storyline.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in doc.get("slides") or [] if isinstance(s, dict) and s.get("n") is not None]


def inventory(run: Path) -> list[dict]:
    run = Path(run)
    out: list[dict] = []
    try:
        import body_refs
        for it in body_refs.load(run)["items"]:
            roles = it.get("roles") or []
            out.append({"id": f"body{it.get('id')}", "path": str(run / body_refs.BODY_DIR / it["file"]),
                        "kind": "본문 레퍼런스(" + "·".join(body_refs.ROLE_LABEL.get(r, r) for r in roles) + ")",
                        "note": it.get("note") or "",

                        "look_only": "layout" not in roles})
    except Exception:
        pass
    refs = run / "imagedeck_refs"
    for sub, label in (("layout_pool", "「배치」 레퍼런스(장 미정 — 장마다 맞는 쪽을 찾아 짝지을 것)"),
                       ("global", "전체 레퍼런스"), ("slides", "장별 레퍼런스")):
        base = refs / sub
        if base.is_dir():
            for f in sorted(base.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    out.append({"id": f"{sub}/{f.relative_to(base).as_posix()}", "path": str(f),
                                "kind": label, "note": ""})
    try:
        import look
        for it in look.drawn_refs(run):
            sl = it.get("slides")
            out.append({"id": f"drawn/{it['file']}", "path": str(run / "drawn" / "_refs" / it["file"]),
                        "kind": "「맞춤 슬라이드 참고」(" + ("전체" if sl == "all" else "장 " + ",".join(sl or [])) + ")",
                        "note": it.get("note") or ""})
    except Exception:
        pass
    return out


def pool(run: Path) -> list[dict]:
    return [r for r in inventory(run) if r["id"].startswith("layout_pool/")]


def declined(run: Path) -> bool:
    return (Path(run) / DIRNAME / "declined").is_file()


def board_errors(run: Path) -> list[str]:
    try:
        doc = load(run)
    except RefBoardError as exc:
        return [str(exc)]
    return [f"{BOARD_FILE}에 slides가 없다"] if doc is None else validate(run, doc)[0]


def make_step(run: Path, handoff: str, rid: str, py: str) -> "dict | None":
    run = Path(run)
    if declined(run):
        return None
    made = board_path(run).is_file()
    pages = pool(run)
    bad = board_errors(run) if made else []
    if made and not bad or not made and not pages:
        return None
    prompt = run / DIRNAME / PROMPT_NAME
    if not prompt.is_file():
        write_prompt(run)
    why = (f"배정표를 고쳐야 한다: {'; '.join(bad[:4])}" if made else
           f"사람이 「배치」로 확정한 레퍼런스 {len(pages)}쪽을 어느 슬라이드에 쓸지 후보를 낸다")
    return {"kind": "llm", "for_stage": "wireframe_apply", "substep": "ref_board_make", "handoff": handoff,
            "why": f"「에이전트 차례」 06 「레퍼런스 배정표」 — {why}. 고르는 것은 사람이 한다.",
            "command": f"{prompt} 대로 {board_path(run)} 저장 → {py} refboard --apply --run {rid} → {py} go --run {rid}"}


def leftover_block(run: Path) -> str:
    pages = pool(run)
    if not pages or chosen_candidates(run):
        return ""
    return "\n".join(["## 사람이 확정한 「배치」 레퍼런스", "장마다 내용이 맞는 쪽이 있으면 열어 보고 배치·관계·강조 순서를 따른다(글·색·화풍은 빌리지 않는다). "
                      "따른 장은 notes에 몇 쪽을 어떻게 따랐는지 적는다.", *[f"- {r['path']}" for r in pages]])


def _look_only_block(inv: list[dict]) -> list[str]:
    lo = [r for r in inv if r.get("look_only")]
    if not lo:
        return []
    return ["", "참고만(배치 후보 아님 — `ref`에 적지 말 것): 아래는 「이미지 화풍」·상자 조각이라 배치를 빌리지 않는다. "
            "그림 단계가 선·질감·상자 모양으로 쓴다.",
            *[f"- {r['kind']}" + (f" — {r['note']}" if r["note"] else "") for r in lo]]


def pending_refs_warning(run: Path) -> str:
    try:
        import ref_table
        w = ref_table.waiting(Path(run), ["layout"])
    except Exception:
        w = None
    if not w:
        return ""
    return ("레퍼런스 표의 06 구성 칸이 아직 확정 전이다 - 지금 묶으면 장 표에 레퍼런스 후보가 빠진다. "
            + ("에이전트가 먼저 올린 파일의 쓰임새를 ref_suggest.json에 추천하고, " if w == "suggest" else "")
            + "사람이 run 화면 「레퍼런스」 표에서 확정한 뒤 다시 refboard --bundle 하라.")


def _slide_form_block(run: Path) -> list[str]:
    try:
        import slide_form
        eff = slide_form.effective_map(run)
    except Exception:
        return []
    if not eff:
        return []
    lines = ["## 장별 그리는 방식 — 사람이 이미 정했다(run 화면, 바꾸지 말 것)",
             "- 1.32: HTML 조판 장인데 레퍼런스 배치가 엔진 틀 어휘로 나오지 않으면(예: 가운데 원을 네 칸이 둘러쌈) "
             "`bespoke` + `ref`(그 레퍼런스 id)를 **추천 a**로 낸다 — 사람이 고르면 그 장은 「맞춤 슬라이드」로 바뀌어 레퍼런스 배치를 따른다. "
             "`why`에 「엔진 틀로는 ○○밖에 안 된다」를 한 줄로 적는다.",
             "- 엔진 틀(`catalog`)은 최종 장이 아니라 그림·「맞춤 슬라이드」의 **「배치 가안」**이다 — 본문 장의 추천 a는 "
             "`bespoke`(「맞춤 슬라이드」)나 레퍼런스를 따르는 후보로 내고, `catalog`는 b(「배치 가안」 대안)로만. 그림 장은 엔진 틀 배치가 그림의 「배치 가안」으로 넘어간다.",
             "- 그 밖에는 이 결정과 어긋나는 방식을 후보로 내지 않는다: HTML 조판 장 → `catalog`(또는 같은 틀의 `reference`) · "
             "「맞춤 슬라이드」 → `bespoke`(또는 `reference`) · 그림 장 → 배치는 아무 방식이나, 그림은 그림 단계가 그린다.",
             "- 이 표는 화풍을 정하지 않는다 — 그림 장의 화풍은 그림 단계가 정한다(「이미지 화풍」 레퍼런스가 있으면 그것).",
             *[f"- {n}장: {slide_form.label(v)}" for n, v in sorted(eff.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0)],
             ""]
    return lines


def _catalog_summary() -> str:
    try:
        import sys
        render = Path(__file__).resolve().parents[2] / "app" / "render"
        if str(render) not in sys.path:
            sys.path.insert(0, str(render))
        import wireframe
        return wireframe._vocab_summary()
    except Exception as exc:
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
        "# 레퍼런스 장 표 — 장마다 만드는 방식 추천 (「슬라이드 배치」 단계)", "",
        "장마다 **어떤 방식으로 이 장을 만들지** 후보 둘(a·b)을 추천하라. 방식 셋은 **같은 급**이다 — "
        "엔진에 미리 만든 틀이 기본값이 아니다. 장의 내용(관계·강조·분량)과 레퍼런스의 특징을 보고 고른다.",
        "",
        "## 방식",
        *[f"- `{k}`: {v}" for k, v in APPROACHES.items()],
        "- `bespoke`는 미리 만든 틀에 기대지 않고 이 장 글에 맞춰 배치를 새로 짠다.",
        "- 이 표는 **배치**만 정한다. 화풍(손그림·사진풍 같은 「이미지 화풍」)은 여기서 정하지 않는다.",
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
        *_slide_form_block(run),
        *relation.board_block(run),
        "## 쓸 수 있는 레퍼런스 (`reference`의 ref = id)",
        *([f"- `{r['id']}` — {r['kind']} · {r['path']}" + (f" (메모: {r['note']})" if r["note"] else "")
           for r in inv if not r.get("look_only")] or ["- (없다 — reference 방식은 쓰지 않는다)"]),
        *_look_only_block(inv),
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
    try:
        import page_structure
        sb = page_structure.board_block(run)
    except Exception:
        sb = ""
    if sb:
        parts.append(sb)
    return "\n".join(parts)


def _motion_line(run: Path) -> str:
    try:
        import deck_form
        return deck_form.ref_board_line(run)
    except Exception:
        return ""


def write_prompt(run: Path) -> Path:
    out = Path(run) / DIRNAME / PROMPT_NAME
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build_prompt(run), encoding="utf-8")
    return out


def validate(run: Path, doc: Any) -> "tuple[list[str], list[str]]":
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
            if c.get("approach") in ("reference", "bespoke") and c.get("ref") and str(c.get("ref")) not in inv \
                    or c.get("approach") == "reference" and not c.get("ref"):
                errors.append(f"장 {n}{k}: ref 「{c.get('ref')}」는 레퍼런스 목록에 없다")
            h = str(c.get("layout_html") or "")
            if not h.strip():
                errors.append(f"장 {n}{k}: layout_html(배치 스케치)이 없다")
            elif len(h) > MAX_HTML:
                errors.append(f"장 {n}{k}: layout_html이 너무 길다({len(h)}자 > {MAX_HTML})")
            elif _BAD_HTML.search(h):
                errors.append(f"장 {n}{k}: layout_html에 스크립트·이벤트·외부 주소·내장 객체가 있다")
    errors += relation.board_problems(run, doc, Path(run) / DIRNAME / PROMPT_NAME)
    missing = sorted(known - seen, key=lambda x: (len(x), x))
    if missing:
        warnings.append(f"후보가 없는 장: {', '.join(missing)} - 그 장은 종전대로 「슬라이드 배치」가 정한다")
    return errors, warnings


def sketch_doc(c: dict) -> str:
    return ('<!doctype html><html><head><meta charset="utf-8"><style>body{margin:0;width:1920px;height:1080px;'
            'position:relative;font:28px/1.35 "Malgun Gothic",sans-serif;background:#fff;color:#333}'
            '.ttl{position:absolute;left:64px;top:40px;right:64px;height:110px;border-bottom:2px solid #ccc;'
            'color:#999;font-size:26px}</style></head><body><div class="ttl">제목 줄(틀)</div>'
            + str(c.get("layout_html") or "") + "</body></html>")


def _sketch(c: dict) -> str:
    return (f'<div class="sk"><iframe sandbox="" srcdoc="{html.escape(sketch_doc(c), quote=True)}" '
            'width="1920" height="1080" loading="lazy"></iframe></div>')


_PAGE_RE = re.compile(r"_p0*(\d+)\.[A-Za-z0-9]+$")


def _frame_labels() -> dict[str, str]:
    try:
        d = json.loads((Path(__file__).resolve().parents[2] / "packs" / "core" / "frames.json").read_text(encoding="utf-8"))
        items = d.get("frames", d) if isinstance(d, dict) else d
        return {str(f.get("id")): str(f.get("label")) for f in items if isinstance(f, dict) and f.get("label")}
    except Exception:
        return {}


def ref_name(ref: Any) -> str:
    r = str(ref or "")
    m = _PAGE_RE.search(r)
    if m:
        return f"레퍼런스 {int(m.group(1))}쪽"
    return "레퍼런스 " + Path(r).stem if r else "레퍼런스"


def screen_label(c: dict, frames: "dict[str, str] | None" = None) -> str:
    ap, ref = c.get("approach"), c.get("ref")
    if ap == "reference":
        return ref_name(ref)
    if ap == "catalog":
        frames = _frame_labels() if frames is None else frames
        fid = re.split(r"[\s+×x*]+", str(ref or "").strip())[0] if ref else ""
        return "엔진 틀 · " + frames[fid] if fid in frames else "엔진 틀"
    if ap == "bespoke":
        return "새로 짜기" + (f" · {ref_name(ref)} 배치를 따름" if ref else "")
    return str(ap or "")


def ref_path(run: Path, c: dict) -> "str | None":
    if not c.get("ref") or c.get("approach") not in ("reference", "bespoke"):
        return None
    p = {r["id"]: r["path"] for r in inventory(run)}.get(str(c["ref"]))
    return p if p and Path(p).is_file() else None


def render_view(run: Path, doc: dict, out_dir: "Path | None" = None) -> str:
    by_n = {str(s.get("n")): s for s in _slides(run)}
    frames = _frame_labels()
    base = Path(out_dir) if out_dir else Path(run) / DIRNAME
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
                tags.append('<span class="tag rec">AI 추천</span>')
            if chosen.get(n) == k:
                tags.append('<span class="tag pick">고름</span>')
            elif n not in chosen and k == rec:
                tags.append('<span class="tag pick">기본 선택(확정 전)</span>')
            rp = ref_path(run, c)
            img = ""
            if rp:
                try:
                    rel = os.path.relpath(rp, base).replace(os.sep, "/")
                    img = f'<div class="refimg"><img src="{html.escape(quote(rel))}" alt="{html.escape(ref_name(c.get("ref")))}"></div>'
                except ValueError:
                    img = ""
            cells.append(f'<div class="cand"><div class="hd"><b>{html.escape(n)}{html.escape(k)}</b> · '
                         f'{html.escape(screen_label(c, frames))} {"".join(tags)}</div>'
                         f'<div class="pair">{img}{_sketch(c)}</div><div class="why">{html.escape(str(c.get("why") or ""))}</div></div>')
        rows.append(f'<section><h2>{html.escape(n)}. {html.escape(str(s.get("title") or ""))}</h2>'
                    f'<p class="msg">{html.escape(str(s.get("message") or ""))}</p>'
                    f'<div class="cands">{"".join(cells)}</div></section>')
    return ("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><title>레퍼런스 장 표</title><style>"
            "body{font-family:'Malgun Gothic',sans-serif;margin:24px;background:#f6f6f4;color:#222}"
            "section{background:#fff;border:1px solid #ddd;border-radius:10px;padding:14px 18px;margin:0 0 16px}"
            "h2{font-size:18px;margin:0 0 4px}.msg{color:#666;margin:0 0 10px}"
            ".cands{display:flex;gap:16px;flex-wrap:wrap}.cand{max-width:100%}.pair{display:flex;gap:8px}"
            ".refimg{width:480px;height:270px;border:1px solid #bbb;background:#fff;display:flex;align-items:center;justify-content:center}"
            ".refimg img{max-width:100%;max-height:100%}"
            ".hd{font-size:14px;margin-bottom:6px}.tag{font-size:12px;padding:1px 8px;border-radius:9px;margin-left:4px}"
            ".rec{background:#e8f0fe;color:#1a56b8}.pick{background:#e6f4ea;color:#1e7b34}"
            ".sk{width:480px;height:270px;overflow:hidden;border:1px solid #bbb;background:#fff}"
            ".sk iframe{border:0;transform:scale(.25);transform-origin:0 0}"
            ".why{font-size:13px;margin-top:6px;max-width:980px}"
            "</style></head><body><h1>레퍼런스 장 표 — 장마다 만드는 방식</h1>"
            "<p>장마다 배치 후보 둘 — 엔진 틀 · 레퍼런스 쪽 · 새로 짜기는 같은 급의 후보다. 레퍼런스 쪽 후보는 왼쪽이 실물, 오른쪽이 그 배치를 옮긴 스케치다. "
            "고르기는 run 화면 06 「슬라이드별 제작 방식」 표의 「② 배치」 칸에서 한다(채팅으로 「추천대로」·「2장은 b」라고 해도 된다). "
            "고른 배치와 스케치가 「슬라이드 배치」 프롬프트로 간다.</p>"
            + "".join(rows) + "</body></html>")


def apply(run: Path, folder: "Path | None") -> dict:
    doc = load(run)
    if doc is None:
        raise RefBoardError(f"{BOARD_FILE}이 없다 - refboard --bundle의 프롬프트로 먼저 만들어라")
    errors, warnings = validate(run, doc)
    if errors:
        return {"view": None, "errors": errors, "warnings": warnings}
    out_dir = Path(folder) if folder else Path(run) / DIRNAME
    out_dir.mkdir(parents=True, exist_ok=True)
    view = out_dir / VIEW_NAME
    view.write_text(render_view(run, doc, out_dir), encoding="utf-8")
    return {"view": view, "errors": [], "warnings": warnings}


def pick(run: Path, spec: str) -> dict:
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


def sync_slide_form(run: Path, by: str = "ref_board") -> list[str]:
    try:
        import slide_form
    except Exception:
        return []
    if slide_form.load(run) is None:
        rec = {r["n"]: r["recommended"] for r in (slide_form.view(run) or {"rows": []})["rows"]}
        if rec:
            slide_form.record(run, rec, by=by)
    eff = slide_form.effective_map(run)
    allow = (slide_form.view(run) or {}).get("allow") or {}
    if not allow.get("drawn"):
        return []
    picks = {}
    for n, c in chosen_candidates(run).items():
        cur = eff.get(str(n)) or {}
        if c.get("approach") == "bespoke" and cur.get("draw") == "html":
            picks[str(n)] = {"draw": "drawn", "motion": bool(cur.get("motion"))}
    if picks:
        slide_form.record(run, picks, by=by)
    return sorted(picks, key=lambda x: int(x) if x.isdigit() else 0)


def chosen_candidates(run: Path) -> dict[str, dict]:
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
    ap = c.get("approach")
    lines = [f"**레퍼런스 장 표에서 사람이 고른 방식: {APPROACHES.get(ap, ap)}** — {c.get('why') or ''}"]
    if ap == "catalog":
        lines.append(f"어휘의 frame×piece로 이 스케치에 가장 가까운 조합을 고른다(사람이 적어 둔 틀: {c.get('ref') or '-'}).")
    elif ap == "reference":
        path = (inv or {}).get(str(c.get("ref")), str(c.get("ref")))
        lines.append(f"레퍼런스 {path} 를 열어 보고 배치·관계·강조 순서를 따른다(글·색·「이미지 화풍」은 빌리지 않는다).")
    elif ap == "bespoke":
        lines.append("미리 만든 틀에 억지로 맞추지 말고 아래 스케치의 배치를 따른다. 어휘에 맞는 조합이 없으면 "
                     "가장 가까운 것을 고르고 catalog_gap에 선언하고 notes에 스케치와 다른 점을 적는다.")
        if c.get("ref"):
            path = (inv or {}).get(str(c.get("ref")), str(c.get("ref")))
            lines.append(f"이 장은 「맞춤 슬라이드」로 짠다 — 레퍼런스 {path} 의 배치·관계·강조 순서를 따른다(글·색은 빌리지 않는다).")
    lines += ["배치 스케치(1920×1080, 제목 줄 아래 본문 자리):", "```html", str(c.get("layout_html") or ""), "```"]
    return "\n".join(lines)


def layout_notes(run: Path) -> dict[str, str]:
    inv = {r["id"]: r["path"] for r in inventory(run)}
    return {n: skeleton_block(c, inv) for n, c in chosen_candidates(run).items()}


def image_note(run: Path, n: Any) -> "str | None":
    c = chosen_candidates(run).get(str(n))
    if not c:
        return None
    if c.get("approach") == "bespoke":

        return "레퍼런스 장 표 결정(사람 선택): 이 장만을 위해 짠 배치 — 「배치 가안」의 자리를 그대로 따른다"
    return None
