# -*- coding: utf-8 -*-

from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
LEDGER_NAME = "knowledge_ledger.json"
OVERLAY_NAME = "지식_지시.md"
LEDGER_VIEW_NAME = "지식_사용.md"


STAGES = ("research", "message_map", "storyline", "wireframe", "master_design", "imagedeck_review")

STAGE_LABEL: dict[str, str] = {
    "research": "발주처 조사",
    "message_map": "메시지맵(기획 입구)",
    "storyline": "스토리라인",
    "wireframe": "뼈대(와이어프레임)",
    "master_design": "마스터 디자인 시안",
    "imagedeck_review": "이미지 장표 검수(산출 출구)",
}


STAGE_GATE: dict[str, str] = {
    "research": "decision",
    "message_map": "decision",
    "storyline": "decision",
    "wireframe": "wireframe_review",
    "master_design": "theme_confirm",
    "imagedeck_review": "imagedeck_ack",
}


STAGE_FOLDER_KEY: dict[str, str] = {
    "research": "03",
    "message_map": "05",
    "storyline": "05",
    "wireframe": "06",
    "master_design": "07",
    "imagedeck_review": "11",
}


def _pipeline_config_path() -> Path:
    return Path(__file__).resolve().parents[1] / "config" / "pipeline.config.json"


