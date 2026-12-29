# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

PICK = "editable_pptx_pick.json"
REVIEW = "editable_pptx_review.json"
DIR = "imagedeck/editable_pptx"
CHOICES = {"edit": "고칠 수 있게", "pic": "그림 그대로"}
VERDICTS = {"ok": "이대로 쓰기", "fix": "고치기", "pic": "그림으로 두기"}
KIND = {"ai": "AI 이미지", "drawn": "맞춤 슬라이드", "html": "템플릿 슬라이드"}
STAGE = "editable_pptx_build"


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write(p: Path, doc: Any) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


_SHAS: dict = {}


def _sha(p: "Path | None") -> str:
    try:
        st = Path(p).stat() if p else None
        if st is None:
            return ""
        k = (str(p), st.st_mtime_ns, st.st_size)
        if k not in _SHAS:
            if len(_SHAS) > 4000:
                _SHAS.clear()
            _SHAS[k] = hashlib.sha1(Path(p).read_bytes()).hexdigest()[:16]
        return _SHAS[k]
    except OSError:
        return ""


def _now() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _stem(key: str) -> str:
    m = re.match(r"(\d+)(.*)", key)
    return f"{int(m[1]):02d}{m[2]}" if m else re.sub(r"[^\w-]", "_", key)


def entries(run: Path) -> list[dict]:
    import free_edit, imagedeck
    run = Path(run)
    man = _json(run / imagedeck.MANIFEST_NAME)
    if not isinstance(man, dict) or not man.get("classes_enabled"):
        return []
    story = _json(run / "storyline.json") or {}
    by_n = {str(s.get("n")): s for s in story.get("slides") or [] if isinstance(s, dict)}
    out = []
    for e in imagedeck._select_final_slides([s for s in man.get("slides") or [] if isinstance(s, dict)]):
        n, slide = str(e.get("n")), by_n.get(str(e.get("n"))) or {}
        px = e.get("expected_px") or {}
        if e.get("render") == "html" or not e.get("out_name") or e.get("image_scope") != "body" or not px.get("w") or imagedeck._closing_text_only(e, slide):
            continue
        fe = free_edit.override(run, e.get("n"))
        if fe and fe[0] == "full":
            continue
        img = fe[1] if fe else run / imagedeck.SLIDES_DIR / str(e["out_name"])
        if not img.is_file():
            continue
        kind = "ai" if fe or e.get("render") != "html_form" else ("drawn" if e.get("form_choice") == "drawn" else "html")
        out.append({"key": n + (str(e.get("variant") or "") if e.get("content_split") else ""), "n": n, "kind": kind, "image": img,
                    "w": int(px["w"]), "h": int(px["h"]), "entry": e, "slide": slide, "title": str(slide.get("title") or "")})
    return out


def native_slides(run: Path) -> list[str]:
    import imagedeck
    have = {e["n"] for e in entries(run)}
    man = _json(Path(run) / imagedeck.MANIFEST_NAME) or {}
    return [str(s.get("n")) for s in imagedeck._select_final_slides([s for s in man.get("slides") or [] if isinstance(s, dict)]) if str(s.get("n")) not in have]


def applies(run: Path) -> bool:
    try:
        return bool(entries(run))
    except Exception:
        return False


def _texts(run: Path, e: dict) -> list[str]:
    import km_draw, page_structure, slide_form
    src = Path(run) / str(e["entry"].get("drawn_file") or f"{slide_form.DRAWN_DIR}/{slide_form.drawn_name(e['n'])}")
    out = km_draw.sketch_texts(src) if e["kind"] != "html" else []
    if not out:
        def walk(v):
            if isinstance(v, str):
                if len(v.strip()) > 2:
                    out.append(" ".join(v.split()))
            elif isinstance(v, dict):
                for k, x in v.items():
                    if k not in ("art_note", "form_intent", "background_image", "image", "source", "notes"):
                        walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(e["slide"].get("fields") or {})
    msg = str(e["slide"].get("message") or "").strip()
    if msg and page_structure.drop(Path(run)) and msg not in out:
        out.insert(0, msg)
    return out


