# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
import os
import re
import struct
from pathlib import Path
from typing import Any

MASTER = "master_design.json"
STATE_FILE = "theme/fonts_state.json"
PICK_FILE = "font_pick.json"
DEFAULT_FALLBACK = "Pretendard"
_SAFE_NAME = re.compile(r"^[\w가-힣 .\-&]{1,64}$")
_URL = re.compile(r"^https://[\w.\-/%~?=&#+:]{4,200}$")


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def norm(x: Any) -> str:
    return re.sub(r"(ttf|otf|variable|[\s_\-.])", "", str(x or "").lower())


def _font_dirs() -> list[Path]:
    out = [Path(os.environ.get("WINDIR", "<개발 원본 전용 경로>")) / "Fonts"]
    if os.environ.get("LOCALAPPDATA"):
        out.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
    out += [Path.home() / "Library" / "Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts"),
            Path.home() / ".local" / "share" / "fonts", Path.home() / ".fonts", Path("/usr/share/fonts")]
    return [d for d in out if d.is_dir()]


def _read_font(data: bytes, base: int = 0) -> "dict | None":
    n = struct.unpack(">H", data[base + 4:base + 6])[0]
    tables = {}
    for i in range(n):
        tag, _c, off, ln = struct.unpack(">4sIII", data[base + 12 + 16 * i:base + 28 + 16 * i])
        tables[tag] = (off, ln)
    if b"name" not in tables:
        return None
    off, _ = tables[b"name"]
    _f, cnt, so = struct.unpack(">HHH", data[off:off + 6])
    names: dict[int, list[str]] = {}
    for j in range(cnt):
        pid, _e, _lang, nid, ln, o = struct.unpack(">6H", data[off + 6 + 12 * j:off + 18 + 12 * j])
        if nid in (1, 16) and pid == 3:
            s = data[off + so + o:off + so + o + ln].decode("utf-16-be", "replace").strip()
            if s and s not in names.get(nid, []):
                names.setdefault(nid, []).append(s)
    fam_list = names.get(16) or names.get(1) or []
    if not fam_list:
        return None
    weight, hangul = 400, False
    single = [x for x in names.get(1) or [] if x not in fam_list]
    if b"OS/2" in tables:
        o2, ln2 = tables[b"OS/2"]
        weight = struct.unpack(">H", data[o2 + 4:o2 + 6])[0]
        if ln2 >= 58:
            r2 = struct.unpack(">I", data[o2 + 46:o2 + 50])[0]
            hangul = bool(r2 & (1 << 24))
    return {"families": fam_list, "weight": int(weight), "hangul": hangul, "single": single}


def scan_installed() -> dict[str, dict]:
    fams: dict[str, dict] = {}
    for d in _font_dirs():
        try:
            files = [f for f in d.rglob("*") if f.suffix.lower() in (".ttf", ".otf", ".ttc")]
        except OSError:
            continue
        for f in files:
            try:
                data = f.read_bytes()
                bases = [0]
                if data[:4] == b"ttcf":
                    cnt = struct.unpack(">I", data[8:12])[0]
                    bases = [struct.unpack(">I", data[12 + 4 * i:16 + 4 * i])[0] for i in range(min(cnt, 8))]
                for b in bases:
                    info = _read_font(data, b)
                    if not info or not info["hangul"]:
                        continue
                    main = next((x for x in info["families"] if x.isascii()), info["families"][0])
                    e = fams.setdefault(main, {"weights": set(), "aliases": set()})
                    e["weights"].add(info["weight"])
                    e["aliases"].update(x for x in info["families"] if x != main)
                    e.setdefault("single", {}).update({x: info["weight"] for x in info["single"] if x.isascii() or not any(y.isascii() for y in info["single"])})
            except Exception:
                continue
    return {k: {"weights": sorted(v["weights"]), "aliases": sorted(v["aliases"]), "single": v.get("single") or {}} for k, v in sorted(fams.items())}


_USABLE_JS = """names => { const c = document.createElement('canvas').getContext('2d'), t = '가나다라 힣글꼴 확인 ABCgjy 0123';
  const w = (f, b) => { c.font = `40px ${f ? `"${f}", ` : ''}${b}`; return c.measureText(t).width; };
  return names.filter(n => ['monospace', 'serif'].some(b => Math.abs(w(n, b) - w('', b)) > 0.5)); }"""


