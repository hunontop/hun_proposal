
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Callable

REPO_ROOT = Path(__file__).resolve().parents[1]


def resolve_codex_exe(codex_exe: str = "codex") -> str | None:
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


IMAGE_MODEL = "gpt-6.2-sol"
MODELS_CACHE = Path.home() / ".codex" / "models_cache.json"
_SOL = re.compile(r"gpt-(\d+)(?:\.(\d+))?-sol")


def is_luna(model: str) -> bool:
    return "luna" in str(model or "").lower()


def image_model_notice(current: str = IMAGE_MODEL) -> dict:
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


Runner = Callable[[str, dict], str]


def make_codex_runner(
    *,
    model: str = IMAGE_MODEL,
    effort: str = "high",
    cwd: str | Path | None = None,
    timeout: int = 600,
    codex_exe: str = "codex",
) -> Runner:
    root = str(cwd or REPO_ROOT)
    exe = resolve_codex_exe(codex_exe) or codex_exe

    def _run(prompt: str, meta: dict) -> str:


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
