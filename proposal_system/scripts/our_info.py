# -*- coding: utf-8 -*-
from __future__ import annotations

import base64
import datetime as dt
import json
import re
import zipfile
from pathlib import Path
from typing import Any

DIRNAME = "our_info"
FILES = "files"
CONTENT = "content_refs"
MEMO = "memo.md"
EXTRACTED = "extracted"
PROMPT = "questions_prompt.md"
QUESTIONS = "questions.json"
ANSWERS = "answers.json"
MAX_UPLOAD = 30 * 1024 * 1024
UPLOAD_EXT = {".pdf", ".hwp", ".hwpx", ".docx", ".pptx", ".xlsx", ".txt", ".md", ".csv", ".png", ".jpg", ".jpeg"}
PER_FILE_CHARS = 12000
TOTAL_CHARS = 60000
NOTICE_CHARS = 120000
MAX_QUESTIONS = 15
PRIORITIES = ("필수", "권장")
REPO_ROOT = Path(__file__).resolve().parents[2]


import eligibility
import scene
import talk


class OurInfoError(ValueError):
    pass


def root(run: Path) -> Path:
    return Path(run) / DIRNAME


def files_dir(run: Path, kind: str = "own") -> Path:
    return root(run) / (CONTENT if kind == "content" else FILES)


def list_files(run: Path, kind: str = "own") -> list[Path]:
    d = files_dir(run, kind)
    return sorted(p for p in d.iterdir() if p.is_file()) if d.is_dir() else []


def list_content(run: Path) -> list[Path]:
    return list_files(run, "content")


def _safe_name(name: str) -> str:
    base = Path(str(name or "")).name.strip()
    base = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", base)
    if not base or base.startswith("."):
        raise OurInfoError("파일 이름이 비었습니다")
    if Path(base).suffix.lower() not in UPLOAD_EXT:
        raise OurInfoError(f"이 형식은 받지 않습니다({Path(base).suffix or '확장자 없음'}) — "
                           + ", ".join(sorted(UPLOAD_EXT)))
    return base[:120]


def save_upload(run: Path, name: str, data_b64: str, kind: str = "own") -> Path:
    try:
        raw = base64.b64decode(str(data_b64 or "").split(",", 1)[-1], validate=False)
    except (ValueError, TypeError) as exc:
        raise OurInfoError("파일 내용을 읽지 못했습니다") from exc
    if not raw:
        raise OurInfoError("빈 파일입니다")
    if len(raw) > MAX_UPLOAD:
        raise OurInfoError(f"파일이 너무 큽니다(최대 {MAX_UPLOAD // 1024 // 1024}MB)")
    d = files_dir(run, kind)
    d.mkdir(parents=True, exist_ok=True)
    out = d / _safe_name(name)
    out.write_bytes(raw)
    return out


def drop_file(run: Path, name: str, kind: str = "own") -> bool:
    p = files_dir(run, kind) / Path(str(name or "")).name
    if p.is_file() and p.parent == files_dir(run, kind):
        p.unlink()
        return True
    return False


def load_memo(run: Path) -> str:
    p = root(run) / MEMO
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def save_memo(run: Path, text: str) -> None:
    root(run).mkdir(parents=True, exist_ok=True)
    (root(run) / MEMO).write_text(str(text or "")[:20000], encoding="utf-8")


def _zip_xml_text(path: Path, members: str) -> str:
    out = []
    with zipfile.ZipFile(path) as z:
        for n in sorted(z.namelist()):
            if re.match(members, n):
                x = z.read(n).decode("utf-8", "ignore")
                x = re.sub(r"</(w:p|a:p|hp:p|p)>", "\n", x)
                out.append(re.sub(r"<[^>]+>", "", x))
    return "\n".join(out)


def _magic(path: Path) -> str:
    try:
        head = Path(path).read_bytes()[:8]
    except OSError:
        return ""
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if head.startswith(b"%PDF"):
        return "pdf"
    return ""