def usable_names(names: "list[str]") -> "set[str] | None":
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                pg = b.new_page()
                return set(pg.evaluate(_USABLE_JS, names))
            finally:
                b.close()
    except Exception:
        return None


def keep_usable(fams: dict[str, dict], usable=usable_names) -> dict[str, dict]:
    ok = usable([*fams, *(s for v in fams.values() for s in v.get("single") or {})])
    out: dict[str, dict] = {}
    for k, v in fams.items():
        if ok is None or k in ok:
            out[k] = {"weights": v["weights"], "aliases": v["aliases"]}
            continue
        for s, w in (v.get("single") or {}).items():
            if s in ok:
                out[s] = {"weights": [w], "aliases": []}
    return dict(sorted(out.items()))


def state(run: Path) -> dict:
    try:
        d = json.loads((Path(run) / STATE_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_families(run: Path, fams: dict[str, dict]) -> None:
    p = Path(run) / STATE_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"checked_at": _now(), "families": fams}, ensure_ascii=False, indent=1) + "\n",
                 encoding="utf-8")


def recheck(run: Path) -> dict[str, dict]:
    fams = keep_usable(scan_installed())
    save_families(run, fams)
    return fams


def families(run: Path) -> dict[str, dict]:
    return state(run).get("families") or {}


def match(run: Path, name: Any) -> "str | None":
    want = norm(name)
    if not want:
        return None
    fams = families(run)
    for fam, info in fams.items():
        if norm(fam) == want or any(norm(a) == want for a in info.get("aliases") or []):
            return fam
    near = [f for f in fams if len(want) >= 4 and (norm(f).startswith(want) or want.startswith(norm(f)))]

    return min(near, key=lambda f: min((abs(w - 400) for w in fams[f].get("weights") or [400]), default=0)) if near else None


def nearest_weight(run: Path, fam: "str | None", want: "int | None") -> "int | None":
    if not want or not fam:
        return want
    ws = (families(run).get(fam) or {}).get("weights") or []
    return min(ws, key=lambda w: (abs(w - want), -w)) if ws else want


