"""capture_slides — 실제 화면 캡처를 쓰는 장: 코드로 초안을 조립하고, 원하면 AI가 다시 그린다 (마찰 68).

뼈대가 실물 그림(`image_evidence`)을 정한 장을 이미지 모델에 통째로 맡기면 비슷한 **가짜 화면**이 나온다.
그래서 먼저 원본 캡처·캡션·정리 글을 브라우저로 조판해 초안을 만든다(1.6.1). 장마다 사람이 고른다(1.7):

  engine  초안을 그대로 쓴다(기본).
  ai      AI가 장 전체를 다시 그리되 캡처 자리는 비우게 하고, 원본 캡처를 그 자리에 끼운다. 끼우기 전에
          비운 판을 찾아 그 안에 맞추고, 판이 좁거나 차 있으면 그 장만 글 영역을 따로 그려 초안의 캡처 옆에 넣는다.

초안 = imagedeck/captures/engine/, AI 그림 = imagedeck/captures/ai/. 둘 다 남겨 두고 고른 것을
imagedeck/slides/<out_name>에 놓는다(수거·조립은 다른 장과 같다). 사람이 직접 넣은 그림은 덮지 않는다.
콘솔 출력 규율: cp949-안전 문자만.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ENGINE_DIR = "imagedeck/captures/engine"
AI_DIR = "imagedeck/captures/ai"
RAW_DIR = "imagedeck/captures/raw"          # AI가 그린 장 전체(캡처를 끼우기 전)
PANEL_DIR = "imagedeck/captures/panel"      # 글 영역 초안·지시문과 AI가 그린 글 영역
LEDGER = "imagedeck/captures/ledger.json"
CHOICE = "imagedeck/captures/choice.json"
OLD_LEDGER = "imagedeck/captures.json"      # 1.6.1이 쓴 기록 - 그때 만든 그림을 사람 것으로 오해하지 않게 읽는다
SLIDES_DIR = "imagedeck/slides"
MAX_PX, MIN_PX = 34, 22          # 본문 글자: 큰 것부터 들어갈 때까지 줄인다
MAX_UPSCALE = 1.5                # 작은 캡처를 이보다 키우면 글자가 뭉갠다


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, dict):
        return [x for v in value.values() for x in _strings(v)]
    if isinstance(value, list):
        return [x for v in value for x in _strings(v)]
    return []


def plan(run: Path, slide: dict, wf_slide: "dict | None", *, colors: dict, family: str,
         base: str) -> "dict | None":
    """캡처 장이면 조립 명세, 아니면 None. 판정 = 뼈대의 image_evidence(뼈대가 없으면 image_board)."""
    fields = slide.get("fields") or {}
    images: list[dict] = []
    texts: list[str] = []
    top = False
    if wf_slide is not None:
        slots = wf_slide.get("slots") or []
        if not any(s.get("piece") == "image_evidence" for s in slots):
            return None
        for s in slots:
            data = s.get("data") if isinstance(s.get("data"), dict) and s.get("data") else None
            if data is None:
                data = fields if s.get("binds") == "*" else fields.get(s.get("binds"))
            if s.get("piece") == "image_evidence":
                d = data if isinstance(data, dict) else {}
                images.append({"path": str(d.get("asset_path") or ""), "caption": str(d.get("caption") or "")})
            else:
                texts += _strings(data)
        first_image = next(i for i, s in enumerate(slots) if s.get("piece") == "image_evidence")
        right = first_image > 0
        top = wf_slide.get("frame") in ("split_h", "full", "hero_body")
    else:
        paths = [p for p in _strings(fields.get("images")) if p.lower().endswith((".png", ".jpg", ".jpeg", ".webp"))]
        if slide.get("template_id") != "image_board" or not paths:
            return None
        caps = _strings(fields.get("captions"))
        images = [{"path": p, "caption": caps[i] if i < len(caps) else ""} for i, p in enumerate(paths)]
        right = False
    if not texts:
        texts = _strings(fields.get("takeaway"))
    for im in images:
        p = Path(im["path"])
        im["path"] = str(p if p.is_absolute() else Path(run) / p) if im["path"] else ""
    seen = set(texts) | {im["caption"] for im in images}
    return {"images": images, "key": texts, "list": [b for b in _strings(slide.get("bullets")) if b not in seen],
            "side": "top" if top or len(images) > 1 else ("right" if right else "left"),
            "colors": {k: str(colors.get(k) or d).lstrip("#") for k, d in (
                ("ink_deep", "0F2438"), ("gray_text", "5C6470"), ("accent", "E8590C"), ("line", "DDE1E6"))},
            "base": base.lstrip("#"), "family": family}


def note_md(entry: dict) -> str:
    """초안을 그대로 쓰는 장의 지시문 자리에 두는 안내 - 이 장을 이미지 모델에 맡기지 않게 한다."""
    c = entry["capture"]
    return "\n".join([
        f"# 장 {entry['n']} - 실제 화면 캡처 장 (이미지 모델로 그리지 않는다)", "",
        "이 장은 원본 캡처를 그대로 써야 하므로 엔진이 코드로 조립한다. 비슷하게 그리면 가짜 화면이 된다.",
        f"결과: `{SLIDES_DIR}/{entry['out_name']}`. AI가 글과 둘레를 다시 그리게 하려면 "
        f"`imagedeck --capture-ai {entry['n']}`(캡처는 원본 그대로 들어간다). 직접 만든 그림은 `imagedeck --adopt`로 "
        "넣는다(넣은 그림은 덮지 않는다).", "",
        "## 들어가는 것",
        *[f"- 캡처: {Path(i['path']).name or '(경로 없음)'} / 캡션: {i['caption'] or '(없음)'}" for i in c["images"]],
        *[f"- 정리 글: {t}" for t in c["key"]], *[f"- 본문 글: {t}" for t in c["list"]], ""])


def _esc(text: Any) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def _html(spec: dict, W: int, H: int) -> str:
    from PIL import Image
    c = spec["colors"]
    has_text = bool(spec["key"] or spec["list"])
    side = spec["side"] != "top"
    n = len(spec["images"])
    gap, cap_h = 40, 76
    area_w = (W * .62 if has_text else W) if side else W
    area_h = H if side or not has_text else H * .64
    figs = []
    for im in spec["images"]:
        with Image.open(im["path"]) as src:
            iw, ih = src.size
        scale = min((area_w - gap * (n - 1)) / n / iw, (area_h - (cap_h if im["caption"] else 0)) / ih, MAX_UPSCALE)
        w, h = round(iw * scale), round(ih * scale)
        figs.append(f'<figure style="width:{w}px"><img src="{Path(im["path"]).resolve().as_uri()}" '
                    f'style="width:{w}px;height:{h}px">'
                    + (f'<figcaption>{_esc(im["caption"])}</figcaption>' if im["caption"] else "") + "</figure>")
    key = "".join(f'<p class="key">{_esc(t)}</p>' for t in spec["key"])
    lst = "<ul>" + "".join(f"<li>{_esc(t)}</li>" for t in spec["list"]) + "</ul>" if spec["list"] else ""
    text = f'<div class="text"><div class="in">{key}{lst}</div></div>' if has_text else ""
    figures = f'<div class="figs">{"".join(figs)}</div>'
    body = text + figures if spec["side"] == "right" else figures + text
    return f"""<!doctype html><html lang="ko"><meta charset="utf-8"><style>