def load_stage_table(config: dict[str, Any] | None = None) -> dict[str, Any]:
    if config is not None:
        return dict(config.get("knowledge_stages") or {})
    try:
        raw = json.loads(_pipeline_config_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return dict(raw.get("knowledge_stages") or {})


def stage_config(stage: str, table: dict[str, Any] | None = None) -> dict[str, Any]:
    table = table if table is not None else load_stage_table()
    entry = table.get(stage) or {}
    return {
        "pull": [str(f) for f in (entry.get("pull") or []) if str(f).strip()],
        "web_search": bool(entry.get("web_search")),
    }


def pull_folders(stage: str, table: dict[str, Any] | None = None) -> list[str]:
    return stage_config(stage, table)["pull"]


def web_allowed(stage: str, table: dict[str, Any] | None = None) -> bool:
    return stage_config(stage, table)["web_search"]


_OVERLAY_HEADER = (
    "> ✍️ 사람 편집물 — 최초 1회만 발급된다. 이후 이 파일은 시스템이 다시 쓰지 않는다"
    "(자유롭게 채워도 유실되지 않음 — journey_folders.py의 회의록_메모.md와 같은 계열).\n\n"
)


def _overlay_template(stage: str) -> str:
    label = STAGE_LABEL.get(stage, stage)
    return (
        _OVERLAY_HEADER
        + f"# 지식 지시 — {label}\n\n"
        "다음 번들/핸드오프 생성 시 이 내용이 프롬프트에 '사용자 지식 지시' 절로 동봉된다.\n\n"
        "## [추가로 참고]\n(추가로 조회했으면 하는 지식 카드·주제를 한 줄씩 적어라. 없으면 비워둔다.)\n\n"
        "## [제외]\n(이번엔 참고하지 않았으면 하는 카드·주제. 없으면 비워둔다.)\n\n"
        "## [일회성 자료]\n(URL·파일 경로·자유 텍스트 — 이번 단계 한정 참고 자료. 없으면 비워둔다.)\n"
    )


def _stage_folder(run: "str | Path", stage: str) -> Path | None:
    key = STAGE_FOLDER_KEY.get(stage)
    if key is None:
        return None
    import journey_folders

    return journey_folders.folder_path(Path(run), key)


def overlay_path(run: "str | Path", stage: str) -> Path | None:
    folder = _stage_folder(run, stage)
    return None if folder is None else folder / OVERLAY_NAME


def ensure_overlay(run: "str | Path", stage: str) -> Path | None:
    path = overlay_path(run, stage)
    if path is None or not path.parent.is_dir():
        return None
    if path.is_file():
        return path
    path.write_text(_overlay_template(stage), encoding="utf-8")
    return path


_OVERLAY_SECTION_RE = None


def read_overlay(run: "str | Path", stage: str) -> dict[str, list[str]] | None:
    import re

    path = overlay_path(run, stage)
    if path is None or not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    sections = {"추가로 참고": [], "제외": [], "일회성 자료": []}
    pattern = re.compile(r"^##\s*\[(추가로 참고|제외|일회성 자료)\]\s*$", re.MULTILINE)
    matches = list(pattern.finditer(text))
    for i, m in enumerate(matches):
        name = m.group(1)
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        body = text[start:end]
        lines: list[str] = []
        for raw_line in body.splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("(") and line.endswith(")"):
                continue
            line = line.lstrip("-•").strip()
            if line:
                lines.append(line)
        sections[name] = lines
    return sections


def overlay_prompt_block(run: "str | Path", stage: str) -> str:
    ensure_overlay(run, stage)
    sections = read_overlay(run, stage)
    lines = ["[사용자 지식 지시 — 사람 편집물, R6 오버레이 문법]"]
    path = overlay_path(run, stage)
    if sections is None:
        lines.append(f"(아직 지시 파일이 없다 — {path if path else '(이 단계는 journey 폴더가 없음)'})")
        return "\n".join(lines)
    any_content = any(sections.values())
    if not any_content:
        lines.append(f"(사용자 지시 없음 — 필요하면 {path}를 채워라. 기본대로 진행한다.)")
        return "\n".join(lines)
    if sections["추가로 참고"]:
        lines.append("- 추가로 참고: " + "; ".join(sections["추가로 참고"]))
    if sections["제외"]:
        lines.append("- 제외(참고하지 말 것): " + "; ".join(sections["제외"]))
    if sections["일회성 자료"]:
        lines.append("- 일회성 자료: " + "; ".join(sections["일회성 자료"]))
    return "\n".join(lines)


def local_dir() -> "Path | None":
    try:
        cfg = json.loads(_pipeline_config_path().read_text(encoding="utf-8"))
        raw = str((cfg.get("knowledge") or {}).get("pull_knowledge_dir") or "").strip()
    except (OSError, ValueError, AttributeError):
        return None
    if not raw:
        return None
    p = Path(raw).expanduser()
    p = (p if p.is_absolute() else _pipeline_config_path().parents[1] / p).resolve()
    return p if p.is_dir() else None


def _claim(p: Path) -> str:
    try:
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    m = re.search(r"^claim:\s*(.+)$", text, re.M)
    if not m:
        body = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)
        m = re.search(r"^#*\s*(\S.+)$", body, re.M)
    if not m:
        return ""
    c = m[1].strip()
    if len(c) > 1 and c[0] == c[-1] and c[0] in "\"'":
        c = c[1:-1]
    return c[:90]


def local_cards(folders: list[str], root: Path) -> list[tuple[str, str]]:
    out: dict[str, str] = {}
    for f in folders:
        d = root / f
        for p in sorted(d.rglob("*.md")) if d.is_dir() else []:
            if p.name.lower() != "readme.md" and not p.name.startswith("_"):
                out.setdefault(p.relative_to(root).as_posix(), _claim(p))
    return list(out.items())


_LOCAL_MAX = 60


def _local_pull_lines(stage: str, folders: list[str], root: Path) -> list[str]:
    cards = local_cards(folders, root)
    lines = [f"[지식 카드 — {STAGE_LABEL.get(stage, stage)} 단계]",
             f"지식 카드는 이 저장소의 `{root.name}/` 폴더에 있다."]
    if not cards:
        lines.append("이 단계에 쓸 카드가 아직 없다 — 찾아다니지 말고 카드 없이 진행하고, `knowledge_used.cards`는 빈 배열로 둔다.")
        return lines
    lines.append("아래에서 이번 내용에 맞는 카드만 골라 파일을 열어 읽고 반영한다(전부 읽지 않는다). "
                 "반영한 카드는 파일 이름(.md 빼고)을 `knowledge_used.cards`에 적는다:")
    lines += [f"- `{root.name}/{rel}`" + (f" — {c}" if c else "") for rel, c in cards[:_LOCAL_MAX]]
    if len(cards) > _LOCAL_MAX:
        lines.append(f"- …외 {len(cards) - _LOCAL_MAX}장 — 같은 폴더에서 파일 이름으로 찾는다")
    if stage == "wireframe":
        lines.append("- 배치를 정하는 단계다 — `디자인지식/테마/`(색·글꼴) 카드는 여기서 쓰지 않는다.")
    return lines


