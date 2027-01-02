
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable

BRAIN = Path.home() / ".gemini" / "antigravity-cli" / "brain"
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
INSTALL_WINDOWS = "irm https://antigravity.google/cli/install.ps1 | iex"
INSTALL_DOC = "https://antigravity.google/docs/cli/install"

AGY_INSTRUCTION = """

## 실행 지시 (agy — 위 「실행 지시」보다 이것이 먼저다)
- 그림 생성 도구로 **그림 한 장만** 만들어라. 코드 드로잉(SVG/HTML/PIL 등) 금지.
- 그림 생성 도구는 **많아야 두 번** 부른다 — 첫 그림에 틀린 글이나 빠진 칸이 있을 때만 한 번 더 그린다(부를 때마다 사용 한도가 준다).
- 레퍼런스 그림은 첨부되지 않았다 — 아래 파일을 **먼저 직접 열어 보고** 역할대로 따르라:
{refs}
{shape}- **명령 실행·파일 복사·크기 맞추기·다른 경로에 저장하기는 하지 마라.** 저장 위치와 크기({w}x{h})는
  엔진이 맞춘다. 위에 적힌 저장 경로 지시는 무시한다.
- 글자는 지시문 그대로(오탈자 = 불합격). 다 그리면 한 줄로 끝났다고만 말하라.
"""


TOOL_RATIO = 16 / 9


def shape_note(w: int, h: int) -> str:
    r = w / h
    if abs(r / TOOL_RATIO - 1) <= 0.015:
        return ""
    if r > TOOL_RATIO:
        side, pct = "위와 아래", (1 - TOOL_RATIO / r) / 2 * 100
        kind = "납작하다"
    else:
        side, pct = "왼쪽과 오른쪽", (1 - r / TOOL_RATIO) / 2 * 100
        kind = "좁다"
    return (f"- **최종 자리는 가로세로 {r:.2f}:1로 16:9보다 {kind}.** 16:9 그림의 {side} 각 {pct:.0f}%는 잘려 나갈 자리다 — "
            f"거기에는 글·칸·삽화를 두지 말고 **무늬 없는 바탕만** 둔다. 모든 내용은 가운데 띠 안에 다 들어가게 줄여 배치한다.\n")


TOOL_REFS = 3


def ref_lines(refs: "list[str]") -> str:
    if not refs:
        return "  · (없음)"
    if len(refs) <= TOOL_REFS:
        return "\n".join(f"  · {p}" for p in refs)
    last = [p for p in refs if Path(p).parent.name == "slides_prev" or p.endswith("_sketch.png")][::-1]
    give = set((last + [p for p in refs if p not in last])[:TOOL_REFS])
    return ("\n".join(f"  · {p}" + ("" if p in give else " (보기만 한다)") for p in refs)
            + f"\n  그림 생성 도구에 붙이는 이미지는 {TOOL_REFS}장까지다 — 「보기만 한다」가 없는 {TOOL_REFS}장을 붙이고, 나머지는 열어 보고 말로 옮긴다.")


def reset_seconds(text: str) -> "int | None":
    for m in reversed(list(re.finditer(r"reset after (?:(\d+)h)?(?:(\d+)m)?(?:(\d+)(?:\.\d+)?s)?", text or ""))):
        if any(m.groups()):
            return int(m[1] or 0) * 3600 + int(m[2] or 0) * 60 + int(m[3] or 0)
    return None


def _reset_in(line: str) -> str:
    sec = reset_seconds(line)
    if sec is None:
        return ""
    h, mi = sec // 3600, sec % 3600 // 60
    return "약 " + (f"{h}시간 " if h else "") + (f"{mi}분" if mi or not h else "").strip() + " 뒤 풀린다"


def resolve_agy_exe(agy_exe: str = "agy") -> "str | None":
    hit = shutil.which(agy_exe)
    if hit:
        return hit
    if agy_exe != "agy":
        return agy_exe if Path(agy_exe).is_file() else None
    base = os.environ.get("LOCALAPPDATA")
    if base:
        p = Path(base, "agy", "bin", "agy.exe")
        if p.is_file():
            return str(p)
    return None


def version(exe: str) -> str:
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.splitlines()[0] if out else ""


def conversation_ids(stream: str) -> list[str]:
    seen: list[str] = []

    def walk(o) -> None:
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "conversation_id" and isinstance(v, str) and v not in seen:
                    seen.append(v)
                else:
                    walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    for line in stream.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            walk(json.loads(line))
        except ValueError:
            continue
    return seen


def find_image(ids: list[str], since: float, brain: Path = BRAIN) -> "Path | None":
    found = []
    for cid in ids:
        d = brain / cid
        if not d.is_dir():
            continue
        for f in d.iterdir():
            if f.is_file() and f.suffix.lower() in IMAGE_EXTS and f.stat().st_mtime >= since - 1:
                found.append(f)
    return max(found, key=lambda p: p.stat().st_mtime) if found else None


def fit_png(src: Path, out: Path, w: int, h: int, reserve: "dict | None" = None) -> None:
    import image_fit
    image_fit.fit_file(src, out, w, h, **(reserve or {}))