def _hwp_mod():
    import importlib.util
    hp = REPO_ROOT / "proposal_system" / "vendor" / "proposal_core" / "hwp_parser.py"
    spec = importlib.util.spec_from_file_location("_hwp_parser", hp)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def is_locked(path: Path) -> bool:
    return _magic(path) == "ole" and path.suffix.lower() in (".hwp", ".hwpx", "") and not _hwp_body(path)[0]


def _hwp_body(path: Path) -> tuple[str, bool]:
    try:
        import olefile
        with olefile.OleFileIO(str(path)) as ole:
            handed = bool(ole.openstream("FileHeader").read()[36] & 4)
        return (_hwp_mod().extract_text(str(path)) or "").strip(), handed
    except Exception:
        return "", False


def notice_copy(run: Path) -> str:
    try:
        return (Path(run) / NOTICE_COPY).read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""


def _hwp_ole(path: Path) -> tuple[str, str]:
    text, handed = _hwp_body(path)
    if text:
        return text, "배포용(복사 제한) 문서에서 글자만 읽었다 — 끝까지 읽었다" if handed else ""
    try:
        import olefile
        with olefile.OleFileIO(str(path)) as ole:
            if ole.exists("PrvText"):
                prv = ole.openstream("PrvText").read().decode("utf-16-le", "ignore")
                if prv.strip():
                    return prv, ("잠긴 HWP라 앞부분 미리보기 글자만 뽑았다 — 심사 기준·배점 같은 뒷부분이 빠졌을 수 있다. "
                                 f"파일을 열어도 본문은 나오지 않는다. 공고 원문의 「바로보기」를 보고 run 폴더 `{NOTICE_COPY}`에 옮긴다")
    except Exception:
        pass
    return "", "HWP 글자를 뽑지 못했다(잠긴 문서일 수 있다) — 세션이 원본을 직접 연다"


_INNER_OK = {".pdf", ".hwp", ".hwpx", ".docx", ".pptx", ".xlsx", ".txt", ".md", ".csv"}


def _zip_members(path: Path) -> tuple[str, str]:
    import tempfile
    parts, notes = [], []
    with zipfile.ZipFile(path) as z, tempfile.TemporaryDirectory() as tmp:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if not (info.flag_bits & 0x800):
                try:
                    name = name.encode("cp437").decode("cp949")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
            ext = Path(name).suffix.lower()
            if ext not in _INNER_OK:
                continue
            out = Path(tmp) / f"m{len(parts) + len(notes)}{ext}"
            out.write_bytes(z.read(info))
            t, n = extract_text(out)
            if t.strip():
                parts.append(f"=== {name} ===\n{t.strip()}")
            if n:
                notes.append(f"{name}: {n}")
    note = "; ".join(notes)
    if not parts:
        return "", note or "zip 안에 글자를 뽑을 문서가 없다"
    return "\n\n".join(parts), note


def extract_text(path: Path) -> tuple[str, str]:
    ext = path.suffix.lower()
    magic = _magic(path)
    if magic == "ole" and ext in (".hwp", ".hwpx", ""):
        return _hwp_ole(path)
    if magic == "zip" and ext in (".zip", ""):
        try:
            return _zip_members(path)
        except Exception as exc:
            return "", f"zip을 풀지 못했다({type(exc).__name__}) — 세션이 원본을 직접 연다"
    try:
        if ext in (".txt", ".md", ".csv"):
            return path.read_text(encoding="utf-8", errors="replace"), ""
        if ext == ".docx":
            return _zip_xml_text(path, r"word/document\.xml$"), ""
        if ext == ".pptx":
            return _zip_xml_text(path, r"ppt/slides/slide\d+\.xml$"), ""
        if ext == ".xlsx":
            return _zip_xml_text(path, r"xl/sharedStrings\.xml$"), ""
        if ext in (".hwp", ".hwpx"):
            if magic == "ole":
                return _hwp_ole(path)
            return _hwp_mod().extract_any(str(path)), ""
        if ext == ".pdf":
            import fitz
            with fitz.open(str(path)) as doc:
                return "\n".join(pg.get_text() for pg in doc), ""
        if ext in (".png", ".jpg", ".jpeg"):
            return "", "그림 파일 — 글자를 뽑지 않았다(세션이 직접 열어 본다)"
    except ImportError as exc:
        return "", f"글자를 뽑는 도구가 없다({exc.name}) — 세션이 원본을 직접 연다"
    except Exception as exc:
        return "", f"글자를 뽑지 못했다({type(exc).__name__}) — 세션이 원본을 직접 연다"
    return "", "모르는 형식"


