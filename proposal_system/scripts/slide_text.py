#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import diagram
import volume

DIR = "slide_text"
DRAFT, PROMPT, CHECKED = f"{DIR}/draft.json", f"{DIR}/prompt.md", f"{DIR}/checked.json"
MAP = "slide_text.json"
LONG = 800
MAX_SPLIT = 3
MAX_LONG = 6
_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _sha(p: Path) -> str:
    try:
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:16]
    except OSError:
        return ""


def _slides(p: Path) -> list[dict]:
    d = _json(p)
    return [s for s in (d.get("slides") if isinstance(d, dict) else None) or [] if isinstance(s, dict)]


def _n(s: dict) -> str:
    return str(s.get("n") or s.get("slide_id") or "")


def _mode(run: Path) -> "str | None":
    return volume.load_mode(run) or volume.recommend_mode(Path(run))[0]


def targets(run: Path, slides: "list[dict] | None" = None) -> list[dict]:
    mode, chosen = _mode(run), volume.load_mode(run)
    if mode not in ("present", "handout"):
        return []
    out = []
    for s in slides if slides is not None else _slides(Path(run) / "storyline.json"):
        if volume.is_statement(s):
            continue
        j = volume.judge(s, mode)
        if j["over"] and (chosen or j["chars"] > LONG):
            out.append({"n": _n(s), "title": str(s.get("title") or ""), "why": " · ".join(j["reasons"]), "split": j["rec"] == "split",
                        "long": j["chars"] > LONG})
    return out


def checked(run: Path) -> bool:
    c = _json(Path(run) / CHECKED)
    return isinstance(c, dict) and bool(c.get("at"))


def next_step(run: Path, handoff: str, py: str) -> "dict | None":
    run = Path(run)
    if checked(run):
        return None
    if not (run / DRAFT).is_file():
        t = targets(run)
        return {"kind": "command", "stage": "slide_text_bundle", "command": f"{py} go --run {run.name}",
                "why": f"원고 {len(t)}장이 문단이거나 넘친다 — 슬라이드 구조로 바꿀 지시문을 만든다."} if t else None
    m = run / MAP
    if not m.is_file() or m.stat().st_mtime < (run / PROMPT).stat().st_mtime:
        return {"kind": "llm", "for_stage": "slide_text", "handoff": handoff,
                "why": "「에이전트 차례」 원고를 슬라이드 구조로 바꾼다 — 문단은 단계·항목으로, 넘치는 장은 나눈다. 사람은 05에서 원고와 나란히 본다.",
                "command": f"{run / PROMPT} 대로 storyline.json과 {MAP} 저장 → `{py} go --run {run.name}`"}
    return {"kind": "command", "stage": "slide_text_check", "command": f"{py} go --run {run.name}",
            "why": "바꾼 슬라이드를 원고와 견준다(사라지거나 새로 생긴 숫자 · 남은 문단)."}


def bundle(run: Path) -> Path:
    run = Path(run)
    (run / DIR).mkdir(parents=True, exist_ok=True)
    (run / DRAFT).write_bytes((run / "storyline.json").read_bytes())
    (run / PROMPT).write_text(prompt(run), encoding="utf-8")
    return run / PROMPT


