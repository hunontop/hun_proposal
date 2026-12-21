"""공용 Codex CLI subprocess 러너 (엔진-무관, 발산과 무관).

`make_codex_runner()`는 codex CLI(exec)를 subprocess로 호출하는 러너 팩토리다.
원래 `app/divergence_run.py`에 있었으나, 발산(Assisted 브레인스토밍)과 무관하게
존치 기능 두 곳이 공용으로 재사용하고 있어(W31 E2b) 이 중립 모듈로 추출했다:

  · `proposal_system/scripts/proposal_pipeline.py::fill_images_stage9`
    (stage9 `--fill-images` 경로)
  · `proposal_system/scripts/proposal_pipeline.py::imagedeck_cmd`의 `--produce` 분기

`divergence_run.py`·`app/brainstorm.py`는 W31 E2b에서 `<개발 원본 전용 경로>
divergence\\`로 격리됐다(경위는 그쪽 README.md 참고). 이 모듈은 그 이동의 유일한
예외 — 러너 로직 자체는 발산과 무관하므로 리포에 존치한다.

이동 시 동작은 한 글자도 바꾸지 않았다(Windows 처리 포함, 아래 docstring 참고).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]


def resolve_codex_exe(codex_exe: str = "codex") -> str | None:
    """codex 실행 파일 찾기 — PATH 먼저, 없으면 데스크톱 앱이 깐 자리(마찰 60).

    VS Code 등에서 이어 열면 PATH에 codex가 없을 수 있다. 실물은
    `%LOCALAPPDATA%\\OpenAI\\Codex\\bin\\<해시>\\codex.exe`에 있으므로 그중 가장 새 것을 쓴다.
    못 찾으면 None.
    """
    import os
    hit = shutil.which(codex_exe)
    if hit:
        return hit
    if codex_exe != "codex":
        return None
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    cands = [p for p in Path(base, "OpenAI", "Codex", "bin").glob("*/codex.exe") if p.is_file()]
    if not cands:
        return None
    return str(max(cands, key=lambda p: p.stat().st_mtime))

# 그림 생산 기본 모델(1.4.1, 2026-12-20 사용자 결정: gpt-5.5 → sol 계열 최신). 장 11·47·72 실측으로 골랐다.
# **새 버전이 나와도 저절로 바꾸지 않는다** — image_model_notice()가 알리고, `imagedeck --produce --trial`로
# 같은 장을 뽑아 비교한 뒤 사람이 정하면 이 한 줄을 고친다.
IMAGE_MODEL = "gpt-6.2-sol"
MODELS_CACHE = Path.home() / ".codex" / "models_cache.json"   # codex CLI가 받아 두는 사용 가능 모델 목록
_SOL = re.compile(r"gpt-(\d+)(?:\.(\d+))?-sol")


def is_luna(model: str) -> bool:
    """마찰 53⑵: luna 계열은 기본 후보에서 뺐다(2026-09-30 비교에서 실패 3회 누적). 고르면 경고한다."""
    return "luna" in str(model or "").lower()


def image_model_notice(current: str = IMAGE_MODEL) -> dict:
    """{"newer": 더 새 sol 모델 | None, "missing": 지금 모델이 목록에 없음}. 목록을 못 읽으면 둘 다 거짓.

    목록은 설치된 codex 버전 기준이라, CLI가 낡으면 더 새 모델이 안 보일 수 있다.
    """
    try:
        data = json.loads(MODELS_CACHE.read_text(encoding="utf-8"))
        models = {m["slug"]: m.get("visibility") for m in data["models"]}
    except (OSError, ValueError, KeyError, TypeError):
        return {"newer": None, "missing": False}

    def version(slug: str) -> "tuple[int, int] | None":
        m = _SOL.fullmatch(slug)
        return (int(m[1]), int(m[2] or 0)) if m else None

    mine = version(current)
    newer = [s for s, v in models.items() if v == "list" and mine and (version(s) or (0, 0)) > mine]
    return {"newer": max(newer, key=version) if newer else None, "missing": bool(models) and current not in models}


# runner(prompt, meta) -> 에이전트 원문 텍스트(fenced json 계약을 담은).
Runner = Callable[[str, dict], str]


# ── codex-deep 러너(테스트 경로, 실 subprocess) ──────────────────────────────
def make_codex_runner(
    *,
    model: str = IMAGE_MODEL,
    effort: str = "high",
    cwd: str | Path | None = None,
    timeout: int = 600,
    codex_exe: str = "codex",
) -> Runner:
    """codex CLI(exec)를 subprocess로 호출하는 러너. CONTROL.md 실호출 규약 준수.

    `--ignore-user-config`(service_tier 거부 우회) + ephemeral + full-access.
    실패(비정상 종료/타임아웃)면 빈 문자열 반환 → parse_candidates가 안전 스킵.

    ⚠️ Windows: npm 전역 codex는 `codex.CMD`라 subprocess(CreateProcess)가 PATHEXT를
    적용 못 해 이름만으론 못 찾는다 → shutil.which로 실행가능 경로를 해석한다.
    ⚠️ 프롬프트는 **stdin으로 전달**한다(`exec -` = stdin에서 읽기). npm codex.CMD는
    cmd.exe 셔임이라 argv로 넘기면 명령줄 8191자 한계에 걸린다(judge 프롬프트처럼 후보를
    주입하면 쉽게 초과). stdin 경로는 이 한계를 전면 우회한다.
    최종 에이전트 메시지(fenced json 포함)는 stdout, 배너·전사는 stderr로 나온다.
    ⚠️ codex stderr(배너)는 Windows ANSI(cp949)로 나올 수 있어 엄격 utf-8 디코딩이
    리더 스레드에서 크래시한다 → errors="replace"로 무해화(stdout JSON은 전체읽기
    후 1회 디코딩이라 멀티바이트 안전).
    """
    root = str(cwd or REPO_ROOT)
    exe = resolve_codex_exe(codex_exe) or codex_exe

    def _run(prompt: str, meta: dict) -> str:
        # 마찰 52 후속(2026-12-16): meta["images"]가 있으면 `-i`로 **직접 첨부**한다. 종전엔 프롬프트에
        # 경로만 적고 "먼저 열어 보라"고만 해, 모델이 레퍼런스를 실제로 봤는지 보장이 없었다.
        # `-i <FILE>...`는 값을 여러 개 받는 옵션이라 stdin 표식 `-`를 삼키지 않게 플래그 앞쪽에 둔다.
        images = [str(p) for p in (meta or {}).get("images") or [] if Path(p).is_file()]
        attach: list[str] = []
        for p in images:
            attach += ["-i", p]
        cmd = [
            exe, "exec", "--ignore-user-config", *attach,
            "-c", f'model="{(meta or {}).get("model") or model}"', "-c", f'model_reasoning_effort="{effort}"',
            "--skip-git-repo-check", "--ephemeral",
            "--sandbox", "danger-full-access", "--cd", root, "-",
        ]
        try:
            proc = subprocess.run(
                cmd, input=prompt, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout,
            )
        except (subprocess.TimeoutExpired, OSError):
            return ""
        if proc.returncode != 0:
            return ""
        return proc.stdout or ""

    return _run
