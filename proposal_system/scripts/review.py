# -*- coding: utf-8 -*-
from __future__ import annotations

import datetime as dt
import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
SETUP_FILE = ROOT / "config" / "review_setup.json"
CLIS = ("codex", "claude", "agy")
CLI_LABEL = {"codex": "codex CLI(OpenAI)", "claude": "claude CLI(Anthropic)", "agy": "agy CLI(Google Antigravity)"}
CHOICE_FILE = "review_choice.json"
OUT_FILE = "review_05.json"
PICKS_FILE = "review_picks.json"
PROMPT_FILE = "review_05_prompt.md"
CHOICES = {"cli": "CLI로 새 세션 검토(권장)", "paste": "다른 AI에 붙여넣어 검토", "session": "지금 대화 안에서 검토",
           "none": "받지 않음"}
MAX_ITEMS = 5
TIMEOUT = 600


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _read(p: Path) -> Any:
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write(p: Path, doc: dict) -> None:
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    Path(p).write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def resolve_claude_exe() -> "str | None":
    found = shutil.which("claude")
    if found:
        return found
    home = Path.home()
    cands = [home / ".local" / "bin" / "claude.exe", home / ".local" / "bin" / "claude",
             home / ".claude" / "local" / "claude.exe", home / ".claude" / "local" / "claude"]
    appdata = os.environ.get("APPDATA")
    if appdata:
        cands += [Path(appdata) / "npm" / "claude.cmd", Path(appdata) / "npm" / "claude"]
    for c in cands:
        if c.is_file():
            return str(c)
    return None


def detect() -> dict:
    app = str(REPO_ROOT / "app")
    if app not in sys.path:
        sys.path.insert(0, app)
    out = {"codex": None, "claude": resolve_claude_exe(), "agy": None}
    try:
        import codex_runner
        out["codex"] = codex_runner.resolve_codex_exe()
    except Exception:
        pass
    try:
        import agy_runner
        out["agy"] = agy_runner.resolve_agy_exe()
    except Exception:
        pass
    return out


def load_setup() -> dict:
    d = _read(SETUP_FILE)
    return d if isinstance(d, dict) and d.get("cli") in CLIS else {}


def save_setup(cli: "str | None", exe: "str | None" = None) -> dict:
    if not cli:
        if SETUP_FILE.is_file():
            SETUP_FILE.unlink()
        return {}
    if cli not in CLIS:
        raise ValueError(f"검토 CLI는 {', '.join(CLIS)} 중 하나입니다")
    exe = exe or detect().get(cli)
    if not exe or not Path(exe).is_file():
        raise ValueError(f"{CLI_LABEL[cli]}를 찾지 못했습니다 — 먼저 설치하고 로그인하세요")
    d = {"cli": cli, "exe": exe, "chosen_at": _now()}
    old = load_setup()
    if old.get("cli") == cli:
        d.update({k: old[k] for k in ("model", "effort", "test") if old.get(k)})
    _write(SETUP_FILE, d)
    return d


USED = {}


def effective() -> dict:
    s = load_setup()
    if not s:
        return {}
    t = s.get("test") or {}
    return {"cli": s["cli"], "label": CLI_LABEL[s["cli"]],
            "model": s.get("model"), "effort": s.get("effort"),
            "seen_model": t.get("model"), "seen_effort": t.get("effort"),
            "effort_applies": s["cli"] == "codex", "test": t}


def set_model(model: "str | None", effort: "str | None") -> dict:
    s = load_setup()
    if not s:
        raise ValueError("검토 CLI를 먼저 연결하세요")
    for k, v in (("model", model), ("effort", effort)):
        v = (v or "").strip()
        if v and not re.fullmatch(r"[A-Za-z0-9._:\-]{1,80}", v):
            raise ValueError(f"{k} 값이 이상합니다: {v!r}")
        if v:
            s[k] = v
        else:
            s.pop(k, None)
    if s.get("effort") and s["cli"] != "codex":
        raise ValueError(f"{CLI_LABEL[s['cli']]}는 사고레벨을 따로 받지 않습니다 — agy는 모델 이름(예: …-high)에 들어 있습니다")
    s.pop("test", None)
    _write(SETUP_FILE, s)
    return s


