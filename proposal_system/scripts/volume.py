# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

import diagram

MODE_FILE = "volume_mode.json"
PICKS_FILE = "volume_picks.json"
MODES = {"present": "발표용 기준 적용", "handout": "배포용 기준", "off": "적용 안 함"}
MODE_HELP = {
    "present": "한 장에 의미 하나, 블록 3~4개(최대 6), 블록당 4줄(약 60자). 덜어낸 설명은 발표자 메모로 옮깁니다. "
               "넘치는 장은 05에서 덜어내기 → 그래도 많으면 나누기를 추천합니다.",
    "handout": "발표자 없이 읽히는 문서 — 내용은 빠짐없이 싣되, 긴 문단 대신 단계·항목으로 나눠 도식으로 보이게 하고, 한 장이 약 500자를 넘으면 슬라이드를 나눕니다. 화면에서 뺀 설명과 출처는 발표자 메모로 옮깁니다.",
    "off": "원문 분량 그대로 갑니다. 05에는 장마다 수치만 보이고 추천은 하지 않습니다.",
}
SOURCES = ["한 장을 고집하지 말고 장수를 늘린다", "슬라이드는 읽는 문서가 아니다", "내용량 절제와 블록화",
           "도식화 4단계 — 덜어내기 먼저", "긴 글은 키워드와 이미지 한 장으로", "단순 도형 우선"]
PICKS = {"trim": "덜어내기(메모로 옮김)", "split": "2장으로 나누기", "keep": "그대로"}


STATEMENT_FILE = "statement_picks.json"
STATEMENT_MAX = 3