def pull_instruction_block(run: "str | Path", stage: str, profile: "str | None",
                            table: dict[str, Any] | None = None) -> "str | None":
    if profile == "express":
        return None
    folders = pull_folders(stage, table)


    root = local_dir()
    if root is not None:
        lines, folders = _local_pull_lines(stage, folders, root), []
    else:
        lines = [f"[지식 pull — {STAGE_LABEL.get(stage, stage)} 단계, config 표 소비]",
             "지식 카드를 능동 조회(폴더 검색)해 반영하라(자동 주입이 아니다 "
             "— 세션이 직접 검색해 당겨오는 pull 프로토콜, 경로 하드코딩 없음):"]
    if folders:
        lines.append("이 단계의 1차 검색 범위(여기서 시작하라):")
        for f in folders:
            lines.append(f"- `pull-knowledge/{f}/`")
        lines.append("- **열람은 자유다**: 필요하면 지식 폴더 전체 검색·카드의 [[관련]] 링크 추적·"
                     "의미 검색까지 써도 된다. 단 **산출에 반영한 카드는 출처 폴더가 어디든 전부 "
                     "knowledge_used.cards에 기록하라** — 1차 범위 밖 카드는 원장이 표기해 감사된다. "
                     "적용 규율은 별개다(예: 형태 단계 산출물에 색 결정값 금지 — 읽는 건 자유, 새는 건 금지).")
    elif root is None:
        lines.append("(이 단계에는 설정된 pull 폴더가 없다 — config knowledge_stages 참고)")
    if web_allowed(stage, table):


        lines.append("- 웹 검색이 허용된 단계다(config web_search=true). **무단 수행 금지** — "
                     "산출 품질에 도움이 될 실측·사례·최신 정보가 있으면 먼저 **사용자에게 웹 조사를 "
                     "추천하라**(무엇을 왜 찾을지 1줄). 동의 후 수행하고 knowledge_used.web에 "
                     "출처·용도를 기록하라(웹 사용 시 관문이 자동으로 서서 사람이 출처를 확인한다).")
    else:
        lines.append("- 이 단계는 웹 검색이 허용되지 않는다(config web_search=false) — "
                      "웹 자료를 썼다면 knowledge_used.web을 채우지 말고 지식 카드로 대체하라.")

    lines.append("- **카드는 참고하는 선택지다** — 이번 내용에 도움이 되는 부분만 쓴다. 사람이 고른 것이나 이 지시문의 규칙과 다르면 카드를 따르지 않는다.")
    overlay = overlay_prompt_block(run, stage)
    if overlay:
        lines.append("")
        lines.append(overlay)
    return "\n".join(lines)


