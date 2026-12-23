"""background_plan — 「이 덱에 필요한 배경」 계획·검증·그리기 (1.5, 마찰 50·63·64).

07 테마 확정에서 내용 특징과 레퍼런스의 **규칙**(무엇이 바뀔 때 색이 바뀌는가)을 맞춰 보고 배경을
필요한 만큼만 만든다. 배경 = 모양(shape, 장의 역할이 정함) x 색(palette, 단락이 정함).

  master_design.json의 background_plan  --(validate)-->  chrome_contract.background_plan
  attach(slides, skin)   장마다 배경 하나를 붙인다(slide["_background"]). 계획이 없으면 원본 그대로.
  ensure_picture(...)    배경 그림 한 장(PNG)을 코드로 그린다. HTML과 PPTX가 같은 파일을 쓴다.

판단(색을 몇 개로 나눌지)은 세션이 하고, 여기서는 근거 자료를 모으고 빠진 것·어긋난 것을 잡는다.
콘솔 출력 규율: cp949-안전 문자만.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Callable

PLAN_KEY = "background_plan"
KINDS = ("band", "plain", "dark")
DECORS = ("arcs", "none")
CHANGES_WITH = ("paragraph", "role", "none", "other")
SOURCES_FILE = "sources.json"      # imagedeck_refs/ 아래 - 레퍼런스 원본 문서 기록
OVERVIEW_DIR = "_overview"         # imagedeck_refs/ 아래 - 전체 쪽 펼침(그림 프롬프트에는 안 붙는다)
ASSETS_DIR = "imagedeck/design_assets"
_TEXT_KEYS = ("ink", "ink_deep", "accent", "gray_text", "line", "line_strong")
_HEX = re.compile(r"#?[0-9A-Fa-f]{6}")


class BackgroundPlanError(Exception):
    """배경 계획을 쓸 수 없는 이유(사람 말)."""


# --------------------------------------------------------------------------- 내용 특징

def paragraphs(slides: list[dict], classes: dict[str, str]) -> list[dict]:
    """덱의 큰 단락 [{name, ns}]. 간지가 있으면 간지로, 없으면 한 번씩만 이어 나오는 section으로 센다.

    section이 「개념·방법·개념」처럼 오가면 단락이 아니라 장의 성격이므로 한 단락으로 본다.
    표지·목차만 있는 앞머리는 단락으로 세지 않는다.
    """
    body = [s for s in slides if classes.get(str(s.get("n"))) not in ("cover", "toc")]
    if not body:
        return []
    if any(classes.get(str(s.get("n"))) == "divider" for s in body):
        out: list[dict] = []
        for s in body:
            if classes.get(str(s.get("n"))) == "divider":
                out.append({"name": str(s.get("title") or s.get("section") or ""), "ns": []})
            elif not out:
                out.append({"name": "첫 간지 앞", "ns": []})
            out[-1]["ns"].append(s.get("n"))
        return out
    runs: list[dict] = []
    for s in body:
        sec = str(s.get("section") or "")
        if not runs or runs[-1]["name"] != sec:
            runs.append({"name": sec, "ns": []})
        runs[-1]["ns"].append(s.get("n"))
    names = [r["name"] for r in runs]
    if len(runs) > 1 and all(names) and len(set(names)) == len(names) and len(runs) < len(body):
        return runs
    return [{"name": "전체", "ns": [s.get("n") for s in body]}]


def _text_len(value: Any) -> int:
    if isinstance(value, str):
        return 0 if re.search(r"\.(png|jpe?g|webp|svg)$", value.strip(), re.I) else len(value)
    if isinstance(value, dict):
        return sum(_text_len(v) for v in value.values())
    if isinstance(value, list):
        return sum(_text_len(v) for v in value)
    return 0


def _has_capture(slide: dict) -> bool:
    f = slide.get("fields") or {}
    return (bool(f.get("images") or f.get("image")) or slide.get("template_id") == "image_board"
            or slide.get("deck_class") == "evidence")


def content_block(slides: list[dict], classes: dict[str, str], wireframe: "dict | None") -> str:
    """장마다 이미 정해진 값을 한 표로 - 배경을 나눌 근거(새로 판단하지 않는다)."""
    wf = {str(w.get("slide_id")): w for w in (wireframe or {}).get("slides") or []}
    paras = paragraphs(slides, classes)
    lines = ["### (6) 내용 특징 - 장마다 이미 정해진 값", "",
             f"- 장 {len(slides)}개 · 단락 {len(paras)}개"
             + (" (간지로 셈)" if "divider" in classes.values() else " (간지가 없어 section으로 셈)")]
    lines += [f"  - 단락 {i}: {p['name']} = {fmt_slides(p['ns'])}장" for i, p in enumerate(paras, 1)]
    lines += ["", "| 장 | 구간 | 장 종류 | 메시지 유형 | 읽는 방식 | 캡처 | 글자 수 | 제목 |",
              "|---|---|---|---|---|---|---|---|"]
    for s in slides:
        w = wf.get(str(s.get("n"))) or {}
        chars = len(str(s.get("message") or "")) + _text_len(s.get("bullets")) + _text_len(s.get("fields"))
        cells = [s.get("n"), s.get("section") or "", classes.get(str(s.get("n")), ""),
                 w.get("message_type") or "", (w.get("flow") or {}).get("kind") or "",
                 "있음" if _has_capture(s) else "", chars, s.get("title") or ""]
        lines.append("| " + " | ".join(str(c).replace("|", "/").replace("\n", " ") for c in cells) + " |")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 레퍼런스 원본 문서

def _pymupdf():
    try:
        import pymupdf  # type: ignore
    except ImportError:
        try:
            import fitz as pymupdf  # type: ignore
        except ImportError:
            raise BackgroundPlanError("PDF를 펼쳐 볼 pymupdf가 없다. 설치: pip install pymupdf")
    return pymupdf


def load_sources(run: Path) -> list[dict]:
    try:
        data = json.loads((Path(run) / "imagedeck_refs" / SOURCES_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [s for s in data if isinstance(s, dict) and s.get("pdf")] if isinstance(data, list) else []


def register_source(run: Path, pdf: "str | Path", pages: "list[int] | None" = None) -> None:
    """레퍼런스 원본 문서를 기록한다 - 몇 쪽만 들였어도 규칙은 문서 전체를 보고 찾기 위해서다."""
    src = Path(pdf).resolve()
    if not src.is_file():
        raise BackgroundPlanError(f"PDF 없음: {pdf}")
    items = load_sources(run)
    hit = next((s for s in items if s["pdf"] == str(src)), None)
    if hit is None:
        hit = {"pdf": str(src), "pages": []}
        items.append(hit)
    hit["pages"] = sorted(set(hit.get("pages") or []) | set(pages or []))
    d = Path(run) / "imagedeck_refs"
    d.mkdir(parents=True, exist_ok=True)
    (d / SOURCES_FILE).write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _trim_margin(img):
    """1.34(마찰 129): 쪽 둘레의 흰 여백을 잘라 낸다 — 여백이 있는 PDF는 맨 위 줄이 여백이라 띠 색이 흰색으로 재졌다."""
    g = img.convert("L").point(lambda v: 255 if v < 245 else 0)
    box = g.getbbox()
    if not box:
        return img
    x0, y0, x1, y1 = box
    w, h = img.size
    if (x1 - x0) < w * .5 or (y1 - y0) < h * .5:   # 내용이 너무 작으면(빈 쪽 등) 자르지 않는다
        return img
    return img.crop(box)


def _strip_colors(img) -> "list[str] | None":
    """쪽 맨 위 띠의 왼쪽·오른쪽 색. 위쪽이 바로 아래 바탕과 거의 같으면 띠가 없는 것으로 본다.
    흰 여백은 먼저 잘라 내고 잰다(1.34 마찰 129)."""
    img = _trim_margin(img)
    w, h = img.size

    def common(x0, x1, y0, y1):
        # 글자(소수 픽셀)에 흔들리지 않게 가장 흔한 색을 쓴다.
        crop = img.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1))).quantize(8).convert("RGB")
        return max(crop.getcolors(1 << 20))[1]
    left, right = common(0, .15, .015, .11), common(.85, 1, .015, .11)
    # 왼쪽이나 오른쪽 한쪽에서라도 바로 아래와 색이 갈리면 띠다(사진이 한쪽에 붙은 쪽이 있다).
    edges = ((left, common(0, .15, .14, .18)), (right, common(.85, 1, .14, .18)))
    if all(max(abs(a - b) for a, b in zip(top, below)) < 40 for top, below in edges):
        return None
    return ["%02X%02X%02X" % left, "%02X%02X%02X" % right]


def reference_overview(run: Path) -> list[dict]:
    """원본 문서마다 전체 쪽을 쪽 번호와 함께 펼친 그림 + 쪽별 제목 띠 색 실측(원본이 그대로면 재사용)."""
    sources = load_sources(run)
    if not sources:
        return []
    import io
    pymupdf = _pymupdf()
    from PIL import Image, ImageDraw, ImageFont
    try:
        font = ImageFont.load_default(18)
    except TypeError:   # Pillow 10.1 미만
        font = ImageFont.load_default()
    out_dir = Path(run) / "imagedeck_refs" / OVERVIEW_DIR
    out: list[dict] = []
    for s in sources:
        src = Path(s["pdf"])
        if not src.is_file():
            out.append({"pdf": str(src), "missing": True})
            continue
        st = src.stat()
        tag = hashlib.sha256(f"{src}|{st.st_mtime_ns}|{st.st_size}|trim1".encode()).hexdigest()[:8]   # 1.34: 재는 법이 바뀌면 다시 잰다
        meta = out_dir / f"{tag}.json"
        if meta.is_file():
            doc = json.loads(meta.read_text(encoding="utf-8"))
            if all((Path(run) / p).is_file() for p in doc["sheets"]):
                out.append(doc)
                continue
        out_dir.mkdir(parents=True, exist_ok=True)
        pdf = pymupdf.open(str(src))
        bands: list[dict] = []
        sheets: list[str] = []
        cols, rows, tw = 5, 6, 380
        try:
            th = round(tw * pdf[0].rect.height / pdf[0].rect.width)
            for start in range(0, pdf.page_count, cols * rows):
                nos = range(start, min(start + cols * rows, pdf.page_count))
                n_rows = -(-len(nos) // cols)
                sheet = Image.new("RGB", (cols * (tw + 8), n_rows * (th + 30)), "white")
                draw = ImageDraw.Draw(sheet)
                for k, i in enumerate(nos):
                    page = pdf[i]
                    zoom = tw / page.rect.width
                    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
                    im = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
                    bands.append({"page": i + 1, "band": _strip_colors(im)})
                    x, y = (k % cols) * (tw + 8), (k // cols) * (th + 30)
                    draw.text((x + 4, y + 4), f"p.{i + 1}", fill="black", font=font)
                    sheet.paste(im, (x, y + 28))
                rel = f"imagedeck_refs/{OVERVIEW_DIR}/{tag}_{len(sheets) + 1}.png"
                sheet.save(Path(run) / rel)
                sheets.append(rel)
            doc = {"pdf": str(src), "page_count": pdf.page_count, "sheets": sheets, "bands": bands}
        finally:
            pdf.close()
        meta.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        out.append(doc)
    return out


def reference_block(run: Path) -> str:
    lines = ["### (7) 레퍼런스 전체 - 고른 쪽이 아니라 문서 전체에서 규칙을 찾는다", ""]
    docs: list[dict] = []
    try:
        docs = reference_overview(run)
    except (BackgroundPlanError, ImportError, OSError, ValueError, RuntimeError) as exc:
        lines.append(f"- 원본 문서를 펼치지 못했다: {exc}")
    for d in docs:
        if d.get("missing"):
            lines.append(f"- 원본이 그 자리에 없다: {d['pdf']}")
            continue
        lines.append(f"- {Path(d['pdf']).name} ({d['page_count']}쪽). 전체를 펼친 그림(반드시 열어 볼 것):")
        lines += [f"  - {Path(run) / s}" for s in d["sheets"]]
        lines.append("- 쪽마다 잰 맨 위 띠 색(왼쪽 > 오른쪽, 참고값 - 그림으로 확인할 것):")
        lines.append("  " + " · ".join(
            f"p.{b['page']} " + (f"#{b['band'][0]}>#{b['band'][1]}" if b["band"] else "띠 없음")
            for b in d["bands"]))
        measured = [b["band"] for b in d["bands"] if b["band"]]
        if measured and all(set(x) <= {"FFFFFF"} for x in measured):   # 1.34(마찰 129)
            lines.append("  ⚠ 잰 띠 색이 모두 흰색이다 — 쪽 여백을 잰 것일 수 있다. 펼친 그림을 열어 실제 띠 색을 눈으로 확인하라.")
    if not docs:
        lines.append("- 원본 문서 기록이 없다. 위 (4)의 그림만 보고 적되, 문서의 일부만 봤다면 "
                     "규칙이 확실하지 않다고 적는다. 원본 PDF가 있으면 `imagedeck --master-bundle "
                     "--ref-pdf <PDF>`로 다시 만들어라 - 전체 쪽이 여기에 펼쳐진다.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- 지시문

PLAN_PROMPT = """## 배경 계획 (이 덱에 필요한 배경을 정한다)

