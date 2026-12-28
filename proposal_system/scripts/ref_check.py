# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import theme_ref

RESULT = {"07": theme_ref.SELF_FILE, "11": "imagedeck/ref_check.json"}
PICK = {"07": "ref_check_07_pick.json", "11": "ref_check_11_pick.json"}
CHOICES = {"fix": "고치기", "keep": "이대로 두기"}
OPEN = ("다름", "레퍼런스에 없음", "비슷함")
CROPS = "ref_check/_crops"


def _json(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _mtime(p: Path) -> float:
    return theme_ref._mtime(p)


def drawn_entries(run: Path) -> list[dict]:
    man = _json(Path(run) / "imagedeck_manifest.json")
    return [s for s in (man or {}).get("slides") or [] if isinstance(s, dict) and s.get("render") == "html_form"
            and s.get("form_choice") == "drawn"] if isinstance(man, dict) else []


def _drawn_src(run: Path, e: dict) -> Path:
    import slide_form
    return Path(run) / (e.get("drawn_file") or f"{slide_form.DRAWN_DIR}/{slide_form.drawn_name(e['n'])}")


def _shot(run: Path, e: dict) -> Path:
    return Path(run) / "imagedeck" / "slides" / str(e.get("out_name") or "")


def applies(run: Path, rnd: str) -> bool:
    run = Path(run)
    if not theme_ref.self_check_on(run) or not theme_ref.has_refs(run):
        return False
    return rnd == "07" or bool(drawn_entries(run))


def _ready(run: Path, rnd: str) -> bool:
    if rnd == "07":
        return theme_ref.preview_fresh(run)
    return all(_shot(run, e).is_file() and _mtime(_shot(run, e)) >= _mtime(_drawn_src(run, e)) for e in drawn_entries(run))


def _src_time(run: Path, rnd: str) -> float:
    run = Path(run)
    if rnd == "07":
        return max(_mtime(run / x) for x in ("theme/theme.css", theme_ref.chrome_tpl.FILE, theme_ref.MASTER))
    return max([_mtime(_drawn_src(run, e)) for e in drawn_entries(run)] or [0.0])


def _box(v: Any) -> "list[float] | None":
    try:
        x, y, w, h = (float(n) for n in v)
    except (TypeError, ValueError):
        return None
    x, y = min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)
    w, h = min(w, 1.0 - x), min(h, 1.0 - y)
    return [x, y, w, h] if w > 0.01 and h > 0.01 else None


def items(run: Path, rnd: str) -> "list[dict] | None":
    doc = _json(Path(run) / RESULT[rnd])
    if not isinstance(doc, dict):
        return None
    out = []
    for i in doc.get("items") or []:
        if not isinstance(i, dict) or not str(i.get("what") or "").strip():
            continue
        r = i.get("ref") if isinstance(i.get("ref"), dict) else {}
        o = i.get("out") if isinstance(i.get("out"), dict) else {}
        out.append({"what": str(i["what"]).strip(), "reference": str(i.get("reference") or ""), "sample": str(i.get("sample") or ""),
                    "verdict": i.get("verdict") if i.get("verdict") in theme_ref.VERDICTS else "다름",
                    "fix": str(i.get("fix") or i.get("reason") or ""), "slides": str(i.get("slides") or ""),
                    "ref": {"file": str(r.get("file") or ""), "page": int(r["page"]) if str(r.get("page") or "").isdigit() else 0,
                            "box": _box(r.get("box"))},
                    "out": {"n": str(o.get("n") or ""), "box": _box(o.get("box"))}})
    return out


def picks(run: Path, rnd: str) -> dict[str, dict]:
    doc = _json(Path(run) / PICK[rnd])
    return {str(k): v for k, v in (doc.get("items") or {}).items() if isinstance(v, dict)} if isinstance(doc, dict) else {}


def open_items(run: Path, rnd: str) -> list[dict]:
    ps = picks(run, rnd)
    return [i for i in items(run, rnd) or [] if i["verdict"] in OPEN
            and not (ps.get(i["what"], {}).get("choice") == "keep" and ps[i["what"]].get("verdict") == i["verdict"])]


def status(run: Path, rnd: str) -> "str | None":
    run = Path(run)
    if not applies(run, rnd):
        return None
    ready = _ready(run, rnd)
    t_res, t_pick = _mtime(run / RESULT[rnd]), _mtime(run / PICK[rnd])
    if items(run, rnd) is None or (rnd == "07" and t_res < max(_mtime(run / theme_ref.CHECK_FILE), _mtime(theme_ref.mode_path(run)))):
        return "check" if ready else None
    left = open_items(run, rnd)
    if not left:
        return "done"
    if t_pick < t_res:
        return "pick"
    if _src_time(run, rnd) > t_pick:
        return "check" if ready else None
    return "fix"