NOTICE_COPY = "공고문_옮김.md"


def _rel(p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(REPO_ROOT).as_posix()
    except ValueError:
        return Path(p).as_posix()


def notice_files(run: Path) -> list[Path]:
    brief = Path(run) / "brief.md"
    if not brief.is_file():
        return []
    out = []
    for line in brief.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^- (proposal_system/\S.*)$", line.strip())
        if m:
            p = REPO_ROOT / m.group(1).strip()
            if p.is_file():
                out.append(p)
    return out


BRIEF_TEXT_HEAD = "## 시작 자료에서 뽑은 글자"


def brief_text(run: Path, *, attachments: bool = True) -> str:
    p = Path(run) / "brief.md"
    if not p.is_file():
        return ""
    text = p.read_text(encoding="utf-8", errors="replace")
    i = text.find("\n" + BRIEF_TEXT_HEAD)
    files = notice_files(run) if i >= 0 else []
    if not files:
        return text
    got = [(f, _clean_text(extract_text(f)[0])) for f in files]
    if not all(t for _, t in got):
        return text
    head = text[:i].rstrip() + "\n"
    if not attachments:
        return head
    return head + f"\n{BRIEF_TEXT_HEAD}\n\n" + "\n\n".join(f"### {f.name}\n\n{t}" for f, t in got) + "\n"


def _clean_text(text: "str | None") -> str:
    return re.sub(r"\n{3,}", "\n\n", (text or "").encode("utf-8", "ignore").decode("utf-8").strip())


def _extract_all(run: Path, paths: list[Path], tag: str) -> list[dict[str, Any]]:
    ex = root(run) / EXTRACTED
    ex.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in paths:
        text, note = extract_text(p)
        text = _clean_text(text)
        saved = None
        if text:
            saved = ex / f"{tag}_{p.stem[:60]}.txt"
            saved.write_text(text, encoding="utf-8")
        rows.append({"path": p, "text": text, "note": note, "saved": saved})
    return rows


def _excerpts(rows: list[dict[str, Any]], budget: int, per_file: int = PER_FILE_CHARS) -> tuple[str, int]:
    parts = []
    for r in rows:
        head = f"### {r['path'].name}  (원본: {_rel(r['path'])}"
        head += f" · 뽑은 글자: {_rel(r['saved'])})" if r["saved"] else ")"
        if r["note"]:
            head += f"\n({r['note']})"
        body = r["text"][:min(per_file, max(budget, 0))]
        budget -= len(body)
        cut = "\n(…길어서 여기까지 — 나머지는 뽑은 글자 파일에서)" if len(body) < len(r["text"]) else ""
        parts.append(f"{head}\n\n{body}{cut}" if body else head)
    return "\n\n".join(parts), budget


QUESTIONS_SCHEMA = """{
  "form_outline": [ {"title": "공고가 정한 작성 목차의 절 이름(번호 포함, 예: Ⅱ-5 시설·장비 보유 현황 및 확충계획)",
                     "note": "양식이 그 절에 요구하는 것(선택)", "strategy": true} ],
  "criteria": [ {"name": "평가 항목 이름", "points": 20, "section": "답하는 작성 목차의 절 이름(없으면 빈 글)", "paper": false} ],
@@ELIG@@
@@TALK@@
  "covered": [ {"what": "자료로 이미 알 수 있는 것(한 줄)", "from": "어느 파일/메모에서"} ],
  "questions": [
    {"id": "q1", "ask": "사람에게 물을 질문(한 문장, 답하기 쉽게)",
     "why": "이 공고의 어느 항목(평가 항목·제출 양식·자격 요건)에 쓰이는지",
     "hint": "답 예시나 형식(선택)", "priority": "필수|권장"}
  ]
}"""


def build_prompt(run: Path, source_text: str) -> Path:
    run = Path(run)
    up = _extract_all(run, list_files(run), "자료")
    cr = _extract_all(run, list_content(run), "내용레퍼런스")
    nf = _extract_all(run, notice_files(run), "공고")
    notice_part, _ = _excerpts(nf, NOTICE_CHARS, NOTICE_CHARS)
    own_part, _ = _excerpts(up, TOTAL_CHARS)
    memo = load_memo(run).strip()
    locked, copied = [p for p in notice_files(run) if is_locked(p)], notice_copy(run)
    lines = [
        "# 우리 쪽 질문 만들기",
        "",
        "이 공고에 낼 제안서(또는 신청서·발표 덱)를 쓰려면, 공고문에 없는 **우리 쪽 정보**가 필요하다.",
        "사람이 올린 자료와 메모를 먼저 읽고, 그걸로 알 수 있는 것은 `covered`에 적는다.",
        f"그래도 **이 공고를 쓰는 데 모자란 것만** `questions`로 묻는다(많아야 {MAX_QUESTIONS}개, 중요한 것부터).",
        "",
        "## 규칙",
        "- 공고의 평가 항목·제출 양식·지원 자격에서 출발한다. 각 질문의 `why`에 어느 항목 때문인지 적는다.",
        "- 자료나 메모에 이미 답이 있는 것은 묻지 않는다. 일반론(회사 비전 등)보다 이 공고에 꼭 필요한 사실(실적·인력·수치·일정·예산·아이디어)을 묻는다.",
        "- 질문은 사람이 바로 답할 수 있게 하나씩, 짧게. 여러 개를 한 질문에 묶지 않는다.",
        "- `priority`: 없으면 쓸 수 없는 것 = 필수, 있으면 더 좋아지는 것 = 권장.",
        "- 자료를 지어내지 않는다. 모르면 묻는다.",
        "- `criteria`: 공고의 평가 항목을 배점과 함께 옮기고, 답하는 작성 목차의 절 이름을 `section`에 적는다. 답하는 절이 없으면 빈 글로 둔다 — "
        "04에서 사람에게 「답하는 슬라이드가 없는 평가 항목」으로 보인다. 평가 항목이 없으면 `[]`. "
        "발표가 아니라 서류·계산으로 점수를 매기는 항목(정량 평가, 입찰가격)은 `\"paper\": true`.",
        eligibility.RULE,
        talk.RULE,
        scene.RULE,
        "- `form_outline`: 공고(첨부 포함)가 사업계획서·신청서의 **작성 목차(양식)**를 정해 두었으면 그 절을 순서대로 옮긴다 "
        "(표지·개인정보 동의서 같은 서식 칸은 빼고, 내용을 써야 하는 절만). 덱의 골격이 이 목차를 따른다. "
        "핵심 전략을 펼칠 절 하나에 `\"strategy\": true`. 정해진 목차가 없으면 빈 배열 `[]`.",
        f"- 답은 사람이 run 화면에서 한다 — `{ANSWERS}`를 쓰지 말고, 질문에 대신 답하지 않는다.",
        f"- 결과는 JSON 하나로 `{_rel(root(run) / QUESTIONS)}` 에 저장하고 `go`를 친다.",
        "",
        "## 형식",
        "```json",
        QUESTIONS_SCHEMA.replace("@@ELIG@@", eligibility.SCHEMA).replace("@@TALK@@", talk.SCHEMA + "\n" + scene.SCHEMA),
        "```",
        "",
        *([f"## 먼저 할 일 — 잠긴 공고문 옮기기", "",
           f"{', '.join(p.name for p in locked)}은(는) 잠긴 문서라 아래에 앞부분만 실렸다. 브리프의 원문 링크를 브라우저로 열어 「바로보기」(쪽 그림)를 보고 "
           f"빠진 부분(배점, 마감 시각, 제출 서류, 심사 일정, 유의사항)을 `{_rel(run / NOTICE_COPY)}`에 옮긴 뒤 질문을 만든다. "
           "바로보기가 열리지 않으면 무엇을 못 읽었는지 필수 질문으로 사람에게 묻는다.", ""] if locked and not copied else []),
        "## 공고(브리프·분석)",
        "",
        source_text.strip() or "(공고 원문이 없다 — 입력 참조를 세션이 직접 연다)",
        "",
    ]
    if copied:
        lines += [f"## 공고문(원문 「바로보기」에서 옮김 — {NOTICE_COPY})", "", copied[:TOTAL_CHARS // 2], ""]
    if notice_part:
        lines += ["## 공고 첨부(뽑은 글자)", "", notice_part, ""]
    lines += ["## 사람이 올린 우리 쪽 자료", "", own_part or "(올린 파일 없음)", ""]
    if cr:
        content_part, _ = _excerpts(cr, TOTAL_CHARS // 3)
        lines += ["## 내용 레퍼런스(사람이 「이렇게 쓰고 싶다」고 올린 문서 — 우리 쪽 사실이 아니다)", "",
                  "글 짜임·목차·문체의 본보기다. 여기 적힌 회사·수치·실적을 우리 쪽 정보로 `covered`에 넣지 않는다. "
                  "공고가 정한 작성 목차가 없을 때만 `form_outline`을 이 문서의 절 순서에서 빌려 와도 된다.", "",
                  content_part, ""]
    lines += ["## 사람의 메모", "", memo or "(메모 없음)", ""]
    out = root(run) / PROMPT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def load_questions(run: Path) -> dict[str, Any] | None:
    p = root(run) / QUESTIONS
    if not p.is_file():
        return None
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {"_invalid": "JSON으로 읽히지 않는다"}
    return doc if isinstance(doc, dict) else {"_invalid": "맨 바깥이 객체가 아니다"}


def validate(doc: dict[str, Any] | None) -> list[str]:
    if doc is None:
        return ["questions.json이 없다"]
    if doc.get("_invalid"):
        return [doc["_invalid"]]
    errs = []
    qs = doc.get("questions")
    if not isinstance(qs, list):
        return ["questions가 목록이 아니다"]
    if len(qs) > MAX_QUESTIONS:
        errs.append(f"질문이 {len(qs)}개 — 많아야 {MAX_QUESTIONS}개(중요한 것만)")
    seen = set()
    for i, q in enumerate(qs, 1):
        if not isinstance(q, dict) or not str(q.get("ask") or "").strip():
            errs.append(f"{i}번째 질문에 ask가 없다")
            continue
        qid = str(q.get("id") or "").strip()
        if not qid or qid in seen:
            errs.append(f"{i}번째 질문의 id가 비었거나 겹친다")
        seen.add(qid)
        if not str(q.get("why") or "").strip():
            errs.append(f"{qid or i}: why(어느 공고 항목 때문인지)가 없다")
        if q.get("priority") not in PRIORITIES:
            errs.append(f"{qid or i}: priority는 필수|권장")
    if not isinstance(doc.get("covered", []), list):
        errs.append("covered가 목록이 아니다")
    fo = doc.get("form_outline", [])
    if not isinstance(fo, list) or any(not isinstance(f, dict) or not str(f.get("title") or "").strip() for f in fo):
        errs.append("form_outline은 {title, note?, strategy?} 목록이어야 한다(없으면 [])")
    cr = doc.get("criteria", [])
    if not isinstance(cr, list) or any(not isinstance(c, dict) or not str(c.get("name") or "").strip() for c in cr):
        errs.append("criteria는 {name, points?, section?} 목록이어야 한다(없으면 [])")
    if not errs:
        errs += eligibility.problems(doc) + talk.problems(doc) + scene.problems(doc)
    return errs


def _asked(run: Path, mark: str) -> bool:
    try:
        return mark in (root(run) / PROMPT).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def asked_problems(run: Path, doc: dict) -> list[str]:
    return (eligibility.problems(doc, _asked(run, eligibility.MARK)) + talk.problems(doc, asked_talk(run))
            + scene.problems(doc, asked_scene(run), _asked(run, scene.REPEAT_MARK)))


def asked_scene(run: Path) -> bool:
    return _asked(run, scene.MARK)


def asked_talk(run: Path) -> bool:
    return _asked(run, talk.MARK)


def form_outline(run: Path) -> list[dict[str, Any]] | None:
    doc = load_questions(run)
    if doc is None or validate(doc):
        return None
    fo = [f for f in doc.get("form_outline") or [] if isinstance(f, dict) and str(f.get("title") or "").strip()]
    return fo if len(fo) >= 3 else None


def uncovered_criteria(run: Path) -> list[dict[str, Any]]:
    doc = load_questions(run)
    if doc is None or validate(doc) or not form_outline(run) or talk.kind(run) == "talk":
        return []
    return [{"name": str(c["name"]).strip(), "points": c.get("points")} for c in doc.get("criteria") or [] if not str(c.get("section") or "").strip()]


def load_answers(run: Path) -> dict[str, str]:
    p = root(run) / ANSWERS
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in (d.get("answers") or {}).items()} if isinstance(d, dict) else {}


def save_answers(run: Path, answers: dict[str, Any], elig: "dict | None" = None) -> dict[str, str]:
    doc = load_questions(run)
    if validate(doc):
        raise OurInfoError("질문이 아직 없습니다")
    ids = {str(q.get("id")) for q in doc["questions"]}
    clean = {str(k): str(v or "").strip()[:4000] for k, v in (answers or {}).items() if str(k) in ids}
    clean = {k: v for k, v in clean.items() if v}
    if elig is None:
        try:
            elig = json.loads((root(run) / ANSWERS).read_text(encoding="utf-8")).get("eligibility")
        except (OSError, ValueError, AttributeError):
            elig = None
    mine = eligibility.clean_answers(doc, elig)
    (root(run) / ANSWERS).write_text(json.dumps(
        {"answers": clean, **({"eligibility": mine} if mine else {}), "at": dt.datetime.now().isoformat(timespec="seconds")},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return clean


def applies(run: Path, stages: dict[str, Any]) -> bool:
    run = Path(run)
    if root(run).is_dir():
        return True
    return "message_map_bundle" not in stages and not (run / "message_map.json").is_file()


def view(run: Path) -> dict[str, Any]:
    doc = load_questions(run)
    errs = validate(doc) if doc is not None else []
    ans = load_answers(run)
    qs = [] if (doc is None or errs) else [
        {"id": str(q.get("id")), "ask": q.get("ask"), "why": q.get("why") or "", "hint": q.get("hint") or "",
         "priority": q.get("priority"), "answer": ans.get(str(q.get("id")), "")} for q in doc["questions"]]
    return {
        "files": [{"name": p.name, "size": p.stat().st_size} for p in list_files(run)],
        "content_files": [{"name": p.name, "size": p.stat().st_size} for p in list_content(run)],
        "memo": load_memo(run),
        "covered": [] if (doc is None or errs) else [c for c in doc.get("covered") or [] if isinstance(c, dict)],
        "form_outline": [] if (doc is None or errs) else [
            {"title": str(f.get("title")), "strategy": f.get("strategy") is True}
            for f in doc.get("form_outline") or [] if isinstance(f, dict) and f.get("title")],
        "talk": None if (doc is None or errs) else talk.view(run),
        "eligibility": eligibility.view(run),
        "questions": qs,
        "answered": sum(1 for q in qs if q["answer"]),
        "invalid": errs if doc is not None else [],
        "accept": sorted(UPLOAD_EXT),
    }


def prompt_block(run: Path) -> str | None:
    run = Path(run)
    if not root(run).is_dir():
        return None
    files = list_files(run)
    memo = load_memo(run).strip()
    doc = load_questions(run)
    ok = doc is not None and not validate(doc)
    ans = load_answers(run)
    lines = ["# 입력: 우리 쪽 자료와 답변(사람이 준 것 — 이 밖의 우리 쪽 사실은 지어내지 말 것)"]
    if files:
        lines.append("## 올린 자료(원본은 세션이 직접 연다)")
        ex = root(run) / EXTRACTED
        for p in files:
            t = ex / f"자료_{p.stem[:60]}.txt"
            lines.append(f"- {_rel(p)}" + (f" (뽑은 글자: {_rel(t)})" if t.is_file() else ""))
    content = list_content(run)
    if content:
        lines.append(content_block(run).rstrip())
    if memo:
        lines += ["## 메모", memo]
    lines += eligibility.prompt_lines(run)
    form = form_outline(run)
    spoken = talk.prompt_lines(run)
    lines += spoken
    if form:
        lines.append("## 공고가 정한 작성 목차(제안서용 — 내용을 찾을 때만 참고)" if spoken else "## 공고가 정한 작성 목차(절마다 슬라이드가 하나씩 생긴다)")
        lines += [f"- {f['title']}" for f in form]
    copied = notice_copy(run)
    if copied:
        lines += [f"## 공고문(원문 「바로보기」에서 옮김 — {NOTICE_COPY})", copied[:TOTAL_CHARS // 2]]
    if ok and doc.get("covered"):
        lines.append("## 자료로 이미 알 수 있는 것")
        lines += [f"- {c.get('what')} ({c.get('from') or '-'})" for c in doc["covered"] if isinstance(c, dict)]
    if ok and doc.get("questions"):
        lines.append("## 문답 (빈 답 = 확인 필요 — 본문에 지어내지 말고 flag로 남길 것)")
        for q in doc["questions"]:
            a = ans.get(str(q.get("id")), "")
            lines.append(f"- Q[{q.get('priority')}] {q.get('ask')}  → " + (a if a else "(답 없음 — 확인 필요)"))
    return "\n".join(lines) if len(lines) > 1 else None


def content_block(run: Path) -> str:
    run = Path(run)
    files = list_content(run)
    if not files:
        return ""
    ex = root(run) / EXTRACTED
    lines = ["## 내용 레퍼런스 — 사람이 「이렇게 쓰고 싶다」고 올린 문서(본보기, 우리 쪽 사실 아님)"]
    for p in files:
        t = ex / f"내용레퍼런스_{p.stem[:60]}.txt"
        lines.append(f"- {_rel(p)}" + (f" (뽑은 글자: {_rel(t)})" if t.is_file() else ""))
    lines += ["- **따를 것**: 글 짜임(절 순서·논리 흐름) · 목차 짜는 법 · 문체(어미·문장 호흡·용어 수준) · 한 장에 담는 양과 요지 쓰는 법.",
              "- **가져오지 말 것**: 그 문서의 회사·사업·수치·실적·고유명사·문장 그대로. 우리 쪽 사실은 위 자료와 문답에서만 온다.",
              "- 공고가 정한 작성 목차가 있으면 그것이 먼저다 — 내용 레퍼런스는 그 안에서 쓰는 방식을 빌린다.",
              ""]
    return "\n".join(lines)