def transcripts(ids: "list[str]", brain: Path = BRAIN) -> str:
    out, todo, seen = [], list(ids), set()
    while todo:
        cid = todo.pop(0)
        if cid in seen or not re.fullmatch(r"[0-9a-fA-F-]{8,64}", cid):
            continue
        seen.add(cid)
        try:
            t = (brain / cid / ".system_generated" / "logs" / "transcript.jsonl").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        out.append(t)
        todo += re.findall(r'conversationId\W+([0-9a-fA-F]{8}-[0-9a-fA-F-]{27})', t)
    return "\n".join(out)


def _error_of(text: str) -> str:
    hits = (re.findall(r"error generating image: *([^\r\n]+)", text)
            or re.findall(r"[^\r\n]{0,80}(?:HTTP (?:429|503)|RESOURCE_?EXHAUSTED)[^\r\n]{0,300}", text, re.I)
            or re.findall(r"(?m)^E\d{4} [^\]]*\] *([^\r\n]*(?:quota|unauthenticated|not logged in)[^\r\n]*)", text, re.I))
    if not hits:
        return ""

    if re.search(r"not logged in", hits[-1], re.I) and text.rfind("applyAuthResult: email=") > text.lower().rfind("not logged in"):
        return ""
    last = hits[-1].strip()
    if re.search(r"\b503\b|UNAVAILABLE|No capacity", last, re.I):
        return "agy 이미지 서버가 붐빈다(503) — 잠시 뒤 다시 하면 된다"
    if re.search(r"\b429\b|RESOURCE_EXHAUSTED|quota", last, re.I):
        when = _reset_in(last)
        return "agy 사용 한도를 다 썼다" + (f"({when})" if when else "") + " — 한도가 풀린 뒤 다시 하거나 07 위 「이미지 생성 방식」을 바꾼다"
    if re.search(r"\b401\b|unauthenticated|logged in", last, re.I):
        return "agy 로그인이 풀렸다 — 사람이 터미널에서 `agy login`"
    return "agy 오류: " + last[:160]


def make_agy_runner(*, cwd: "str | Path | None" = None, timeout: int = 900, agy_exe: str = "agy",
                    model: "str | None" = None, brain: Path = BRAIN) -> Callable[[str, dict], str]:
    root = Path(cwd or Path.cwd())
    exe = resolve_agy_exe(agy_exe) or agy_exe

    def _run(prompt: str, meta: dict) -> str:
        meta = meta or {}
        exp = meta.get("expected_px") or {}
        w, h = int(exp.get("w") or 1600), int(exp.get("h") or 900)
        refs = [str(Path(p).resolve()) for p in meta.get("images") or [] if Path(p).is_file()]
        text = prompt + AGY_INSTRUCTION.format(
            refs=ref_lines(refs), w=w, h=h, shape=shape_note(w, h))
        cmd = [exe, "-p", text, "--output-format", "stream-json", "--disable-slash-commands"]
        if model or meta.get("agy_model"):
            cmd += ["--model", str(meta.get("agy_model") or model)]
        for d in sorted({str(Path(p).parent) for p in refs}):
            if not d.lower().startswith(str(root.resolve()).lower()):
                cmd += ["--add-dir", d]
        start = time.time()
        fd, log = tempfile.mkstemp(prefix="agy_", suffix=".log")
        os.close(fd)
        try:
            proc = subprocess.run(cmd + ["--log-file", log], cwd=str(root), capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
            logged = Path(log).read_text(encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            meta["error"] = f"{timeout}초 안에 끝나지 않았다"
            return ""
        except OSError as exc:
            meta["error"] = f"agy를 실행하지 못했다: {exc}"
            return ""
        finally:
            Path(log).unlink(missing_ok=True)
        stream = proc.stdout or ""
        img = find_image(conversation_ids(stream), start, brain)
        out = meta.get("out")
        if img is None or not out:
            told = transcripts(conversation_ids(stream), brain)
            meta["error"] = _error_of(told) or _error_of(logged + "\n" + (proc.stderr or "")) or "agy가 이미지를 내놓지 않았다(이유가 기록에 없다)"
            if meta["error"].startswith("agy 사용 한도"):
                meta["limit_reset_s"] = reset_seconds(told) if reset_seconds(told) is not None else -1
            return stream
        try:
            fit_png(img, Path(out), w, h, meta.get("reserve"))
        except (OSError, ValueError, ImportError) as exc:
            meta["error"] = f"받은 이미지를 맞추지 못했다: {exc}"
            return stream
        return f"{stream}\n[agy] {img} -> {out}"

    def _read(img: Path, ask: str) -> str:
        p = Path(img).resolve()
        cmd = [exe, "-p", f"{ask}\n\n그림 파일: {p}", "--output-format", "text", "--disable-slash-commands"]
        if not str(p).lower().startswith(str(root.resolve()).lower()):
            cmd += ["--add-dir", str(p.parent)]
        try:
            return subprocess.run(cmd, cwd=str(root), capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=min(timeout, 240), stdin=subprocess.DEVNULL).stdout or ""
        except (subprocess.TimeoutExpired, OSError):
            return ""

    _run.read = _read
    return _run