배경 = 글자가 없는 슬라이드 바탕 한 장(제목 띠·바탕색·장식·본문 자리). 개수를 미리 정하지 않고
위 (6) 내용 특징과 (7) 레퍼런스 전체를 맞춰 보고 **필요한 만큼만** 만든다. 배경 그림은 엔진이 아래
값으로 그리므로 여기서는 그림을 만들지 않는다. `background`(전 장 공유 배경)는 함께 쓰지 않는다.

1. **레퍼런스의 규칙을 적는다.** 「청록 띠를 쓴다」에서 멈추지 말고 **무엇이 바뀔 때 색이 바뀌는지**를
   근거 쪽 번호와 함께 적는다. 띠 모양·장식·여백·상자 처리도 적는다. 글·로고·사진은 가져오지 않는다.
2. **이 덱에 대입해 결론을 쓴다.** 꼴: 「레퍼런스는 (무엇)이 바뀔 때 색을 바꾼다(쪽 번호). 이 덱은
   단락이 N개다. 그래서 …」
   - 레퍼런스가 색을 바꾸지 않으면 단락이 여럿이어도 본문 색은 하나다.
   - 덱이 한 단락이면 본문 색은 하나다. 레퍼런스가 단락마다 색을 바꾸는 문서라면, 전체로 넓힐 때 단락별
     색이 필요하다는 말을 `expansion_note`에 남긴다.
   - 색을 꼭 단락 수만큼 만들 필요는 없다. 같은 색을 다시 쓰면 그 이유를 적는다.