def report_instruction_block(stage: str, table: dict[str, Any] | None = None) -> str:
    allowed = web_allowed(stage, table)
    lines = [
        "[지식 사용 보고 — 완료 조건(생략 금지)]",
        "이 산출 JSON에 `knowledge_used` 블록을 반드시 포함하라(최상위 키):",
        '  "knowledge_used": {"cards": ["실제 반영한 카드 슬러그", ...], '
        '"web": [{"url": "https://...", "purpose": "이 URL을 어디에 썼는지 한 줄"}, ...]}',
        "카드/웹 자료를 하나도 안 썼다면 **빈 배열로 명시**하라 — 필드 자체를 생략하면 "
        "수거 단계에서 검증 오류로 막힌다(\"조용한 생략\" 방지가 목적, 자동/수동 모드 무관).",
    ]
    if allowed:
        lines.append(
            "이 단계는 web_search=true다 — web을 채우면 다음 사람 관문이 조건부로 재정지된다"
            "(출처 확인 목적). 정당한 사용이면 걱정 말고 정직하게 기록하라."
        )
    else:
        lines.append(
            "이 단계는 web_search=false다 — web 배열에 항목을 채우면 검증 오류로 수거가 막힌다"
            "(웹이 필요하면 지식 카드로 대체하거나, 이 단계에서는 사용하지 마라)."
        )
    return "\n".join(lines)


def handoff_block(run: "str | Path", stage: str, profile: "str | None",
                   table: dict[str, Any] | None = None) -> str:
    parts = []
    pull = pull_instruction_block(run, stage, profile, table)
    if pull:
        parts.append(pull)
    parts.append(report_instruction_block(stage, table))
    return "\n\n".join(parts)


def _is_web_item(item: Any) -> bool:
    return isinstance(item, dict) and isinstance(item.get("url"), str) and item.get("url").strip()