def recommend(run: Path, e: dict) -> "tuple[str, str]":
    if e["kind"] != "ai":
        return "edit", f"{KIND[e['kind']]}라 글과 칸이 그대로 도형으로 바뀜"
    t = _texts(run, e)
    nums = sum(len(re.findall(r"\d[\d,.]*", x)) for x in t)
    if nums >= 20:
        return "edit", f"숫자가 {nums}개 — 나중에 고칠 일이 많음"
    if len(t) >= 12:
        return "edit", f"글이 {len(t)}덩어리 — 나중에 고칠 일이 많음"
    return "pic", f"글이 {len(t)}덩어리로 적음 — 고칠 일이 적음"


def picks(run: Path) -> "dict[str, str] | None":
    doc = _json(Path(run) / PICK)
    return {str(k): v for k, v in (doc.get("items") or {}).items() if v in CHOICES} if isinstance(doc, dict) else None


def save_picks(run: Path, chosen: dict, by: str = "dashboard") -> dict:
    keys = [e["key"] for e in entries(run)]
    lost = [k for k in keys if (chosen or {}).get(k) not in CHOICES]
    if lost:
        raise ValueError("「고칠 수 있게 / 그림 그대로」를 고르지 않은 슬라이드: " + ", ".join(lost))
    doc = {"_note": "사람 전속 기록 — run 화면 13 「수정 가능한 PPT로 만들기」. 에이전트가 대신 고르지 않는다.",
           "items": {k: chosen[k] for k in keys}, "by": by, "at": _now()}
    _write(Path(run) / PICK, doc)
    return doc


def result(run: Path, key: str) -> "dict | None":
    doc = _json(Path(run) / DIR / f"{_stem(key)}.json")
    return doc if isinstance(doc, dict) else None


def reviews(run: Path) -> dict[str, dict]:
    doc = _json(Path(run) / REVIEW)
    return {str(k): v for k, v in (doc.get("items") or {}).items() if isinstance(v, dict)} if isinstance(doc, dict) else {}


def _override(run: Path, e: dict) -> Path:
    return Path(run) / DIR / f"{_stem(e['key'])}.html"


def _source(run: Path, e: dict) -> "Path | None":
    import slide_form
    o = _override(run, e)
    if o.is_file():
        return o
    if e["kind"] == "drawn":
        p = Path(run) / str(e["entry"].get("drawn_file") or f"{slide_form.DRAWN_DIR}/{slide_form.drawn_name(e['n'])}")
        return p if p.is_file() else None
    return Path(run) / "deck.html" if e["kind"] == "html" and (Path(run) / "deck.html").is_file() else None


def state(run: Path, e: dict) -> str:
    res, src = result(run, e["key"]), _source(run, e)
    if src is None:
        return "agent"
    img, html = _sha(e["image"]), _sha(src)
    if not res or res.get("src") != html or res.get("image") != img:
        if res and res.get("image") != img and res.get("src") == html and src == _override(run, e):
            return "agent"
        return "build"
    v = reviews(run).get(e["key"]) or {}
    if v.get("id") != res.get("id"):
        return "review"
    return {"ok": "ok", "pic": "pic", "fix": "agent"}.get(str(v.get("choice")), "review")


def targets(run: Path) -> list[dict]:
    ps = picks(run) or {}
    return [e for e in entries(run) if ps.get(e["key"]) == "edit"]


def status(run: Path) -> "str | None":
    run = Path(run)
    if not applies(run):
        return None
    if picks(run) is None:
        return "pick"
    st = [state(run, e) for e in targets(run)]
    for k in ("agent", "build", "review"):
        if k in st:
            return k
    made = _json(run / DIR / "made.json") or {}
    return "done" if (run / "deck.pptx").is_file() and made.get("key") == plan_key(run) else "ready"


def approved(run: Path) -> dict[str, dict]:
    return {e["key"]: result(run, e["key"]) for e in targets(run) if state(run, e) == "ok"}


def plan_key(run: Path) -> str:
    ok = approved(run)
    imgs = "|".join(f"{e['key']}:{_sha(e['image'])}" for e in entries(run))
    return hashlib.sha1((imgs + "#" + "|".join(f"{k}:{v.get('id')}" for k, v in sorted(ok.items()))).encode()).hexdigest()[:16]


def mark_made(run: Path) -> None:
    if picks(run) is not None:
        _write(Path(run) / DIR / "made.json", {"key": plan_key(run), "editable": sorted(approved(run)), "at": _now()})


