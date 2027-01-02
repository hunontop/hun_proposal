# -*- coding: utf-8 -*-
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


_LOGO_WORDS = ("logo", "로고", "ci", "bi", "심벌", "symbol")


def _solid(img: Path, least: float = .015, pure: float = .7) -> "str | None":
    from PIL import Image
    im = Image.open(img).convert("RGB")
    im.thumbnail((480, 480), Image.Resampling.NEAREST)
    total, bins = im.width * im.height, {}
    for n, px in im.getcolors(total) or []:
        b = bins.setdefault(tuple(v >> 3 for v in px), [0, 0, px])
        b[0] += n
        if n > b[1]:
            b[1:] = [n, px]
    for n, top, px in sorted(bins.values(), reverse=True):
        if n < least * total:
            break
        _, l, s = colorsys.rgb_to_hls(*(v / 255 for v in px))
        hx = "#%02X%02X%02X" % px
        if top >= pure * n and s >= .25 and l >= .15 and _on_white(hx) >= 4.5:
            return hx
    return None


def _top_color(img: Path) -> "str | None":
    try:
        cols = _dominant(img)
        top = cols[0][0] if cols else None
        return top if top and _on_white(top) >= 4.5 else _solid(img) or top
    except Exception:
        return None


def _ref_sources(run: Path) -> list[dict]:
    import ref_table
    out = []
    try:
        rows = [r for r in ref_table.rows(run) if r.get("page") is not None]
        look_done = "look" in ref_table.load(run)["confirmed"]
    except Exception:
        rows, look_done = [], False
    for i, r in enumerate(rows, 1):
        if not r.get("thumb"):
            continue
        hx = _top_color(Path(run) / r["thumb"])
        if hx:
            where = r["name"] + (f" {r['page']}쪽" if r.get("page") else "")
            lk = (r.get("cells") or {}).get("look")
            out.append({"group": "ref", "kind": "ref", "hex": hx, "n": i, "label": f"레퍼런스 {i} 추천색", "from": where,
                        "short": f"{r['page']}쪽" if r.get("page") else r["name"],
                        "_page": r.get("page"), "_w": 2 if lk == "added" else 1 if lk == "rec" and not look_done else 0})
    if not rows:
        for i, c in enumerate(candidates(run), 1):
            fr = c.get("from") or []
            out.append({"group": "ref", "kind": "ref", "hex": c["hex"], "label": f"전에 넣은 레퍼런스 색 {i}",
                        "from": ", ".join(fr), "short": f"그림 {len(fr)}개에서"})
    return out