3. **모양(shapes)은 장의 역할이, 색(palettes)은 단락이 정한다.** 실제 배경은 「모양 x 색」으로 나온다.
   모든 장이 모양 하나와 색 하나에 정확히 한 번씩 들어가야 한다.
   - 나눌 이유가 되는 것: 장의 역할이 다르다 · 본문 자리 모양이 달라야 한다(큰 캡처) · 큰 단원이
     바뀌었다 · 레퍼런스가 그 경우에 실제로 다르게 했다.
   - 이유가 안 되는 것: 장 번호가 다르다 · 지루해 보인다 · 색을 여러 개 쓰고 싶다.
   - 다르게 할 이유를 한 줄로 못 쓰면 합친다.
4. 간지 색은 레퍼런스를 따른다. 사용자가 따로 지시한 것(예: 간지는 기존 색 유지)이 있으면 그것이 먼저다.
   간지나 표지만 다른 색을 쓰면 그 장만의 색(palettes)을 따로 둔다. 한 색 항목에 섞으면 간지의 바탕이
   본문까지 번진다.

`{master_design_name}`에 아래 키를 더한다(값은 형식 예시일 뿐이다. 결론과 색은 레퍼런스에서 정한다):

```json
"background_plan": {{
  "color_rule": {{"text": "무엇이 바뀔 때 색이 바뀌는지 한 문장",
                 "changes_with": "paragraph | role | none | other", "pages": ["근거 쪽 번호"]}},
  "reference_notes": ["띠·장식·여백·상자 처리에서 본 것(쪽 번호)"],
  "conclusion": "레퍼런스의 규칙을 이 덱에 대입한 결론 한 문단",
  "expansion_note": "일부만 만드는 덱이면 전체로 넓힐 때 달라질 점(없으면 null)",
  "shapes": {{
    "설명": {{"reason": "...", "slides": "2-7, 9", "kind": "band", "header_h": 168, "decor": "arcs",
             "body_margin": {{"x": 64, "top": 24, "bottom": 24}}}},
    "간지": {{"reason": "...", "slides": "1", "kind": "plain", "decor": "none"}}
  }},
  "palettes": {{
    "색 이름": {{"reason": "...", "slides": "1-9", "band": ["RRGGBB", "RRGGBB"], "base": ["RRGGBB"],
               "title": "FFFFFF", "ink": "RRGGBB", "ink_deep": "RRGGBB", "accent": "RRGGBB",
               "gray_text": "RRGGBB", "line": "RRGGBB", "line_strong": "RRGGBB"}}
  }}
}}
```

