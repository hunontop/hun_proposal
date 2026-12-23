"""body_refs — 본문 그림에 참고할 그림을 「그림체」와 「구성」으로 나눠 받는다 (1.6, 마찰 66).

배경 레퍼런스(07)와 별개다. 사용자는 채팅으로 답하고 세션이 `imagedeck --body-ref`로 기록한다.

  그림체(style)  삽화·아이콘의 선과 채색, 그리는 방식, 질감. 그림 지시문(08)에만 쓴다.
  구성(layout)   요소의 배치와 관계, 강조 순서, 여백 나눔. 뼈대(06)를 정할 때 쓰고 08에서는 돕는다.

기록 = run/imagedeck_refs/body/refs.json, 그림 = 같은 폴더. 기존 폴더 방식(global·slides/NN)은 그대로다.
늦게 들어온 구성은 그 장의 뼈대만 다시 정한다: 부분 지시문 -> wireframe_patch.json -> go.
콘솔 출력 규율: cp949-안전 문자만.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

import background_plan  # sibling — 장 번호 해석·PDF 열기 공용

BODY_DIR = "imagedeck_refs/body"
REFS_FILE = "refs.json"
PATCH_NAME = "wireframe_patch.json"
PATCH_PROMPT = "wireframe_prompt/patch_prompt.md"
ROLE_LABEL = {"style": "그림체", "layout": "구성", "box": "상자"}
# 1.41(마찰 149): 상자 = 카드·칸 머리·띠·구분선의 처리만 빌린다(배치는 안 빌림 — 뼈대를 다시 정하지 않는다)
ROLE_WORDS = {"그림체": ["style"], "구성": ["layout"], "둘다": ["style", "layout"], "상자": ["box"]}
MAX_PER_ROLE = 2     # 한 장에 종류마다 붙이는 그림 수(많으면 특징이 섞인다) - 장별로 준 것이 먼저
# 1.41(마찰 147): 잘라 넣은 조각(…_pNN_cK.png)은 종류마다 한 장의 「조각 모음」으로 묶어 1장으로 센다 —
# 작은 조각 여러 개가 한도에 걸려 조용히 빠지지 않게.
SHEETS_DIR = "_sheets"
_CROP_RE = re.compile(r"_p\d{2}_c\d+\.", re.I)
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
ASK = ("본문에 참고할 그림이 있나요? 그림체(이런 삽화·아이콘 느낌으로)인지 구성(이 그림처럼 배치해 줘)인지, "
       "어느 장에 쓸지 알려 주세요. 없으면 그냥 진행합니다.")


class BodyRefError(Exception):
    """본문 레퍼런스를 받을 수 없는 이유(사람 말)."""


def _path(run: Path) -> Path:
    return Path(run) / BODY_DIR / REFS_FILE


def load(run: Path) -> dict:
    """{"asked": bool, "items": [{id, file, roles, slides: "all"|[str], note}]}. 파일이 없으면 아직 안 물은 것."""
    p = _path(run)
    if not p.is_file():
        return {"asked": False, "items": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return {"asked": True, "items": [i for i in data["items"] if isinstance(i, dict) and i.get("file")]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BodyRefError(f"본문 레퍼런스 기록을 읽지 못했다({p}): {exc}") from exc


def _save(run: Path, items: list[dict]) -> None:
    p = _path(run)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"items": items, "updated_at": dt.datetime.now().isoformat(timespec="seconds")},
                            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def record_none(run: Path) -> None:
    """참고할 그림이 없다는 답을 남긴다(다시 묻지 않는다). 이미 받은 것은 지우지 않는다."""
    _save(run, load(run)["items"])


def _slides_of(run: Path) -> list[str]:
    try:
        doc = json.loads((Path(run) / "storyline.json").read_text(encoding="utf-8"))
        return [str(s.get("n")) for s in doc.get("slides") or []]
    except (OSError, ValueError):
        return []


def _store(run: Path, data: bytes, stem: str, ext: str) -> str:
    """body 폴더에 저장하고 파일 이름을 돌려준다. 같은 그림은 다시 쓰고, 이름만 같으면 번호를 붙인다."""
    d = Path(run) / BODY_DIR
    d.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w가-힣\-]+", "_", stem).strip("_") or "ref"
    name, i = f"{stem}{ext}", 1
    while (d / name).exists() and (d / name).read_bytes() != data:
        i += 1
        name = f"{stem}_{i}{ext}"
    (d / name).write_bytes(data)
    return name


def add(run: Path, source: "str | Path", role_word: str, to: str, *,
        pages: "list[int] | None" = None, note: str = "") -> list[dict]:
    """그림 파일 또는 PDF의 쪽을 본문 레퍼런스로 등록한다. 반환 = 새로 적은 항목."""
    src = Path(source)
    if not src.is_file():
        raise BodyRefError(f"파일이 없다: {src}")
    if role_word not in ROLE_WORDS:
        raise BodyRefError(f"--as는 {'/'.join(ROLE_WORDS)} 중 하나여야 한다 - 무엇을 참고할지 사용자에게 확인하라")
    roles = ROLE_WORDS[role_word]
    slides: "str | list[str]" = "all"
    if str(to or "all").strip() not in ("all", "global", "전체"):
        try:
            slides = background_plan.parse_slides(to)
        except background_plan.BackgroundPlanError as exc:
            raise BodyRefError(str(exc)) from exc
        known = _slides_of(run)
        bad = [n for n in slides if known and n not in known]
        if bad or not slides:
            raise BodyRefError(f"덱에 없는 장: {', '.join(bad) or '(비어 있음)'}")
    if "layout" in roles and slides == "all":
        raise BodyRefError("구성은 어느 장에 쓸지 번호가 있어야 한다(예: --to 8 또는 --to 3,7-9) - "
                           "한 배치를 전 장에 쓰면 모든 장이 같은 모양이 된다")
    names: list[str] = []
    if src.suffix.lower() == ".pdf":
        if not pages:
            raise BodyRefError("PDF는 쪽 번호가 필요하다(예: --pages 3,7)")
        try:
            pymupdf = background_plan._pymupdf()
        except background_plan.BackgroundPlanError as exc:
            raise BodyRefError(str(exc)) from exc
        doc = pymupdf.open(str(src))
        try:
            for pg in pages:
                if not 1 <= pg <= doc.page_count:
                    raise BodyRefError(f"{src.name}은 {doc.page_count}쪽이다 - {pg}쪽은 없다")
            for pg in pages:
                png = doc[pg - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
                names.append(_store(run, png, f"{src.stem}_p{pg:02d}", ".png"))
        finally:
            doc.close()
    elif src.suffix.lower() in IMAGE_EXTS:
        names.append(_store(run, src.read_bytes(), src.stem, src.suffix.lower()))
    else:
        raise BodyRefError(f"그림({'/'.join(IMAGE_EXTS)})이나 PDF만 받는다: {src.name}")
    items = load(run)["items"]
    next_id = max([int(i.get("id") or 0) for i in items], default=0) + 1
    fresh: list[dict] = []
    for name in names:
        item = {"id": next_id + len(fresh), "file": name, "roles": roles, "slides": slides, "note": note.strip()}
        same = next((i for i in items if all(i.get(k) == item[k] for k in ("file", "roles", "slides"))), None)
        if same:
            same["note"] = item["note"] or same.get("note") or ""
        else:
            fresh.append(item)
    _save(run, items + fresh)
    return fresh


def drop(run: Path, item_id: int) -> dict:
    """항목 하나를 기록에서 뺀다(그림 파일은 남긴다)."""
    items = load(run)["items"]
    hit = next((i for i in items if int(i.get("id") or 0) == item_id), None)
    if hit is None:
        raise BodyRefError(f"{item_id}번 본문 레퍼런스가 없다(있는 번호: "
                           f"{', '.join(str(i.get('id')) for i in items) or '없음'})")
    _save(run, [i for i in items if i is not hit])
    return hit


def is_crop(file: str) -> bool:
    return bool(_CROP_RE.search(str(file or "")))


def _sheet(run: Path, role: str, crops: list[dict]) -> dict:
    """조각 여러 개를 흰 바탕 한 장에 나란히 놓는다(같은 조각이면 같은 파일 — 다시 쓰지 않는다)."""
    from PIL import Image
    base = Path(run) / BODY_DIR
    key = hashlib.sha1("|".join(f"{c['file']}:{(base / c['file']).stat().st_mtime_ns}" for c in crops)
                       .encode("utf-8")).hexdigest()[:10]
    name = f"{SHEETS_DIR}/{role}_{key}.png"
    out = base / name
    if not out.is_file():
        ims = [Image.open(base / c["file"]).convert("RGB") for c in crops]
        cell = 420
        ims = [im.resize((max(1, int(im.width * min(cell / im.width, cell / im.height))),
                          max(1, int(im.height * min(cell / im.width, cell / im.height))))) for im in ims]
        cols = min(len(ims), 3)
        rows = (len(ims) + cols - 1) // cols
        gap = 24
        sheet = Image.new("RGB", (cols * (cell + gap) + gap, rows * (cell + gap) + gap), "white")
        for k, im in enumerate(ims):
            r, c = divmod(k, cols)
            sheet.paste(im, (gap + c * (cell + gap) + (cell - im.width) // 2,
                             gap + r * (cell + gap) + (cell - im.height) // 2))
        out.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(out)
    notes = [c.get("note") for c in crops if c.get("note")]
    return {"file": name, "roles": [role], "slides": "all",
            "note": f"조각 {len(crops)}개 모음(서로 다른 쪽에서 잘라 낸 삽화 — 칸마다 하나)"
                    + (": " + " / ".join(dict.fromkeys(notes)) if notes else ""),
            "parts": [c["file"] for c in crops]}


def _bundle_crops(run: Path, mine: list[dict]) -> list[dict]:
    """종류마다 조각이 둘 이상이면 조각 모음 한 장으로 바꾼다(첫 조각 자리에)."""
    out = list(mine)
    for role in ("style", "box"):
        cs = [i for i in out if is_crop(i["file"]) and i.get("roles") == [role]]
        if len(cs) < 2:
            continue
        try:
            sh = _sheet(run, role, cs)
        except Exception:
            continue
        at = out.index(cs[0])
        out = [i for i in out if i not in cs]
        out.insert(at, sh)
    return out


def for_slide(run: Path, n: Any, items: "list[dict] | None" = None) -> tuple[list[dict], list[str]]:
    """(이 장에 붙일 그림 [{file, path, roles, note, scope}], 한도로 빠진 파일). 장별로 준 것이 먼저다.

    같은 그림을 두 종류로 주면 한 번만 붙이고 종류를 합친다. 잘라 넣은 조각은 종류마다 한 장으로 묶는다(1.41).
    """
    items = load(run)["items"] if items is None else items
    mine = [i for i in items if i["slides"] != "all" and str(n) in [str(x) for x in i["slides"]]]
    mine += [i for i in items if i["slides"] == "all"]
    mine = _bundle_crops(run, mine)
    picked: dict[str, dict] = {}
    dropped: list[str] = []
    count = {"style": 0, "layout": 0, "box": 0}
    for i in mine:
        p = Path(run) / BODY_DIR / i["file"]
        if not p.is_file():
            raise BodyRefError(f"장 {n}의 본문 레퍼런스 그림이 없다: {p}")
        for role in i["roles"]:
            entry = picked.get(i["file"])
            if entry and role in entry["roles"]:
                continue
            if count[role] >= MAX_PER_ROLE:
                dropped.append(f"{i['file']}({ROLE_LABEL[role]})")
                continue
            count[role] += 1
            if entry is None:
                entry = picked[i["file"]] = {"file": i["file"], "path": str(p), "roles": [], "note": "",
                                             "scope": "all" if i["slides"] == "all" else "slide",
                                             **({"parts": i["parts"]} if i.get("parts") else {})}
            entry["roles"].append(role)
            if i.get("note") and i["note"] not in entry["note"]:
                entry["note"] = " / ".join(x for x in (entry["note"], i["note"]) if x)
    return list(picked.values()), dropped


def role_text(roles: list[str]) -> str:
    return "·".join(ROLE_LABEL[r] for r in ("style", "layout", "box") if r in roles)


# --------------------------------------------------------------------------- 그림 지시문(08)

def image_lines(refs: list[dict], start: int, *, has_skeleton: bool, has_palette: bool) -> list[str]:
    """Reference roles 목록에 넣을 줄. 종류마다 빌릴 것과 빌리지 않을 것을 따로 적는다."""
    # 1.41(마찰 148): 「색상은 배경을 따른다」가 띠·바탕 색을 그림 색 지시로 읽혀 그림이 남색 한 계열로 눌렸다 —
    # 레퍼런스에서는 색 자체를 빌리지 않고, 색은 이 지시문의 색 규칙(의미 구분에 필요한 색은 자유)을 따른다.
    color = ("색 자체는 빌리지 않는다 - 색은 이 지시문의 색 규칙을 따르고, 의미가 갈리는 것은 서로 다른 색으로 구분한다"
             if has_palette else "색은 위 art direction과 어울리게 고르고, 의미가 갈리는 것은 서로 다른 색으로 구분한다")
    out = []
    for k, r in enumerate(refs):
        parts = []
        if "style" in r["roles"]:
            parts.append("**그림체** - 삽화·아이콘의 선 굵기와 모양, 채색 방식, 질감, 사물을 그리는 방식을 따르라"
                         f"({color})")
        if "box" in r["roles"]:
            parts.append("**상자 처리** - 카드·칸 머리(이름표)·띠·구분선의 모양을 따르라: 테두리 유무와 굵기, 그림자, "
                         "모서리 둥글기, 칸 머리의 모양과 질감(그러데이션·무늬), 칸 사이 연결 표시. 배치와 개수는 따르지 않는다")
        if "layout" in r["roles"]:
            parts.append("**구성** - 요소의 배치와 관계(흐름·묶음·대비), 강조 순서, 여백 나눔을 "
                         + ("참고하라(큰 배치는 아래 확정된 Layout이 정하고, 이 그림은 그 안의 세부 배치를 돕는다)"
                            if has_skeleton else "따르라"))
        not_borrow = [w for role, w in (("layout", "배치"), ("style", "그림체·색")) if role not in r["roles"]]
        if "parts" in r:
            line_head = "조각 모음 - 칸마다 따로 잘라 낸 삽화이니 칸 배치는 무시하고 그리는 방식만 본다. "
        else:
            line_head = ""
        line = (f"- Image {start + k} (본문 레퍼런스, {role_text(r['roles'])}): " + line_head + " / ".join(parts)
                + f". {'·'.join(not_borrow + ['글자', '로고', '수치', '내용'])}은 가져오지 마라")
        if r.get("note"):
            line += f". 사용자 메모: {r['note']}"
        out.append(f"{line}: {r['path']}")
    if sum("style" in r["roles"] for r in refs) > 1:
        out.append("- 그림체 레퍼런스끼리 다르면 앞 번호를 따른다.")
    return out


# --------------------------------------------------------------------------- 뼈대 지시문(06)

def layout_refs(run: Path) -> dict[str, list[dict]]:
    """{장 번호: 구성 레퍼런스}. 없는 장은 뺀다."""
    items = load(run)["items"]
    nums = list(dict.fromkeys(str(n) for i in items if i["slides"] != "all" for n in i["slides"]))
    out = {n: [r for r in for_slide(run, n, items)[0] if "layout" in r["roles"]] for n in nums}
    return {n: refs for n, refs in out.items() if refs}


def skeleton_block(refs: list[dict]) -> str:
    """뼈대 지시문의 그 장 아래에 싣는 줄."""
    lines = ["**구성 레퍼런스(사용자가 준 그림) - 직접 열어 보고 이 장의 배치에 반영하라:**"]
    lines += [f"- {r['path']}" + (f" (사용자 메모: {r['note']})" if r.get("note") else "") for r in refs]
    lines += ["빌리는 것은 요소의 배치와 관계(흐름·묶음·대비), 강조 순서, 여백 나눔이다. 글·수치·색·그림체는 "
              "빌리지 않는다. 이 장의 글 개수나 관계와 맞지 않으면 억지로 맞추지 말고 이유를 적어라.",
              "이 장 항목에 `\"layout_ref\": {\"files\": ["
              + ", ".join(f'"{r["file"]}"' for r in refs)
              + "], \"followed\": \"따른 점\", \"changed\": \"바꾼 점과 이유(없으면 null)\"}`를 남겨라."]
    return "\n".join(lines)


def _entry_errors(ent: dict, refs: list[dict]) -> "str | None":
    sid = ent.get("slide_id")
    rec = ent.get("layout_ref")
    if not isinstance(rec, dict) or not str(rec.get("followed") or rec.get("changed") or "").strip():
        return f"장 {sid}: 구성 레퍼런스를 어떻게 썼는지(layout_ref의 followed/changed) 기록이 없다"
    lost = [r["file"] for r in refs if r["file"] not in (rec.get("files") or [])]
    return f"장 {sid}: 구성 레퍼런스 {', '.join(lost)}이 layout_ref.files에 없다" if lost else None


def unreflected(run: Path, wireframe: "dict | None") -> dict[str, str]:
    """뼈대에 아직 반영되지 않은 구성 레퍼런스 {장 번호: 이유}. 뼈대가 없으면 빈 결과(곧 정할 차례다)."""
    if not wireframe:
        return {}
    by = {str(e.get("slide_id")): e for e in wireframe.get("slides") or [] if isinstance(e, dict)}
    out = {}
    for n, refs in layout_refs(run).items():
        why = _entry_errors(by[n], refs) if n in by else f"장 {n}: 뼈대에 이 장이 없다"
        if why:
            out[n] = why
    return out


def patch_prompt(base_prompt: str, nums: list[str], wireframe: dict) -> str:
    """그 장만 다시 정하는 지시문. base_prompt는 그 장들만 담아 만든 일반 뼈대 지시문이다."""
    now = [e for e in wireframe.get("slides") or [] if str(e.get("slide_id")) in nums]
    others = [{k: e.get(k) for k in ("slide_id", "frame", "layout_group")}
              for e in wireframe.get("slides") or [] if str(e.get("slide_id")) not in nums]
    return "\n".join([
        f"# 장 {background_plan.fmt_slides(nums)}의 뼈대만 다시 정하기", "",
        "구성 레퍼런스가 뼈대를 정한 뒤에 들어왔다. **이 장들만** 다시 정하고 나머지 장과 글은 그대로 둔다.",
        f"결과는 아래 출력 스키마 그대로, slides에 이 장들만 담아 run 루트의 `{PATCH_NAME}`으로 저장하라"
        "(`wireframe.json`은 직접 고치지 않는다). 그다음 `go`를 실행하면 이 장만 갈아 끼운다.", "",
        "지금 이 장의 결정:", "```json", json.dumps(now, ensure_ascii=False, indent=1), "```", "",
        "다른 장의 틀(리듬 참고용, 바꾸지 않는다):", "```json", json.dumps(others, ensure_ascii=False), "```",
        "", "---", "", base_prompt])


def merge_patch(run: Path, wireframe: dict, patch: Any) -> tuple[dict, list[str]]:
    """부분 결정을 전체 뼈대에 끼운 새 문서와 바뀐 장. 이 장들에 구성 기록이 없으면 막는다."""
    slides = patch.get("slides") if isinstance(patch, dict) else None
    if not isinstance(slides, list) or not slides or not all(isinstance(e, dict) for e in slides):
        raise BodyRefError(f"{PATCH_NAME}의 slides가 비어 있다")
    refs = layout_refs(run)
    new = {str(e.get("slide_id")): e for e in slides}
    known = {str(e.get("slide_id")) for e in wireframe.get("slides") or []}
    errors = [f"장 {n}: 전체 뼈대에 없는 장이다" for n in new if n not in known]
    errors += [f"장 {n}: 구성 레퍼런스가 없는 장이라 부분 수정 대상이 아니다" for n in new if n not in refs]
    errors += [w for n, e in new.items() if n in refs for w in [_entry_errors(e, refs[n])] if w]
    if errors:
        raise BodyRefError(f"{PATCH_NAME}을 적용하지 않았다: " + " / ".join(errors))
    merged = {**wireframe, "slides": [new.get(str(e.get("slide_id")), e) for e in wireframe["slides"]]}
    return merged, list(new)


def archive_patch(run: Path) -> Path:
    """적용한 부분 결정을 지시문 폴더로 옮긴다(같은 것을 다시 적용하지 않게, 기록은 남긴다)."""
    src = Path(run) / PATCH_NAME
    tag = hashlib.sha256(src.read_bytes()).hexdigest()[:8]
    dest = Path(run) / "wireframe_prompt" / f"patch_applied_{tag}.json"
    dest.parent.mkdir(exist_ok=True)
    shutil.move(str(src), str(dest))
    return dest


def describe(item: dict) -> str:
    where = "전체" if item["slides"] == "all" else f"{background_plan.fmt_slides(item['slides'])}장"
    note = f" · {item['note']}" if item.get("note") else ""
    return f"[{item.get('id')}] {item['file']} = {role_text(item['roles'])} · {where}{note}"
