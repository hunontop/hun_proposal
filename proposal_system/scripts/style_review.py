"""문체 검토 — decision 관문(✋②)에서 체크 **전에** 화면 글을 다듬는 자리 (1.4, 2026-12-20).

왜 여기인가: 그림을 만들면 글자가 그림에 구워져 고칠 때마다 다시 생산해야 하고, 관문을 지난 뒤
storyline.json을 고치면 관문이 재무장돼 같은 확인을 두 번 하게 된다(마찰46과 같은 결).

하는 일 둘 — 층이 다르다(공유뇌 `ref/policy/한국어-문체정책`: **패턴 먼저, 구조 나중**):
  ① 표현 패턴 점검(코드, 토큰 0): 강의 덱에서 사용자가 실제로 걷어낸 꼴만 센다. 전부 **경고**다.
  ② 문장 교정안(LLM): `style_review/prompt.md` → `style_review/suggestions.json`. 제안만 만든다.

사람이 고른다(1.9.2, 마찰 61): 05 폴더 `문체_제안.md`는 번호 붙은 읽기용 표다(건별 체크 없음).
`go`가 세션에게 「채팅으로 한 번 물어라 — 전부 반영 / 이 번호만 / 반영 안 함」을 알리고, 세션이 답을
`style --run <run> --pick all|none|1,3,5`로 적으면 그 자리에서 storyline.json에 반영한다.
자동 채택은 없다. 이 검토는 관문을 막지 않는다 — 손대지 않고 decision을 확정해도 된다.
(1.4~1.9.1에 만든 표의 `[x]` 체크도 다음 `go`가 그대로 읽는다 — 하위호환.)
강사·발표자 노트(`note`)는 보지 않는다 — 그림에 구워지지 않고, 문장 손보기는 리허설 뒤다.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

DIRNAME = "style_review"
PROMPT_NAME = "prompt.md"
SUGGESTIONS_NAME = "suggestions.json"
LOG_NAME = "적용기록.md"
VIEW_NAME = "문체_제안.md"
PICK_NAME = "pick.json"   # 마찰 61: 사람이 채팅으로 한 답(전부·번호·반영 안 함) 기록

# fluent-korean 지침 전문을 담은 로컬 커맨드 파일. 저자가 요약을 금지해 본문을 통째로 싣는다.
# 저장소에 복사하지 않는다(정본 하나). 없으면 패턴 교정안만 요청하고 그 사실을 알린다.
GUIDE_PATH = Path.home() / ".claude" / "commands" / "fluent-ko.md"
_GUIDE_MARK = "# 지침 본문"

# 화면에 찍히는 글만 본다. 나머지 키(evidence·visual·form_intent·art_note·note …)는 작업 메모다.
_TOP_KEYS = ("title", "message")
_HANGUL = re.compile(r"[가-힣]")


# ---------------------------------------------------------------------------
# 글 모으기 — id = "<장 번호>.<경로>" (예: 23.fields.as_is · 23.bullets.0)
# ---------------------------------------------------------------------------

# 마찰 59⑶: 파일 경로는 화면 글이 아니다(한글 폴더 이름이 섞여 걸렸다). 그림 자리 키와 경로 모양 글은 뺀다.
_PATH_KEYS = {"images", "image", "asset_path", "background_image", "src", "path", "file"}
_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/|\./|\.\./|file:)|\.(?:png|jpe?g|gif|webp|svg|pdf)$", re.I)


def _walk(value: Any, path: tuple) -> "list[tuple[tuple, str]]":
    if path and any(str(k) in _PATH_KEYS for k in path if isinstance(k, str)):
        return []
    if isinstance(value, str):
        if _PATH_RE.search(value.strip()):
            return []
        return [(path, value)] if _HANGUL.search(value) else []
    if isinstance(value, list):
        return [x for i, v in enumerate(value) for x in _walk(v, path + (i,))]
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in _walk(v, path + (k,))]
    return []


def collect(doc: dict) -> list[dict]:
    """청중이 읽는 글 조각 목록. 장 번호가 없거나 겹치면 그 장은 뺀다(id로 되짚을 수 없다)."""
    slides = [s for s in (doc.get("slides") or []) if isinstance(s, dict)]
    counts = Counter(str(s.get("n")) for s in slides)
    out: list[dict] = []
    for s in slides:
        n = s.get("n")
        if n is None or counts[str(n)] > 1:
            continue
        found: list[tuple[tuple, str]] = []
        for key in _TOP_KEYS:
            found += _walk(s.get(key), (key,)) if isinstance(s.get(key), str) else []
        found += _walk(s.get("bullets"), ("bullets",)) + _walk(s.get("fields"), ("fields",))
        for path, text in found:
            out.append({"id": ".".join([str(n), *map(str, path)]), "n": n, "path": path, "text": text})
    return out


# ---------------------------------------------------------------------------
# ① 표현 패턴 점검 — 근거: 강의 쪽 `_덱-결정목록.md` §1의 4번, 만든과정 §3.2(20장 교정 실적)
# ---------------------------------------------------------------------------

_PATTERNS = (
    # (이름, 정규식, 이 수까지는 괜찮다, 처리)
    ("「X가 아니라 Y」", re.compile(r"(?:이|가|은|는|게|것)\s?아니라"), 1, "핵심 주장 한 장에만 남기고 걷어낸다"),
    # 「라벨 — 값」 꼴은 정상이라 세지 않는다. 문장으로 끝나는 글만 본다.
    ("대시 뒤 반전·보충", re.compile(r"\S\s*[—–]\s*\S.*(?:다|요|까)[.!?]?\s*$", re.S), 0, "문장으로 끝맺거나 둘로 나눈다"),
    ("격언 투 「~이 곧 ~」", re.compile(r"[가-힣](?:이|가|은|는)\s곧\s[가-힣]+"), 1, "하나만 남긴다"),
    ("주의 끄는 어휘", re.compile(r"진짜 이유"), 0, "무엇인지 그대로 쓴다"),
)
_POLITE = re.compile(r"니다[.!]?$")
_PLAIN = re.compile(r"(?<!니)다[.!]?$")


def lint(texts: list[dict]) -> list[dict]:
    """패턴별 {name, fix, hits:[id…]}. 경고일 뿐 차단하지 않는다. 같은 장의 같은 문장은 한 번만 센다."""
    uniq, seen = [], set()
    for t in texts:
        key = (str(t["n"]), t["text"].strip())
        if key not in seen:
            seen.add(key)
            uniq.append(t)
    out: list[dict] = []
    for name, rx, allow, fix in _PATTERNS:
        hits = [t["id"] for t in uniq if rx.search(t["text"])]
        if len(hits) > allow:
            out.append({"name": name, "fix": fix, "hits": hits})
    # 같은 틀 반복: 한 줄 주장(message)의 끝 두 어절이 세 장 이상 같다.
    tails: dict[str, list[str]] = {}
    for t in uniq:
        words = t["text"].strip().rstrip(".!?").split()
        if t["path"] == ("message",) and len(words) >= 3:
            tails.setdefault(" ".join(words[-2:]), []).append(t["id"])
    for tail, hits in tails.items():
        if len({t["text"] for t in uniq if t["id"] in hits}) >= 3:   # 똑같은 문장의 반복(실습 주소 장)은 뺀다
            out.append({"name": f"같은 틀 반복 「… {tail}」", "fix": "질문 꼴 등으로 깬다", "hits": hits})
    # 합니다체 · 평서체 혼용: 적은 쪽을 알린다.
    polite = [t["id"] for t in uniq if _POLITE.search(t["text"].strip())]
    plain = [t["id"] for t in uniq if _PLAIN.search(t["text"].strip())]
    if polite and plain:
        few, label = (plain, "평서체") if len(plain) <= len(polite) else (polite, "합니다체")
        out.append({"name": f"문장 끝 혼용({label} 쪽이 적다)", "fix": "한쪽으로 맞춘다", "hits": few})
    return out


# ---------------------------------------------------------------------------
# ② 교정안 요청 · 검증
# ---------------------------------------------------------------------------

def _guide_body() -> str | None:
    try:
        text = GUIDE_PATH.read_text(encoding="utf-8")
    except OSError:
        return None
    return text.split(_GUIDE_MARK, 1)[1].strip() if _GUIDE_MARK in text else None


def build_prompt(texts: list[dict], findings: list[dict], guide: str | None) -> str:
    parts = [
        "# 문체 교정안 — 화면 글 (제안만, 채택은 사람)", "",
        "아래 화면 글에서 **고칠 가치가 있는 것만** 골라 교정안을 쓰라. storyline.json은 고치지 마라.", "",
        "## 지킬 것",
        "- 뜻·사실·수치·고유명사를 바꾸지 않는다. 원문에 없는 사실을 보태지 않는다.",
        "- 순서는 **표현 패턴 먼저, 문장 구조 나중**이다.",
        "- 짧고 대구가 맞는 쪽보다 **그 글이 놓이는 자리에서 평소 쓰는 말**을 고른다"
        "(공문이면 공문의 말, 발표면 입말).",
        "- 제목·라벨은 명사로 끝나도 된다. 억지로 문장으로 늘리지 않는다.",
        "- 길이를 크게 늘리지 않는다(칸에 들어가는 글이다). 덱이 정의한 개념어·비유는 둔다.",
        "- 확신이 서지 않으면 제안하지 않는다. 고칠 것이 없으면 빈 배열을 낸다.", "",
        "## 출력 — `style_review/suggestions.json`",
        "```json",
        '{"suggestions": [{"id": "23.title", "before": "원문 그대로", "after": "교정안", "reason": "이유 한 줄"}]}',
        "```",
        "`before`는 아래 글과 글자까지 같아야 한다. 다르거나 `after`에서 숫자·`[예시]` 같은 딱지가 바뀌면 버려진다.", "",
        "## 패턴 점검 결과",
    ]
    parts += [f"- {f['name']}: {', '.join(f['hits'])} → {f['fix']}" for f in findings] or ["- 걸린 것 없음"]
    parts += ["", "## 화면 글 (id → 글)", "```json",
              json.dumps({t["id"]: t["text"] for t in texts}, ensure_ascii=False, indent=1), "```"]
    if guide:
        parts += ["", "## 문장 구조 지침 (fluent-korean 전문 — 요약 금지 조건의 외부 지침)", "", guide]
    return "\n".join(parts) + "\n"


def _numbers(text: str) -> list[str]:
    return sorted(re.findall(r"\d+(?:[.,]\d+)*", text))


def _tags(text: str) -> list[str]:
    """`[예시]`·`[검토요망]` 같은 정직성 딱지 — 문체를 다듬다 떨어지면 예시가 사실로 둔갑한다."""
    return sorted(re.findall(r"\[[^\]\n]+\]", text))


def check_suggestions(raw: Any, texts: list[dict]) -> tuple[list[dict], list[str]]:
    """(쓸 수 있는 제안, 버린 이유). 원문이 달라졌거나 수치를 건드린 제안은 사람에게 올리지 않는다."""
    by_id = {t["id"]: t for t in texts}
    items = raw.get("suggestions") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return [], ["suggestions.json에 suggestions 배열이 없다"]
    good: list[dict] = []
    dropped: list[str] = []
    seen: set[str] = set()
    for it in items:
        sid = str(it.get("id")) if isinstance(it, dict) else "?"
        cur = by_id.get(sid)
        after = it.get("after") if isinstance(it, dict) else None
        if cur is None:
            dropped.append(f"{sid}: 그런 글이 없다")
        elif sid in seen:
            dropped.append(f"{sid}: 같은 글에 제안이 둘이다(앞의 것만 쓴다)")
        elif it.get("before") != cur["text"]:
            dropped.append(f"{sid}: 원문이 지금 storyline과 다르다")
        elif not isinstance(after, str) or not after.strip() or after == cur["text"]:
            dropped.append(f"{sid}: 교정안이 비었거나 원문과 같다")
        elif _numbers(after) != _numbers(cur["text"]):
            dropped.append(f"{sid}: 숫자가 바뀌었다")
        elif _tags(after) != _tags(cur["text"]):
            dropped.append(f"{sid}: [예시] 같은 딱지가 바뀌었다")
        else:
            seen.add(sid)
            good.append({"id": sid, "before": cur["text"], "after": after,
                         "reason": str(it.get("reason") or "").strip()})
    return good, dropped


# ---------------------------------------------------------------------------
# 사람이 고르는 표 (05 폴더 문체_제안.md)
# ---------------------------------------------------------------------------

_NL = " ⏎ "
_SHOW = 20   # 제안표 한 갈래에 펼칠 수(전체 목록은 prompt.md)
_ITEM = re.compile(
    r"^- \[\s*(?P<mark>[xX]?)\s*\] `(?P<id>[^`]+)`[^\n]*\n"
    r"  - 원문: (?P<before>[^\n]*)\n"
    r"  - 제안: (?P<after>[^\n]*)", re.M)
_SIG = re.compile(r"<!-- style-sig: ([0-9a-f]+) -->")


def _line(text: str) -> str:
    return re.sub(r"\r?\n", _NL, text)


def _unline(text: str) -> str:
    return text.rstrip("\r").replace(_NL, "\n")


def parse_view(text: str) -> list[dict]:
    return [{"id": m["id"], "checked": bool(m["mark"]), "before": _unline(m["before"]),
             "after": _unline(m["after"])} for m in _ITEM.finditer(text)]


def render_view(texts: list[dict], findings: list[dict], items: list[dict] | None,
                dropped: list[str], sig: str, previous: list[dict]) -> str:
    """previous = 지금 파일에 사람이 남긴 체크·손질. 원문이 그대로인 항목이면 이어받는다."""
    by_id = {t["id"]: t["text"] for t in texts}
    kept = {(p["id"], p["before"]): p for p in previous}
    out = ["# 문체 제안 — 읽고 채팅으로 한 번 답한다", "",
           "> 여기서는 체크하지 않는다. 읽어 보고 Claude에게 채팅으로 **「전부 반영」 · 「1, 3번만」 · 「반영 안 함」** 중 "
           "하나로 답하면 바로 storyline.json에 들어간다. 제안 글을 바꾸고 싶으면 「3번은 ○○로」처럼 말하면 된다.",
           "> **이것을 먼저 끝내고 `검토_체크.md`를 체크한다** — 반영하면 storyline이 바뀌어 앞서 한 체크는 무효가 된다.",
           "> 고칠 것이 없으면 「반영 안 함」이라고 하거나 그냥 `검토_체크.md`로 가면 된다(이 검토는 관문을 막지 않는다).", "",
           "## 1. 교정안", ""]
    if items is None:
        out.append(f"아직 없다. `{DIRNAME}/{PROMPT_NAME}`의 답을 `{DIRNAME}/{SUGGESTIONS_NAME}`으로 저장하고 "
                   "`go`를 치면 여기에 나온다.")
    elif not items:
        out.append("남은 교정안이 없다.")
    for no, it in enumerate(items or [], start=1):
        out += [f"### {no}. `{it['id']}`", f"  - 원문: {_line(it['before'])}",
                f"  - 제안: {_line(it['after'])}", f"  - 이유: {_line(it['reason']) or '(안 적힘)'}"]
    if dropped:
        out += ["", "버린 제안:", *[f"- {d}" for d in dropped]]
    out += ["", "## 2. 표현 패턴 점검 (참고 — 경고일 뿐이다)", ""]
    if not findings:
        out.append("걸린 것이 없다.")
    for f in findings:
        out.append(f"### {f['name']} · {len(f['hits'])}곳 — {f['fix']}")
        out += [f"- `{i}` {_line(by_id.get(i, ''))}" for i in f["hits"][:_SHOW]]
        out += [f"- … 외 {len(f['hits']) - _SHOW}곳"] if len(f["hits"]) > _SHOW else []
        out.append("")
    return "\n".join([*out, "", f"<!-- style-sig: {sig} -->"]) + "\n"


# ---------------------------------------------------------------------------
# go가 부르는 두 동작
# ---------------------------------------------------------------------------

def _load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _write_if_changed(path: Path, text: str) -> None:
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def prepare(run: Path, storyline: Path, folder: Path) -> dict | None:
    """점검표·교정 요청문·제안표를 만든다. storyline은 건드리지 않는다. 화면 글이 없으면 None."""
    doc = _load(storyline)
    texts = collect(doc) if isinstance(doc, dict) else []
    if not texts:
        return None
    work = Path(run) / DIRNAME
    findings = lint(texts)
    spath = work / SUGGESTIONS_NAME
    items: list[dict] | None = None
    dropped: list[str] = []
    guide = _guide_body()
    if spath.is_file():
        items, dropped = check_suggestions(_load(spath), texts)
    else:
        _write_if_changed(work / PROMPT_NAME, build_prompt(texts, findings, guide))
    view = Path(folder) / VIEW_NAME
    sig = hashlib.sha256(json.dumps([[t["id"], t["text"]] for t in texts] + [items, dropped],
                                    ensure_ascii=False).encode("utf-8")).hexdigest()[:12]
    current = view.read_text(encoding="utf-8") if view.is_file() else ""
    m = _SIG.search(current)
    if not m or m.group(1) != sig:   # 재료가 그대로면 사람이 고치는 중인 파일을 다시 쓰지 않는다
        _write_if_changed(view, render_view(texts, findings, items, dropped, sig, parse_view(current)))
    return {"view": view, "prompt": work / PROMPT_NAME, "suggestions": spath, "findings": findings,
            "items": items, "dropped": dropped, "guide": guide is not None}


def apply_checked(run: Path, storyline: Path, folder: Path) -> dict:
    """옛 표(1.4~1.9.1)에 사람이 `[x]`한 제안만 반영한다(하위호환). 새 표에는 체크 칸이 없어 아무 일도 없다."""
    view = Path(folder) / VIEW_NAME
    picked = [i for i in parse_view(view.read_text(encoding="utf-8")) if i["checked"]] if view.is_file() else []
    return _apply(run, storyline, picked)


def items_now(run: Path, storyline: Path) -> "list[dict] | None":
    """지금 고를 수 있는 교정안(번호 = 목록 순서 1부터). 교정안 파일이 없으면 None."""
    spath = Path(run) / DIRNAME / SUGGESTIONS_NAME
    doc = _load(storyline)
    if not spath.is_file() or not isinstance(doc, dict):
        return None
    return check_suggestions(_load(spath), collect(doc))[0]


def _items_sig(items: list[dict]) -> str:
    return hashlib.sha256(json.dumps([[i["id"], i["before"], i["after"]] for i in items],
                                     ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def parse_pick(pick: str, count: int) -> "list[int]":
    """채팅 답 → 고른 번호(1부터). all/전부 → 전부, none/없음 → 빈 목록, 「1,3」「2-4」 → 그 번호."""
    raw = str(pick or "").strip().lower()
    if raw in ("all", "전부", "모두", "전부 반영"):
        return list(range(1, count + 1))
    if raw in ("none", "없음", "반영 안 함", "안 함", "0"):
        return []
    nums: list[int] = []
    for part in re.split(r"[,\s]+", raw):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part.rstrip("번"))
        if not m:
            raise ValueError(f"「{part}」 - all, none, 또는 번호(예: 1,3 · 2-4)로 적어라")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        for n in range(min(a, b), max(a, b) + 1):
            if not 1 <= n <= count:
                raise ValueError(f"{n}번 - 교정안은 1~{count}번까지다")
            if n not in nums:
                nums.append(n)
    return nums


def apply_pick(run: Path, storyline: Path, pick: str, edits: "dict[int, str] | None" = None) -> dict:
    """마찰 61: 채팅으로 받은 답을 한 번에 반영한다. edits = {번호: 사람이 고쳐 준 제안 글}."""
    items = items_now(run, storyline)
    if items is None:
        raise ValueError("교정안이 아직 없다 - style_review/suggestions.json을 먼저 만들어라")
    nums = parse_pick(pick, len(items))
    chosen = []
    for n in nums:
        it = dict(items[n - 1])
        if edits and n in edits:
            it["after"] = edits[n]
        chosen.append(it)
    report = _apply(run, storyline, chosen)
    work = Path(run) / DIRNAME
    work.mkdir(parents=True, exist_ok=True)
    # 답한 뒤 남은 목록(반영한 것은 빠진다)이 「이미 답한 목록」이다 — 고르지 않은 건 사람이 넘긴 것이라 다시 묻지 않는다.
    left = items_now(run, storyline) or []
    (work / PICK_NAME).write_text(json.dumps({
        "pick": str(pick), "numbers": nums, "items_sig": _items_sig(left),
        "applied": [i["id"] for i in report["applied"]], "at": dt.datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    report["numbers"] = nums
    report["total"] = len(items)
    return report


def awaiting_answer(run: Path, storyline: Path) -> "list[dict] | None":
    """채팅으로 물어야 하는 교정안 목록 — 교정안이 있고 그 목록에 대한 답이 아직 없을 때만. 아니면 None."""
    items = items_now(run, storyline)
    if not items:
        return None
    rec = _load(Path(run) / DIRNAME / PICK_NAME)   # 남은 목록이 답한 뒤와 같으면 이미 답했다
    if isinstance(rec, dict) and rec.get("items_sig") == _items_sig(items):
        return None
    return items


def _apply(run: Path, storyline: Path, picked: list[dict]) -> dict:
    """고른 제안을 storyline에 넣는다. 원문이 그 사이 달라진 것은 건너뛰고 알린다."""
    report: dict = {"applied": [], "skipped": []}
    doc = _load(storyline) if picked else None
    if not isinstance(doc, dict):
        return report
    new = copy.deepcopy(doc)
    where = {t["id"]: t for t in collect(new)}
    slides = {str(s.get("n")): s for s in new["slides"] if isinstance(s, dict)}
    for it in picked:
        cur = where.get(it["id"])
        if cur is None or cur["text"] != it["before"]:
            report["skipped"].append(f"{it['id']}: 원문이 지금 storyline과 다르다")
        elif not it["after"].strip() or it["after"] == it["before"]:
            report["skipped"].append(f"{it['id']}: 제안이 비었거나 원문과 같다")
        else:
            node: Any = slides[str(cur["n"])]
            for key in cur["path"][:-1]:
                node = node[key]
            node[cur["path"][-1]] = it["after"]
            report["applied"].append(it)
    if not report["applied"]:
        return report
    work = Path(run) / DIRNAME
    work.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now()
    # 이름이 *storyline.json으로 끝나면 입력 탐색(_discover_run_json)이 둘로 센다.
    (work / f"storyline_반영전_{stamp:%Y%m%d-%H%M%S-%f}.json").write_bytes(Path(storyline).read_bytes())
    tmp = Path(storyline).with_suffix(".json.tmp")
    tmp.write_text(json.dumps(new, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, storyline)
    with (work / LOG_NAME).open("a", encoding="utf-8") as fh:
        fh.write(f"## {stamp:%Y-%m-%d %H:%M}\n\n")
        for it in report["applied"]:
            fh.write(f"- `{it['id']}`\n  - 전: {_line(it['before'])}\n  - 후: {_line(it['after'])}\n")
        fh.write("\n")
    # 반영한 제안은 목록에서 뺀다 — 두면 다음 화면에 「원문이 다르다」며 버린 제안으로 나온다.
    raw = _load(work / SUGGESTIONS_NAME)
    if isinstance(raw, dict) and isinstance(raw.get("suggestions"), list):
        done = {it["id"] for it in report["applied"]}
        raw["suggestions"] = [s for s in raw["suggestions"] if not (isinstance(s, dict) and str(s.get("id")) in done)]
        (work / SUGGESTIONS_NAME).write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return report
