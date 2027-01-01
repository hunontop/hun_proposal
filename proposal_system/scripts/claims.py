# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

KEY = "claims"
MARK = "[근거 적기 — claims]"
NO_BASIS = "확인 필요: 근거 없음"
MIN_QUOTE = 6

RULE = f"""
{MARK}
- 숫자가 없어도 **현황·문제·원인·효과를 사실처럼 단정한 문장**(예: 「방문객이 이 거리를 모른다」 「영상 한 편으로는 재방문이 없다」)은 그 슬라이드의 `claims`에 적는다.
  `"claims": [{{"text": "슬라이드에 쓴 문장", "quote": "입력 자료에 있는 구절 그대로", "from": "어느 자료"}}]`
- `quote`는 공고·브리프·우리 쪽 자료·문답에서 **글자 그대로** 옮긴 구절이다. 엔진이 원문에서 찾는다. 뜻만 비슷한 구절이나 지어낸 구절은 통과하지 않는다.
- 근거를 찾지 못했으면 먼저 문장을 바꾼다: 우리 제안이나 계획으로 말하거나(「~하게 만듭니다」), 뺀다. 꼭 필요한 문장이면 `quote`를 빈 글로 두고 그 슬라이드의 flag에 「{NO_BASIS} — 그 문장」을 적는다(05에서 사람이 본다).
- 우리가 하겠다는 일, 일정, 제목은 적지 않는다. 단정이 하나도 없는 슬라이드는 `claims`를 생략한다. 덱 전체에 하나도 없으면 meta에 `"claims_none": "까닭"`을 적는다.
"""


def _norm(s: Any) -> str:
    return re.sub(r"[^0-9A-Za-z가-힣%]", "", unicodedata.normalize("NFKC", str(s or ""))).lower()


def _json(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def asked(run: Path) -> bool:
    p = Path(run) / "storyline_prompt" / "storyline_prompt.md"
    try:
        return MARK in p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def sources(run: Path) -> str:
    import our_info
    run = Path(run)
    parts = [our_info.brief_text(run), our_info.load_memo(run), our_info.notice_copy(run), *map(str, our_info.load_answers(run).values())]
    files = [*sorted((run / our_info.DIRNAME / our_info.EXTRACTED).glob("*.txt")), *sorted((run / "analysis").glob("*.md")),
             *(p for p in (run / "institution_research.json", run / "company_profile.json") if p.is_file())]
    parts += [p.read_text(encoding="utf-8", errors="replace") for p in files if not p.name.startswith("내용레퍼런스_")]
    try:
        import company
        sel = company.load_selection(run)
        prof = company.load((sel or {}).get("company_id") or "") if sel else None
        parts.append(json.dumps(prof, ensure_ascii=False) if prof else "")
    except Exception:
        pass
    return "\n".join(_norm(p) for p in parts if p)


def problems(run: Path) -> list[str]:
    run = Path(run)
    if not asked(run):
        return []
    doc = _json(run / "storyline.json")
    slides = [s for s in (doc.get("slides") if isinstance(doc, dict) else None) or [] if isinstance(s, dict)]
    if not slides:
        return []
    if not any(s.get(KEY) for s in slides):
        return [] if str((doc.get("meta") or {}).get("claims_none") or "").strip() else ["claims가 한 장에도 없다 — 단정한 문장과 근거 구절을 적는다"]
    src, out = sources(run), []
    for s in slides:
        flags = _norm(" ".join(map(str, s.get("flag") or [])))
        for c in s.get(KEY) if isinstance(s.get(KEY), list) else []:
            if not isinstance(c, dict) or not str(c.get("text") or "").strip():
                out.append(f"{s.get('n')}장: claims 항목에 text가 없다")
                continue
            t, q = str(c["text"]).strip(), _norm(c.get("quote"))
            if q and len(q) >= MIN_QUOTE and q in src:
                continue
            if not q and "근거없음" in flags:
                continue
            out.append(f"{s.get('n')}장 「{t[:40]}」: " + (
                f"적은 구절 「{str(c.get('quote'))[:40]}」을 입력 자료에서 찾지 못했다" if q and len(q) >= MIN_QUOTE else
                "근거 구절이 너무 짧다" if q else f"근거가 비었는데 flag에 「{NO_BASIS}」이 없다"))
    return out


def step(run: Path, handoff: str, py: str) -> "dict | None":
    bad = problems(run)
    if not bad:
        return None
    run = Path(run)
    return {"kind": "llm", "for_stage": "claims_fix", "substep": "claims_fix", "handoff": handoff,
            "why": "「에이전트 차례」 근거를 확인하지 못한 단정이 있다 — " + " · ".join(bad[:6]) + (f" 밖에 {len(bad) - 6}건" if len(bad) > 6 else "")
                   + f". 원문 구절을 그대로 적거나, 문장을 우리 제안으로 바꾸거나 빼거나, quote를 비우고 flag에 「{NO_BASIS} — 그 문장」을 남긴다. 근거를 지어내지 않는다.",
            "command": f"{run / 'storyline.json'} 고침 → `{py} go --run {run.name}`"}