def prompt(run: Path) -> str:
    mode = _mode(run) or "handout"
    total = volume.budget(mode)
    rows = targets(run, _slides(Path(run) / DRAFT))
    return "\n".join([
        "# 원고를 슬라이드 구조로 바꾸기", "",
        f"`{DRAFT}`은 읽는 글로 쓴 원고다. 이것을 **보는 슬라이드**로 바꿔 `storyline.json`에 저장한다. 사람은 이 결과를 05에서 확인한다.", "",
        "## 꼭 바꿀 장", *[f"- {r['n']}장({r['title'][:30]}): {r['why']}" + (" → **골라 싣기**(긴 원고)" if r["long"] else "") for r in rows], "",
        "적히지 않은 장은 그대로 둔다(번호만 밀릴 수 있다).", "",
        "## 바꾸는 순서",
        "원고가 아무리 길어도 **슬라이드에 나오는 글만 알맞게 줄이면 된다**. 원고 길이에 맞춰 장을 늘리지 않는다.",
        "1. **그 장이 답하는 질문을 적는다** — 읽는 사람이 실제로 물을 말로(예: 「어디서 하나요?」 「언제 여나요?」 「안 되면 어떻게 하나요?」). 그 답을 받치는 사실만 고른다.",
        "   - 남긴다: 주장, 평가 항목에 답하는 내용, 핵심 숫자와 조건, 약속(무엇을 언제까지).",
        "   - 뺀다: 배경 설명, 되풀이, 당연한 말, 주장과 이어지지 않는 세부.",
        "2. 문단을 관계대로 나눠 쓴다:", diagram.rule(mode),
        f"3. 결과 한 장은 공백 빼고 {'120~200' if mode == 'present' else '200~300'}자가 알맞고 많아도 약 {total}자다. **먼저 줄인다.** 줄여도 넘치거나 질문이 여럿일 때만 "
        f"나눌지 따진다(원고 한 장을 많아도 {MAX_SPLIT}장, 긴 원고는 {MAX_LONG}장으로). 장 수에 맞추려고 상관없는 질문을 묶지 않는다.",
        "   - 질문이 하나다 → 길어도 **나누지 않고 줄인다**.",
        "   - 질문이 여럿인데 **함께 봐야 판단된다**(비교, 원인과 결과, 조건과 대안) → 한 장에 둔다.",
        "   - 질문이 여럿이고 따로 봐도 된다 → " + ("**슬라이드를 나눈다**." if mode == "present" else
                                          "도식으로 한눈에 들어오면 한 장에 두고, 넘칠 때만 **슬라이드를 나눈다**(읽는 문서라 오가며 볼 수 있다)."),
        "   - 나눈 장의 제목은 **그 질문의 답**이다. 「(1/2)」만 붙인 같은 제목을 되풀이하지 않는다.",
        "   - `section`(같은 덩어리라는 표시)·`supports_axis`·`flag`·`example`은 이어받고, `n`은 1부터 다시 매긴다. 목차가 있으면 맞춘다.",
        "   - 공고나 브리프에 **쪽수 제한**이 있으면 넘기지 않는다. 그때는 나누는 대신 덜 중요한 설명을 메모로 옮기고 `why`에 적는다.",
        "4. 순서·일정처럼 도식이 될 장은 `form_intent`에 어떤 모양인지 한 줄로 적는다(예: 「4단계 가로 흐름」).", "",
        "## 지킬 것",
        "- 사실을 더하거나 빼지 않는다. **숫자·날짜·이름은 모두 화면이나 메모(`notes`)에 남긴다** — 엔진이 원고와 견준다.",
        f"- 원고 한 장이 {LONG}자를 넘으면 다 남기지 않아도 된다. 대신 대응표의 그 장에 `\"left_out\": \"무엇을 왜 뺐는지 두세 문장\"`을 적는다(사람이 05에서 본다). 메모에 원문을 통째로 붙이지 않는다.",
        "- 원고에 없던 숫자를 쓰지 않는다. 「시험용」 「예시」처럼 우리끼리 쓰는 말은 화면에서 빼고 메모로 옮긴다.",
        "- 다른 키와 meta는 원고 그대로 둔다.", "",
        f"## 대응표 — `{MAP}`", "원고의 **모든 장**이 어느 장이 됐는지 적는다. storyline.json을 먼저, 이 파일을 나중에 저장한다.",
        "```json", '{"slides": {"3": {"to": ["3"], "why": "그대로"},',
        ' "4": {"to": ["4", "5"], "asks": {"4": ["어디서 하나요?"], "5": ["언제 여나요?", "장비가 늦으면 어떻게 하나요?"]},',
        '       "together": "늦어질 때의 대안은 일정과 함께 봐야 판단된다", "why": "장소와 일정은 따로 봐도 된다"}}}', "```",
        "- `asks`: 바꾼 장마다 그 장이 답하는 질문. 한 장에 질문이 둘 이상이면 `together`에 왜 함께 봐야 하는지, 나눴으면 `why`에 왜 따로 봐도 되는지 적는다.",
        *([] if mode == "present" else ["- 합쳐도 한 장에 들어가는데 나눴다면 `apart`에 까닭을 적는다."]),
        "- 문단이나 분량을 일부러 남긴 장은 그 장에 `\"keep\": \"이유\"`를 더 적는다(사람에게 그대로 보인다).", ""])