def save_picks(run: Path, rnd: str, chosen: dict, by: str = "dashboard") -> dict:
    run = Path(run)
    left = open_items(run, rnd)
    miss = [i["what"] for i in left if (chosen or {}).get(i["what"]) not in CHOICES]
    if miss:
        raise ValueError("「고치기 / 이대로 두기」를 고르지 않은 것: " + ", ".join(miss))
    ps = picks(run, rnd)
    ps.update({i["what"]: {"choice": chosen[i["what"]], "verdict": i["verdict"]} for i in left})
    doc = {"_note": "사람 전속 기록 — run 화면 레퍼런스 대조에서 고른 것. 에이전트가 대신 고르지 않는다.", "items": ps, "by": by,
           "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    (run / PICK[rnd]).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return doc


def _ref_image(run: Path, r: dict) -> "Path | None":
    import look, ref_table
    if not (r["page"] or r["file"]):
        return None
    ups = [f for f in ref_table._uploads(run) if not r["file"] or f.name == Path(r["file"]).name]
    for f in ups:
        if f.suffix.lower() != ".pdf":
            if r["file"]:
                return f
        elif r["page"]:
            try:
                return Path(run) / look.page_big(run, str(f), r["page"])
            except Exception:
                return None
    return None


def _out_image(run: Path, rnd: str, n: str) -> "Path | None":
    run = Path(run)
    if rnd == "07":
        meta = _json(run / "theme_preview" / "meta.json") or {}
        f = next((run / "theme_preview" / str(i.get("file")) for i in meta.get("items") or [] if str(i.get("n")) == n), None)
    else:
        f = next((_shot(run, e) for e in drawn_entries(run) if str(e.get("n")) == n), None)
    return f if f and f.is_file() else None


def _crop(run: Path, src: "Path | None", box: "list[float] | None") -> "str | None":
    if not src or not src.is_file():
        return None
    key = hashlib.sha1(f"{src.name}|{src.stat().st_mtime_ns}|{box}".encode("utf-8")).hexdigest()[:14]
    out = Path(run) / CROPS / f"{key}.png"
    if not out.is_file():
        try:
            from PIL import Image
            with Image.open(src) as im:
                im = im.convert("RGB")
                if box:
                    W, H = im.size
                    im = im.crop((int(box[0] * W), int(box[1] * H), max(int((box[0] + box[2]) * W), int(box[0] * W) + 1),
                                  max(int((box[1] + box[3]) * H), int(box[1] * H) + 1)))
                im.thumbnail((1000, 700))
                out.parent.mkdir(parents=True, exist_ok=True)
                im.save(out)
        except (OSError, ValueError):
            return None
    return out.relative_to(Path(run)).as_posix()


def view(run: Path, rnd: str) -> "dict | None":
    run = Path(run)
    if not applies(run, rnd):
        return None
    its, st = items(run, rnd), status(run, rnd)
    if its is None:
        return {"status": st, "items": [], "seen": 0}
    doc, ps = _json(run / RESULT[rnd]) or {}, picks(run, rnd)
    asking = {i["what"] for i in open_items(run, rnd)}
    rows = []
    for i in its:
        p = ps.get(i["what"], {})
        rows.append({**{k: i[k] for k in ("what", "reference", "sample", "verdict", "fix", "slides")},
                     "page": i["ref"]["page"], "n": i["out"]["n"], "open": i["what"] in asking, "differs": i["verdict"] in OPEN,
                     "choice": p.get("choice") if p.get("verdict") == i["verdict"] else None,
                     "default": "keep" if i["verdict"] == "비슷함" else "fix",
                     "ref_img": _crop(run, _ref_image(run, i["ref"]), i["ref"]["box"]),
                     "out_img": _crop(run, _out_image(run, rnd, i["out"]["n"]), i["out"]["box"])})
    return {"status": st, "items": rows, "seen": len(rows), "judge": doc.get("judge") if doc.get("judge") in ("other", "self") else "",
            "summary": str(doc.get("summary") or ""), "choices": CHOICES}


def _fix_list(run: Path, rnd: str) -> str:
    ps = picks(run, rnd)
    return " · ".join(f"「{i['what']}」({i['verdict']}: {i['fix'] or i['reference']})" for i in open_items(run, rnd)
                      if ps.get(i["what"], {}).get("choice") == "fix")


def step(run: Path, rnd: str, rid: str, handoff: str) -> "dict | None":
    run, st = Path(run), status(run, rnd)
    base = {"kind": "llm", "handoff": handoff, **({"for_stage": "design_contract"} if rnd == "07" else
                                                  {"for_stage": "imagedeck_collect", "folder": "11"})}
    res = run / RESULT[rnd]
    if st == "pick":
        n = len(open_items(run, rnd))
        where = "07 테마 칸" if rnd == "07" else "11 슬라이드정독 칸"
        return {**base, "awaiting_human": f"ref_check_{rnd}",
                "why": f"「사람 차례」 레퍼런스와 다른 것이 {n}개 남았다 — 사람이 run 화면 {where}의 「레퍼런스와 다른 것」에서 "
                       "항목마다 「고치기 / 이대로 두기」를 고른다. 에이전트는 그때까지 기다린다(대신 고르지 않는다).",
                "command": f"run 화면 /run/{rid} 의 「레퍼런스와 다른 것」에서 고르기 (실행 명령 아님)"}
    base["substep"] = "self_check" if rnd == "07" else "ref_check_agent"
    if st == "fix":
        how = ("테마(맞춤 CSS·제목줄 틀·적용안)를 고쳐" if rnd == "07" else "그 모양이 쓰인 drawn/NN.html을 **모두** 고쳐")
        return {**base, "why": f"「에이전트 차례」 사람이 「고치기」를 고른 것: {_fix_list(run, rnd)}. {how} 저장하고 go — 엔진이 다시 찍으면 "
                               "다음 차례에 다시 대조한다(「이대로 두기」는 건드리지 않는다).",
                "command": f"고쳐 저장 → go --run {rid} (다시 찍힌 뒤 {res.name}을 새로 쓴다: {res})"}
    if st == "check":
        again = " (고친 뒤 다시 보는 차례다 — 전에 본 항목을 같은 이름(what)으로 다시 판정한다.)" if items(run, rnd) is not None and picks(run, rnd) else ""
        return {**base, "why": (theme_ref.SELF_CHECK_WHY if rnd == "07" else _why11(run)) + again, "command": f"{res} 저장 → go --run {rid}"}
    return None


BOX_SPEC = ("다른 것이든 같은 것이든 항목마다 **조각의 자리**를 적는다(사람 화면이 나란히 보인다): "
            '"ref": {"page": 12, "box": [왼쪽, 위, 너비, 높이]}, "out": {"n": 4, "box": [...]} — box는 그 그림에 대한 비율(0~1), 조금 넉넉히. '
            '레퍼런스 파일이 여럿이면 ref에 "file"(파일 이름)도 적는다. 레퍼런스에 없는 모양이면 ref에는 레퍼런스가 그 일을 하는 자리를 적는다. ')


def _why11(run: Path) -> str:
    ns = ", ".join(str(e["n"]) for e in drawn_entries(run))
    return (f"「에이전트 차례」 레퍼런스 대조(맞춤 슬라이드) — 사람이 11을 판정하기 전에, 찍힌 「맞춤 슬라이드」 {ns}장(imagedeck/slides/)을 레퍼런스 쪽과 "
            "**나란히 보고** 같은 모양인지 판정한다. 장마다가 아니라 **모양마다** 한 항목: 핵심 문장 줄(06에서 부제 줄을 뺐으면 반드시) · 칸 제목 · "
            "카드 · 소제목(알약 등) · 결론 칸 · 표·번호·화살표. 여러 장에 쓰였으면 대표 장을 out에, 나머지를 slides(\"3,6-7\")에 적는다. "
            "판정은 **만든 쪽이 아닌 눈**이 한다: 하위 에이전트나 새 세션을 열 수 있으면 레퍼런스 그림과 결과 그림만 주고(만든 이의 설명 없이) "
            "판정을 받아 judge를 other로, 열 수 없으면 스스로 보고 self로 적는다. 글·수치·배치는 보지 않는다(11에서 사람이 본다). "
            "사람이 일부러 바꾼 것(키 컬러·부제 줄 빼기·07에서 고른 핵심 문장 모양·07에서 「이대로 두기」를 고른 것)은 다름으로 세지 않는다. "
            "다름·레퍼런스에 없음은 drawn/NN.html을 한 번 고치고 「고침」으로 적는다(go가 다시 찍는다). 못 고친 것은 그대로 적으면 사람이 정한다. " + BOX_SPEC +
            '형식: {"judge": "other", "items": [{"what": "칸 제목", "slides": "3-7", "reference": "가운데 정렬 띠", "sample": "왼쪽 정렬 띠", '
            '"verdict": "비슷함", "fix": "글 자리만 다르다", "ref": {...}, "out": {...}}], "summary": "한 줄"} — '
            "verdict는 같음·고침·비슷함·다름·레퍼런스에 없음.")