*{{margin:0;padding:0;box-sizing:border-box}}
body{{width:{W}px;height:{H}px;overflow:hidden;background:#{spec['base']};color:#{c['ink_deep']};
  font-family:'{spec['family']}','Pretendard','Malgun Gothic',sans-serif;display:flex;gap:{gap}px;
  flex-direction:{'row' if side else 'column'};align-items:stretch;word-break:keep-all;overflow-wrap:anywhere}}
.figs{{flex:none;display:flex;gap:{gap}px;justify-content:center;align-items:center}}
img{{display:block;border:1px solid #{c['line']};border-radius:8px;background:#fff}}
figcaption{{margin-top:12px;font-size:20px;line-height:1.45;color:#{c['gray_text']}}}
.text{{flex:1;min-width:0;min-height:0;overflow:hidden;display:flex;align-items:center;--s:{MAX_PX}px}}
.in{{width:100%}}
.key{{font-size:calc(var(--s)*1.12);font-weight:800;line-height:1.4;padding:.1em 0 .1em .7em;
  border-left:6px solid #{c['accent']};margin-bottom:.9em}}
ul{{list-style:none}}
li{{font-size:var(--s);line-height:1.5;padding-left:1.1em;position:relative;margin-bottom:.65em}}
li:last-child,.key:last-child{{margin-bottom:0}}
li:before{{content:"";position:absolute;left:.1em;top:.58em;width:.4em;height:.4em;border-radius:50%;
  background:#{c['accent']}}}
</style><body>{body}</body></html>"""


_FIT_JS = """([max, min]) => {
  const box = document.querySelector('.text'), inner = document.querySelector('.in');
  const boxes = [...document.querySelectorAll('img')].map(i => { const q = i.getBoundingClientRect();
    return [Math.round(q.x), Math.round(q.y), Math.round(q.width), Math.round(q.height)]; });
  if (!box) return {px: null, over: false, panel: null, boxes};
  const r = box.getBoundingClientRect(), x = Math.ceil(r.x), y = Math.ceil(r.y);
  const panel = [x, y, Math.floor(r.right) - x, Math.floor(r.bottom) - y];
  let s = max;
  for (; s > min && inner.offsetHeight > box.clientHeight; s--) box.style.setProperty('--s', (s - 1) + 'px');
  return {px: s, over: inner.offsetHeight > box.clientHeight, panel, boxes};
}"""


def _read(p: Path) -> dict:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(p: Path, data: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


# --------------------------------------------------------------------------- 장별 선택

def boxes(run: Path, out_name: str) -> list[list[int]]:
    """초안에서 캡처가 놓인 자리 [[x, y, w, h]]."""
    return (_read(Path(run) / LEDGER).get(out_name) or {}).get("boxes") or []


def asked(run: Path) -> bool:
    return (Path(run) / CHOICE).is_file()


def mode(run: Path, n: Any) -> str:
    """이 장을 어떻게 쓸지: "engine"(초안 그대로, 기본) 또는 "ai"."""
    return "ai" if _read(Path(run) / CHOICE).get(str(n)) == "ai" else "engine"


def choose(run: Path, nums: list, value: str) -> None:
    data = _read(Path(run) / CHOICE)
    data.update({str(n): value for n in nums})
    _write(Path(run) / CHOICE, data)


def has_ai(run: Path, entry: dict) -> bool:
    """지금 초안과 같은 내용으로 그린 AI 그림이 있는가(글이나 캡처가 바뀌면 다시 그려야 한다)."""
    rec = _read(Path(run) / LEDGER).get(entry["out_name"]) or {}
    return bool(rec.get("spec")) and rec.get("ai_spec") == rec["spec"] \
        and (Path(run) / AI_DIR / entry["out_name"]).is_file()


# --------------------------------------------------------------------------- 초안

def draw(run: Path, entries: list[dict], rasterize: Any) -> dict:
    """캡처 장들의 초안을 만들고, 고른 그림을 slides/에 놓는다. 실패는 예외가 아니라 이유로 돌려준다.

    {"made": [새로 그린 초안], "notes": [사람에게 알릴 말]}
    """
    run = Path(run)
    rep: dict[str, list[str]] = {"made": [], "notes": []}
    ledger = _read(run / LEDGER)
    todo, ready = [], []
    for e in entries:
        spec, out = e["capture"], run / ENGINE_DIR / e["out_name"]
        gone = [i["path"] or "(경로 없음)" for i in spec["images"] if not Path(i["path"] or "?").is_file()]
        if gone:
            rep["notes"].append(f"장 {e['n']}: 캡처 파일이 없다({', '.join(gone)}) - 파일을 되돌리거나 뼈대의 경로를 고쳐라"
                                "(대신 그리지 않는다)")
            continue
        stats = [[Path(i["path"]).stat().st_mtime_ns, Path(i["path"]).stat().st_size] for i in spec["images"]]
        sig = _digest(json.dumps([4, spec, e["expected_px"], stats], ensure_ascii=False, sort_keys=True).encode())
        if out.is_file() and (ledger.get(e["out_name"]) or {}).get("spec") == sig:
            ready.append(e)
        else:
            todo.append((e, sig, out))
    if todo and not rasterize.available():
        nums = ", ".join(str(e["n"]) for e, _, _ in todo)
        rep["notes"].append(f"장 {nums}: 화면 캡처 장을 조립할 브라우저가 없다 - {rasterize.unavailable_reason()}")
        todo = []
    if todo:
        from playwright.sync_api import sync_playwright
        page_file = run / "imagedeck" / "_capture.html"      # 캡처 파일(file://)을 읽으려면 파일로 열어야 한다
        page_file.parent.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for e, sig, out in todo:
                W, H = e["expected_px"]["w"], e["expected_px"]["h"]
                try:
                    page_file.write_text(_html(e["capture"], W, H), encoding="utf-8")
                    page = browser.new_page(viewport={"width": W, "height": H})
                    page.goto(page_file.resolve().as_uri())
                    page.wait_for_load_state("networkidle")
                    page.evaluate("document.fonts.ready")
                    fit = page.evaluate(_FIT_JS, [MAX_PX, MIN_PX])
                    out.parent.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(out))
                    page.close()
                except Exception as exc:  # 손상된 캡처 등 - 그 장만 알리고 나머지는 계속한다
                    rep["notes"].append(f"장 {e['n']}: 캡처 장을 조립하지 못했다 - {type(exc).__name__}: {exc}")
                    continue
                rec = ledger.setdefault(e["out_name"], {})
                rec.update(spec=sig, text_px=fit["px"], over=fit["over"], panel=fit["panel"], boxes=fit["boxes"])
                rep["made"].append(e["out_name"])
                ready.append(e)
            browser.close()
        page_file.unlink(missing_ok=True)
        _write(run / LEDGER, ledger)
    for e in ready:
        if ledger[e["out_name"]].get("over"):
            rep["notes"].append(f"장 {e['n']}: 글이 많아 {MIN_PX}px로 줄여도 자리를 넘친다 - 캡처 옆 글을 줄이거나 장을 나눠라")
        why = place(run, e)
        if why:
            rep["notes"].append(why)
    return rep


def place(run: Path, entry: dict) -> "str | None":
    """고른 그림을 slides/에 놓는다. AI를 골랐는데 아직 없으면 자리를 비워 생산 차례로 둔다. 반환 = 알릴 말."""
    run = Path(run)
    name = entry["out_name"]
    out = run / SLIDES_DIR / name
    ledger = _read(run / LEDGER)
    rec = ledger.setdefault(name, {})
    if out.is_file():
        mine = {rec.get("placed"), (_read(run / OLD_LEDGER).get(name) or {}).get("file")}
        if _digest(out.read_bytes()) not in mine:
            return (f"장 {entry['n']}: 직접 넣은 그림({name})을 그대로 둔다 - 초안이나 AI 그림을 쓰려면 "
                    f"그 파일을 {SLIDES_DIR}/ 밖으로 옮기고 다시 묶어라")
    want_ai = mode(run, entry["n"]) == "ai"
    if want_ai and not has_ai(run, entry):
        out.unlink(missing_ok=True)      # 여기 있던 것은 이 모듈이 놓은 사본이다(원본은 captures/에 있다)
        rec.pop("placed", None)
    else:
        src = run / (AI_DIR if want_ai else ENGINE_DIR) / name
        data = src.read_bytes()
        if rec.get("placed") == _digest(data) and out.is_file():
            return None
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        rec["placed"] = _digest(data)
    _write(run / LEDGER, ledger)
    return None


# --------------------------------------------------------------------------- AI로 다시 그리기
#
# 장 전체를 맡기는 쪽이 제목 강조·캡션까지 한 장으로 어울린다(2026-12-20 사용자 결정). 다만 모델이 캡처 자리를
# 늘 지키지는 않아(같은 날 실측, 13장은 글이 캡처에 가려졌다) 실제로 비운 판을 찾아 맞춰 넣고, 판이 좁은 장만 글 영역을
# 따로 그린다 - 그 길에서는 캡처가 모델 손에 닿지 않아 가려질 수 없다.

REF_LINE = ("- Image {i} (초안 - 엔진이 조립한 것): 이 배치와 글을 바탕으로 완성도 있게 다시 그려라. 자세한 지시는 "
            "아래 「실제 화면 캡처 장」에 있다: {path}")


def panel(run: Path, out_name: str) -> "list[int] | None":
    """초안에서 글 영역의 자리 [x, y, w, h]. 글이 없는 장이면 None(다시 그릴 것이 없다)."""
    box = (_read(Path(run) / LEDGER).get(out_name) or {}).get("panel")
    return box if box and box[2] > 200 and box[3] > 100 else None


def panel_draft(run: Path, out_name: str) -> Path:
    """글 영역만 잘라 낸 초안 - 캡처가 안 보이므로 모델이 화면을 흉내낼 수 없다."""
    from PIL import Image
    x, y, w, h = panel(run, out_name)
    dest = Path(run) / PANEL_DIR / f"draft_{out_name}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(Path(run) / ENGINE_DIR / out_name) as im:
        im.convert("RGB").crop((x, y, x + w, y + h)).save(dest)
    return dest


def whole_slide(slide: dict, wf_slide: "dict | None") -> tuple[dict, "dict | None"]:
    """장 전체를 맡길 때의 장과 뼈대 - 파일 경로만 뺀다."""
    fields = {k: v for k, v in (slide.get("fields") or {}).items() if k not in ("images", "image")}
    wf = {**wf_slide, "slots": [{**s, "data": {"asset_path": "(원본 캡처 - 엔진이 넣는다)"}}
                                if s.get("piece") == "image_evidence" else s
                                for s in wf_slide.get("slots") or []]} if wf_slide else None
    return {**slide, "fields": fields}, wf


def whole_block(run: Path, entry: dict) -> str:
    """장 전체를 다시 그리는 지시문에 덧붙이는 절 - 캡처는 그리지 말고 자리를 비우게 한다."""
    c = entry["capture"]
    W, H = entry["expected_px"]["w"], entry["expected_px"]["h"]
    lines = ["", "", "## 실제 화면 캡처 장 - 초안을 다시 그린다", "",
             "첨부한 초안의 배치와 글을 유지하면서 글 영역의 표현(묶음 상자·아이콘·강조·위계·여백)을 완성도 있게 다시 그려라.",
             "글은 아래 그대로 쓴다. 빼거나 더하지 않는다. 초안의 점 목록을 그대로 베끼기보다 내용에 맞는 모양으로 바꿔라.", "",
             *[f"- 정리 글(가장 강하게): {t}" for t in c["key"]], *[f"- 본문 글: {t}" for t in c["list"]],
             *[f"- 캡션(캡처 바로 아래): {i['caption']}" for i in c["images"] if i["caption"]], "",
             "**캡처 자리는 그리지 마라.** 아래 자리는 흰색 한 판으로 비워 둔다. 완성된 뒤 엔진이 원본 캡처를 그 자리에 정확히 "
             "덮어 넣는다. 화면을 비슷하게 그리면 가짜 화면이 된다."]
    for x, y, w, h in boxes(run, entry["out_name"]):
        lines.append(f"- 자리: 왼쪽 {x}px, 위 {y}px, 너비 {w}px, 높이 {h}px (전체 {W}x{H}px 기준)")
    p = panel(run, entry["out_name"])
    if p:
        lines.append(f"- 글 영역은 왼쪽 {p[0]}px, 위 {p[1]}px부터 너비 {p[2]}px, 높이 {p[3]}px 안이다. 상자와 글이 이 밖으로 "
                     "나가면 캡처에 가려져 불합격이다.")
    return "\n".join(lines + [""])


PLATE_MIN = .8      # 비운 판이 요청한 자리의 이 비율보다 좁으면 캡처가 너무 작아진다 - 글 영역만 다시 그린다


def _plate(img: Any, box: list[int]) -> "list[int] | None":
    """모델이 실제로 비워 둔 판 [x, y, w, h] (요청한 자리 안에서). 자리 가운데부터 같은 색인 데까지 넓혀 찾는다.

    모델은 판을 요청보다 몇 % 작게 그리곤 한다 - 요청한 자리에 그대로 덮으면 캡션·상자 가장자리가 가려진다.
    """
    from PIL import Image, ImageChops, ImageFilter
    x, y, w, h = box
    part = img.crop((x, y, x + w, y + h)).filter(ImageFilter.BoxBlur(2))
    common = max(part.crop((w // 4, h // 4, w * 3 // 4, h * 3 // 4)).quantize(8).convert("RGB").getcolors(1 << 24))[1]
    r, g, b = ImageChops.difference(part, Image.new("RGB", part.size, common)).split()
    off = ImageChops.lighter(ImageChops.lighter(r, g), b).point(lambda v: 255 if v > 7 else 0)
    px = off.load()
    l, t_, r_, b_ = w * 3 // 10, h * 3 // 10, w * 7 // 10, h * 7 // 10

    def clean(points: list) -> bool:
        return sum(1 for q in points if px[q]) <= len(points) * .1
    if sum(1 for i in range(l, r_, 4) for j in range(t_, b_, 4) if px[i, j]) > ((r_ - l) // 4) * ((b_ - t_) // 4) * .05:
        return None      # 가운데부터 무엇이 그려져 있다
    grow = {"l", "t", "r", "b"}
    while grow:
        for side in sorted(grow):
            if side in "lr":
                i = l - 1 if side == "l" else r_
                ok = 0 <= i < w and clean([(i, j) for j in range(t_, b_, 3)])
                if ok:
                    l, r_ = (i, r_) if side == "l" else (l, i + 1)
            else:
                j = t_ - 1 if side == "t" else b_
                ok = 0 <= j < h and clean([(i, j) for i in range(l, r_, 3)])
                if ok:
                    t_, b_ = (j, b_) if side == "t" else (t_, j + 1)
            if not ok:
                grow.discard(side)
    return [x + l, y + t_, r_ - l, b_ - t_]


def plates(run: Path, entry: dict, picture: Path) -> "list[list[int]] | None":
    """캡처마다 넣을 판. 하나라도 너무 좁거나 차 있으면 None(침범)."""
    from PIL import Image
    with Image.open(picture) as im:
        img = im.convert("RGB")
    out = []
    for box in boxes(run, entry["out_name"]):
        got = _plate(img, box)
        if got is None or got[2] < box[2] * PLATE_MIN or got[3] < box[3] * PLATE_MIN:
            return None
        out.append(got)
    return out or None


def insert_capture(entry: dict, picture: Path, where: list[list[int]], out: Path) -> None:
    """AI가 비워 둔 판 안에 원본 캡처를 비율 그대로 맞춰 넣는다."""
    from PIL import Image, ImageDraw
    with Image.open(picture) as im:
        img = im.convert("RGB")
    line = "#" + entry["capture"]["colors"]["line"]
    for spec, (x, y, w, h) in zip(entry["capture"]["images"], where):
        with Image.open(spec["path"]) as s:
            shot = s.convert("RGB")
        k = min(w / shot.width, h / shot.height)
        size = (max(1, round(shot.width * k)), max(1, round(shot.height * k)))
        shot = shot.resize(size, Image.LANCZOS)
        ImageDraw.Draw(shot).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], 8, outline=line)
        mask = Image.new("L", size, 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], 8, fill=255)
        img.paste(shot, (x + (w - size[0]) // 2, y + (h - size[1]) // 2), mask)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.save(out, format="PNG")


def ai_slide(slide: dict, wf_slide: "dict | None") -> tuple[dict, "dict | None"]:
    """글 영역만 맡길 때의 장과 뼈대 - 캡처·캡션·파일 경로를 뺀 글만."""
    fields = {k: v for k, v in (slide.get("fields") or {}).items() if k not in ("images", "image", "captions")}
    wf = {**wf_slide, "frame": "full", "slots": [s for s in wf_slide.get("slots") or []
                                                 if s.get("piece") != "image_evidence"]} if wf_slide else None
    return {**slide, "fields": fields}, wf


def ai_block(entry: dict) -> str:
    """글 영역만 다시 그리는 지시문에 덧붙이는 절(장 전체를 그린 것이 캡처 자리를 침범했을 때)."""
    c = entry["capture"]
    return "\n".join([
        "", "", "## 실제 화면 캡처 장 - 글 영역만 다시 그린다", "",
        "이 장은 실제 화면 캡처와 글이 나란히 놓인다. 캡처와 캡션은 엔진이 옆에 붙인다. **너는 글 영역만 그린다** - "
        "위 생성 캔버스 크기가 그 글 영역 전체다. 화면·창·브라우저 같은 캡처 모양은 그리지 마라.",
        "첨부한 초안의 글을 묶음 상자·아이콘·강조·위계·여백으로 완성도 있게 다시 그려라. 점 목록을 그대로 베끼기보다 내용에 "
        "맞는 모양으로 바꾸고, 모든 글과 상자는 캔버스 안에 들어와야 한다.",
        f"바탕은 가장자리까지 #{c['base']} 한 가지 색이다(옆 캡처 영역과 이어져 보여야 한다).",
        "글은 아래 그대로 쓴다. 빼거나 더하지 않는다.", "",
        *[f"- 정리 글(가장 강하게): {t}" for t in c["key"]], *[f"- 본문 글: {t}" for t in c["list"]], ""])


def assemble(run: Path, entry: dict, drawn: Path, out: Path) -> None:
    """AI가 그린 글 영역을 초안의 글 자리에 넣어 완성본을 만든다. 크기가 다르면 예외."""
    from PIL import Image
    x, y, w, h = panel(run, entry["out_name"])
    with Image.open(Path(run) / ENGINE_DIR / entry["out_name"]) as d, Image.open(drawn) as im:
        if im.size != (w, h):
            raise ValueError(f"글 영역 크기가 다르다: {im.size} (기대 {(w, h)})")
        base, art = d.convert("RGB"), im.convert("RGB")
    # 모델이 칠한 바탕은 지정색과 몇 단계씩 달라 이어 붙인 자리가 보인다 - 캡처와 맞닿은 변의 색으로 맞춘다.
    edge = (0, 0, 2, h) if x > 0 else ((w - 2, 0, w, h) if base.width > x + w else (0, 0, w, 2))
    got = max(art.crop(edge).getcolors(1 << 24))[1]
    want = tuple(int(entry["capture"]["base"][i:i + 2], 16) for i in (0, 2, 4))
    shift = [a - b for a, b in zip(want, got)]
    if any(shift) and max(map(abs, shift)) <= 16:
        art = art.point([min(255, max(0, v + s)) for s in shift for v in range(256)])
    base.paste(art, (x, y))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    base.save(out, format="PNG")


def keep_ai(run: Path, entry: dict, picture: Path, how: str) -> None:
    """완성된 AI 그림을 보관하고 지금 쓰는 그림으로 적는다. how = whole(장 전체) | panel(글 영역만)."""
    run = Path(run)
    data = Path(picture).read_bytes()
    dest = run / AI_DIR / entry["out_name"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    ledger = _read(run / LEDGER)
    rec = ledger.setdefault(entry["out_name"], {})
    rec.update(ai_spec=rec.get("spec"), ai_how=how, placed=_digest(data))
    _write(run / LEDGER, ledger)