def list_options(cli: str) -> str:
    lines = []
    if cli == "codex":
        try:
            d = json.loads((Path.home() / ".codex" / "models_cache.json").read_text(encoding="utf-8"))
            for m in sorted((d.get("models") if isinstance(d, dict) else d) or [], key=lambda x: x.get("priority") or 999):
                if m.get("visibility") != "list":
                    continue
                lv = [x.get("effort") for x in m.get("supported_reasoning_levels") or [] if x.get("effort") not in ("ultra", "persistent")]
                lines.append(f"- {m['slug']} — {m.get('description') or ''} · 사고레벨: {', '.join(lv)} (기본 {m.get('default_reasoning_level')})")
        except Exception as exc:
            lines.append(f"(codex 모델 목록을 읽지 못했다: {exc} — codex를 한 번 실행하면 목록이 생긴다)")
        lines.append("※ ultra(다른 에이전트에 일을 나눔)·persistent(세션 유지)는 한 번 읽고 답하는 검토에 맞지 않아 뺐다")
    elif cli == "agy":
        exe = load_setup().get("exe") or detect().get("agy")
        try:
            out = subprocess.run([exe, "models"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90).stdout
            lines += [f"- {ln.strip()}" for ln in out.splitlines() if ln.strip() and not ln.startswith("Fetching")]
        except (OSError, subprocess.TimeoutExpired) as exc:
            lines.append(f"(agy 모델 목록을 받지 못했다: {exc})")
        lines.append("※ agy는 사고레벨이 모델 이름 끝(-low/-medium/-high/-xhigh)에 들어 있다 — 모델만 고른다")
    else:
        lines += ["- opus · sonnet · haiku (별칭) 또는 전체 모델 이름", "※ claude CLI는 사고레벨을 따로 받지 않는다"]
    return "\n".join(lines)


READ_INSTR = "현재 작업 폴더의 review_pack.md를 끝까지 읽고 그 지시대로 답만 하라(파일을 고치거나 명령을 실행하지 말 것)."


def call_cli(cli: str, exe: str, prompt: str, *, timeout: int = TIMEOUT,
             model: "str | None" = None, effort: "str | None" = None) -> str:
    USED.clear()
    with tempfile.TemporaryDirectory(prefix="review_") as td:
        (Path(td) / "review_pack.md").write_text(prompt, encoding="utf-8")
        if cli == "codex":
            last = Path(td) / "last.txt"
            opt = (["-m", model] if model else []) + (["-c", f'model_reasoning_effort="{effort}"'] if effort else [])
            cmd = [exe, "exec", "--ignore-user-config", "--skip-git-repo-check", "--ephemeral", *opt,
                   "--sandbox", "read-only", "--cd", td, "-o", str(last), "-"]
            try:
                proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", timeout=timeout)
            except (subprocess.TimeoutExpired, OSError):
                return ""
            head = (proc.stderr or "") + (proc.stdout or "")
            mm, me = re.search(r"^model:\s*(\S+)", head, re.M), re.search(r"^reasoning effort:\s*(\S+)", head, re.M)
            USED.update({"model": mm.group(1) if mm else None,
                         "effort": (me.group(1) if me and me.group(1) != "none" else "모델 기본")})
            errs = re.findall(r"^ERROR:\s*(.+)$", head, re.M)
            if errs:
                USED["error"] = errs[-1][:300]
            if last.is_file():
                return last.read_text(encoding="utf-8", errors="replace")
            return proc.stdout or ""
        if cli == "claude":
            cmd = [exe, "-p", "--permission-mode", "plan", "--output-format", "text"] + (["--model", model] if model else [])
            stdin = prompt
        else:

            cmd = [exe, "--mode", "plan", "--output-format", "text"] + (["--model", model] if model else []) + ["-p", READ_INSTR]
            stdin = None
        try:
            proc = subprocess.run(cmd, input=stdin, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=timeout, cwd=td,
                                  stdin=None if stdin is not None else subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            return ""
        if not (proc.stdout or "").strip() and (proc.stderr or "").strip():
            USED["error"] = (proc.stderr or "").strip().splitlines()[-1][:300]
        return proc.stdout or ""


def run_test() -> dict:
    s = load_setup()
    if not s:
        raise ValueError("검토 CLI를 아직 연결하지 않았습니다")
    t0 = dt.datetime.now()
    out = call_cli(s["cli"], s["exe"], "다음 한 단어만 그대로 답하라: 검토준비완료", timeout=180,
                   model=s.get("model"), effort=s.get("effort"))
    res = {"ok": "검토준비완료" in out, "cli": s["cli"], "said": out.strip()[:80] or (USED.get("error") or "")[:160],
           "model": USED.get("model") or s.get("model") or "CLI 기본값", "effort": USED.get("effort") or s.get("effort") or "CLI 기본값",
           "seconds": round((dt.datetime.now() - t0).total_seconds()), "at": _now()}
    s["test"] = res
    _write(SETUP_FILE, s)
    return res


def load_choice(run: Path) -> "str | None":
    d = _read(Path(run) / CHOICE_FILE)
    c = d.get("by") if isinstance(d, dict) else None
    return c if c in CHOICES else None


def save_choice(run: Path, by: str, *, secure: bool = False) -> dict:
    if by not in CHOICES:
        raise ValueError(f"검토자는 {', '.join(CHOICES)} 중 하나입니다")
    if by == "cli":
        if secure:
            raise ValueError("secure(외부 미노출) 모드에서는 내용을 다른 회사 모델로 보내는 CLI 검토를 쓸 수 없습니다")
        if not load_setup():
            raise ValueError("검토 CLI를 아직 연결하지 않았습니다 — 대시보드 첫 화면 「이미지 생성 방식」 아래 「검토용 모델 연결」에서 연결하세요")
    doc = {"_note": "사람 전속 기록 — 05 검토를 누가 하나. 에이전트가 대신 고르지 않는다.", "by": by, "at": _now()}
    _write(Path(run) / CHOICE_FILE, doc)
    return doc


def request_again(run: Path) -> None:
    p = Path(run) / OUT_FILE
    if p.is_file():
        p.replace(Path(run) / f"review_05.{dt.datetime.now():%Y%m%d_%H%M%S}.json")
    pk = Path(run) / PICKS_FILE
    if pk.is_file():
        pk.unlink()


FORMAT = """
## 답하는 꼴 — JSON 하나만(설명 문장·코드 울타리 없이)
{"items": [
  {"n": "장 번호", "quote": "그 장에서 문제가 된 글 그대로(짧게)", "problem": "무엇이 문제인가",
   "fix": "어떻게 바꾸나(바꿀 글을 구체적으로)", "risk": "안 고치면 심사에서 어떻게 되나", "impact": "높음|중간|낮음"}
], "ok_reason": "짚을 것이 없으면 왜 괜찮은지(items가 비었을 때만)"}
- 최대 5개, 영향이 큰 순서. 같은 종류 문제는 하나로 묶는다.
- 막연한 감상(「더 임팩트 있게」)은 쓰지 않는다 — 장 번호·인용·바꿀 글이 없으면 항목이 아니다.
- 정해진 규칙을 되풀이하지 말고, 규칙이 못 보는 것을 본다: 메시지가 평가 기준에 답하나, 장끼리 흐름이 끊기나,
  근거 없는 주장·숫자(숫자가 없어도 현황·문제·원인·효과를 사실처럼 단정한 문장은 공고나 우리 쪽 자료에 근거가 있는지 하나씩 찾아본다), 같은 말 반복, 빠진 핵심(공고가 요구하는데 덱에 없는 것), 심사위원이 바로 물을 질문.
"""


PACK_CAP = 250_000


def _notice_attachments(run: Path) -> list[tuple[str, str]]:
    try:
        import our_info
        files = our_info.notice_files(run)
    except Exception:
        return []
    out = []
    for f in files:
        try:
            text, note = our_info.extract_text(f)
        except Exception as exc:
            text, note = "", f"글자를 뽑지 못했다({type(exc).__name__})"
        text = re.sub(r"\n{3,}", "\n\n", (text or "").encode("utf-8", "ignore").decode("utf-8").strip())
        out.append((f.name, text or f"(글자 없음 — {note or '그림 위주 파일'})"))
    return out


def build_prompt(run: Path) -> str:
    run = Path(run)
    import our_info
    atts = _notice_attachments(run)
    brief = our_info.brief_text(run, attachments=not atts)
    if not atts:
        atts = [(p.name, p.read_text(encoding="utf-8", errors="replace")) for p in sorted((run / "our_info" / "extracted").glob("공고_*.txt"))]
    ours = ""
    oi = run / "our_info"
    if (oi / "memo.md").is_file():
        ours += (oi / "memo.md").read_text(encoding="utf-8", errors="replace") + "\n"
    q, a = _read(oi / "questions.json") or {}, (_read(oi / "answers.json") or {}).get("answers") or {}
    for it in (q.get("questions") or []) if isinstance(q, dict) else []:
        if isinstance(it, dict) and a.get(it.get("id")):
            ours += f"- {it.get('ask')}: {a.get(it.get('id'))}\n"
    ours += "\n".join(our_info.eligibility.prompt_lines(run)) + "\n"
    for p in sorted((oi / "extracted").glob("자료_*.txt")):
        ours += f"\n### {p.stem[3:]}\n" + p.read_text(encoding="utf-8", errors="replace") + "\n"
    st = _read(run / "storyline.json") or {}
    slides = [{k: s.get(k) for k in ("n", "title", "message", "fields", "bullets", "notes") if s.get(k)}
              for s in st.get("slides") or [] if isinstance(s, dict)]
    notice = "".join(f"\n### 첨부: {name}\n{text}\n" for name, text in atts) or "(공고 첨부 없음)"
    text = ("# 제안 덱 검토 — 처음 보는 심사위원의 눈으로\n"
            "너는 이 덱을 처음 본다. 쓴 사람의 의도는 모른다. 아래 공고(전문)와 덱 내용만 보고, 심사에서 점수를 잃을 곳을 짚어라. "
            "칭찬은 쓰지 않는다. 파일을 고치거나 명령을 실행하지 말고 답만 하라.\n"
            "이 파일 하나에 필요한 것이 다 있다 — 공고문과 서식은 잘라 넣지 않았다(서식의 칸을 덱이 채웠는지도 본다).\n"
            + FORMAT +
            f"\n## 공고(요약)\n{brief}\n\n## 공고 첨부 전문(공고문·서식)\n{notice}\n"
            f"## 우리 쪽 자료(덱에 쓸 수 있는 사실 — 덱에 없는데 여기 있으면 「안 쓴 근거」로 짚어라)\n{ours or '(없음)'}\n\n"
            f"## 덱 내용(장마다)\n{json.dumps(slides, ensure_ascii=False, indent=1)}\n\n"
            "## 다시 — 답하는 꼴\n위 「답하는 꼴」의 JSON 하나만 답하라.\n")
    if len(text) > PACK_CAP:
        text = text[:PACK_CAP] + f"\n\n(⚠ 검토 파일이 {len(text):,}자라 {PACK_CAP:,}자에서 끊었다 — 뒤쪽은 보지 못했다고 답에 적어라)\n"
    return text


def parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("답에 JSON이 없다")
    try:
        doc = json.loads(m.group(0))
    except ValueError as exc:
        raise ValueError(f"JSON을 읽지 못했다: {exc}") from exc
    items = doc.get("items")
    if not isinstance(items, list):
        raise ValueError("items가 배열이 아니다")
    clean = []
    for it in items[:MAX_ITEMS]:
        if not isinstance(it, dict):
            continue
        row = {k: str(it.get(k) or "").strip() for k in ("n", "quote", "problem", "fix", "risk", "impact")}
        if row["problem"] and row["fix"]:
            clean.append(row)
    if not clean and not str(doc.get("ok_reason") or "").strip():
        raise ValueError("짚은 것도 없고 괜찮은 이유(ok_reason)도 없다")
    return {"items": clean, "ok_reason": str(doc.get("ok_reason") or "").strip()}


def save_result(run: Path, doc: dict, reviewer: str) -> dict:
    out = {"_note": "05 검토 의견 — 새 세션의 판단. 반영 여부는 사람이 review_picks.json에서 고른다.",
           "reviewer": reviewer, "at": _now(), **doc}
    _write(Path(run) / OUT_FILE, out)
    return out


def load_result(run: Path) -> "dict | None":
    d = _read(Path(run) / OUT_FILE)
    return d if isinstance(d, dict) and isinstance(d.get("items"), list) else None


PASTE_LINE = "첨부한 검토 파일(review)을 끝까지 읽고 그 안의 지시대로, 「답하는 꼴」의 JSON 하나만 답해 주세요."
PASTE_TAIL = ("\n\n---\n(이 파일은 제안서 작성 도구가 만든 검토 요청입니다. 위 「답하는 꼴」의 JSON 하나만 답해 주세요 — "
              "답을 그대로 복사해 도구 화면 「답 붙여넣기」 칸에 넣습니다.)\n")


def paste_prompt(run: Path) -> str:
    text = build_prompt(run) + PASTE_TAIL
    (Path(run) / PROMPT_FILE).write_text(text, encoding="utf-8")
    return text


def save_pasted(run: Path, answer: str, source: str = "") -> dict:
    return save_result(run, {**parse(answer), "model": (source or "").strip()[:60] or "붙여넣은 다른 AI"}, reviewer="paste")


def run_cli_review(run: Path) -> dict:
    s = load_setup()
    if not s:
        raise ValueError("검토 CLI가 연결돼 있지 않다")
    prompt = build_prompt(run)
    (Path(run) / PROMPT_FILE).write_text(prompt, encoding="utf-8")
    text = call_cli(s["cli"], s["exe"], prompt, model=s.get("model"), effort=s.get("effort"))
    if not text.strip():
        raise ValueError(f"{CLI_LABEL[s['cli']]}가 답하지 않았다 — " + (f"CLI 오류: {USED['error']}" if USED.get("error")
                         else "로그인·사용량·시간 초과·모델 이름을 확인"))
    return save_result(run, {**parse(text), "model": USED.get("model") or s.get("model") or "CLI 기본값",
                             "effort": USED.get("effort") or s.get("effort") or "CLI 기본값"}, reviewer=s["cli"])


def load_picks(run: Path) -> dict:
    d = _read(Path(run) / PICKS_FILE)
    return d.get("picks") if isinstance(d, dict) and isinstance(d.get("picks"), dict) else {}


def _slide_hashes(run: Path) -> dict:
    import hashlib
    st = _read(Path(run) / "storyline.json") or {}
    return {str(s.get("n")): hashlib.sha1(json.dumps(s, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:12]
            for s in st.get("slides") or [] if isinstance(s, dict)}


def _allowed_ns(items: list[dict]) -> list[str]:
    out = set()
    for it in items:
        for a, b in re.findall(r"(\d+)\s*(?:[~\-–]\s*(\d+))?", str(it.get("n") or "")):
            lo, hi = int(a), int(b or a)
            out.update(str(i) for i in range(lo, min(hi, lo + 30) + 1))
    return sorted(out, key=int)


def save_picks(run: Path, picks: dict) -> dict:
    clean = {str(k): v for k, v in (picks or {}).items() if v in ("apply", "ignore")}
    res = load_result(run) or {"items": []}
    chosen = [it for i, it in enumerate(res["items"]) if clean.get(str(i)) == "apply"]
    doc = {"_note": "사람 전속 기록 — 검토 의견마다 반영/무시. 에이전트는 반영만 고친다.", "picks": clean, "at": _now(),
           "snapshot": _slide_hashes(run), "allowed": _allowed_ns(chosen)}
    _write(Path(run) / PICKS_FILE, doc)
    return doc


def stray_changes(run: Path) -> list[str]:
    run = Path(run)
    d = _read(run / PICKS_FILE)
    st = run / "storyline.json"
    if not isinstance(d, dict) or not d.get("snapshot") or not st.is_file() or st.stat().st_mtime <= (run / PICKS_FILE).stat().st_mtime:
        return []
    before, now, allowed = d["snapshot"], _slide_hashes(run), set(d.get("allowed") or [])
    changed = {n for n in set(before) | set(now) if before.get(n) != now.get(n)}
    return sorted(changed - allowed, key=lambda x: int(x) if x.isdigit() else 999)


def apply_pending(run: Path) -> list[dict]:
    run = Path(run)
    pk, st = run / PICKS_FILE, run / "storyline.json"
    res = load_result(run)
    if not res or not pk.is_file() or not st.is_file() or st.stat().st_mtime > pk.stat().st_mtime:
        return []
    picks = load_picks(run)
    return [it for i, it in enumerate(res["items"]) if picks.get(str(i)) == "apply"]


def apply_why(items: list[dict]) -> str:
    lines = " / ".join(f"{x['n']}장: {x['fix']}" for x in items)
    return ("「에이전트 차례」 사람이 05 검토 의견 중 반영할 것을 골랐다 — " + lines +
            " · storyline.json을 고치고 go(고른 것만 고친다 — 검토 의견에 없는 장은 건드리지 않는다. 엔진이 반영 뒤 고른 장 밖이 바뀌었는지 본다). "
            "⚠ 지어내지 않는다: 수정안이 요구하는 사실(조사한 매장·가격, 설문 결과, 날짜·금액 등)이 우리 쪽 자료·공고·storyline에 없으면 "
            "만들지 말고 그 자리에 「(확인 필요)」를 남긴다 — 05에서 사람이 채운다. 있는 사실을 고쳐 쓰는 것만 한다.")


def next_step(run: Path, mode: str, rid: str, py: str) -> "dict | None":
    run = Path(run)
    by = load_choice(run)
    if by in ("cli", "session") and load_result(run) is None and (run / "storyline.json").is_file():
        if by == "cli" and mode != "secure":
            return {"kind": "command", "stage": "review_run",
                    "why": "사람이 05 검토를 「CLI로 새 세션 검토」로 골랐다 — 연결한 CLI가 덱을 처음 보는 눈으로 검토한다(1~3분, 그 CLI 사용량).",
                    "command": f"{py} go --run {rid}"}
        (run / PROMPT_FILE).write_text(build_prompt(run), encoding="utf-8")
        return {"kind": "llm", "for_stage": "review_run", "handoff": "secure" if mode == "secure" else "direct",
                "why": "「에이전트 차례」 사람이 05 검토를 「지금 대화 안에서」로 골랐다 — 쓴 의도는 잊고 처음 보는 심사위원으로 "
                       f"{run / PROMPT_FILE}대로 검토해 그 JSON을 {run / OUT_FILE}의 items·ok_reason으로 저장하고 go "
                       "(reviewer=session). 칭찬은 쓰지 말고 점수를 잃을 곳만, 최대 5개.",
                "command": f"{run / PROMPT_FILE} → {run / OUT_FILE} 저장 → go --run {rid}"}
    todo = apply_pending(run)
    if todo:
        return {"kind": "llm", "for_stage": "review_apply", "handoff": "secure" if mode == "secure" else "direct",
                "why": apply_why(todo), "command": f"{run / 'storyline.json'} 고침 → go --run {rid}"}
    return None