def _all_text(slides: list[dict]) -> str:
    out: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, (str, int, float)) and not isinstance(v, bool):
            out.append(str(v))
        elif isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    for s in slides:
        walk([s.get(k) for k in ("title", "message", "bullets", "fields", "notes", "note", "flag", "form_intent")])
    return re.sub(r"\(\s*\d+\s*/\s*\d+\s*\)", " ", "\n".join(out))


def _numbers(text: str) -> set[str]:
    return {x.replace(",", "") for x in _NUM.findall(text)}


def _words(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)*\s?[가-힣A-Za-z%㎡]?", text))


def _same(a: dict, b: dict) -> bool:
    return all(a.get(k) == b.get(k) for k in ("title", "message", "bullets", "fields"))


def asks_of(e: dict, n: str) -> list[str]:
    a = e.get("asks") if isinstance(e.get("asks"), dict) else {}
    v = a.get(n)
    return [str(x).strip() for x in (v if isinstance(v, list) else [v]) if str(x or "").strip()]


def _asks_problems(n: str, src: dict, e: dict, dst: list[dict], mode: "str | None") -> list[str]:
    if len(dst) == 1 and _same(src, dst[0]):
        return []
    errs, seen = [], {}
    said = lambda k: len(str(e.get(k) or "").strip()) >= 8
    for d in dst:
        qs = asks_of(e, _n(d))
        if not qs:
            errs.append(f"원고 {n}장: {_n(d)}장이 답하는 질문(asks)이 없다")
        if len(qs) > 1 and not said("together"):
            errs.append(f"원고 {n}장: {_n(d)}장에 질문이 {len(qs)}개다 — 함께 봐야 하는 까닭을 together에 적거나 나눠라")
        for q in qs:
            k = re.sub(r"[^0-9A-Za-z가-힣]", "", q)
            if k in seen and seen[k] != _n(d):
                errs.append(f"원고 {n}장: 같은 질문(「{q}」)을 {seen[k]}장과 {_n(d)}장으로 나눴다 — 나누지 말고 줄여라")
            seen.setdefault(k, _n(d))
    if len(dst) > 1:
        if not said("why"):
            errs.append(f"원고 {n}장: 나눴는데 why(왜 따로 봐도 되는지)가 없다")
        if len({str(d.get("title") or "").strip() for d in dst}) < len(dst):
            errs.append(f"원고 {n}장: 나눈 장의 제목이 같다 — 제목은 그 장 질문의 답이어야 한다")
        if len({str(d.get("section") or "") for d in dst}) > 1:
            errs.append(f"원고 {n}장: 나눈 장의 section이 다르다 — 같은 덩어리임을 보이게 이어받아라")
        whole = sum(volume.measure(d)["chars"] for d in dst)
        if mode == "handout" and whole <= volume.budget(mode) and not said("apart"):
            errs.append(f"원고 {n}장: 합쳐도 {whole}자라 한 장에 들어간다 — 배포용은 넘칠 때만 나눈다. 따로 둘 까닭이 있으면 apart에 적어라")
    return errs