def save_reviews(run: Path, chosen: dict, by: str = "dashboard") -> int:
    run, keep = Path(run), reviews(run)
    todo = [e for e in targets(run) if state(run, e) == "review"]
    if not todo:
        raise ValueError("지금은 정할 슬라이드가 없습니다")
    fix = 0
    for e in todo:
        c = (chosen or {}).get(e["key"]) or {}
        ch, note, res = c.get("choice"), str(c.get("note") or "").strip()[:1000], result(run, e["key"]) or {}
        if ch not in VERDICTS:
            raise ValueError(f"{e['key']}장을 아직 정하지 않았습니다")
        if ch == "ok" and res.get("error"):
            raise ValueError(f"{e['key']}장은 옮기지 못했습니다 - 「고치기」나 「그림으로 두기」를 골라 주세요")
        if ch == "fix" and not note:
            raise ValueError(f"{e['key']}장에서 고칠 곳을 한 줄 적어 주세요")
        fix += ch == "fix"
        keep[e["key"]] = {"choice": ch, "note": note, "id": res.get("id"), "at": _now()}
    _write(run / REVIEW, {"_note": "사람 전속 기록 — run 화면 13 「옮긴 결과 확인」. 에이전트가 대신 고르지 않는다.", "items": keep, "by": by, "at": _now()})
    return fix


_CROP_JS = """() => [...document.querySelectorAll('img[data-crop]')].map(e => ({box: e.dataset.crop.split(',').map(v => Math.round(+v)), cut: e.hasAttribute('data-cut')}))"""
_CROP_SET = """L => Promise.all([...document.querySelectorAll('img[data-crop]')].map((e, i) => { const [u, f, b] = L[i]; e.setAttribute('data-file', f);
  if (getComputedStyle(e).position !== 'absolute') e.style.position = 'absolute';
  if (!e.style.left) { e.style.left = b[0] + 'px'; e.style.top = b[1] + 'px'; } if (!e.style.width) { e.style.width = b[2] + 'px'; e.style.height = b[3] + 'px'; }
  return new Promise(r => { e.onload = e.onerror = r; e.src = u; }); }))"""


def _check_html(text: str) -> "str | None":
    for bad in ('src="http', "src='http", "url(http", 'url("http', "url('http", 'href="http'):
        if bad in text.lower():
            return "바깥 주소를 불러온다 — 이미지·글꼴은 이 컴퓨터의 것만 쓴다"
    if re.search(r"(?i)<img(?![^>]*data-crop)[^>]*>", text):
        return "그림은 <img data-crop=\"왼쪽,위,너비,높이\">로만 넣는다(원본 이미지에서 잘라 낸다)"
    return None


def _open(page, run: Path, e: dict, src: Path, notes: list) -> "tuple[str, bool]":
    import html_to_ppt, imagedeck
    if src == _override(run, e) or e["kind"] == "drawn":
        imagedeck._open_drawn(page, src, imagedeck._drawn_accent(run))
        crops = page.evaluate(_CROP_JS)
        if crops:
            L = []
            for i, c in enumerate(crops, 1):
                f = Path(run) / DIR / f"{_stem(e['key'])}_art{i}.png"
                if len(c["box"]) != 4 or min(c["box"][2:]) < 2:
                    raise ValueError(f"data-crop은 \"왼쪽,위,너비,높이\"(px)다: {c['box']}")
                html_to_ppt.crop_art(e["image"], tuple(c["box"]), f, cut=c["cut"])
                L.append([f.resolve().as_uri() + f"?{_sha(f)}", f.name, c["box"]])
            page.evaluate(_CROP_SET, L)
        html_to_ppt.fit_ink(page, e["image"], notes)
        return ("section" if page.query_selector("section") else ".slide" if page.query_selector(".slide") else "body"), False
    order = [str(s.get("n")) for s in (_json(Path(run) / "storyline.json") or {}).get("slides") or []]
    page.goto(src.resolve().as_uri())
    page.wait_for_load_state("networkidle")
    page.add_style_tag(content=imagedeck._BODY_ONLY_CSS + imagedeck.review_deck_css(run))
    page.evaluate(imagedeck._BODY_FIT_JS)
    page.evaluate("i => { const L=document.querySelectorAll('section.slide'); L.forEach((s,j)=>{ if(j!==i) s.style.display='none'; }); L[i].setAttribute('data-e2p','1'); }", order.index(e["n"]))
    return "[data-e2p]", True


def _plain(doc: dict) -> str:
    return "\n".join("".join(r["t"] for r in line) for i in doc["items"] if i["k"] == "text" for line in i["lines"])