PRESENT = {"total": 220, "blocks_ideal": 4, "blocks_max": 6, "block_chars": 60}
HANDOUT_TOTAL = 500
SKIP_ROLES = re.compile(r"cover|toc|closing|표지|목차|끝인사|감사|간지|divider", re.I)


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _read(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_mode(run: Path) -> "str | None":
    d = _read(Path(run) / MODE_FILE)
    m = d.get("mode") if isinstance(d, dict) else None
    return m if m in MODES else None


def save_mode(run: Path, mode: str, by: str = "dashboard") -> dict:
    if mode not in MODES:
        raise ValueError(f"분량 기준은 {', '.join(MODES)} 중 하나입니다")
    doc = {"_note": "사람 전속 기록 — run 화면에서 고른 분량 기준. 에이전트가 대신 고르지 않는다.",
           "mode": mode, "by": by, "at": _now()}
    (Path(run) / MODE_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def load_picks(run: Path) -> dict:
    d = _read(Path(run) / PICKS_FILE)
    return d if isinstance(d, dict) and isinstance(d.get("picks"), dict) else {"picks": {}}


def save_picks(run: Path, picks: dict, by: str = "dashboard") -> dict:
    clean = {str(k): v for k, v in (picks or {}).items() if v in PICKS}
    doc = {"_note": "사람 전속 기록 — 05에서 장마다 고른 분량 조정(덜어내기·나누기·그대로). 에이전트는 이대로 storyline을 고친다.",
           "picks": clean, "by": by, "at": _now()}
    (Path(run) / PICKS_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


STATEMENT_SUGGEST = "statement_suggest.json"


def load_statements(run: Path) -> dict[str, bool]:
    d = _read(Path(run) / STATEMENT_FILE) or {}
    return {str(k): bool(v) for k, v in (d.get("picks") or {}).items()} if isinstance(d, dict) else {}


def save_statements(run: Path, picks: dict, by: str = "dashboard") -> dict:
    clean = {str(k): bool(v) for k, v in (picks or {}).items()}
    if sum(clean.values()) > STATEMENT_MAX:
        raise ValueError(f"키 메시지 슬라이드는 덱에 {STATEMENT_MAX}장까지입니다(강조는 소수에만 — 많으면 강조가 사라집니다)")
    doc = {"_note": "사람 전속 기록 — run 화면 06 시작에서 고른 키 메시지 슬라이드(키 = 원래 장 번호). 에이전트가 대신 고르지 않는다.",
           "picks": clean, "by": by, "at": _now()}
    (Path(run) / STATEMENT_FILE).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def is_statement(slide: dict) -> bool:
    return bool(isinstance(slide.get("fields"), dict) and slide["fields"].get("statement"))


def statement_text(slide: dict) -> str:
    st = slide.get("statement") if isinstance(slide.get("statement"), dict) else {}
    flat = lambda v: re.sub(r"[^0-9A-Za-z가-힣]", "", str(v or ""))
    for t in (st.get("text"), slide.get("message")):
        if flat(t) and flat(t) != flat(slide.get("title")):
            return str(t).strip()
    return ""


def recommend_mode(run: Path) -> tuple[str, str]:
    text = ""
    files = [Path(run) / "brief.md"] + sorted((Path(run) / "our_info" / "extracted").glob("*.txt"))
    for p in files:
        if p.is_file():
            text += p.read_text(encoding="utf-8", errors="replace")[:200000]
    m = re.search(r"(PT\s*심사|발표\s*\d+\s*분|발표\s*시간|프레젠테이션|발표\s*평가|강의|교안)", text)
    if m:
        return "present", f"공고·브리프에 「{re.sub(r'\s+', ' ', m.group(1))}」 언급이 있습니다 — 사람이 말하며 보여 주는 덱입니다"
    return "handout", "공고·브리프에 발표 심사가 보이지 않습니다 — 읽히는 문서로 봤습니다"


def _texts(v: Any) -> list[str]:
    if isinstance(v, str):
        return [v] if v.strip() else []
    if isinstance(v, dict):
        return [" ".join(t for x in v.values() for t in _texts(x))] if v else []
    if isinstance(v, list):
        out = []
        for x in v:
            t = " ".join(_texts(x))
            if t.strip():
                out.append(t)
        return out
    return []


def blocks(slide: dict) -> list[str]:
    out: list[str] = []
    for v in (slide.get("fields") or {}).values() if isinstance(slide.get("fields"), dict) else []:
        out += _texts(v) if isinstance(v, list) else [" ".join(_texts(v))]
    out += [b for b in (slide.get("bullets") or []) if isinstance(b, str) and b.strip()]
    return [b for b in out if b.strip()]


def measure(slide: dict) -> dict:
    bs = blocks(slide)
    chars = sum(len(re.sub(r"\s+", "", b)) for b in bs) + len(re.sub(r"\s+", "", str(slide.get("message") or "")))
    longest = max((len(re.sub(r"\s+", "", b)) for b in bs), default=0)

    return {"chars": chars, "blocks": len(bs) + (1 if str(slide.get("message") or "").strip() else 0), "longest": longest}


def budget(mode: "str | None") -> int:
    return PRESENT["total"] if mode == "present" else HANDOUT_TOTAL


def size(text: str) -> int:
    return len(re.sub(r"\s+", "", str(text)))


def memo(slide: dict) -> str:
    v = slide.get("notes")
    return "\n".join(str(x) for x in v if str(x).strip()) if isinstance(v, list) else str(v or "").strip()


def _skip(slide: dict) -> bool:
    return bool(SKIP_ROLES.search(f"{slide.get('role') or ''} {slide.get('template_id') or ''} {slide.get('title') or ''}"))


def judge(slide: dict, mode: "str | None", capacity: int = 0) -> dict:
    m = measure(slide)
    reasons: list[str] = []
    rec = "keep"
    if mode == "present" and not _skip(slide):
        if m["chars"] > PRESENT["total"]:
            reasons.append(f"글 {m['chars']}자 — 발표용 그림 장 예산 약 {PRESENT['total']}자")
        if m["longest"] > PRESENT["block_chars"]:
            reasons.append(f"가장 긴 블록 {m['longest']}자 — 블록당 4줄(약 {PRESENT['block_chars']}자)")
        if m["blocks"] > PRESENT["blocks_max"]:
            reasons.append(f"블록 {m['blocks']}개 — 한 화면 최대 {PRESENT['blocks_max']}개(3~4개가 가장 잘 읽힘)")
        if reasons:

            rec = "split" if m["blocks"] > PRESENT["blocks_max"] else "trim"
    elif mode == "handout" and not _skip(slide):
        if m["longest"] > diagram.PARAGRAPH:
            reasons.append(f"가장 긴 글 {m['longest']}자 — 문단이라 도식이 되지 않음")
            rec = "trim"
        if m["chars"] > HANDOUT_TOTAL:
            reasons.append(f"글 {m['chars']}자 — 한 장에 약 {HANDOUT_TOTAL}자를 넘음")
            rec = "split"
        if capacity and m["chars"] > capacity:
            reasons.append(f"글 {m['chars']}자 — 하한 글자 크기로 담을 수 있는 약 {capacity}자를 넘음")
            rec = "split"
    if reasons and mode in ("present", "handout"):
        kinds = diagram.buried(blocks(slide))
        if kinds:
            reasons.append("문장에 묻힌 " + "·".join(kinds) + " — 나눠 적으면 도식으로 그릴 수 있음")
    return {**m, "over": bool(reasons), "reasons": reasons, "rec": rec}


def rows(run: Path, capacity: int = 0) -> list[dict]:
    run = Path(run)
    st = _read(run / "storyline.json") or {}
    mode = load_mode(run)
    picks = load_picks(run)["picks"]
    pp, sp = run / PICKS_FILE, run / "storyline.json"
    if pp.is_file() and sp.is_file() and sp.stat().st_mtime > pp.stat().st_mtime:
        picks = {}
    stp, stf = load_statements(run), run / STATEMENT_FILE
    if stf.is_file() and sp.is_file() and sp.stat().st_mtime > stf.stat().st_mtime:
        stp = {}
    out = []
    for s in st.get("slides") or []:
        if not isinstance(s, dict):
            continue
        n = str(s.get("n") or s.get("slide_id") or "")
        if is_statement(s):
            out.append({"n": n, "title": str(s.get("title") or ""), "statement_slide": True, "chars": 0, "blocks": 0,
                        "longest": 0, "over": False, "reasons": [], "rec": "keep", "pick": "keep",
                        "st_rec": False, "st_text": "", "st_why": "", "st_pick": False})
            continue
        j = judge(s, mode, capacity)
        st_rec = isinstance(s.get("statement"), dict) and bool(statement_text(s))
        out.append({"n": n, "title": str(s.get("title") or ""), **j, "memo": memo(s),
                    "pick": picks.get(n) or (j["rec"] if j["over"] else "keep"),
                    "st_rec": st_rec, "st_text": statement_text(s),
                    "st_why": str((s.get("statement") or {}).get("why") or "") if st_rec else "",
                    "st_pick": stp.get(n, st_rec) if stp else st_rec})
    return out


def adjust_pending(run: Path) -> list[dict]:
    run = Path(run)
    pp, sp = run / PICKS_FILE, run / "storyline.json"
    if not pp.is_file() or not sp.is_file() or sp.stat().st_mtime > pp.stat().st_mtime:
        return []
    picks = load_picks(run)["picks"]
    st = _read(sp) or {}
    by = {str(s.get("n") or s.get("slide_id") or ""): s for s in st.get("slides") or [] if isinstance(s, dict)}
    return [{"n": n, "pick": p, "title": str((by.get(n) or {}).get("title") or "")}
            for n, p in picks.items() if p in ("trim", "split") and n in by]


INSERT_FILE = "statement_insert.json"


def _slides(run: Path) -> tuple[dict, list]:
    st = _read(Path(run) / "storyline.json") or {}
    return st, [x for x in st.get("slides") or [] if isinstance(x, dict)]


def _engine_inserted(s: dict) -> bool:
    return is_statement(s) and (s.get("fields") or {}).get("statement_by") == "engine"


def statement_suggest(run: Path) -> dict:
    d = _read(Path(run) / STATEMENT_SUGGEST)
    d = d if isinstance(d, dict) else {}
    it = d.get("items") if isinstance(d.get("items"), dict) else {}
    return {"items": {str(k): str(v or "") for k, v in list(it.items())[:STATEMENT_MAX]}, "none": str(d.get("none") or "").strip()}


def statement_missing(run: Path) -> bool:
    st, slides = _slides(run)
    sg = statement_suggest(run)
    meta = st.get("meta") if isinstance(st.get("meta"), dict) else {}
    return bool(slides) and not (sg["items"] or sg["none"] or str(meta.get("statement_none") or "").strip()
                                 or any(isinstance(x.get("statement"), dict) or is_statement(x) for x in slides))


def statement_rows(run: Path) -> list[dict]:
    _, slides = _slides(run)
    picks = load_statements(run)
    has_pick_file = (Path(run) / STATEMENT_FILE).is_file()
    inserted = {str((x.get("fields") or {}).get("statement_for")) for x in slides if _engine_inserted(x)}
    later = statement_suggest(run)["items"]
    out, k = [], 0
    for x in slides:
        if _engine_inserted(x):
            continue
        k += 1
        if is_statement(x):
            continue
        n = str(k)
        rec = (isinstance(x.get("statement"), dict) or n in later) and bool(statement_text(x))
        out.append({"n": n, "title": str(x.get("title") or ""), "rec": rec, "text": statement_text(x),
                    "why": (str((x.get("statement") or {}).get("why") or "") or later.get(n, "")) if rec else "",
                    "pick": picks.get(n, rec) if has_pick_file else rec, "inserted": n in inserted,
                    "frame": str(x.get("template_id") or "") in FRAME_TEMPLATES})
    return out


FRAME_TEMPLATES = ("cover_slide", "agenda", "closing_thanks", "section_divider")


def statement_view(run: Path) -> dict:
    run = Path(run)
    rows_ = statement_rows(run)
    locked = (run / "wireframe.json").is_file()
    meta = _slides(run)[0].get("meta")
    none = statement_suggest(run)["none"] or (str(meta.get("statement_none") or "").strip() if isinstance(meta, dict) else "")
    return {"recs": sum(1 for r in rows_ if r["rec"]), "none": none, "rows": rows_, "max": STATEMENT_MAX, "saved": (run / STATEMENT_FILE).is_file(), "locked": locked,
            "picked": sum(1 for r in rows_ if r["pick"]), "inserted": sum(1 for r in rows_ if r["inserted"])}


def statement_sync_needed(run: Path) -> bool:
    run = Path(run)
    if (run / "wireframe.json").is_file() or not (run / STATEMENT_FILE).is_file():
        return False
    _, slides = _slides(run)
    if not slides:
        return False
    want = {n for n, on in load_statements(run).items() if on}
    have = {str((x.get("fields") or {}).get("statement_for")) for x in slides if _engine_inserted(x)}
    valid = {r["n"] for r in statement_rows(run) if r["text"]}
    if (want & valid) != have:
        return True

    ins, deck = run / INSERT_FILE, run / "deck.json"
    if not (have and ins.is_file() and deck.is_file()):
        return False
    rec = _read(ins) or {}
    ts = rec.get("inserted_ts") if isinstance(rec, dict) else None
    if ts is None:
        ts = ins.stat().st_mtime
    return deck.stat().st_mtime < float(ts)


def insert_statements(run: Path) -> dict:
    run = Path(run)
    sp = run / "storyline.json"
    st, slides = _slides(run)
    base = [x for x in slides if not _engine_inserted(x)]
    picks = {n for n, on in load_statements(run).items() if on}
    out, added = [], []
    for k, x in enumerate(base, 1):
        n = str(k)
        text = statement_text(x)
        if n in picks and text and str(x.get("template_id") or "") not in FRAME_TEMPLATES:
            out.append({"title": text, "message": "", "section": x.get("section"), "template_id": "section_divider",
                        "fields": {"section_number": "", "section_title": text, "statement": True,
                                   "statement_for": n, "statement_by": "engine"},
                        "form_choice_rec": {"draw": "html", "motion": False,
                                            "why": "키 메시지 슬라이드 — 엔진이 짙은 바탕 한 문장으로 그린다(그림 장으로 그리지 않는다)"}})
            added.append(n)
        out.append(x)
    for k, x in enumerate(out, 1):
        x["n"] = str(k)
    st["slides"] = out
    sp.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    record_insert_sha(run, added, inserted_ts=dt.datetime.now().timestamp())
    return {"added": added, "slides": len(out)}


def record_insert_sha(run: Path, added: "list | None" = None, inserted_ts: "float | None" = None) -> None:
    import hashlib
    run = Path(run)
    prev = _read(run / INSERT_FILE) or {}
    sha = hashlib.sha256((run / "storyline.json").read_bytes()).hexdigest()[:16]


    ts = inserted_ts if inserted_ts is not None else prev.get("inserted_ts")
    (run / INSERT_FILE).write_text(json.dumps({"_note": "엔진 기록 — 키 메시지 슬라이드만 넣은 storyline 지문(05 재확인 면제 판정용)",
                                               "sha": sha, "added": added if added is not None else prev.get("added") or [],
                                               "inserted_ts": ts, "at": _now()}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def engine_only_change(run: Path) -> bool:
    run = Path(run)
    rec = _read(run / INSERT_FILE) or {}
    if not isinstance(rec, dict) or not rec.get("sha"):
        return False
    try:
        import hashlib
        return hashlib.sha256((run / "storyline.json").read_bytes()).hexdigest()[:16] == rec["sha"]
    except OSError:
        return False


def adjust_why(items: list[dict]) -> str:
    lines = "; ".join(f"{x['n']}장({x['title'][:20]}) → " + ("앞에 키 메시지 슬라이드" if x["pick"] == "statement" else PICKS[x["pick"]])
                      for x in items)
    st_line = ""
    return ("「에이전트 차례」 사람이 05에서 분량 조정을 골랐다 — " + lines + ". " + st_line +
            "덜어내기: 부연·중복 문장을 지우고, 문단은 순서·갈래·묶음·수치대로 한 줄씩 나눠 「이름: 내용」으로 적는다(근거·숫자·이름은 남긴다). 지운 설명은 그 장의 notes(발표자 메모)로 옮긴다. "
            "나누기: 답하는 질문이 다른 곳에서 두 장으로 자르고 나눈 장마다 그 장의 내용을 말하는 제목을 쓴다(장 번호 n은 뒤로 밀어 다시 매긴다). "
            "storyline.json을 고치고 go.")


def _card_line(names: "list[str]", why: str = "") -> str:
    import design_knowledge_cards
    have = " · ".join(f"「{n}」" for n in names if design_knowledge_cards.has_card(n))
    return f"- 근거(디자인지식): {have}{' — ' + why if why else ''}\n" if have else f"- {why}\n" if why else ""


def statement_prompt() -> str:
    return ("\n\n## 키 메시지 슬라이드 후보(반드시 판단해 적는다)\n"
            f"덱 전체에서 **0~{STATEMENT_MAX}장**만, 그 장의 메시지가 덱의 결론·전환점이라 한 문장을 화면 가득 보여 줄 가치가 있으면 그 장에 "
            '`"statement": {"text": "그 장 요지(또는 핵심 주장) 문장 그대로", "why": "왜 이 장인지 한 줄"}`을 적는다. '
            "새 문장을 지어내지 않는다. 그 장 제목과 같은 문장은 쓰지 않는다(바로 다음 화면에서 되풀이된다). 엔진이 06 시작에서 사람에게 권하고, 사람이 고르면 엔진이 그 장 앞에 짙은 바탕 한 문장 장을 넣는다(직접 넣지 말 것).\n"
            '- 그럴 장이 없으면 최상위 meta에 `"statement_none": "없는 이유 한 줄"`을 적는다 — 아무것도 적지 않으면 사람 화면에 추천이 빈 채로 뜬다.\n'
            + _card_line(["핵심 하나는 화면 가득 키운다", "강조는 소수에만 준다"], "많으면 강조가 사라진다."))


def prompt_block(run: Path) -> "str | None":
    mode = load_mode(run)
    if mode not in ("present", "handout"):
        return None
    if mode == "present":
        body = (f"- 한 장에 의미 하나 — 듣는 사람의 질문 하나에 답하고, 함께 봐야 판단되는 질문만 한 장에 둔다. 본문은 블록(항목) 3~4개가 가장 잘 읽히고 최대 {PRESENT['blocks_max']}개, "
                f"블록 하나는 4줄(약 {PRESENT['block_chars']}자) 이내, 그림 장 전체는 약 {PRESENT['total']}자 안에서 쓴다.\n"
                "- 문단 → 핵심 문장 → 키워드 순으로 덜어낸다. 숫자는 문장 안에 두지 말고 따로 뺀다. 근거·증거는 버리지 않는다.\n"
                "- 덜어낸 세부 설명은 버리지 말고 그 장의 `notes`(발표자 메모)에 옮긴다.\n"
                "- 덜어내도 넘치면 장을 나눈다(제목 끝 (1/2)·(2/2)). 장수가 느는 것은 비용이 아니라 호흡이다.\n" + diagram.rule(mode))
    else:
        body = (f"- 발표자 없이 읽히는 문서다 — 사실은 빠짐없이 싣되, 장마다 읽는 사람의 질문 하나에 답한다. 함께 봐야 판단되는 질문은 한 장에 두고, 공백 빼고 약 {HANDOUT_TOTAL}자를 넘을 때만 질문대로 나눈다.\n" + diagram.rule(mode))
    body += ("\n- 원본이 긴 문서여도 옮겨 적지 않는다 — 장마다 주장 하나와 그것을 받치는 사실만 고른다. 원본이 길다고 장을 늘리지 않는다.")
    return (f"\n\n## 분량 기준 — 사람이 「{MODES[mode]}」을 골랐다\n{body}\n"
            + _card_line(SOURCES) +
            "- 05에서 엔진이 장마다 재고, 넘친 장은 사람에게 덜어내기·나누기를 권한다.\n")
