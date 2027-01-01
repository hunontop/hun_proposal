# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

FILE = "image_look.json"
PROMPT = "image_look_prompt.md"
VERDICTS = ("ok", "fix", "ask")


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def image_id(png: Path) -> str:
    return hashlib.sha1(Path(png).read_bytes()).hexdigest()[:12]


def rows(run: Path) -> list[dict]:
    import imagedeck, km_draw
    run = Path(run)
    man = _json(run / imagedeck.MANIFEST_NAME) or {}
    doc = _json(run / FILE)
    got = doc.get("slides") if isinstance(doc, dict) else None
    got = got if isinstance(got, dict) else {}
    out = []
    for s in man.get("slides") or []:
        if not isinstance(s, dict) or s.get("render") in ("html", "html_form") or not s.get("out_name"):
            continue
        png = run / imagedeck.SLIDES_DIR / s["out_name"]
        if not png.is_file():
            continue
        ul = s.get("underlay") if isinstance(s.get("underlay"), dict) else {}
        key = str(s.get("n")) + (str(s.get("variant") or "") if s.get("content_split") else "")
        e, i = got.get(key), image_id(png)
        out.append({"n": key, "png": png, "id": i, "want": km_draw.sketch_texts(run / ul["src"]) if ul.get("src") else [],
                    "entry": e if isinstance(e, dict) and str(e.get("id")) == i and not _bad(e) else None})
    return out


def _bad(e: dict) -> str:
    if e.get("verdict") not in VERDICTS:
        return "verdict는 ok · fix · ask 중 하나"
    if len(str(e.get("seen") or "").strip()) < 8:
        return "seen(보이는 장면)이 비었다"
    if "text" not in e:
        return "text(그림에서 읽은 글)가 없다"
    if e["verdict"] != "ok" and len(str(e.get("why") or "").strip()) < 5:
        return "why(무엇이 문제인지)가 비었다"
    return ""


def pending(run: Path) -> list[dict]:
    return [r for r in rows(run) if r["entry"] is None]


def missing(row: dict) -> list[str]:
    import km_draw
    t = (row["entry"] or {}).get("text")
    return km_draw.missing(row["want"], "\n".join(map(str, t)) if isinstance(t, list) else str(t or "")) if row["entry"] else []


def trouble(run: Path) -> list[str]:
    out = []
    for r in rows(run):
        if (r["entry"] or {}).get("verdict") == "fix":
            out.append(f"{r['n']}장 그림을 고쳐야 합니다: {' '.join(str(r['entry']['why']).split())[:120]}")
        miss = missing(r)
        if miss:
            out.append(f"{r['n']}장 이미지에서 글 {len(miss)}개를 찾지 못했습니다: " + " / ".join(x[:24] for x in miss[:3]))
    return out


def asks(run: Path) -> list[str]:
    return [f"{r['n']}장 그림: {' '.join(str(r['entry']['why']).split())[:160]}" for r in rows(run) if (r["entry"] or {}).get("verdict") == "ask"]


def redraw_note(run: Path, n: Any) -> str:
    doc = _json(Path(run) / FILE)
    e = ((doc.get("slides") if isinstance(doc, dict) else None) or {}).get(str(n))
    if not isinstance(e, dict) or e.get("verdict") != "fix" or _bad(e):
        return ""
    return f"\n\n## 앞 그림에서 고칠 것\n{' '.join(str(e['why']).split())[:300]}\n글과 배치는 그대로 두고 이것만 바로잡는다.\n"


def write_prompt(run: Path) -> Path:
    run = Path(run)
    st = _json(run / "storyline.json") or {}
    by = {str(s.get("n")): s for s in st.get("slides") or [] if isinstance(s, dict)}
    todo = pending(run)
    lines = [
        "# 그린 이미지 살펴보기", "",
        "자동 모드라 사람이 이미지를 아직 보지 않았다. 아래 이미지를 **한 장씩 파일로 열어 직접 보고** 적는다. 지시문이나 원고에서 짐작해 적지 않는다.", "",
        "## 장마다 볼 것",
        "- **장소**: 사업 지역과 다른 곳의 랜드마크·지형·거리로 보이는 것이 있나(예: 부산 사업인데 서울 타워처럼 생긴 탑). 사업 지역은 공고와 원고에서 확인한다.",
        "- **상표·인물**: 실제 회사의 로고·제품, 알아볼 수 있는 실존 인물. 원고가 다루는 서비스의 로고(예: 운영할 SNS)는 ok지만 why에 적어 둔다.",
        "- **사실**: 그림 속 물건·사람 수·계절·순서·화살표가 원고와 어긋나나.",
        "- **글자**: 틀린 글자, 뭉개진 글자, 원고에 없는 간판·화면 글.",
        "- **어색함**: 손가락·신체, 잘린 요소, 겹친 글.", "",
        "## 판정",
        "- `ok`: 문제없음 · `fix`: 분명히 틀렸다(다시 그린다) · `ask`: 확신할 수 없다 — 사람이 마지막에 본다. 모르면 ok가 아니라 ask다.", "",
        "## 볼 이미지",
    ]
    for r in todo:
        s = by.get(r["n"].rstrip("AB")) or {}
        lines.append(f"- {r['n']}장 · id `{r['id']}` · `{r['png'].as_posix()}` — {s.get('title') or ''}")
    lines += ["", f"## 저장 — `{(run / FILE).as_posix()}`", "이미 적힌 다른 장은 그대로 두고 위 장만 더하거나 바꾼다.",
              "- `text`: 그림에서 **보이는 그대로** 옮긴 글(덩어리마다 한 줄). 엔진이 원고와 견주므로 고치거나 채우지 않는다.",
              "- `seen`: 보이는 장면 한두 문장. `why`: fix·ask면 어디가 무엇과 다른지.",
              "```json", json.dumps({"slides": {"12": {"id": "위에 적힌 id", "text": ["가게 주인의 말", "서로 소개하기"], "seen": "한옥 거리 세 장면. 셋째 칸 뒤쪽 산 위에 탑이 있다",
                                                        "verdict": "fix", "why": "셋째 칸의 탑이 서울 남산타워처럼 보인다. 사업지는 부산이다"}}}, ensure_ascii=False, indent=1), "```", ""]
    out = run / PROMPT
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def step(run: Path, rid: str, py: str) -> "dict | None":
    run = Path(run)
    todo = pending(run)
    if not todo:
        return None
    doc = _json(run / FILE)
    wrong = []
    for r in todo:
        e = ((doc.get("slides") if isinstance(doc, dict) else None) or {}).get(r["n"])
        if isinstance(e, dict):
            wrong.append(f"{r['n']}장: " + (_bad(e) or "그림이 바뀌었다(id가 다르다)"))
    return {"kind": "llm", "handoff": "direct", "for_stage": "image_look", "folder": "11", "substep": "image_look",
            "why": f"「에이전트 차례」 그린 이미지 {len(todo)}장({', '.join(r['n'] for r in todo)}장)을 한 장씩 열어 보고 의견을 적는다 — 장소·상표·사실·글자."
                   + (f" 다시 적을 것: {' / '.join(wrong[:4])}." if wrong else ""),
            "command": f"{run / PROMPT} 대로 {run / FILE} 저장 → {py} go --run {rid}"}