def build(run: Path, only: "list[str] | None" = None, notify=print) -> dict:
    import html_to_ppt as h2p
    import km_draw
    run = Path(run)
    todo = [e for e in targets(run) if (e["key"] in only or e["n"] in only if only else state(run, e) == "build") and _source(run, e)]
    rep: dict = {"done": [], "failed": {}}
    if not todo:
        return rep
    out = run / DIR
    out.mkdir(parents=True, exist_ok=True)
    U = 12192000 / int(((_json(run / "imagedeck_manifest.json") or {}).get("export") or {}).get("w") or 1920)
    jobs = []

    def fail(e, why):
        rep["failed"][e["key"]] = why
        src = _source(run, e)
        _write(out / f"{_stem(e['key'])}.json", {"key": e["key"], "src": _sha(src), "image": _sha(e["image"]), "id": _sha(src) + _now(), "error": why, "at": _now()})
        notify(f"[옮기지 못함] {e['key']}장: {why}")

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br = p.chromium.launch()
        for e in todo:
            src, stem, notes = _source(run, e), _stem(e["key"]), []
            page = br.new_page(viewport={"width": e["w"], "height": e["h"]}, device_scale_factor=2)
            try:
                if src == _override(run, e):
                    bad = _check_html(src.read_text(encoding="utf-8"))
                    if bad and e["kind"] == "ai":
                        raise ValueError(bad)
                root, at_root = _open(page, run, e, src, notes)
                page.evaluate("document.fonts.ready")
                (page.locator(root).first if at_root else page).screenshot(path=str(out / f"{stem}_html.png"), scale="css",
                                                                         **({} if at_root else {"clip": {"x": 0, "y": 0, "width": e["w"], "height": e["h"]}}))
                doc = h2p.extract(page, lambda: _open(page, run, e, src, []), root, out, stem, at_root)
                doc["notes"] = notes + doc["notes"]
                if not any(i["k"] == "text" for i in doc["items"]):
                    raise ValueError("HTML에서 글을 찾지 못했다")
                jobs.append({"e": e, "doc": doc, "stem": stem, "w": e["w"], "h": e["h"], "vw": e["w"], "vh": e["h"], "src": _sha(src)})
            except Exception as exc:
                fail(e, f"{type(exc).__name__}: {str(exc).splitlines()[0][:200]}" if not isinstance(exc, ValueError) else str(exc))
            finally:
                page.close()
        br.close()
    if not jobs:
        return rep
    ppt_why = None if h2p.have_powerpoint() else "이 컴퓨터에 PowerPoint가 없어 글 자리를 맞춰 보지 못했다"
    if not ppt_why:
        ppt_why = h2p.calibrate(jobs, out, lambda _s: U)
    ok, shots = [], []
    for j in jobs:
        try:
            j["cnt"] = h2p.write_single(j["doc"], out, j["w"], j["h"], U, out / f"{j['stem']}.pptx")
            shots.append((out / f"{j['stem']}.pptx", out / f"{j['stem']}_pptx.png", j["w"], j["h"]))
            ok.append(j)
        except Exception as exc:
            fail(j["e"], f"PPT로 쓰지 못했다: {type(exc).__name__}: {str(exc)[:160]}")
    if ok and not ppt_why:
        ppt_why = h2p.export(shots)
    for j in ok:
        e, doc = j["e"], j["doc"]
        note = _json(out / f"{j['stem']}.note.json") if e["kind"] == "ai" or _override(run, e).is_file() else None
        want = _texts(run, e)
        _write(out / f"{j['stem']}.json", {
            "key": e["key"], "kind": e["kind"], "src": j["src"], "image": _sha(e["image"]), "id": hashlib.sha1((j["src"] + _sha(e["image"]) + _now()).encode()).hexdigest()[:16],
            "w": j["w"], "h": j["h"], "count": j["cnt"], "missing": km_draw.missing(want, _plain(doc)), "texts": len(want), "ppt": not ppt_why, "ppt_why": ppt_why,
            "notes": doc["notes"] + [str(x) for x in ((note or {}).get("diff") or []) if str(x).strip()][:6] if isinstance(note, dict) else doc["notes"],
            "fonts": sorted({h2p.face(r["font"], r["wt"])[0] for i in doc["items"] if i["k"] == "text" for ln in i["lines"] for r in ln}),
            "items": doc["items"], "bg": doc["bg"], "at": _now()})
        (out / f"{j['stem']}_ink.png").unlink(missing_ok=True)
        rep["done"].append(e["key"])
        notify(f"[옮김] {e['key']}장: 글상자 {j['cnt']['text']} · 도형 {j['cnt']['shape']} · 그림 {j['cnt']['pic']}")
    if ppt_why:
        notify(f"[주의] {ppt_why}")
    return rep