def load(run: "Path | None") -> "dict | None":
    if run is None:
        return None
    try:
        doc = json.loads((Path(run) / MASTER).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    t = doc.get("typography") if isinstance(doc, dict) else None
    if not isinstance(t, dict):
        return None
    fam, fb = str(t.get("family") or "").strip(), str(t.get("fallback") or DEFAULT_FALLBACK).strip()
    if not fam or not _SAFE_NAME.match(fam) or not _SAFE_NAME.match(fb):
        return None
    w = t.get("title_weight")
    out = {"family": fam, "fallback": fb, "reference_font": str(t.get("reference_font") or ""),
           "reason": str(t.get("reason") or ""), "feel": str(t.get("feel") or ""),
           "title_weight": int(w) if isinstance(w, (int, float)) and 100 <= w <= 950 else None, "install": None}
    for k in ("title_tracking", "body_tracking"):
        v = str(t.get(k) or "").strip()
        out[k] = v if re.fullmatch(r"-?\d*\.?\d+(em|px)", v) else ""
    ins = t.get("install")
    if isinstance(ins, dict) and _SAFE_NAME.match(str(ins.get("name") or "")):
        url = str(ins.get("url") or "")
        out["install"] = {"name": str(ins["name"]), "url": url if _URL.match(url) else "",
                          "license": str(ins.get("license") or "")[:60]}
    return out


def _pick(run: Path) -> dict:
    try:
        d = json.loads((Path(run) / PICK_FILE).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def pick(run: Path) -> "str | None":
    return "fallback" if _pick(run).get("decision") == "fallback" else None


def save_pick(run: Path, by: str = "dashboard", family: "str | None" = None) -> dict:
    doc = {"_note": "사람 전속 기록 — run 화면 07에서 고른 글꼴. 에이전트가 대신 고르지 않는다.", "by": by, "at": _now()}
    if family:
        if not _SAFE_NAME.match(family):
            raise ValueError("글꼴 이름에 쓸 수 없는 글자가 있습니다")
        doc.update({"decision": "family", "family": family})
    else:
        doc["decision"] = "fallback"
    (Path(run) / PICK_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def effective_family(run: "Path | None") -> "str | None":
    t = load(run)
    if not t:
        return None
    run = Path(run)
    p = _pick(run)
    if p.get("decision") == "family":
        got = match(run, p.get("family"))
        if got:
            return got
    if p.get("decision") != "fallback":
        got = match(run, t["family"])
        if got:
            return got
    return match(run, t["fallback"]) or t["fallback"]


def view(run: Path) -> "dict | None":
    t = load(run)
    if not t:
        return None
    eff = effective_family(run)
    chosen = match(run, t["family"])
    p = _pick(run)
    want = t["title_weight"]
    fams = families(run)
    return {**t, "effective": eff, "installed": None if not fams else bool(chosen), "matched": chosen,
            "typed": p.get("family") if p.get("decision") == "family" else None,
            "typed_found": bool(match(run, p.get("family"))) if p.get("decision") == "family" else None,
            "picked_fallback": p.get("decision") == "fallback",
            "weight_want": want, "weight_used": nearest_weight(run, eff, want),
            "weights": (fams.get(eff) or {}).get("weights") or [],
            "installed_list": sorted(fams)[:300],
            "recommend_install": bool(fams) and not chosen and bool(t["install"]) and not p.get("decision")}


def css(run: "Path | None", title_px: "int | None" = None) -> str:
    rules = []
    t = load(run)
    if t:
        fam = effective_family(run)
        fb = match(Path(run), t["fallback"]) or t["fallback"]
        stack = ", ".join(f'"{x}"' for x in dict.fromkeys([fam, fb])) + ", sans-serif"
        rules.append(f".slide, .ck-h, .ck-f, .compose {{ font-family: {stack}; }}")
        w = nearest_weight(Path(run), fam, t["title_weight"])
        if w:
            rules.append(f".ck-h .title, .ck-h .bd-title {{ font-weight: {w}; }}")
        if t["title_tracking"]:
            rules.append(f".ck-h .title, .ck-h .bd-title {{ letter-spacing: {t['title_tracking']}; }}")
        if t["body_tracking"]:
            rules.append(f".compose, .slide__msg {{ letter-spacing: {t['body_tracking']}; }}")
    if title_px:
        rules.append(f".ck-h .title {{ font-size: {int(title_px)}px; }}")
    return ("\n/* 1.57 글자 설계(06 제목 크기 · 07 글꼴) */\n" + "\n".join(rules) + "\n") if rules else ""


def image_line(run: "Path | None") -> str:
    t = load(run)
    if not t:
        return ""
    fam = effective_family(run)
    return f"그림 안 글자 글꼴: {fam}" + (f"({t['feel']})" if t["feel"] else "") + " — 제목줄·다른 장과 같은 글꼴 느낌으로."


def prompt_block(run: Path) -> str:
    fams = families(run)
    if not fams and run is not None:
        try:
            fams = recheck(run)
        except Exception:
            fams = {}
    rows = "\n".join(f"- {k} — 굵기 {'·'.join(str(w) for w in v['weights'])}"
                     + (f" (다른 이름: {', '.join(v['aliases'][:2])})" if v.get("aliases") else "")
                     for k, v in list(fams.items())[:80]) or "- (읽지 못함)"
    return ("\n### 글자 설계 — 이 컴퓨터에 설치된 글꼴에서 고른다\n"
            "레퍼런스 글꼴을 보고 아래 **설치 목록에서** 가장 가까운 가족과 굵기를 골라 master_design.json에 적는다(이름은 목록 그대로). "
            "글자 크기는 06에서 정했다 — 본문 최소 크기는 04 분량 기준 그대로.\n"
            '`"typography": {"reference_font": "굵은 기하학 고딕", "family": "Gmarket Sans TTF", "fallback": "Pretendard", '
            '"feel": "굵은 기하학 고딕", "title_weight": 700, "title_tracking": "-0.02em", "body_tracking": "0em", '
            '"reason": "9쪽 제목이 굵고 각진 고딕", '
            '"install": {"name": "더 가까운 글꼴 이름", "url": "https://공식 배포처", "license": "SIL OFL 등"}}`\n'
            "- 목록에 마땅한 것이 없을 때만 `install`로 설치를 권할 글꼴을 제안한다 — 무료·상업 사용 가능하고 공식 배포처가 확실한 것만. "
            "화면에 「라이선스·배포처는 직접 확인」이 붙는다. 엔진·에이전트는 글꼴을 내려받거나 설치하지 않고, 외부 웹폰트 주소도 쓰지 않는다.\n"
            "- 원하는 굵기가 그 가족에 없으면 엔진이 있는 굵기 중 가장 가까운 것으로 맞춘다.\n"
            "설치된 한글 글꼴(가족 — 있는 굵기):\n" + rows + "\n")
