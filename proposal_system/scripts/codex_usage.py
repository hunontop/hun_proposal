"""codex_usage — 그림 생산 중 codex 남은 사용량을 확인하고, 기준을 넘으면 풀릴 때까지 기다린다 (1.8).

lecture `_덱빌드/produce_all.py`의 usage()를 엔진으로 옮겼다(사용자 결정 2026-10-14, 2026-12-21 엔진 편입 요청).
  읽는 법   짧은 codex 호출을 한 번 보내고, 그 호출이 남긴 `~/.codex/sessions/**/*.jsonl`의 `rate_limits`를 읽는다.
            (생산 호출은 --ephemeral이라 기록을 남기지 않는다 - 확인 호출만 남긴다.)
  기다림    묶음 사이에만 확인한다. 5시간 사용률이 기준 이상이면 풀리는 시각까지 기다렸다가 이어 간다.
  멈춤      사용량을 못 읽으면 멈춘다(모르는 채로 만들지 않는다). 주간 사용률이 기준 이상이어도 멈춘다
            (풀릴 때까지 며칠이라 기다리지 않는다).
콘솔 출력 규율: cp949-안전 문자만.
"""

from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

SESSIONS = Path.home() / ".codex" / "sessions"
FIVE_HOUR_LIMIT = 80.0      # 5시간 사용률이 이만큼이면 풀릴 때까지 기다린다(lecture와 같다)
WEEK_LIMIT = 95.0           # 주간 사용률이 이만큼이면 멈춘다
MAX_JOBS = 4                # 동시에 만드는 장 수 상한
SEC_PER_SLIDE = 70          # 예상 시간 계산용(1.4.1 시험 생산 실측 43~70초)
PROBE_SEC = 15              # 확인 호출 한 번에 드는 시간(대략)


class UsageStop(Exception):
    """생산을 멈춰야 하는 이유(사람 말)."""


def _find(obj: Any) -> "dict | None":
    if isinstance(obj, dict):
        if isinstance(obj.get("rate_limits"), dict):
            return obj["rate_limits"]
        for v in obj.values():
            got = _find(v)
            if got:
                return got
    elif isinstance(obj, list):
        for v in obj:
            got = _find(v)
            if got:
                return got
    return None


def read_latest(since: float = 0.0, sessions: Path = SESSIONS) -> "dict | None":
    """since(epoch) 뒤에 쓰인 세션 기록 가운데 가장 최근의 사용량. 없으면 None."""
    if not sessions.is_dir():
        return None
    files = sorted((p for p in sessions.rglob("*.jsonl") if p.stat().st_mtime >= since),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for f in files[:5]:
        for line in reversed(f.read_text(encoding="utf-8", errors="replace").splitlines()):
            if '"rate_limits"' not in line:
                continue
            try:
                rl = _find(json.loads(line))
            except ValueError:
                continue
            p, s = (rl or {}).get("primary") or {}, (rl or {}).get("secondary") or {}
            if "used_percent" in p:
                return {"five_hour": float(p["used_percent"]), "week": float(s.get("used_percent") or 0),
                        "resets_at": int(p.get("resets_at") or 0), "week_resets_at": int(s.get("resets_at") or 0),
                        "plan": rl.get("plan_type"), "read_at": int(time.time())}
    return None


def _resolve(codex_exe: str) -> str:
    """codex_runner.resolve_codex_exe와 같은 규칙(마찰 60 — PATH에 없으면 데스크톱 앱 자리)."""
    try:
        import sys as _s
        app = str(Path(__file__).resolve().parents[2] / "app")
        if app not in _s.path:
            _s.path.insert(0, app)
        import codex_runner  # type: ignore
        return codex_runner.resolve_codex_exe(codex_exe) or codex_exe
    except Exception:
        return shutil.which(codex_exe) or codex_exe


def probe(model: str, *, codex_exe: str = "codex", timeout: int = 120) -> dict:
    """짧은 codex 호출 한 번 -> 지금 사용량. 못 읽으면 UsageStop."""
    exe = _resolve(codex_exe)
    start = time.time() - 2
    try:
        subprocess.run([exe, "exec", "-c", f'model="{model}"', "-c", 'model_reasoning_effort="low"',
                        "--skip-git-repo-check", "-"], input="답만: 1+1=?", capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, cwd=str(Path.home()))
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise UsageStop(f"사용량 확인 호출이 실패했다({type(exc).__name__})") from exc
    got = read_latest(since=start)
    if got is None:
        raise UsageStop(f"사용량을 읽지 못했다 - 확인 호출의 기록이 {SESSIONS}에 없다(codex 로그인·업데이트를 확인하라)")
    return got


def describe(u: dict) -> str:
    left = max(0, u["resets_at"] - int(time.time())) // 60
    return f"5시간 {u['five_hour']:.0f}%(약 {left}분 뒤 풀림) · 주간 {u['week']:.0f}%"


def estimate(n: int, jobs: int) -> int:
    """n장을 동시에 jobs장씩 만들 때의 예상 초(확인 호출 포함)."""
    rounds = -(-n // max(1, jobs))
    return rounds * SEC_PER_SLIDE + -(-n // batch_size(jobs)) * PROBE_SEC


def batch_size(jobs: int) -> int:
    """사용량을 확인하는 단위 - 한 장씩이면 4장마다, 동시면 한 번에 도는 장 수."""
    return max(4, jobs)


class Gate:
    """묶음 사이마다 부르는 사용량 관문. 기준 아래면 사용량을 돌려주고, 넘으면 기다리거나 멈춘다."""

    def __init__(self, model: str, *, five_limit: float = FIVE_HOUR_LIMIT, week_limit: float = WEEK_LIMIT,
                 notify: Callable[[str], None] = print, reader: "Callable[[], dict] | None" = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time):
        self.five_limit, self.week_limit = five_limit, week_limit
        self.notify, self.sleep, self.clock = notify, sleep, clock
        self.reader = reader or (lambda: probe(model))

    def __call__(self, upcoming: list) -> dict:
        nums = ", ".join(str(x) for x in upcoming)
        while True:
            u = self.reader()          # UsageStop은 그대로 올라가 생산을 멈춘다
            self.notify(f"[사용량] {describe(u)} · 다음: 장 {nums}")
            if u["week"] >= self.week_limit:
                raise UsageStop(f"주간 사용률 {u['week']:.0f}% >= {self.week_limit:.0f}% - 멈춘다(다음: 장 {nums}). "
                                "풀린 뒤 같은 명령을 다시 실행하면 남은 장만 만든다")
            if u["five_hour"] < self.five_limit:
                return u
            until = u["resets_at"] + 90
            self.notify(f"[사용량] 5시간 사용률 {u['five_hour']:.0f}% >= {self.five_limit:.0f}% - "
                        f"{dt.datetime.fromtimestamp(until):%H:%M}까지 기다렸다가 장 {nums}부터 이어 간다")
            while (left := until - self.clock()) > 0:
                self.notify(f"[사용량] 기다리는 중 - 약 {int(left // 60) + 1}분 남음 · 다음: 장 {nums}")
                self.sleep(min(600, left))
