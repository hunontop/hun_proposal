# -*- coding: utf-8 -*-
"""룩 정하기 — 레퍼런스에서 키 컬러 후보를 뽑아 추천하고, 사람이 고른 색을 디자인 계약에 넣는다 (마찰 91·90, 1.23).

사용자 원문(2026-12-22): 「테마선택단계에서도 레퍼런스를 고르라거나 키컬러를 요구하거나, 추천하는 등의 절차가
없었던거 같은데」 — 실측: 계약은 design_brief.skin이 비면 중립 회색으로 동결되고, 룩을 정하는 결정이 사람에게 한 번도
나오지 않았다. 그 결과 그림 장만 레퍼런스 색(청록)이고 나머지는 회색으로 갈렸다(마찰 90).

  후보 = 전체 룩 레퍼런스(imagedeck_refs/global)·맞춤장 참고 그림에서 뽑은 채도 있는 대표색(엔진 계산 — 0토큰)
       + 스킨 창고의 강조색(기관·하우스 스킨) + 중립
  고르면 `look.json`(사람 전속 기록)에 남고, 키 컬러는 `design_contract_overrides.json`의 colors.accent로,
  스킨을 고르면 design_brief의 차용 스킨으로 들어간다. 계약이 이미 있으면 다시 동결해야 반영된다(대시보드가 한다).
"""
from __future__ import annotations

import colorsys
import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

FILE = "look.json"
OVERRIDES = "design_contract_overrides.json"
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})$")
REF_DIRS = ("imagedeck_refs/global", "drawn/_refs")


class LookError(ValueError):
    pass


def path(run: Path) -> Path:
    return Path(run) / FILE