def _client_sources(run: Path) -> list[dict]:
    try:
        res = json.loads((Path(run) / "institution_research.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    colors = ((res.get("brand_tokens") or {}).get("colors") or {}) if isinstance(res, dict) else {}
    who = str(res.get("institution") or "발주처").strip()
    out = []
    for key, word in (("primary", "대표색"), ("accent", "보조색")):
        try:
            hx = norm_hex(colors.get(key))
        except LookError:
            continue
        if not any(o["hex"] == hx for o in out):
            out.append({"group": "client", "kind": "client", "hex": hx, "label": f"발주처 {word}", "from": f"{who} · 발주처 조사"})
    return out


def _company_sources(run: Path) -> list[dict]:
    out = []
    try:
        import company
        cid = (company.load_selection(run) or {}).get("company_id")
        prof = company.load(cid) if cid else None
    except Exception:
        prof = None
    for c in (prof or {}).get("brand_colors") or []:
        hx = c.get("hex") if isinstance(c, dict) else c
        try:
            hx = norm_hex(hx)
        except LookError:
            continue
        out.append({"group": "company", "kind": "company", "hex": hx, "label": "회사 고유색상",
                    "from": (c.get("label") if isinstance(c, dict) else None) or "회사 정보"})
    d = Path(run) / "our_info" / "files"
    if d.is_dir():
        for f in sorted(d.iterdir()):
            words = set(re.split(r"[^0-9a-z가-힣]+", f.stem.lower())) | {f.stem.lower()}
            if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and (words & set(_LOGO_WORDS) or "로고" in f.stem):
                hx = _top_color(f)
                if hx and not any(o["hex"] == hx for o in out):
                    out.append({"group": "company", "kind": "company", "hex": hx, "label": "회사 고유색상", "from": f"{f.name}(로고)"})
    return out


def _body_pages(run: Path) -> set:
    try:
        import page_structure
        return set(page_structure._page_list(page_structure.roles(Path(run)).get("body")))
    except Exception:
        return set()


def sources(run: Path) -> list[dict]:
    refs = _ref_sources(run)
    out = refs + _client_sources(run) + _company_sources(run)
    if out:
        body = _body_pages(run)
        best = max(refs, key=lambda o: (o.get("_w", 0), _on_white(o["hex"]) >= 4.5, o.get("_page") in body)) if refs else out[0]
        best["rec"] = True
        best["why"] = ("「전체 디자인」으로 넣은 레퍼런스라서" if best.get("_w") == 2 else
                       "「전체 디자인」 추천 레퍼런스라서" if best.get("_w") == 1 else
                       "첫 레퍼런스라서" if best["group"] == "ref" else
                       "레퍼런스가 없어 발주처 색으로" if best["group"] == "client" else "레퍼런스·발주처 색이 없어 회사 색으로")
        if refs and best.get("_page") in body:
            best["why"] += " · 본문 쪽의 색"
        if refs and _on_white(best["hex"]) < 4.5:
            best["why"] += " · 옅은 색이라 흰 글자를 얹으면 읽기 어렵습니다"
    for o in out:
        o.pop("_w", None)
        o.pop("_page", None)
    return out


def recommended(run: Path) -> "dict | None":
    if (load(run) or {}).get("kind"):
        return None
    r = next((s for s in sources(run) if s.get("rec")), None)
    return {k: r.get(k) or "" for k in ("hex", "from", "kind", "label")} if r else None


def _hue_gap(a: str, b: str) -> float:
    h = [colorsys.rgb_to_hls(*(int(x[i:i + 2], 16) / 255 for i in (1, 3, 5)))[0] for x in (a, b)]
    d = abs(h[0] - h[1])
    return min(d, 1 - d) * 360


def _on_white(hx: str) -> float:
    lin = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in (int(hx[i:i + 2], 16) / 255 for i in (1, 3, 5))]
    return 1.05 / (.2126 * lin[0] + .7152 * lin[1] + .0722 * lin[2] + .05)


def point_recommended(run: Path) -> "dict | None":
    src = sources(run)
    main = key_color(run) or next((s["hex"] for s in src if s.get("rec")), None)
    if not main:
        return None
    for s in sorted(src, key=lambda x: x["group"] == "ref"):
        if _hue_gap(main, s["hex"]) >= 60 and _on_white(s["hex"]) >= 4.5:
            return {"hex": s["hex"], "why": f"{s['label']} — 메인 색과 뚜렷이 다르고 흰 바탕에서 잘 읽힌다"}
    h = (colorsys.rgb_to_hls(*(int(main[i:i + 2], 16) / 255 for i in (1, 3, 5)))[0] + .42) % 1
    light = .5
    while light > .15:
        hx = "#" + "".join(f"{round(c * 255):02X}" for c in colorsys.hls_to_rgb(h, light, .72))
        if _on_white(hx) >= 4.5:
            return {"hex": hx, "why": "메인 색의 반대쪽 색상을 흰 바탕에서 읽히는 밝기로 맞춘 색"}
        light -= .03
    return None


def applied_default(run: Path) -> "dict | None":
    if (load(run) or {}).get("kind"):
        return None
    try:
        doc = json.loads((Path(run) / "design_contract.json").read_text(encoding="utf-8"))
        d = (doc.get("meta") or {}).get("accent_recommended")
        return d if isinstance(d, dict) and norm_hex(d.get("hex")) else None
    except (OSError, ValueError, AttributeError):
        return None


def view(run: Path, skins_dir: Path) -> dict:
    doc = load(run)
    cands = candidates(run)
    return {"current": doc, "candidates": cands, "sources": sources(run), "skins": skin_options(skins_dir),
            "refs": [str(p.relative_to(run)).replace("\\", "/") for p in _ref_images(run)],
            "point_rec": point_recommended(run),
            "applied": applied_default(run),
            "conflict": conflict_note(run, skins_dir, cands),
            "cover": {**cover_tone(run, skins_dir), "recommend": cover_recommend(run, skins_dir), "options": COVER_TONES}}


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
    c = (load(run) or {}).get("cover") or {}
    if c.get("tone") in COVER_TONES:
        return {"tone": c["tone"], "by": "human", "why": "사람이 골랐다"}
    return {**cover_recommend(run, skins_dir), "by": "recommend"}


def set_cover(run: Path, tone: "str | None", by: str = "dashboard") -> dict:
    if tone is not None and tone not in COVER_TONES:
        raise LookError("표지는 dark · light 중 하나")
    doc = load(run) or {"_note": "사람 전속 기록 — run 화면 「룩 정하기」에서 고른 것. 에이전트가 대신 채우지 않는다."}
    if tone is None:
        doc.pop("cover", None)
    else:
        doc["cover"] = {"tone": tone, "by": by, "at": dt.datetime.now().isoformat(timespec="seconds")}
    path(run).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def _darken(hx: str, k: float = 0.45) -> str:
    r, g, b = (int(hx[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02X%02X%02X" % tuple(int(c * (1 - k)) for c in (r, g, b))


def _mix(hx: str, other: str, k: float) -> str:
    a = [int(hx[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * k) for x, y in zip(a, b))


FAMILY_ROLES = {
    "--accent": "강조(본색) — 핵심 강조·숫자·아이콘",
    "--accent-strong": "진한 톤 — 칸 머리 바탕·제목 글자",
    "--accent-soft": "옅은 톤 — 카드·칸 바탕",
    "--accent-line": "선 톤 — 테두리·구분선",
    "--on-accent": "강조 위 글자 — 진한 톤·본색 바탕 위 글자",
}


def family(hex_: str) -> dict[str, str]:
    try:
        h = norm_hex(hex_)
    except LookError:
        return {}
    if not h:
        return {}
    strong = _mix(h, "#000000", 0.30)
    return {"--accent": h, "--accent-strong": strong, "--accent-soft": _mix(h, "#FFFFFF", 0.90),
            "--accent-line": _mix(h, "#FFFFFF", 0.55),
            "--on-accent": "#FFFFFF" if _lum(strong) < 0.6 else "#1F2937"}


def box_color_line(run: Path) -> str:
    f = family(key_color(run) or "")
    if not f:
        return ""
    return (f"**색은 이 레퍼런스의 색이 아니라** 칸 머리 띠 {f['--accent']}~{f['--accent-strong']}, 연한 칸 {f['--accent-soft']}, "
            f"선 {f['--accent-line']} — 레퍼런스가 더 밝거나 선명해도 그 색을 쓰지 않는다")


def family_decls(hex_: str) -> str:
    return ";".join(f"{k}:{v}" for k, v in family(hex_).items() if k != "--accent")


def family_text(hex_: str) -> str:
    f = family(hex_)
    return "\n".join(f"  - `var({k})` = {v} — {FAMILY_ROLES[k]}" for k, v in f.items())


def cover_style(run: Path, skins_dir: "Path | None" = None) -> "dict | None":
    if not path(run).is_file() and not applied_default(run):
        return None
    t = cover_tone(run, skins_dir)["tone"]
    key = key_color(run)
    a, b = (_darken(key), key) if key else ("var(--ink-deep)", "var(--ink)")
    scrim = (f"rgba({','.join(str(int(_darken(key, .55)[i:i + 2], 16)) for i in (1, 3, 5))},.55)" if key
             else "rgba(15,36,56,.55)")
    return {"cls": "cv-" + t, "vars": f";--cv-a:{a};--cv-b:{b};--cv-scrim:{scrim}"}


def cover_hex(run: Path, skins_dir: "Path | None", ink_deep: str, ink: str) -> dict:
    st = cover_style(run, skins_dir)
    key = key_color(run) if st else None
    a, b = (_darken(key), key) if key else ("#" + ink_deep.lstrip("#"), "#" + ink.lstrip("#"))
    return {"tone": "light" if st and st["cls"] == "cv-light" else "dark", "a": a, "b": b}


def whole_colors(run: "Path | None") -> dict:
    d = (load(run) or {}) if run is not None else {}
    f = family(d.get("key") or "") if d.get("scope") == "all" else {}
    if not f:
        return {}
    return {"badge": f["--accent-strong"], "on_badge": f["--on-accent"], "st_a": _darken(f["--accent"], .8), "st_b": _darken(f["--accent"], .55)}


def whole_decls(run: "Path | None") -> str:
    w = whole_colors(run)
    return f";--badge:{w['badge']};--on-badge:{w['on_badge']};--st-a:{w['st_a']};--st-b:{w['st_b']}" if w else ""


def _far(a: str, b: str) -> bool:
    ra, ga, ba = (int(a[i:i + 2], 16) for i in (1, 3, 5))
    rb, gb, bb = (int(b[i:i + 2], 16) for i in (1, 3, 5))
    return abs(ra - rb) + abs(ga - gb) + abs(ba - bb) >= 120


def chosen_hex(run: Path, skins_dir: "Path | None" = None) -> "str | None":
    doc = load(run) or {}
    if doc.get("key"):
        return doc["key"]
    if doc.get("skin") and skins_dir is not None:
        return next((s["hex"] for s in skin_options(skins_dir) if s["name"] == doc["skin"]), None)
    return (applied_default(run) or {}).get("hex")


def conflict_note(run: Path, skins_dir: "Path | None" = None, cands: "list[dict] | None" = None) -> "str | None":
    if not _ref_images(run) or not (load(run) or {}).get("kind"):
        return None
    pick = chosen_hex(run, skins_dir)
    cands = candidates(run) if cands is None else cands
    top = [c["hex"] for c in cands[:3]]
    if not pick or not top or not all(_far(pick, h) for h in top):
        return None
    if (load(run) or {}).get("scope") == "all":
        return (f"레퍼런스 그림의 색({' · '.join(top)})과 고른 색({pick})이 다릅니다. 이미지 슬라이드도 고른 색으로 그리게 "
                "적어 두지만, 레퍼런스의 색이 조금 섞여 나올 수 있습니다. 「한 장 먼저 그려 보기」로 확인해 보세요.")
    return (f"레퍼런스 그림의 색({' · '.join(top)})과 고른 색({pick})이 다릅니다. 그림 장은 레퍼런스를 따라 그 색·질감으로 "
            "그려지고, 표지·제목 띠·강조는 고른 색이라 둘이 따로 보일 수 있습니다. 맞추려면 위 레퍼런스 색 후보에서 고르세요"
            "(그대로 두어도 됩니다).")


def record(run: Path, choice: dict, *, skins_dir: Path, by: str = "dashboard") -> dict:
    run = Path(run)
    kind = str((choice or {}).get("kind") or "")
    now = dt.datetime.now().isoformat(timespec="seconds")
    doc: dict[str, Any] = {"_note": "사람 전속 기록 — run 화면 「룩 정하기」에서 고른 키 컬러. 에이전트가 대신 채우지 않는다.",
                           "kind": kind, "by": by, "at": now}
    if (load(run) or {}).get("cover"):
        doc["cover"] = load(run)["cover"]
    if kind in ("ref", "manual", "client", "company"):
        doc["key"] = norm_hex(choice.get("hex"))
        if choice.get("from"):
            doc["from"] = str(choice["from"])
        if choice.get("scope") in ("all", "accent"):
            doc["scope"] = choice["scope"]
        pt = choice.get("point")
        if pt == "none":
            doc["point"] = "none"
        elif pt:
            doc["point"] = norm_hex(pt)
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
        raise LookError("kind는 ref · client · company · manual · skin · neutral 중 하나")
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
        if name:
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
    return (load(run) or {}).get("key") or (applied_default(run) or {}).get("hex")


def point_color(run: Path) -> "str | None":
    p = (load(run) or {}).get("point")
    return p if p and p != "none" else None


def point_decl(run: Path) -> str:
    p = point_color(run)
    return f";--point:{p}" if p else ""


def _point_line(run: Path, kind: str) -> str:
    p = point_color(run)
    if not p:
        return ""
    how = p if kind == "image" else f"`var(--point)`(= {p})"
    return (f"\n- 포인트 색은 {how} — 이 장에서 가장 눈에 띄어야 할 **한두 곳에만**(핵심 숫자·밑줄·작은 표식) 쓴다. "
            "칸 머리·카드 바탕 같은 넓은 면에는 쓰지 않는다.")


def prompt_block(run: Path, kind: str = "drawn") -> str:
    k = key_color(run)
    if not k:
        return ""
    fam = family(k)
    if kind == "image":


        return ("## 키 컬러와 색 규칙 (사람이 정함 — run 화면 룩 정하기)\n"
                f"- 강조색(키 컬러)은 **{k}**다. 위 「이 장의 배경」에 다른 강조색이 적혀 있어도 이 색이 이긴다.\n"
                "- 상자(카드·칸 머리·띠)의 색은 이 가족에서 고르되, **상자 레퍼런스에 그 자리가 있을 때만** 칠한다 — "
                "어느 자리에 색을 둘지는 레퍼런스의 모양을 따르고, 이 목록은 자리를 새로 만들지 않는다(자리를 못 박으면 "
                "레퍼런스에 없는 칸 머리 띠를 칠했다):\n"
                f"  · 칸 머리에 바탕(띠·알약·탭)이 있으면 그 바탕은 {fam['--accent-strong']}, 그 위 글자는 {fam['--on-accent']}. "
                f"칸 머리가 글자뿐이면 글자만 {fam['--accent-strong']} — 바탕을 만들지 않는다.\n"
                f"  · 카드에 바탕색이 있으면 {fam['--accent-soft']}. 흰 카드면 흰색 그대로.\n"
                f"  · 테두리·구분선이 있으면 {fam['--accent-line']}. 없으면 그리지 않는다.\n"
                "- 의미가 갈리는 것(좋음/나쁨·전/후·사람/AI·단계·주체 등)은 **서로 다른 색**으로 구분한다 — 강조색 하나로 "
                "모든 칸·아이콘을 칠하지 않는다. 그림 속 사물은 제 색으로 그린다.\n"
                "- 여러 색을 쓰되 채도·밝기를 맞춰 강조색과 어울리게 한다. 바탕은 밝게.\n"
                "- 레퍼런스 그림에서는 선·채색 방식·질감·상자 모양을 빌리고, 색 자체는 이 규칙을 따른다." + _point_line(run, kind))
    head = ("## 키 컬러와 색 가족 (사람이 정함 — run 화면 룩 정하기)\n"
            f"- 강조색은 **{k}**이고, 아래 **색 가족 변수만** 쓴다 — 색 코드(#…)를 직접 쓰지 마라. 키 컬러를 바꾸면 "
            "변수가 함께 바뀌어 상자 전체가 같은 가족으로 따라간다(장 HTML에 변수가 이미 깔린다).\n"
            + family_text(k) + "\n"
            "- 상자의 모양과 색 자리(테두리 유무·칸 머리만 색인지 등)는 상자 레퍼런스·맞춤 테마를 따른다. 레퍼런스 그림의 색은 빌리지 않는다.\n")
    return head + "- 나머지는 무채색(검정·회색·흰색)." + _point_line(run, kind)


USES = {
    "layout": "구성(배치) — 06 장 표·「슬라이드 배치」가 씀 · 장을 모르면 비우세요(06 장 표가 장마다 맞는 쪽을 찾습니다)",
    "look": "「전체 디자인」 — 07 테마(키 컬러 후보·표지 밝기 추천)와 그림·「맞춤 슬라이드」 프롬프트의 룩",
    "style": "「이미지 화풍」 — 09 그림 장을 그리는 방식",
    "drawn": "「맞춤 슬라이드 참고」 — 「맞춤 슬라이드」를 짤 때",

    "box": "상자 — 카드·칸 머리·띠 처리(테두리·그림자·질감) · 07 테마에서 정함(덱 전체 상자 모양) · 그림 장과 「맞춤 슬라이드」가 씀 · 배치는 안 빌림",
}

USE_SHORT = {"layout": "배치", "look": "전체 디자인", "style": "이미지 화풍", "drawn": "맞춤 슬라이드 참고", "box": "상자 디자인"}
POOL_DIR = "imagedeck_refs/layout_pool"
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


SUGGEST_FILE = "ref_suggest.json"


def suggestion(run: Path) -> "dict | None":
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
        if isinstance(v, dict):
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
    uses = [u for u in doc.get("uses") or [] if u in USES]
    if not pages and not uses:
        return None
    return {"source": str(doc["source"]).strip().strip('"'), "pages": pages, "uses": uses, "crops": crops,
            "note": str(doc.get("note") or ""), "exists": Path(str(doc["source"]).strip().strip('"')).is_file()}


UPLOAD_DIR = "_uploads"
DECLINED_FILE = ".declined"


def declined_uploads(run: Path) -> set[str]:
    p = Path(run) / UPLOAD_DIR / DECLINED_FILE
    try:
        return {s.strip() for s in p.read_text(encoding="utf-8").splitlines() if s.strip()}
    except OSError:
        return set()


def decline_upload(run: Path, name: str) -> None:
    d = Path(run) / UPLOAD_DIR
    d.mkdir(exist_ok=True)
    allv = sorted(declined_uploads(run) | {Path(name).name})
    (d / DECLINED_FILE).write_text("\n".join(allv) + "\n", encoding="utf-8")


def pending_uploads(run: Path) -> list[dict]:
    run = Path(run)
    d = run / UPLOAD_DIR
    if not d.is_dir():
        return []
    try:
        import ref_table
        sg_names = {s["name"] for s in ref_table.suggestions(run)}
    except Exception:
        sg = suggestion(run)
        sg_names = {Path(sg["source"]).name} if sg else set()
    declined = declined_uploads(run)
    added = " ".join(str(p.name) for sub in ("imagedeck_refs", "drawn/_refs") for p in (run / sub).rglob("*") if p.is_file()) \
        if any((run / sub).is_dir() for sub in ("imagedeck_refs", "drawn/_refs")) else ""
    out = []
    for f in sorted(d.iterdir()):
        if not f.is_file() or f.suffix.lower() not in _IMG + (".pdf",):
            continue
        stem = re.sub(r"[^\w가-힣.\-]+", "_", f.stem)
        if f.name in sg_names or f.name in declined or (stem and stem in added):
            continue
        th = page_thumbs(run, str(f)) if f.suffix.lower() == ".pdf" else {"pages": 0, "thumbs": []}
        out.append({"path": str(f), "pages": th["pages"],
                    "thumbs_dir": str((run / th["thumbs"][0]).parent) if th["thumbs"] else ""})
    return out


def save_upload(run: Path, name: str, data: bytes) -> Path:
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
    import hashlib
    src = Path(str(source or "").strip().strip('"'))
    if not src.is_file():
        raise LookError(f"파일이 없습니다: {src}")
    if src.suffix.lower() != ".pdf":
        return {"pages": 0, "thumbs": []}
    try:
        import pymupdf
    except ImportError:
        import fitz as pymupdf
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
        import pymupdf
    except ImportError:
        import fitz as pymupdf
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
    n = str(n)
    out = [dict(i, path=f"drawn/_refs/{i['file']}", why=i.get("note") or "「맞춤 슬라이드 참고」")
           for i in drawn_refs(run) if i.get("slides") == "all" or n in (i.get("slides") or [])]
    g = Path(run) / "imagedeck_refs" / "global"
    if g.is_dir():
        out += [{"file": p.name, "path": f"imagedeck_refs/global/{p.name}", "why": "「전체 디자인」 레퍼런스"}
                for p in sorted(g.iterdir()) if p.suffix.lower() in _IMG]
    try:
        import body_refs
        out += [{"file": i["file"], "path": f"{body_refs.BODY_DIR}/{i['file']}",
                 "why": "상자 처리(카드·칸 머리·띠 모양만)" + (f" — {i['note']}" if i.get("note") else "")}
                for i in body_refs.load(run)["items"] if "box" in (i.get("roles") or [])
                and (i.get("slides") == "all" or n in [str(x) for x in i.get("slides") or []])]
    except Exception:
        pass
    return out


def _norm_crops(crops: Any) -> list[dict]:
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
            crops: Any = None, _record: bool = True) -> dict:
    got = _add_ref(run, source, use, pages=pages, to=to, note=note, crops=crops)
    if _record:
        try:
            import ref_table
            src = Path(str(source or "").strip().strip('"'))
            pg = parse_pages(pages) if src.suffix.lower() == ".pdf" else [0]
            hs = got.get("handles") or []
            for p_ in (pg or [0]):
                mine = [h for h in hs if len(pg) <= 1 or f"_p{int(p_):02d}" in str(h.get("file") or "")]
                ref_table.record(run, src, p_, use, _norm_crops(crops) or None,
                                 [{"use": h["use"], "key": h["key"]} for h in mine])
        except Exception:
            pass
    return got


def _add_ref(run: Path, source: str, use: str, *, pages: Any = "", to: str = "all", note: str = "",
             crops: Any = None) -> dict:
    run = Path(run)
    src = Path(str(source or "").strip().strip('"'))
    if not src.is_file():
        raise LookError(f"파일이 없다: {src}")
    if use not in USES:
        raise LookError(f"쓰임새는 {', '.join(USES)} 중 하나")
    pg = parse_pages(pages)
    is_pdf = src.suffix.lower() == ".pdf"
    if is_pdf and pg:
        try:
            import background_plan
            background_plan.register_source(run, src, pg)
        except Exception:
            pass
    cr = _norm_crops(crops)
    if cr:
        if is_pdf and len(pg) != 1:
            raise LookError("잘라 넣기는 한 쪽씩 합니다(쪽 번호 하나)")
        files: list[str] = []
        handles: list[dict] = []
        for f, c in zip(crop_pages(run, str(src), pg[0] if pg else 1, cr), cr):
            got = _add_ref(run, str(f), use, to=to, note=c.get("note") or note)
            files += got["files"]
            handles += got.get("handles") or []
        return {"use": use, "files": files, "cropped": len(cr), "handles": handles}
    if is_pdf and not pg:
        raise LookError("PDF는 쪽 번호를 넣어 주세요(예: 1,4,13 또는 3-5)")
    if not is_pdf and src.suffix.lower() not in _IMG:
        raise LookError(f"그림({'/'.join(_IMG)})이나 PDF만 받는다: {src.name}")
    if use == "layout" and str(to or "").strip() in ("", "all", "전체"):

        files = _pdf_pages_png(src, pg) if is_pdf else [(src.name, src.read_bytes())]
        dest = run / POOL_DIR
        dest.mkdir(parents=True, exist_ok=True)
        names = []
        for name, data in files:
            name = re.sub(r"[^\w가-힣.\-]+", "_", name)
            (dest / name).write_bytes(data)
            names.append(name)
        return {"use": use, "files": names, "pool": True,
                "handles": [{"use": "pool", "key": n, "file": n} for n in names]}
    if use in ("layout", "style", "box"):
        import body_refs
        try:
            got = body_refs.add(run, src, {"layout": "구성", "style": "「이미지 화풍」", "box": "상자"}[use], to or "all",
                                pages=pg or None, note=note)
        except body_refs.BodyRefError as exc:
            raise LookError(str(exc)) from exc
        return {"use": use, "files": [g["file"] for g in got],
                "handles": [{"use": use, "key": str(g.get("id")), "file": g["file"]} for g in got]}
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
    return {"use": use, "files": names, "handles": [{"use": use, "key": n, "file": n} for n in names]}


def drop_ref(run: Path, use: str, key: str) -> None:
    run = Path(run)
    if use == "pool":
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
        import body_refs
        body_refs.drop(run, int(key))
    else:
        raise LookError(f"쓰임새는 {', '.join(USES)} 중 하나")


def list_refs(run: Path) -> dict:
    run = Path(run)
    g = run / "imagedeck_refs" / "global"
    look_files = [p.name for p in sorted(g.iterdir())] if g.is_dir() else []
    try:
        import body_refs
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