- `kind`: band(제목 띠 + 밝은 바탕, 본문·목차용) · plain(띠 없는 밝은 바탕) · dark(짙은 바탕 전체에
  밝은 글자, 표지·간지용).
- `header_h`: 제목 띠 높이 px. 부제(message)가 있는 장은 {min_full} 이상, 없는 장은 {min_short} 이상.
- `band`: 왼쪽에서 오른쪽으로 이어지는 색 1~3개(band·dark에서 쓴다). `base`: 바탕색 1~2개(위에서 아래로).
- `title`: 띠 위 제목색. `ink_deep`: 밝은 바탕 위 제목색. 둘 다 읽히는지 검사한다.
- `decor`: arcs(옅은 원호) 또는 none.
- 특별한 그림이 필요한 모양은 `"images": {{"색 이름": "배경 PNG 경로"}}`로 그 그림을 대신 쓸 수 있다(선택).
- **배경 그림 방식 — 엔진이 못 그리는 장식은 그림으로(1.35 마찰 130)**: 레퍼런스의 띠·바탕에 엔진 값(띠 색·바탕 색·원호)으로
  안 나오는 장식이 있으면 — 띠 왼쪽 큰 숫자 상자, 띠에서 흰 본문 판으로 부드럽게 이어지는 곡선·둥근 판, 바탕의 옅은 장식 등 —
  그 배경을 **이미지 생성으로 그린다**(캔버스 크기 그대로, 코드 드로잉 금지). 그림에는 **글자를 넣지 않는다**: 제목 자리·숫자 상자
  안·본문 판은 비워 둔다. 저장 경로를 `images`에 적고, 그 그림에 맞춰 자리를 선언한다:
  `header_h`(띠 높이) · `body_margin`(본문 판 안쪽이 본문 자리가 되게 x/top/bottom) ·
  `"place": {{"title_x": 제목 시작 x px, "number": {{"x":..,"y":..,"w":..,"h":..,"color":"FFFFFF"}}, "label": false}}`
  — number를 적으면 엔진이 그 상자 안에 **단락 번호**를 얹는다(띠 안에 있어야 한다). label=false면 띠 윗줄 단락 이름을 뺀다.
  아래쪽 꼬리(계약 chrome.footer_h px — 쪽 번호·과제명) 자리도 비워 둔다.
  엔진은 그림 위에 제목·숫자·본문을 그 자리에 놓기만 한다. 07에서 그대로 보이고, 사람이 채팅으로 고쳐 달라면 그림을 다시 그린다.
- `look`은 모든 본문 그림 지시문에 그대로 실린다. 배경 계획이 있으면 전체에 공통인 분위기(선·상자·
  그림체)만 적고, 특정 장·간지·단락의 색은 적지 않는다. 나중에 본문 그림체 레퍼런스를 받은 장에서는 그 레퍼런스가
  그리는 방식을 정하고 이 룩은 색과 분위기만 남는다(엔진이 그 장 지시문에 적는다). 장마다의 색은 엔진이 그 장 지시문에만 싣는다.
- `assets`(대표 장 시안)는 비워도 된다. 적용하면 실제 제목을 얹은 미리보기를 엔진이 그린다.