def problems(run: Path) -> list[str]:
    run = Path(run)
    old, new = _slides(run / DRAFT), _slides(run / "storyline.json")
    m = _json(run / MAP)
    m = m.get("slides") if isinstance(m, dict) else None
    if not isinstance(m, dict):
        return [f"{MAP}의 slides가 없다"]
    by, errs, used = {_n(s): s for s in new}, [], set()
    if [_n(s) for s in new] != [str(i) for i in range(1, len(new) + 1)]:
        errs.append("storyline.json의 n이 1부터 이어지지 않는다")
    mode, whole = _mode(run), re.sub(r"\s+", "", _all_text(new))
    for s in old:
        n, e = _n(s), m.get(_n(s))
        to = [str(x) for x in (e or {}).get("to") or []] if isinstance(e, dict) else []
        if not to or any(t not in by for t in to):
            errs.append(f"원고 {n}장: 어느 장이 됐는지(to) 없거나 없는 장을 가리킨다")
            continue
        used |= set(to)
        long = volume.measure(s)["chars"] > LONG
        cap = MAX_LONG if long else MAX_SPLIT
        if len(set(to)) > cap:
            errs.append(f"원고 {n}장: {len(set(to))}장으로 나눴다 — 많아도 {cap}장이다. 먼저 줄여라")
        dst = [by[t] for t in to]
        errs += _asks_problems(n, s, e, dst, mode)
        a, b = _all_text([s]), _all_text(dst)
        intents = _all_text([{"form_intent": x.get("form_intent")} for x in dst])
        lost, born = _numbers(a) - _numbers(b), _numbers(b) - _numbers(a) - _numbers(intents)
        if lost:
            lost = {w for w in _words(a) if _NUM.match(w)[0].replace(",", "") in lost and re.sub(r"\s+", "", w) not in whole}
        if lost and long:
            if len(str(e.get("left_out") or "").strip()) < 10:
                errs.append(f"원고 {n}장: 긴 원고에서 뺀 내용이 있는데 left_out(무엇을 왜 뺐는지)이 없다")
        elif lost:
            errs.append(f"원고 {n}장: 숫자가 사라졌다({', '.join(sorted(lost)[:6])}) — 화면이나 notes에 남겨라")
        if born:
            errs.append(f"원고 {n}장: 원고에 없던 숫자가 생겼다({', '.join(sorted(born)[:6])})")
        gone = [str(f) for f in s.get("flag") or [] if str(f) not in [str(x) for d in dst for x in d.get("flag") or []]]
        if gone:
            errs.append(f"원고 {n}장: 확인할 것(flag)이 빠졌다({gone[0][:30]})")
        if not str(e.get("keep") or "").strip():
            for d in dst:
                if volume.size(volume.memo(d)) > LONG:
                    errs.append(f"{_n(d)}장: 메모가 {volume.size(volume.memo(d))}자다 — 원문을 붙이지 말고 말할 것만 남겨라")
                j = volume.judge(d, mode)
                if j["over"] and not volume.is_statement(d):
                    errs.append(f"{_n(d)}장: 아직 넘친다({' · '.join(j['reasons'])}) — 더 나누거나, 남길 까닭이 있으면 원고 {n}장에 keep을 적어라")
    extra = [k for k in by if k not in used and not volume.is_statement(by[k])]
    if extra:
        errs.append(f"{', '.join(extra)}장이 원고 어느 장에서 왔는지 {MAP}에 없다")
    return errs


def check(run: Path, restored: bool = False) -> None:
    (Path(run) / DIR).mkdir(parents=True, exist_ok=True)
    (Path(run) / CHECKED).write_text(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"), "restored": restored,
                                                 "sha": _sha(Path(run) / "storyline.json")}, indent=1), encoding="utf-8")


def restore(run: Path) -> None:
    run = Path(run)
    if not (run / DRAFT).is_file() or not checked(run):
        raise ValueError("되돌릴 원고가 없습니다")
    if (_json(run / CHECKED) or {}).get("restored"):
        raise ValueError("이미 원고 그대로입니다")
    (run / DIR / "slides.json").write_bytes((run / "storyline.json").read_bytes())
    (run / "storyline.json").write_bytes((run / DRAFT).read_bytes())
    check(run, restored=True)


def view(run: Path) -> "dict | None":
    run = Path(run)
    c = _json(run / CHECKED)
    if not isinstance(c, dict):
        return None
    if c.get("restored"):
        return {"restored": True, "rows": []}
    m, by = (_json(run / MAP) or {}).get("slides") or {}, {_n(s): s for s in _slides(run / "storyline.json")}
    old = _slides(run / DRAFT)
    rows = []
    for s in old:
        e = m.get(_n(s)) or {}
        to = [by[str(t)] for t in e.get("to") or [] if str(t) in by]
        same = len(to) == 1 and _same(s, to[0])
        if same or not to:
            continue
        rows.append({"n": _n(s), "title": str(s.get("title") or ""), "chars": volume.measure(s)["chars"], "text": "\n".join(diagram.texts(s)),
                     "why": str(e.get("why") or ""), "keep": str(e.get("keep") or ""), "left_out": str(e.get("left_out") or ""), "together": str(e.get("together") or ""), "apart": str(e.get("apart") or ""),
                     "to": [{"n": _n(d), "title": str(d.get("title") or ""), "chars": volume.measure(d)["chars"], "text": "\n".join(diagram.texts(d)),
                             "memo": volume.memo(d), "asks": asks_of(e, _n(d))} for d in to]})
    return {"restored": False, "rows": rows, "before": len(old), "after": len(by), "stale": c.get("sha") != _sha(run / "storyline.json")}
