# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import html as _html
import json
import re
import unicodedata
from pathlib import Path

FILE = "imagedeck/key_message_images.json"
READ_PROMPT = ("이 그림 속 글자를 **보이는 그대로** 옮겨 적어라. 위에서 아래로, 덩어리마다 한 줄. 오탈자·빠진 글자·이상한 글자도 "
               "고치지 말고 보이는 대로 적는다. 뜻을 짐작해 채우지 않는다. 다른 말은 쓰지 말고 옮긴 글만 출력하라. 파일을 만들거나 고치지 마라.")
STATES = {"ok": "그림을 읽어 보니 문장이 맞음(획 하나 차이 오타는 놓칠 수 있다 — 읽는 쪽이 고쳐 읽는다, 실측 「흡수」→「홉수」)", "unread": "그림 안에 그렸지만 글자를 확인하지 못함",
          "overlay": "그림에 두 번 그려도 문장이 틀려 엔진이 글자로 얹음"}


def _sha(img: Path) -> str:
    return hashlib.sha1(Path(img).read_bytes()).hexdigest()


def _load(run: Path) -> dict:
    try:
        d = json.loads((Path(run) / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def record(run: Path, img: Path, n, state: str, why: str = "", missing: "list[str] | None" = None) -> None:
    doc = _load(run)
    doc[_sha(img)] = {"n": str(n), "state": state, **({"why": why} if why else {}), **({"missing": missing} if missing else {}),
                      "at": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    p = Path(run) / FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def info(run: "Path | None", img: "Path | None") -> "dict | None":
    if run is None or img is None or not Path(img).is_file():
        return None
    doc = _load(run)
    v = doc.get(_sha(img)) if doc else None
    return v if isinstance(v, dict) else None


def in_image(run: "Path | None", img: "Path | None") -> bool:
    return (info(run, img) or {}).get("state") in ("ok", "unread")


def draw_line(msg: str, where: str, shape: str, sketch: bool = False) -> str:
    if sketch:
        return (f"이 장의 **핵심 문장**을 그림 안에 글자 그대로 **한 번** 그린다: 「{msg}」 — 자리는 {where}. 「배치 가안」에 이 문장만 색까지 칠해 두었으면 "
                "그것이 완성 모양이다: 바탕색·왼쪽 세로선·글자색·정렬·높이를 그대로 옮기고, 그림자·무늬·그러데이션·테두리·아이콘을 더하지 않는다. "
                "모든 장이 같은 줄을 쓴다" + (f"(칠해 두지 않았으면 모양은 {shape}, 약 30px 굵은 글)" if shape else "") + ". 빼먹거나 한 글자라도 바꾸면 불합격이다.")
    return (f"이 장의 **핵심 문장**을 그림 안에 글자 그대로 **한 번** 그린다: 「{msg}」 — 자리는 {where}"
            f"{', 모양은 ' + shape if shape else ''}. 본문보다 크고 굵게(약 30px, 길면 두 줄), 다른 칸과 같은 디자인으로 그린다. "
            "빼먹거나 한 글자라도 바꾸면 불합격이다.")


TITLE_ONLY = ("- the slide title is added above the image by HTML — do not write it inside the image. The key sentence given above MUST be "
              "drawn inside the image exactly once (제목은 그리지 않는다 · 핵심 문장은 그림 안에 정확히 한 번)")


PAINTED = ("색을 칠해 둔 한 줄이 있으면 그것만은 완성 모양이다(핵심 문장) - 바탕색·세로선·글자색·정렬·높이를 그대로 옮긴다. ")


def to_overlay(prompt: str, km: dict) -> str:
    return prompt.replace(PAINTED, "색을 칠해 둔 한 줄은 엔진이 얹으므로 그리지 않는다. ").replace(km["line"], km["overlay_line"]).replace(TITLE_ONLY, km["overlay_rule"])


def _norm(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣%]", "", unicodedata.normalize("NFKC", str(s or ""))).lower()


def judge(msg: str, read: str) -> "tuple[str, str]":
    m, r = _norm(msg), _norm(read)
    if not r or not m:
        return "unread", "그림의 글자를 읽지 못했다"
    c = r.count(m)
    if c == 1:
        return "ok", ""
    if c > 1:
        return "wrong", f"핵심 문장이 {c}번 그려졌다"
    best, at = 0.0, 0
    step = max(1, len(m) // 12)
    for i in range(0, max(1, len(r) - len(m) + step), step):
        q = difflib.SequenceMatcher(None, m, r[i:i + len(m)], autojunk=False).ratio()
        if q > best:
            best, at = q, i
    if best < 0.6:
        return "wrong", "핵심 문장이 빠졌다"
    seg = r[max(0, at - step):at + len(m) + step]
    lost = [m[a:b] or "" for op, a, b, _c, _d in difflib.SequenceMatcher(None, m, seg, autojunk=False).get_opcodes()
            if op in ("replace", "delete") and b > a]
    return "wrong", "핵심 문장의 글자가 다르다" + (f"(「{' · '.join(lost[:4])}」 부분)" if lost else "")


def read(reader, img: Path) -> str:
    try:
        return (reader(Path(img)) or "") if reader else ""
    except Exception:
        return ""


def check(reader, img: Path, msg: str) -> "tuple[str, str, str]":
    if reader is None:
        return "unread", "이 방식은 그림의 글자를 자동으로 확인하지 못한다", ""
    got = ("unread", "그림의 글자를 읽지 못했다", "")
    for _ in range(2):
        txt = read(reader, img)
        one = (*judge(msg, txt), txt)
        if one[0] == "ok":
            return one
        if one[0] == "wrong":
            got = one
    return got


def sketch_texts(src: Path) -> list[str]:
    try:
        t = Path(src).read_text(encoding="utf-8")
    except OSError:
        return []
    t = re.sub(r"(?is)<(style|script|svg)\b.*?</\1>|<!--.*?-->", " ", t)
    t = re.sub(r"(?i)<br\s*/?>|</?(b|strong|em|i|span|small|mark|u)\b[^>]*>", " ", t)
    out = [" ".join(_html.unescape(x).split()) for x in re.split(r"<[^>]+>", t)]
    return [x for x in dict.fromkeys(out) if len(_norm(x)) >= 3 and not x.startswith("삽화")]


def text_list(texts: list[str]) -> str:
    if not texts:
        return ""
    return ("\n\n## 이 장에 들어갈 글 전부 — 하나도 빼지 않는다\n「배치 가안」에 있는 글이다. 위 원문에 없는 글도 모두 필수다. 칸을 합치거나 줄이지 말고, "
            "글이 많으면 삽화를 작게 한다. 덩어리마다 한 번씩만 그린다. **이 목록과 핵심 문장 말고 다른 글자는 쓰지 않는다** — 삽화 속 간판·화면·책·달력에도 지어낸 말을 넣지 말고 비워 둔다.\n" + "\n".join(f"- {x}" for x in texts) + "\n")


def missing(texts: list[str], got: str) -> list[str]:
    r = _norm(got)
    if not r:
        return []
    out = []
    for x in texts:
        m = _norm(x)
        if m in r:
            continue
        hit = sum(b.size for b in difflib.SequenceMatcher(None, m, r, autojunk=False).get_matching_blocks() if b.size >= min(3, len(m)))
        if hit / len(m) < 0.6:
            out.append(x)
    return out
