# -*- coding: utf-8 -*-
from __future__ import annotations

import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_APP = _HERE.parents[1] / "app"
_RENDER = _APP / "render"


def _python_label() -> str:
    venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    return f"{sys.executable}" + (" (가상환경)" if venv else "")


def check() -> list[dict]:
    out: list[dict] = []

    try:
        import imagedeck
        rz = imagedeck._rasterize()
        ok = bool(rz.available())
        reason = "" if ok else rz.unavailable_reason()
    except Exception as exc:
        ok, reason = False, f"확인 실패: {exc}"
    hint = ""
    if not ok:
        venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
        hint = ("지금 쓰는 파이썬: " + _python_label() + ". "
                + ("가상환경이라 시스템 파이썬에 깔린 Playwright가 보이지 않을 수 있다 — Playwright가 있는 "
                   "파이썬으로 실행하거나, 이 환경에 `python -m pip install playwright` 뒤 "
                   "`python -m playwright install chromium`."
                   if venv else "`python -m pip install playwright` 뒤 `python -m playwright install chromium`."))
    out.append({"name": "Playwright(화면 캡처)", "ok": bool(ok),
                "detail": "" if ok else (reason or "없음"), "hint": hint,
                "needed_for": "테마 미리보기·이미지 덱 조립·PPTX"})

    try:
        if str(_APP) not in sys.path:
            sys.path.insert(0, str(_APP))
        import codex_runner
        exe = codex_runner.resolve_codex_exe()
    except Exception:
        exe = None
    out.append({"name": "codex(그림 생산)", "ok": bool(exe), "detail": exe or "PATH와 데스크톱 앱 자리 모두에 없음",
                "hint": "" if exe else ("codex를 설치하거나(`npm i -g @openai/codex`), 그림은 "
                                        "`imagedeck --adopt`(손으로 만든 그림 넣기)로 대신한다."),
                "needed_for": "imagedeck --produce"})
    return out


def notice_lines(results: list[dict] | None = None) -> list[str]:
    results = check() if results is None else results
    lines = []
    for r in results:
        if r["ok"]:
            continue
        lines.append(f"[도구 점검] {r['name']} 없음 — {r['needed_for']} 단계가 실패한다. {r['detail']}")
        if r.get("hint"):
            lines.append(f"  → {r['hint']}")
    return lines
