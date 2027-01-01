# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

FILE = "page_structure.json"
PICK_FILE = "structure_pick.json"
PROMPT_DIR = "structure_prompt"


ROLES = {"cover": "표지", "toc": "목차(개요)", "divider": "간지", "body": "본문"}
_PAGES = re.compile(r"^\s*\d+(\s*[-,]\s*\d+)*\s*$")
CHOICES = {"keep": "부제 줄 남기기(제목 아래 한 줄 요지 — 지금처럼)",
           "drop": "부제 줄 빼기 → 요지는 본문 안 「핵심 문장」으로"}


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _uploads(run: Path) -> list[Path]:
    try:
        import ref_table
        return ref_table._uploads(Path(run))
    except Exception:
        return []


def load(run: Path) -> "dict | None":
    try:
        doc = json.loads((Path(run) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def validate(doc: Any) -> list[str]:
    errs: list[str] = []
    if not isinstance(doc, dict):
        return ["page_structure.json은 객체여야 한다"]
    sub = doc.get("subtitle") if isinstance(doc.get("subtitle"), dict) else {}
    if sub.get("recommend") not in CHOICES:
        errs.append("subtitle.recommend는 keep 또는 drop")
    if not str(sub.get("reason") or "").strip():
        errs.append("subtitle.reason(레퍼런스 몇 쪽에서 무엇을 봤는지) 없음")
    spot = doc.get("message_spot") if isinstance(doc.get("message_spot"), dict) else {}
    if sub.get("recommend") == "drop" and not str(spot.get("where") or "").strip():
        errs.append("부제 줄을 빼라고 추천하면 message_spot.where(요지를 본문 어디에 두는지)가 있어야 한다")
    hd = doc.get("header") if isinstance(doc.get("header"), dict) else {}
    if hd and hd.get("use") not in ("engine", "custom"):
        errs.append("header.use는 engine 또는 custom")
    for k, lo, hi in (("height_ratio", 0.06, 0.35), ("title_px_ratio", 0.02, 0.08)):
        v = hd.get(k)
        if v is not None and not (isinstance(v, (int, float)) and lo <= v <= hi):
            errs.append(f"header.{k}는 {lo}~{hi} 사이 수(쪽 높이에 대한 비율)")
    if hd.get("title_lines") is not None and hd.get("title_lines") not in (1, 2):
        errs.append("header.title_lines는 1 또는 2")
    roles = doc.get("roles")
    if not isinstance(roles, dict) or not roles.get("body"):
        errs.append("roles(쪽 역할 짝짓기: cover·toc·divider·body → 레퍼런스 쪽 번호) 없음 — 적어도 body")
    else:
        for k, v in roles.items():
            if k not in ROLES:
                errs.append(f"roles.{k} — 쓸 수 있는 역할: {', '.join(ROLES)}")
            elif v not in (None, "") and not _PAGES.match(str(v)):
                errs.append(f"roles.{k} = {v!r} — 쪽 번호(예: 4, 5-12, 5,7)")
    return errs


def needed(run: Path) -> bool:
    run = Path(run)
    if (run / PROMPT_DIR / "declined").is_file() or not _uploads(run):
        return False
    doc = load(run)
    return doc is None or bool(validate(doc))


def pick(run: Path) -> "str | None":
    try:
        v = json.loads((Path(run) / PICK_FILE).read_text(encoding="utf-8")).get("subtitle")
    except (OSError, ValueError, AttributeError):
        return None
    return v if v in CHOICES else None


def save_pick(run: Path, subtitle: str, by: str = "dashboard") -> dict:
    if subtitle not in CHOICES:
        raise ValueError("부제 줄은 keep(남기기) 또는 drop(빼기)")
    doc = {"_note": "사람 전속 기록 — run 화면 06에서 고른 부제 줄 유무. 에이전트가 대신 고르지 않는다.",
           "subtitle": subtitle, "by": by, "at": _now()}
    (Path(run) / PICK_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def _page_list(v: Any) -> list[int]:
    out: list[int] = []
    for part in re.split(r"\s*,\s*", str(v or "").strip()):
        if not part:
            continue
        a, _, b = part.partition("-")
        try:
            lo, hi = int(a), int(b or a)
        except ValueError:
            continue
        out += list(range(lo, min(hi, lo + 60) + 1))
    return out


def roles(run: Path) -> dict[str, str]:
    doc = load(run) or {}
    base = {k: str(v) for k, v in (doc.get("roles") or {}).items() if k in ROLES and v not in (None, "")}
    try:
        over = json.loads((Path(run) / PICK_FILE).read_text(encoding="utf-8")).get("roles") or {}
    except (OSError, ValueError, AttributeError):
        over = {}
    for k, v in over.items():
        if k in ROLES:
            if v in (None, ""):
                base.pop(k, None)
            elif _PAGES.match(str(v)):
                base[k] = str(v)
    return base


def save_roles(run: Path, new: dict, by: str = "dashboard") -> dict:
    clean = {}
    for k, v in (new or {}).items():
        if k not in ROLES:
            raise ValueError(f"모르는 역할: {k}")
        v = str(v or "").strip()
        if v and not _PAGES.match(v):
            raise ValueError(f"{ROLES[k]} 쪽 번호가 이상합니다: {v} (예: 4, 5-12)")
        clean[k] = v
    p = Path(run) / PICK_FILE
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {"_note": "사람 전속 기록 — run 화면 06에서 고른 쪽 구조. 에이전트가 대신 고르지 않는다."}
    doc["roles"] = {**(doc.get("roles") or {}), **clean}
    doc["roles_by"], doc["roles_at"] = by, _now()
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return roles(run)


def role_thumbs(run: Path) -> list[dict]:
    rs = roles(run)
    pdfs = [p for p in _uploads(run) if p.suffix.lower() == ".pdf"]
    thumbs: list[str] = []
    if pdfs:
        try:
            import look
            thumbs = look.page_thumbs(Path(run), str(pdfs[0]))["thumbs"]
        except Exception:
            thumbs = []
    out = []
    for k, label in ROLES.items():
        pages = _page_list(rs.get(k))
        out.append({"role": k, "label": label, "pages": rs.get(k, ""),
                    "thumbs": [thumbs[n - 1] for n in pages[:4] if 1 <= n <= len(thumbs)]})
    return out


def awaiting_pick(run: Path) -> bool:
    doc = load(run)
    return doc is not None and not validate(doc) and pick(run) is None


def drop(run: "Path | None") -> bool:
    return run is not None and pick(Path(run)) == "drop"


def spot(run: Path) -> dict:
    doc = load(run) or {}
    s = doc.get("message_spot") if isinstance(doc.get("message_spot"), dict) else {}
    return {"where": str(s.get("where") or "본문 맨 위 강조 문장"), "how": str(s.get("how") or "")}


SAID_LINE = ("이 장의 한 줄 요지는 바로 앞 키 메시지 슬라이드가 크게 보여 줬다 — 본문에 다시 쓰지 않고 그 자리를 비워 두지도 않는다(본문이 위부터 채운다).")


def said(run: "Path | None", slide: dict) -> bool:
    if run is None or not str((slide or {}).get("message") or "").strip() or not drop(run):
        return False
    return str(slide.get("n")) in _said_ns(run)


def _said_ns(run: Path) -> set:
    flat = lambda v: " ".join(str(v or "").split())
    try:
        sl = [s for s in json.loads((Path(run) / "storyline.json").read_text(encoding="utf-8")).get("slides") or [] if isinstance(s, dict)]
    except (OSError, ValueError, AttributeError):
        return set()
    return {str(b.get("n")) for a, b in zip(sl, sl[1:]) if (a.get("fields") or {}).get("statement") and flat(b.get("message"))
            and flat((a.get("fields") or {}).get("section_title") or a.get("title")) == flat(b.get("message"))}


def said_css(run: "Path | None") -> str:
    ns = _said_ns(Path(run)) if drop(run) else set()
    return "".join(f'[id="slide-{n}"] .slide__msg{{display:none!important}}' for n in sorted(ns))


OVERLAY_H = 96


def overlay_msg(run: "Path | None", slide: dict, img: "Path | None" = None) -> str:
    msg = str((slide or {}).get("message") or "").strip()
    if msg and img is not None:
        import km_draw
        if km_draw.in_image(run, img):
            return ""
    return msg if (msg and run is not None and drop(Path(run))) else ""


def overlay_reserve(run: "Path | None", slide: dict) -> dict:
    if not overlay_msg(run, slide):
        return {}
    import key_message
    return {"bottom" if key_message.form(Path(run)) == "below" else "top": OVERLAY_H}


def body_line(run: "Path | None", slide: dict, overlay: bool = False) -> str:
    msg = str((slide or {}).get("message") or "").strip()
    if not msg or not drop(run):
        return ""
    if said(run, slide):
        return SAID_LINE
    if overlay:
        import key_message
        side = "아래" if key_message.form(Path(run)) == "below" else "위"
        return (f"이 장의 한 줄 요지는 조립 때 엔진이 그림 맨 {side}에 글자로 얹는다(사람이 06에서 부제 줄 빼기를 골랐다) — "
                f"그림의 **맨 {side} 약 {OVERLAY_H}px 띠는 비워 둔다**(밝고 무늬 없는 바탕). 요지 문장을 그림 안에 다시 쓰지 않는다: 「{msg}」")
    sp = spot(Path(run))
    try:
        import key_message
        km = key_message.place(Path(run))
    except Exception:
        km = None
    if km:
        sp = {"where": km["where"], "how": km["shape"] + (
            " — 모양은 맞춤 테마의 .slide__msg를 따른다" if km["own_css"] else " — 사람이 07에서 고른 모양이다. 맞춤 테마의 .slide__msg 모양은 쓰지 않는다")}
    return (f"이 장의 한 줄 요지는 제목줄에 없다(사람이 06에서 부제 줄 빼기를 골랐다) — 본문 안 「핵심 문장」 자리"
            f"({sp['where']}{' · ' + sp['how'] if sp['how'] else ''})에 다음 문장을 글자 그대로 넣는다: 「{msg}」")


def image_line(run: "Path | None", slide: dict, sketch: bool = False) -> str:
    msg = str((slide or {}).get("message") or "").strip()
    if not msg or not drop(run) or said(run, slide):
        return ""
    import box_look, key_message, km_draw
    km, sp = key_message.place(Path(run)), spot(Path(run))
    shape = km["shape"] if km else (box_look.load(run).get("emphasis") or sp["how"])
    where = "「배치 가안」에서 이 문장이 놓인 자리" if sketch else (km["where"] if km else sp["where"])
    return km_draw.draw_line(msg, where, shape, sketch)


BODY_MSG_CSS = (".slide .slide__msg{display:block!important;order:-1;margin:0 0 14px!important;font-weight:800;"
                "font-size:1.15em;padding:10px 16px;border-left:6px solid var(--accent,#1B7A88);"
                "background:rgba(0,0,0,.035)}")


OVERLAY_CSS = (".km-wrap .km-over{position:absolute;left:0;right:0;top:0;height:" + str(OVERLAY_H) + "px;box-sizing:border-box;"
               "display:flex;align-items:center;justify-content:center}"
               ".slide .km-wrap .km-over .slide__msg{margin-top:0!important;margin-bottom:0!important}"
               ".km-over:not(.km-own){background:rgba(255,255,255,.94)}"
               ".km-over:not(.km-own) .slide__msg{flex:1;align-self:stretch;display:flex;align-items:center;box-sizing:border-box;"
               "font-weight:800;font-size:30px;line-height:1.3;padding:10px 24px;"
               "border-left:8px solid var(--accent,#1B7A88);color:#1a1a1a;word-break:keep-all}")


def body_msg_css(run: "Path | None") -> str:
    if not drop(run):
        return ""
    import key_message
    return BODY_MSG_CSS + OVERLAY_CSS + key_message.css(run)


SUB_PX = 8 + 25


def header_need(*, title_px: int = 44, lines: int = 1, badge: bool = True, sub: bool = True) -> int:
    return 24 + (42 + 14 if badge else 0) + round(title_px * 1.15 * lines) + (SUB_PX if sub else 0) + 20


def header_plan(run: "Path | None", canvas_h: int, default_h: int) -> "dict | None":
    if run is None:
        return None
    doc = load(Path(run))
    if doc is None or validate(doc):
        return None
    hd = doc.get("header") if isinstance(doc.get("header"), dict) else {}
    dropped = drop(run)
    tr, hr = hd.get("title_px_ratio"), hd.get("height_ratio")
    if not (tr or hr or dropped):
        return None
    title_px = max(32, min(64, round(tr * canvas_h))) if tr else 44
    lines = int(hd.get("title_lines") or 1)
    need = header_need(title_px=title_px, lines=lines, sub=not dropped)
    if hr:
        target = round(hr * canvas_h)
        if dropped:


            mr = hd.get("msg_ratio")
            if isinstance(mr, (int, float)) and 0 < mr < hr:
                target = round((hr - mr) * canvas_h)
            else:
                target = min(target, need + round(0.06 * canvas_h))
        h = max(target, need)
        note = (f"레퍼런스 제목줄 높이(쪽의 {round(hr * 100)}% = {target}px)보다 {h - target}px 높게 잡았다 — "
                f"제목 {lines}줄{'·부제' if not dropped else ''}가 들어갈 최소 높이") if h > target else ""
    else:
        h = max(need, default_h - (SUB_PX if dropped else 0))
        note = ""
    return {"header_h": int(h), "title_px": int(title_px), "lines": lines, "sub": not dropped, "note": note}


def chrome_use(run: Path) -> "dict | None":
    doc = load(run) or {}
    hd = doc.get("header") if isinstance(doc.get("header"), dict) else {}
    if hd.get("use") not in ("engine", "custom"):
        return None
    return {"use": hd["use"], "reason": str(hd.get("reason") or "")}


def view(run: Path) -> "dict | None":
    run = Path(run)
    doc = load(run)
    if doc is None and not needed(run):
        return None
    if doc is None:
        return {"pending": True}
    sub = doc.get("subtitle") or {}
    return {"pending": False, "errors": validate(doc), "pages": str(doc.get("pages") or ""),
            "recommend": sub.get("recommend"), "reason": str(sub.get("reason") or ""),
            "spot": spot(run), "header": chrome_use(run), "plan": header_plan(run, 1080, 184),
            "fixed": [str(f.get("what") if isinstance(f, dict) else f) for f in (doc.get("fixed") or [])][:8],
            "pick": pick(run), "choices": CHOICES, "roles": role_thumbs(run)}


def board_block(run: Path) -> str:
    doc = load(run)
    if doc is None or validate(doc):
        return ""
    if drop(run):
        sp = spot(run)
        return (f"\n## 쪽 구조(06 구조 읽기 · 사람이 고름)\n- 제목 아래 부제 줄이 **없다** — 장마다 한 줄 요지(message)는 본문 안 "
                f"「핵심 문장」 자리({sp['where']})에 들어간다. 배치 스케치에 그 자리를 먼저 두고 나머지를 배치한다.\n"
                + (f"- {', '.join(sorted(_said_ns(run), key=lambda x: (len(x), x)))}장은 바로 앞 키 메시지 슬라이드가 같은 문장을 보여 주므로 그 자리를 두지 않는다.\n" if _said_ns(run) else ""))
    return "\n## 쪽 구조(06 구조 읽기 · 사람이 고름)\n- 한 줄 요지는 제목 아래 부제 줄에 있다(본문에 다시 쓰지 않는다).\n"


def theme_block(run: Path) -> str:
    doc = load(run)
    if doc is None or validate(doc):
        return ""
    hd = chrome_use(run) or {}
    lines = ["\n### 쪽 구조는 06에서 정했다(바꾸지 않는다)"]
    rs = roles(run)
    if rs:
        lines.append("- 장 종류별 기준 쪽(그 장은 그 쪽을 보고 짠다, 여러 쪽 모양을 섞지 않는다): "
                     + " · ".join(f"{ROLES[k]} = 레퍼런스 {v}쪽" for k, v in rs.items())
                     + ". 우리 덱의 목차는 목차(개요) 쪽, 표지는 표지 쪽, 간지는 간지 쪽, 제목줄·상자는 본문 쪽 기준.")
    if hd:
        lines.append(f"- 제목줄: {'맞춤 틀(theme/chrome.html)로 짠다' if hd['use'] == 'custom' else '엔진 구조 + CSS'} — {hd['reason']}")
    if drop(run):
        sp = spot(run)
        lines.append(f"- 부제 줄 없음 — 요지는 본문 「핵심 문장」({sp['where']}). 그 모양({sp['how'] or '레퍼런스대로'})을 "
                     "theme.css에서 `.slide__msg`(「템플릿 슬라이드」의 핵심 문장 줄)로 꾸민다. 06에서 읽은 자리는 출발점이다 — 최종 자리·모양은 key_message에 적는다.")
    else:
        lines.append("- 부제 줄 있음(제목 아래 한 줄 요지).")
    return "\n".join(lines) + "\n"


def build_prompt(run: Path) -> str:
    run = Path(run)
    files = "\n".join(f"- {p}" for p in _uploads(run)) or "- (없음)"
    sug = ""
    try:
        import ref_table
        rows = [f"- {s['name']}: " + ", ".join(f"{k}쪽 {'·'.join(v)}" for k, v in s["pages"].items())
                for s in ref_table.suggestions(run) if s.get("pages")]
        sug = "\n".join(rows)
    except Exception:
        pass
    return f"""# 쪽 구조 읽기 — 06 「슬라이드 배치」보다 먼저

레퍼런스에서 **꾸밈이 아니라 구조**를 읽는다 — 쪽마다 반복되는 제목줄 구성, 장의 요지를 어디에 어떤 모양으로 두는지,
고정 자리. 이 판단이 06 배치(레퍼런스 배정표·스케치)에 먼저 들어가고, 07은 그 위에 색·모양만 입힌다.
여러 쪽의 모양을 섞지 말고, 본문 쪽 가운데 **대표 쪽**을 정해 그 쪽 기준으로 읽는다(pages에 적는다).

## 올린 레퍼런스
{files}

## AI가 앞서 추천한 쓰임새(참고)
{sug or "- (없음)"}

## 읽을 것
0. **쪽 역할 짝짓기** — 레퍼런스 쪽마다 역할을 정한다: 표지(cover)·목차 또는 개요(toc — 목차가 따로 없으면 전체 구성을
   한 장에 보여 주는 개요 쪽)·간지(divider)·본문(body). 그 장 종류를 짤 때 그 쪽을 기준으로 한다 — 「목차와 비슷해 보이는
   본문 쪽」을 목차로 삼지 않는다. 없는 역할은 비운다.
1. **제목줄 구성** — 이름표·번호·제목·부제가 어떻게 놓이나. 엔진 제목줄(`이름표 → 제목 → 부제`가 세로로 쌓임) + CSS로 되면
   `header.use = "engine"`, 엔진 구조에 없는 칸(따로 떨어진 번호·아이콘 자리·두 줄 이름표)이 꼭 있어야 하면 `"custom"`
   (07에서 theme/chrome.html로 짠다). 경제적인 쪽(engine)이 기본이다.
2. **부제 줄** — 레퍼런스 제목 아래에 한 줄 요지(부제)가 있나. 없으면 `subtitle.recommend = "drop"`이고, 그 대신 요지를 **본문 어디에
   어떤 모양으로** 두는지 `message_spot`에 적는다(예: 「본문 위 짙은 강조 띠 안 흰 굵은 글」 「오른쪽 결론 상자」). 있으면 `"keep"`.
   이것은 추천이다 — 사람이 06 화면에서 고른다.
3. **고정 자리** — 쪽마다 같은 자리에 있는 것(쪽 번호 원·출처 줄·로고 등).
4. **제목줄 높이·제목 크기** — 대표 쪽에서 제목줄(이름표~제목~부제 아래 경계까지)이 쪽 높이의 몇 %인지(`header.height_ratio`,
   0.06~0.35), 제목 글자 높이가 쪽 높이의 몇 %인지(`header.title_px_ratio`, 0.02~0.08), 제목이 보통 몇 줄인지(`title_lines` 1|2).
   엔진이 이 비율로 제목줄 높이·제목 크기를 정한다(들어갈 줄보다 낮으면 최소값). 그림 캔버스 크기가 여기에 달려 있다.
   제목줄 안에 **큰 요지 문장 덩어리**(제목 아래 굵은 한두 줄 헤드라인)가 들어 있으면 그 덩어리 높이 비율을 `header.msg_ratio`로 따로 적는다
   — 사람이 부제 줄을 빼면 요지는 본문으로 가니 엔진이 그만큼 제목줄을 줄인다(안 적으면 제목줄 아래가 크게 빈다).
   글꼴·굵기·자간은 07에서 정한다(꾸밈). 본문 최소 글자 크기는 04 분량 기준 그대로다(레퍼런스가 작아도 따라 하지 않는다).

## 저장: run 루트 `page_structure.json`
```json
{{"pages": "9",
  "roles": {{"cover": "1", "toc": "4", "divider": "3", "body": "5-12"}},
  "header": {{"use": "custom", "reason": "9쪽 이름표는 굵은 글자 뒤에 작은 원 번호 — 번호 칸이 따로 필요",
             "height_ratio": 0.15, "msg_ratio": 0.0, "title_px_ratio": 0.045, "title_lines": 1}},
  "subtitle": {{"recommend": "drop", "reason": "9~12쪽 모두 제목 아래 부제가 없고 요지는 본문 위 띠에 있다"}},
  "message_spot": {{"where": "본문 맨 위 강조 띠", "how": "짙은 남색 띠 안 흰 굵은 글, 왼쪽 작은 아이콘"}},
  "fixed": [{{"what": "오른쪽 아래 쪽 번호", "pages": "5-12"}}]}}
```
저장한 뒤 go. 구조 읽기를 하지 않기로 했으면 `{PROMPT_DIR}/declined` 파일을 만들고 go.
"""


def write_prompt(run: Path) -> Path:
    d = Path(run) / PROMPT_DIR
    d.mkdir(exist_ok=True)
    p = d / "prompt.md"
    p.write_text(build_prompt(run), encoding="utf-8")
    return p
