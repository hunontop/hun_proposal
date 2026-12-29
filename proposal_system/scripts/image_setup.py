
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
FILE = ROOT / "config" / "image_setup.json"
ROUTES = ("codex", "agy", "session", "manual")
CLI_ROUTES = ("codex", "agy")
TEST_DIR = ROOT / "workspace" / "image_setup_test"

LABELS = {
    "codex": "codex CLI — 엔진이 슬라이드마다 자동으로 그린다",
    "agy": "agy(Antigravity) CLI — 엔진이 슬라이드마다 자동으로 그린다",
    "session": "지금 쓰는 에이전트가 자기 이미지 도구로 그린다",
    "manual": "사람이 프롬프트를 웹 이미지 도구(ChatGPT·Gemini)에 붙여 그린다",
}
INSTALL = {
    "codex": {"cmd": "npm install -g @openai/codex", "login": "codex login",
              "doc": "docs/codex_연결.md", "needs": "Node.js(npm)"},
    "agy": {"cmd": "irm https://antigravity.google/cli/install.ps1 | iex", "login": "agy login",
            "doc": "https://antigravity.google/docs/cli/install", "needs": "PowerShell(Windows)"},
}


def _app() -> None:
    app = str(REPO_ROOT / "app")
    if app not in sys.path:
        sys.path.insert(0, app)


def detect() -> dict:
    _app()
    import codex_runner
    import agy_runner
    return {"codex": codex_runner.resolve_codex_exe(), "agy": agy_runner.resolve_agy_exe()}


def load() -> dict:
    try:
        d = json.loads(FILE.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) and d.get("route") in ROUTES else {}
    except (OSError, ValueError):
        return {}


def chosen() -> "str | None":
    return load().get("route")


def exe_for(route: str) -> "str | None":
    d = load()
    if d.get("route") == route and d.get("exe") and Path(d["exe"]).is_file():
        return d["exe"]
    return detect().get(route)


def options(det: "dict | None" = None) -> list[dict]:
    det = detect() if det is None else det
    cur = chosen()
    out = []
    for r in ROUTES:
        o = {"route": r, "label": LABELS[r], "recommended": r in CLI_ROUTES, "chosen": r == cur}
        if r in CLI_ROUTES:
            o["installed"] = bool(det.get(r))
            o["exe"] = det.get(r)
            o["action"] = "사용하기" if det.get(r) else "설치하기"
            o["install"] = INSTALL[r]
        else:
            o["installed"] = True
            o["action"] = "고르기"
        out.append(o)
    return out


def save(route: str, exe: "str | None" = None) -> dict:
    if route not in ROUTES:
        raise ValueError(f"방식은 {', '.join(ROUTES)} 중 하나다: {route}")
    if route in CLI_ROUTES:
        exe = exe or detect().get(route)
        if not exe or not Path(exe).is_file():
            raise ValueError(f"{route} CLI를 찾지 못했다 — 먼저 설치한다: {INSTALL[route]['cmd']}")
    d = {"route": route, "exe": exe if route in CLI_ROUTES else None,
         "chosen_at": datetime.now().isoformat(timespec="seconds")}
    old = load()
    if old.get("route") == route and old.get("test"):
        d["test"] = old["test"]
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    return d


def record_test(result: dict) -> None:
    d = load()
    if not d:
        return
    d["test"] = result
    FILE.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def summary() -> str:
    d = load()
    if not d:
        return "안 정함"
    t = d.get("test") or {}
    tail = (" · 시험 이미지 " + ("통과" if t.get("ok") else "실패") + f"({t.get('at', '')[:10]})") if t else " · 시험 이미지 아직"
    return f"{d['route']}" + (f" ({d['exe']})" if d.get("exe") else "") + (tail if d["route"] in CLI_ROUTES else "")


TEST_PROMPT = """# 이미지 생성 시험 — 슬라이드 본문 그림 한 장 (16:9)
가로로 나란한 카드 세 개. 카드마다 짧은 칸 머리와 본문 한 줄, 내용에 맞는 작은 삽화 아이콘.
1) 칸 머리 「준비」 · 본문 「자료를 모은다」
2) 칸 머리 「작성」 · 본문 「제안서를 쓴다」
3) 칸 머리 「제출」 · 본문 「기한 안에 낸다」
바탕은 밝게, 강조색은 #2B6CB0 계열. 제목·쪽 번호·로고는 그리지 않는다. 글자는 위와 똑같이.
"""


def run_test(route: "str | None" = None, timeout: int = 900) -> dict:
    route = route or chosen()
    if route not in CLI_ROUTES:
        raise ValueError("시험 이미지은 CLI 방식(codex·agy)에서만 한다 — session·manual은 공정에서 바로 확인한다")
    exe = exe_for(route)
    if not exe:
        raise ValueError(f"{route} CLI를 찾지 못했다")
    _app()
    TEST_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = TEST_DIR / f"test_{route}_{stamp}.png"
    meta = {"slide": 0, "out": str(out), "expected_px": {"w": 1600, "h": 900}, "images": []}
    if route == "codex":
        import codex_runner
        runner = codex_runner.make_codex_runner(cwd=TEST_DIR, timeout=timeout, effort="low", codex_exe=exe)
        prompt = (TEST_PROMPT + "\n이미지 생성 능력으로 그려라(코드 드로잉 금지). PNG를 정확히 1600x900 px로 "
                  f"`{out.name}` (현재 작업 디렉터리 기준)에 저장하라. 완료 후 저장 경로만 한 줄 출력하라.\n")
    else:
        import agy_runner
        runner = agy_runner.make_agy_runner(cwd=TEST_DIR, timeout=timeout, agy_exe=exe)
        prompt = TEST_PROMPT
    t0 = datetime.now()
    runner(prompt, meta)
    dims = None
    if out.is_file():
        try:
            from PIL import Image
            with Image.open(out) as im:
                dims = im.size
        except (OSError, ImportError):
            dims = None
    res = {"ok": dims == (1600, 900), "route": route, "file": str(out) if out.is_file() else None,
           "px": list(dims) if dims else None, "seconds": round((datetime.now() - t0).total_seconds()),
           "at": datetime.now().isoformat(timespec="seconds")}
    if not res["ok"] and meta.get("error"):
        res["why"] = str(meta["error"])
    if chosen() == route:
        record_test(res)
    return res
