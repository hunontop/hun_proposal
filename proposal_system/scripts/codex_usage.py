
from __future__ import annotations

import datetime as dt
import json
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

SESSIONS = Path.home() / ".codex" / "sessions"
FIVE_HOUR_LIMIT = 80.0
WEEK_LIMIT = 95.0
MAX_JOBS = 4
SEC_PER_SLIDE = 70
PROBE_SEC = 15


class UsageStop(Exception):
    pass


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
    try:
        import sys as _s
        app = str(Path(__file__).resolve().parents[2] / "app")
        if app not in _s.path:
            _s.path.insert(0, app)
        import codex_runner
        return codex_runner.resolve_codex_exe(codex_exe) or codex_exe
    except Exception:
        return shutil.which(codex_exe) or codex_exe


def probe(model: str, *, codex_exe: str = "codex", timeout: int = 120) -> dict:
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
    rounds = -(-n // max(1, jobs))
    return rounds * SEC_PER_SLIDE + -(-n // batch_size(jobs)) * PROBE_SEC


def batch_size(jobs: int) -> int:
    return max(4, jobs)


class Gate:

    def __init__(self, model: str, *, five_limit: float = FIVE_HOUR_LIMIT, week_limit: float = WEEK_LIMIT, wait: bool = True,
                 notify: Callable[[str], None] = print, reader: "Callable[[], dict] | None" = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.time):
        self.five_limit, self.week_limit, self.wait = five_limit, week_limit, wait
        self.notify, self.sleep, self.clock = notify, sleep, clock
        self.reader = reader or (lambda: probe(model))

    def __call__(self, upcoming: list) -> dict:
        nums = ", ".join(str(x) for x in upcoming)
        while True:
            u = self.reader()
            self.notify(f"[사용량] {describe(u)} · 다음: 장 {nums}")
            if u["week"] >= self.week_limit:
                raise UsageStop(f"주간 사용률 {u['week']:.0f}% >= {self.week_limit:.0f}% - 멈춘다(다음: 장 {nums}). "
                                "풀린 뒤 같은 명령을 다시 실행하면 남은 장만 만든다")
            if u["five_hour"] < self.five_limit:
                return u
            if not self.wait:
                raise UsageStop(f"5시간 사용률 {u['five_hour']:.0f}% >= {self.five_limit:.0f}% - 멈춘다(다음: 장 {nums}, "
                                f"{dt.datetime.fromtimestamp(u['resets_at']):%H:%M}에 풀림)")
            until = u["resets_at"] + 90
            self.notify(f"[사용량] 5시간 사용률 {u['five_hour']:.0f}% >= {self.five_limit:.0f}% - "
                        f"{dt.datetime.fromtimestamp(until):%H:%M}까지 기다렸다가 장 {nums}부터 이어 간다")
            while (left := until - self.clock()) > 0:
                self.notify(f"[사용량] 기다리는 중 - 약 {int(left // 60) + 1}분 남음 · 다음: 장 {nums}")
                self.sleep(min(600, left))