def prompt(run: Path) -> str:
    run = Path(run)
    rows = []
    for e in targets(run):
        if state(run, e) != "agent":
            continue
        v, res = reviews(run).get(e["key"]) or {}, result(run, e["key"]) or {}
        rows.append(f"\n### {e['key']}장 「{e['title']}」 ({KIND[e['kind']]}, {e['w']}x{e['h']}px)\n- 원본 이미지: {e['image']}\n- 쓸 파일: {_override(run, e)}")
        if v.get("choice") == "fix" and v.get("id") == res.get("id"):
            rows.append(f"- **사람이 고치라고 한 곳: {v.get('note')}** — 그곳만 고치고 나머지는 그대로 둔다. 지금 PPT 화면: {run / DIR / (_stem(e['key']) + '_pptx.png')}")
            if not _override(run, e).is_file():
                rows.append(f"- 이 장은 HTML로 만든 슬라이드다. {_source(run, e)} 를 쓸 파일로 복사해 거기서 고친다(원래 HTML은 고치지 않는다 — 웹 덱이 바뀐다)"
                            if e["kind"] == "drawn" else "- 이 장은 템플릿으로 만든 슬라이드다. 원본 이미지를 보고 아래 규칙대로 새로 짠다")
        rows.append("- 들어 있어야 할 글(이미지의 글이 이것과 다르면 이미지에 보이는 대로 옮기고 note에 적는다):\n" + "\n".join(f"  · {t}" for t in _texts(run, e)))
    return f"""# 이미지 → 고칠 수 있는 PPT: 같은 모양의 HTML로 옮기기

원본 이미지를 **직접 열어** 보고, 장마다 같은 모양의 HTML 한 장을 짠다. 엔진이 이 HTML을 PPT 글상자·도형으로 바꾼다.
새로 디자인하지 않는다 — 칸의 자리·크기·색·모서리·무늬를 이미지에서 재서 그대로 옮긴다.

## 규칙
- 파일 하나에 `<section class="slide">` 한 장. 크기는 이미지와 같은 px, `body{{margin:0}}`, 모든 요소는 `position:absolute`에 left·top·width·height(px).
- **칸·띠·선·배지·화살표**는 HTML 도형으로: 사각형(`border-radius`·`border`·`box-shadow` 가능), 색은 단색이나 `linear-gradient` 하나.
  사각형이 아닌 것은 `clip-path:polygon(...)`이나 단색 `<svg><path>`. 모자이크 무늬는 작은 사각형 여러 개로. 확대해서 색을 재고, 흐린 무늬도 빼지 않는다.
- **글**은 모두 글자로. 덩어리마다 요소 하나, 줄바꿈은 `<br>`, `white-space:nowrap`. 글꼴은 이 컴퓨터에 있는 비슷한 것(예: `'Gmarket Sans TTF'`, `Pretendard`).
  글 요소에 **`data-ink="왼쪽,위,오른쪽,아래"`**(이미지에서 그 글이 들어 있는 네모, px)를 적는다 — 엔진이 크기·자간·자리를 이미지의 글자에 맞춘다.
  네모에는 그 글만 들어가고 둘레는 바탕색이어야 한다(칸 테두리·아이콘이 들어가면 틀린다). 크기는 눈대중으로 비슷하게 적어 둔다.
  정렬은 `text-align`으로 적는다(가운데 정렬한 글은 center — PPT에서 고칠 때 그 정렬이 유지된다).
- **삽화·사진·아이콘**만 그림으로: `<img data-crop="왼쪽,위,너비,높이">` — 엔진이 원본 이미지에서 잘라 넣는다. 바탕이 매끈하면 `data-cut`을 더해 바탕을 비운다.
  자른 네모 안에 글이 들어가지 않게 한다(글이 두 번 보인다). 다른 `<img>`나 바깥 주소는 쓰지 않는다.
- 겹치는 차례는 HTML 순서다. 글은 맨 뒤(맨 위)에 둔다.

## 확인
1. 짠 뒤 `python proposal_system/scripts/proposal_pipeline.py editable-pptx --run {run.name} --only 장번호` 로 바꿔 본다.
2. `{DIR}/NN_pptx.png`(PowerPoint가 없으면 `NN_html.png`)를 원본 이미지와 **나란히 보고** 다른 곳을 고친다. 두세 번이면 충분하다.
3. 끝까지 다른 점은 `{DIR}/NN.note.json`에 `{{"diff": ["작은 삽화의 그림자가 옅음"]}}`처럼 쉬운 말로 적는다 — 사람 화면에 그대로 보인다.
4. 다 되면 `go --run {run.name}`. 이대로 쓸지는 사람이 13 화면에서 정한다(대신 고르지 않는다).

## 옮길 슬라이드
""" + "\n".join(rows) + "\n"


