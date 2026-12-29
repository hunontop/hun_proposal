# -*- coding: utf-8 -*-

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

CHECK_NAME = "검토_체크.md"

HUMAN_ONLY_HEADER = (
    "> ✋ 사람 전속 — 에이전트(어느 세션이든)는 이 체크를 절대 대신 채우지 않는다"
    "(대시보드 버튼과 동일 등급). 대신 채운 흔적이 발견되면 그 판단은 무효로 취급한다.\n\n"
)


GATE_FOLDER_KEY: dict[str, str] = {
    "our_files": "04",
    "refs_in": "06",
    "our_answers": "04",
    "skeleton_review": "04",
    "decision": "05",
    "wireframe_review": "06",
    "theme_confirm": "07",
    "imagedeck_prompt_ack": "08",
    "imagedeck_ack": "11",
    "design": "12",
}

_TOKEN_RE = re.compile(r"<!--\s*round-token:\s*([0-9a-fA-F]+)\s*-->")


_REVIEW_RE = re.compile(r"-\s*\[\s*([xX])?\s*\]\s*검토 완료")
_SKIP_RE = re.compile(r"-\s*\[\s*([xX])?\s*\]\s*건너뛰기")

_UNKNOWN_MARK_RE = re.compile(r"-\s*\[\s*([^\]\sxX][^\]]*)\]\s*(검토 완료|건너뛰기)")


_KC_GATE_ITEM: dict[str, str] = {
    "decision": ("지식 체크 확인 — ① 기획 입구(pull-knowledge/기획지식/메시지설계·pull-knowledge/기획지식/경험설계 "
                 "pull 인용, message_map.json/storyline.json 대조)"),
    "imagedeck_ack": ("지식 체크 확인 — ③ 산출 출구(imagedeck_review.md의 "
                       "'지식 대조' 섹션 수행)"),
}


def _folder(run: Path, gate: str):
    import journey_folders

    key = GATE_FOLDER_KEY.get(gate)
    if key is None:
        return None
    return journey_folders.folder_path(Path(run), key)


def round_token(run: Path, gate: str) -> str:
    import pipeline_state

    watch = pipeline_state.HUMAN_CHECKPOINT_WATCH.get(gate, ())
    parts = [f"gate={gate}"]
    for name in watch:
        p = Path(run) / name
        if p.is_file():
            try:
                parts.append(f"{name}@{p.stat().st_mtime_ns}")
                continue
            except OSError:
                pass
        parts.append(f"{name}@absent")
    raw = "|".join(parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _extract_token(text: str) -> str | None:
    m = _TOKEN_RE.search(text)
    return m.group(1) if m else None


def _extract_checks(text: str) -> tuple[bool, bool]:
    m1 = _REVIEW_RE.search(text)
    m2 = _SKIP_RE.search(text)
    return bool(m1 and m1.group(1)), bool(m2 and m2.group(1))


def _unknown_marks(text: str) -> list[str]:
    return [f"[{m.group(1)}] {m.group(2)}" for m in _UNKNOWN_MARK_RE.finditer(text)]


def _render(run: Path, gate: str, token: str) -> str:
    import gates
    import journey_folders
    import pipeline_state

    label = pipeline_state.CHECKPOINT_LABEL.get(gate, gate)
    key = GATE_FOLDER_KEY[gate]
    skippable = gate in gates.SKIPPABLE_GATE_IDS
    lines = [
        HUMAN_ONLY_HEADER,
        f"# 검토_체크 — {label}",
        "",
        f"관문: `{gate}` (폴더 `{journey_folders.FOLDERS[key]}`)",
        "",
        "## 무엇을 보고 판단하나",
        f"- 이 폴더의 `{journey_folders.MANUAL_NAME}`(안내)와 `{OUTPUT_VIEW_NAME}`"
        "(이 폴더의 산출물·계보 — 있다면)을 먼저 본다.",
        "- 대시보드(http://127.0.0.1:8754)에서 같은 관문을 봐도 된다(등가 채널 — 아무 쪽이나).",
        "",
        "## 체크",
        "> 대괄호 안에 `x`를 넣으면 된다 — `[x]`. 앞뒤 공백(`[x ]`·`[ x]`)이나 대문자(`[X]`)도 인정한다."
        " 다른 표시(`[v]`·`[o]` 등)는 인정하지 않고, 그런 게 있으면 다음 `go`가 알려 준다.",
        "",
        "- [ ] 검토 완료",
    ]
    if skippable:
        lines.append("- [ ] 건너뛰기(스킵 가능 관문만 표기)")
    else:
        lines.append("- (이 관문은 건너뛸 수 없음 — 검토 완료만 가능, 대시보드와 동일 제약)")
    kc_item = _KC_GATE_ITEM.get(gate)
    if kc_item and gates.load_config(run)["profile"] != "express":
        lines.append(f"- [ ] {kc_item}")
    lines += [
        "",
        f"<!-- round-token: {token} -->",
        "",
        "> 체크 후 다음 `go`가 이 표시를 수거해 checkpoint_ack에 기록한다(대시보드 버튼을 누른 것과 "
        "동일하게 취급). 위 체크박스만 고치고 라운드 토큰 줄은 건드리지 않는다 — 감시 산출물이 "
        "다시 바뀌면(재무장) 다음 go가 새 토큰의 미체크 양식으로 갈아 끼운다(이전 체크는 이미 "
        "기록되어 유실이 아니다).",
    ]
    return "\n".join(lines) + "\n"


OUTPUT_VIEW_NAME = "산출물.html"


def issue(run: Path, gate: str, create: bool = False) -> Path | None:
    folder = _folder(run, gate)
    if folder is not None and create and not Path(folder).is_dir():

        Path(folder).mkdir(parents=True, exist_ok=True)
    if folder is None or not Path(folder).is_dir():
        return None
    token = round_token(run, gate)
    path = Path(folder) / CHECK_NAME
    if path.is_file():
        try:
            existing = path.read_text(encoding="utf-8")
        except OSError:
            existing = ""
        if _extract_token(existing) == token:
            return None
    text = _render(run, gate, token)
    path.write_text(text, encoding="utf-8")
    return path


def read(run: Path, gate: str) -> dict[str, Any] | None:
    folder = _folder(run, gate)
    if folder is None:
        return None
    path = Path(folder) / CHECK_NAME
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    review_done, skip_done = _extract_checks(text)
    return {
        "path": path,
        "token": _extract_token(text),
        "token_current": round_token(run, gate),
        "review_done": review_done,
        "skip_done": skip_done,
        "unknown_marks": _unknown_marks(text),
    }


def collect_ack(run: Path, gate: str) -> Path | None:
    import datetime as dt
    import json as _json

    import gates
    import pipeline_state

    existing = pipeline_state.read_any_ack(run, gate)
    if (existing and existing.get("via") in pipeline_state.HUMAN_ACK_VIA
            and existing.get("decision") in ("confirm", "skip")):
        at = existing.get("at")
        stale_by = (pipeline_state.is_stale(Path(run), gate, at)
                    if isinstance(at, str) and at.strip() else None)
        if stale_by is None:
            return None


    view = read(run, gate)
    if view is None or view["token"] != view["token_current"]:
        return None

    decision: str | None = None
    if view["skip_done"] and gate in gates.SKIPPABLE_GATE_IDS:
        decision = "skip"
    elif view["review_done"]:
        decision = "confirm"
    if decision is None:
        return None

    payload = {
        "gate": gate,
        "decision": decision,
        "via": "journey_check",
        "at": dt.datetime.now().isoformat(timespec="microseconds"),
    }
    path = pipeline_state.ack_path(Path(run), gate)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path