def validate_knowledge_used(doc: dict[str, Any], stage: str,
                             table: dict[str, Any] | None = None) -> tuple[list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(doc, dict):
        return [f"{stage}: 산출물이 객체가 아니다 — knowledge_used 검증 불가"], []
    ku = doc.get("knowledge_used")
    if ku is None:
        errors.append(
            f"{stage}: knowledge_used 블록 없음 — 완료 조건 위반. "
            "cards/web을 빈 배열로라도 명시하라(조용한 생략 금지)."
        )
        return errors, warnings
    if not isinstance(ku, dict):
        errors.append(f"{stage}: knowledge_used가 객체가 아니다")
        return errors, warnings
    cards = ku.get("cards", [])
    if not isinstance(cards, list) or not all(isinstance(c, str) for c in cards):
        errors.append(f"{stage}: knowledge_used.cards는 문자열 배열이어야 한다")
        cards = []
    web = ku.get("web", [])
    if not isinstance(web, list):
        errors.append(f"{stage}: knowledge_used.web은 배열이어야 한다")
        web = []
    else:
        for i, item in enumerate(web):
            if not _is_web_item(item):
                errors.append(f"{stage}: knowledge_used.web[{i}]는 {{url, purpose}} 객체여야 한다")
    if web and not web_allowed(stage, table):
        errors.append(
            f"{stage}: web_search=false 단계인데 knowledge_used.web에 {len(web)}건 있다 — "
            "이 단계는 웹 사용이 config로 허용되지 않는다(config knowledge_stages 참고)."
        )
    if not cards and not web:
        warnings.append(f"{stage}: 지식 카드·웹 자료를 하나도 인용하지 않았다(빈 원장 — 정상일 수 있음).")
    return errors, warnings


def ledger_path(run: "str | Path") -> Path:
    return Path(run) / LEDGER_NAME


def load_ledger(run: "str | Path") -> dict[str, Any]:
    p = ledger_path(run)
    if not p.is_file():
        return {"schema_version": SCHEMA_VERSION, "stages": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"schema_version": SCHEMA_VERSION, "stages": {}}
    if not isinstance(data, dict) or not isinstance(data.get("stages"), dict):
        return {"schema_version": SCHEMA_VERSION, "stages": {}}
    for st in list(data["stages"]):
        ent = data["stages"][st]
        if isinstance(ent, dict) and isinstance(ent.get("cards"), list):
            ent["cards"] = [c for c in ent["cards"] if not _is_placeholder(c)]
            if isinstance(ent.get("card_origins"), dict):
                ent["card_origins"] = {k: v for k, v in ent["card_origins"].items() if not _is_placeholder(k)}
            if not ent["cards"] and not ent.get("web") and all(_is_placeholder(c) for h in ent.get("history") or []
                                                             for c in (h.get("cards_added") or [])):
                del data["stages"][st]
    return data


def _is_placeholder(c: Any) -> bool:
    t = str(c or "").strip()
    return t.startswith("(") and t.endswith(")")


def record(run: "str | Path", stage: str, knowledge_used: dict[str, Any] | None, *,
           source_file: str | None = None) -> Path:
    run = Path(run)
    ku = knowledge_used if isinstance(knowledge_used, dict) else {}
    cards = [c for c in (ku.get("cards") or []) if isinstance(c, str) and c.strip() and not _is_placeholder(c)]
    web = [w for w in (ku.get("web") or []) if _is_web_item(w)]

    ledger = load_ledger(run)
    stages = ledger.setdefault("stages", {})
    entry = stages.setdefault(stage, {"cards": [], "web": [], "history": []})
    existing_cards = list(dict.fromkeys(entry.get("cards") or []))
    for c in cards:
        if c not in existing_cards:
            existing_cards.append(c)
    entry["cards"] = existing_cards


    origins = entry.setdefault("card_origins", {})
    for c in cards:
        if c not in origins:
            origins[c] = _resolve_card_origin(c, stage)
    existing_web = list(entry.get("web") or [])
    seen_urls = {w.get("url") for w in existing_web if isinstance(w, dict)}
    for w in web:
        if w.get("url") not in seen_urls:
            existing_web.append({"url": w.get("url"), "purpose": w.get("purpose") or ""})
            seen_urls.add(w.get("url"))
    entry["web"] = existing_web
    entry.setdefault("history", []).append({
        "at": dt.datetime.now().isoformat(timespec="seconds"),
        "cards_added": cards,
        "web_added": [w.get("url") for w in web],
        "source_file": source_file,
    })
    ledger["schema_version"] = SCHEMA_VERSION
    p = ledger_path(run)
    p.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        _sync_ledger_view(run, stage, ledger)
    except Exception:
        pass
    return p


def _vault_ref_dir() -> "Path | None":
    if local_dir() is not None:
        return local_dir()
    try:
        cfg = json.loads(_pipeline_config_path().read_text(encoding="utf-8"))
        vd = ((cfg.get("design_knowledge") or {}).get("vault_dir") or "").strip()
        if not vd:
            return None
        ref_dir = Path(vd).expanduser().parent
        return ref_dir if ref_dir.is_dir() else None
    except Exception:
        return None


def _resolve_card_origin(name: str, stage: str) -> dict[str, Any]:
    ref_dir = _vault_ref_dir()
    if ref_dir is None:

        return {"folder": None, "in_scope": None, "unchecked": True}
    safe = name.strip()
    if not safe or any(ch in safe for ch in ("/", "\\", "..")):
        return {"folder": None, "in_scope": None}
    try:
        hit = next(ref_dir.rglob(f"{safe}.md"), None)
    except OSError:
        hit = None
    if hit is None:
        return {"folder": None, "in_scope": None}
    folder = hit.parent.relative_to(ref_dir).as_posix()
    scope = pull_folders(stage)
    in_scope = any(folder == f or folder.startswith(f + "/") for f in scope)
    return {"folder": folder, "in_scope": in_scope}


def _knowledge_carried_summary(run: Path) -> list[str]:
    manifest_path = run / "imagedeck_manifest.json"
    if not manifest_path.is_file():
        return []
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    lines: list[str] = []
    for s in manifest.get("slides") or []:
        if not isinstance(s, dict):
            continue
        kc = s.get("knowledge_carried")
        if not kc:
            continue
        if kc.get("cards") or kc.get("images"):
            lines.append(f"- 장 {s.get('n')}: 카드 {kc.get('cards', 0)}건 · 이미지 {kc.get('images', 0)}건"
                         + (f" · 미발견 {', '.join(kc['missing'])}" if kc.get("missing") else ""))
    return lines


_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")


def _baked_knowledge_summary(run: Path) -> list[str]:
    try:
        deck = json.loads((Path(run) / "deck.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    used: dict[str, int] = {}
    for s in deck.get("slides") or []:
        if not isinstance(s, dict):
            continue
        for slot in s.get("slots") or []:
            if isinstance(slot, dict) and slot.get("piece"):
                used[str(slot["piece"])] = used.get(str(slot["piece"]), 0) + 1
    if not used:
        return []
    pack = ((deck.get("meta") or {}).get("pack")) or "core"
    try:
        catalog = json.loads(
            (_repo_root() / "packs" / str(pack) / "pieces.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    by_id = {p.get("id"): p for p in (catalog.get("pieces") or []) if isinstance(p, dict)}
    lines: list[str] = []
    for pid, n in sorted(used.items(), key=lambda kv: (-kv[1], kv[0])):
        src = (by_id.get(pid) or {}).get("source")
        if not src:
            continue
        cards = _WIKILINK_RE.findall(str(src))
        tail = f" · 카드: {', '.join(cards)}" if cards else ""
        lines.append(f"- `{pid}` ({n}개 슬롯): {src}{tail}")
    return lines


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def render_ledger_view(run: Path, ledger: dict[str, Any]) -> str:
    lines = ["# 지식 사용 (원장 파생 뷰 — 자동 생성, 편집 금지)", "",
              "> 정본은 run 루트의 `knowledge_ledger.json`. 이 파일은 그 파생 뷰다.",
              ">",
              "> **읽는 법**: 아래 단계별 기록은 **세션이 지식 폴더를 조회해 쓰고 신고한 것**(pull)이다."
              " ⚠️ 표시는 그 단계에 지정된 폴더 밖에서 가져왔다는 뜻인데 **열람은 자유이므로 잘못이 아니다**"
              "(감사 표시일 뿐 — 범위는 config에서 조정한다). ⛔ 표시는 지식 폴더에서 실물을 못 찾았다는 뜻이고"
              " **지식으로 인정하지 않는다**(파일이 없는 유령노트 의심 — 지식 폴더를 고쳐야 한다)."
              " ❔ 표시는 이 기기에 지식 폴더 경로가 없어 **확인하지 못했다**는 뜻이다(강등 아님)."
              " 맨 아래 '구운 지식' 절이 있으면 그건 신고물이 아니라 **조각에 이미 구워진 원칙**을 자동으로"
              " 도출한 것이다. 상세 = `MANUAL.md` 「8. 지식」."]
    stages = ledger.get("stages") or {}
    if not stages:


        lines.append("\n(pull 기록 없음)")
    for stage in STAGES:
        entry = stages.get(stage)
        if not entry:
            continue
        lines.append(f"\n## {STAGE_LABEL.get(stage, stage)} (`{stage}`)")
        cards = entry.get("cards") or []
        web = entry.get("web") or []
        lines.append(f"- 카드 {len(cards)}건 · 웹 {len(web)}건")
        origins = entry.get("card_origins") or {}
        for c in cards:
            o = origins.get(c) or {}
            if o.get("in_scope") is False:
                mark = f" ⚠️ 1차 범위 밖(출처: {o.get('folder')})"
            elif o.get("folder"):
                mark = f" ({o.get('folder')})"
            elif _origin_unchecked(o):

                mark = (" ❔ 확인 못 함: 이 기기에 지식 폴더 경로가 설정돼 있지 않다"
                        "(pipeline.config.json design_knowledge.vault_dir · 강등 아님)")
            else:

                mark = " ⛔ 강등: 지식 폴더 실물 미확인(파일 없음 — 인덱스에만 있는 유령노트 의심)"
            lines.append(f"  - 카드: {c}{mark}")
        for w in web:
            purpose = f" — {w.get('purpose')}" if w.get("purpose") else ""
            lines.append(f"  - 웹: {w.get('url')}{purpose}")
    carried = _knowledge_carried_summary(run)
    if carried:
        lines.append("\n## 슬라이드마다 에이전트에게 건넨 카드")
        lines.extend(carried)
    baked = _baked_knowledge_summary(run)
    if baked:
        lines.append("\n## 구운 지식 (코드 상수 — pull 아님 · 자동 도출)")
        lines.append("> 위 단계별 기록은 **세션이 조회해 쓴 것**(pull, 자기 신고)이고, 아래는 이 덱이 쓴 "
                     "조각(piece)에 **이미 구워져 있는** 원전 원칙이다 — 조회 이벤트가 없어 pull 채널로는 "
                     "안 잡히지만 장표에는 반영돼 있다. 사용 조각에서 자동 도출한다(신고물 아님).")
        lines.extend(baked)
    return "\n".join(lines) + "\n"


def _sync_ledger_view(run: Path, stage: str, ledger: dict[str, Any]) -> None:
    folder = _stage_folder(run, stage)
    if folder is None or not folder.is_dir():
        return
    path = folder / LEDGER_VIEW_NAME
    path.write_text(render_ledger_view(run, ledger), encoding="utf-8")


def stage_counts(run: "str | Path", stage: str) -> dict[str, int]:
    ledger = load_ledger(run)
    entry = (ledger.get("stages") or {}).get(stage) or {}
    return {"cards": len(entry.get("cards") or []), "web": len(entry.get("web") or [])}


def web_signal_for_gate(run: "str | Path", gate_id: str) -> dict[str, Any]:
    run = Path(run)
    stages = [s for s, g in STAGE_GATE.items() if g == gate_id]
    if not stages or not ledger_path(run).is_file():
        return {"available": False, "bad": False, "reasons": [], "detail": {}}
    ledger = load_ledger(run)
    total = 0
    parts: list[str] = []
    for s in stages:
        n = len((ledger.get("stages") or {}).get(s, {}).get("web") or [])
        if n:
            total += n
            parts.append(f"{STAGE_LABEL.get(s, s)}:{n}건")
    reasons = []
    if total:
        reasons.append("외부 웹 자원 사용 — 출처 확인 필요 (" + ", ".join(parts) + ")")
    return {"available": True, "bad": bool(total), "reasons": reasons,
            "detail": {"web_total": total, "stages": parts}}


def surface_lines(run: "str | Path") -> list[str]:
    ledger = load_ledger(run)
    stages = ledger.get("stages") or {}
    lines: list[str] = []
    for stage in STAGES:
        entry = stages.get(stage)
        if not entry:
            continue
        cards = len(entry.get("cards") or [])
        web = len(entry.get("web") or [])
        line = f"- {STAGE_LABEL.get(stage, stage)}: 지식: 카드 {cards} · 웹 {web}건"


        unverified = _unverified_cards(entry)
        if unverified:
            line += f" · ⛔강등 {len(unverified)}건(지식 폴더 실물 미확인: {', '.join(unverified)})"
        unchecked = _unchecked_cards(entry)
        if unchecked:
            line += (f" · ❔확인 못 함 {len(unchecked)}건(이 기기에 지식 폴더 경로 미설정 — 강등 아님:"
                     f" {', '.join(unchecked)})")
        lines.append(line)
    return lines


def _origin_unchecked(origin: dict[str, Any]) -> bool:
    if origin.get("folder"):
        return False
    return bool(origin.get("unchecked")) or _vault_ref_dir() is None


def _unverified_cards(entry: dict[str, Any]) -> list[str]:
    origins = entry.get("card_origins") or {}
    return [c for c in (entry.get("cards") or [])
            if not (origins.get(c) or {}).get("folder")
            and not _origin_unchecked(origins.get(c) or {})]


def _unchecked_cards(entry: dict[str, Any]) -> list[str]:
    origins = entry.get("card_origins") or {}
    return [c for c in (entry.get("cards") or []) if _origin_unchecked(origins.get(c) or {})]


def summary_line(run: "str | Path") -> "str | None":
    lines = surface_lines(run)
    return None if not lines else "\n".join(lines)
