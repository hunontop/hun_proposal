from __future__ import annotations

import os
import re
from pathlib import Path

REPO = "hunontop/hun_proposal"
RAW = f"https://raw.githubusercontent.com/{REPO}/main/VERSION"
PAGE = f"https://github.com/{REPO}"
COMMITS = f"{PAGE}/commits/main"
ZIP = f"{PAGE}/archive/refs/heads/main.zip"
_ROOT = Path(__file__).resolve().parents[2]
_V = re.compile(r"(\d+)\.(\d+)")


def parse(text: str) -> "tuple[int, int] | None":
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    m = _V.search(first)
    return (int(m.group(1)), int(m.group(2))) if m else None


def local(root: Path = _ROOT) -> "tuple[int, int] | None":
    try:
        return parse((root / "VERSION").read_text(encoding="utf-8"))
    except OSError:
        return None


def remote(timeout: float = 4.0) -> "tuple[int, int] | None":
    import urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(RAW, headers={"User-Agent": "hun_proposal-version-check"}),
                                    timeout=timeout) as r:
            return parse(r.read(4096).decode("utf-8", "replace"))
    except Exception:
        return None


def _fmt(v: "tuple[int, int] | None") -> str:
    return f"{v[0]}.{v[1]:02d}" if v else "?"


def check(root: Path = _ROOT, fetch=remote) -> dict:
    mine = local(root)
    if os.environ.get("AUTOPROPOSAL_NO_UPDATE_CHECK"):
        return {"state": "off", "local": _fmt(mine), "remote": None, "howto": "", "text": f"버전 {_fmt(mine)} (새 버전 확인 꺼짐)"}
    theirs = fetch()
    if not mine or not theirs:
        return {"state": "unknown", "local": _fmt(mine), "remote": None, "howto": "",
                "text": f"버전 {_fmt(mine)} — 새 버전 확인 못 함(인터넷 연결 확인)"}
    git = (root / ".git").is_dir()
    howto = ("git pull" if git else f"새 zip 받기 {ZIP} → 내 workspace/ 와 .env 를 새 폴더로 옮기기")
    if theirs > mine:
        return {"state": "behind", "local": _fmt(mine), "remote": _fmt(theirs), "howto": howto,
                "text": (f"새 버전 {_fmt(theirs)}이 있습니다(지금 {_fmt(mine)}) — 받는 법: {howto} · 바뀐 점: {COMMITS} "
                         "· 진행 중인 run이 있으면 끝낸 뒤 받기를 권합니다")}
    state = "ahead" if mine > theirs else "latest"
    return {"state": state, "local": _fmt(mine), "remote": _fmt(theirs), "howto": "",
            "text": f"버전 {_fmt(mine)} (최신)" if state == "latest" else f"버전 {_fmt(mine)} (공개판 {_fmt(theirs)}보다 앞섬 — 개발 사본)"}