저장한 뒤 `go --run {run_name}`을 다시 실행하면 검사하고 적용한 다음 07 화면에 배경 전부를 그린다.
"""


def plan_prompt(run_name: str, master_design_name: str) -> str:
    return PLAN_PROMPT.format(run_name=run_name, master_design_name=master_design_name,
                              min_full=min_header(True), min_short=min_header(False))


# --------------------------------------------------------------------------- 해석·검증

def parse_slides(spec: Any) -> list[str]:
    """"2-7, 9" 또는 [2, 3] -> ["2", ...]. 못 읽으면 BackgroundPlanError."""
    toks = spec if isinstance(spec, list) else str(spec if spec is not None else "").split(",")
    out: list[str] = []
    for tok in toks:
        tok = str(tok).strip()
        if not tok:
            continue
        m = re.fullmatch(r"(\d+)\s*[-~]\s*(\d+)", tok)
        if m:
            a, b = int(m[1]), int(m[2])
            if a > b:
                raise BackgroundPlanError(f"장 범위가 거꾸로다: {tok}")
            out += [str(i) for i in range(a, b + 1)]
        else:
            out.append(tok)
    return out


def fmt_slides(ns: list) -> str:
    """[2,3,4,9] -> "2~4, 9" """
    nums = [str(n) for n in ns]
    out: list[str] = []
    i = 0
    while i < len(nums):
        j = i
        while (j + 1 < len(nums) and nums[j].isdigit() and nums[j + 1].isdigit()
               and int(nums[j + 1]) == int(nums[j]) + 1):
            j += 1
        out.append(nums[i] if i == j else f"{nums[i]}~{nums[j]}")
        i = j + 1
    return ", ".join(out)


def _hex(value: Any) -> str:
    return str(value or "").lstrip("#").upper()


def _rgb(hx: str) -> tuple:
    return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))


def contrast(a: str, b: str) -> float:
    def lum(hx):
        v = [c / 255 for c in _rgb(_hex(hx))]
        v = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in v]
        return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + .05) / (y + .05)


def _as_list(value: Any) -> list:
    return value if isinstance(value, list) else ([value] if value else [])


def _path(run: Path, rel: Any) -> Path:
    p = Path(str(rel))
    return p if p.is_absolute() else Path(run) / p


def _check_groups(plan: dict, order: list[str], err: list[str]) -> dict[str, dict[str, str]]:
    """모양·색이 각각 모든 장을 정확히 한 번씩 맡는지 본다."""
    owner: dict[str, dict[str, str]] = {"shapes": {}, "palettes": {}}
    for group, word in (("shapes", "모양"), ("palettes", "색")):
        items = plan.get(group)
        if not isinstance(items, dict) or not items:
            err.append(f"{group} 없음 - {word} 항목이 하나는 있어야 한다")
            continue
        for name, item in items.items():
            if not isinstance(item, dict):
                err.append(f"{word} '{name}': 객체가 아니다")
                continue
            if not str(item.get("reason") or "").strip():
                err.append(f"{word} '{name}': reason 없음 - 따로 둘 이유를 못 쓰면 다른 것과 합쳐라")
            try:
                ns = parse_slides(item.get("slides"))
            except BackgroundPlanError as exc:
                err.append(f"{word} '{name}': {exc}")
                continue
            if not ns:
                err.append(f"{word} '{name}': 쓰는 장이 없다")
            for n in ns:
                if n not in order:
                    err.append(f"{word} '{name}': 덱에 없는 장 {n}")
                elif n in owner[group]:
                    err.append(f"장 {n}: {word} 두 곳에 들어 있다('{owner[group][n]}', '{name}')")
                else:
                    owner[group][n] = name
        lost = [n for n in order if n not in owner[group]]
        if lost:
            err.append(f"{word} 배정이 빠진 장: {fmt_slides(lost)}")
    return owner


def _check_shape(name: str, sh: dict, mine: list[dict], classes: dict[str, str], pals: dict,
                 run: Path, err: list[str]) -> None:
    kind, hh, bm = sh.get("kind"), sh.get("header_h"), sh.get("body_margin")
    if kind not in KINDS:
        err.append(f"모양 '{name}': kind={kind!r} - {'/'.join(KINDS)} 중 하나여야 한다")
        return
    if sh.get("decor", "none") not in DECORS:
        err.append(f"모양 '{name}': decor={sh.get('decor')!r} - {'/'.join(DECORS)} 중 하나여야 한다")
    if bm is not None and not (isinstance(bm, dict) and all(
            isinstance(bm.get(k, 0), int) and 0 <= bm.get(k, 0) <= 400 for k in ("x", "top", "bottom"))):
        err.append(f"모양 '{name}': body_margin은 x/top/bottom px 정수(0~400)여야 한다")
    if hh is not None and not (isinstance(hh, int) and 0 < hh <= 400):
        err.append(f"모양 '{name}': header_h={hh!r} - 1~400 사이 정수여야 한다")
        return
    for s in mine:
        n, cls = s.get("n"), classes.get(str(s.get("n")))
        if cls in ("content", "toc") and kind == "dark":
            err.append(f"모양 '{name}': 본문·목차({n}장)에는 dark를 쓸 수 없다")
            break
        if cls in ("cover", "divider") and kind == "band":
            err.append(f"모양 '{name}': 표지·간지({n}장)에는 제목 띠(band)를 쓸 수 없다 - plain이나 dark로")
            break
        if kind == "band" and cls in ("content", "toc"):
            need = min_header(bool(s.get("message")))
            if hh is None or hh < need:
                err.append(f"모양 '{name}': 제목 띠 높이 header_h가 {hh or '없다'} - "
                           f"장 {n}의 제목 줄이 들어가려면 {need}px 이상이어야 한다")
                break
    place = sh.get("place")   # 1.35(마찰 130): 배경 그림 위에 글을 놓을 자리
    if place is not None:
        if not isinstance(place, dict):
            err.append(f"모양 '{name}': place는 객체여야 한다")
        else:
            tx = place.get("title_x")
            if tx is not None and not (isinstance(tx, int) and 0 <= tx <= 900):
                err.append(f"모양 '{name}': place.title_x는 0~900 px 정수")
            num = place.get("number")
            if num is not None and not (isinstance(num, dict) and all(isinstance(num.get(k), int) and num.get(k) >= 0
                                                                       for k in ("x", "y", "w", "h"))):
                err.append(f"모양 '{name}': place.number는 x/y/w/h px 정수(그림 안 숫자 상자 자리)")
            if num and num.get("color") and not _HEX.fullmatch(str(num["color"])):
                err.append(f"모양 '{name}': place.number.color는 6자리 16진수")
            if num and hh and num.get("y", 0) + num.get("h", 0) > hh:
                err.append(f"모양 '{name}': place.number는 제목 띠(header_h={hh}) 안에 있어야 한다")
    images = sh.get("images")
    if images is None:
        return
    if not isinstance(images, dict):
        err.append(f"모양 '{name}': images는 {{색 이름: 그림 경로}} 꼴이어야 한다")
        return
    for pal, rel in images.items():
        if pal not in pals:
            err.append(f"모양 '{name}': images의 색 '{pal}' 항목이 palettes에 없다")
        if not _path(run, rel).is_file():
            err.append(f"모양 '{name}': 배경 그림이 없다({rel})")


def _check_palette(name: str, pal: dict, kinds: set, err: list[str], warn: list[str]) -> None:
    band, base = _as_list(pal.get("band")), _as_list(pal.get("base"))
    bad = [str(c) for c in band + base + [pal[k] for k in _TEXT_KEYS + ("title",) if pal.get(k)]
           if not _HEX.fullmatch(str(c))]
    if bad:
        err.append(f"색 '{name}': 6자리 16진수가 아닌 값이 있다({', '.join(bad)})")
        return
    if not 1 <= len(base) <= 2:
        err.append(f"색 '{name}': base(바탕색)는 1~2개여야 한다")
    if kinds & {"band", "dark"}:
        if not 1 <= len(band) <= 3:
            err.append(f"색 '{name}': band(띠 색)는 1~3개여야 한다")
        else:
            low = min(contrast(pal.get("title") or "FFFFFF", c) for c in band)
            if low < 3:
                err.append(f"색 '{name}': 띠 위 제목이 안 읽힌다(명암비 {low:.1f}, 3 이상 필요)")
            elif low < 4.5:
                warn.append(f"색 '{name}': 띠 위 작은 글자가 흐릴 수 있다(명암비 {low:.1f}, 4.5 권장)")
    if base and pal.get("ink_deep"):
        c = contrast(pal["ink_deep"], base[0])
        if c < 4.5:
            warn.append(f"색 '{name}': 바탕 위 제목색이 흐리다(명암비 {c:.1f}, 4.5 권장)")


def validate(plan: Any, run: Path, slides: list[dict], classes: dict[str, str],
             refs_present: bool = False) -> tuple[list[str], list[str]]:
    """(오류, 확인할 점). 오류는 적용을 막고, 확인할 점은 사람이 보고 판단하도록 알리기만 한다."""
    if not isinstance(plan, dict):
        return ["background_plan이 객체가 아니다"], []
    if not slides:
        return ["내용(storyline.json)이 없어 배경을 장에 배정할 수 없다 - 내용 확정 뒤에 적용하라"], []
    err: list[str] = []
    warn: list[str] = []
    if not str(plan.get("conclusion") or "").strip():
        err.append("conclusion 없음 - 배경을 이렇게 나눈 결론을 글로 남겨야 한다")
    order = [str(s.get("n")) for s in slides]
    owner = _check_groups(plan, order, err)
    shapes = {k: v for k, v in (plan.get("shapes") or {}).items() if isinstance(v, dict)} \
        if isinstance(plan.get("shapes"), dict) else {}
    pals = {k: v for k, v in (plan.get("palettes") or {}).items() if isinstance(v, dict)} \
        if isinstance(plan.get("palettes"), dict) else {}
    for name, sh in shapes.items():
        mine = [s for s in slides if owner["shapes"].get(str(s.get("n"))) == name]
        _check_shape(name, sh, mine, classes, pals, run, err)
    for name, pal in pals.items():
        kinds = {shapes[owner["shapes"][n]].get("kind") for n in order
                 if owner["palettes"].get(n) == name and owner["shapes"].get(n) in shapes}
        _check_palette(name, pal, kinds, err, warn)
    rule = plan.get("color_rule") if isinstance(plan.get("color_rule"), dict) else {}
    with_ = rule.get("changes_with")
    if refs_present:
        if not str(rule.get("text") or "").strip() or with_ not in CHANGES_WITH:
            err.append("color_rule 없음 - 레퍼런스에서 무엇이 바뀔 때 색이 바뀌는지 "
                       f"text와 changes_with({'/'.join(CHANGES_WITH)})로 적어야 한다")
        elif not rule.get("pages"):
            err.append("color_rule.pages 없음 - 그 규칙을 본 쪽 번호(그림이면 파일 이름)를 적어야 한다")
    if not err:
        warn += _consistency(plan, with_, paragraphs(slides, classes), classes, owner["palettes"])
    return err, warn


def _consistency(plan: dict, with_: Any, paras: list[dict], classes: dict[str, str],
                 pal_of: dict[str, str]) -> list[str]:
    """적어 둔 규칙과 실제 배정이 어긋나는 곳(사용자 지시로 일부러 그럴 수 있어 막지는 않는다)."""
    out: list[str] = []
    distinct: set[str] = set()
    for i, p in enumerate(paras, 1):
        cols = list(dict.fromkeys(pal_of[str(n)] for n in p["ns"]
                                  if classes.get(str(n)) not in ("divider", "cover")))
        distinct |= set(cols)
        if len(cols) > 1 and with_ in ("paragraph", "none"):
            out.append(f"단락 {i}({p['name']}) 안에서 본문 색이 {len(cols)}개다: {', '.join(cols)}")
    if with_ == "none" and len(distinct) > 1:
        out.append(f"레퍼런스는 색을 바꾸지 않는다고 적었는데 본문 색이 {len(distinct)}개다")
    if with_ == "paragraph" and len(paras) > 1 and len(distinct) == 1:
        out.append(f"레퍼런스는 단락마다 색을 바꾼다고 적었는데 단락 {len(paras)}개에 본문 색이 하나다")
    if with_ == "paragraph" and len(paras) == 1 and not str(plan.get("expansion_note") or "").strip():
        out.append("한 단락짜리 덱이다 - 전체로 넓히면 단락별 색이 필요하다는 말을 expansion_note에 남겨라")
    return out


def attach(slides: list[dict], skin: "dict | None") -> list[dict]:
    """계획이 있으면 장마다 `_background`를 붙인 새 목록을, 없으면 **원본 목록 그대로** 돌려준다.

    색 우선순위: 장별 style_variant(사람이 그 장만 바꾼 것) > 단락 색 > 계약 공통색.
    """
    plan = (skin or {}).get(PLAN_KEY)
    if not plan:
        return slides
    group = {g: {n: name for name, it in (plan.get(g) or {}).items() for n in parse_slides(it.get("slides"))}
             for g in ("shapes", "palettes")}
    out = []
    for s in slides:
        sn, pn = group["shapes"].get(str(s.get("n"))), group["palettes"].get(str(s.get("n")))
        if sn is None or pn is None:
            out.append(s)
            continue
        sh, pal = plan["shapes"][sn], plan["palettes"][pn]
        colors = {k: _hex(pal[k]) for k in _TEXT_KEYS if pal.get(k)}
        base = [_hex(c) for c in _as_list(pal.get("base"))]
        colors["bg"] = base[0]
        var = (skin.get("variants") or {}).get(str(s.get("style_variant"))) if s.get("style_variant") else None
        vcol = {k: _hex(v) for k, v in (var.get("colors") or {}).items()} if isinstance(var, dict) else {}
        colors.update(vcol)
        if "bg" in vcol:
            base = [vcol["bg"]]
        out.append({**s, "_background": {
            "id": f"{sn}-{pn}", "shape": sn, "palette": pn, "kind": sh["kind"],
            "header_h": sh.get("header_h"), "body_margin": sh.get("body_margin"),
            "decor": sh.get("decor", "none"), "band": [_hex(c) for c in _as_list(pal.get("band"))],
            "base": base, "title": _hex(pal.get("title") or "FFFFFF"), "colors": colors,
            "image": (sh.get("images") or {}).get(pn), "place": sh.get("place")}})
    return out


def unassigned(slides: list[dict], skin: "dict | None") -> list:
    """계획은 있는데 배경이 없는 장(계획 뒤에 장이 늘었다)."""
    if not (skin or {}).get(PLAN_KEY):
        return []
    return [s.get("n") for s in slides if not s.get("_background")]


# --------------------------------------------------------------------------- 제목 띠 배치 (HTML·PPTX 공용)

def min_header(has_sub: bool) -> int:
    return 140 if has_sub else 108


def band_layout(hh: int, *, label: bool, sub: bool, title: str, width: float) -> dict:
    """띠 안 글자 자리(px). 두 조립기가 같은 값을 읽어 어긋나지 않는다."""
    units = sum(.95 if ord(c) > 0x2E7F else .56 for c in title)
    size = next((c for c in (44, 36, 30) if units * c <= width), 30)
    gap_l, gap_s, title_h = 6, 4, round(size * 1.2)
    block = (24 + gap_l if label else 0) + title_h + (gap_s + 28 if sub else 0)
    y = max(8, (hh - block) // 2)
    out: dict[str, Any] = {"title_px": size, "title_h": title_h, "label_y": None, "sub_y": None}
    if label:
        out["label_y"] = y
        y += 24 + gap_l
    out["title_y"] = y
    if sub:
        out["sub_y"] = y + title_h + gap_s
    return out


# --------------------------------------------------------------------------- 그리기

def ensure_picture(run: Path, bg: dict, *, width: int, height: int, band_h: int = 0) -> Path:
    """이 배경의 그림 파일. 사람이 준 그림이 있으면 그것을, 없으면 값으로 그린다(같은 값 = 같은 파일)."""
    if bg.get("image"):
        p = _path(run, bg["image"])
        if not p.is_file():
            raise BackgroundPlanError(f"배경 '{bg['id']}'의 그림이 없다: {bg['image']}")
        return p
    spec = {"v": 1, "w": width, "h": height, "kind": bg["kind"], "decor": bg["decor"],
            "band": bg["band"], "base": bg["base"], "band_h": band_h if bg["kind"] == "band" else 0}
    tag = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:8]
    out = Path(run) / ASSETS_DIR / f"bg_{re.sub(r'[^0-9A-Za-z가-힣_-]+', '_', bg['id'])}_{tag}.png"
    if out.is_file():
        return out
    try:
        import PIL  # noqa: F401
    except ImportError:
        raise BackgroundPlanError("배경을 그릴 Pillow가 없다. 설치: pip install pillow")
    out.parent.mkdir(parents=True, exist_ok=True)
    _draw(spec).save(out)
    return out


def _gradient(size: tuple, stops: list[str], horizontal: bool):
    from PIL import Image
    n = size[0] if horizontal else size[1]
    cols = [_rgb(c) for c in stops]
    line = Image.new("RGB", (n, 1) if horizontal else (1, n))
    for i in range(n):
        t = i / max(1, n - 1) * (len(cols) - 1)
        k = min(int(t), max(0, len(cols) - 2))
        a, b = cols[k], cols[min(k + 1, len(cols) - 1)]
        line.putpixel((i, 0) if horizontal else (0, i),
                      tuple(round(x + (y - x) * (t - k)) for x, y in zip(a, b)))
    return line.resize(size)


def _draw(spec: dict):
    from PIL import Image, ImageDraw
    W, H, kind, bh = spec["w"], spec["h"], spec["kind"], spec["band_h"]
    if kind == "dark":
        img = _gradient((W, H), spec["band"], True)
    else:
        img = _gradient((W, H), spec["base"], False)
        if bh:
            img.paste(_gradient((W, bh), spec["band"], True), (0, 0))
    if spec["decor"] != "arcs":
        return img
    ss = 2   # 원호가 계단지지 않게 두 배로 그려 줄인다
    if kind == "band":
        size = (W, bh)
        layer = Image.new("RGBA", (W * ss, bh * ss), (255, 255, 255, 0))
        d = ImageDraw.Draw(layer)
        cx, cy = W - 150, bh * .5
        for r, a in ((bh * .3, 62), (bh * .58, 46), (bh * .88, 32), (bh * 1.2, 22)):
            d.ellipse([(cx - r) * ss, (cy - r) * ss, (cx + r) * ss, (cy + r) * ss],
                      outline=(255, 255, 255, a), width=3)
    else:
        size = (W, H)
        tint = (255, 255, 255) if kind == "dark" else _rgb((spec["band"] or ["8A97A3"])[-1])
        layer = Image.new("RGBA", (W * ss, H * ss), (*tint, 0))
        for cx, cy, r, a in ((W * .66, H * .3, H * .78, 20), (W * .2, H * .95, H * .5, 14)):
            one = Image.new("RGBA", layer.size, (*tint, 0))
            ImageDraw.Draw(one).ellipse([(cx - r) * ss, (cy - r) * ss, (cx + r) * ss, (cy + r) * ss],
                                        fill=(*tint, a))
            layer = Image.alpha_composite(layer, one)
    layer = layer.resize(size, Image.LANCZOS)
    img.paste(layer, (0, 0), layer)
    return img


# --------------------------------------------------------------------------- 그림 지시문·요약

def prompt_lines(bg: dict, header_h: int) -> list[str]:
    """본문 그림 지시문에 싣는 **그 장의** 배경 정보."""
    if bg["kind"] == "band":
        top = ("네 그림 위에는 제목 띠(" + " > ".join("#" + b for b in bg["band"])
               + f", 높이 {header_h}px)가 있고 그 위에 #{bg['title']} 제목이 HTML로 얹힌다")
    else:
        top = "네 그림 위에는 띠 없이 제목이 HTML로 얹힌다"
    line = f"이 장의 배경: {top}. 그림 둘레의 바탕색은 #{bg['base'][-1]}이다."
    if bg["colors"].get("accent"):
        line += f" 이 장의 강조색은 #{bg['colors']['accent']}이다."
    return [line, "배경과 어울리면 된다. 본문을 띠 색 하나로 통일하지 말고, 내용 구분에 필요한 색은 자유롭게 "
                  "쓴다. 띠와 제목은 다시 그리지 않는다."]


def summary_rows(slides: list[dict], plan: dict) -> list[dict]:
    """실제로 쓰이는 배경 [{id, ns, colors, reason}] - 처음 나오는 장 순서."""
    rows: dict[str, dict] = {}
    for s in slides:
        bg = s.get("_background")
        if not bg:
            continue
        row = rows.setdefault(bg["id"], {
            "id": bg["id"], "shape": bg["shape"], "palette": bg["palette"], "ns": [],
            "colors": (bg["band"] if bg["kind"] != "plain" else []) + bg["base"],
            "shape_reason": plan["shapes"][bg["shape"]].get("reason") or "",
            "palette_reason": plan["palettes"][bg["palette"]].get("reason") or ""})
        row["ns"].append(s.get("n"))
    return list(rows.values())


def swatches(bg: dict, labels: dict[str, str]) -> list[dict]:
    """그 장의 본문 그림이 쓸 색 [{key, label, hex}] - 미리보기 본문 자리에 보여 준다."""
    out = [{"key": "band", "label": "띠 색", "hex": "#" + bg["band"][0]}] if bg["kind"] == "band" else []
    return out + [{"key": k, "label": v, "hex": "#" + bg["colors"][k]}
                  for k, v in labels.items() if bg["colors"].get(k)]


def classes_of(slides: list[dict], cls_fn: Callable[[dict], str]) -> dict[str, str]:
    return {str(s.get("n")): cls_fn(s) for s in slides}