def load(run: Path) -> "dict | None":
    try:
        doc = json.loads(path(run).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def norm_hex(value: Any) -> str:
    m = _HEX.match(str(value or "").strip())
    if not m:
        raise LookError(f"색은 #RRGGBB 꼴이어야 한다: {value}")
    return "#" + m.group(1).upper()


def _ref_images(run: Path) -> list[Path]:
    out = []
    for d in REF_DIRS:
        p = Path(run) / d
        if p.is_dir():
            out += sorted(x for x in p.iterdir() if x.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
    return out


def _dominant(img_path: Path, k: int = 8) -> list[tuple[str, float]]:
    """그림의 채도 있는 대표색 [(hex, 비율)] — 흰·검·회색은 뺀다(키 컬러 후보가 아니다)."""
    from PIL import Image
    im = Image.open(img_path).convert("RGB")
    im.thumbnail((240, 240))
    q = im.quantize(colors=k, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()[: k * 3]
    counts = sorted(q.getcolors() or [], reverse=True)
    total = sum(c for c, _ in counts) or 1
    out = []
    for c, idx in counts:
        r, g, b = pal[idx * 3: idx * 3 + 3]
        h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        if s < 0.25 or l > 0.85 or l < 0.15:
            continue
        out.append((f"#{r:02X}{g:02X}{b:02X}", c / total))
    return out


def _close(a: str, b: str) -> bool:
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return abs(ra - rb) + abs(ga - gb) + abs(ba - bb) < 60


def candidates(run: Path, limit: int = 4) -> list[dict]:
    """레퍼런스 그림에서 키 컬러 후보 — [{hex, share, from}]. 비중 큰 순, 비슷한 색은 하나로."""
    pool: dict[str, dict] = {}
    for img in _ref_images(run):
        try:
            cols = _dominant(img)
        except Exception:
            continue
        for hx, share in cols:
            key = next((k for k in pool if _close(k, hx)), None)
            if key:
                pool[key]["share"] += share
                if img.name not in pool[key]["from"]:
                    pool[key]["from"].append(img.name)
            else:
                pool[hx] = {"hex": hx, "share": share, "from": [img.name]}
    ranked = sorted(pool.values(), key=lambda x: -x["share"])[:limit]
    for c in ranked:
        c["share"] = round(c["share"], 3)
    return ranked


def skin_options(skins_dir: Path) -> list[dict]:
    """스킨 창고에서 강조색이 있는 스킨 — [{name, label, hex}]. 중립은 따로 보인다."""
    out = []
    for f in sorted(Path(skins_dir).glob("*.json")):
        if f.stem == "_neutral":
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        acc = (d.get("colors") or {}).get("accent")
        meta = d.get("_meta") or {}
        if acc:
            out.append({"name": f.stem, "label": meta.get("label") or f.stem, "hex": "#" + str(acc).lstrip("#").upper()})
    return out


def view(run: Path, skins_dir: Path) -> dict:
    doc = load(run)
    cands = candidates(run)
    return {"current": doc, "candidates": cands, "skins": skin_options(skins_dir),
            "refs": [str(p.relative_to(run)).replace("\\", "/") for p in _ref_images(run)],
            "conflict": conflict_note(run, skins_dir, cands),
            "cover": {**cover_tone(run, skins_dir), "recommend": cover_recommend(run, skins_dir), "options": COVER_TONES}}


# --- 표지 밝기(마찰 111·112, 1.29) — 키 컬러가 표지 바탕이 되고, 밝게/어둡게는 사람이 고른다(추천이 기본) -----

COVER_TONES = {"dark": "어둡게(키 컬러 바탕 · 흰 글자)", "light": "밝게(흰 바탕 · 키 컬러 띠)"}


def _lum(hx: str) -> float:
    r, g, b = (int(hx[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _mean_lum(img_path: Path) -> float:
    from PIL import Image
    im = Image.open(img_path).convert("L")
    im.thumbnail((120, 120))
    px = list(im.getdata())
    return sum(px) / (255 * max(1, len(px)))


def cover_recommend(run: Path, skins_dir: "Path | None" = None) -> dict:
    """표지 밝기 추천 {tone, why} — ①전체 룩 레퍼런스 첫 장(대개 표지)의 밝기 ②고른 색의 밝기 ③없으면 어둡게(종전)."""
    imgs = [p for p in _ref_images(run) if "global" in p.parts]
    if imgs:
        try:
            m = _mean_lum(imgs[0])
            tone = "dark" if m < 0.5 else "light"
            return {"tone": tone, "why": f"레퍼런스 첫 장({imgs[0].name})이 {'어두운' if tone == 'dark' else '밝은'} 바탕이라"}
        except Exception:
            pass
    pick = chosen_hex(run, skins_dir)
    if pick:
        tone = "dark" if _lum(pick) < 0.45 else "light"
        return {"tone": tone, "why": f"고른 색({pick})이 {'짙어 바탕으로 쓰기 좋아서' if tone == 'dark' else '밝아 흰 바탕에 띠로 쓰는 편이 글이 잘 읽혀서'}"}
    return {"tone": "dark", "why": "정한 색·레퍼런스가 없어 종전대로"}


def cover_tone(run: Path, skins_dir: "Path | None" = None) -> dict:
    """실제로 쓸 표지 밝기 {tone, by: human|recommend, why}."""
    c = (load(run) or {}).get("cover") or {}
    if c.get("tone") in COVER_TONES:
        return {"tone": c["tone"], "by": "human", "why": "사람이 골랐다"}
    return {**cover_recommend(run, skins_dir), "by": "recommend"}


def set_cover(run: Path, tone: "str | None", by: str = "dashboard") -> dict:
    """표지 밝기를 남긴다. tone=None이면 추천대로(기록을 지운다)."""
    if tone is not None and tone not in COVER_TONES:
        raise LookError("표지는 dark · light 중 하나")
    doc = load(run) or {"_note": "사람 전속 기록 — run 화면 「룩 정하기」에서 고른 것. 세션이 대신 채우지 않는다."}
    if tone is None:
        doc.pop("cover", None)
    else:
        doc["cover"] = {"tone": tone, "by": by, "at": dt.datetime.now().isoformat(timespec="seconds")}
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def _darken(hx: str, k: float = 0.45) -> str:
    r, g, b = (int(hx[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02X%02X%02X" % tuple(int(c * (1 - k)) for c in (r, g, b))


def cover_style(run: Path, skins_dir: "Path | None" = None) -> "dict | None":
    """조립(표지)에 쓸 {cls, vars}. look.json이 없는 run은 None(종전 표지 그대로 — 옛 덱 바이트 보존)."""
    if not path(run).is_file():
        return None
    t = cover_tone(run, skins_dir)["tone"]
    key = (load(run) or {}).get("key")   # 키 컬러를 골랐으면 그것이 표지 바탕, 아니면 스킨 대표색(종전)
    a, b = (_darken(key), key) if key else ("var(--ink-deep)", "var(--ink)")
    scrim = (f"rgba({','.join(str(int(_darken(key, .55)[i:i + 2], 16)) for i in (1, 3, 5))},.55)" if key
             else "rgba(15,36,56,.55)")
    return {"cls": "cv-" + t, "vars": f";--cv-a:{a};--cv-b:{b};--cv-scrim:{scrim}"}


def _far(a: str, b: str) -> bool:
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return abs(ra - rb) + abs(ga - gb) + abs(ba - bb) >= 120


def chosen_hex(run: Path, skins_dir: "Path | None" = None) -> "str | None":
    """사람이 고른 색 — 키 컬러, 또는 스킨의 강조색."""
    doc = load(run) or {}
    if doc.get("key"):
        return doc["key"]
    if doc.get("skin") and skins_dir is not None:
        return next((s["hex"] for s in skin_options(skins_dir) if s["name"] == doc["skin"]), None)
    return None


def conflict_note(run: Path, skins_dir: "Path | None" = None, cands: "list[dict] | None" = None) -> "str | None":
    """1.28(마찰 114⑴): 전체 룩 레퍼런스 색과 사람이 고른 색(키 컬러·스킨)이 멀면 한 줄로 알린다(막지 않는다).

    그림 장은 레퍼런스를 따른다(사용자 결정) — 그래서 크롬(표지·제목 띠·강조)은 고른 색, 그림은 레퍼런스 색으로 따로 논다."""
    if not _ref_images(run):
        return None
    pick = chosen_hex(run, skins_dir)
    cands = candidates(run) if cands is None else cands
    top = [c["hex"] for c in cands[:3]]
    if not pick or not top or not all(_far(pick, h) for h in top):
        return None
    return (f"레퍼런스 그림의 색({' · '.join(top)})과 고른 색({pick})이 다릅니다. 그림 장은 레퍼런스를 따라 그 색·질감으로 "
            "그려지고, 표지·제목 띠·강조는 고른 색이라 둘이 따로 보일 수 있습니다. 맞추려면 위 레퍼런스 색 후보에서 고르세요"
            "(그대로 두어도 됩니다).")


def record(run: Path, choice: dict, *, skins_dir: Path, by: str = "dashboard") -> dict:
    """사람이 고른 룩을 남기고 계약 채널에 넣는다. choice = {kind: ref|manual|skin|neutral, hex?, skin?, from?}."""
    run = Path(run)
    kind = str((choice or {}).get("kind") or "")
    now = dt.datetime.now().isoformat(timespec="seconds")
    doc: dict[str, Any] = {"_note": "사람 전속 기록 — run 화면 「룩 정하기」에서 고른 키 컬러. 세션이 대신 채우지 않는다.",
                           "kind": kind, "by": by, "at": now}
    if (load(run) or {}).get("cover"):   # 1.29: 표지 밝기 선택은 색을 바꿔도 남긴다
        doc["cover"] = load(run)["cover"]
    if kind in ("ref", "manual"):
        doc["key"] = norm_hex(choice.get("hex"))
        if choice.get("from"):
            doc["from"] = str(choice["from"])
        _set_accent(run, doc["key"])
        _set_brief_skin(run, None, only_if=None)
    elif kind == "skin":
        name = str(choice.get("skin") or "")
        if not (Path(skins_dir) / f"{name}.json").is_file() or name == "_neutral":
            raise LookError(f"스킨이 없다: {name}")
        doc["skin"] = name
        _set_accent(run, None)
        _set_brief_skin(run, name)
    elif kind == "neutral":
        _set_accent(run, None)
        _set_brief_skin(run, None, only_if=None)
    else:
        raise LookError("kind는 ref · manual · skin · neutral 중 하나")
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def _set_accent(run: Path, hex_or_none: "str | None") -> None:
    p = Path(run) / OVERRIDES
    try:
        ov = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except (OSError, ValueError):
        ov = {}
    colors = dict(ov.get("colors") or {})
    if hex_or_none:
        colors["accent"] = hex_or_none.lstrip("#")
    else:
        colors.pop("accent", None)
    if colors:
        ov["colors"] = colors
    else:
        ov.pop("colors", None)
    if ov:
        p.write_text(json.dumps(ov, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    elif p.is_file():
        p.unlink()


def _set_brief_skin(run: Path, name: "str | None", only_if: Any = "always") -> None:
    p = Path(run) / "design_brief.json"
    if not p.is_file():
        if name:   # 브리핑이 아직 없으면 룩 기록만 남는다 — 브리핑이 생길 때 look.json을 읽어 채운다
            return
        return
    try:
        brief = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    skin = dict(brief.get("skin") or {})
    if (skin.get("value") or None) == (name or None):
        return
    skin["value"] = name
    skin["source"] = "look.json (run 화면 룩 정하기)" if name else skin.get("source")
    brief["skin"] = skin
    p.write_text(json.dumps(brief, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def key_color(run: Path) -> "str | None":
    doc = load(run) or {}
    return doc.get("key")


def prompt_block(run: Path, kind: str = "drawn") -> str:
    """그림·맞춤장 지시문에 싣는 색 한 단락(마찰 90) — 키 컬러를 정했을 때만.

    1.27(마찰 108): 그림 장(kind="image")에는 「나머지는 무채색」을 걸지 않는다 — 이 한 줄이 그림을 남색 하나의
    펜 스케치로 몰았다. 강조색은 핵심 강조·바깥 칸에 쓰고, 그림 속 사물은 제 색으로 둔다(lecture 덱 방식).
    맞춤장(kind="drawn", HTML 조판)은 종전대로 무채색 + 강조색."""
    k = key_color(run)
    if not k:
        return ""
    if kind == "image":
        # 1.41(마찰 148): 「강조색은 하나다」가 그림 전체 색을 한 계열로 눌렀다 — 강조색은 강조 자리에만,
        # 의미가 갈리는 것(상태·전후·주체·단계)은 서로 다른 색으로. 이 장 배경 계획의 강조색 대신 이 색을 쓴다.
        return ("## 키 컬러와 색 규칙 (사람이 정함 — run 화면 룩 정하기)\n"
                f"- 강조색(키 컬러)은 **{k}**다 — 핵심 강조와 바깥 칸(테두리·칸 머리·옅은 바탕)에 쓴다. 위 「이 장의 배경」에 "
                "다른 강조색이 적혀 있어도 이 색이 이긴다.\n"
                "- 의미가 갈리는 것(좋음/나쁨·전/후·사람/AI·단계·주체 등)은 **서로 다른 색**으로 구분한다 — 강조색 하나로 "
                "모든 칸·아이콘을 칠하지 않는다. 그림 속 사물은 제 색으로 그린다.\n"
                "- 여러 색을 쓰되 채도·밝기를 맞춰 강조색과 어울리게 한다. 바탕은 밝게.\n"
                "- 레퍼런스 그림에서는 선·채색 방식·질감·상자 처리를 빌리고, 색 자체는 이 규칙을 따른다.")
    head = ("## 키 컬러 (사람이 정함 — run 화면 룩 정하기)\n"
            f"- 강조색은 **{k}** 하나다. 레퍼런스 그림의 색이 달라도 이 색을 쓴다(레퍼런스는 구성·질감·상자 처리만 빌린다).\n")
    return head + "- 나머지는 무채색(검정·회색·흰색)과 이 색의 옅은 톤만 쓴다."


# --- 레퍼런스 한 칸(마찰 86·87, 1.23) — 웹에서 경로를 붙여 넣어 쓰임새대로 들인다 -----------------------------

USES = {   # 1.30(마찰 115·116): 어느 단계가 쓰는지 꼬리표
    "layout": "구성(배치) — 06 장 표·뼈대가 씀 · 장을 모르면 비우세요(06 장 표가 장마다 맞는 쪽을 찾습니다)",
    "look": "전체 룩 — 07 테마(키 컬러 후보·표지 밝기 추천)와 그림·맞춤장 지시문의 룩",
    "style": "그림체 — 09 그림 장을 그리는 방식",
    "drawn": "맞춤장 참고 — 맞춤장을 짤 때",
    # 1.41(마찰 149): 카드 한 칸·칸 머리·하단 띠처럼 상자 모양만 — 그림 장(09)과 맞춤장이 씀, 뼈대는 다시 정하지 않는다
    "box": "상자 — 카드·칸 머리·띠 처리(테두리·그림자·질감) · 09 그림 장과 맞춤장이 씀 · 배치는 안 빌림",
}
USE_SHORT = {"layout": "구성", "look": "전체 룩", "style": "그림체", "drawn": "맞춤장 참고", "box": "상자"}
POOL_DIR = "imagedeck_refs/layout_pool"   # 1.30(마찰 118): 장을 정하지 않은 구성 레퍼런스 — 06 장 표 후보로만 쓴다
DRAWN_REFS = "drawn/_refs.json"
_IMG = (".png", ".jpg", ".jpeg", ".webp")


def parse_pages(text: Any) -> list[int]:
    out: list[int] = []
    for part in str(text or "").replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


SUGGEST_FILE = "ref_suggest.json"   # 1.33(마찰 127): 세션이 쓰는 쪽별 쓰임새 추천 — 웹이 미리 골라 보여 주고, 넣기는 사람이 누른다


def suggestion(run: Path) -> "dict | None":
    """세션 추천 {source, pages:{쪽: [쓰임새]}, note} — 형식이 틀리면 None(웹은 조용히 안 보인다)."""
    p = Path(run) / SUGGEST_FILE
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or not str(doc.get("source") or "").strip():
        return None
    pages: dict[str, list[str]] = {}
    crops: dict[str, list[dict]] = {}
    for k, v in (doc.get("pages") or {}).items():
        if not str(k).isdigit():
            continue
        if isinstance(v, dict):   # 1.38(마찰 136): {"uses": [...], "crops": [{x,y,w,h,use,note}]} — 쪽 비율 네모
            cs = []
            for c in (v.get("crops") or []):
                nc = _norm_crops([c]) if isinstance(c, dict) else []
                if nc:
                    cs.append({**nc[0], "use": c.get("use") if c.get("use") in USES else "style"})
            if cs:
                crops[str(int(k))] = cs
            v = list(v.get("uses") or []) + [c["use"] for c in cs]
        if isinstance(v, list):
            us = list(dict.fromkeys(u for u in v if u in USES))
            if us:
                pages[str(int(k))] = us
    uses = [u for u in doc.get("uses") or [] if u in USES]   # 그림 파일 한 장이면 쪽 없이 쓰임새만
    if not pages and not uses:
        return None
    return {"source": str(doc["source"]).strip().strip('"'), "pages": pages, "uses": uses, "crops": crops,
            "note": str(doc.get("note") or ""), "exists": Path(str(doc["source"]).strip().strip('"')).is_file()}


UPLOAD_DIR = "_uploads"


def pending_uploads(run: Path) -> list[dict]:
    """1.34(마찰 128): 사람이 웹에 올렸지만 아직 넣지 않았고, 세션 추천도 없는 파일 — 세션이 쪽마다 보고 추천을 쓸 차례.
    [{path, pages, thumbs_dir}]"""
    run = Path(run)
    d = run / UPLOAD_DIR
    if not d.is_dir():
        return []
    sg = suggestion(run)
    sg_src = Path(sg["source"]).name if sg else None
    added = " ".join(str(p.name) for sub in ("imagedeck_refs", "drawn/_refs") for p in (run / sub).rglob("*") if p.is_file()) \
        if any((run / sub).is_dir() for sub in ("imagedeck_refs", "drawn/_refs")) else ""
    out = []
    for f in sorted(d.iterdir()):
        if not f.is_file() or f.suffix.lower() not in _IMG + (".pdf",):
            continue
        stem = re.sub(r"[^\w가-힣.\-]+", "_", f.stem)
        if f.name == sg_src or (stem and stem in added):
            continue
        th = page_thumbs(run, str(f)) if f.suffix.lower() == ".pdf" else {"pages": 0, "thumbs": []}
        out.append({"path": str(f), "pages": th["pages"],
                    "thumbs_dir": str((run / th["thumbs"][0]).parent) if th["thumbs"] else ""})
    return out   # 1.30(마찰 122): 웹에서 올린 레퍼런스 원본과 쪽 썸네일


def save_upload(run: Path, name: str, data: bytes) -> Path:
    """웹에서 올린 파일을 run 안에 저장한다(브라우저는 전체 경로를 주지 않는다 — 내용을 받는다)."""
    name = re.sub(r"[^\w가-힣.\-\[\]]+", "_", Path(str(name or "upload")).name) or "upload"
    if Path(name).suffix.lower() not in _IMG + (".pdf",):
        raise LookError(f"그림({'/'.join(_IMG)})이나 PDF만 받습니다: {name}")
    if len(data) > 60 * 1024 * 1024:
        raise LookError("60MB가 넘는 파일은 받지 않습니다")
    d = Path(run) / UPLOAD_DIR
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return d / name


def page_thumbs(run: Path, source: str, limit: int = 60) -> dict:
    """PDF 쪽 썸네일 — {pages, thumbs:[run 기준 상대 경로]}. 그림이면 쪽 없음. 쪽을 눈으로 보고 고르게(마찰 122)."""
    import hashlib
    src = Path(str(source or "").strip().strip('"'))
    if not src.is_file():
        raise LookError(f"파일이 없습니다: {src}")
    if src.suffix.lower() != ".pdf":
        return {"pages": 0, "thumbs": []}
    try:
        import pymupdf  # type: ignore
    except ImportError:
        import fitz as pymupdf  # type: ignore
    key = hashlib.sha1(f"{src.resolve()}|{src.stat().st_mtime_ns}".encode("utf-8")).hexdigest()[:12]
    d = Path(run) / UPLOAD_DIR / "_thumbs" / key
    doc = pymupdf.open(str(src))
    try:
        n = doc.page_count
        out = []
        for i in range(min(n, limit)):
            f = d / f"p{i + 1:02d}.png"
            if not f.is_file():
                d.mkdir(parents=True, exist_ok=True)
                f.write_bytes(doc[i].get_pixmap(matrix=pymupdf.Matrix(0.3, 0.3)).tobytes("png"))
            out.append(f.relative_to(Path(run)).as_posix())
        return {"pages": n, "thumbs": out}
    finally:
        doc.close()


def page_big(run: Path, source: str, pg: int) -> str:
    """1.41(마찰 142): 잘라 넣기 네모를 크게 보고 고치는 창의 쪽 그림(run 기준 상대 경로). 그림 파일이면 그 파일을 run 안에 둔다."""
    import hashlib
    src = Path(str(source or "").strip().strip('"'))
    if not src.is_file():
        raise LookError(f"파일이 없습니다: {src}")
    key = hashlib.sha1(f"{src.resolve()}|{src.stat().st_mtime_ns}".encode("utf-8")).hexdigest()[:12]
    d = Path(run) / UPLOAD_DIR / "_thumbs" / key
    f = d / f"big_p{int(pg):02d}.png"
    if not f.is_file():
        d.mkdir(parents=True, exist_ok=True)
        if src.suffix.lower() == ".pdf":
            f.write_bytes(dict(_pdf_pages_png(src, [int(pg)])).popitem()[1])
        else:
            f.write_bytes(src.read_bytes())
    return f.relative_to(Path(run)).as_posix()


def _pdf_pages_png(src: Path, pages: list[int]) -> list[tuple[str, bytes]]:
    try:
        import pymupdf  # type: ignore
    except ImportError:
        import fitz as pymupdf  # type: ignore
    doc = pymupdf.open(str(src))
    try:
        out = []
        for pg in pages:
            if not 1 <= pg <= doc.page_count:
                raise LookError(f"{src.name}은 {doc.page_count}쪽이다 - {pg}쪽은 없다")
            out.append((f"{src.stem}_p{pg:02d}.png", doc[pg - 1].get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")))
        return out
    finally:
        doc.close()


def drawn_refs(run: Path) -> list[dict]:
    try:
        d = json.loads((Path(run) / DRAWN_REFS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [i for i in (d.get("items") or []) if isinstance(i, dict)]


def drawn_refs_for(run: Path, n: Any) -> list[dict]:
    """그 맞춤장에 쓸 참고 그림 — 맞춤장 참고(그 장 또는 전체) + 전체 룩 레퍼런스."""
    n = str(n)
    out = [dict(i, path=f"drawn/_refs/{i['file']}", why=i.get("note") or "맞춤장 참고")
           for i in drawn_refs(run) if i.get("slides") == "all" or n in (i.get("slides") or [])]
    g = Path(run) / "imagedeck_refs" / "global"
    if g.is_dir():
        out += [{"file": p.name, "path": f"imagedeck_refs/global/{p.name}", "why": "전체 룩 레퍼런스"}
                for p in sorted(g.iterdir()) if p.suffix.lower() in _IMG]
    try:   # 1.41(마찰 149): 상자 레퍼런스도 맞춤장에 — 카드·칸 머리 모양을 같게
        import body_refs  # sibling
        out += [{"file": i["file"], "path": f"{body_refs.BODY_DIR}/{i['file']}",
                 "why": "상자 처리(카드·칸 머리·띠 모양만)" + (f" — {i['note']}" if i.get("note") else "")}
                for i in body_refs.load(run)["items"] if "box" in (i.get("roles") or [])
                and (i.get("slides") == "all" or n in [str(x) for x in i.get("slides") or []])]
    except Exception:
        pass
    return out


def _norm_crops(crops: Any) -> list[dict]:
    """[{x,y,w,h}] 쪽 비율(0~1). 이상한 것은 버린다."""
    out = []
    for c in crops or []:
        try:
            x, y, w, h = (float(c[k]) for k in ("x", "y", "w", "h"))
        except (KeyError, TypeError, ValueError):
            continue
        x, y = max(0.0, min(1.0, x)), max(0.0, min(1.0, y))
        w, h = max(0.0, min(1.0 - x, w)), max(0.0, min(1.0 - y, h))
        if w >= .03 and h >= .03:
            out.append({"x": x, "y": y, "w": w, "h": h, **({"note": str(c["note"])} if c.get("note") else {})})
    return out


def crop_pages(run: Path, source: str, pg: int, crops: list[dict]) -> list[Path]:
    """1.38(마찰 136): PDF 한 쪽(또는 그림 한 장)에서 네모 자리만 잘라 그림 파일로 둔다 — 그림체는 삽화만 넣어야 잘 먹힌다."""
    from PIL import Image
    import io
    src = Path(str(source).strip().strip('"'))
    if src.suffix.lower() == ".pdf":
        data = dict(_pdf_pages_png(src, [int(pg)]))
        im = Image.open(io.BytesIO(next(iter(data.values())))).convert("RGB")
    else:
        im = Image.open(src).convert("RGB")
    W, H = im.size
    d = Path(run) / UPLOAD_DIR / "_crops"
    d.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w가-힣.\-]+", "_", src.stem)
    out = []
    for k, c in enumerate(crops, 1):
        box = (int(c["x"] * W), int(c["y"] * H), int((c["x"] + c["w"]) * W), int((c["y"] + c["h"]) * H))
        f = d / f"{stem}_p{int(pg):02d}_c{k}.png"
        im.crop(box).save(f)
        out.append(f)
    return out


def add_ref(run: Path, source: str, use: str, *, pages: Any = "", to: str = "all", note: str = "",
            crops: Any = None) -> dict:
    """레퍼런스를 쓰임새대로 들인다 — 기존 저장소를 그대로 쓴다(전체 룩=imagedeck_refs/global,
    구성·그림체=body_refs, 맞춤장 참고=drawn/_refs)."""
    run = Path(run)
    src = Path(str(source or "").strip().strip('"'))
    if not src.is_file():
        raise LookError(f"파일이 없다: {src}")
    if use not in USES:
        raise LookError(f"쓰임새는 {', '.join(USES)} 중 하나")
    pg = parse_pages(pages)
    is_pdf = src.suffix.lower() == ".pdf"
    if is_pdf and pg:   # 1.42(마찰 155): 웹 「넣기」도 원본 문서를 기록 — 테마 지시문 (7)이 문서 전체를 펼친다
        try:
            import background_plan  # sibling
            background_plan.register_source(run, src, pg)
        except Exception:
            pass
    cr = _norm_crops(crops)
    if cr:   # 1.38(마찰 136): 네모 자리만 잘라 넣는다 — 잘라 낸 조각마다 그림 한 장으로
        if is_pdf and len(pg) != 1:
            raise LookError("잘라 넣기는 한 쪽씩 합니다(쪽 번호 하나)")
        files: list[str] = []
        for f, c in zip(crop_pages(run, str(src), pg[0] if pg else 1, cr), cr):
            got = add_ref(run, str(f), use, to=to, note=c.get("note") or note)   # 1.41(마찰 147): 세션 추천 메모를 조각마다
            files += got["files"]
        return {"use": use, "files": files, "cropped": len(cr)}
    if is_pdf and not pg:
        raise LookError("PDF는 쪽 번호를 넣어 주세요(예: 1,4,13 또는 3-5)")
    if not is_pdf and src.suffix.lower() not in _IMG:
        raise LookError(f"그림({'/'.join(_IMG)})이나 PDF만 받는다: {src.name}")
    if use == "layout" and str(to or "").strip() in ("", "all", "전체"):
        # 1.30(마찰 118): 장을 모르는 구성 — 모든 장에 못 박지 않고 06 레퍼런스 장 표의 후보로만 둔다
        files = _pdf_pages_png(src, pg) if is_pdf else [(src.name, src.read_bytes())]
        dest = run / POOL_DIR
        dest.mkdir(parents=True, exist_ok=True)
        names = []
        for name, data in files:
            name = re.sub(r"[^\w가-힣.\-]+", "_", name)
            (dest / name).write_bytes(data)
            names.append(name)
        return {"use": use, "files": names, "pool": True}
    if use in ("layout", "style", "box"):
        import body_refs  # sibling
        try:
            got = body_refs.add(run, src, {"layout": "구성", "style": "그림체", "box": "상자"}[use], to or "all",
                                pages=pg or None, note=note)
        except body_refs.BodyRefError as exc:
            raise LookError(str(exc)) from exc
        return {"use": use, "files": [g["file"] for g in got]}
    files = _pdf_pages_png(src, pg) if is_pdf else [(src.name, src.read_bytes())]
    dest = run / ("imagedeck_refs/global" if use == "look" else "drawn/_refs")
    dest.mkdir(parents=True, exist_ok=True)
    names = []
    for name, data in files:
        name = re.sub(r"[^\w가-힣.\-]+", "_", name)
        (dest / name).write_bytes(data)
        names.append(name)
    if use == "drawn":
        slides: Any = "all"
        if str(to or "all").strip() not in ("all", "전체", ""):
            slides = [str(x) for x in parse_pages(to)]
        items = drawn_refs(run)
        nid = max([int(i.get("id") or 0) for i in items], default=0) + 1
        for k, name in enumerate(names):
            items = [i for i in items if i.get("file") != name]
            items.append({"id": nid + k, "file": name, "slides": slides, "note": note.strip()})
        (run / DRAWN_REFS).write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {"use": use, "files": names}


def drop_ref(run: Path, use: str, key: str) -> None:
    run = Path(run)
    if use == "pool":   # 1.30(마찰 118)
        f = run / POOL_DIR / Path(str(key)).name
        if f.is_file():
            f.unlink()
        return
    if use == "look":
        p = run / "imagedeck_refs" / "global" / Path(key).name
        if p.is_file():
            p.unlink()
    elif use == "drawn":
        items = [i for i in drawn_refs(run) if i.get("file") != key]
        (run / DRAWN_REFS).write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        p = run / "drawn" / "_refs" / Path(key).name
        if p.is_file():
            p.unlink()
    elif use in ("layout", "style", "box"):
        import body_refs  # sibling
        body_refs.drop(run, int(key))
    else:
        raise LookError(f"쓰임새는 {', '.join(USES)} 중 하나")


def list_refs(run: Path) -> dict:
    run = Path(run)
    g = run / "imagedeck_refs" / "global"
    look_files = [p.name for p in sorted(g.iterdir())] if g.is_dir() else []
    try:
        import body_refs  # sibling
        body = body_refs.load(run).get("items") or []
    except Exception:
        body = []
    pd = run / POOL_DIR
    pool_files = [p.name for p in sorted(pd.iterdir())] if pd.is_dir() else []
    return {"pool": [{"file": f, "path": f"{POOL_DIR}/{f}"} for f in pool_files if Path(f).suffix.lower() in _IMG],
            "look": [{"file": f, "path": f"imagedeck_refs/global/{f}"} for f in look_files if Path(f).suffix.lower() in _IMG],
            "body": [{"id": b.get("id"), "file": b.get("file"), "roles": b.get("roles"), "slides": b.get("slides"),
                      "note": b.get("note")} for b in body if isinstance(b, dict)],
            "drawn": drawn_refs(run), "uses": USES, "short": USE_SHORT, "suggest": suggestion(run)}