def step(run: Path, rid: str, handoff: str, py: str) -> "dict | None":
    run = Path(run)
    st = status(run)
    base = {"folder": "13"}
    if st == "build":
        return {**base, "kind": "command", "stage": STAGE, "command": f"{py} go --run {rid}",
                "why": "13에서 「고칠 수 있게」를 고른 슬라이드를 PPT 글상자·도형으로 바꿀 차례다."}
    if st == "agent":
        f = run / DIR / "prompt.md"
        ks = [e["key"] for e in targets(run) if state(run, e) == "agent"]
        return {**base, "kind": "llm", "handoff": handoff, "for_stage": "approve", "substep": "edit_agent",
                "why": f"「에이전트 차례」 수정 가능한 PPT — {', '.join(ks)}장을 원본 이미지를 보고 같은 모양의 HTML로 옮긴다.",
                "command": f"{f} 대로 {DIR}/NN.html 저장 → go --run {rid}"}
    if st == "review":
        n = sum(state(run, e) == "review" for e in targets(run))
        return {**base, "kind": "llm", "handoff": handoff, "for_stage": "approve", "awaiting_human": "editable_review",
                "why": f"「사람 차례」 PPT로 옮긴 {n}장이 원본과 같은지 사람이 13 화면에서 보고 정한다. 에이전트는 대신 고르지 않는다.",
                "command": f"run 화면 /run/{rid} 의 13에서 정하기 (실행 명령 아님)"}
    return None


def write_prompt(run: Path) -> "Path | None":
    if status(run) != "agent":
        return None
    f = Path(run) / DIR / "prompt.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(prompt(run), encoding="utf-8")
    return f


def started(run: Path) -> bool:
    run = Path(run)
    try:
        t = (run / DIR / "prompt.md").stat().st_mtime
    except OSError:
        return False
    src = [run / PICK, run / REVIEW] + [Path(e["image"]) for e in targets(run) if state(run, e) == "agent"]
    return all(t >= f.stat().st_mtime for f in src if f.is_file())


def view(run: Path) -> "dict | None":
    run = Path(run)
    st = status(run)
    if st is None:
        return None
    ps, rv, rows = picks(run), reviews(run), []
    for e in entries(run):
        rec, why = recommend(run, e)
        r = {"key": e["key"], "title": e["title"], "kind": KIND[e["kind"]], "ai": e["kind"] == "ai", "rec": rec, "why": why, "image": str(e["image"]),
             "pick": (ps or {}).get(e["key"]), "state": None}
        if r["pick"] == "edit":
            r["state"], res = state(run, e), result(run, e["key"])
            v = rv.get(e["key"]) or {}
            if res:
                stem = run / DIR / _stem(e["key"])
                png = Path(f"{stem}_pptx.png") if res.get("ppt") else Path(f"{stem}_html.png")
                r["result"] = {**{k: res.get(k) for k in ("count", "missing", "texts", "ppt", "ppt_why", "notes", "fonts", "error")},
                               "shot": str(png) if png.is_file() and not res.get("error") else None}
                if v.get("id") == res.get("id"):
                    r["choice"], r["note"] = v.get("choice"), v.get("note")
        rows.append(r)
    made = _json(run / DIR / "made.json") or {}
    fonts = sorted({f for r in rows if r["state"] == "ok" for f in (r.get("result") or {}).get("fonts") or []})
    return {"status": st, "started": st == "agent" and started(run), "rows": rows, "native": native_slides(run), "picked": ps is not None, "choices": CHOICES, "verdicts": VERDICTS, "fonts": fonts,
            "pptx": (run / "deck.pptx").is_file(), "made": made.get("editable") or [], "made_at": str(made.get("at") or "")[:16].replace("T", " ")}
