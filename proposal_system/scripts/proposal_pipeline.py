# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import hashlib
import datetime as dt
import glob
import json
import os
import time
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive
import rewind
import our_info
import company
import deck_review
import curate
import design_brief
import design_contract
import gates
import imagedeck
import journey_check
import journey_folders
import knowledge_gaps
import knowledge_ledger
import message_map
import pipeline_state
import review_resolve
import skeleton
import style_review
import ref_board
import auto_mode
import editable_pptx
import free_edit
import deck_form
import image_look
import text_look
import talk
import claims
import slide_text
import diagram
import slide_form
import storyline_prompt
import volume
import review


ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parent
APP_ROOT = REPO_ROOT / "app"


def _pack_dir(pack) -> Path:
    active = REPO_ROOT / "packs" / str(pack)
    if active.is_dir():
        return active
    excluded = REPO_ROOT / "packs_excluded" / str(pack)
    return excluded if excluded.is_dir() else active
CONFIG_PATH = ROOT / "config" / "pipeline.config.json"
WORKSPACE = ROOT / "workspace"
RUNS = WORKSPACE / "runs"

ANALYSIS_DIR = WORKSPACE / "analysis"
ANALYSIS_DIR_LEGACY = ROOT / "vendor" / "proposal_core" / "analysis"
PROMPTS = ROOT / "prompts"
CATALOG = ROOT / "catalogs" / "layout_templates.json"
DESIGN_TIPS = ROOT / "design_tips"
ANONYMIZATION_CONFIG = APP_ROOT / "anonymization.config.json"


class PipelineInputError(ValueError):
    pass


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def _record_state(run: Path, stage: str, **kwargs: Any) -> None:
    try:
        pipeline_state.record(run, stage, **kwargs)
    except Exception as exc:
        print(f"[WARN] pipeline_state 기록 실패({stage}): {exc}", file=sys.stderr)


def _checkpoint_cleared(run: Path, name: str) -> bool:
    state = pipeline_state.load(run)
    return bool(((state.get("checkpoints") or {}).get(name) or {}).get("cleared_at"))


def _require_human_ack(run: Path, name: str) -> dict[str, Any] | None:
    state = pipeline_state.load(run)
    recorded = ((state.get("checkpoints") or {}).get(name) or {})
    cleared_at = recorded.get("cleared_at")
    changed = pipeline_state.is_stale(run, name, cleared_at) if cleared_at else None
    if cleared_at and not changed:
        return None
    ack = pipeline_state.read_ack(run, name)
    ack_changed = pipeline_state.is_stale(run, name, ack["at"]) if ack is not None else None
    if changed and (ack is None or ack_changed):
        label = pipeline_state.CHECKPOINT_LABEL[name]
        raise PipelineInputError(
            f"[사람 관문] waiting_human:{name} '{label}' "
            "(ack가 산출물 변경보다 오래됨 - 재검토 필요)"
        )
    if ack is None:
        label = pipeline_state.CHECKPOINT_LABEL[name]
        raise PipelineInputError(
            f"[사람 관문] '{label}' ack가 없다. "
            "대시보드(http://127.0.0.1:8754)에서 검토를 완료하라."
        )
    if ack_changed:
        raise PipelineInputError(
            f"[사람 관문] waiting_human:{name} "
            "(ack가 산출물 변경보다 오래됨 - 재검토 필요)"
        )
    return ack


def _record_knowledge_gaps(run: Path, gaps: list, source: str) -> None:
    try:
        result = knowledge_gaps.record(run, gaps, source)
        if result.get("path"):
            knowledge_gaps.sync_to_lane(run)
    except Exception as exc:
        print(f"[WARN] knowledge_gaps 기록 실패({source}): {exc}", file=sys.stderr)


def as_path(value: str | Path) -> Path:
    return Path(str(value))


def rel_or_abs(path: str | Path) -> Path:
    p = as_path(path)
    if p.is_absolute():
        return p
    return ROOT / p


def _guide_path(path: str | Path) -> Path:
    q = as_path(path)
    if q.is_absolute():
        return q
    a = ROOT / q
    if a.exists():
        return a
    b = REPO_ROOT / q
    return b if b.exists() else a


def resolve_design_guides(config: dict[str, Any], selected: str | list | None = None) -> list[dict]:
    raw = (config.get("knowledge") or {}).get("design_guides") or []
    guides: list[dict] = []
    for item in raw:
        if isinstance(item, str):
            sp = _guide_path(item)
            guides.append({"id": sp.stem, "spec_text": sp, "examples": [], "tokens": None, "meta": None,
                            "explicit_only": False})
        elif isinstance(item, dict):
            sp = _guide_path(item.get("spec_text") or item.get("spec_md") or "")
            examples: list[str] = []
            ed = item.get("examples_dir")
            if ed:
                edp = _guide_path(ed)
                if edp.is_dir():
                    examples = sorted(str(x) for x in edp.glob("*.png"))
            guides.append({
                "id": item.get("id") or sp.stem,
                "spec_text": sp,
                "examples": examples,
                "tokens": _guide_path(item["tokens"]) if item.get("tokens") else None,
                "meta": _guide_path(item["meta"]) if item.get("meta") else None,
                "explicit_only": bool(item.get("explicit_only")),
            })
    if selected:
        want = selected.split(",") if isinstance(selected, str) else list(selected)
        want = [w.strip() for w in want if str(w).strip()]
        by_id = {g["id"]: g for g in guides}
        missing = [w for w in want if w not in by_id]
        if missing:
            raise PipelineInputError(
                f"--design-guide 미등록 id: {missing} (등록: {sorted(by_id)})"
            )
        guides = [by_id[w] for w in want]
    else:
        guides = [g for g in guides if not g.get("explicit_only")]
    return guides


TOOLS_DIR = REPO_ROOT / "tools"
SKINS_DIR = REPO_ROOT / "skins"


_PORTER_PY_FILE = REPO_ROOT / ".porter-python"


def _porter_python_from_file() -> str | None:
    try:
        text = _PORTER_PY_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text.splitlines()[0].strip().strip('"') if text else None


def _resolve_porter_python(arg: str | None) -> str:
    for c in (arg, os.environ.get("PORT_DESIGN_PYTHON"), _porter_python_from_file()):
        if c and Path(c).exists():
            return c
    return sys.executable


def _repo_rel(p: Path) -> str:
    try:
        return Path(os.path.relpath(p.resolve(), REPO_ROOT)).as_posix()
    except ValueError:
        return p.resolve().as_posix()


def register_design_guide(config_path: Path, entry: dict) -> str:
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    know = cfg.setdefault("knowledge", {})
    guides = know.setdefault("design_guides", [])
    status = "added"
    for i, it in enumerate(guides):
        if isinstance(it, dict) and it.get("id") == entry["id"]:
            guides[i] = entry
            status = "replaced"
            break

        if isinstance(it, str) and as_path(it).stem == entry["id"]:
            raise PipelineInputError(
                f"id '{entry['id']}'가 기존 문자열 가이드('{it}')의 stem과 충돌 — 다른 --id 사용")
    if status == "added":
        guides.append(entry)
    config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return status


def add_skin_cmd(args: argparse.Namespace) -> int:
    src = as_path(args.source)
    if not args.no_port and not src.is_absolute():
        src = (REPO_ROOT / src)
    if not args.no_port and not src.exists():
        raise PipelineInputError(f"--source 없음: {src}")
    gid = args.id.strip()
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", gid):
        raise PipelineInputError(f"--id는 영숫자·_.- 만: {gid!r}")
    out = as_path(args.out) if args.out else (REPO_ROOT / "_source" / "design_guides" / f"{gid}_ported")
    if not out.is_absolute():
        out = REPO_ROOT / out
    py = _resolve_porter_python(args.python)
    is_pptx = src.suffix.lower() == ".pptx"

    plan = [f"id={gid}", f"source={display_path(src)}", f"out={display_path(out)}",
            f"tokens={'yes(pptx)' if args.tokens and is_pptx else 'no'}", f"python={py}"]
    print("[ADD-SKIN] " + " · ".join(plan))
    if args.dry_run:
        print("[DRY-RUN] 실행 안 함")
        return 0


    if not args.no_port:
        porter = TOOLS_DIR / "port_design_guide.py"
        if not porter.is_file():

            raise PipelineInputError(
                "레퍼런스 임포터(tools/port_design_guide.py)가 이 사본에 없습니다 — 공개 배포판에서 "
                "제외된 개발 원본 전용 도구입니다. 이미 포팅된 가이드 폴더가 있다면 "
                "`add-skin --no-port --out <폴더>` 로 등록만 하세요."
            )
        cmd = [py, str(porter), "--source", str(src), "--out", str(out)]
        if args.process_md:
            cmd += ["--process-md", str(rel_or_abs(args.process_md))]
        if args.title:
            cmd += ["--title", args.title]
        print(f"  [port] {' '.join(cmd[1:3])} …")
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode != 0:
            sys.stderr.write((r.stderr or r.stdout or "")[-1500:] + "\n")
            raise PipelineInputError(f"포팅 실패(exit {r.returncode}) — 의존성(python-pptx/pdfplumber/poppler/COM) 확인")
    spec = out / "design_guide_ai.md"
    if not spec.exists():
        raise PipelineInputError(f"포팅 산출 없음: {spec} (포터 실패 또는 잘못된 --out)")


    tokens_rel = None
    if args.tokens:
        if not is_pptx:
            print("  [tokens] 건너뜀 — PDF는 geometry 없음(비전 가이드만).")
        else:
            SKINS_DIR.mkdir(parents=True, exist_ok=True)
            tok_out = SKINS_DIR / f"{gid}.json"
            tcmd = [py, str(APP_ROOT / "skin_extract.py"), str(src), str(tok_out)]
            print(f"  [tokens] skin_extract → {display_path(tok_out)}")
            tr = subprocess.run(tcmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if tr.returncode != 0 or not tok_out.exists():
                sys.stderr.write((tr.stderr or tr.stdout or "")[-1000:] + "\n")
                raise PipelineInputError("skin_extract 실패 — tokens 스킨 미생성")
            tokens_rel = _repo_rel(tok_out)


    entry: dict[str, Any] = {"id": gid, "spec_text": _repo_rel(spec)}
    ex_dir = out / "assets" / "slides"
    if ex_dir.is_dir() and any(ex_dir.glob("*.png")):
        entry["examples_dir"] = _repo_rel(ex_dir)
    meta = out / "manifest.json"
    if meta.exists():
        entry["meta"] = _repo_rel(meta)
    status = register_design_guide(CONFIG_PATH, entry)


    guides = resolve_design_guides(load_config(), gid)
    g = guides[0]
    print(f"[ADD-SKIN OK] design_guides {status}: id={gid} "
          f"(examples={len(g['examples'])}, meta={'y' if g['meta'] else 'n'})")
    print(f"  가이드 사용: stage8/stage9 --design-guide {gid}")
    if tokens_rel:
        print(f"  결정론 스킨: render --skins {gid}  (skins/{gid}.json)")
    return 0


def now_id() -> str:
    return dt.datetime.now().strftime("%Y%m%d_%H%M%S")


def make_run_dir(name: str | None = None) -> Path:
    run = RUNS / (name or now_id())
    run.mkdir(parents=True, exist_ok=True)
    return run


def read_text(path: str | Path, max_chars: int | None = None) -> str:
    p = rel_or_abs(path)
    if not p.exists():
        return f"[MISSING] {p}"
    text = p.read_text(encoding="utf-8", errors="replace")
    if max_chars and len(text) > max_chars:
        return text[:max_chars] + f"\n\n[TRUNCATED {len(text) - max_chars} chars from {display_path(p)}]"
    return text


def display_path(path: str | Path) -> str:
    p = Path(path)
    try:
        return str(p.resolve().relative_to(ROOT.resolve())).replace("\\", "/")
    except ValueError:
        return str(p)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def list_existing(paths: list[str]) -> list[str]:
    return [str(rel_or_abs(p)) for p in paths if rel_or_abs(p).exists()]


def find_pj_pt_texts(config: dict[str, Any], limit: int = 8) -> list[Path]:


    files: list[Path] = []
    for pattern in config.get("knowledge", {}).get("pj_pt_text_globs", []):
        pat = str(rel_or_abs(pattern))
        files.extend(Path(p) for p in glob.glob(pat))
    uniq: list[Path] = []
    seen = set()
    for f in sorted(files, key=lambda p: (p.name, str(p))):
        if f.exists() and str(f) not in seen:
            uniq.append(f)
            seen.add(str(f))
    return uniq[:limit]


def collect_markdown_files(folder: Path, exclude_names: set[str] | None = None) -> list[Path]:
    exclude_names = exclude_names or set()
    if not folder.exists():
        return []
    return sorted(
        p for p in folder.rglob("*.md")
        if p.name not in exclude_names and not any(part.startswith(".") for part in p.parts)
    )


def csv_list(value: str | None) -> list[str] | None:
    if value is None:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


def selected_strategy_pattern_sets(config: dict[str, Any], args: argparse.Namespace) -> list[str]:
    override = csv_list(getattr(args, "pattern_sets", None))
    if override is not None:
        return override
    sets = config.get("knowledge", {}).get("strategy_pattern_sets")
    if not isinstance(sets, list):
        return []
    return [str(item).strip() for item in sets if str(item).strip()]


def resolve_strategy_pattern_sets(config: dict[str, Any], args: argparse.Namespace) -> list[dict[str, Any]]:
    selected = selected_strategy_pattern_sets(config, args)
    if not selected:
        return []

    registry = config.get("knowledge", {}).get("strategy_pattern_registry", {})
    if not isinstance(registry, dict):
        registry = {}

    resolved: list[dict[str, Any]] = []
    for name in selected:
        entry = registry.get(name)
        if not isinstance(entry, dict):
            print(f"[WARN] strategy pattern set not found: {name}", file=sys.stderr)
            continue
        resolved.append(
            {
                "name": name,
                "pattern": entry.get("pattern"),
                "profiles_dir": entry.get("profiles_dir"),
            }
        )

    if not resolved:
        print("[WARN] no valid strategy pattern sets; falling back to legacy strategy_pattern", file=sys.stderr)
        return []
    return resolved


ABSENT_ASSET_NOTES = {
    "strategy_profiles": (
        "전략 프로파일(수주작 패턴 라이브러리)이 없습니다 — 공개 배포판에는 실 수주작 자산이 "
        "빠져 있습니다. 대신 pull-knowledge/기획지식/에 당신의 카드를 넣으면 같은 자리에서 쓰입니다."
    ),
    "stage5_storylines": (
        "기성 스토리라인 예시가 없습니다 — 실 제안 초안이라 공개 배포판에서 빠졌습니다. "
        "`start --brief <요구사항.md>` 로 당신의 run에서 새로 만듭니다."
    ),
    "pj_pt_texts": (
        "참고 제안서 텍스트 샘플이 없습니다 — 실 거래 자료라 공개 배포판에서 빠졌습니다. "
        "없어도 공정(start→go→ship)은 그대로 돕니다."
    ),
}


def status(json_mode: bool = False) -> dict[str, Any]:
    config = load_config()
    paths = {k: str(rel_or_abs(v)) for k, v in config["paths"].items()}
    path_status = {k: rel_or_abs(v).exists() for k, v in config["paths"].items()}

    core = rel_or_abs(config["paths"]["proposal_core"])
    knowledge = config.get("knowledge", {})

    strategy_dir_cfg = knowledge.get("strategy_profiles_dir")
    strategy_profiles = (
        collect_markdown_files(rel_or_abs(strategy_dir_cfg), {"_패턴.md"})
        if strategy_dir_cfg else []
    )
    storylines = [core / p for p in config.get("stage5", {}).get("storylines", [])]
    drafts = sorted((core / "draft").glob("*_초안.pptx")) if (core / "draft").exists() else []
    pj_texts = find_pj_pt_texts(config)
    design_tip_files = collect_markdown_files(DESIGN_TIPS)

    existing_storylines = [str(p) for p in storylines if p.exists()]
    notes = [
        ABSENT_ASSET_NOTES[key]
        for key, present in (
            ("strategy_profiles", strategy_profiles),
            ("stage5_storylines", existing_storylines),
            ("pj_pt_texts", pj_texts),
        )
        if not present
    ]

    result = {
        "paths": paths,
        "path_status": path_status,
        "stage5_storylines": existing_storylines,
        "stage5_existing_drafts": [str(p) for p in drafts],
        "strategy_profiles_count": len(strategy_profiles),
        "strategy_profiles": [str(p) for p in strategy_profiles[:12]],
        "pj_pt_text_count_sampled": len(pj_texts),
        "pj_pt_texts_sampled": [str(p) for p in pj_texts],
        "design_tips_count": len(design_tip_files),
        "design_tips": [str(p) for p in design_tip_files],
        "absent_asset_notes": notes,
        "workspace": str(WORKSPACE),
    }
    if not json_mode:
        print("# 제안 시스템 status")
        for k, ok in path_status.items():
            print(f"- {k}: {'OK' if ok else 'MISSING'} — {paths[k]}")
        print(f"- stage5 storylines: {len(result['stage5_storylines'])}")
        print(f"- existing drafts: {len(result['stage5_existing_drafts'])}")
        print(f"- strategy profiles: {len(strategy_profiles)}")
        print(f"- pj_pt text samples: {len(pj_texts)}")
        print(f"- design tips: {len(design_tip_files)}")
        for note in notes:
            print(f"  · {note}")
    return result


def prompt_header(stage: int, title: str, sources: list[str]) -> str:
    src = "\n".join(f"- {display_path(s)}" for s in sources)
    return f"""# {stage}단계 번들 — {title}

생성시각: {dt.datetime.now().isoformat(timespec='seconds')}

## 사용한 소스

{src}

---

"""


BRIEF_MAX = 150_000


def bundle_storyline_from_brief(run: Path, args: argparse.Namespace) -> Path:
    brief_path = run / "brief.md"
    if not brief_path.is_file():
        raise PipelineInputError(f"brief.md가 run에 없다: {brief_path} (`start --brief`로 만든 run이 맞는지 확인)")
    pack = getattr(args, "pack", None) or "core"
    pack_dir = _pack_dir(pack)
    if not (pack_dir / "templates.json").is_file():
        raise PipelineInputError(f"pack templates.json이 없다: {pack_dir}")
    catalog = storyline_prompt.load_catalog(pack_dir)


    skel = skeleton.load_skeleton(run)
    skeleton_block = skeleton.structure_block(skel) if skel else None
    intro = (
        "당신은 제안서 스토리라인 설계자입니다.\n"
        "아래 브리프 문서만 사용하여 기존 proposal_pipeline.py render의 storyline 입력으로\n"
        "수용 가능한 JSON 객체 하나를 작성하세요. 설명, 마크다운 코드펜스, JSON 바깥 텍스트는 금지합니다."
    )
    if skeleton_block:
        intro += (
            "\n※ 아래 '확정된 스켈레톤 구조'는 사용자가 검토·확정한 덱의 「슬라이드 배치」입니다 — "
            "그 구성(슬라이드 수·순서·section·template_id)을 유지하고 예시 데이터를 브리프의 실제 사실로 채우세요."
        )


    mm_doc = message_map.load(run)
    message_map_block = None
    if mm_doc is not None:
        message_map_block = (
            "[message_map — 이 덱의 메시지 계약 (반드시 지킬 것)]\n"
            + message_map.render_for_prompt(mm_doc)


            + "\n※ 모든 슬라이드의 message(핵심 메시지)는 위 전략 축 중 하나를 지지해야 한다. "
            "축과 무관한 슬라이드는 만들지 마라 — 슬라이드는 메시지가 요구하는 것만 도출한다. "
            "다만 message 본문에 축 id를 적지 마라(\"(axis1 지지)\" 같은 내부 표기는 청중이 읽는 "
            "슬라이드에 그대로 조판된다) — 축 추적은 아래 supports_axis 필드가 전담한다."
            "\n※ supports_axis: 각 슬라이드에 그 슬라이드가 지지하는 축 id를 "
            "supports_axis 필드로 명시하라 — 스켈레톤이 이미 배정했으면 유지하라(슬라이드→메시지 추적성)."
            "\n※ 분량 리듬: 스토리/전략 슬라이드는 얇게(약 20~70어절), 근거 슬라이드는 두껍게 "
            "(약 80~220어절)로 써서 덱 전체 최대/최소 어절 동적 범위가 ≥3배가 되게 하라 "
            "(균질 분포는 AI티의 내용 측 원인). 스켈레톤이 length_band를 배정했으면 그 밴드를 "
            "목표로 삼아라 — 강제는 아니고 gating_report가 실측·표면화한다. "
            "하한은 발표자 없이 읽는 문서일 때만 본다 — 발표자료는 적을수록 좋으니 하한을 채우려고 글을 늘리지 마라."
        )
    institution_block = _institution_research_block(run)
    company_block = _company_profile_block(run)
    master_design_block = _master_design_block(run)
    kc_profile = gates.load_config(run)["profile"]
    knowledge_block = knowledge_ledger.handoff_block(run, "storyline", kc_profile)
    prompt = storyline_prompt.render_prompt(
        intro=intro,
        source_sections=f"[브리프 문서]\n{our_info.brief_text(run)[:BRIEF_MAX]}",
        pack=pack,
        catalog=catalog,
        skeleton_block=skeleton_block,
        message_map_block=message_map_block,
        institution_research_block=institution_block,
        company_profile_block=company_block,
        master_design_block=master_design_block,
        knowledge_block=knowledge_block,
    )
    _vb = volume.prompt_block(run)
    if _vb:
        prompt = prompt + _vb
    prompt = prompt + volume.statement_prompt()
    prompt = prompt + claims.RULE
    prompt = prompt + text_look.RULE
    out = run / "storyline_prompt" / "storyline_prompt.md"
    write_text(out, _anonymize_bundle_text(run, prompt))
    return out


def _inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _render_run_dir(raw: str | None, *, must_exist: bool) -> Path:
    if raw is None:
        if must_exist:
            raise PipelineInputError("render requires --stage6, --storyline, or an existing --run directory")
        return RUNS / now_id()

    value = Path(raw)
    if value.is_absolute():
        run = value.resolve()
    elif len(value.parts) >= 3 and tuple(part.lower() for part in value.parts[:3]) == (
        "proposal_system", "workspace", "runs"
    ):
        run = (REPO_ROOT / value).resolve()
    elif len(value.parts) >= 2 and tuple(part.lower() for part in value.parts[:2]) == ("workspace", "runs"):
        run = (ROOT / value).resolve()
    else:
        run = (RUNS / value).resolve()

    if not _inside(run, RUNS) or run == RUNS.resolve():
        raise PipelineInputError(f"render output must be a child of {RUNS}")
    if must_exist and not run.is_dir():
        raise PipelineInputError(f"run directory not found: {run}")
    return run


def _resolve_render_input(raw: str | Path, run: Path | None = None) -> Path:
    value = Path(str(raw))
    if value.is_absolute():
        path = value.resolve()
        if not path.is_file():
            raise PipelineInputError(f"input file not found: {path}")
        return path

    candidates: list[Path] = []
    if run is not None:
        candidates.append((run / value).resolve())
    candidates.extend(((REPO_ROOT / value).resolve(), (ROOT / value).resolve()))
    existing: list[Path] = []
    for candidate in candidates:
        if candidate.is_file() and candidate not in existing:
            existing.append(candidate)
    if len(existing) > 1:
        choices = ", ".join(str(path) for path in existing)
        raise PipelineInputError(f"ambiguous relative input '{raw}': {choices}")
    if not existing:
        checked = ", ".join(str(path) for path in candidates)
        raise PipelineInputError(f"input file not found: {raw} (checked: {checked})")
    return existing[0]


def _discover_run_json(run: Path, kind: str) -> Path | None:
    matches: list[Path] = []
    for path in sorted(run.rglob("*.json")):
        name = path.name.lower()
        if kind in {"stage6", "stage7", "stage8"}:
            matched = re.fullmatch(rf"{kind}(?:[_-].*)?\.json", name) is not None
        else:
            matched = name == "storyline.json" or name.endswith("_storyline.json")
        if matched:
            matches.append(path.resolve())
    if len(matches) > 1:
        choices = ", ".join(display_path(path) for path in matches)
        raise PipelineInputError(f"multiple {kind} inputs in run directory; pass --{kind} explicitly: {choices}")
    return matches[0] if matches else None


def _read_json_input(path: Path, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PipelineInputError(f"cannot read {label}: {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PipelineInputError(f"invalid JSON for {label}: {path}: {exc}") from exc


def _app_modules():
    for path in (str(REPO_ROOT), str(APP_ROOT)):
        if path not in sys.path:
            sys.path.insert(0, path)
    import adapt_storyline
    import bind
    import ingest
    import slide_model
    from render.dispatch import add_specs
    from render.htmlgen import render_html

    return adapt_storyline, bind, ingest, slide_model, add_specs, render_html


def _validate_stage_documents(stage_docs: dict[str, dict], slide_model_module) -> None:
    violations: list[str] = []
    for stage, document in stage_docs.items():
        errors = slide_model_module.validate(document, f"stage{stage}")
        violations.extend(f"stage{stage}: {error}" for error in errors)
    if violations:
        preview = "\n".join(f"  - {item}" for item in violations[:20])
        raise PipelineInputError(f"stage schema gate failed ({len(violations)} violation(s)):\n{preview}")


_ANON_MAP_NAME = "anonymization_map.json"


def _anon_hook_module():
    raise PipelineInputError(
        "secure 모드 익명화 훅(anonymize_hook)이 W31에서 Reuse 격리됨 — "
        "<개발 원본 전용 경로> 참조 (초보자용 강의 자원, 여정 밖 판정). "
        "anonymization.config.json의 enabled를 false로 끄거나, 격리된 모듈을 복사해 "
        "app/anonymize_hook.py로 되돌려라."
    )


def _run_mode(run: Path) -> str | None:
    try:
        return pipeline_state.load(run).get("mode")
    except Exception:
        return None


def _anonymization_config(path: Path | None = None) -> dict:
    target = path or ANONYMIZATION_CONFIG
    if not target.is_file():


        if target == ANONYMIZATION_CONFIG:
            return {"enabled": False}
        raise PipelineInputError(
            f"anonymization config를 찾을 수 없다: {target} — "
            "secure 익명화(anonymize_hook)는 W31에서 Reuse 격리됨(<개발 원본 전용 경로>)."
        )
    config = _read_json_input(target, "anonymization config")
    if not isinstance(config, dict) or not isinstance(config.get("enabled", False), bool):
        raise PipelineInputError("anonymization config must be an object with boolean 'enabled'")
    return config


def _anonymization_active(run: Path, config: dict | None = None) -> bool:
    cfg = config if config is not None else _anonymization_config()
    return bool(cfg.get("enabled", False)) and _run_mode(run) == "secure"


def _restore_collected_file(run: Path, path: Path) -> None:
    if not path.is_file() or not _anonymization_active(run) or not _inside(path, run):
        return
    mapping = _load_anon_map(run)
    if not mapping:
        return
    raw = path.read_text(encoding="utf-8", errors="replace")
    restored = _anon_hook_module().restore_text(raw, mapping)
    if restored != raw:
        write_text(path, restored)


def _load_anon_map(run: Path) -> dict[str, str]:
    p = run / _ANON_MAP_NAME
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_anon_map(run: Path, mapping: dict[str, str]) -> None:
    write_text(run / _ANON_MAP_NAME, json.dumps(mapping, ensure_ascii=False, indent=2))


def _glossary_terms() -> frozenset[str]:
    tools_path = REPO_ROOT / "tools" / "proper_noun_sweep.py"
    if not tools_path.is_file():
        raise PipelineInputError(
            "secure 모드 고유명사 용어사전(proper_noun_sweep)이 W31에서 Reuse 격리됨 — "
            "<개발 원본 전용 경로> 참조 (초보자용 강의 자원, 여정 밖 판정). "
            "anonymization.config.json의 enabled를 false로 끄거나, 격리된 모듈을 복사해 "
            "tools/proper_noun_sweep.py로 되돌려라."
        )
    if str(REPO_ROOT / "tools") not in sys.path:
        sys.path.insert(0, str(REPO_ROOT / "tools"))
    import proper_noun_sweep
    return frozenset(proper_noun_sweep.load_glossary())


def _anonymize_bundle_text(run: Path, text: str) -> str:
    if not _anonymization_active(run):
        return text
    hook = _anon_hook_module()
    mapping = _load_anon_map(run)
    anon_text, updated = hook.anonymize_text(text, mapping, extra_terms=_glossary_terms())
    _save_anon_map(run, updated)
    return anon_text


def _load_anonymization_status(raw: str | None, run: Path) -> dict:
    path = _resolve_render_input(raw, run) if raw else ANONYMIZATION_CONFIG
    config = _anonymization_config(path)
    active = _anonymization_active(run, config)
    return {
        "config": display_path(path),
        "enabled": config.get("enabled", False),
        "mode": _run_mode(run),
        "hook_point": config.get(
            "hook_point",
            "secure_mode_llm_roundtrip (storyline_bundle/stage9_bundle/deck_review_bundle → anonymize_text; "
            "render/stage9_apply/deck_review → restore_text)",
        ),
        "implementation": config.get("implementation", "wired"),
        "applied": active,
    }


def _storyline_report(deck: dict, bind_report: dict, stage_docs: dict[str, dict], slide_model_module) -> dict:
    cross_docs = {"storyline": deck}
    cross_docs.update(stage_docs)
    return {
        "slides": len(deck.get("slides") or []),
        "schema_errors": slide_model_module.validate(deck, "slide_model"),
        "cross_validate": slide_model_module.cross_validate(cross_docs),
        "review_needed_total": sum(len(slide.get("review_needed") or []) for slide in deck.get("slides", [])),
        "open_questions_total": sum(len(slide.get("open_questions") or []) for slide in deck.get("slides", [])),
        "no_template": [
            slide["slide_id"] for slide in deck.get("slides", []) if not slide.get("template_id")
        ],
        "fields_bound": bind_report["bound"],
        "fields_missing": bind_report["flagged"],

        "template_fallback": bind_report.get("template_fallback") or [],
    }


def _warn_template_fallback(bind_report: dict) -> None:
    for item in bind_report.get("template_fallback") or []:
        print(f"[WARN] {item['warning']}", file=sys.stderr)


def render_run(args: argparse.Namespace) -> int:
    if args.stage6 and args.storyline:
        raise PipelineInputError("--stage6 and --storyline are mutually exclusive base inputs")
    if not (args.stage6 or args.storyline or args.run_dir):
        raise PipelineInputError("provide --stage6, --storyline, or --run")

    explicit_base = bool(args.stage6 or args.storyline)
    run = _render_run_dir(args.run_dir, must_exist=not explicit_base)

    stage6_path = _resolve_render_input(args.stage6, run) if args.stage6 else None
    storyline_path = _resolve_render_input(args.storyline, run) if args.storyline else None
    if not stage6_path and not storyline_path:
        stage6_path = _discover_run_json(run, "stage6")
        if stage6_path is None:
            storyline_path = _discover_run_json(run, "storyline")
    if stage6_path is None and storyline_path is None:
        raise PipelineInputError(
            f"no stage6 or *_storyline.json base input found under run directory: {run}"
        )

    stage7_path = (
        _resolve_render_input(args.stage7, run)
        if args.stage7
        else (_discover_run_json(run, "stage7") if run.is_dir() else None)
    )
    stage8_path = (
        _resolve_render_input(args.stage8, run)
        if args.stage8
        else (_discover_run_json(run, "stage8") if run.is_dir() else None)
    )
    labelled_paths = {
        label: path
        for label, path in (
            ("stage6", stage6_path),
            ("storyline", storyline_path),
            ("stage7", stage7_path),
            ("stage8", stage8_path),
        )
        if path is not None
    }
    resolved_values = list(labelled_paths.values())
    if len(set(resolved_values)) != len(resolved_values):
        raise PipelineInputError("the same JSON file cannot be used for multiple stage inputs")

    pack_dir = _pack_dir(args.pack)
    if not (pack_dir / "tokens.json").is_file() or not (pack_dir / "templates.json").is_file():
        raise PipelineInputError(f"pack is incomplete or missing: {pack_dir}")

    adapt_storyline, bind, ingest, sm, add_specs, render_html = _app_modules()
    s7 = _read_json_input(stage7_path, "stage7") if stage7_path else None
    s8 = _read_json_input(stage8_path, "stage8") if stage8_path else None
    stage_docs = {
        stage: document
        for stage, document in (("7", s7), ("8", s8))
        if document is not None
    }
    _validate_stage_documents(stage_docs, sm)

    if stage6_path is not None:
        s6 = _read_json_input(stage6_path, "stage6")
        if not isinstance(s6, dict):
            raise PipelineInputError("stage6 JSON root must be an object")
        _validate_stage_documents({"6": s6}, sm)
        project = args.project or ((s6.get("meta") or {}).get("project")) or "제안 검토덱"
        deck, report = ingest.merge(project, args.pack, s6, s7, s8)
        input_mode = "stage6"
    else:
        _restore_collected_file(run, storyline_path)
        storyline_doc = _read_json_input(storyline_path, "storyline")
        source_meta = storyline_doc.get("meta") if isinstance(storyline_doc, dict) else {}
        project = args.project or (source_meta.get("project") if isinstance(source_meta, dict) else None) or ""
        try:
            deck = adapt_storyline.adapt_storyline(
                storyline_doc,
                project=project,
                pack=args.pack,
                source_file=display_path(storyline_path),
            )
        except adapt_storyline.StorylineAdapterError as exc:
            raise PipelineInputError(f"storyline adapter failed: {exc}") from exc
        if s7:
            ingest.patch_stage7({slide["slide_id"]: slide for slide in deck["slides"]}, s7)
        if s8:
            ingest.patch_stage8({slide["slide_id"]: slide for slide in deck["slides"]}, s8)


        _will_enrich = bool(getattr(args, "analysis", None) or getattr(args, "rfp", None))
        bind_report = bind.bind_deck(
            deck, ingest._load_templates(args.pack), allow_fallback=not _will_enrich
        )
        _warn_template_fallback(bind_report)
        report = _storyline_report(deck, bind_report, stage_docs, sm)
        input_mode = "storyline"

    analysis_path = getattr(args, "analysis", None)
    rfp_path = getattr(args, "rfp", None)


    _company_sel = company.load_selection(run)
    _company_profile = company.load(_company_sel["company_id"]) if _company_sel else None
    if analysis_path or rfp_path or _company_profile is not None:
        try:
            import enrich as _enrich
            _analysis = json.loads(Path(analysis_path).read_text(encoding="utf-8")) if analysis_path else {}
            _rfp_text = Path(rfp_path).read_text(encoding="utf-8") if rfp_path else ""
            deck = _enrich.enrich_deck(deck, _analysis, _rfp_text, company_profile=_company_profile)
        except Exception as exc:
            print(f"[WARN] enrich skipped: {exc}", file=sys.stderr)

        if input_mode == "storyline":
            _fallbacks = bind.apply_template_fallback(deck, ingest._load_templates(args.pack))
            if _fallbacks:
                report["template_fallback"] = _fallbacks
                _warn_template_fallback({"template_fallback": _fallbacks})


        try:
            from copy import deepcopy
            _rebind = bind.bind_deck(deepcopy(deck), ingest._load_templates(args.pack))
            report["fields_bound"] = _rebind["bound"]
            report["fields_missing"] = _rebind["flagged"]
            report["fields_missing_note"] = "enrich 반영 후 재계산(stale 방지)"
        except Exception as exc:
            print(f"[WARN] fields_missing 재계산 실패: {exc}", file=sys.stderr)


    resolutions = review_resolve.load(run)
    if resolutions is not None:


        res_report = review_resolve.apply(deck, resolutions, binders=bind.BINDERS)
        report["review_resolution"] = review_resolve.summarize(
            res_report, review_resolve.resolutions_path(run)
        )
        if res_report["tags_removed"]:

            try:
                from copy import deepcopy
                _rebind = bind.bind_deck(deepcopy(deck), ingest._load_templates(args.pack))
                report["fields_bound"] = _rebind["bound"]
                report["fields_missing"] = _rebind["flagged"]
            except Exception as exc:
                print(f"[WARN] 해소 후 fields_missing 재계산 실패: {exc}", file=sys.stderr)
        print(f"[RESOLVE] {review_resolve.summary_line(res_report)}")
        for problem in res_report["problems"]:
            print(f"  [주의] 해소지 무효 항목: {problem}", file=sys.stderr)
        for note in res_report["notes"]:
            print(f"  [주의] {note}", file=sys.stderr)

    report["review_needed_total"] = sum(
        len(slide.get("review_needed") or []) for slide in deck.get("slides", [])
    )


    _example_ids = [s.get("slide_id") for s in deck.get("slides", []) if s.get("example")]
    report["example_slides"] = _example_ids
    report["example_slides_total"] = len(_example_ids)


    if _company_sel and _company_sel.get("company_id"):
        _gap_entries = _collect_company_gap_entries(deck, run.name)
        if _gap_entries:
            _added = company.append_gaps(_company_sel["company_id"], _gap_entries)
            if _added:
                print(f"[COMPANY] gaps.md 갱신: {_added}건 신규 -> "
                      f"{display_path(company.gaps_path(_company_sel['company_id']))}")

    deck["meta"]["source_files"] = [display_path(path) for path in labelled_paths.values()]
    report["schema_errors"] = sm.validate(deck, "slide_model")
    report["inputs"] = {label: display_path(path) for label, path in labelled_paths.items()}
    report["input_mode"] = input_mode
    report["pack"] = args.pack
    report["anonymization"] = _load_anonymization_status(args.anonymize_config, run)


    report["selection"] = pipeline_state.load(run).get("selection")


    _mm_doc = message_map.load(run)
    if _mm_doc is not None:
        report["message_map"] = message_map.gating_block(_mm_doc)


    try:
        import review_badges
        report["review_badges"] = review_badges.compute_review_badges(deck)
    except Exception as exc:
        print(f"[WARN] review_badges skipped: {exc}", file=sys.stderr)

    run.mkdir(parents=True, exist_ok=True)
    deck_path = run / "deck.json"
    gate_path = run / "gating_report.json"
    write_text(deck_path, json.dumps(deck, ensure_ascii=False, indent=2))
    if report["schema_errors"] or report["cross_validate"]:
        write_text(gate_path, json.dumps(report, ensure_ascii=False, indent=2))
        raise PipelineInputError(
            f"canonical gate failed; inspect {gate_path} "
            f"(schema={len(report['schema_errors'])}, cross={len(report['cross_validate'])})"
        )

    html_path = run / "deck.html"
    _skins = [s.strip() for s in (getattr(args, "skins", None) or "").split(",") if s.strip()] or None


    html_report = render_html(deck, args.pack, html_path, skins=_skins)


    _write_doc_view(deck, run)
    pptx_report = add_specs(
        deck, args.pack, run / "deck.pptx",
        skins=_skins, mode=getattr(args, "pptx_mode", "native"),
    ) if args.pptx else None
    manual_layer_exists = (run / "manual_layer.html").is_file()
    templates_by_id = ingest._load_templates(args.pack)
    report["required_fields_declared"] = sum(
        1 for t in templates_by_id.values() if t.get("required_fields")
    )
    report["applied_axes"] = {
        "html": {
            "pack": args.pack,
            "skins": list(_skins) if _skins else [],
            "overrides": False,
            "image_slots": 0,
            "manual_layer": manual_layer_exists,
        },
        "pptx": ({
            "pack": args.pack,
            "skins": list(_skins) if _skins else [],
            "overrides": False,
            "image_slots": 0,
            "manual_layer": False,
            "mode": pptx_report.get("mode"),
        } if pptx_report is not None else None),
    }
    report["render"] = {
        "html": html_report,
        "pptx": pptx_report,
    }

    report["design_checks"] = _compute_design_checks(html_path)

    _rhythm = _compute_length_rhythm(deck)
    if _rhythm is not None:
        report["length_rhythm"] = _rhythm
    write_text(gate_path, json.dumps(report, ensure_ascii=False, indent=2))


    skeleton_mode = bool(getattr(args, "skeleton", False))
    manifest = {
        "run_dir": str(run),
        "deck": str(deck_path),
        "html": str(html_path),
        "pptx": str(run / "deck.pptx") if args.pptx else None,
        "gating_report": str(gate_path),
        "input_mode": input_mode,
        "pack": args.pack,
    }
    manifest_name = "manifest_skeleton.json" if skeleton_mode else "manifest_render.json"
    write_text(run / manifest_name, json.dumps(manifest, ensure_ascii=False, indent=2))
    if skeleton_mode:
        _record_state(
            run, "skeleton",
            artifacts={k: v for k, v in manifest.items() if k in ("deck", "html", "gating_report")},
            pack=args.pack,
            scenario=getattr(args, "scenario", None),
            slides=len(deck.get("slides", [])),
            example_slides=report.get("example_slides_total"),
        )
    else:
        _old = (pipeline_state.load(run).get("stages") or {}).get("render") or {}
        _sha = pipeline_state.file_sha(run / "storyline.json")
        _was = _old.get("story_sha")
        _record_state(
            run, "render",
            story_sha=_sha,
            story_changed_at=dt.datetime.now().isoformat(timespec="microseconds") if _was and _was != _sha else _old.get("story_changed_at"),
            artifacts={k: v for k, v in manifest.items() if k in ("deck", "html", "pptx", "gating_report")},
            pack=args.pack,
            skins=list(_skins) if _skins else [],
            input_mode=input_mode,

            overrides_applied=False,
        )
    if args.json:
        print(json.dumps({"manifest": manifest, "gating": report}, ensure_ascii=False, indent=2))
    else:
        print(f"[DECK] {deck_path}")
        print(f"[HTML] {html_path} warnings={len(html_report['warnings'])}")


        for note in html_report.get("review_notes") or []:
            print(f"  [검수 노트] {note}")
        if pptx_report:
            print(f"[PPTX] {pptx_report['out']} warnings={len(pptx_report['warnings'])}")

            fb = [w for w in pptx_report["warnings"] if "폴백" in w or "적합 네이티브 렌더러 없음" in w]
            for w in fb:
                print(f"  [PPTX-폴백] {w}")
        print(f"[GATE] {gate_path}")
    return 0


def _stage9_targets(deck: dict, slides_arg: str | None) -> tuple[list[str], str]:
    if slides_arg:
        return [x.strip() for x in slides_arg.split(",") if x.strip()], "explicit"
    try:
        if str(APP_ROOT) not in sys.path:
            sys.path.insert(0, str(APP_ROOT))
        import review_badges
        rb = review_badges.compute_review_badges(deck)
        bland = [str(b["slide_id"]) for b in rb.get("badges", []) if b.get("verdict") == "밋밋"]
        return bland, "auto(밋밋)"
    except Exception as exc:
        return [], f"auto-unavailable({exc})"


def build_design_brief(run: Path, args: argparse.Namespace) -> tuple[Path, dict, bool]:
    deck_path = run / "deck.json"
    if not deck_path.exists():
        raise PipelineInputError(f"deck.json 없음: {deck_path} (먼저 render 실행)")
    existing = design_brief.load(run)
    if existing is not None:
        return design_brief.brief_path(run), existing, False

    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    gate_path = run / "gating_report.json"
    gating = json.loads(gate_path.read_text(encoding="utf-8")) if gate_path.exists() else None
    guides = resolve_design_guides(load_config(), getattr(args, "design_guide", None))

    brief = design_brief.build_default(run, deck, gating=gating, guides=guides, skins_dir=SKINS_DIR)
    return design_brief.save(run, brief), brief, True


_SLOT_RE = re.compile(r'class="dov-slot[ "]')
_SLOT_PH_RE = re.compile(r'class="dov-slot dov-slot--ph')


def _measure_slots(html: str) -> tuple[int, int]:
    return len(_SLOT_RE.findall(html)), len(_SLOT_PH_RE.findall(html))


def _slide_word_count(slide: dict) -> int:
    parts: list[str] = []
    km = slide.get("key_message")
    if isinstance(km, str):
        parts.append(km)
    for b in (slide.get("body") or []):
        if isinstance(b, str):
            parts.append(b)

    said = " ".join(" ".join(parts).split())

    def _walk(v: Any) -> None:
        if isinstance(v, str):
            if " ".join(v.split()) not in said:
                parts.append(v)
        elif isinstance(v, dict):
            for x in v.values():
                _walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                _walk(x)

    _walk(slide.get("fields") or {})
    return sum(len(p.split()) for p in parts if p and p.strip())


def _compute_length_rhythm(deck: dict) -> dict | None:
    slides = deck.get("slides") or []
    counts: list[int] = []
    violations: list[dict] = []
    for s in slides:
        if not isinstance(s, dict):
            continue
        wc = _slide_word_count(s)
        counts.append(wc)
        band = s.get("length_band")

        _f = s.get("fields") if isinstance(s.get("fields"), dict) else {}
        frame = (str(s.get("template_id") or "") in ("cover_slide", "agenda", "closing_thanks", "section_divider")
                 or str(s.get("role") or "") in ("cover", "agenda", "closing", "divider")
                 or bool(_f.get("statement")))
        if isinstance(band, list) and len(band) == 2 and not frame:
            lo, hi = band
            if wc < lo or wc > hi:
                violations.append({
                    "slide_id": s.get("slide_id"),
                    "words": wc, "band": [lo, hi],
                    "kind": "under" if wc < lo else "over",
                })
    if not counts:
        return None
    ordered = sorted(counts)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2
    lo_c = min(counts)
    hi_c = max(counts)
    dyn = round(hi_c / lo_c, 2) if lo_c > 0 else None
    return {
        "slides": len(counts),
        "min": lo_c,
        "median": median,
        "max": hi_c,
        "dynamic_range": dyn,
        "target_min_dynamic_range": 3.0,
        "band_violations": violations,
        "measured_from": "deck.json slides (어절=공백분해)",
    }


def _compute_design_checks(html_path: Path) -> dict | None:
    try:
        if str(APP_ROOT / "render") not in sys.path:
            sys.path.insert(0, str(APP_ROOT / "render"))
        import design_checks as dc_mod
        return dc_mod.compute_design_checks(html_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] design_checks skipped: {exc}", file=sys.stderr)
        return None


def _overflow_slides(checks: "dict | None") -> list[str]:
    browser = (checks or {}).get("browser") or {}
    return [str(r.get("slide_id")) for r in (browser.get("slides") or [])
            if {"overflow_measured", "overflow_measured_x"} & set(r.get("flags") or [])]


def _browser_design_checks(html_path: Path) -> dict | None:
    checks = _compute_design_checks(html_path)
    if checks is None:
        return None
    try:
        if str(APP_ROOT / "render") not in sys.path:
            sys.path.insert(0, str(APP_ROOT / "render"))
        import design_checks as dc_mod
        import layout_probe
        return dc_mod.attach_browser_layer(checks, layout_probe.probe_html(html_path))
    except Exception as exc:
        print(f"[WARN] browser layout probe skipped: {exc}", file=sys.stderr)
        return checks


def _update_applied_axes(run: Path, *, overrides_path: Path, html_path: Path,
                          render_rep: dict | None = None,
                          skins: "list | None" = None) -> dict | None:
    gate_path = run / "gating_report.json"
    if not gate_path.exists():
        print(f"[WARN] gating_report.json 없음 — applied_axes 갱신 생략: {gate_path}", file=sys.stderr)
        return None
    report = json.loads(gate_path.read_text(encoding="utf-8"))
    axes = report.get("applied_axes")
    if not isinstance(axes, dict):
        axes = {"html": None, "pptx": None}
    html_axis = axes.get("html")
    if not isinstance(html_axis, dict):

        rendered = (pipeline_state.load(run).get("stages") or {}).get("render") or {}
        html_axis = {
            "pack": rendered.get("pack"),
            "skins": rendered.get("skins") or [],
            "manual_layer": (run / "manual_layer.html").is_file(),
            "axes_source": "stage9 --apply가 신설(레거시 gating_report에는 applied_axes가 없었다)",
        }
    merged_html = html_path.read_text(encoding="utf-8")
    total, placeholder = _measure_slots(merged_html)
    html_axis.update({
        "overrides": True,
        "overrides_path": display_path(overrides_path),

        "skins": list(skins) if skins else html_axis.get("skins") or [],
        "image_slots": total,
        "image_slots_placeholder": placeholder,
        "manual_layer": (run / "manual_layer.html").is_file(),
        "measured_from": "deck.html (슬롯 마크업 실측)",
        "updated_by": "stage9 --apply",
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
    })
    axes["html"] = html_axis
    report["applied_axes"] = axes
    if render_rep is not None:
        render_block = report.get("render") or {}
        render_block["html"] = render_rep
        report["render"] = render_block


    checks = _browser_design_checks(html_path)
    if checks is not None:
        checks["updated_by"] = "stage9 --apply"
        report["design_checks"] = checks

    try:
        if str(APP_ROOT / "render") not in sys.path:
            sys.path.insert(0, str(APP_ROOT / "render"))
        import image_slots as img_mod
        ov_data = json.loads(overrides_path.read_text(encoding="utf-8")) if overrides_path.exists() else {}
        report["image_provenance"] = img_mod.compute_image_provenance(ov_data, run_dir=run)
    except Exception as exc:
        print(f"[WARN] image_provenance skipped: {exc}", file=sys.stderr)
    write_text(gate_path, json.dumps(report, ensure_ascii=False, indent=2))
    return html_axis


def _repair_targets(browser: "dict | None") -> list[dict]:
    if not browser:
        return []
    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))
    try:
        import layout_probe
    except Exception:
        return []
    return layout_probe.repair_targets(browser)


def _print_image_provenance(run: Path, report: dict) -> None:
    prov = report.get("image_provenance")
    if prov:
        print(f"[GATE] image_provenance: generated={prov['generated']} "
              f"generated_evidence={prov['generated_evidence']}"
              f"(미해소={prov['generated_evidence_unresolved']}) "
              f"web_sample={prov['web_sample']}(출처기록={prov['web_sample_sourced']}) "
              f"real_asset={prov['real_asset']} placeholder={prov['placeholder']}")
    if not design_brief.exists(run):
        return
    brief = design_brief.load(run) or {}
    planned = len((brief.get("image_slots_plan") or {}).get("slots") or [])
    if not planned:
        return
    filled = (prov or {}).get("real_asset", 0) + (prov or {}).get("generated", 0)
    if not filled:
        print(f"[GATE] 경고: design_brief가 이미지 슬롯 {planned}개를 계획했으나 실제 채워진 "
              "이미지가 0장이다 - image_slots_plan 대비 미이행(stage9 --fill-images 또는 실자산 지정 필요).")


def _print_design_checks(run: Path) -> None:
    gate_path = run / "gating_report.json"
    if not gate_path.exists():
        return
    report = json.loads(gate_path.read_text(encoding="utf-8"))
    dc = report.get("design_checks")
    if not dc:
        return
    s = dc["summary"]
    im = s["image_slots"]
    print(f"[GATE] design_checks: status={dc['status']} overflow_risk={s['overflow_risk']} "
          f"density(over/under)={s['density_over']}/{s['density_under']} "
          f"bullets_over={s['bullets_over']} "
          f"slots={im['filled']}/{im['total']} (placeholder={im['placeholder']}, "
          f"fulfillment={im['fulfillment']})")
    _print_image_provenance(run, report)
    br = dc.get("browser")
    if not br:
        return
    bs = br.get("summary") or {}
    print(f"[GATE] design_checks.browser: status={br['status']} "
          f"overflow={bs.get('overflow')} occlusion={bs.get('occlusion')} "
          f"content_overlap={bs.get('content_overlap')} void={bs.get('void')}"
          + (f" — {br.get('reason')}" if br["status"] == "unmeasured" else ""))

    targets = _repair_targets(br)
    if targets:
        tag = ", ".join(f"slide {t['slide_id']}({'/'.join(t['flags'])})" for t in targets)
        print(f"[GATE] 수리 대상 {len(targets)}건 — {tag}")
        print("        → design_overrides.json 정련 후 `stage9 --apply` 재실행으로 재실측"
              "(ship은 막지 않으나 조용히 통과하지 않는다).")
    for row in br.get("slides") or []:
        if not row["flags"]:
            continue
        detail = [f"{b['selector']}(height={b['height_px']}px,void_ratio={b['void_ratio']})"
                  for b in row.get("void_blocks") or []]
        detail += [f"{o['box']}({o['overlap_px']}px²)" for o in row.get("content_overlaps") or []]
        detail += [f"{o['target']}({o['ratio']})" for o in row.get("occlusions") or []]
        print(f"  - slide {row['slide_id']}: {', '.join(row['flags'])} "
              f"overflow={row['overflow_px']}px {' '.join(detail[:4])}")


STAGE9_SHOTS_DIR = ("assets", "slides")


def _stage9_screenshots(run: Path) -> tuple[list[Path], str | None]:
    html_path = run / "deck.html"
    if not html_path.exists():
        return [], f"deck.html 없음: {display_path(html_path)} (먼저 render)"
    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))
    try:
        import rasterize
    except Exception as exc:
        return [], f"rasterize 임포트 실패: {exc}"
    if not rasterize.available():
        return [], "playwright 미설치(pip install playwright && playwright install chromium)"
    out_dir = run.joinpath(*STAGE9_SHOTS_DIR)
    try:
        return rasterize.html_to_slide_pngs(html_path, out_dir), None
    except Exception as exc:
        return [], f"래스터 실패: {type(exc).__name__}: {exc}"


def _stage9_screenshot_block(run: Path, shots: list[Path], reason: str | None,
                             targets: list[str]) -> str:
    if not shots:
        return ("\n\n# 입력: 스크린샷 — **없음**\n"
                f"- 사유: {reason or '(미기록)'}\n"
                "- **스크린샷 없음 — 텍스트(deck.json·가이드·브리핑)만으로 판단 중이다.** "
                "픽셀 사실(겹침·오버플로·여백)은 확인되지 않았다. 비전 판단은 그 한계 안에서 하라.\n")
    secure = _run_mode(run) == "secure"
    want = set(targets)

    def _sid(p: Path) -> str:
        return p.stem.split("-")[-1].lstrip("0") or "0"

    lines = ["\n\n# 입력: 스크린샷 (deck.html 실사 래스터 — 비전 입력의 정본)\n"]
    lines.append(f"- 좌표계: {rasterize_viewport()} · 생성: `html_to_slide_pngs(deck.html)`\n")
    if secure:
        lines.append("- **secure 모드**: 아래 파일을 **사람이 대화에 첨부**해야 모델이 볼 수 있다"
                     "(경로만으로는 보이지 않는다).\n")
    else:
        lines.append("- **direct 모드**: 에이전트가 아래 경로를 **직접 Read**해 이미지로 보라.\n")
    for p in shots:
        mark = " ← 대상" if _sid(p) in want else ""
        lines.append(f"  - {display_path(p)}{mark}\n")
    return "".join(lines)


def rasterize_viewport() -> str:
    return "1280×720 (슬라이드 요소 캡처)"


def bundle_stage9(run: Path, args: argparse.Namespace) -> tuple[Path, list[str], str, list[Path]]:
    config = load_config()
    deck_path = run / "deck.json"
    if not deck_path.exists():
        raise PipelineInputError(f"deck.json 없음: {deck_path} (먼저 render 실행)")
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    targets, mode = _stage9_targets(deck, args.slides)
    guides = resolve_design_guides(config, getattr(args, "design_guide", None))
    shots, shots_reason = _stage9_screenshots(run)

    parts = [
        prompt_header(9, "디자인 디렉터(렌더 후·비전)",
                      [str(deck_path)] + [str(p) for p in shots]),
        read_text(PROMPTS / "stage9_design_director.md"),
        f"\n\n# 대상 슬라이드 ({mode}): {', '.join(targets) or '(없음 — 전체 검토)'}\n",
        "\n# 입력: deck.json (내용 — 참조만, 변경 금지)\n",
        read_text(deck_path, 60000),
    ]


    brief = design_brief.load(run)
    if brief:
        parts.append(
            "\n\n# 입력: 디자인 브리핑 (design_brief.json — 이 run의 결정. 가이드보다 우선)\n"
            + design_brief.render_for_prompt(brief)
            + "\n\n브리핑의 리듬·슬롯 계획을 override로 구현하라. 계획과 다르게 판단했다면 그 이유를 "
              "override의 `note`에 남겨라(브리핑을 임의로 무시하지 말 것).\n"
        )
    else:
        parts.append(
            "\n\n# 입력: 디자인 브리핑 — **없음**(`go --confirm`이 생성한다). "
            "브리핑 없이 진행하므로 리듬·슬롯 계획은 디렉터 재량이다.\n"
        )

    parts.append("\n\n# 입력: 디자인 가이드(스킨 — 규칙의 정본. 브리핑이 id로 참조한다)\n")
    for g in guides:
        p = g["spec_text"]
        if not p.exists():
            continue
        parts.append(f"\n## [{g['id']}] {p.name}\n")
        parts.append(read_text(p, 30000))
        if g["examples"]:
            parts.append(
                f"\n(시각 예시 {len(g['examples'])}장 — 비전 입력으로 사용: "
                f"{Path(g['examples'][0]).parent})\n"
            )
    parts.append(_stage9_screenshot_block(run, shots, shots_reason, targets))
    parts.append(
        "\n\n# 렌더 산출물\n"
        f"- HTML: {run / 'deck.html'}\n"
        f"\n# 출력\n- `{run / 'design_overrides.json'}` 로 저장 → `stage9 --apply`로 검증·병합.\n"
    )
    out = run / "stage9_design" / "stage9_director_prompt.md"
    write_text(out, _anonymize_bundle_text(run, "".join(parts)))
    return out, targets, mode, shots


def _design_skins(run: Path, args: argparse.Namespace) -> "list | None":
    cli_skins = getattr(args, "skins", None)
    if cli_skins:
        skins: list = [s.strip() for s in str(cli_skins).split(",") if s.strip()]
    else:
        brief = design_brief.load(run)
        brief_skins = ((brief or {}).get("skin") or {}).get("skins") or []
        if brief_skins:
            skins = list(brief_skins)
        else:
            rendered = (pipeline_state.load(run).get("stages") or {}).get("render") or {}
            skins = list(rendered.get("skins") or [])
    brief = design_brief.load(run)
    brand = (brief or {}).get("brand") or {}
    if any(brand.get(k) for k in ("client_name", "client_logo", "proposer_name", "proposer_logo")):
        skins = list(skins) + [{"brand": brand}]
    return skins or None


def apply_stage9(run: Path, args: argparse.Namespace) -> tuple[dict, Path, "list | None"]:
    deck_path = run / "deck.json"
    if not deck_path.exists():
        raise PipelineInputError(f"deck.json 없음: {deck_path}")
    ov_path = rel_or_abs(args.overrides) if args.overrides else run / "design_overrides.json"
    if not ov_path.exists():
        raise PipelineInputError(f"design_overrides.json 없음: {ov_path}")
    _restore_collected_file(run, ov_path)
    deck = json.loads(deck_path.read_text(encoding="utf-8"))

    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))
    import overrides as ov_mod
    ov = ov_mod.load_overrides(ov_path)
    errs = ov_mod.validate_overrides(ov, deck)
    if errs:
        for e in errs:
            print(f"[INVALID] {e}", file=sys.stderr)
        raise PipelineInputError(f"override 검증 실패({len(errs)}건) — 적용 중단")
    for w in ov_mod.image_slot_warnings(ov):
        print(f"[WARN] {w}", file=sys.stderr)

    *_, render_html = _app_modules()
    html_path = run / "deck.html"
    if html_path.exists():
        write_text(run / "deck.pre_stage9.html", html_path.read_text(encoding="utf-8"))
    skins = _design_skins(run, args)
    rep = render_html(deck, args.pack, html_path, overrides=ov, skins=skins)
    _write_doc_view(deck, run)
    return rep, ov_path, skins


def _institution_research_mod():
    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))
    import institution_research as ir_mod
    return ir_mod


def _institution_research_block(run: Path) -> "str | None":
    ir_mod = _institution_research_mod()
    res = ir_mod.load(run)
    if res is None:
        return None
    return "# 입력: 기관 조사 (직인용 후보)\n" + ir_mod.render_for_prompt(res)


def _master_design_block(run: Path) -> "str | None":
    contract = design_contract.load(run)
    if contract is None:
        return None
    look = (contract.get("art_direction") or {}).get("look")
    if not look:
        return None
    lines = ["# 입력: 확정 룩(마스터 시안, 07_테마확정)", f"- look: {look}"]
    density = contract.get("density") or "standard"
    lines.append(f"- density: {density}")
    if density != "standard":
        direction = "표준 밴드보다 적게(여백형)" if density == "spacious" else "표준 밴드보다 많게(밀집형)"
        lines.append(f"- ⚠️ 밀도 비표준 — 분량을 {direction} 조정해 이 룩에 맞춰라.")
    chosen_axis = (contract.get("art_direction") or {}).get("chosen_axis")
    if chosen_axis:
        lines.append(f"- 확정 축: {chosen_axis}")
    return "\n".join(lines)


def _company_profile_block(run: Path) -> "str | None":
    sel = company.load_selection(run)
    profile = company.load(sel.get("company_id") or "") if sel else None
    blocks = [company.render_for_prompt(profile)] if profile is not None else []
    ours = our_info.prompt_block(run)
    if ours:
        blocks.append(ours)
    return "\n\n".join(blocks) if blocks else None


_COMPANY_GAP_ROLE_TAGS = {"제안업체", "사업관리", "조직", "실적", "company", "management", "organization"}
_COMPANY_GAP_TEMPLATE_IDS = {"portfolio_cases", "org_roles"}


def _collect_company_gap_entries(deck: dict, run_name: str) -> list[str]:
    entries: list[str] = []
    for slide in deck.get("slides", []):
        role = slide.get("role")
        tid = slide.get("template_id")
        if role not in _COMPANY_GAP_ROLE_TAGS and tid not in _COMPANY_GAP_TEMPLATE_IDS:
            continue
        for tag in (slide.get("review_needed") or []):
            label = slide.get("title") or tid or role or "?"
            entries.append(f"[{run_name}] {label}: {tag}")
    return entries


def _wireframe_mod():
    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))
    import wireframe as wf_mod
    return wf_mod


def _docgen_mod():
    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))
    import docgen as docgen_mod
    return docgen_mod


def _write_doc_view(deck: dict, run: Path) -> None:
    try:
        doc_rep = _docgen_mod().render_doc(deck, run / "deck.doc.html")
        for w in doc_rep.get("warnings") or []:
            print(f"[WARN] deck.doc.html: {w}", file=sys.stderr)
    except Exception as exc:
        print(f"[WARN] deck.doc.html 생성 실패(문서 뷰 — 정본과 무관): {exc}", file=sys.stderr)


def _body_refs():
    return imagedeck.body_refs


def _layout_notes(run: Path) -> dict[str, str]:
    try:
        notes = {n: _body_refs().skeleton_block(refs) for n, refs in _body_refs().layout_refs(run).items()}
    except _body_refs().BodyRefError as exc:
        raise PipelineInputError(str(exc)) from exc

    for n, block in ref_board.layout_notes(run).items():
        notes[n] = f"{notes[n]}\n\n{block}" if n in notes else block
    return notes


def _ask_deck_form(run: Path) -> None:
    if pipeline_state.start06_applies(run, (pipeline_state.load(run) or {}).get("stages") or {}):
        return
    _ask_deck_form_now(run)


def _ask_deck_form_now(run: Path) -> None:
    if deck_form.load(run):
        return
    print(f"\n[「덱 제작 방식」] 「슬라이드 구성」을 정하기 전에 사용자에게 채팅으로 한 번 물어라: 「{deck_form.ASK}」")
    print(f"  답 적기: deckform --run {run.name} --allow image,html,drawn,motion  (쓸 방식만 쉼표로 — 대시보드 run 화면에서도 켜고 끈다)")
    print("  답이 없으면 종전대로 간다(AI 이미지 덱 · 움직임 표시 없음).")


def deckform_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)
    if getattr(args, "allow", None):
        import terms
        on = {terms.deck_form(x) or x.strip() for x in args.allow.split(",") if x.strip()}
        try:
            doc = deck_form.record_allow(run, {k: (k in on) for k in deck_form.ALLOW}, by="chat")
        except deck_form.DeckFormError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
        print(f"[「덱 제작 방식」] {deck_form.describe(doc)} → {deck_form.FILE}")
        return 0
    if not args.draw:
        doc = deck_form.load(run)
        print(f"[「덱 제작 방식」] {deck_form.describe(doc)}")
        return 0
    try:
        doc = deck_form.record(run, args.draw, args.motion or "no", by="chat")
    except deck_form.DeckFormError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    print(f"[「덱 제작 방식」] {deck_form.describe(doc)} → {deck_form.FILE} · 렌더 라우트 {deck_form.DRAW_ROUTE[doc['draw']]}")
    if doc["motion"]:
        print("  「슬라이드 배치」가 슬라이드마다 움직일 슬라이드(motion)를 표시한다. 덱을 다 만든 뒤 tools/motion_deck.py --suggest가 그 표시를 읽는다.")
    return 0


def _ask_ref_board(run: Path) -> None:
    if ref_board.board_path(run).is_file() or ref_board.declined(run) or ref_board.pool(run):
        return
    print("\n[「레퍼런스 배정표」] 「슬라이드 배치」를 정하기 전에 슬라이드마다 만드는 방식(미리 만든 틀 · 준 레퍼런스 · 그때그때 짜기)을 "
          "후보 둘씩 그림으로 추천할 수 있다 - 사용자에게 채팅으로 한 번 물어라: 「장마다 방식을 추천받아 보시겠어요?」")
    if ref_board.pending_refs_warning(run):
        print("  ⚠ 순서: 레퍼런스 추천이 올라가 있고 아직 넣지 않았다 - 사람이 run 화면에서 「넣기」를 누른 **뒤에** 묶는다"
              "(먼저 묶으면 레퍼런스 후보가 빠진 표가 된다).")
    print(f"  한다면: refboard --bundle --run {run.name} → 프롬프트대로 {ref_board.BOARD_FILE} 작성 → "
          f"refboard --apply --run {run.name}(06 폴더에 {ref_board.VIEW_NAME}) → 사람이 run 화면 「레퍼런스 장 표」에서 "
          f"고르고 저장한다(세션은 대신 고르지 않는다. 채팅 답 「추천대로」/「2장은 b」를 받았으면 "
          f"refboard --pick rec|2=b --run {run.name})")
    print(f"  안 한다면: refboard --none --run {run.name} (종전대로 「슬라이드 배치」가 정한다)")


def _print_waiting(rep: dict) -> None:
    for name in rep.get("waiting") or []:
        print(f"  아직 없는 슬라이드: {name} — {(rep.get('why') or {}).get(name) or ''}")


def _put_back(run: Path, moved: "list[str]") -> None:
    back = imagedeck.put_back(run, moved)
    if back:
        print(f"  [되돌림] 다시 그리지 못한 {len(back)}장은 앞 이미지를 도로 넣었다({', '.join(back)}) - 다시 그리려면 그 장만 --redo --only로 다시 실행한다.")


def _print_why(rep: dict) -> None:
    for name in rep["failed"]:
        print(f"  실패 슬라이드: {name} — {(rep.get('why') or {}).get(name) or '이유를 알 수 없다'}")


def _produce_agy(run: Path, args: argparse.Namespace) -> int:
    import agy_runner
    exe = imagedeck._saved_exe("agy") or agy_runner.resolve_agy_exe()
    runner = agy_runner.make_agy_runner(cwd=run, timeout=int(getattr(args, "timeout", 900)),
                                        agy_exe=exe or "agy", model=getattr(args, "model", None))
    print(f"[IMAGEDECK produce] agy로 그린다({exe}) · 한 장씩 · 이미지는 엔진이 agy 대화 폴더에서 가져와 크기를 맞춘다")
    only = {t.strip() for t in str(getattr(args, "only", "") or "").split(",") if t.strip()}
    moved: list[str] = []
    if getattr(args, "redo", False):
        moved = imagedeck.set_aside(run, only)
        print(f"  다시 그리기: {len(moved)}장의 지금 이미지를 {imagedeck.PREV_DIR}/에 보관했다")
    if getattr(args, "keep", None) is not None:
        print("  [안내] agy는 이미지 한도가 얼마나 남았는지 알려 주지 않아 --keep은 쓰지 않는다. 한도가 찬 뒤에 "
              + ("멈춘다" if getattr(args, "on_limit", None) == "stop" else "기다렸다 이어 간다"))
    try:
        rep = imagedeck.produce(run, runner, only=only or None, progress=lambda msg: print(msg, flush=True),
                                on_limit=getattr(args, "on_limit", None) or "wait",
                                log_meta={"model": "agy", "effort": "-", "jobs": 1})
    except imagedeck.codex_usage.UsageStop as exc:
        print(f"[IMAGEDECK produce] 멈춤: {exc}")
        print("  만든 슬라이드는 그대로 있다. 한도가 풀린 뒤 같은 명령을 다시 실행하면 남은 슬라이드만 만든다.")
        return 1
    finally:
        _put_back(run, moved)
    _record_state(run, "imagedeck_produce", generated=len(rep["generated"]), skipped=len(rep["skipped"]),
                  failed=len(rep["failed"]), producer="agy")
    print(f"[IMAGEDECK produce] 생성 {len(rep['generated'])} · skip {len(rep['skipped'])} · 실패 {len(rep['failed'])}")
    _print_waiting(rep)
    if rep["failed"]:
        _print_why(rep)
        print("  재실행하면 실패분만 다시 그린다.")
    print(f"  이후 `imagedeck --collect --run {run.name}` (전량 px 실측).")
    _preview(run)
    return 0 if not rep["failed"] else 1


def review_setup_cmd(args: argparse.Namespace) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    try:
        if args.use:
            review.save_setup(None if args.use == "none" else args.use)
            print(f"[검토 CLI] {'연결 끊음' if args.use == 'none' else review.CLI_LABEL[args.use] + '로 정했다'}")
        if args.model is not None or args.effort is not None:
            cur = review.load_setup()
            review.set_model(args.model if args.model is not None else cur.get("model"),
                             args.effort if args.effort is not None else cur.get("effort"))
            print("[검토 모델] 저장했다 — 이 조합으로 연결 시험을 한다(--test)")
        if args.list:
            s = review.load_setup()
            if not s:
                print("[ERROR] 검토 CLI를 먼저 연결한다 — --use codex|claude|agy", file=sys.stderr)
                return 1
            print(f"[{review.CLI_LABEL[s['cli']]} — 지금 고를 수 있는 것] 사람에게 보여 주고 고르게 한다(대신 고르지 않는다)")
            print(review.list_options(s["cli"]))
        if args.test:
            print("[검토 연결 시험] 짧은 응답 한 번 ...", flush=True)
            res = review.run_test()
            print(f"  {'✓ 통과' if res['ok'] else '✗ 실패'} — 모델 {res.get('model')} · 사고레벨 {res.get('effort')} · {res['seconds']}초"
                  + ("" if res["ok"] else f" · 답: {res['said'] or '(없음)'} — 모델 이름·로그인·사용량을 확인"))
            return 0 if res["ok"] else 1
    except ValueError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1
    e = review.effective()
    if not e:
        print("[검토 CLI] 연결 안 함 — `review-setup --use codex|claude|agy`")
        return 0
    t = e.get("test") or {}
    print(f"[검토 설정] {e['label']} · 모델 {e['model'] or 'CLI 기본값'} · 사고레벨 {e['effort'] or ('모델 기본' if e['effort_applies'] else '모델 이름에 포함/해당 없음')}"
          + (f" · 시험 {'통과' if t.get('ok') else '실패'}(실제 {t.get('model')}·{t.get('effort')})" if t else " · 시험 아직"))
    print(f"  바꾸기: `{_py_cmd()} review-setup --list` 로 목록을 사람에게 보이고, 고른 값으로 `--model … --effort …` → `--test`")
    return 0


def image_setup_cmd(args: argparse.Namespace) -> int:
    import image_setup
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass
    if getattr(args, "use", None):
        try:
            d = image_setup.save(args.use, getattr(args, "exe", None))
        except ValueError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 1
        print(f"[이미지 생성 방식] {d['route']}로 정했다" + (f" — 실행 파일 {d['exe']}" if d.get("exe") else "")
              + f" (저장: {display_path(image_setup.FILE)})")
        if d["route"] in image_setup.CLI_ROUTES:
            print(f"  다음(권장): 시험 이미지 한 장 — `{_py_cmd()} image-setup --test`")
        return 0
    if getattr(args, "test", False):
        route = image_setup.chosen()
        print(f"[이미지 생성 시험] {route}로 이미지 한 장을 그린다(몇 분 걸린다) ...", flush=True)
        try:
            res = image_setup.run_test(route)
        except ValueError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 1
        if res["ok"]:
            print(f"  ✓ 통과 — {res['px'][0]}x{res['px'][1]} · {res['seconds']}초 · {display_path(Path(res['file']))}")
            print("  이미지를 열어 글자·모양을 눈으로 확인한다.")
        else:
            print(f"  ✗ 실패 — 이미지 {'없음' if not res['file'] else res['px']} · {res['seconds']}초")
            if res.get("why"):
                print(f"  이유: {res['why']}")
            else:
                print(f"  이유를 읽지 못했다. 로그인부터 확인한다(사람이 직접): `{image_setup.INSTALL[route]['login']}` → 다시 `image-setup --test`")
        return 0 if res["ok"] else 1
    det = image_setup.detect()
    cur = image_setup.load()
    print("[이미지 생성 방식 정하기] 이미지를 누가 그릴지 고른다 — CLI 방식(자동)을 권장한다")
    for i, o in enumerate(image_setup.options(det), 1):
        mark = "▶" if o["chosen"] else " "
        rec = " (권장)" if o["recommended"] else ""
        state = ""
        if o["route"] in image_setup.CLI_ROUTES:
            state = f" — {'설치됨 ' + o['exe'] if o['installed'] else '미설치'} → [{o['action']}]"
        print(f" {mark} {i}. {o['route']}{rec}: {o['label']}{state}")
        if o["route"] in image_setup.CLI_ROUTES and not o["installed"]:
            ins = o["install"]
            print(f"       설치: `{ins['cmd']}` (필요: {ins['needs']}) → 로그인은 사람이 `{ins['login']}` · 안내 {ins['doc']}")
    print("  지금: " + image_setup.summary())
    print(f"  고르기: `{_py_cmd()} image-setup --use codex|agy|session|manual`")
    print("  설치는 에이전트가 허락을 받고 대신 하거나, 직접 설치한 뒤 이 명령을 다시 쳐서 다시 찾는다.")
    if not cur:
        print("  (아직 안 정했다 — 정하기 전에는 자동: codex가 있으면 codex, 없으면 수동)")
    return 0


def _py_cmd() -> str:
    return "python proposal_system/scripts/proposal_pipeline.py"


def doctor_cmd(args: argparse.Namespace) -> int:
    import importlib.util
    import shutil as _sh
    import socket
    rows: list[tuple[str, str, str]] = []

    def add(ok: "bool | None", item: str, note: str) -> None:
        rows.append(("✓" if ok else "✗" if ok is False else "·", item, note))

    try:
        import version_check
        _vc = version_check.check(REPO_ROOT)
        add(True if _vc["state"] in ("latest", "ahead") else None, "버전", _vc["text"].removeprefix("버전 "))
    except Exception:
        pass
    v = sys.version_info
    add(v >= (3, 10), "Python", f"{v.major}.{v.minor}.{v.micro}" + ("" if v >= (3, 10) else " — 3.10 이상이 필요하다"))
    for mod, pip, need in (("pptx", "python-pptx", True), ("lxml", "lxml", True), ("PIL", "Pillow", True),
                           ("requests", "requests", False), ("bs4", "beautifulsoup4", False),
                           ("jsonschema", "jsonschema", False), ("fitz", "pymupdf", False),
                           ("playwright", "playwright", False)):
        has = importlib.util.find_spec(mod) is not None
        add(has if need else (True if has else None), f"패키지 {pip}",
            "있음" if has else ("없음 — pip install -r requirements.txt" if need else
                               "없음(선택) — " + ("PDF 레퍼런스 쪽 그림(레퍼런스 표 썸네일·크게 보기·영역)이 비어 보인다 — pip install pymupdf" if pip == "pymupdf" else
                                                 "브라우저 찍기(「맞춤 슬라이드」·「배치 가안」·미리보기)에 쓴다" if pip == "playwright" else
                                                 "나라장터 공고 수집에 쓴다(기업마당 등 다른 곳은 없어도 된다)" if pip in ("requests", "beautifulsoup4") else
                                                 "스키마 검사만 건너뛴다")))
    if importlib.util.find_spec("playwright") is not None:
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                p.chromium.launch().close()
            add(True, "브라우저(chromium)", "실행됨")
        except Exception as exc:
            add(None, "브라우저(chromium)", f"안 열림 — python -m playwright install chromium ({type(exc).__name__})")

    found = [n for n in ("claude", "codex", "gemini", "agy") if _sh.which(n)]
    add(None, "에이전트 CLI(참고)", ", ".join(found) or "감지 없음 — 데스크톱 앱·IDE 안의 에이전트도 된다(셸·파일 쓰기만 되면)")
    entry = [n for n in ("AGENTS.md", "CLAUDE.md", "GEMINI.md") if (REPO_ROOT / n).is_file()]
    add(bool(entry) or None, "에이전트 안내 파일", ", ".join(entry) or "없음(개발 원본이면 정상)")
    import image_setup
    rt = imagedeck.resolve_producer()
    _det = image_setup.detect()
    _seen = f"감지: codex={'있음' if _det.get('codex') else '없음'}, agy={'있음' if _det.get('agy') else '없음'}"
    if not image_setup.chosen():
        add(None, "이미지 생성 방식", f"아직 안 정함(지금은 {rt['route']}) · {_seen} · 정하기: `image-setup`")
    elif rt["route"] != image_setup.chosen():
        add(False, "이미지 생성 방식", f"{image_setup.chosen()}로 정했는데 그 CLI를 못 찾는다 → 지금은 {rt['route']} · "
            f"다시 설치하거나 `image-setup`로 다시 고르기")
    else:
        add(True, "이미지 생성 방식", f"{image_setup.summary()} · {_seen}")
    try:
        kdir = (load_config().get("knowledge") or {}).get("pull_knowledge_dir")
    except Exception:
        kdir = None
    if kdir:
        kp = ((ROOT / kdir) if not Path(kdir).is_absolute() else Path(kdir)).resolve()
        add(kp.is_dir() or None, "지식 폴더", f"{kp}" + ("" if kp.is_dir() else " — 없음(지식 카드 없이도 돈다, 넣으면 더 좋아진다)"))
    import data_key
    _k, _where = data_key.find_key()
    add(True if _k else None, "공고 검색 인증키",
        f"있음({_where})" if _k else
        "없음(선택) — 나라장터 입찰공고 검색에만 필요. 기업마당·NIPA·KOCCA·SMTECH는 키 없이 찾는다. "
        "받는 법 = docs/처음_설정.md 「공고 검색 인증키」")
    with socket.socket() as so:
        busy = so.connect_ex(("127.0.0.1", 8754)) == 0
    add(None, "대시보드 :8754", "이미 떠 있음(재사용)" if busy else "꺼져 있음 — python dashboard/server.py")
    print("[처음 설정 점검] 바꾸는 것은 없다 — 읽기만. 절차 = docs/처음_설정.md")
    for mark, item, note in rows:
        print(f"  {mark} {item}: {note}")
    bad = [r for r in rows if r[0] == "✗"]
    print("  → " + ("막히는 항목 없음. 대시보드를 띄우고 시작하면 된다." if not bad else
                    f"✗ {len(bad)}건을 먼저 고쳐라."))
    return 1 if bad else 0


def freeedit_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)
    if args.list:
        rows = free_edit.listing(run)
        print(f"[자유 수정] {len(rows)}장" + "".join(f"\n  {r['n']}장 ({'슬라이드 전체' if r['kind'] == 'full' else '본문'}) {r['why']}"
                                                   for r in rows))
        return 0
    if not args.slide:
        raise PipelineInputError("freeedit: --slide N 과 --image/--html/--revert 중 하나, 또는 --list")
    try:
        if args.revert:
            done = free_edit.revert(run, args.slide)
            print(f"[자유 수정] {args.slide}장 " + ("원본으로 되돌렸다" if done else "수정본이 없다"))
        elif args.image:
            r = free_edit.apply_image(run, args.slide, args.image, full=args.full, why=args.why or "")
            print(f"[자유 수정] {args.slide}장 수정본: {r['file']}" + "".join(f"\n  [경고] {w}" for w in r["warnings"]))
        elif args.html:
            r = free_edit.apply_html(run, args.slide, args.html, full=args.full, why=args.why or "")
            print(f"[자유 수정] {args.slide}장 수정본(HTML을 찍음): {r['file']}" + "".join(f"\n  [경고] {w}" for w in r["warnings"]))
        else:
            raise PipelineInputError("freeedit: --image / --html / --revert 중 하나")
    except free_edit.FreeEditError as exc:
        raise PipelineInputError(str(exc)) from exc
    _go_imagedeck_compose(run, args)
    print("  조립을 다시 했다 - 12 조립검토가 다시 열린다(사람이 run 화면에서 전후를 보고 승인).")
    return 0


def refboard_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)
    try:
        if args.none:
            _pool = ref_board.pool(run)
            if _pool and not getattr(args, "anyway", False):
                print(f"[SURFACE] [「레퍼런스 배정표」] 사람이 「배치」로 확정한 레퍼런스 {len(_pool)}쪽이 있어 배정표를 만든다 - 안 만들면 어느 슬라이드가 어느 쪽을 따를지 사람이 고를 수 없다.\n"
                      f"  사람이 안 하겠다고 했으면: refboard --none --anyway --run {run.name}")
                return 2
            d = run / ref_board.DIRNAME
            d.mkdir(exist_ok=True)
            (d / "declined").write_text(dt.datetime.now().isoformat(timespec="seconds") + "\n", encoding="utf-8")
            print("[「레퍼런스 배정표」] 안 하기로 기록했다 - 다시 묻지 않는다. 「슬라이드 배치」가 정한다."
                  + (f" 확정한 「배치」 레퍼런스 {len(_pool)}쪽은 배치 프롬프트에 목록으로 싣는다." if _pool else ""))
            return 0
        if args.bundle:
            import page_structure
            if page_structure.needed(run) or page_structure.awaiting_pick(run):
                print(f"[SURFACE] [「레퍼런스 배정표」] 아직 묶지 않았다: 06 쪽 구조가 먼저다 - "
                      + ("구조 읽기(page_structure.json)를 먼저 하라" if page_structure.needed(run)
                         else "사람이 run 화면 「쪽 구조」에서 부제 줄을 고른 뒤") + f" (status --run {run.name})")
                return 2
            _pw = ref_board.pending_refs_warning(run)
            if _pw and not getattr(args, "anyway", False):
                print(f"[SURFACE] [「레퍼런스 배정표」] 아직 묶지 않았다: {_pw}\n"
                      f"  레퍼런스 없이 묶기로 사람이 정했으면: refboard --bundle --anyway --run {run.name}")
                return 2
            out = ref_board.write_prompt(run)
            print(f"[「레퍼런스 배정표」] 프롬프트: {display_path(out)} - 에이전트가 답을 {ref_board.BOARD_FILE}(run 루트)로 쓰고 "
                  f"refboard --apply --run {run.name}")
            return 0
        if args.apply:
            folder = journey_folders.folder_path(run, "06")
            rep = ref_board.apply(run, folder if folder.is_dir() else None)
            for w in rep["warnings"]:
                print(f"[SURFACE] {w}")
            if rep["errors"]:
                for e in rep["errors"]:
                    print(f"[INVALID] {e}", file=sys.stderr)
                return 2
            print(f"[「레퍼런스 배정표」] {display_path(rep['view'])} - 사용자에게 보여 주고 채팅으로 한 번 물어라: "
                  "「추천대로 갈까요, 바꿀 장이 있나요(예: 2장은 b)?」")
            print(f"  답 적기: refboard --pick rec|2=b,5=a --run {run.name}")
            return 0
        if args.pick:
            chosen = ref_board.pick(run, args.pick)
            _sw = ref_board.sync_slide_form(run)
            if _sw:
                print(f"[「레퍼런스 배정표」] {', '.join(_sw)}장은 「맞춤 슬라이드」로 바꿨다(레퍼런스 배치를 따르도록 — 슬라이드별 그리는 방식 갱신).")
            folder = journey_folders.folder_path(run, "06")
            ref_board.apply(run, folder if folder.is_dir() else None)
            print(f"[「레퍼런스 배정표」] {len(chosen)}장 방식 확정: "
                  + ", ".join(f"{n}{k}" for n, k in sorted(chosen.items(), key=lambda x: int(x[0]) if x[0].isdigit() else 0)))
            if (run / "deck.json").is_file() and not (run / "wireframe.json").is_file():
                wireframe_cmd(_ns(run_dir=str(run), bundle=True, wf_apply=False, file=None, pack="core", skins=None))
                print("  「슬라이드 배치」 프롬프트를 다시 만들었다 - 고른 방식과 스케치가 그 슬라이드 아래에 실렸다.")
            elif (run / "wireframe.json").is_file():
                print("  「슬라이드 배치」가 이미 있다 - 바꾼 슬라이드를 다시 정하려면 wireframe --bundle 후 그 슬라이드를 고쳐 wireframe --apply.")
            return 0
    except ref_board.RefBoardError as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 2
    print("[ERROR] --bundle · --apply · --pick · --none 중 하나를 주어라", file=sys.stderr)
    return 2


def _write_skeleton_patch_prompt(run: Path) -> "list[str]":
    wf_path, deck_path = run / "wireframe.json", run / "deck.json"
    if not (wf_path.is_file() and deck_path.is_file()):
        return []
    br, wf_mod = _body_refs(), _wireframe_mod()
    wf = wf_mod.load(wf_path)
    nums = list(br.unreflected(run, wf))
    if not nums:
        return []
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    part = {**deck, "slides": [s for s in deck.get("slides", []) if str(s.get("slide_id")) in nums]}
    base = wf_mod.build_prompt(part, None, run=run, profile=gates.load_config(run)["profile"],
                               layout_notes=_layout_notes(run))
    base += "\n\n" + diagram.wireframe_block(part) if diagram.asked(run) else ""
    out = run / br.PATCH_PROMPT
    out.parent.mkdir(exist_ok=True)
    write_text(out, br.patch_prompt(base, nums, wf))
    return nums


def _apply_skeleton_patch(run: Path, args: argparse.Namespace) -> None:
    br, wf_mod = _body_refs(), _wireframe_mod()
    patch_path, wf_path, deck_path = run / br.PATCH_NAME, run / "wireframe.json", run / "deck.json"
    if not patch_path.is_file():
        return
    if not (wf_path.is_file() and deck_path.is_file()):
        raise PipelineInputError(f"{br.PATCH_NAME}은 전체 「슬라이드 배치」(wireframe.json)가 있어야 적용할 수 있다")
    try:
        patch = json.loads(patch_path.read_text(encoding="utf-8"))
        merged, nums = br.merge_patch(run, wf_mod.load(wf_path), patch)
    except json.JSONDecodeError as exc:
        raise PipelineInputError(f"{br.PATCH_NAME} 형식 오류: {exc}") from exc
    except br.BodyRefError as exc:
        raise PipelineInputError(str(exc)) from exc
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    errors = wf_mod.validate(merged, deck)["errors"] + (diagram.check(merged, deck, diagram.asked_relations(run)) if diagram.asked(run) else [])
    k_errors, _ = knowledge_ledger.validate_knowledge_used(patch, "wireframe")
    if errors or k_errors:
        raise PipelineInputError(f"{br.PATCH_NAME} 검증 실패 - 적용하지 않았다:\n  - " + "\n  - ".join(errors + k_errors))

    used = merged.get("knowledge_used")
    if isinstance(used, dict):
        merged["knowledge_used"] = {k: (used.get(k) or []) + [x for x in patch["knowledge_used"].get(k) or []
                                                              if x not in (used.get(k) or [])]
                                    for k in ("cards", "web")}

    for s in deck.get("slides", []):
        if str(s.get("slide_id")) in nums:
            for k in wf_mod._MERGE_KEYS:
                if k != "message_type":
                    s.pop(k, None)
    write_text(deck_path, json.dumps(deck, ensure_ascii=False, indent=2))
    write_text(wf_path, json.dumps(merged, ensure_ascii=False, indent=2))
    _go_wireframe(run, args, apply=True)
    br.archive_patch(run)
    print(f"[본문 레퍼런스] 슬라이드 {imagedeck.background_plan.fmt_slides(nums)}의 「슬라이드 배치」만 다시 정했다(나머지 슬라이드는 그대로).")
    if (run / imagedeck.MANIFEST_NAME).is_file():
        _go_imagedeck_bundle(run, args)
        _warn_drawn(run, nums)


def _warn_drawn(run: Path, nums: "list[str]") -> None:
    try:
        slides = json.loads((run / imagedeck.MANIFEST_NAME).read_text(encoding="utf-8")).get("slides") or []
    except (OSError, json.JSONDecodeError):
        return
    old = [s["out_name"] for s in slides if str(s.get("n")) in nums and s.get("out_name")
           and (run / imagedeck.SLIDES_DIR / s["out_name"]).is_file()]
    if old:
        print(f"[SURFACE] 이미 그린 이미지는 옛 프롬프트의 것이다: {', '.join(old)} - 다시 그리려면 "
              f"{imagedeck.SLIDES_DIR}/ 밖으로 옮긴 뒤 생산하라.")


def _ask_body_refs(run: Path) -> None:
    if pipeline_state.render_route(run)[0] != "image_infographic" or _body_refs().load(run)["asked"]:
        return
    print(f"\n[본문 레퍼런스] 「슬라이드 배치」를 정하기 전에 사용자에게 채팅으로 한 번 물어라: 「{_body_refs().ASK}」")
    print(f"  있으면: imagedeck --body-ref <이미지|PDF> --as 화풍|구성|둘다 --to <장 번호|all> [--pages N] "
          f"[--note \"..\"] --run {run.name} (구성은 장 번호 필수, 「슬라이드 배치」 프롬프트가 저절로 다시 만들어진다)")
    print(f"  없거나 답이 없으면: imagedeck --body-ref-none --run {run.name} 하고 그대로 진행한다.")
    print(f"  사람이 웹에서 넣는다면: PDF를 쪽마다 보고 쓰임새 추천을 {run / 'ref_suggest.json'}에 적어 두라 — "
          "{\"source\": \"PDF 경로\", \"pages\": {\"1\": [\"look\"], \"4\": [\"layout\"], \"8\": [\"layout\", \"style\"]}, "
          "\"note\": \"한 줄\"} (쓰임새 = look·layout·style·drawn, 쪽은 PDF 실제 쪽). 웹이 그 추천을 미리 골라 보여 주고, "
          "사람이 「넣기」를 누른다. 지금 단계와 상관없이 이 파일을 어디에 쓸지 **쓰임새 전부를 한 번에** 추천하라 — 06(「슬라이드 배치」)은 구성만 쓰지만 「이미지 화풍」·상자·「전체 디자인」·「맞춤 슬라이드 참고」도 지금 넣어 두면 07 테마·08 그림 프롬프트·09 그림이 그대로 가져다 쓴다(06에서 안 쓴다고 빼지 말 것). 「이미지 화풍」은 삽화만 잘라야 잘 먹힌다 — 쪽 값을 {\"uses\": [..], \"crops\": "
          "[{\"x\": 0.05, \"y\": 0.3, \"w\": 0.4, \"h\": 0.5, \"use\": \"style\"}]}로(쪽 비율 0~1, 조금 넉넉히).")


def _produce_todo(run: Path) -> list[dict]:
    try:
        doc = json.loads((run / imagedeck.MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [s for s in doc.get("slides") or [] if s.get("render") != "html"
            and not (run / imagedeck.SLIDES_DIR / s["out_name"]).exists()]


def _produce_ai(run: Path, todo: list[dict]) -> list[dict]:
    return [s for s in todo if s.get("render") != "html_form"
            and (s.get("render") != "capture" or imagedeck.capture_slides.mode(run, s["n"]) == "ai")]


def _produce_plan_plain(run: Path, route: dict) -> int:
    todo = _produce_todo(run)
    ai = _produce_ai(run, todo)
    rest = len(todo) - len(ai)
    print(f"[생산 계획] AI가 그리는 슬라이드 {len(ai)}개 · 방식 {imagedeck.producer_label(route['route'])}"
          + (f" (그 밖에 {rest}개는 AI 그림이 아니다 — HTML을 찍거나 실제 캡처를 조립)" if rest else ""))
    if route["route"] == "agy":
        secs = []
        try:
            for line in (run / imagedeck.PRODUCE_LOG).read_text(encoding="utf-8").splitlines():
                d = json.loads(line)
                if d.get("model") == "agy" and d.get("result") == "generated":
                    secs.append(float(d["seconds"]))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        print("  agy는 한 장씩만 그린다(동시에 여러 장·슬라이드별 모델·사용량 확인은 codex에서만 된다)")
        if ai:
            print(f"  이미지 생성 호출은 {len(ai)}~{len(ai) * 2}번 예상(agy가 한 장에 한 번 더 그릴 수 있다). 사용 한도가 차면 멈추고 알린다")
        print(f"  예상 시간: 약 {-(-len(ai) * sum(secs) / len(secs) // 60):.0f}분(이 run에서 그린 {len(secs)}장 평균)" if secs
              else "  예상 시간: 이 run에서 그린 기록이 아직 없어 말할 수 없다")
    print("  아직 아무것도 그리지 않았다 — 그리려면 `imagedeck --produce`")
    if route["route"] == "agy":
        print(_ask_limit("agy"))
    return 0


def _produce_plan(run: Path, model: str) -> int:
    cu = imagedeck.codex_usage
    todo = _produce_todo(run)
    ai = _produce_ai(run, todo)
    rest = len(todo) - len(ai)
    print(f"[생산 계획] AI가 그리는 슬라이드 {len(ai)}개 · 모델 {model}"
          + (f" (그 밖에 {rest}개는 AI 그림이 아니다 — HTML을 찍거나 실제 캡처를 조립)" if rest else ""))
    _model_plan_report(run, model)
    for jobs in (1, 2, cu.MAX_JOBS):
        print(f"  {'한 장씩' if jobs == 1 else f'동시에 {jobs}장'}: 약 {-(-cu.estimate(len(ai), jobs) // 60)}분")
    try:
        u = cu.probe(model)
        print(f"  지금 사용량: {cu.describe(u)}")
    except cu.UsageStop as exc:
        print(f"  지금 사용량: 읽지 못했다 - {exc}")
    print(_ask_limit("codex"))
    return 0


def _model_plan_report(run: Path, default: str) -> None:
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    import codex_runner
    plan = imagedeck.load_model_plan(run)
    if codex_runner.is_luna(default):
        print(f"  [경고] {default}는 luna 계열이다 - 2026-09-30 비교에서 실패가 3번 쌓여 기본 후보에서 뺐다.")
    if not (plan["slides"] or plan["by_kind"]):
        return
    groups: dict[str, list[str]] = {}
    for s in _produce_todo(run):
        model, why = imagedeck.model_for(run, s["n"], default, plan)
        groups.setdefault(f"{model} ({why})", []).append(str(s["n"]))
    for label, ns in groups.items():
        print(f"  슬라이드별 모델: {label} - 슬라이드 {', '.join(ns)}")
    bad = sorted({m for m in [*plan["slides"].values(), *plan["by_kind"].values()] if codex_runner.is_luna(m)})
    if bad:
        print(f"  [경고] luna 계열({', '.join(bad)})이 슬라이드별 모델에 있다 - 실패가 쌓였던 모델이다. 바꾸려면 --slide-model")


def _ask_limit(route: str) -> str:
    tail = ("\n  기다리면 몇 시간 걸릴 수 있다 — 명령을 백그라운드로 돌리고, 그동안 컴퓨터를 켜 두고 절전을 끄라고 알린다. "
            "꺼졌으면 같은 명령을 다시 치면 남은 장부터 그린다.")
    if route == "codex":
        return ("[사용 한도] 사용자에게 채팅으로 함께 물어라: 「사용 한도를 몇 % 남길까요(기본 20%)? 거기에 닿으면 풀릴 때까지 기다렸다 이어 그릴까요, "
                "멈출까요?」 → `--keep 20 --on-limit wait|stop` (답이 없으면 20% 남기고 기다린다)" + tail)
    return ("[사용 한도] 사용자에게 채팅으로 함께 물어라: 「사용 한도가 차면 풀릴 때까지 기다렸다 이어 그릴까요, 멈출까요?」 → "
            "`--on-limit wait|stop` (답이 없으면 기다린다. agy는 이미지 한도가 얼마나 남았는지 알려 주지 않아 몇 % 남기기는 안 된다)" + tail)


def _ask_produce_mode(run: Path) -> None:
    if not _produce_todo(run):
        return
    route = imagedeck.resolve_producer()["route"]
    if route != "codex":
        print(f"\n[생산 방식] {imagedeck.producer_label(route)} — 슬라이드 수는 `imagedeck --produce-plan --run {run.name}`"
              "(보기만, 그리지 않는다). 한 장씩 그리므로 동시에 몇 장 만들지는 묻지 않는다. 프롬프트 확인을 마친 뒤 만든다.")
        if route == "agy":
            print("  " + _ask_limit("agy"))
        return
    print(f"\n[생산 방식] 이미지를 만들기 전에 `imagedeck --produce-plan --run {run.name}`으로 슬라이드 수·예상 시간·남은 "
          "사용량을 보고, 사용자에게 채팅으로 한 번 물어라: 「한 장씩 만들까요(느리지만 중간에 멈추고 다시 하기 쉽습니다), "
          f"동시에 여러 장 만들까요(빠르지만 사용량이 한꺼번에 듭니다, 최대 {imagedeck.codex_usage.MAX_JOBS}장)?」")
    print(f"  한 장씩: imagedeck --produce --run {run.name}  ·  동시에: imagedeck --produce --jobs N --run {run.name} "
          "(답이 없으면 한 장씩)")
    print("  " + _ask_limit("codex"))


def _theme_report(rep: dict) -> None:
    for w in rep.get("warnings") or []:
        if "맞춤 테마" in w:
            print(f"  [주의] {w}")


def _notes_report(rep: dict) -> None:
    moved = rep.get("notes_moved") or []
    if moved:
        print(f"  발표자 노트: 화면에 없는 본문 글 {sum(c for _, c in moved)}줄을 노트로 보냈다 - 슬라이드 "
              + ", ".join(f"{n}({c}줄)" for n, c in moved)
              + (" (본문 글 전부를 노트에 싣는 중)" if rep.get("notes_mode") == "all" else ""))


def _capture_entries(run: Path) -> list[dict]:
    try:
        doc = json.loads((run / imagedeck.MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return [s for s in doc.get("slides") or [] if s.get("render") == "capture"]


def _ask_capture_mode(run: Path) -> None:
    caps = _capture_entries(run)
    if not caps or imagedeck.capture_slides.asked(run):
        return
    nums = imagedeck.background_plan.fmt_slides([s["n"] for s in caps])
    print(f"\n[캡처 슬라이드] 사용자에게 채팅으로 한 번 물어라: 「{nums}장은 실제 화면 캡처로 만든 초안이 08 화면에 있습니다. "
          "그대로 쓸까요, 글과 둘레를 AI로 다시 그릴까요? 장마다 다르게 하셔도 됩니다(캡처는 어느 쪽이든 원본 그대로).」")
    print(f"  AI로: imagedeck --capture-ai <장 번호|all> --run {run.name}  ·  그대로: imagedeck --capture-engine "
          f"<장 번호|all> --run {run.name} (답이 없으면 그대로 쓴다)")


def _capture_mode_cmd(run: Path, args: argparse.Namespace) -> int:
    cs, fmt = imagedeck.capture_slides, imagedeck.background_plan.fmt_slides
    caps = {str(s["n"]): s for s in _capture_entries(run)}
    if not caps:
        raise PipelineInputError("실제 캡처를 쓰는 장이 없다(먼저 imagedeck --bundle).")
    rebundle = False
    for spec, value in ((getattr(args, "capture_ai", None), "ai"), (getattr(args, "capture_engine", None), "engine")):
        if not spec:
            continue
        try:
            nums = list(caps) if spec.strip() == "all" else imagedeck.background_plan.parse_slides(spec)
        except imagedeck.background_plan.BackgroundPlanError as exc:
            raise PipelineInputError(str(exc)) from exc
        bad = [n for n in nums if n not in caps]
        if bad:
            raise PipelineInputError(f"캡처 장이 아니다: {', '.join(bad)} (캡처 장: {fmt(list(caps))})")
        cs.choose(run, nums, value)
        print(f"[캡처 슬라이드] {fmt(nums)}장 = " + ("AI로 다시 그린다" if value == "ai" else "초안을 그대로 쓴다"))
        for n in nums:
            if value == "ai" and not cs.has_ai(run, caps[n]):
                rebundle = True
            elif (run / cs.ENGINE_DIR / caps[n]["out_name"]).is_file():
                why = cs.place(run, caps[n])
                print(f"  {why}" if why else f"  슬라이드 {n}: 보관해 둔 이미지로 바꿔 놓았다 - 수거 확인(--collect)을 다시 하라.")
    if rebundle:
        _go_imagedeck_bundle(run, args)
        print("  다음: 08 확인 뒤 imagedeck --produce가 이 장들을 그린다. 초안은 그대로 보관된다.")
    return 0


def _body_ref_cmd(run: Path, args: argparse.Namespace) -> int:
    br = _body_refs()
    touched: list[dict] = []
    try:
        if getattr(args, "body_ref", None):
            touched = br.add(run, args.body_ref, getattr(args, "body_as", None) or "", args.ref_to,
                             pages=_parse_pages(args), note=getattr(args, "body_note", None) or "")
            try:
                import ref_table
                for it in touched:
                    m = re.search(r"_p(\d{2})", str(it.get("file") or ""))
                    for role in it.get("roles") or []:
                        ref_table.record(run, args.body_ref, int(m.group(1)) if m else 0, role, None,
                                         [{"use": role, "key": str(it.get("id"))}])
            except Exception:
                pass
            print(f"[본문 레퍼런스] {len(touched)}건 기록" + ("" if touched else " (이미 있던 항목이라 메모만 갱신)"))
        elif getattr(args, "body_ref_drop", None):
            touched = [br.drop(run, args.body_ref_drop)]
            print(f"[본문 레퍼런스] 뺐다: {br.describe(touched[0])}")
            if "layout" in touched[0]["roles"] and (run / "wireframe.json").is_file():
                print("  [주의] 이 이미지를 보고 정한 「슬라이드 배치」는 그대로 남아 있다. 「슬라이드 배치」도 바꾸려면 wireframe --bundle부터 다시 한다.")
        elif getattr(args, "body_ref_none", False):
            br.record_none(run)
            print("[본문 레퍼런스] 없음으로 적었다 - 다시 묻지 않는다.")
        items = br.load(run)["items"]
        for i in items:
            print(f"  {br.describe(i)}")
        if not touched:
            return 0
        if any("layout" in i["roles"] for i in touched):
            if (run / "wireframe.json").is_file():
                nums = _write_skeleton_patch_prompt(run)
                if nums:
                    print(f"  슬라이드 {imagedeck.background_plan.fmt_slides(nums)}의 「슬라이드 배치」를 다시 정해야 한다 - 프롬프트: "
                          f"{run / br.PATCH_PROMPT}")
                    print(f"  직결 세션: 프롬프트대로 {br.PATCH_NAME}을 저장하고 go --run {run.name} "
                          "(그 장의 「슬라이드 배치」와 그림 프롬프트만 바뀐다)")
                    return 0
            elif (run / "wireframe_prompt" / "prompt.md").is_file():
                wireframe_cmd(_ns(run_dir=str(run), bundle=True, wf_apply=False, file=None))
        if (run / imagedeck.MANIFEST_NAME).is_file():
            _go_imagedeck_bundle(run, args)
            _warn_drawn(run, [str(n) for i in touched for n in (
                br._slides_of(run) if i["slides"] == "all" else i["slides"])])
    except br.BodyRefError as exc:
        raise PipelineInputError(str(exc)) from exc
    return 0


def wireframe_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run_dir, must_exist=True)
    wf_mod = _wireframe_mod()
    deck_path = run / "deck.json"
    if not deck_path.exists():
        raise PipelineInputError(f"deck.json 없음: {deck_path} (내용 동결 전 — [1]~[2]를 먼저)")
    deck = json.loads(deck_path.read_text(encoding="utf-8"))

    if args.bundle:
        mm_path = run / "message_map.json"
        mm = json.loads(mm_path.read_text(encoding="utf-8")) if mm_path.exists() else None
        kc_profile = gates.load_config(run)["profile"]
        prompt = wf_mod.build_prompt(deck, mm, run=run, profile=kc_profile, layout_notes=_layout_notes(run))
        _motion = deck_form.wireframe_block(run)
        _per_slide = slide_form.wireframe_block(run)
        import page_structure
        for _b in (_per_slide, page_structure.board_block(run).strip(), ref_board.leftover_block(run), diagram.wireframe_block(deck)):
            if _b:
                _motion = (_motion + "\n\n" + _b) if _motion else _b
        if _motion:
            prompt = prompt.replace("## 출력 스키마", _motion + "\n\n## 출력 스키마", 1) \
                if "## 출력 스키마" in prompt else prompt + "\n\n" + _motion
        out_dir = run / "wireframe_prompt"
        out_dir.mkdir(exist_ok=True)
        write_text(out_dir / "prompt.md", prompt)
        _record_state(run, "wireframe_bundle", artifacts={"prompt": str(out_dir / "prompt.md")},
                      deck_sha=pipeline_state.file_sha(deck_path),
                      picks_sha=pipeline_state.wireframe_picks_sha(run))
        print(f"[WIREFRAME BUNDLE] {display_path(out_dir / 'prompt.md')} "
              f"(slides={len(deck.get('slides', []))}) — 결정기(LLM)에 주고 wireframe.json을 run 루트에 수거")
        if not getattr(args, "wf_apply", False):
            return 0

    if getattr(args, "wf_apply", False):
        wf_path = rel_or_abs(args.file) if getattr(args, "file", None) else run / "wireframe.json"
        if not wf_path.exists():
            raise PipelineInputError(f"wireframe.json 없음: {wf_path} (--bundle로 프롬프트를 만들어 결정기에 주고 수거하라)")
        wf = wf_mod.load(wf_path)
        validation = wf_mod.validate(wf, deck)
        if diagram.asked(run):
            validation["errors"] += diagram.check(wf, deck, diagram.asked_relations(run))
        for w in validation["warnings"]:
            print(f"[SURFACE] {w}", file=sys.stderr)
        import relation
        for _n, _r in relation.rows(run).items():
            if _r["state"] == "dropped":
                print(f"[SURFACE] {_n}장: {relation.dropped_line(_r)}")
        if validation["errors"]:
            for e in validation["errors"]:
                print(f"[INVALID] {e}", file=sys.stderr)
            raise PipelineInputError(f"wireframe 검증 실패({len(validation['errors'])}건) — 적용 중단")

        k_errors, k_warnings = knowledge_ledger.validate_knowledge_used(wf, "wireframe")
        if k_errors:
            raise PipelineInputError(
                "wireframe 지식 보고 검증 실패(차단):\n  - " + "\n  - ".join(k_errors)
                + f"\n  {wf_path} 의 knowledge_used를 채우고(빈 배열도 명시) 다시 적용하라."
            )
        for w in k_warnings:
            print(f"[SURFACE] {w}", file=sys.stderr)
        knowledge_ledger.record(run, "wireframe", wf.get("knowledge_used") if isinstance(wf, dict) else None,
                                 source_file=str(wf_path))
        _record_knowledge_gaps(run, validation["catalog_gap"], "wireframe")
        for why in _body_refs().unreflected(run, wf).values():
            print(f"[SURFACE] {why}")

        if not (run / "deck.pre_wireframe.json").exists():
            write_text(run / "deck.pre_wireframe.json", deck_path.read_text(encoding="utf-8"))
        applied = wf_mod.merge_into_deck(deck, wf, base=json.loads(read_text(run / "deck.pre_wireframe.json")))
        write_text(deck_path, json.dumps(deck, ensure_ascii=False, indent=2))
        *_, render_html = _app_modules()
        html_path = run / "deck.html"
        skins = _design_skins(run, args)
        rep = render_html(deck, args.pack, html_path, skins=skins)
        _write_doc_view(deck, run)

        gate_path = run / "gating_report.json"
        if gate_path.exists():
            report = json.loads(gate_path.read_text(encoding="utf-8"))
            report["wireframe"] = wf_mod.gating_block(wf, validation)
            axes = report.get("applied_axes") or {}
            html_axis = axes.get("html") if isinstance(axes.get("html"), dict) else {}
            html_axis.update({
                "wireframe": True, "wireframe_slides": applied,

                "skins": list(skins) if skins else html_axis.get("skins") or [],
                "updated_by": "wireframe --apply",
                "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
            })
            axes["html"] = html_axis
            report["applied_axes"] = axes
            render_block = report.get("render") or {}
            render_block["html"] = rep
            report["render"] = render_block


            report["design_checks"] = _browser_design_checks(html_path)
            _rhythm = _compute_length_rhythm(deck)
            if _rhythm is not None:
                report["length_rhythm"] = _rhythm
            write_text(gate_path, json.dumps(report, ensure_ascii=False, indent=2))
            over = _overflow_slides(report.get("design_checks"))
            if over:
                print(f"[SURFACE] 화면 밖으로 넘친 슬라이드: {', '.join(over)} - 「슬라이드 배치」 검토에서 그 슬라이드의 배치를 바꿔라"
                      "(예: 위아래 나눔 → 좌우 나눔)")
        else:
            print(f"[WARN] gating_report.json 없음 — wireframe 블록 기록 생략: {gate_path}", file=sys.stderr)
        _record_state(
            run, "wireframe_apply",
            artifacts={"wireframe": str(wf_path), "html": rep["out"]},
            slides_applied=applied, warnings=len(rep.get("warnings", [])),
            rule_warnings=len(validation["warnings"]), catalog_gap=len(validation["catalog_gap"]),
            unique_combos=(validation["stats"] or {}).get("unique_combos"),
            wf_sha=pipeline_state.file_sha(wf_path),
        )
        print(f"[WIREFRAME APPLIED] {display_path(wf_path)} → {rep['out']} "
              f"(slides={applied}, combos={(validation['stats'] or {}).get('unique_combos')}, "
              f"rule_warnings={len(validation['warnings'])}, gap={len(validation['catalog_gap'])})")
        kc = knowledge_ledger.stage_counts(run, "wireframe")
        print(f"  지식: 카드 {kc['cards']} · 웹 {kc['web']}건")
        return 0

    raise PipelineInputError("wireframe: --bundle 또는 --apply 중 하나를 지정하라")


def _design_spec_mod():
    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))
    import design_spec as ds_mod
    return ds_mod


def refine_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run_dir, must_exist=True)
    handoff_ack = _require_human_ack(run, "design_refs") if args.handoff else None
    ds_mod = _design_spec_mod()
    deck_path = run / "deck.json"
    if not deck_path.exists():
        raise PipelineInputError(f"deck.json 없음: {deck_path} (렌더 전 — [1]~[4] 기본 디자인을 먼저)")
    deck = json.loads(deck_path.read_text(encoding="utf-8"))

    if args.bundle:
        brief = design_brief.load(run)
        wf_path = run / "wireframe.json"
        wf = json.loads(wf_path.read_text(encoding="utf-8")) if wf_path.exists() else None
        gate_path = run / "gating_report.json"
        gating = json.loads(gate_path.read_text(encoding="utf-8")) if gate_path.exists() else None
        prompt = ds_mod.build_prompt(run, deck, design_brief=brief, wireframe=wf, gating=gating)
        out_dir = run / "refine_prompt"
        out_dir.mkdir(exist_ok=True)
        write_text(out_dir / "prompt.md", prompt)
        _record_state(run, "refine_bundle", artifacts={"prompt": str(out_dir / "prompt.md")})
        print(f"[고도화 번들] {display_path(out_dir / 'prompt.md')} "
              f"(slides={len(deck.get('slides', []))}) - 명세자(LLM)에 주고 design_spec.json을 run 루트에 수거")
        return 0

    if args.collect:
        spec_path = rel_or_abs(args.file) if getattr(args, "file", None) else run / "design_spec.json"
        if not spec_path.exists():
            raise PipelineInputError(f"design_spec.json 없음: {spec_path} (refine --bundle 먼저)")
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        validation = ds_mod.validate(spec, deck)
        if validation["errors"]:
            for e in validation["errors"]:
                print(f"[INVALID] {e}", file=sys.stderr)
            raise PipelineInputError(f"design_spec 검증 실패({len(validation['errors'])}건) — 적용 중단")
        for w in validation["warnings"]:
            print(f"[SURFACE] {w}")
        for g in validation["catalog_gap"]:
            print(f"[SURFACE] catalog_gap: {g}")
        manifest = ds_mod.collect_refs(run, spec)
        _record_knowledge_gaps(run, manifest.get("catalog_gap") or [], "refine")

        note_path = None
        try:
            note_path = curate.open_intake(run)
        except Exception as exc:
            print(f"[WARN] 참고자료 반입 통로 준비 실패: {exc}", file=sys.stderr)
        stats = validation["stats"]
        _record_state(
            run, "refine_collect",
            catalog_gap=len(manifest.get("catalog_gap") or []),
            content_gaps=stats.get("content_gaps", 0),
            slides_spec=stats.get("slides_spec", 0),
            refs=sum(len(v) for v in (manifest.get("per_slide") or {}).values()),
        )
        print(f"[고도화 체크포인트] {display_path(run / 'design_spec.json')} + "
              f"{display_path(run / 'design_refs')} 를 검토·조정하라. "
              f"확정 후: refine --run {run.name} --handoff")
        if note_path is not None:
            print(f"  [참고자료] 이 덱에 참고할 파일·링크가 있으면 {display_path(note_path)} 안내대로 넣어라(선택).")
        return 0

    if args.handoff:
        spec_path = run / "design_spec.json"
        manifest_path = run / "design_refs" / "refs_manifest.json"
        if not spec_path.exists() or not manifest_path.exists():
            raise PipelineInputError(
                f"design_spec.json 또는 design_refs/refs_manifest.json 없음 — refine --collect 먼저"
            )
        spec = ds_mod.load(run)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        try:
            user_refs = curate.scan_intake(run)
        except Exception as exc:
            print(f"[WARN] 참고자료 스캔 실패: {exc}", file=sys.stderr)
            user_refs = None
        prompt = ds_mod.build_handoff(run, spec, manifest, user_refs=user_refs)
        out_dir = run / "refine_handoff"
        out_dir.mkdir(exist_ok=True)
        write_text(out_dir / "prompt.md", prompt)
        _record_state(run, "refine_handoff", artifacts={"prompt": str(out_dir / "prompt.md")})
        if handoff_ack is not None:
            pipeline_state.clear_checkpoint(run, "design_refs")
        print(f"[고도화 핸드오프] {display_path(out_dir / 'prompt.md')} - 실행자(Claude Design 등)에게 전달. "
              f"산출물 회수: (A) design_overrides.json 확장 → `stage9 --run {run.name} --apply` "
              f"또는 (B) 완성 HTML → `approve --run {run.name} --ingest <html>`")
        return 0

    raise PipelineInputError("refine: --bundle / --collect / --handoff 중 하나를 지정하라")


def curate_cmd(args: argparse.Namespace) -> int:
    if getattr(args, "curate_sync_master", False):
        if not getattr(args, "run_dir", None):
            raise PipelineInputError("curate --sync-master: --run <run>을 지정하라")
        run = _render_run_dir(args.run_dir, must_exist=True)
        res = curate.sync_master_assets(run)
        print(f"[SYNC MASTER] {res['dest']}")
        if res["copied"]:
            print(f"  복사됨: {', '.join(res['copied'])}")
        if res["missing"]:
            print(f"  [WARN] 원본 없음(건너뜀): {', '.join(res['missing'])}")
        return 0

    if getattr(args, "refs", False):
        if not getattr(args, "run_dir", None):
            raise PipelineInputError("curate --refs: --run <run>을 지정하라")
        run = _render_run_dir(args.run_dir, must_exist=True)
        note = curate.open_intake(run)
        scanned = curate.scan_intake(run)
        print(f"[참고자료 통로] {display_path(note)} — 파일은 폴더에 넣고, 링크는 이 파일에 붙여라(선택).")
        print(f"  현재 반입: 파일 {len(scanned['files'])} · 링크 {len(scanned['links'])}")
        for f in scanned["files"]:
            print(f"   - 파일 {f}")
        for u in scanned["links"]:
            print(f"   - 링크 {u}")
        return 0

    if getattr(args, "curate_register", None):
        res = curate.register(args.curate_register, kind=getattr(args, "kind", None))
        print(f"[창고에 담김] {res['kind']} '{res['id']}' → {res['dest']}")
        print(f"  라이브러리 갱신: {display_path(curate.MANIFEST_MD)}")
        return 0


    res = curate.write_manifest()
    c = res["counts"]
    print(f"[큐레이션 라이브러리] 스킨 {c['skins']} · 가이드 {c['guides']} · 창고보관 {c['registered']}")
    print(f"  → {res['md']} (전부 선택 사항 — 안 골라도 덱은 무채 core로 나온다)")
    for e in res["entries"]:
        mark = "✅" if e.get("registered") else "  "
        warn = "" if e.get("exists", True) else " ⚠️원본없음"
        print(f"   {mark} [{e['kind']}] {e['id']}{warn}")
    return 0


def _slug_institution(name: str) -> str:
    ascii_only = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_")
    if ascii_only:
        return ascii_only.lower()
    return re.sub(r"\s+", "_", name.strip()) or "institution"


def _guess_institution_from_analysis(run: Path) -> "str | None":
    analysis_dir = run / "analysis"
    if not analysis_dir.is_dir():
        return None
    cards = sorted(analysis_dir.glob("*_분석카드.md"))
    if not cards:
        return None
    text = cards[0].read_text(encoding="utf-8", errors="replace")
    m = re.search(r"\|\s*발주처\s*\|\s*([^|\n(]+)", text)
    return m.group(1).strip() if m else None


def _research_bundle(run: Path, args: argparse.Namespace) -> Path:
    ir_mod = _institution_research_mod()
    institution = (args.institution or _guess_institution_from_analysis(run)
                   or pipeline_state.notice_institution(run))
    if not institution:
        raise PipelineInputError(
            "기관명을 추정하지 못했다 — run/analysis/에 '발주처' 행이 있는 분석카드도, brief.md에 '기관:' 줄도 없다. "
            "--institution <기관명>으로 명시하라."
        )
    analysis_md = None
    analysis_dir = run / "analysis"
    if analysis_dir.is_dir():
        cards = sorted(analysis_dir.glob("*_분석카드.md"))
        if cards:
            analysis_md = cards[0].read_text(encoding="utf-8", errors="replace")
    if analysis_md is None and (run / "brief.md").is_file():
        analysis_md = (run / "brief.md").read_text(encoding="utf-8", errors="replace")
    kc_profile = gates.load_config(run)["profile"]
    prompt = ir_mod.build_prompt(run, institution=institution, analysis_md=analysis_md, profile=kc_profile)
    out_dir = run / "research_prompt"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / "prompt.md"
    write_text(out, prompt)
    _record_state(run, "research_bundle", artifacts={"prompt": str(out)})
    print(f"[기관 조사 번들] {display_path(out)} "
          f"(기관={institution}) - 조사자(LLM/사람)에 주고 institution_research.json을 run 루트에 수거")
    return out


def _research_apply(run: Path, args: argparse.Namespace) -> dict:
    ir_mod = _institution_research_mod()
    res = ir_mod.load(run)
    if res is None:
        raise PipelineInputError(
            f"institution_research.json 없음: {ir_mod.research_path(run)} "
            "(research --bundle로 프롬프트를 만들어 조사자에게 주고 수거하라)"
        )
    validation = ir_mod.validate(res)
    for w in validation["warnings"]:
        print(f"[SURFACE] {w}")
    if validation["errors"]:
        for e in validation["errors"]:
            print(f"[INVALID] {e}", file=sys.stderr)
        raise PipelineInputError(
            f"institution_research 검증 실패({len(validation['errors'])}건) — 적용 중단"
        )

    k_errors, k_warnings = knowledge_ledger.validate_knowledge_used(res, "research")
    if k_errors:
        raise PipelineInputError(
            "institution_research 지식 보고 검증 실패(차단):\n  - " + "\n  - ".join(k_errors)
            + f"\n  {ir_mod.research_path(run)} 의 knowledge_used를 채우고(빈 배열도 명시) 다시 적용하라."
        )
    for w in k_warnings:
        print(f"[SURFACE] {w}")
    knowledge_ledger.record(run, "research", res.get("knowledge_used"), source_file=str(ir_mod.research_path(run)))

    skin_id = None
    skin_written = None
    primary = ((res.get("brand_tokens") or {}).get("colors") or {}).get("primary")
    if primary:
        skin_id = getattr(args, "skin_id", None) or _slug_institution(res.get("institution") or run.name)
        SKINS_DIR.mkdir(parents=True, exist_ok=True)
        skin_out = SKINS_DIR / f"{skin_id}.json"
        if skin_out.is_file():
            print(f"[SURFACE] 기존 스킨 덮어씀: {display_path(skin_out)}")
        skin = ir_mod.to_skin(res, skin_id)
        write_text(skin_out, json.dumps(skin, ensure_ascii=False, indent=2) + "\n")
        skin_written = skin_out
        print(f"[기관 조사] 브랜드 스킨 등록: {display_path(skin_out)} (render --skins {skin_id})")


        if (res.get("_applied_skin") or {}).get("skin_id") != skin_id:
            res["_applied_skin"] = {
                "skin_id": skin_id,
                "note": "research --apply가 등록한 브랜드 스킨(design_brief.skin.value 초안 조회용)",
            }
            ir_mod.save(run, res)

    brief_updated = False
    skin_value_note = None
    brief = design_brief.load(run)
    if brief is not None:
        if skin_id:
            skin_field = brief.setdefault("skin", {})
            skins = skin_field.setdefault("skins", [])
            if skin_id not in skins:
                skins.append(skin_id)
                brief_updated = True


            if not skin_field.get("value"):
                skin_field["value"] = skin_id
                brief_updated = True
                skin_value_note = f"design_brief.skin.value = {skin_id} 승계(계약 차용 소스)"
            else:
                skin_value_note = (
                    f"design_brief.skin.value 기존값 보존({skin_field['value']}) — "
                    f"등록 스킨({skin_id})을 쓰려면 브리핑을 직접 수정하라"
                )
        brand = brief.setdefault("brand", {})
        if not brand.get("client_name") and res.get("institution"):
            brand["client_name"] = res.get("institution")
            brief_updated = True
        if brief_updated:
            design_brief.save(run, brief)

    artifacts = {"research": str(ir_mod.research_path(run))}
    if skin_written:
        artifacts["skin"] = str(skin_written)
    _record_state(run, "research_apply", artifacts=artifacts, skin_id=skin_id, brief_updated=brief_updated)
    print(f"[기관 조사 적용] {display_path(ir_mod.research_path(run))} 검증 완료"
          + (f" · 스킨={skin_id}" if skin_id else " · 브랜드색 없음(스킨 미등록)"))
    kc = knowledge_ledger.stage_counts(run, "research")
    print(f"  지식: 카드 {kc['cards']} · 웹 {kc['web']}건")
    if skin_value_note:
        print(f"  {skin_value_note}")
    elif skin_id:


        print("  design_brief.json이 아직 없다 — 이후 생성 기본값이 이 스킨을 skin.value 초안으로 조회한다"
              "(B1에서 재확정 가능). 즉시 지정하려면 render --skins <id>.")
    return {"skin_id": skin_id, "skin_path": skin_written, "brief_updated": brief_updated}


def ref_cmd(args: argparse.Namespace) -> int:
    import look
    run = _render_run_dir(args.run_dir, must_exist=True)
    if getattr(args, "kinds", None):
        import ref_table
        want = [k for k, v in ref_table.KINDS.items() if {k, v} & {x.strip() for x in args.kinds.split(",")}]
        names = {r["name"] for r in ref_table.rows(run)}
        if not args.file or args.file not in names or not want:
            raise PipelineInputError(f"--file은 표에 있는 이름({', '.join(sorted(names)) or '없음'}), --kinds는 구조용·디자인용(쉼표로 둘 다)")
        got = ref_table.set_kinds(run, args.file, want)
        print(f"[레퍼런스] {args.file}: " + "·".join(ref_table.KINDS[k] for k in got) + " — run 화면 표에 바로 보인다(새로고침)")
        return 0
    if not (args.add and args.use):
        raise PipelineInputError("--add와 --use가 필요하다(쓰임만 바꾸려면 --file과 --kinds)")
    import terms
    use = terms.ref_use(args.use) or str(args.use or "").strip()
    crops = []
    for c in args.crop or []:
        try:
            x, y, w, h = (float(v) for v in str(c).split(","))
        except ValueError as exc:
            raise PipelineInputError(f"--crop은 x,y,w,h(쪽 비율 0~1): {c}") from exc
        crops.append({"x": x, "y": y, "w": w, "h": h})
    try:
        got = look.add_ref(run, str(args.add), use, pages=args.pages or "", to=str(args.to or "all"),
                           note=args.note or "", crops=crops or None)
    except look.LookError as exc:
        raise PipelineInputError(str(exc)) from exc
    print(f"[레퍼런스] {len(got['files'])}개를 「{look.USE_SHORT.get(use, use)}」으로 넣었다 — run 화면 표에 ✓로 보인다(새로고침)")
    return 0


def research_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run_dir, must_exist=True)
    if args.bundle:
        _research_bundle(run, args)
        return 0
    if args.apply:
        _research_apply(run, args)
        return 0
    raise PipelineInputError("research: --bundle 또는 --apply 중 하나를 지정하라")


def _company_bundle_cmd(company_id: str) -> None:
    company.ensure_scaffold(company_id)
    prompt = company.build_bundle_prompt(company_id)
    out = company.bundle_prompt_path(company_id)
    write_text(out, prompt)
    intake_n = len(list(company.intake_dir(company_id).glob("*"))) if company.intake_dir(company_id).is_dir() else 0
    print(f"[COMPANY BUNDLE] {display_path(out)} (회사={company_id} · intake 파일 {max(intake_n - 1, 0)}건 — "
          f"README 제외)")
    print(f"  intake/에 원본을 넣었다면 이 프롬프트를 LLM/사람에 주고 결과를 "
          f"company --apply --id {company_id} --file <경로> 로 수거하라.")


def _company_apply_cmd(company_id: str, file_path: str) -> dict:
    candidate_path = Path(file_path)
    if not candidate_path.is_file():
        raise PipelineInputError(f"파일 없음: {candidate_path}")
    try:
        incoming = json.loads(candidate_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise PipelineInputError(f"JSON 파싱 실패: {candidate_path} ({exc})") from exc

    validation = company.validate(incoming)
    if validation["warnings"]:
        for w in validation["warnings"]:
            print(f"[SURFACE] {w}")
    if validation["errors"]:
        for e in validation["errors"]:
            print(f"[INVALID] {e}", file=sys.stderr)
        raise PipelineInputError(
            f"company profile 검증 실패({len(validation['errors'])}건) — 병합 중단"
        )

    existing = company.load(company_id)
    merged, diff = company.merge_profile(existing, incoming)

    final_check = company.validate(merged)
    if final_check["errors"]:
        for e in final_check["errors"]:
            print(f"[INVALID] {e}", file=sys.stderr)
        raise PipelineInputError(
            f"병합 결과가 여전히 무효({len(final_check['errors'])}건) — 저장 중단"
        )
    company.ensure_scaffold(company_id)
    path = company.save(company_id, merged)

    gaps = company.structural_gaps(merged)
    gap_added = company.append_gaps(company_id, [f"(구조 스캔) {g}" for g in gaps]) if gaps else 0

    added_total = sum(diff.get("added", {}).values())
    updated_total = sum(diff.get("updated", {}).values())
    print(f"[COMPANY APPLY] {display_path(path)} 병합 완료 (신규 {added_total}건 · 갱신 {updated_total}건)"
          + (f" · overview 갱신: {', '.join(diff['overview_updated'])}" if diff.get("overview_updated") else ""))
    if gaps:
        print(f"  [구조 스캔] 여전히 비어있는 섹션 {len(gaps)}건 -> {display_path(company.gaps_path(company_id))}"
              + (f"(신규 {gap_added}건)" if gap_added else "(이미 기록됨)"))
    return {"path": path, "diff": diff, "gaps": gaps}


def _company_list_cmd() -> None:
    rows = company.list_companies()
    print(company.format_list(rows))


def company_cmd(args: argparse.Namespace) -> int:
    if getattr(args, "company_list", False):
        _company_list_cmd()
        return 0
    if getattr(args, "bundle", False):
        if not args.id:
            raise PipelineInputError("company --bundle: --id <회사id>가 필요하다")
        _company_bundle_cmd(args.id)
        return 0
    if getattr(args, "apply", False):
        if not args.id or not args.file:
            raise PipelineInputError("company --apply: --id <회사id> --file <JSON 경로>가 필요하다")
        _company_apply_cmd(args.id, args.file)
        return 0
    raise PipelineInputError("company: --list / --bundle --id <id> / --apply --id <id> --file <경로> 중 하나를 지정하라")


def _collab_tier() -> int:
    p = REPO_ROOT / "CONTEXT" / "collab_state.json"
    try:
        return int(json.loads(p.read_text(encoding="utf-8")).get("tier", 0))
    except Exception:
        return 0


def _sync_brief_slots(run: Path, ov_path: Path, ov: dict) -> list[str]:
    brief = design_brief.load(run)
    if not brief:
        return []
    added = design_brief.sync_slots_into_overrides(brief, ov)
    if added:
        write_text(ov_path, json.dumps(ov, ensure_ascii=False, indent=2))
    return added


def _skin_palette(pack: "str | None") -> dict[str, str]:
    try:
        colors = json.loads(
            (_pack_dir(pack) / "tokens.json").read_text(encoding="utf-8")
        ).get("colors") or {}
    except Exception:
        return {}
    want = ("navy", "orange", "blue2", "gray_line", "gray_text", "black", "white")
    out: dict[str, str] = {}
    for k in want:
        v = colors.get(k)
        if isinstance(v, str) and v:
            out[k] = "#" + v.lstrip("#")
    return out


def fill_images_stage9(run: Path, args: argparse.Namespace) -> dict:
    ov_path = rel_or_abs(args.overrides) if args.overrides else run / "design_overrides.json"
    if not ov_path.exists():


        if not design_brief.exists(run):
            raise PipelineInputError(f"design_overrides.json 없음: {ov_path}")
        write_text(ov_path, json.dumps({"version": 1, "slides": {}}, ensure_ascii=False, indent=2))
        print(f"[STAGE9 FILL] design_overrides.json 신규 생성(브리핑 계획 기반): {display_path(ov_path)}")
    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    import image_slots as img_mod
    import json as _json
    ov = _json.loads(ov_path.read_text(encoding="utf-8"))
    added = _sync_brief_slots(run, ov_path, ov)
    for sid in added:
        print(f"  - brief_slot_added: {sid}")
    tier = _collab_tier()
    allow = not args.no_generate
    runner = None
    if allow:


        if imagedeck.detect_producers().get("codex"):
            import codex_runner
            runner = codex_runner.make_codex_runner(cwd=REPO_ROOT)
        else:
            print("[STAGE9 FILL] codex CLI 미감지 - 생성 없이 placeholder로 degrade한다. "
                  "수동 대안: 슬롯 prompt로 이미지를 만들어 "
                  "run/stage9_design/slots/slide<키>_<슬롯id>.png(svg/jpg 가능)에 넣고 --apply 재실행.")
    palette = _skin_palette(getattr(args, "pack", None))
    rep = img_mod.fill_images(ov, run, tier=tier, runner=runner, allow_generate=allow,
                              palette=palette)
    rep["brief_slots_added"] = added
    no_prompt = rep.get("skipped_no_prompt") or []
    print(f"[STAGE9 FILL] tier={tier} generate={allow} generated={len(rep['generated'])} "
          f"cached={len(rep['cached'])} "
          f"degraded={len(rep['degraded'])} evidence-skip={len(rep['skipped_evidence'])} "
          f"no-prompt-skip={len(no_prompt)}")
    for k in ("generated", "degraded", "skipped_evidence", "skipped_no_prompt"):
        for sid in rep.get(k) or []:
            print(f"  - {k}: {sid}")
    if no_prompt:
        print(f"[STAGE9 FILL] ⚠ 빈 프롬프트 {len(no_prompt)}개 슬롯은 생성하지 않았다(제네릭 방지) — "
              f"배경 주제를 프롬프트에 채운 뒤 다시 --fill-images 하라: {', '.join(no_prompt)}")
    return rep


def stage9_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run_dir, must_exist=True)
    if getattr(args, "fill_images", False):
        rep = fill_images_stage9(run, args)
        _record_state(
            run, "stage9_fill_images",
            generated=len(rep["generated"]), cached=len(rep["cached"]),
            degraded=len(rep["degraded"]), skipped_evidence=len(rep["skipped_evidence"]),
            skipped_no_prompt=len(rep.get("skipped_no_prompt") or []),
            brief_slots_added=len(rep.get("brief_slots_added") or []),
        )
        if not args.apply:
            return 0
    if args.apply:
        rep, ov_path, skins = apply_stage9(run, args)


        axis = _update_applied_axes(run, overrides_path=ov_path, html_path=Path(rep["out"]),
                                    render_rep=rep, skins=skins)
        _record_state(
            run, "stage9_apply",
            artifacts={"overrides": str(ov_path), "html": rep["out"]},
            slides=rep["slides"], warnings=len(rep.get("warnings", [])),
            gating_report_updated=axis is not None,
            image_slots=(axis or {}).get("image_slots", 0),
        )
        print(f"[STAGE9 APPLIED] overrides={display_path(ov_path)} → {rep['out']} "
              f"(slides={rep['slides']}, warnings={len(rep.get('warnings', []))})")
        if axis:
            print(f"[GATE] applied_axes.html: overrides={axis['overrides']} "
                  f"image_slots={axis['image_slots']} (placeholder={axis['image_slots_placeholder']})")
        _print_design_checks(run)
    else:
        out, targets, mode, shots = bundle_stage9(run, args)
        _record_state(run, "stage9_bundle", artifacts={"prompt": str(out)}, targets=targets,
                      target_mode=mode, screenshots=len(shots))
        print(f"[STAGE9 BUNDLE] {out}")
        print(f"- mode: {mode}")
        print(f"- targets: {', '.join(targets) or '(none)'}")
        if shots:
            print(f"- screenshots: {len(shots)}장 → {display_path(shots[0].parent)}")
        else:
            print("- screenshots: 없음 — 텍스트만으로 판단(번들에 사유 명시)")
    return 0


def _gating(run: Path) -> dict:
    p = run / "gating_report.json"
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _image_provenance_ship_warnings(gating: dict) -> list[str]:
    prov = (gating or {}).get("image_provenance") or {}
    out: list[str] = []
    gen_ev_unresolved = prov.get("generated_evidence_unresolved", 0)
    if gen_ev_unresolved:
        out.append(
            f"AI 생성 evidence 딱지 잔존 {gen_ev_unresolved}건이 남은 채 승인한다 "
            "- 실자산으로 교체하거나 slot.generated_resolved에 사유를 명시하라."
        )
    web_sample_n = prov.get("web_sample", 0)
    if web_sample_n:
        out.append(
            f"웹 수급 자산 {web_sample_n}건(출처 기록 {prov.get('web_sample_sourced', 0)}건)이 "
            "포함된 채 승인한다 - 최종 교체 판단 재료로 남긴다."
        )
    return out


def bundle_deck_review(run: Path, args: argparse.Namespace) -> Path:
    deck_path = run / "deck.json"
    html_path = run / "deck.html"
    if not deck_path.exists() or not html_path.exists():
        raise PipelineInputError(f"deck.json/deck.html 없음: {run} (먼저 render/stage9 --apply)")

    if str(APP_ROOT / "render") not in sys.path:
        sys.path.insert(0, str(APP_ROOT / "render"))


    measured = _browser_design_checks(html_path) or deck_review.measure(
        html_path.read_text(encoding="utf-8"))

    gating = _gating(run)
    brief = design_brief.load(run)
    guides = resolve_design_guides(load_config(), getattr(args, "design_guide", None))
    guide_blocks = [
        (g["id"], read_text(g["spec_text"], 30000), len(g["examples"]))
        for g in guides if g["spec_text"].exists()
    ]

    text = deck_review.build_prompt(
        run=run,
        header=prompt_header(10, "덱 평가(승인 전·비전)", [str(deck_path), str(html_path)]),
        contract=read_text(PROMPTS / "deck_review.md"),
        deck_json_text=read_text(deck_path, 60000),
        measured=measured,
        recorded_checks=gating.get("design_checks"),
        applied_axes=(gating.get("applied_axes") or {}).get("html"),
        brief_block=design_brief.render_for_prompt(brief) if brief else None,
        guide_blocks=guide_blocks,
    )
    out = deck_review.prompt_path(run)
    write_text(out, _anonymize_bundle_text(run, text))
    return out


def collect_deck_review(run: Path) -> dict:
    _restore_collected_file(run, deck_review.review_path(run))
    rep = deck_review.collect(run)
    if rep["errors"]:
        for e in rep["errors"]:
            print(f"[INVALID] deck_review.md: {e}", file=sys.stderr)
        raise PipelineInputError(f"deck_review.md 계약 위반({len(rep['errors'])}건) — 수거 거부")
    return rep


def _record_pptx_raster_observation(run: Path, rep: dict, *, source_html: Path,
                                     pack: str | None = None, skins: list | None = None) -> None:
    gate_path = run / "gating_report.json"
    if not gate_path.exists():
        return
    report = json.loads(gate_path.read_text(encoding="utf-8"))
    report["pptx_raster"] = {
        "mode": "image",
        "source_html": display_path(source_html),
        "slides_captured": rep["slides"],
        "out": display_path(Path(rep["out"])),
        "note": "승인된 HTML의 슬라이드별 스크린샷 조립 — deck.json에서 재렌더한 것이 아니다"
                "(add_specs 경로 아님, override·이미지가 그대로 찍힌다). "
                "이미지 PPTX: 텍스트 편집 불가·접근성 없음·용량 증가.",
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    axes = report.get("applied_axes")
    if not isinstance(axes, dict):
        axes = {"html": None, "pptx": None}
    html_axis = axes.get("html") if isinstance(axes.get("html"), dict) else {}
    total, placeholder = _measure_slots(source_html.read_text(encoding="utf-8"))
    axes["pptx"] = {
        "pack": pack,
        "skins": list(skins) if skins else [],
        "overrides": html_axis.get("overrides", (run / "design_overrides.json").exists()),
        "image_slots": total,
        "image_slots_placeholder": placeholder,
        "manual_layer": source_html.name == "manual_layer.html",
        "mode": "image",
        "measured_from": f"{display_path(source_html)} (슬라이드 래스터 실측)",
        "updated_by": "ship --pptx --pptx-mode image",
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    report["applied_axes"] = axes
    write_text(gate_path, json.dumps(report, ensure_ascii=False, indent=2))


def _ship_pptx_image(run: Path, view: dict, source: str = "auto") -> dict:
    if str(APP_ROOT) not in sys.path:
        sys.path.insert(0, str(APP_ROOT))
    from render import rasterize as rasterize_mod
    from render.dispatch import images_to_pptx


    route, _ = pipeline_state.render_route(run)
    manual_layer = run / "manual_layer.html"
    images_html = run / "deck.images.html"

    picked = {"deck": run / "deck.html", "images": images_html, "final": run / imagedeck.FINAL_HTML}
    if source in picked:
        if source == "final" and not picked["final"].exists():
            imagedeck.bind_html(run)
        source_html = picked[source]
    elif route == "image_infographic" and images_html.exists():
        source_html = images_html
    elif manual_layer.exists():
        source_html = manual_layer
    else:
        source_html = run / "deck.html"
    if not source_html.exists():
        raise PipelineInputError(f"승인된 HTML 없음: {source_html} (먼저 render/stage9/approve)")

    img_dir = run / "pptx_slides"
    images = rasterize_mod.html_to_slide_pngs(source_html, img_dir)

    rendered = view["stages"].get("render", {})
    skins = rendered.get("skins") or None
    pack = rendered.get("pack", "house_a")
    notes = imagedeck.storyline_notes(run)
    if notes and len(notes) != len(images):
        print(f"  [주의] 발표자 노트를 싣지 않았다 - 찍은 슬라이드 {len(images)}개와 storyline 슬라이드 {len(notes)}개가 다르다")
        notes = []
    rep = images_to_pptx(images, pack, run / "deck.pptx", skins=skins, notes=notes or None)
    rep["notes"] = sum(1 for x in notes if str(x).strip())
    rep["source_html"] = str(source_html)
    _record_pptx_raster_observation(run, rep, source_html=source_html, pack=pack, skins=skins)
    return rep


def approve_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run_dir, must_exist=True)
    design_ack = _require_human_ack(run, "design")
    deck_path = run / "deck.json"
    if not deck_path.exists():
        raise PipelineInputError(f"deck.json 없음: {deck_path}")
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    record: dict[str, Any] = {"status": "approved", "timestamp": stamp}

    if args.ingest:
        edited_path = rel_or_abs(args.ingest) if not as_path(args.ingest).is_absolute() else as_path(args.ingest)
        if not edited_path.exists():
            raise PipelineInputError(f"편집본 없음: {edited_path}")
        edited_html = edited_path.read_text(encoding="utf-8", errors="replace")

        if str(APP_ROOT / "render") not in sys.path:
            sys.path.insert(0, str(APP_ROOT / "render"))
        import overrides as ov_mod
        baseline_path = run / "deck.html"
        if not baseline_path.exists():
            raise PipelineInputError(f"베이스라인 deck.html 없음: {baseline_path} (편집 전 렌더본 필요)")
        baseline_html = baseline_path.read_text(encoding="utf-8", errors="replace")

        diff = ov_mod.manual_layer_diff(edited_html, deck, baseline_html)
        diff_path = run / "manual_layer_diff.md"
        write_text(diff_path, ov_mod.render_manual_layer_diff_md(diff))
        removed_n, added_n = len(diff["removed"]), len(diff["added"])
        if removed_n or added_n:
            print(f"[DIFF] manual_layer_diff.md: 삭제 {removed_n}건 · 추가 {added_n}건 "
                  f"— {diff_path} (freeze는 막지 않는다)")
        else:
            print(f"[DIFF] manual_layer_diff.md: 변경 0건 — {diff_path}")

        frozen = run / "manual_layer.html"
        write_text(frozen, edited_html)
        record.update({
            "surface": "claude-design",
            "manual_layer": str(frozen),
            "source": args.source or str(edited_path),
            "manual_layer_diff": str(diff_path),
            "diff_removed": removed_n,
            "diff_added": added_n,
        })
        print(f"[APPROVED · manual_layer] {frozen} (source={record['source']})")
    else:
        html_path = run / "deck.html"
        if not html_path.exists():
            raise PipelineInputError(f"deck.html 없음: {html_path} (먼저 render/stage9)")
        record.update({"surface": "static", "preview": str(html_path)})
        print(f"[APPROVED · static] {html_path}")

    write_text(run / "approval.json", json.dumps(record, ensure_ascii=False, indent=2))
    _record_state(
        run, "approve",
        artifacts={"approval": str(run / "approval.json")},
        surface=record.get("surface"),
    )
    if design_ack is not None:
        pipeline_state.clear_checkpoint(run, "design")
    return 0


def archive_cmd(args: argparse.Namespace) -> int:
    modes_given = sum(bool(v) for v in (args.archive_list, args.restore, args.run))
    if modes_given != 1:
        raise PipelineInputError("archive는 --run(보관) / --restore(복귀) / --list(표) 중 정확히 하나가 필요하다")

    if args.archive_list:
        print(archive.format_list(RUNS))
        return 0

    if args.restore:
        rep = archive.restore(args.restore, runs_root=RUNS)
        print(f"[RESTORE] {rep['folder']} -> {rep['restored_to']}")
        print(f"- 원 기계 id: {rep['run_id']}  (한글명이었음: {rep['korean_name']})")
        return 0

    run = _render_run_dir(args.run, must_exist=True)
    rep = archive.archive_run(run, name=args.name)
    print(f"[ARCHIVE] {run.name} -> {rep['dest']}")
    print(f"- 보관 폴더명: {rep['folder']}")
    print(f"- 한글명: {rep['korean_name']}  (출처: {rep['name_source']})")
    print(f"- 복귀: archive --restore {rep['folder']}")
    return 0


def _run_state_view(run: Path) -> dict[str, Any]:
    render_input = None
    for kind in ("storyline", "stage6"):
        try:
            found = _discover_run_json(run, kind)
        except PipelineInputError:
            found = None
        if found:
            render_input = found
            break
    return pipeline_state.resolve(run, render_input=render_input)


def status_run_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)
    view = _run_state_view(run)
    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
    else:
        print(pipeline_state.format_status(view))
        if archive.is_completed(run):
            print(archive.hint_line(run))
        _browser_notice()
    return 0


def _dashboard_feedback_go(bid: str) -> bool:
    path = REPO_ROOT / "dashboard" / "feedback.json"
    if not path.is_file():
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    entry = data.get(bid) if isinstance(data, dict) else None
    return bool(isinstance(entry, dict) and entry.get("decision") == "go")


def _copy_bid_analysis_assets(run: Path, bid: str) -> list[str]:
    safe = bid.replace("/", "_")
    copied: list[str] = []
    for name in (f"{safe}_분석카드.md", f"{safe}_프롬프트.txt"):
        src = ANALYSIS_DIR / name
        if not src.is_file():
            src = ANALYSIS_DIR_LEGACY / name
        if not src.is_file():
            continue
        dest_dir = run / "analysis"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / name
        shutil.copyfile(src, dest)
        copied.append(str(dest))
    return copied


_NOTICE_SOURCES = ("bizinfo", "nipa", "kocca", "smtech")


def _notice_bid_no(bid: str) -> "str | None":
    b = str(bid or "").strip()
    if re.match(rf"^({'|'.join(_NOTICE_SOURCES)})-", b):
        return b
    if re.match(r"^PBLN_\d+$", b):
        return f"bizinfo-{b}"
    return None


def _notice_brief(bid_no: str, name: str) -> Path:
    dash = REPO_ROOT / "dashboard"
    if str(dash) not in sys.path:
        sys.path.insert(0, str(dash))
    import open_notices
    try:
        found = json.loads((dash / "last_search.json").read_text(encoding="utf-8")).get("bids") or []
    except (OSError, ValueError):
        found = []
    bid = next((b for b in found if b.get("bid_no") == bid_no and b.get("source") in open_notices.SOURCES), None)
    if not bid:
        raise PipelineInputError(f"{bid_no}: 기업마당·NIPA·KOCCA·SMTECH 공고는 대시보드 마지막 검색 결과에서 찾아 본문·첨부를 받는다 — "
                                 "대시보드에서 이 공고를 검색한 뒤 다시 치거나, 카드의 「착수」 버튼을 쓰세요")
    briefs = REPO_ROOT / "proposal_system" / "workspace" / "briefs"
    briefs.mkdir(parents=True, exist_ok=True)
    detail = open_notices.fetch_detail(bid, briefs / f"{name}_files")

    def rel(p):
        try:
            return Path(p).resolve().relative_to(REPO_ROOT).as_posix()
        except ValueError:
            return str(p)
    out = briefs / f"{name}.md"
    out.write_text(open_notices.brief_text(bid, detail, rel), encoding="utf-8")
    print(f"[착수] {bid_no} — 본문 {'받음' if detail['body'] else '못 받음'} · 첨부 {len(detail['files'])}개 → {display_path(out)}")
    return out


def start_cmd(args: argparse.Namespace) -> int:
    if bool(args.bid) == bool(args.brief):
        raise PipelineInputError("start는 --bid 또는 --brief 중 정확히 하나가 필요하다")

    brief: Path | None = None
    notice = _notice_bid_no(args.bid) if args.bid else None
    if notice:
        _name = args.run_name or f"gen_{re.sub(r'[^A-Za-z0-9_.-]', '_', notice)}"
        args.run_name = _name
        args.brief = str(_notice_brief(notice, _name))
        args.bid = None
    if args.bid:
        kind, ref = "bid", args.bid
        default_name = f"gen_{re.sub(r'[^A-Za-z0-9_.-]', '_', args.bid)}"
    else:
        brief = _resolve_render_input(args.brief)
        kind, ref = "brief", display_path(brief)
        default_name = brief.stem

    run = _render_run_dir(args.run_name or default_name, must_exist=False)
    run.mkdir(parents=True, exist_ok=True)
    if brief is not None:
        write_text(run / "brief.md", brief.read_text(encoding="utf-8"))


    selected_by = args.selected_by
    feedback_match: bool | None = None
    unspecified_notice = False
    if kind == "bid":
        feedback_match = _dashboard_feedback_go(ref)
        if selected_by is None:
            selected_by = "dashboard" if feedback_match else "unspecified"
            unspecified_notice = selected_by == "unspecified"
    else:
        if selected_by is None:
            selected_by = "user"

    pipeline_state.init(
        run, mode=args.mode, input_kind=kind, input_ref=ref,
        selected_by=selected_by, bid=(ref if kind == "bid" else None),
        feedback_match=feedback_match,
    )
    copied_analysis: list[str] = []
    if kind == "bid":
        copied_analysis = _copy_bid_analysis_assets(run, ref)
        if copied_analysis:
            _record_state(run, "start", artifacts={"analysis_copied": copied_analysis})
    if getattr(args, "gates", None):
        gates.save_config(run, profile=args.gates)
    company_id = getattr(args, "company", None)
    if company_id:
        company.save_selection(run, company_id)
        if not company.exists(company_id):
            print(f"[!] 회사 '{company_id}'의 profile.json이 아직 없다 — 선택은 기록됐다. "
                  f"`company --bundle --id {company_id}`로 인테이크를 시작하거나 `company --list`로 창고를 확인하라.")
    print(f"[START] {run}")
    print(f"- 모드: {args.mode}   입력: {kind}={ref}")
    print(f"- 공고 선택 출처: {selected_by}")
    if getattr(args, "gates", None):
        print(f"- 관문 프로파일: {args.gates}")
    if company_id:
        print(f"- 제안사 프로필 선택: {company_id}")
    if unspecified_notice:
        print("[!] 누가 골랐는지 기록되지 않음 — 사람 선별이면 `start --selected-by user`로 명시하라.")
    if copied_analysis:
        print(f"- 분석카드 자산 복제: {len(copied_analysis)}건 -> {run / 'analysis'}")
    print(pipeline_state.format_status(_run_state_view(run)))
    threshold_hint = archive.start_threshold_hint(RUNS)
    if threshold_hint:
        print(f"[안내] {threshold_hint}")
    _browser_notice()
    return 0


def _ns(**kw: Any) -> argparse.Namespace:
    return argparse.Namespace(**kw)


def _redo_skeleton(run: Path) -> None:
    backed: list[str] = []
    for name in ("skeleton.json", "manifest_skeleton.json"):
        src = run / name
        if src.is_file():
            src.replace(run / f"{name}.bak_redo")
            backed.append(f"{name} → {name}.bak_redo")
    state = pipeline_state.load(run)
    if (state.get("stages") or {}).pop("skeleton", None) is not None:
        cps = state.get("checkpoints") or {}
        if "skeleton_review" in cps:
            cps["skeleton_review"]["cleared_at"] = None
        pipeline_state.save(run, state)
    if backed:
        print(f"[REDO SKELETON] 보존: {' · '.join(backed)} — 현재 message_map으로 재조립한다.")
    else:
        print("[REDO SKELETON] 기존 「슬라이드 구성」이 없다 — 그냥 새로 조립한다.")


def _go_saved_render(run: Path) -> dict:
    stages = (pipeline_state.load(run).get("stages") or {}) if (run / "pipeline_state.json").is_file() else {}
    rendered = stages.get("render") or stages.get("skeleton") or {}
    return rendered if isinstance(rendered, dict) else {}


def _go_render_skins(run: Path, args: argparse.Namespace) -> "str | None":
    if getattr(args, "skins", None):
        return args.skins
    saved = [s for s in (_go_saved_render(run).get("skins") or []) if isinstance(s, str) and s.strip()]
    return ",".join(saved) or None


def _go_skeleton(run: Path, args: argparse.Namespace) -> bool:
    state = pipeline_state.load(run)
    input_ref = (state.get("input") or {}).get("ref")
    project = f"[예시] {input_ref}" if input_ref else None

    brief_text = read_text(run / "brief.md", 200000) if (run / "brief.md").is_file() else ""
    chosen = getattr(args, "scenario", None)
    outline = skeleton.outline_from_brief(brief_text) if brief_text and not chosen else None
    if outline:
        doc = skeleton.build_outline_skeleton(outline, project=Path(str(input_ref)).stem if input_ref else None)
        skel_path = skeleton.write_skeleton(run, doc)
        render_run(_ns(
            run_dir=str(run), stage6=None, stage7=None, stage8=None, storyline=str(skel_path),
            project=None, pack=args.pack, pattern_sets=None, pptx=False, pptx_mode="native",
            skins=_go_render_skins(run, args), analysis=None, rfp=None, anonymize_config=None, json=False,
            skeleton=True, scenario=skeleton.OUTLINE_SCENARIO,
        ))
        print(f"[SKELETON] {skel_path} (브리프의 슬라이드 목록 {len(doc['slides'])}장을 그대로 「슬라이드 구성」으로 - 시나리오 안 씀. "
              f"시나리오로 짜려면 go --scenario {skeleton.DEFAULT_SCENARIO})")
        return True
    if not chosen and talk.kind(run) == "talk":
        doc = talk.build(run, project=project)
        skel_path = skeleton.write_skeleton(run, doc)
        render_run(_ns(
            run_dir=str(run), stage6=None, stage7=None, stage8=None, storyline=str(skel_path),
            project=None, pack=args.pack, pattern_sets=None, pptx=False, pptx_mode="native",
            skins=_go_render_skins(run, args), analysis=None, rfp=None, anonymize_config=None, json=False,
            skeleton=True, scenario=talk.SCENARIO,
        ))
        v = talk.view(run)
        print(f"[SKELETON] {skel_path} (발표 {v['minutes']:g}분에 맞춘 구성 · 슬라이드 {len(doc['slides'])}장: "
              + " · ".join(f"{p['title']} {p['slides']}장" for p in v["parts"])
              + f"). 「{v['options'][1]['label']}」({v['options'][1]['slides']}장)로 바꾸려면 run 화면 04에서 고른다.")
        return True
    form = our_info.form_outline(run) if not chosen else None
    if form:
        doc = skeleton.build_notice_form_skeleton(form, message_map.load(run), project=project)
        skel_path = skeleton.write_skeleton(run, doc)
        render_run(_ns(
            run_dir=str(run), stage6=None, stage7=None, stage8=None, storyline=str(skel_path),
            project=None, pack=args.pack, pattern_sets=None, pptx=False, pptx_mode="native",
            skins=_go_render_skins(run, args), analysis=None, rfp=None, anonymize_config=None, json=False,
            skeleton=True, scenario=skeleton.NOTICE_FORM_SCENARIO,
        ))
        print(f"[SKELETON] {skel_path} (공고가 정한 작성 목차 {len(form)}절을 「슬라이드 구성」으로 + 전략 축 · "
              f"슬라이드 {len(doc['slides'])}장 · 전부 예시. 표준 제안서 「슬라이드 구성」이 필요하면 go --scenario {skeleton.DEFAULT_SCENARIO})")
        return True
    if not chosen and brief_text and skeleton.looks_like_lecture(brief_text):
        chosen = skeleton.LECTURE_SCENARIO
        print(f"[SKELETON] 브리프가 강의 덱을 말한다 - 강의 「슬라이드 구성」(lecture)으로 짠다"
              f"(제안서 「슬라이드 구성」이 필요하면 go --scenario {skeleton.DEFAULT_SCENARIO})")
    scenario = skeleton.load_scenario(chosen)


    mm_doc = message_map.load(run)
    house_knowledge = getattr(args, "house_knowledge", None)
    doc = skeleton.build_skeleton(
        scenario, project=project, message_map_doc=mm_doc, house_knowledge=house_knowledge
    )
    skel_path = skeleton.write_skeleton(run, doc)

    render_run(_ns(
        run_dir=str(run), stage6=None, stage7=None, stage8=None, storyline=str(skel_path),
        project=None, pack=args.pack, pattern_sets=None, pptx=False, pptx_mode="native",
        skins=_go_render_skins(run, args), analysis=None, rfp=None, anonymize_config=None, json=False,
        skeleton=True, scenario=scenario.get("id"),
    ))
    mode_tag = "축별 조립(message_map 종속)" if (doc.get("meta") or {}).get("message_driven") else "시나리오 통짜"
    print(f"[SKELETON] {skel_path} (시나리오={scenario.get('id')} · {mode_tag} · "
          f"슬라이드 {len(doc['slides'])}장 · 전부 예시)")
    return True


def _go_skeleton_refresh(run: Path, args: argparse.Namespace) -> bool:
    skel_path = skeleton.skeleton_path(run)
    doc = skeleton.load_skeleton(run) or {}
    render_run(_ns(
        run_dir=str(run), stage6=None, stage7=None, stage8=None, storyline=str(skel_path),
        project=None, pack=args.pack, pattern_sets=None, pptx=False, pptx_mode="native",
        skins=_go_render_skins(run, args), analysis=None, rfp=None, anonymize_config=None, json=False,
        skeleton=True, scenario=(doc.get("meta") or {}).get("scenario"),
    ))
    print(f"[SKELETON] 고친 구성으로 미리보기를 다시 그렸다: 슬라이드 {len(doc.get('slides') or [])}장")
    return True


def bundle_message_map(run: Path, args: argparse.Namespace) -> Path:
    brief_path = run / "brief.md"
    if brief_path.is_file():
        source = f"[브리프 문서]\n{our_info.brief_text(run)[:BRIEF_MAX]}"
    else:
        state = pipeline_state.load(run)
        ref = (state.get("input") or {}).get("ref") or run.name
        source = (f"[입력 참조] {ref}\n"
                  "(브리프 문서가 없다 — 공고·분석카드 내용을 에이전트가 함께 참조해 메시지를 설계하라.)")
    skel = skeleton.load_skeleton(run)
    skeleton_block = skeleton.structure_block(skel) if skel else None
    institution_block = _institution_research_block(run)
    company_block = _company_profile_block(run)
    master_design_block = _master_design_block(run)

    kc_profile = gates.load_config(run)["profile"]
    knowledge_pull_block = message_map.knowledge_pull_text(run, kc_profile)
    prompt = message_map.build_handoff_prompt(
        source_sections=source, skeleton_block=skeleton_block,
        institution_research_block=institution_block,
        company_profile_block=company_block,
        master_design_block=master_design_block,
        knowledge_pull_block=knowledge_pull_block,
    )
    out = message_map.prompt_path(run)

    prompt += f"\n\n## 저장\n결과 JSON은 **run 루트**의 `{display_path(run / message_map.MAP_NAME)}` 에 저장하고 go(이 프롬프트 옆 폴더가 아니다).\n"
    write_text(out, _anonymize_bundle_text(run, prompt))
    return out


def _go_our_questions_bundle(run: Path, args: argparse.Namespace) -> None:
    parts = []
    brief_path = run / "brief.md"
    if brief_path.is_file():
        parts.append(f"[브리프 문서]\n{our_info.brief_text(run, attachments=False)[:40000]}")
    cards = sorted((run / "analysis").glob("*_분석카드.md")) if (run / "analysis").is_dir() else []
    if cards:
        parts.append(f"[분석카드]\n{read_text(cards[0], 30000)}")
    if not parts:
        ref = (pipeline_state.load(run).get("input") or {}).get("ref") or run.name
        parts.append(f"[입력 참조] {ref} (공고 문서를 에이전트가 직접 연다)")
    out = our_info.build_prompt(run, "\n\n".join(parts))
    _record_state(run, "our_questions_bundle", artifacts={"prompt": str(out)})
    n = len(our_info.list_files(run))
    print(f"[우리 쪽 질문 프롬프트] {out} (올린 자료 {n}개 · 공고 첨부 {len(our_info.notice_files(run))}개)")


def _go_message_map_bundle(run: Path, args: argparse.Namespace) -> None:
    out = bundle_message_map(run, args)
    _record_state(run, "message_map_bundle", artifacts={"prompt": str(out)})
    print(f"[MESSAGE MAP BUNDLE] {out}")


def _go_message_map_collect(run: Path, args: argparse.Namespace) -> None:
    mp = message_map.map_path(run)
    if not mp.is_file():
        raise PipelineInputError(f"message_map.json 없음: {mp} (핸드오프 프롬프트 결과를 저장했는지 확인)")
    _restore_collected_file(run, mp)
    doc = message_map.load(run)
    if doc is None:
        raise PipelineInputError(f"message_map.json 파싱 실패(JSON 객체가 아님): {mp}")
    errors, warnings = message_map.validate(doc)
    if errors:
        raise PipelineInputError(
            "message_map 구조 위반(차단):\n  - " + "\n  - ".join(errors)
            + f"\n  {mp} 를 고치고 `go`를 다시 쳐라(governing_message는 정확히 1개)."
        )


    k_errors, k_warnings = knowledge_ledger.validate_knowledge_used(doc, "message_map")
    if k_errors:
        raise PipelineInputError(
            "message_map 지식 보고 검증 실패(차단):\n  - " + "\n  - ".join(k_errors)
            + f"\n  {mp} 의 knowledge_used를 채우고(빈 배열도 명시) `go`를 다시 쳐라."
        )
    knowledge_ledger.record(run, "message_map", doc.get("knowledge_used"), source_file=str(mp))
    block = message_map.gating_block(doc)
    _record_state(run, "message_map", artifacts={"map": str(mp)},
                  axes=block["axes"], governing_ok=block["governing_ok"],
                  slots=block["slots"], warnings=warnings)
    s = block["slots"]
    print(f"[MESSAGE MAP] {mp} — 축 {block['axes']}개 · "
          f"슬롯 filled={s['filled']}/example={s['example']}/empty={s['empty']}")
    for w in warnings:
        print(f"  [!] {w}")
    for w in k_warnings:
        print(f"  [!] {w}")
    kc = knowledge_ledger.stage_counts(run, "message_map")
    print(f"  지식: 카드 {kc['cards']} · 웹 {kc['web']}건")
    if s["empty"]:
        print(f"  [검토요망] 근거 슬롯 {s['empty']}건이 empty — 실근거면 status=filled, 예시면 example로 채워라.")


def _go_storyline_bundle(run: Path, args: argparse.Namespace) -> None:
    out = bundle_storyline_from_brief(run, args)
    _record_state(run, "storyline_bundle", artifacts={"prompt": str(out)})


def _storyline_knowledge_findings(run: Path) -> "tuple[Path, dict, list, list] | None":
    if _discover_run_json(run, "stage6") is not None:
        return None
    try:
        path = _discover_run_json(run, "storyline")
    except PipelineInputError:
        return None
    if path is None:
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    errors, warnings = knowledge_ledger.validate_knowledge_used(doc, "storyline")
    return path, doc, errors, warnings


def _decision_precheck_errors(run: Path) -> list[str]:
    found = _storyline_knowledge_findings(run)
    return list(found[2]) if found else []


def _go_storyline_knowledge_check(run: Path) -> None:
    found = _storyline_knowledge_findings(run)
    if found is None:
        return
    path, doc, errors, warnings = found
    if errors:
        raise PipelineInputError(
            "storyline 지식 보고 검증 실패(차단):\n  - " + "\n  - ".join(errors)
            + f"\n  {path} 의 knowledge_used를 채우고(빈 배열도 명시) `go`를 다시 쳐라."
        )
    knowledge_ledger.record(run, "storyline", doc.get("knowledge_used") if isinstance(doc, dict) else None,
                             source_file=str(path))
    for w in warnings:
        print(f"[SURFACE] {w}")
    kc = knowledge_ledger.stage_counts(run, "storyline")
    print(f"[STORYLINE] 지식: 카드 {kc['cards']} · 웹 {kc['web']}건")
    _surface_internal_marks(doc)


_INTERNAL_MARK_RE = re.compile(r"\(\s*axis\d+\s*(지지|support)?\s*\)")


def _surface_internal_marks(doc: object) -> None:
    if not isinstance(doc, dict):
        return
    hits: list[str] = []
    for s in doc.get("slides") or []:
        if not isinstance(s, dict):
            continue
        for key in ("message", "title"):
            text = s.get(key)
            if isinstance(text, str) and _INTERNAL_MARK_RE.search(text):
                hits.append(f"장 {s.get('n', '?')} {key}: {text.strip()[:60]}")
    if hits:
        print("[SURFACE] 내부 표기가 청중용 문구에 남아 있다(축 추적은 supports_axis 필드가 전담 — "
              "심사위원이 보는 슬라이드에 조판된다):")
        for h in hits:
            print(f"  - {h}")
        print("  → storyline.json에서 표기를 지우고 `go`를 다시 쳐라(supports_axis는 유지).")


def _style_paths(run: Path) -> "tuple[Path, Path] | None":
    try:
        if _discover_run_json(run, "stage6") is not None:
            return None
        storyline = _discover_run_json(run, "storyline")
    except PipelineInputError:
        return None
    return (storyline, journey_folders.folder_path(run, "05")) if storyline else None


def _go_style_apply(run: Path) -> None:
    paths = _style_paths(run)
    if paths is None:
        return
    try:
        rep = style_review.apply_checked(run, *paths)
    except Exception as exc:
        print(f"[WARN] 문체 제안 반영 실패: {exc}", file=sys.stderr)
        return
    for s in rep["skipped"]:
        print(f"[SURFACE] 문체 제안 건너뜀 - {s}")
    if rep["applied"]:
        print(f"[문체] 고른 제안 {len(rep['applied'])}건 반영 → {display_path(paths[0])} "
              f"(기록: {style_review.DIRNAME}/{style_review.LOG_NAME})")
        print("  storyline이 바뀌었으니 이제 검토_체크.md를 체크하라(앞서 한 체크는 무효).")
        print("  storyline을 밖의 스크립트로 만드는 run이면 그 원본에도 옮겨라 - 다시 만들면 되돌아간다.")


def _go_style_prepare(run: Path) -> None:
    paths = _style_paths(run)
    if paths is None or not paths[1].is_dir():
        return
    try:
        rep = style_review.prepare(run, *paths)
    except Exception as exc:
        print(f"[WARN] 문체 검토 준비 실패: {exc}", file=sys.stderr)
        return
    if rep is None:
        return
    hits = sum(len(f["hits"]) for f in rep["findings"])
    print(f"[문체] 표현 패턴 {len(rep['findings'])}갈래 {hits}곳 · "
          + (f"고를 교정안 {len(rep['items'])}건" if rep["items"] is not None else "교정안 아직 없음")
          + f" → {display_path(rep['view'])}")
    if rep["items"] is None:
        print(f"  교정안 만들기(선택): {display_path(rep['prompt'])} 의 답을 "
              f"{style_review.DIRNAME}/{style_review.SUGGESTIONS_NAME} 으로 저장하고 go")
        if not rep["guide"]:
            print(f"  [주의] fluent-korean 지침 없음({style_review.GUIDE_PATH}) - 표현 패턴만 본다.")
    elif rep["dropped"]:
        print(f"  버린 제안 {len(rep['dropped'])}건(이유는 제안표에). 새로 받으려면 "
              f"{style_review.DIRNAME}/{style_review.SUGGESTIONS_NAME} 을 지우고 go")
    ask = style_review.awaiting_answer(run, paths[0])
    if ask:
        print(f"[세션 할 일] 문체 교정안 {len(ask)}건을 사용자에게 채팅으로 한 번 물어라(표: {display_path(rep['view'])}).")
        print("  보기: 전부 반영 / 이 번호만(예: 1,3) / 반영 안 함. 제안 글을 바꿔 달라고 하면 그대로 적는다.")
        print(f"  답 적기: {_py_cmd()} style --run {run.name} --pick all|none|1,3 [--edit 3=\"고친 글\"]")


def _py_cmd() -> str:
    return "python proposal_system/scripts/proposal_pipeline.py"


def style_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)
    paths = _style_paths(run)
    if paths is None:
        raise PipelineInputError("문체 검토 대상 storyline.json이 없다")
    edits: dict[int, str] = {}
    for e in args.edit or []:
        no, sep, text = str(e).partition("=")
        if not sep or not no.strip().isdigit() or not text.strip():
            raise PipelineInputError(f"--edit 「{e}」 - 번호=고친 글 꼴로 적어라(예: --edit 3=\"고친 글\")")
        edits[int(no.strip())] = text
    try:
        rep = style_review.apply_pick(run, paths[0], args.pick, edits)
    except ValueError as exc:
        raise PipelineInputError(str(exc)) from exc
    for sk in rep["skipped"]:
        print(f"[SURFACE] 문체 제안 건너뜀 - {sk}")
    if rep["applied"]:
        print(f"[문체] {rep['total']}건 중 {len(rep['applied'])}건 반영 → {display_path(paths[0])} "
              f"(기록: {style_review.DIRNAME}/{style_review.LOG_NAME})")
        print("  storyline이 바뀌었다 - `go`를 치면 검토 덱을 다시 그린다. 그다음 검토_체크.md를 체크하라.")
    else:
        print(f"[문체] 반영 안 함으로 기록했다({rep['total']}건). 다시 묻지 않는다.")
    return 0


def _go_render(run: Path, args: argparse.Namespace) -> None:
    _go_storyline_knowledge_check(run)
    render_run(_ns(
        run_dir=str(run), stage6=None, stage7=None, stage8=None, storyline=None, project=None,
        pack=args.pack, pattern_sets=None, pptx=False, pptx_mode="native",
        skins=_go_render_skins(run, args), analysis=args.analysis, rfp=args.rfp, anonymize_config=None, json=False,
    ))


def _go_design_brief(run: Path, args: argparse.Namespace) -> bool:
    path, brief, created = build_design_brief(run, args)
    _plan = brief.get("image_slots_plan") or {}
    _record_state(run, "design_brief", artifacts={"brief": str(path)},
                  created=created, output_mode=(brief.get("output_mode") or {}).get("value"),
                  image_slots_planned=len(_plan.get("slots") or []),
                  background_candidates=len(_plan.get("background_candidates") or []))

    print(f"[BRIEF] {path} {'(생성)' if created else '(기존 보존 - 사람 편집본)'}")
    print(f"  {design_brief.summary(brief)}")
    print("  이 파일을 직접 수정하는 것이 편집 UI다. 수정 후 `go`를 다시 치면 [4] 디자인 입히기(코드명 stage9)가 소비한다.")
    return created


def _go_design_contract(run: Path, args: argparse.Namespace) -> None:
    if design_contract.exists(run):
        contract = design_contract.load(run) or {}
        created = False
    else:
        brief = design_brief.load(run) or {}
        try:
            contract = design_contract.build(run, brief=brief, skins_dir=SKINS_DIR)
        except design_contract.DesignContractError as exc:
            raise PipelineInputError(str(exc)) from exc
        design_contract.save(run, contract)
        created = True
    _record_state(run, "design_contract", artifacts={"contract": str(design_contract.path(run))},
                  source=(contract.get("meta") or {}).get("source"), created=created)
    print(f"[DESIGN_CONTRACT] {design_contract.path(run)} {'(생성)' if created else '(기존 보존 - 사람 편집본)'}")
    print(f"  {design_contract.summary(contract)}")
    for _line in design_contract.surface_lines(contract):
        print(f"  {_line}")


def _go_slide_text(run: Path, *, check: bool) -> None:
    if not check:
        print(f"[SLIDE TEXT] 지시문: {slide_text.bundle(run)}")
        _record_state(run, "slide_text_bundle", artifacts={"prompt": str(run / slide_text.PROMPT)})
        return
    bad = slide_text.problems(run)
    if bad:
        raise PipelineInputError(f"원고와 견줘 보니 고칠 것이 있다 - storyline.json이나 {slide_text.MAP}을 고치고 다시 go:\n  - " + "\n  - ".join(bad))
    slide_text.check(run)
    v = slide_text.view(run) or {}
    print(f"[SLIDE TEXT] 원고 {v.get('before')}장 → 슬라이드 {v.get('after')}장 · 바뀐 장 {len(v.get('rows') or [])}")
    _record_state(run, "slide_text_check", artifacts={"map": str(run / slide_text.MAP)})


def _go_statement_insert(run: Path, args: argparse.Namespace) -> None:
    res = volume.insert_statements(run)
    print(f"[키 메시지 슬라이드] {', '.join(res['added']) or '없음'}장 앞에 넣음 · 이제 {res['slides']}장 — 검토 덱을 다시 찍는다")
    _go_render(run, args)
    volume.record_insert_sha(run)
    _record_state(run, "statement_insert", artifacts={"storyline": str(run / "storyline.json")}, added=res["added"])


def _go_review_run(run: Path) -> "bool | None":
    s = review.load_setup()
    print(f"  검토자: {review.CLI_LABEL.get(s.get('cli'), '?')} — 1~3분 걸릴 수 있다(그 CLI 사용량)")
    try:
        res = review.run_cli_review(run)
    except ValueError as exc:
        print(f"[SURFACE] 검토 의견을 받지 못했다: {exc} — 대시보드에서 검토자를 바꾸거나 연결 시험을 해 보고 go")
        return True
    _record_state(run, "review_run", artifacts={"review": str(run / review.OUT_FILE)}, reviewer=res["reviewer"],
                  items=len(res["items"]))
    print(f"[REVIEW] 의견 {len(res['items'])}개 — 05 화면 「검토 의견」에서 항목마다 반영/무시를 고른다"
          + ("" if res["items"] else f" (짚을 것 없음: {res['ok_reason'][:80]})"))
    return None


def _go_background_plan(run: Path) -> None:
    plan_key = imagedeck.background_plan.PLAN_KEY
    try:

        _mp = run / "master_design_prompt.md"
        _ver = Path(__file__).resolve().parents[2] / "VERSION"
        _br = run / "imagedeck_refs" / "body" / "refs.json"
        _tm = imagedeck.theme_ref.mode_path(run)
        if _mp.is_file() and ((_ver.is_file() and _mp.stat().st_mtime < _ver.stat().st_mtime)
                              or (_br.is_file() and _mp.stat().st_mtime < _br.stat().st_mtime)
                              or (_tm.is_file() and _mp.stat().st_mtime < _tm.stat().st_mtime)):
            imagedeck.master_bundle(run, skins_dir=SKINS_DIR)
            print(f"[THEME] 엔진이 바뀌어 테마 적용안 프롬프트를 새 판으로 다시 만들었다: {_mp} — "
                  "세션은 새 절(맞춤 테마 등)을 읽고 필요하면 적용안·theme.css를 고쳐 go.")
        if not imagedeck.background_plan_applies(run):
            return
        doc_path = run / imagedeck.MASTER_DESIGN_NAME
        contract = design_contract.load(run) or {}
        applied = (contract.get("chrome_contract") or {}).get(plan_key)
        doc = {}
        if doc_path.is_file():
            try:
                doc = json.loads(doc_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                print(f"[SURFACE] 배경 계획을 읽지 못했다 - {doc_path.name} 형식 오류: {exc}")
                return
        if isinstance(doc, dict) and doc.get(plan_key) and \
                _file_digest(doc_path) != (contract.get("art_direction") or {}).get("doc_digest"):
            _master_apply_cmd(run, argparse.Namespace(master_file=None))
            (run / PLAN_ERROR_FILE).unlink(missing_ok=True)
            return
        if applied:
            (run / PLAN_ERROR_FILE).unlink(missing_ok=True)
            slides, _ = imagedeck._plan_slides(run)
            lost = imagedeck.background_plan.unassigned(
                imagedeck.background_plan.attach(slides, contract["chrome_contract"]), contract["chrome_contract"])
            if lost:
                print(f"[SURFACE] 배경이 정해지지 않은 슬라이드: {imagedeck.background_plan.fmt_slides(lost)} - "
                      f"{doc_path.name}의 {plan_key}에 넣고 go를 다시 실행하라.")
            return
        rep = imagedeck.master_bundle(run, skins_dir=SKINS_DIR)
        print(f"[THEME] 배경 계획이 아직 없다 - 프롬프트: {rep['prompt']}")
        print(f"  직결 세션: 프롬프트대로 {doc_path.name}을 저장하고 go --run {run.name}을 다시 실행하면 "
              "적용하고 07 화면에 배경 전부를 그린다(사람에게 확정을 묻기 전에 먼저 한다).")
        if not imagedeck.background_plan.load_sources(run):
            print("  레퍼런스 PDF가 있으면 먼저: imagedeck --master-bundle --ref-pdf <PDF> "
                  f"--run {run.name} (전체 쪽을 펼쳐 규칙을 찾는다)")
    except (PipelineInputError, imagedeck.ImagedeckError, imagedeck.background_plan.BackgroundPlanError) as exc:
        print(f"[SURFACE] 배경 계획을 적용하지 못했다 - 지금 07 이미지는 계획이 빠진 모습이다: {exc}")
        try:
            (run / PLAN_ERROR_FILE).parent.mkdir(parents=True, exist_ok=True)
            (run / PLAN_ERROR_FILE).write_text(json.dumps({"error": str(exc), "at": pipeline_state.now()},
                                                          ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass


PLAN_ERROR_FILE = "theme/plan_error.json"


def _go_theme_preview(run: Path) -> None:
    try:
        route, _ = pipeline_state.render_route(run)
        rep = imagedeck.render_theme_preview(run, image_route=route == "image_infographic")
    except Exception as exc:
        print(f"[SURFACE] 테마 미리보기를 그리지 못했다 - 이미지 없이 확정하지 않는 편이 좋다: {exc}")
        print("  고친 뒤 go를 다시 치면 다시 그린다(브라우저가 없으면: python -m playwright install chromium).")
        return
    print(f"[THEME] 미리보기 {len(rep['items'])}장 {'(그대로)' if rep['reused'] else '(새로 이미지)'}: "
          f"{journey_folders.folder_path(run, '07') / journey_folders.OUTPUT_VIEW_NAME}")
    for w in rep.get("warnings") or []:
        print(f"[SURFACE] {w}")


def _browser_notice() -> None:
    try:
        import tool_check
        for line in tool_check.notice_lines():
            print(line)
    except Exception as exc:
        print(f"[안내] 바깥 도구(Playwright·codex)를 확인하지 못했다: {exc}")


def _refreeze_downstream_notice(run: Path) -> None:
    state = pipeline_state.load(run)
    stages = state.get("stages") or {}
    hit = [s for s in pipeline_state.DOWNSTREAM_OF_THEME_STAGES if s in stages]
    if not hit:
        return
    if any(s.startswith("imagedeck") for s in hit):
        print("[REFREEZE] 이 run은 이미 이미지 단계를 지났다 - 새 계약 반영: "
              "imagedeck --bundle 재실행(→produce→collect→compose)")
    else:
        print(f"[REFREEZE] 이 run은 이미 하류 단계({', '.join(hit)})를 지났다 - "
              "새 계약을 반영하려면 해당 단계를 재실행하라(예: stage9 --bundle 재실행).")


def _refreeze_contract(run: Path) -> None:
    old = design_contract.path(run)
    kept = design_contract.load(run) or {}
    if old.is_file():
        try:
            kept = json.loads(old.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        prev = run / "design_contract.prev.json"
        old.replace(prev)
        print(f"[REFREEZE] 기존 계약 보존: {prev.name}")
    else:
        print("[REFREEZE] 기존 계약이 없다 — 그냥 새로 동결한다.")
    brief = design_brief.load(run) or {}
    try:
        contract = design_contract.build(run, brief=brief, skins_dir=SKINS_DIR)
    except design_contract.DesignContractError as exc:
        raise PipelineInputError(str(exc)) from exc
    plan = (kept.get("chrome_contract") or {}).get(imagedeck.background_plan.PLAN_KEY)
    if plan:
        contract["chrome_contract"][imagedeck.background_plan.PLAN_KEY] = plan
        for k in ("art_direction", "density"):
            if k in kept:
                contract[k] = kept[k]
        print("[REFREEZE] 배경 계획은 그대로 이어받았다.")
    design_contract.save(run, contract)
    _record_state(run, "design_contract", artifacts={"contract": str(design_contract.path(run))},
                  source=(contract.get("meta") or {}).get("source"), created=True, refrozen=True)
    print(f"[REFREEZE] 재동결 완료: {design_contract.path(run)} "
          "(theme_confirm 관문이 다음 판정에서 재무장된다)")
    print(f"  {design_contract.summary(contract)}")
    for _line in design_contract.surface_lines(contract):
        print(f"  {_line}")
    _refreeze_downstream_notice(run)


def _contract_stale_warning(run: Path) -> None:
    if not design_contract.exists(run):
        return
    brief_path = design_brief.brief_path(run)
    if not brief_path.is_file():
        return
    contract = design_contract.load(run) or {}
    frozen_at = (contract.get("meta") or {}).get("frozen_at")
    if not frozen_at:
        return
    try:
        frozen_stamp = dt.datetime.fromisoformat(frozen_at)


        brief_mtime = dt.datetime.fromtimestamp(brief_path.stat().st_mtime).replace(microsecond=0)
    except (ValueError, OSError):
        return
    if brief_mtime > frozen_stamp:
        print("[GO 경고] 계약 stale — 브리핑이 더 새로움. 재동결: go --refreeze-contract")


def _sync_resolutions(run: Path) -> tuple[Path, dict, int, int]:
    deck_path = run / "deck.json"
    if not deck_path.exists():
        raise PipelineInputError(f"deck.json 없음: {deck_path} (먼저 render 실행)")
    deck = json.loads(deck_path.read_text(encoding="utf-8"))
    return review_resolve.sync(run, deck)


def _go_resolution_skeleton(run: Path) -> None:
    try:
        path, doc, added, _ = _sync_resolutions(run)
    except PipelineInputError:
        return
    pending = sum(1 for i in doc["items"] if not i.get("decision") and not i.get("stale"))
    print(f"[RESOLVE] {path} (신규 {added}건 · 미결 {pending}건)")
    print("  이 파일의 decision을 채우는 것이 편집 UI다 — 비워두면 태그는 유지된다(코드는 임의로 안 지운다).")


def _go_review_resolve(run: Path, args: argparse.Namespace) -> None:
    path, doc, added, stamped = _sync_resolutions(run)
    if stamped:
        print(f"[RESOLVE] 결정 기록 시각 각인 {stamped}건 → {path}")
    stages_before = set((pipeline_state.load(run).get("stages") or {}).keys())
    _go_render(run, args)
    reapplied = []
    if "wireframe_apply" in stages_before and (run / "wireframe.json").is_file():
        _go_wireframe(run, args, apply=True)
        reapplied.append("「슬라이드 배치」")
    if "stage9_apply" in stages_before and (run / "design_overrides.json").is_file():
        _go_stage9(run, args, apply=True)
        reapplied.append("[4]디자인")
    if reapplied:
        print(f"[RESOLVE] 재렌더로 벗겨진 {'·'.join(reapplied)} 적용을 다시 입혔다")
    gate = _gating(run)
    res = gate.get("review_resolution") or {}
    _record_state(run, "review_resolve", artifacts={"resolutions": str(path)},
                  items_total=res.get("items_total", len(doc["items"])),
                  resolved=res.get("resolved", 0),
                  tags_removed=res.get("tags_removed", 0),
                  review_needed_total=gate.get("review_needed_total"))
    print(f"[RESOLVE] 잔존 검토요망 {gate.get('review_needed_total')}건 "
          f"(해소 {res.get('resolved', 0)} · 보류 {res.get('deferred', 0)} · 미결 {res.get('pending', 0)})")


def _go_deck_review_bundle(run: Path, args: argparse.Namespace) -> None:
    out = bundle_deck_review(run, args)
    _record_state(run, "deck_review_bundle", artifacts={"prompt": str(out)})
    print(f"[REVIEW BUNDLE] {out}")


def _go_deck_review_collect(run: Path, args: argparse.Namespace) -> None:
    rep = collect_deck_review(run)
    _record_state(run, "deck_review", artifacts={"review": rep["path"]},
                  verdict=rep["verdict"], chars=rep["chars"])
    print(f"[REVIEW] {rep['path']} verdict={rep['verdict']} chars={rep['chars']}")
    print("  평가는 판단 자료다 — 승인은 사람이 디자인 관문에서 결정한다(차단하지 않는다).")


def _go_stage9(run: Path, args: argparse.Namespace, *, apply: bool) -> None:
    stage9_cmd(_ns(
        run_dir=str(run), slides=None, design_guide=args.design_guide, pack=args.pack,
        apply=apply, fill_images=False, no_generate=False, overrides=None, json=False,
        skins=getattr(args, "skins", None),
    ))


def _go_wireframe(run: Path, args: argparse.Namespace, *, apply: bool) -> None:
    wireframe_cmd(_ns(
        run_dir=str(run), bundle=not apply, wf_apply=apply, file=None,
        pack=args.pack, skins=getattr(args, "skins", None),
    ))
    if apply:
        wf = _gating(run).get("wireframe") or {}
        stats = wf.get("stats") or {}
        gap = len(wf.get("catalog_gap") or [])
        print(f"  [결과] 재조판 {stats.get('slides_in_wireframe')}장 · 조합 {stats.get('unique_combos')}종 "
              f"· catalog_gap {gap}건")
        print(f"  덱 미리보기: {run / 'deck.html'}")


def _go_refine_bundle(run: Path, args: argparse.Namespace) -> None:
    refine_cmd(_ns(run_dir=str(run), bundle=True, collect=False, handoff=False, file=None))


def _go_refine_collect(run: Path, args: argparse.Namespace) -> bool:
    refine_cmd(_ns(run_dir=str(run), bundle=False, collect=True, handoff=False, file=None))
    st = (pipeline_state.load(run).get("stages") or {}).get("refine_collect") or {}
    print(f"  [결과] 명세 {st.get('slides_spec')}장 · 레퍼런스 {st.get('refs')}건 "
          f"· catalog_gap {st.get('catalog_gap')}건 · content_gap {st.get('content_gaps')}건")


    return False


def _go_imagedeck_bundle(run: Path, args: argparse.Namespace) -> None:
    _, wf_mode = pipeline_state.render_route(run)
    imagedeck_cmd(_ns(run=str(run), bundle=True, collect=False, compose=False,
                      skin=None, wireframe_mode=wf_mode, ref=None, ab=None))
    _preview(run)


def _preview(run: Path) -> None:
    rep = imagedeck.compose_preview(run)
    if rep:
        print(f"[조립 미리보기] {imagedeck.PREVIEW_HTML} - 이미지 {rep.get('images_used', 0)}/{rep.get('slides', 0)}장"
              + (f" · 아직 없는 장 {len(rep.get('missing') or [])}" if rep.get("missing") else ""))


def _go_imagedeck_drawn(run: Path, args: argparse.Namespace) -> None:
    _drawn_shoot(run)


def _drawn_shoot(run: Path) -> int:
    rep = imagedeck.shoot_drawn(run)
    for n in rep["notes"]:
        print(f"  「맞춤 슬라이드」 {n}")
    print(f"「맞춤 슬라이드」 찍은 슬라이드 {', '.join(rep['shot']) or '없음'}"
          + (f" · HTML 없는 장 {', '.join(rep['missing'])}" if rep["missing"] else "")
          + (f" · 점검 실패 {', '.join(rep['bad'])}" if rep["bad"] else ""))
    if rep["bad"]:
        raise PipelineInputError("「맞춤 슬라이드」 점검 실패 - drawn/NN.html을 고치고 다시 하라: "
                                 + "; ".join(f"{k}장 {', '.join(v)}" for k, v in rep["bad"].items()))
    _record_state(run, "imagedeck_drawn", artifacts={"shot": rep["shot"]})
    _preview(run)
    return 0


def _go_imagedeck_collect(run: Path, args: argparse.Namespace) -> None:
    imagedeck_cmd(_ns(run=str(run), bundle=False, collect=True, compose=False,
                      skin=None, wireframe_mode="auto", ref=None, ab=None))
    _preview(run)


    review = imagedeck.collect_review_knowledge(run)
    if review.get("errors"):
        raise PipelineInputError(
            "imagedeck_review 지식 보고 검증 실패(차단):\n  - " + "\n  - ".join(review["errors"])
            + f"\n  {run / imagedeck.REVIEW_MD} 의 '지식 사용 기록'을 고치고 `go`를 다시 쳐라."
        )
    if review.get("recorded"):
        kc = knowledge_ledger.stage_counts(run, "imagedeck_review")
        print(f"[IMAGEDECK REVIEW] 지식 사용 기록 수거: 카드 {kc['cards']} · 웹 {kc['web']}건")


def _go_imagedeck_compose(run: Path, args: argparse.Namespace) -> None:
    imagedeck_cmd(_ns(run=str(run), bundle=False, collect=False, compose=True,
                      skin=None, wireframe_mode="auto", ref=None, ab=None))


def _go_auto_decide(run: Path) -> None:
    key = _run_state_view(run)["next"].get("auto_key")
    if not key:
        return
    if key in rewind.GATE_ORDER:
        try:
            rewind.snapshot(run, key)
        except Exception as exc:
            print(f"[WARN] 되돌림 지점을 남기지 못함({key}): {exc}", file=sys.stderr)
    try:
        print(f"[자동] {auto_mode.WHAT[key][1]}: {auto_mode.decide(run, key)}")
    except Exception as exc:
        auto_mode.fail(run, key, str(exc)[:200] or type(exc).__name__)
        print(f"[자동] {auto_mode.WHAT[key][1]}을(를) 정하지 못했다 — 사람에게 멈춘다: {exc}", file=sys.stderr)


def _auto_tail(run: Path, step: dict) -> None:
    if step.get("for_stage") == "image_look":
        image_look.write_prompt(run)
    if step.get("auto_try"):
        auto_mode.mark_try(run, step["auto_try"])
    if step["kind"] == "llm" and not step.get("awaiting_human"):
        auto_mode.count_same(run, step)
        print("\n[자동 모드] 위 일을 끝내면 **사용자에게 묻거나 보고하지 말고 곧바로 go를 다시 친다.** 「사람 차례」나 완료가 나올 때까지 되풀이한다"
              "(이미지 생성도 이어서 한다). 사람 차례가 나오면 그때 무엇을 볼지 한 번만 알린다.")


def _go_editable_pptx(run: Path) -> None:
    rep = editable_pptx.build(run)
    print(f"[EDITABLE] 옮김 {len(rep['done'])}장" + (f" · 못 옮김 {', '.join(rep['failed'])}장" if rep["failed"] else ""))


def editable_pptx_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)
    only = [x.strip() for x in str(args.only or "").split(",") if x.strip()]
    known = {k for e in editable_pptx.targets(run) for k in (e["key"], e["n"])}
    bad = [x for x in only if x not in known]
    if bad:
        raise PipelineInputError(f"13에서 「고칠 수 있게」를 고른 슬라이드가 아니다: {', '.join(bad)}")
    rep = editable_pptx.build(run, only or None)
    for k in rep["done"]:
        r = editable_pptx.result(run, k) or {}
        shot = run / editable_pptx.DIR / f"{editable_pptx._stem(k)}_{'pptx' if r.get('ppt') else 'html'}.png"
        print(f"  {k}장: {shot}" + (f" · 빠진 글 {len(r['missing'])}개: " + " / ".join(x[:30] for x in r["missing"][:5]) if r.get("missing") else " · 글 빠짐 없음"))
        for n in r.get("notes") or []:
            print(f"    - {n}")
    if not rep["done"] and not rep["failed"]:
        print("바꿀 슬라이드가 없다.")
    return 1 if rep["failed"] else 0


def _go_refine_handoff(run: Path, args: argparse.Namespace) -> bool:
    refine_cmd(_ns(run_dir=str(run), bundle=False, collect=False, handoff=True, file=None))
    return True


_DOWNSTREAM_NOTICE = ("이후 남은 단계: 「슬라이드 배치」 잡기 > [4]디자인 입히기 > [4+]디자인 고도화 > [5]마무리·검토 "
                      "(동결=방향·메시지 확정이지, 시각 완성이 아니다 - 디자인은 뒤에서 계속 좋아진다)")


def go_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)
    lock = _go_lock(run)
    if lock is None:
        return 0
    try:
        rc = _go_cmd_locked(run, args)
        for _ in range(12 if auto_mode.on(run) else 0):
            step = _run_state_view(run)["next"]
            if rc != 0 or step["kind"] != "command" or step.get("stage") in (None, "approve"):
                _auto_tail(run, step)
                break
            args.confirm = False
            rc = _go_cmd_locked(run, args)
        return rc
    finally:
        lock.unlink(missing_ok=True)


GO_LOCK = ".go.lock"
GO_LOCK_STALE_S = 900


def _go_lock(run: Path) -> "Path | None":
    p = run / GO_LOCK
    try:
        fd = os.open(str(p), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            age = time.time() - p.stat().st_mtime
        except OSError:
            age = 0
        if age < GO_LOCK_STALE_S:
            print(f"[GO 대기] 이 run에서 다른 go가 진행 중이다(웹 화면의 진행 또는 다른 채팅 — {int(age)}초 전 시작). "
                  "끝난 뒤 status로 다음 할 일을 보고 다시 go를 친다(겹쳐 돌면 같은 파일을 두 번 쓴다).")
            return None
        p.unlink(missing_ok=True)
        return _go_lock(run)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"{os.getpid()} {pipeline_state.now()}\n")
    return p


def _go_cmd_locked(run: Path, args: argparse.Namespace) -> int:

    saved = _go_saved_render(run)
    if not getattr(args, "pack", None):
        args.pack = saved.get("pack") or "core"
    if not getattr(args, "skins", None) and _go_render_skins(run, args):
        print(f"[GO] 지난 렌더 설정을 이어 쓴다: pack={args.pack} · skins={_go_render_skins(run, args)}")

    if getattr(args, "gates", None):
        gates.save_config(run, profile=args.gates)
        print(f"[GO] 관문 프로파일 변경: {args.gates}")

    if getattr(args, "redo_skeleton", False):
        _redo_skeleton(run)

    if getattr(args, "refreeze_contract", False):
        _refreeze_contract(run)
    else:
        _contract_stale_warning(run)

    _apply_skeleton_patch(run, args)
    late = _write_skeleton_patch_prompt(run)
    if late:
        print(f"[SURFACE] 슬라이드 {imagedeck.background_plan.fmt_slides(late)}의 「배치」 레퍼런스가 「슬라이드 배치」에 아직 반영되지 "
              f"않았다 - {run / _body_refs().PATCH_PROMPT} 대로 {_body_refs().PATCH_NAME}을 저장하고 go를 다시 실행하라.")

    if args.confirm:
        view = _run_state_view(run)
        step = view["next"]
        if step["kind"] != "checkpoint":
            print(f"[GO] --confirm: 지금 대기 중인 체크포인트가 없다 (현재: {step['kind']}).", file=sys.stderr)
        else:
            cp = step["checkpoint"]
            if pipeline_state.is_human(cp):
                label = pipeline_state.CHECKPOINT_LABEL[cp]
                print(
                    f"[GO 거부] '{label}'은 사람 전속 관문 — "
                    "대시보드(http://127.0.0.1:8754)에서 검토/건너뛰기를 눌러라. "
                    "--confirm은 이 관문에 무효.",
                    file=sys.stderr,
                )
                return 2
            pipeline_state.clear_checkpoint(run, cp)
            if cp in pipeline_state.OPTIONAL_CHECKPOINTS:
                print(f"[GO] 선택 관문 건너뜀(또는 완료): {pipeline_state.CHECKPOINT_LABEL[cp]}")
            else:
                print(f"[GO] 체크포인트 통과: {pipeline_state.CHECKPOINT_LABEL[cp]}")
            if cp == "decision":
                print(f"  {_DOWNSTREAM_NOTICE}")


    executors = {
        "skeleton": lambda: _go_skeleton(run, args),
        "skeleton_refresh": lambda: _go_skeleton_refresh(run, args),
        "our_questions_bundle": lambda: _go_our_questions_bundle(run, args),
        "message_map_bundle": lambda: _go_message_map_bundle(run, args),
        "message_map": lambda: _go_message_map_collect(run, args),
        "storyline_bundle": lambda: _go_storyline_bundle(run, args),
        "render": lambda: _go_render(run, args),
        "design_brief": lambda: _go_design_brief(run, args),
        "design_contract": lambda: _go_design_contract(run, args),
        "review_resolve": lambda: _go_review_resolve(run, args),

        "wireframe_bundle": lambda: _go_wireframe(run, args, apply=False),
        "wireframe_apply": lambda: _go_wireframe(run, args, apply=True),
        "stage9_bundle": lambda: _go_stage9(run, args, apply=False),
        "stage9_apply": lambda: _go_stage9(run, args, apply=True),

        "refine_bundle": lambda: _go_refine_bundle(run, args),
        "refine_collect": lambda: _go_refine_collect(run, args),
        "refine_handoff": lambda: _go_refine_handoff(run, args),

        "imagedeck_bundle": lambda: _go_imagedeck_bundle(run, args),
        "imagedeck_drawn": lambda: _go_imagedeck_drawn(run, args),
        "imagedeck_collect": lambda: _go_imagedeck_collect(run, args),
        "imagedeck_compose": lambda: _go_imagedeck_compose(run, args),
        "deck_review_bundle": lambda: _go_deck_review_bundle(run, args),
        "deck_review": lambda: _go_deck_review_collect(run, args),
        "review_run": lambda: _go_review_run(run),
        "slide_text_bundle": lambda: _go_slide_text(run, check=False),
        "slide_text_check": lambda: _go_slide_text(run, check=True),
        "statement_insert": lambda: _go_statement_insert(run, args),
        "editable_pptx_build": lambda: _go_editable_pptx(run),
        "auto_decide": lambda: _go_auto_decide(run),
    }

    paused_stage: str | None = None
    for _ in range(len(pipeline_state.STAGE_ORDER) + 2 + (len(auto_mode.WHAT) if auto_mode.on(run) else 0)):
        view = _run_state_view(run)
        step = view["next"]
        if step["kind"] == "checkpoint" and pipeline_state.is_human(step["checkpoint"]):
            gate = step["checkpoint"]
            try:
                rewind.snapshot(run, gate)
            except Exception as exc:
                print(f"[WARN] 되돌림 지점을 남기지 못함({gate}): {exc}", file=sys.stderr)

            if gate == "decision":
                _go_style_apply(run)


            try:
                journey_check.collect_ack(run, gate)


                _chk = journey_check.read(run, gate)
                for _mark in (_chk or {}).get("unknown_marks") or []:
                    print(f"[SURFACE] 검토_체크에 인식 불가 표기: '{_mark}' - [x]로 고쳐라 "
                          f"(빈칸은 [ ], 체크는 [x]. 대소문자/앞뒤 공백은 허용된다)")
            except Exception as exc:
                print(f"[WARN] journey_check 수거 실패({gate}): {exc}", file=sys.stderr)
            ack = pipeline_state.read_ack(run, gate)
            if ack is not None:
                changed = pipeline_state.is_stale(run, gate, ack["at"])
                if changed:
                    print(f"[GO 대기] waiting_human:{gate} (ack가 산출물 변경보다 오래됨 - 재검토 필요)")
                    break


                pre = _decision_precheck_errors(run) if gate == "decision" else []
                if pre:
                    print("[GO 대기] decision 체크는 받았지만 아직 통과시키지 않는다 - storyline 지식 보고가 "
                          "비어 있어 다음 단계(렌더)가 막힌다:", file=sys.stderr)
                    for e in pre:
                        print(f"  - {e}", file=sys.stderr)
                    print("  storyline.json의 knowledge_used를 채운 뒤 go를 다시 쳐라. 파일이 바뀌므로 "
                          "관문이 재무장된다 - 체크 전에 이 안내가 먼저 떴어야 했다(아래 정지 안내 참고).",
                          file=sys.stderr)
                    break
                pipeline_state.clear_checkpoint(run, gate)
                print(f"[GO] ack 확인: {gate} decision={ack['decision']} via={ack.get('via', 'dashboard')}")
                continue


            if gate in gates.GATE_IDS:
                gd = gates.decide(run, gate)
                if gd["action"] == "auto_pass" and gate == "theme_confirm":


                    _go_background_plan(run)
                    _go_theme_preview(run)
                    if _run_state_view(run)["next"].get("checkpoint") != gate:
                        continue
                if gd["action"] == "auto_pass":
                    gates.write_auto_ack(run, gate, gd)
                    pipeline_state.clear_checkpoint(run, gate)
                    print(f"[GO] 자동 통과(프로파일={gd['profile']}): "
                          f"{pipeline_state.CHECKPOINT_LABEL[gate]} — {gd['reason']}")
                    continue
        if step["kind"] != "command" or step["stage"] not in executors:
            break
        stage = step["stage"]
        print(f"[GO] {pipeline_state.STAGE_LABEL[stage]} …")

        if executors[stage]() is True:
            paused_stage = stage
            break
    else:
        print("[GO] 진행 한도 도달 — status로 확인하라.", file=sys.stderr)

    view = _run_state_view(run)
    step = view["next"]
    if step.get("for_stage") == "text_look":
        text_look.write_prompt(run)

    if step["kind"] == "checkpoint" and step["checkpoint"] == "decision":
        _go_resolution_skeleton(run)

        for e in _decision_precheck_errors(run):
            print(f"[SURFACE] 체크 전에 고쳐라 - 이대로 체크하면 통과 직후 막힌다: {e}")
        if volume.statement_missing(run):
            print("[SURFACE] 키 메시지 슬라이드 추천이 없다 - 사람이 05를 보는 동안 " + str(run / volume.STATEMENT_SUGGEST) + " 에 적어라(storyline은 고치지 않는다): "
                  '{"items": {"장 번호": "왜 이 장인지 한 줄"}} (최대 ' + str(volume.STATEMENT_MAX) + '장) 또는 {"none": "없는 이유 한 줄"}. 고르는 것은 06에서 사람이 한다.')


    if (step["kind"] == "checkpoint" and step["checkpoint"] == "theme_confirm") or \
            (step["kind"] == "llm" and step.get("for_stage") == "design_contract"):
        _go_background_plan(run)
        _go_theme_preview(run)


        view = _run_state_view(run)
        step = view["next"]


    try:
        journey_report = journey_folders.sync(run)
        if journey_report.get("newly_opened"):
            print(f"[JOURNEY] 새 폴더: {', '.join(journey_report['newly_opened'])}")
        if journey_report.get("views_rendered"):
            print(f"[JOURNEY] 가독 뷰 갱신: {', '.join(journey_report['views_rendered'])}")
        if journey_report.get("meeting_notes_created"):
            print(f"[JOURNEY] 회의체 메모 신설(최초 1회): {', '.join(journey_report['meeting_notes_created'])}")
    except Exception as exc:
        print(f"[WARN] journey 폴더 동기화 실패: {exc}", file=sys.stderr)


    if step["kind"] == "checkpoint" and step["checkpoint"] == "decision":
        _go_style_prepare(run)


    if step["kind"] == "checkpoint" and pipeline_state.is_human(step["checkpoint"]):
        try:
            check_path = journey_check.issue(run, step["checkpoint"], create=True)
            if check_path:
                print(f"[JOURNEY] 검토_체크 발급/갱신: {check_path}")
        except Exception as exc:
            print(f"[WARN] journey_check 발급 실패: {exc}", file=sys.stderr)

    if step["kind"] == "llm" and step.get("substep") == "edit_agent":
        print(f"[EDITABLE] 지시문: {editable_pptx.write_prompt(run)}")

    if args.json:
        print(json.dumps(view, ensure_ascii=False, indent=2))
        return 0

    print()
    print(pipeline_state.format_status(view))
    if paused_stage in ("skeleton", "skeleton_refresh"):


        print(f"\n[GO 정지] 「슬라이드 구성」을 역제안했다: 전 슬라이드를 예시 데이터로 즉시 렌더했다(0토큰).")
        print(f"  덱 미리보기: {run / 'deck.html'}")
        print(f"  구성 편집(편집 UI): {skeleton.skeleton_path(run)}  · 뺄 슬라이드는 슬라이드를 지우고, 바꿀 슬라이드는 template_id/section을 고쳐라.")
        print("  이 구성을 보고 뺄 슬라이드/바꿀 슬라이드를 정하라. 확정되면 `go`를 다시 쳐라.")
        print("  다음 `go`는 확정된 「슬라이드 구성」 구조를 LLM이 채우도록 핸드오프한다(백지 창작이 아니라 구조 채우기).")
        _ask_deck_form(run)
    elif paused_stage == "design_brief":
        print(f"\n[GO 정지] {design_brief.brief_path(run)} 을 검토·수정하라. 다음 `go`가 소비한다.")
        print("  (수정 없이 그대로 진행하려면 그냥 `go`를 다시 쳐라 — 브리핑은 기본값으로 확정된다.)")
        print(f"  {_DOWNSTREAM_NOTICE}")
    elif paused_stage == "refine_collect":

        print(f"\n[GO 정지] 디자인 고도화 명세·레퍼런스를 검토하라(완성 디자인보다 먼저·값싸게).")
        print(f"  명세 편집(편집 UI): {run / 'design_spec.json'}")
        print(f"  레퍼런스: {run / 'design_refs'}")
        print("  검토·조정 후 `go`를 다시 치면 [4+] 실행 핸드오프를 생성한다.")
    elif paused_stage == "refine_handoff":

        print(f"\n[GO 정지] 디자인 고도화 실행 핸드오프를 생성했다: {run / 'refine_handoff' / 'prompt.md'}")
        print("  실행자(Claude Design 등)에 전달하고, 산출물은 (A) design_overrides.json 확장 후 "
              "`stage9 --apply` 또는 (B) 완성 HTML을 `approve --ingest`로 회수하라.")
        print("  고도화를 건너뛰고 평가로 진행하려면 그냥 `go`를 다시 쳐라(핸드오프는 선택적 정련이다).")
    elif step["kind"] == "llm" and step.get("awaiting_human"):

        _what = {"eligibility": "참가 자격이 없는 공고를 연습으로 계속할지 정하기", "structure": "「쪽 구조」 고르기", "ref_board": "「슬라이드별 제작 방식」 고르기", "slide_form": "「슬라이드별 제작 방식」 고르기", "ref_table": "레퍼런스 표 확정",
                 "theme_plan": "「테마 구성」 정하기", "key_message": "「핵심 문장 모양」 고르기",
                 "ref_check_07": "「레퍼런스와 다른 것」 정하기", "ref_check_11": "「레퍼런스와 다른 것」 정하기",
                 "editable_review": "PPT로 옮긴 결과 확인", "trial": "먼저 그린 한 장 보고 정하기", "auto_trouble": "자동 진행이 멈춘 이유 보고 정하기"}.get(step["awaiting_human"], "웹에서 고르기")
        print(f"\n[GO 정지] 사람 결정 필요 — {_what} (run 화면에서. 에이전트는 기다린다)")
    elif step["kind"] == "llm":
        print(f"\n[GO 정지] LLM 산출물 필요 ({step['handoff']} 모드)")
        if str(step.get("command") or "").startswith(str(run / "wireframe_prompt")):
            _ask_body_refs(run)
            _ask_ref_board(run)
    elif step["kind"] == "checkpoint":
        if pipeline_state.is_human(step["checkpoint"]):
            print(f"[GO 대기] waiting_human:{step['checkpoint']}")
        print(f"\n[GO 정지] 사람 결정 필요 — {pipeline_state.CHECKPOINT_LABEL[step['checkpoint']]}")

        for path in step.get("review", []):
            print(f"  검토: {path}")
        check = pipeline_state.human_check_path(run, step)
        if check:
            print(f"  확인 표시(대시보드 대신): {check} 의 [ ]를 [x]로 바꾸고 `go`")
        if step["checkpoint"] == "imagedeck_prompt_ack":
            _ask_capture_mode(run)
            _ask_produce_mode(run)
    return 0


def ship_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)
    view = _run_state_view(run)
    if "render" not in view["stages"]:
        raise PipelineInputError(f"렌더 산출물이 없다 — 먼저 `go --run {run.name}`")
    if auto_mode.on(run) and pipeline_state.read_ack(run, "design") is None:
        raise PipelineInputError("자동 모드로 만든 덱은 사람이 아직 확인하지 않았다 — run 화면 13에서 「제출 전에 볼 것」을 보고 "
                                 "PPTX 버튼을 누르게 하라(누르는 것이 사람의 확인으로 남는다).")
    _require_human_ack(run, "design")


    _open = review_resolve.open_items(run, undecided=True)
    if _open:
        print(f"[SHIP 경고] 「확인 필요」 {len(_open)}건이 남은 채 승인한다 — 사람에게 목록을 보이고 물어라"
              f"(run 화면 「확인 필요」에서 채우거나 「이대로 확정」하면 다시 묻지 않는다):", file=sys.stderr)
        for it in _open[:20]:
            print(f"  - {it['slide_id']}장 {it['slide_title'][:24]}: {it['tag'][:70]}", file=sys.stderr)


    _ex_slides = (_gating(run).get("example_slides") or [])
    if _ex_slides:
        print(f"[SHIP 경고] 예시 데이터 {len(_ex_slides)}건이 실데이터로 교체되지 않은 채 승인한다 "
              f"(슬라이드 {_ex_slides}) · 해소지의 해당 태그를 fact_supplied로 교체하면 예시 마크가 사라진다: "
              f"{review_resolve.resolutions_path(run)}", file=sys.stderr)

    if not view["checkpoints"].get("design", {}).get("cleared_at"):

        if "deck_review" not in view["stages"]:
            print("[SHIP 경고] deck_review.md 없이 승인한다 — 디자인 관문의 판단 자료가 없다. "
                  f"평가를 원하면 `go --run {run.name}` 후 다시 ship.", file=sys.stderr)


    for w in _image_provenance_ship_warnings(_gating(run)):
        print(f"[SHIP 경고] {w}", file=sys.stderr)

    rc = approve_cmd(_ns(run_dir=str(run), ingest=args.ingest, source=args.source))
    if rc != 0:
        return rc

    if args.pptx:
        _route, _ = pipeline_state.render_route(run)
        if _route == "image_infographic" and args.pptx_mode != "image":


            rep = imagedeck.compose_pptx(run)
            shutil.copyfile(rep["out"], run / "deck.pptx")
            editable_pptx.mark_made(run)
            if rep.get("editable_body"):
                print(f"[PPTX] 본문을 글상자·도형으로 넣은 슬라이드: {', '.join(rep['editable_body'])}장")
            _left = [e["key"] for e in editable_pptx.targets(run) if e["key"] not in (rep.get("editable_body") or []) and editable_pptx.state(run, e) != "pic"]
            if _left:
                print(f"  [주의] 13에서 아직 정하지 않아 본문을 그림으로 넣은 슬라이드: {', '.join(_left)}장")
            print(f"[PPTX·hybrid] {run / 'deck.pptx'} 슬라이드={rep['slides']} "
                  f"이미지={rep['images_used']} 네이티브={rep['html_native']} (정본 - 「슬라이드 프레임」 수정 가능)")
            _theme_report(rep)
            _notes_report(rep)
            if rep["missing"]:
                print(f"  [주의] 이미지 누락 {len(rep['missing'])}건: {rep['missing']}")
            _record_state(run, "approve",
                          artifacts={"approval": str(run / "approval.json"),
                                     "pptx": str(run / "deck.pptx")},
                          surface="static" if not args.ingest else "claude-design",
                          pptx_mode="hybrid_imagedeck", theme_lost=rep.get("theme_lost") or [])
        elif args.pptx_mode == "image":


            rep = _ship_pptx_image(run, view, getattr(args, "source_html", None) or "auto")
            print(f"[PPTX·image] {rep['out']} slides={rep['slides']} source={rep['source_html']}"
                  + (f" · 발표자 노트 {rep['notes']}장" if rep.get("notes") else ""))
            for w in rep["warnings"]:
                print(f"  [주의] {w}")
            _record_state(run, "approve", artifacts={"approval": str(run / "approval.json"), "pptx": rep["out"]},
                          surface="static" if not args.ingest else "claude-design", pptx_mode=args.pptx_mode)
        else:


            deck = json.loads((run / "deck.json").read_text(encoding="utf-8"))
            *_, add_specs, _render_html = _app_modules()
            rendered = view["stages"]["render"]
            skins = rendered.get("skins") or None
            pack = rendered.get("pack", "house_a")
            rep = add_specs(deck, pack, run / "deck.pptx", skins=skins, mode=args.pptx_mode)
            print(f"[PPTX] {rep['out']} warnings={len(rep['warnings'])}")
            print("  [주의] pptx는 [4] 디자인 입히기(코드명 stage9) override·image_slots를 지원하지 않는다(add_specs 시그니처가 근거).")
            _record_state(run, "approve", artifacts={"approval": str(run / "approval.json"), "pptx": rep["out"]},
                          surface="static" if not args.ingest else "claude-design", pptx_mode=args.pptx_mode)

    print()
    print(pipeline_state.format_status(_run_state_view(run)))
    print(archive.hint_line(run))
    return 0


def _imagedeck_refs(run: Path, args: argparse.Namespace) -> list[str]:
    return list(getattr(args, "ref", None) or [])


def _master_bundle_cmd(run: Path, args: argparse.Namespace) -> int:
    if getattr(args, "ref_pdf", None):
        try:
            imagedeck.background_plan.register_source(run, args.ref_pdf)
        except imagedeck.background_plan.BackgroundPlanError as exc:
            raise PipelineInputError(str(exc)) from exc
    rep = imagedeck.master_bundle(run, skins_dir=SKINS_DIR)
    _record_state(run, "imagedeck_master_bundle", artifacts={"prompt": rep["prompt"]},
                  institution_present=rep["institution_present"], company_present=rep["company_present"],
                  refs_source=rep["refs_source"], content_present=rep["content_present"])
    print(f"[MASTER BUNDLE] {rep['prompt']}")
    print(f"  발주처 조사={'있음' if rep['institution_present'] else '없음'} · "
          f"자사 프로필={'선택됨' if rep['company_present'] else '없음'} · "
          f"레퍼런스={rep['refs_source']}({rep['refs_count']}장) · "
          f"내용={'있음' if rep['content_present'] else '없음(디자인 선행 가능)'}"
          + (" · 배경 계획 지시 포함" if rep["background_plan"] else ""))
    try:
        profile = gates.load_config(run).get("profile")
    except Exception:
        profile = None
    contract = design_contract.load(run)
    if contract is not None and design_contract.is_full_skin(contract) and not rep["background_plan"]:
        print("  [안내] 차용 스킨이 이미 완전 스펙(full_skin)이다 - 차용본이 곧 마스터이므로 시안 생성을 생략해도 된다.")
    elif profile == "express":
        print("  [express] 마스터 시안 공정은 권장(생략 가능) - 상세 안내는 축약됐다.")
    print(f"  시안 확정 후 `imagedeck --master-apply --file <{imagedeck.MASTER_DESIGN_NAME} 경로> "
          f"--run {run.name}`.")
    return 0


def _file_digest(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()[:12]


def _master_apply_cmd(run: Path, args: argparse.Namespace) -> int:
    file_arg = getattr(args, "master_file", None)
    doc_path = Path(file_arg) if file_arg else (run / imagedeck.MASTER_DESIGN_NAME)
    if not doc_path.is_file():
        raise PipelineInputError(
            f"master_design.json 없음: {doc_path} (--file로 경로를 지정하거나 먼저 --master-bundle로 "
            "프롬프트를 만들어 시안을 확정하라)"
        )
    try:
        doc = json.loads(doc_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PipelineInputError(f"master_design.json 파싱 실패: {exc}") from exc

    validation = imagedeck.validate_master_design(doc, run)
    for w in validation["warnings"]:
        print(f"[SURFACE] {w}")
    if validation["errors"]:

        raise PipelineInputError(
            f"master_design 검증 실패({len(validation['errors'])}건) — 적용 중단"
            + "".join(f"\n  [INVALID] {e}" for e in validation["errors"]))

    k_errors, k_warnings = knowledge_ledger.validate_knowledge_used(doc, "master_design")
    if k_errors:
        raise PipelineInputError(
            "master_design 지식 보고 검증 실패(차단):\n  - " + "\n  - ".join(k_errors)
            + f"\n  {doc_path} 의 knowledge_used를 채우고(빈 배열도 명시) 다시 적용하라."
        )
    for w in k_warnings:
        print(f"[SURFACE] {w}")
    knowledge_ledger.record(run, "master_design", doc.get("knowledge_used"), source_file=str(doc_path))

    registered = imagedeck.register_master_refs(run, doc.get("assets") or [])


    bg_input, decor_input = doc.get("background"), doc.get("decor_slots")
    bg_rel: str | None = None
    decor_resolved: list[dict] = []
    if bg_input or decor_input:
        bg_rel, decor_resolved = imagedeck.register_master_assets(
            run, background=bg_input, decor_slots=decor_input
        )

    prev_note = None
    if design_contract.exists(run):
        prev = run / "design_contract.prev.json"
        design_contract.path(run).replace(prev)
        prev_note = str(prev)
    brief = design_brief.load(run) or {}
    try:
        contract = design_contract.build(run, brief=brief, skins_dir=SKINS_DIR)
    except design_contract.DesignContractError as exc:
        raise PipelineInputError(str(exc)) from exc
    contract["density"] = doc.get("density", "standard")
    contract["art_direction"] = {
        "look": doc.get("look"),
        "chosen_axis": doc.get("chosen_axis"),
        "sources": doc.get("sources") or [],
        "registered_refs": registered,
        "confirmed_at": dt.datetime.now().isoformat(timespec="seconds"),
        "doc_digest": _file_digest(doc_path),
    }
    plan = doc.get(imagedeck.background_plan.PLAN_KEY)
    if plan:
        contract["chrome_contract"][imagedeck.background_plan.PLAN_KEY] = plan
    if bg_rel:
        contract["chrome_contract"].setdefault("chrome", {}).setdefault("frame", {})["image"] = bg_rel
    if decor_resolved:
        contract["chrome_contract"]["decor_slots"] = decor_resolved
    design_contract.save(run, contract)
    _record_state(run, "imagedeck_master_apply",
                  artifacts={"contract": str(design_contract.path(run)), "master_design": str(doc_path)},
                  density=contract["density"], chosen_axis=doc.get("chosen_axis"),
                  registered_refs=len(registered), background=bool(bg_rel), decor_slots=len(decor_resolved))
    print(f"[MASTER APPLY] {design_contract.path(run)} density={contract['density']} "
          f"chosen_axis={doc.get('chosen_axis') or '(없음)'} 등록 레퍼런스={len(registered)}장")
    for _line in design_contract.surface_lines(contract):
        print(f"  {_line}")
    kc = knowledge_ledger.stage_counts(run, "master_design")
    print(f"  지식: 카드 {kc['cards']} · 웹 {kc['web']}건")
    if prev_note:
        print(f"  기존 계약 보존: {prev_note} (theme_confirm 관문이 다음 판정에서 재무장된다)")
    if registered:
        print(f"  시리즈 레퍼런스 등록: {', '.join(registered)} (imagedeck --bundle이 자동 동봉)")
    if plan:
        slides, _ = imagedeck._plan_slides(run, contract["chrome_contract"])
        slides = imagedeck.background_plan.attach(slides, contract["chrome_contract"])
        rows = imagedeck.background_plan.summary_rows(slides, plan)
        print(f"  배경 {len(rows)}개(모양 {len(plan['shapes'])} x 색 {len(plan['palettes'])} 중 쓰이는 것):")
        for r in rows:
            print(f"    - {r['id']}: {imagedeck.background_plan.fmt_slides(r['ns'])}장")
        print(f"  결론: {plan['conclusion']}")
        if plan.get("expansion_note"):
            print(f"  넓힐 때: {plan['expansion_note']}")
    if bg_rel:
        print(f"  배경 동결: chrome_contract.chrome.frame.image={bg_rel} (전 슬라이드 공유 - compose가 렌더)")
    if decor_resolved:
        ids = ", ".join(str(s.get("id") or s.get("image")) for s in decor_resolved)
        print(f"  장식 슬롯 동결: chrome_contract.decor_slots={len(decor_resolved)}건({ids})")
    if bg_rel or decor_resolved:
        print("  design-assets 싱크백(선택): `curate --sync-master --run "
              f"{run.name}`로 design-assets/references/에 보관할 수 있다(DESIGN_ASSETS_LANE §1).")
    _refreeze_downstream_notice(run)
    return 0


def _preview_cmd(run: Path, args: argparse.Namespace) -> int:
    rep = imagedeck.render_deck_preview(run)
    _record_state(run, "imagedeck_preview",
                  artifacts={"deck_preview_dir": rep["out_dir"]},
                  rendered=len(rep["rendered"]), skipped_classes=rep["skipped_classes"])
    print(f"[IMAGEDECK preview] {rep['out_dir']} 렌더={len(rep['rendered'])}장")
    for r in rep["rendered"]:
        print(f"  - {r['class']}({r['image_scope']}): {r['out']}")
    if rep["skipped_classes"]:
        print(f"  건너뜀(image=none - 프롬프트 자체가 없어 프리뷰 불필요): {', '.join(rep['skipped_classes'])}")
    for w in rep["warnings"]:
        print(f"  [주의] {w}")
    print("  이후 `imagedeck --bundle`이 이 프리뷰를 전 슬라이드 4계층 레퍼런스"
          "(slide>global>deck_preview>seed)로 자동 동봉한다.")
    return 0


def _frame_refs_cmd(run: Path, args: argparse.Namespace) -> int:
    only = [x.strip() for x in (getattr(args, "only", "") or "").split(",") if x.strip()]
    rep = imagedeck.render_frame_refs(run, only=only or None)
    _record_state(run, "imagedeck_frame_refs", artifacts={"frames_dir": rep["out_dir"]},
                  rendered=len(rep["rendered"]), skipped=len(rep["skipped"]))
    print(f"[IMAGEDECK frame-refs] {rep['out_dir']} 찍음={len(rep['rendered'])}장")
    for r in rep["rendered"]:
        print(f"  - 슬라이드 {r['n']}: 제목 {r['title_px']}px · 배지 {r['badge_px']}px → {r['out']}")
    for s in rep["skipped"]:
        print(f"  [건너뜀] 슬라이드 {s['n']}: {s['reason']}")
    print("  이후 `imagedeck --bundle`이 슬라이드마다 이 틀을 Image 1(완성 틀)로 붙이고, 디자인 레퍼런스"
          "(slides/NN · global)는 그 뒤에 함께 붙인다. deck.html을 고치면 다시 찍어라.")
    return 0


def _parse_pages(args: argparse.Namespace) -> list[int]:
    pages: list[int] = []
    for tok in str(getattr(args, "pages", "") or "").split(","):
        tok = tok.strip()
        if not tok:
            continue
        if "-" in tok:
            a, b = tok.split("-", 1)
            pages.extend(range(int(a), int(b) + 1))
        else:
            pages.append(int(tok))
    return pages


def _ref_pdf_cmd(run: Path, args: argparse.Namespace) -> int:
    pages = _parse_pages(args)
    target = getattr(args, "ref_to", None) or "global"
    out = imagedeck.import_pdf_refs(run, args.ref_pdf, pages, target=target,
                                    strict=bool(getattr(args, "strict", False)))
    where = "전체 공통(global)" if target == "global" else f"장 {target} 전용(slides/{target})"
    role = "엄격 모방" if getattr(args, "strict", False) else "룩만 빌림"
    print(f"[IMAGEDECK ref-pdf] {Path(args.ref_pdf).name} {len(out)}쪽 → {where} · 역할={role}")
    for o in out:
        print(f"  - {o}")
    print("  이후 `imagedeck --bundle`이 틀(있으면) 뒤에 이 레퍼런스를 함께 붙인다.")
    return 0


def _print_deck_overrides(rep: dict) -> None:
    for o in (rep.get("deck_overrides") or []):
        tag = ("[A:재조립만]" if o["category"] == "a"
               else "[B:px변형 - 해당 장 재생성 필요할 수 있음, collect가 검출]")
        print(f"  [오버라이드] 슬라이드 {o['n']}: {', '.join(o['keys'])} - {tag}")


def imagedeck_cmd(args: argparse.Namespace) -> int:
    run = _render_run_dir(args.run, must_exist=True)


    if any(getattr(args, k, None) for k in ("body_ref", "body_ref_none", "body_ref_drop", "body_ref_list")):
        return _body_ref_cmd(run, args)
    if getattr(args, "notes_bullets", None):
        p = run / imagedeck.NOTES_FILE
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"bullets": args.notes_bullets}, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"[발표자 노트] 본문 글 = " + ("전부 싣는다" if args.notes_bullets == "all" else "화면에 없는 줄만 싣는다")
              + " - 다음 조립(--compose / ship --pptx)부터")
        if not (args.compose or args.bundle):
            return 0
    if getattr(args, "bind_html", False):
        rep = imagedeck.bind_html(run)
        print(f"[최종 틀] {display_path(Path(rep['out']))} - 본문 이미지 {len(rep['bound'])}장을 HTML 검토 덱에 얹었다"
              + (f" · 그림 없는 장 {rep['missing']}" if rep["missing"] else ""))
        print(f"  PPTX로 내려면: ship --run {run.name} --pptx --pptx-mode image --source-html final"
              "(장마다 찍어 발표자 노트와 함께 담는다)")
        return 0
    if getattr(args, "slide_model", None):
        plan = imagedeck.set_model_plan(run, args.slide_model)
        print(f"[장별 모델] 슬라이드 지정 {len(plan['slides'])}건 · 슬라이드 성격 지정 {len(plan['by_kind'])}건 "
              f"→ {imagedeck.MODEL_PLAN} (다음 --produce부터)")
        if str(APP_ROOT) not in sys.path:
            sys.path.insert(0, str(APP_ROOT))
        import codex_runner
        _model_plan_report(run, getattr(args, "model", None) or codex_runner.IMAGE_MODEL)
        if not (getattr(args, "produce", False) or getattr(args, "produce_plan", False)):
            return 0
    if getattr(args, "drawn", False):
        return _drawn_shoot(run)
    if getattr(args, "produce_plan", False):
        args.produce = True
    if getattr(args, "capture_ai", None) or getattr(args, "capture_engine", None):
        return _capture_mode_cmd(run, args)
    if getattr(args, "master_bundle", False):
        return _master_bundle_cmd(run, args)
    if getattr(args, "master_apply", False):
        return _master_apply_cmd(run, args)


    if getattr(args, "preview", False):
        return _preview_cmd(run, args)

    if getattr(args, "frame_attach", None) is not None:
        st = imagedeck.save_frame_attach(run, args.frame_attach)
        what = ("전 장" if st == "all" else ("없음(기본 - 틀은 색 안내·글자 실측 글로만 간다)" if not st
                else "장 " + ", ".join(sorted(st, key=lambda x: (len(x), x)))))
        print(f"[IMAGEDECK frame-attach] 틀 이미지 첨부 = {what} → imagedeck_refs/{imagedeck.FRAME_ATTACH_FILE}")
        if not args.bundle:
            print("  다음 `imagedeck --bundle`부터 반영된다.")
            return 0
    if getattr(args, "frame_refs", False):
        return _frame_refs_cmd(run, args)
    if getattr(args, "ref_pdf", None):
        return _ref_pdf_cmd(run, args)

    if args.bundle:


        skin_path = None
        if not design_contract.exists(run):
            skin_name = getattr(args, "skin", None)
            if not skin_name:
                brief = design_brief.load(run) or {}
                skin_name = ((brief.get("skin") or {}).get("value")) or design_contract.NEUTRAL_SKIN_NAME
            skin_path = imagedeck.resolve_skin(skin_name, SKINS_DIR)
        ab = set()
        for tok in (getattr(args, "ab", None) or []):
            ab.add(int(tok) if str(tok).isdigit() else tok)
        refs = _imagedeck_refs(run, args)
        rep = imagedeck.bundle(run, skin_path, wireframe_mode=args.wireframe_mode,
                               refs=refs, ab_slides=ab)
        _record_state(run, "imagedeck_bundle",
                      artifacts={"manifest": str(run / imagedeck.MANIFEST_NAME)},
                      skin=rep["skin"], wireframe_mode=rep["wireframe_mode"],
                      slides=len(rep["slides"]), gen_canvas=rep["gen_canvas"],
                      bundle_hash=rep["bundle_hash"],
                      overflow_splits=len(rep.get("overflow_splits") or []))
        print(f"[IMAGEDECK bundle] 스킨={rep['skin']} 모드={rep['wireframe_mode']} "
              f"장={len(rep['slides'])} 생성캔버스={rep['gen_canvas']['w']}x{rep['gen_canvas']['h']}")
        print(f"  프롬프트: {run / imagedeck.PROMPTS_DIR}  ·  매니페스트: {run / imagedeck.MANIFEST_NAME}")


        if refs:
            print(f"  레퍼런스(명시 --ref, 전 슬라이드 적용): {', '.join(refs)}")
        else:
            img_slides = [s for s in rep["slides"] if s.get("render") != "html"]
            tiers = [s.get("references_source") for s in img_slides]
            seed_n, slide_n, global_n, none_n = (tiers.count(t) for t in ("seed", "slide", "global", "none"))
            ftiers = [s.get("references_frame_source") for s in img_slides]
            fh, fp = ftiers.count("frame_html"), ftiers.count("deck_preview")
            fa = sum(1 for s in img_slides if s.get("frame_attached"))
            if fh or fp:
                print(f"  틀: 실제 deck.html {fh}장 · 엔진 견본 {fp}장 — 이미지 첨부 {fa}장"
                      + (" (기본 미첨부: 색 안내·글자 실측만. 켜려면 `--frame-attach N,..|all`)" if not fa else ""))
            if slide_n or global_n:
                print(f"  레퍼런스: 슬라이드별 {slide_n}장 · 전체 {global_n}장 (run/imagedeck_refs/).")
            body_n = sum(1 for s in img_slides if s.get("body_refs"))
            if body_n:
                print(f"  본문 레퍼런스(「이미지 화풍」·구성): {body_n}장에 붙였다 - 슬라이드별 내역은 08 화면에서 본다.")
            if seed_n:
                print(f"  레퍼런스: 시드 기본값 사용 {seed_n}장(design-assets/references/seed/, 교체 가능).")
            if none_n:
                print(f"  [주의] 레퍼런스 이미지 없음 {none_n}장 - run/imagedeck_refs/global 또는 "
                      "slides/<NN>/에 넣거나 --ref로 지정하라(시리즈 일관성).")
        caps = [s for s in rep["slides"] if s.get("render") == "capture"]
        if caps:
            cs, fmt = imagedeck.capture_slides, imagedeck.background_plan.fmt_slides
            ai = [s["n"] for s in caps if cs.mode(run, s["n"]) == "ai"]
            keep = [s["n"] for s in caps if s["n"] not in ai]
            print("  실제 캡처 슬라이드:" + (f" 초안 그대로 {fmt(keep)}장" if keep else "")
                  + (f" · AI로 다시 그림 {fmt(ai)}장(캡처는 원본)" if ai else "") + " - 08 화면에서 초안 확인")
        for note in rep.get("capture_notes") or []:
            print(f"[SURFACE] 캡처 슬라이드: {note}")
        for note in rep.get("body_ref_notes") or []:
            print(f"[SURFACE] 본문 레퍼런스: {note}")

        splits = rep.get("overflow_splits") or []
        if splits:
            for sp in splits:
                print(f"  [분할] 슬라이드 {sp['n']}: {sp['chars']}자 > 용량추정 {sp['capacity_at_min_font']}자"
                      f"(하한폰트 {sp['min_font_px']}px) - A/B 사전 분할({sp['reason']}).")
        skipped = [s for s in rep["slides"] if s.get("overflow_split_skipped")]
        for s in skipped:
            print(f"  [주의] 슬라이드 {s['n']}: 분량 초과했지만 분할 불가 - {s.get('overflow_split_skip_reason', '')}")
        _print_deck_overrides(rep)

        det = imagedeck.detect_producers()
        _rt = imagedeck.resolve_producer()
        if _rt["route"] == "session":
            guide = imagedeck.write_session_guide(run)
            print(f"  [에이전트가 직접 이미지] {_rt['why']} - 지시: {display_path(guide)}")
        elif _rt["route"] == "agy":
            print(f"  [agy 자동 생산] {_rt['why']} - 다음: `imagedeck --produce --run {run.name}` "
                  "(agy가 장마다 그리고 엔진이 크기를 맞춰 넣는다)")
        elif _rt["route"] == "codex":
            print(f"  [Codex 단발 위임] 각 프롬프트로 이미지를 그려 {run / imagedeck.SLIDES_DIR}/ 에 저장 "
                  f"(파일명=매니페스트 out_name). 이후 `imagedeck --collect --run {run.name}`.")
        else:
            guide = imagedeck.write_manual_guide(run)
            print(f"  [수동 생산 루트] codex CLI 미감지 - 가이드를 여정 폴더에 생성했다: {display_path(guide)}")
            print("     연결하려면(선택): docs/codex_연결.md — 연결 없이도 이 가이드로 끝까지 간다")
            print("  프롬프트 복붙 생성 -> 다운로드(파일명=장 번호 시작) -> "
                  f"`imagedeck --adopt <폴더> --run {run.name}` -> `imagedeck --collect --run {run.name}`.")
        return 0

    if getattr(args, "produce", False):

        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass


        det = imagedeck.detect_producers()
        _route = imagedeck.resolve_producer(getattr(args, "by", None))
        if getattr(args, "produce_plan", False) and _route["route"] != "codex":
            return _produce_plan_plain(run, _route)
        if _route["route"] == "session":
            guide = imagedeck.write_session_guide(run)
            print(f"[IMAGEDECK produce] 세션 에이전트가 직접 그리는 길({_route['why']}).")
            print(f"  지시(여정 폴더): {display_path(guide)}")
            print(f"  에이전트가 할 일: 지시대로 슬라이드마다 그려 {imagedeck.SESSION_OUT_DIR}/NN.png 로 저장 → "
                  f"`imagedeck --adopt {imagedeck.SESSION_OUT_DIR} --run {run.name}` → `go --run {run.name}`")
            print("  이미지 도구가 없는 에이전트면 멈추고 사람에게 알린다(설정을 manual이나 codex로).")
            _record_state(run, "imagedeck_session_guide", artifacts={"guide": str(guide)})
            return 0
        if _route["route"] == "manual":
            guide = imagedeck.write_manual_guide(run)
            print(f"[IMAGEDECK produce] 수동 생산 루트({_route['why']}).")
            if det.get("agy"):
                print("  (agy CLI가 있다 - agy로 자동으로 그리려면 `image-setup --use agy`.)")
            print(f"  가이드(여정 폴더): {display_path(guide)}")
            print("  절차: 프롬프트 복붙 생성 -> 이미지를 한 폴더에 다운로드(파일명=장 번호 시작) ->")
            print(f"        `imagedeck --adopt <폴더> --run {run.name}` -> `imagedeck --collect --run {run.name}`")
            print("  나중에 자동(길 A)으로 바꾸려면: docs/codex_연결.md — 연결한 뒤 "
                  "`imagedeck --produce --only <남은 장>` 으로 이어가면 된다(이미 있는 장은 건너뛴다 - 다시 그리려면 --redo).")
            _record_state(run, "imagedeck_manual_guide", artifacts={"guide": str(guide)},
                          agy_detected=bool(det.get("agy")))
            return 0
        if str(APP_ROOT) not in sys.path:
            sys.path.insert(0, str(APP_ROOT))
        if _route["route"] == "agy":
            return _produce_agy(run, args)
        import codex_runner


        runner_kw = {"cwd": run, "timeout": int(getattr(args, "timeout", 900)),
                     "effort": str(getattr(args, "effort", None) or "low")}
        if imagedeck._saved_exe("codex"):
            runner_kw["codex_exe"] = imagedeck._saved_exe("codex")
        if getattr(args, "model", None):
            runner_kw["model"] = str(args.model)
        if getattr(args, "produce_plan", False):
            return _produce_plan(run, runner_kw.get("model") or codex_runner.IMAGE_MODEL)
        trial = bool(getattr(args, "trial", False))
        if trial and not (getattr(args, "model", None) and str(getattr(args, "only", "") or "").strip()):
            print("[ERROR] --trial은 --model과 --only가 함께 있어야 한다"
                  "(예: --produce --trial --model <새 모델> --only 11,47,72).", file=sys.stderr)
            return 1
        runner = codex_runner.make_codex_runner(**runner_kw)


        _eff = runner_kw["effort"]
        _mdl = runner_kw.get("model") or f"{codex_runner.IMAGE_MODEL}(기본값)"
        print(f"[IMAGEDECK produce] 모델={_mdl} · effort={_eff}"
              + ("" if getattr(args, "model", None) else " - 바꾸려면 `--model`/`--effort`"))

        note = codex_runner.image_model_notice(runner_kw.get("model") or codex_runner.IMAGE_MODEL)
        if note["missing"]:
            print("  [주의] 이 모델이 codex 목록에 없다 - 생산이 실패하면 codex를 업데이트하거나 --model로 바꿔라.")
        if note["newer"] and not trial:
            print(f"  [새 버전] {note['newer']} 이 나와 있다. 기본값은 그대로 둔다 - 시험해 보고 정하라:")
            print(f"    imagedeck --run {run.name} --produce --trial --model {note['newer']} --only <대표 슬라이드 3개>")
        if _eff == "low":
            print("  (effort=low가 기본값: 5.5/high 대비 슬라이드당 시간 절반·px 위반 0)")
        _model_plan_report(run, _mdl.split("(")[0])
        only = {t.strip() for t in str(getattr(args, "only", "") or "").split(",") if t.strip()}
        if trial:
            rel = imagedeck.trial_slides_dir(str(args.model))
            rep = imagedeck.produce(run, runner, only=only, out_rel=rel,
                                    progress=lambda msg: print(msg, flush=True))
            sheets = imagedeck.trial_compare(run, rel, rep["generated"] + rep["skipped"])
            print(f"[IMAGEDECK trial] {args.model}: 생성 {len(rep['generated'])} · 실패 {len(rep['failed'])} "
                  f"→ {display_path(run / rel)} (본 생산 그림은 그대로)")
            for p in sheets:
                print(f"  비교(위=지금, 아래=시험): {display_path(p)}")
            if not sheets:
                print("  견줄 지금 이미지가 없어 비교 슬라이드는 만들지 않았다.")
            print("  바꾸기로 하면 app/codex_runner.py의 IMAGE_MODEL 한 줄을 고친다.")
            return 0 if not rep["failed"] else 1
        cu = imagedeck.codex_usage
        jobs = int(getattr(args, "jobs", None) or 1)
        if jobs > cu.MAX_JOBS:
            print(f"  [안내] 동시에 {jobs}장은 많다 - {cu.MAX_JOBS}장으로 줄인다(사용량이 한꺼번에 든다).")
            jobs = cu.MAX_JOBS
        gate = None
        keep = getattr(args, "keep", None)
        if keep is not None and not 0 < keep < 100:
            print("[ERROR] --keep은 0보다 크고 100보다 작은 수(남길 %)", file=sys.stderr)
            return 1
        if keep is not None and getattr(args, "no_usage_check", False):
            print("[ERROR] --keep은 사용량을 확인해야 지킬 수 있다 — --no-usage-check와 함께 쓰지 않는다", file=sys.stderr)
            return 1
        on_limit = getattr(args, "on_limit", None) or "wait"
        if not getattr(args, "no_usage_check", False):
            gate = cu.Gate(_mdl.split("(")[0], five_limit=100.0 - keep if keep is not None else float(getattr(args, "usage_limit", None) or cu.FIVE_HOUR_LIMIT),
                           wait=on_limit == "wait",
                           notify=lambda m: print(m, flush=True))
        print(f"  방식: " + ("한 장씩" if jobs == 1 else f"동시에 {jobs}장")
              + (f" · 사용량 확인 {cu.batch_size(jobs)}장마다(5시간 {gate.five_limit:.0f}%면 {'기다림' if gate.wait else '멈춤'}, "
                 f"주간 {gate.week_limit:.0f}%면 멈춤)" if gate else " · 사용량 확인 끔"))
        moved: list[str] = []
        if getattr(args, "redo", False):
            try:
                moved = imagedeck.set_aside(run, only)
            except imagedeck.ImagedeckError as exc:
                print(f"[ERROR] {exc}", file=sys.stderr)
                return 2
            print(f"  다시 그리기: {len(moved)}장의 지금 이미지를 {imagedeck.PREV_DIR}/에 보관했다"
                  + (f" ({', '.join(moved)})" if moved else " (그림이 없던 장은 그냥 새로 그린다)"))
        try:
            rep = imagedeck.produce(run, runner, only=only or None, progress=lambda msg: print(msg, flush=True),
                                    jobs=jobs, gate=gate,
                                    log_meta={"model": _mdl.split("(")[0], "effort": _eff, "jobs": jobs},
                                    default_model=_mdl.split("(")[0])
        except cu.UsageStop as exc:
            print(f"[IMAGEDECK produce] 멈춤: {exc}")
            print("  만든 슬라이드는 그대로 있다. 같은 명령을 다시 실행하면 남은 슬라이드만 만든다"
                  " (사용량 확인 없이 하려면 --no-usage-check).")
            return 1
        finally:
            _put_back(run, moved)
        _record_state(run, "imagedeck_produce",
                      generated=len(rep["generated"]), skipped=len(rep["skipped"]),
                      failed=len(rep["failed"]))
        print(f"[IMAGEDECK produce] 생성 {len(rep['generated'])} · skip {len(rep['skipped'])} · "
              f"실패 {len(rep['failed'])}")
        _print_waiting(rep)
        if rep["failed"]:
            _print_why(rep)
            print("  재실행하면 실패분만 다시 위임한다.")
        print(f"  이후 `imagedeck --collect --run {run.name}` (전량 px 실측).")
        _preview(run)
        return 0 if not rep["failed"] else 1

    if getattr(args, "manual_guide", False):

        guide = imagedeck.write_manual_guide(run)
        print(f"[IMAGEDECK manual-guide] 수동 생산 가이드 생성: {display_path(guide)}")
        print("  프롬프트 복붙 -> 다운로드(파일명=장 번호 시작) -> "
              f"`imagedeck --adopt <폴더> --run {run.name}` -> `--collect`.")
        return 0

    if getattr(args, "adopt", None):

        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, OSError):
            pass
        only = {t.strip() for t in str(getattr(args, "only", "") or "").split(",") if t.strip()}
        rep = imagedeck.adopt(run, Path(args.adopt), only=only or None)
        _record_state(run, "imagedeck_adopt",
                      adopted=len(rep["adopted"]), replaced=len(rep["replaced"]),
                      unmatched=len(rep["unmatched"]), failed=len(rep["failed"]),
                      missing=len(rep["missing"]))
        print(f"[IMAGEDECK adopt] 배치 {len(rep['adopted'])} · 교체 {len(rep['replaced'])} · "
              f"미매칭 {len(rep['unmatched'])} · 실패 {len(rep['failed'])} · 남은 장 {len(rep['missing'])}")
        for name in rep["adopted"]:
            print(f"  [ok  ] {name}")
        for name in rep["replaced"]:
            print(f"  [교체] {name}")
        for name in rep["unmatched"]:
            print(f"  [미매칭] {name} - 파일명을 슬라이드 번호로 시작하게 바꿔라(예: 05.png, A/B 장은 05A.png).")
        for msg in rep["failed"]:
            print(f"  [실패] {msg}")
        if rep["missing"]:
            print(f"  아직 없는 슬라이드: {', '.join(rep['missing'])}")
        print(f"  이후 `imagedeck --collect --run {run.name}` (전량 px 실측).")
        return 0 if not rep["failed"] else 1

    if args.collect:
        rep = imagedeck.collect(run)
        _record_state(run, "imagedeck_collect",
                      artifacts={"report": str(run / imagedeck.COLLECT_NAME)},
                      coverage=rep["coverage"], passed=rep["pass"],
                      pixel_warnings=rep.get("pixel_warnings", 0))
        cov = rep["coverage"]
        print(f"[IMAGEDECK collect] 커버리지 {cov['ok']}/{cov['total']} · "
              f"판정 {'PASS' if rep['pass'] else 'FAIL'}")
        for r in rep["slides"]:
            if r["status"] != "ok":
                print(f"  [{r['status']}] 슬라이드 {r['n']}{r.get('variant') or ''} - {r.get('reason','')}")

        if rep.get("pixel_heuristics_available"):
            print(f"  픽셀 휴리스틱 경고: {rep.get('pixel_warnings', 0)}건(warn - fail 아님)")
            for r in rep["slides"]:
                flags = ((r.get("pixel_heuristics") or {}).get("flags")) or []
                if flags:
                    print(f"    [WARN] 슬라이드 {r['n']}{r.get('variant') or ''}: {', '.join(flags)}")
        else:
            print(f"  픽셀 휴리스틱: {rep.get('pixel_heuristics_note', '미측정')}")
        print(f"  리포트: {run / imagedeck.COLLECT_MD}")
        print(f"  검수 scaffold(자동 생성): {run / imagedeck.REVIEW_MD}")
        return 0 if rep["pass"] else 1

    if getattr(args, "review_scaffold", False):
        rep = imagedeck.review_scaffold(run)
        print(f"[IMAGEDECK review] 검수 scaffold {rep['out']} (슬라이드 {rep['slides']})")
        print("  에이전트가 각 이미지를 Read로 열어 정본과 대조하고 verdict를 채운다(자동 OCR 금지).")
        print("  검수는 선택 - 사람이 바로 정독·채택해도 된다(대시보드). 최종 채택 = imagedeck_ack.")
        return 0

    if getattr(args, "compose_pptx", False):
        rep = imagedeck.compose_pptx(run)
        _record_state(run, "imagedeck_compose_pptx",
                      artifacts={"pptx": rep["out"]}, slides=rep["slides"],
                      images_used=rep["images_used"], html_native=rep["html_native"])
        print(f"[IMAGEDECK compose-pptx] {rep['out']} 슬라이드={rep['slides']} "
              f"이미지={rep['images_used']} 네이티브={rep['html_native']}")
        print("  「슬라이드 프레임」(제목·부제·푸터)과 표지·목차·간지는 PowerPoint에서 직접 수정 가능 - "
              "본문 이미지만 픽셀.")
        _theme_report(rep)
        _notes_report(rep)
        if rep["missing"]:
            print(f"  [주의] 이미지 누락 {len(rep['missing'])}건: {rep['missing']}")
        _print_deck_overrides(rep)
        return 0

    if args.compose:
        rep = imagedeck.compose(run)
        _record_state(run, "imagedeck_compose",
                      artifacts={"html": rep["out"]}, slides=rep["slides"],
                      images_used=rep["images_used"])
        print(f"[IMAGEDECK compose] {rep['out']} 슬라이드={rep['slides']} 이미지={rep['images_used']}")
        _notes_report(rep)
        if rep["missing"]:
            print(f"  [주의] 이미지 누락 {len(rep['missing'])}건: {rep['missing']}")
        if rep["chrome"]["header_h"] == 0 and rep["chrome"]["footer_h"] == 0:
            print("  [주의] 「슬라이드 프레임」 밴드 0 - 로고/제목 「슬라이드 프레임」(HTML) 없이 이미지만 조합했다(스킨 chrome 참조).")
        _print_deck_overrides(rep)
        return 0

    if getattr(args, "export", None):
        rep = imagedeck.export_outputs(run, Path(args.export))
        print(f"[IMAGEDECK export] {rep['dest']} - 신규/갱신 {len(rep['copied'])} · "
              f"최신본 skip {len(rep['skipped'])} · 총 {rep['total']}건")
        if rep["copied"]:
            print(f"  복사됨: {', '.join(rep['copied'][:10])}"
                  + (f" 외 {len(rep['copied']) - 10}건" if len(rep["copied"]) > 10 else ""))
        return 0

    raise PipelineInputError("imagedeck: --bundle / --produce / --adopt / --manual-guide / --collect / --compose / --preview / --export 중 하나를 지정하라.")


def main() -> int:
    parser = argparse.ArgumentParser(description="제안 자동화 파이프라인 (start / go / ship)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_style = sub.add_parser("style", help="문체 교정안에 대한 채팅 답 적기 — 전부/번호/반영 안 함")
    p_style.add_argument("--run", required=True)
    p_style.add_argument("--pick", required=True, help="all | none | 1,3 | 2-4")
    p_style.add_argument("--edit", action="append", help="번호=고친 글 (사람이 제안 글을 바꿔 달라고 했을 때)")
    p_route = sub.add_parser("image-setup", help="1.48 이미지 생성 방식 정하기 — codex·agy CLI(권장)·session·manual 중 고르고 시험 그림")
    p_route.add_argument("--use", choices=["codex", "agy", "session", "manual"], help="이 길로 정한다")
    p_route.add_argument("--exe", help="--use와 함께: CLI 실행 파일 경로(감지와 다를 때)")
    p_route.add_argument("--test", action="store_true", help="정한 CLI 방식로 시험 그림 한 장")
    p_rv = sub.add_parser("review-setup", help="1.54 05 검토용 CLI·모델·사고레벨 — 채팅에서 사람이 고른 것을 저장하고 시험")
    p_rv.add_argument("--use", choices=["codex", "claude", "agy", "none"], help="검토에 쓸 CLI(none = 연결 끊기)")
    p_rv.add_argument("--list", action="store_true", help="지금 이 CLI가 고를 수 있는 모델·사고레벨(그때 CLI에 묻는다)")
    p_rv.add_argument("--model", help="사람이 고른 모델(빈 값 = CLI 기본값)")
    p_rv.add_argument("--effort", help="사람이 고른 사고레벨(codex만, 빈 값 = 모델 기본)")
    p_rv.add_argument("--test", action="store_true", help="지금 조합으로 짧은 응답 시험")
    sub.add_parser("doctor", help="1.43 처음 설정 점검 — 파이썬·패키지·브라우저·그림 생산 길·지식 폴더(읽기만)")
    p_status = sub.add_parser("status", help="--run 없으면 시스템 전역 상태, 있으면 그 run의 공정 위치·다음 커맨드")
    p_status.add_argument("--run", "--run-dir", dest="run", help="N1: run의 공정 상태머신 조회")
    p_status.add_argument("--json", action="store_true")


    p_start = sub.add_parser("start", help="동사①: 입력(공고번호 or brief.md) + 모드 확정 → run 생성")
    p_start.add_argument("--bid", help="나라장터 공고번호 (어댑터 입구)")
    p_start.add_argument("--brief", help="범용 요구사항 문서 경로 (범용 입구)")
    p_start.add_argument("--mode", required=True, choices=list(pipeline_state.MODES),
                         help="secure=복붙 왕복(외부 LLM 미노출) | direct=세션 LLM/Codex 관통")
    p_start.add_argument("--run-name", dest="run_name")
    p_start.add_argument("--selected-by", dest="selected_by", choices=["user", "dashboard", "agent"],
                         default=None,
                         help="공고 선택 출처. 미지정 시 --bid는 dashboard/feedback.json Go 기록과 대조해 "
                              "자동 실측(없으면 unspecified) / --brief는 user 기본. 사람 선별이 아니면 agent로 명시.")
    p_start.add_argument("--gates", choices=list(gates.PROFILES), default=None,
                         help="관문 프로파일(full(기본)=전 관문 정지 · standard=회의 관문만 "
                              "정지 · express=비스킵 2종도 조건부). 미지정 시 gates.json 없음(=full 취급).")
    p_start.add_argument("--company", default=None,
                         help="(선택) 제안사 프로필 창고(proposal_system/companies/<id>)에서 "
                              "이 run에 쓸 회사를 선택(run/company_selection.json에 기록). 미지정 시 현행 동작 불변 "
                              "— `company --list`로 창고 확인.")

    p_go = sub.add_parser("go", help="동사②: 다음 체크포인트까지 자동 진행(멱등). LLM은 호출하지 않는다")
    p_go.add_argument("--run", "--run-dir", dest="run", required=True)
    p_go.add_argument("--confirm", action="store_true", help="대기 중인 체크포인트를 통과 처리하고 계속")
    p_go.add_argument("--gates", choices=list(gates.PROFILES), default=None,
                      help="관문 프로파일 중도 변경(gates.json에 지속). 미지정=기존 유지.")
    p_go.add_argument("--redo-skeleton", action="store_true",
                      help="message_map 개정 후 「슬라이드 배치」를 현재 메시지맵으로 재조립"
                           "(기존 skeleton.json·manifest는 .bak_redo로 보존)")
    p_go.add_argument("--refreeze-contract", dest="refreeze_contract", action="store_true",
                      help="design_brief 수정 후 design_contract.json을 재동결. 기존 계약은 "
                           "design_contract.prev.json으로 보존하고 브리핑으로 재생성 — theme_confirm 관문이 "
                           "다음 판정에서 재무장된다.")
    p_go.add_argument("--scenario", default=None,
                      help=f"역제안 스켈레톤 시나리오 id(기본 {skeleton.DEFAULT_SCENARIO}). "
                           "등록=proposal_system/scenarios/<id>.json")
    p_go.add_argument("--house-knowledge", dest="house_knowledge", default=None,
                      help="수주덱 채굴 지식 오버레이(opt-in - 목표조정 2): gseries")
    p_go.add_argument("--pack", default=None,
                      help="디자인 팩(기본: 지난 렌더의 팩, 처음이면 core)")
    p_go.add_argument("--skins")
    p_go.add_argument("--design-guide", dest="design_guide")
    p_go.add_argument("--analysis")
    p_go.add_argument("--rfp")
    p_go.add_argument("--json", action="store_true")

    p_ship = sub.add_parser("ship", help="동사③: 승인 + 산출물 확정. --pptx는 여기서만")
    p_ship.add_argument("--run", "--run-dir", dest="run", required=True)
    p_ship.add_argument("--pptx", action="store_true", help="승인된 deck.json에서 PPTX 파생(deck.html 불변)")
    p_ship.add_argument("--pptx-mode", dest="pptx_mode", default="native", choices=["native", "image", "hybrid"])
    p_ship.add_argument("--source-html", dest="source_html", default="auto",
                        choices=["auto", "deck", "images", "final"],
                        help="--pptx-mode image가 찍을 HTML: deck=HTML 검토 덱 · images=이미지 덱 · "
                             "final=검토 덱+본문 그림(deck.final.html, 없으면 만든다) · auto=종전 규칙")
    p_ship.add_argument("--ingest", help="표면②: Claude Design 편집본 HTML — 가드 후 manual_layer freeze")
    p_ship.add_argument("--source", help="편집본 출처(Artifact URL 등)")

    p_render = sub.add_parser("render", help="Ingest stage JSON or storyline and render a canonical deck")
    p_render.add_argument("--run", "--run-dir", dest="run_dir")
    p_render.add_argument("--stage6")
    p_render.add_argument("--stage7")
    p_render.add_argument("--stage8")
    p_render.add_argument("--storyline")
    p_render.add_argument("--project")
    p_render.add_argument("--pack", default="core",
                          help="디자인 테마(팩 id): core=중립 코어(기본·무채) | house_a/house_b=하우스 플러그인 예제(명시 시)")
    p_render.add_argument("--pattern-sets", help="Reserved for render workflows that also build Stage 6 bundles")
    p_render.add_argument("--pptx", action="store_true", help="Also render deck.pptx through app/render/dispatch")
    p_render.add_argument("--pptx-mode", dest="pptx_mode", default="native",
                          choices=["native", "image", "hybrid"],
                          help="PPTX 렌더 방식: native(기본, 편집가능 셰이프) | image(HTML→PNG) | hybrid. image/hybrid는 playwright 필요.")
    p_render.add_argument("--skins", help="③스킨 캐스케이드 소스(쉼표구분: 스킨이름/경로). pack.tokens 위에 순서대로 오버라이드. 예: --skins 테마04(오렌지 테마)")
    p_render.add_argument("--analysis", help="Analysis JSON for Stage7 enrichment (optional)")
    p_render.add_argument("--rfp", help="RFP text file for Stage7 enrichment (optional)")
    p_render.add_argument("--anonymize-config")
    p_render.add_argument("--json", action="store_true")
    p_render.add_argument("--skeleton", action="store_true",
                          help="「슬라이드 구성」 미리보기로 그린다(skeleton 단계로 기록 - render로 세지 않는다). 웹 「슬라이드 구성」 편집 뒤 다시 그리기용")

    p_s9 = sub.add_parser("stage9", help="디자인 디렉터 패스(렌더 후): 프롬프트 번들 또는 --apply(override 검증·병합)")
    p_s9.add_argument("--run", "--run-dir", dest="run_dir", required=True)
    p_s9.add_argument("--slides", help="모드 A: 대상 슬라이드(쉼표구분 slide_id). 미지정 시 모드 B(review_badges 밋밋)")
    p_s9.add_argument("--design-guide", dest="design_guide", help="가이드 스킨 id(쉼표구분, 캐스케이드). 미지정=전체. 등록=config knowledge.design_guides")
    p_s9.add_argument("--pack", default="core",
                      help="디자인 테마(팩 id): core=중립 코어(기본·무채) | house_a/house_b=하우스 플러그인 예제(명시 시)")
    p_s9.add_argument("--apply", action="store_true", help="design_overrides.json 검증 후 deck.html에 병합·재렌더")
    p_s9.add_argument("--fill-images", dest="fill_images", action="store_true",
                      help="§7·B-9: image_slots 채움(mood/conceptual만·evidence 금지·tier<2 degrade). tier≥2에서 codex SVG 생성. --apply와 함께 쓰면 채운 뒤 병합")
    p_s9.add_argument("--no-generate", dest="no_generate", action="store_true",
                      help="fill 시 생성 러너 비활성(전부 placeholder degrade — 배선 확인용)")
    p_s9.add_argument("--overrides", help="override 경로(기본: <run>/design_overrides.json)")
    p_s9.add_argument("--skins", help="디자인 스킨 캐스케이드(쉼표구분: 스킨이름/경로). 미지정=design_brief.skin.skins > 마지막 render의 skins 승계")
    p_s9.add_argument("--json", action="store_true")

    p_df = sub.add_parser("deckform", help="「덱 제작 방식」: --draw ai|hand(그리는 방식) --motion yes|no(움직이는 덱으로도)")
    p_df.add_argument("--run", required=True)
    p_df.add_argument("--draw", choices=["ai", "hand"], default=None)
    p_df.add_argument("--motion", default=None, help="yes | no")
    p_df.add_argument("--allow", default=None, help="쓸 수 있는 방식 쉼표 목록 - image,html,drawn,motion")
    p_fe = sub.add_parser("freeedit", help="자유 수정 — 완성 덱의 장을 엔진 제약 없이 바꾼다(원본 보존·12가 다시 열림)")
    p_fe.add_argument("--run", required=True)
    p_fe.add_argument("--slide", default=None, help="장 번호")
    p_fe.add_argument("--image", default=None, help="수정본 그림(PNG 등)")
    p_fe.add_argument("--html", default=None, help="수정본 HTML(자리 크기로 찍는다)")
    p_fe.add_argument("--full", action="store_true", help="장 전체를 바꾼다(머리·꼬리까지) — 기본은 본문 자리")
    p_fe.add_argument("--why", default=None, help="무엇을 왜 바꿨는지 한 줄(run 화면에 보인다)")
    p_fe.add_argument("--revert", action="store_true", help="원본으로 되돌린다")
    p_fe.add_argument("--list", action="store_true", help="지금 수정본 목록")
    p_rb = sub.add_parser("refboard", help="레퍼런스 장 표 — 장마다 만드는 방식 추천(그림으로 보고 고른다)")
    p_rb.add_argument("--run", required=True)
    p_rb.add_argument("--bundle", action="store_true", help="추천 프롬프트 → run/ref_board/prompt.md")
    p_rb.add_argument("--anyway", action="store_true", help="(--bundle과 함께) 웹에서 레퍼런스를 넣기 전이어도 묶는다")
    p_rb.add_argument("--apply", action="store_true", help="ref_board.json 검사 + 06 폴더 레퍼런스_장표.html")
    p_rb.add_argument("--pick", default=None, help="사람 답: rec(추천대로) | 2=b,5=a | all=a")
    p_rb.add_argument("--none", action="store_true", help="안 하기로 기록(다시 묻지 않음)")
    p_wf = sub.add_parser("wireframe", help="[3] 와이어프레임 루프(go 내부 단계): --bundle(결정기 프롬프트) / --apply(wireframe.json 검증·병합·무채 재렌더·재게이트)")
    p_wf.add_argument("--run", "--run-dir", dest="run_dir", required=True)
    p_wf.add_argument("--bundle", action="store_true", help="결정기(LLM) 프롬프트 번들 생성 → run/wireframe_prompt/prompt.md")
    p_wf.add_argument("--apply", dest="wf_apply", action="store_true", help="run/wireframe.json 검증→deck.json 병합→core 무채 재렌더→gating wireframe 블록")
    p_wf.add_argument("--file", help="wireframe.json 경로(기본: <run>/wireframe.json)")
    p_wf.add_argument("--pack", default="core", help="재렌더 팩(기본 core — [3]는 무채)")
    p_wf.add_argument("--skins", help="디자인 스킨 캐스케이드(쉼표구분: 스킨이름/경로). 미지정=design_brief.skin.skins > 마지막 render의 skins 승계")

    p_refine = sub.add_parser(
        "refine",
        help="[4+] 디자인 고도화(17): --bundle(목표 명세 프롬프트) / --collect(명세 검증+형태 레퍼런스 수집+사람 체크포인트) / --handoff(실행자 번들)",
    )
    p_refine.add_argument("--run", "--run-dir", dest="run_dir", required=True)
    p_refine.add_argument("--bundle", action="store_true", help="명세자(LLM) 프롬프트 번들 생성 → run/refine_prompt/prompt.md")
    p_refine.add_argument("--collect", action="store_true", help="design_spec.json 검증 → 형태 레퍼런스 수집(run/design_refs/) → 사람 체크포인트 안내")
    p_refine.add_argument("--handoff", action="store_true", help="실행자(Claude Design 등) 핸드오프 번들 → run/refine_handoff/prompt.md")
    p_refine.add_argument("--file", help="design_spec.json 경로(기본: <run>/design_spec.json)")

    p_edp = sub.add_parser("editable-pptx", help="13에서 「고칠 수 있게」를 고른 장을 PPT 글상자·도형으로 바꿔 본다(확인용 — 보통은 go가 한다)")
    p_edp.add_argument("--run", "--run-dir", dest="run", required=True)
    p_edp.add_argument("--only", default="", help="장 번호 쉼표 목록(예: 4,7)")

    p_imgd = sub.add_parser(
        "imagedeck",
        help="이미지 렌더 트랙: --bundle(장별 프롬프트+manifest·크기 역산) / --collect(PNG px 실측·커버리지) / --compose(「슬라이드 프레임」(HTML) 조합→deck.images.html)",
    )
    p_imgd.add_argument("--run", "--run-dir", dest="run", required=True)
    p_imgd.add_argument("--bundle", action="store_true", help="storyline+wireframe+스킨 → run/imagedeck_prompts/NN.md + manifest (정지=Codex 단발 위임)")
    p_imgd.add_argument("--produce", action="store_true", help="미생산 이미지 장을 Codex에 순차 단발 위임(장별 px 즉시 실측·재실행 안전)")
    p_imgd.add_argument("--by", choices=("codex", "session", "manual"),
                        help="이번 --produce만 이 길로(기본=config image.producer, 없으면 auto)")
    p_imgd.add_argument("--only", default="", help="produce/adopt: 장 번호 쉼표 목록(예: 3,5) - 지정 장만 처리")
    p_imgd.add_argument("--drawn", action="store_true",
                        help="1.21 「맞춤 슬라이드」: 에이전트가 짠 drawn/NN.html을 찍어 imagedeck/slides/에 싣는다(go가 자동으로 부른다)")
    p_imgd.add_argument("--redo", action="store_true",
                        help="produce: --only로 지정한 장을 다시 그린다 - 지금 그림은 imagedeck/slides_prev/에 보관"
                             "(종전엔 있는 그림을 건너뛰어 국소 재생성이 안 됐다)")
    p_imgd.add_argument("--timeout", type=int, default=900, help="produce: Codex 장당 타임아웃 초(기본 900)")
    p_imgd.add_argument("--bind-html", dest="bind_html", action="store_true",
                        help="생산한 본문 그림을 HTML 검토 덱 본문 자리에 얹어 deck.final.html을 만든다")
    p_imgd.add_argument("--slide-model", action="append", default=None,
                        help="장마다 그림 모델 — 11,47=gpt-6.1-sol · simple=gpt-5.6-sol · rich=gpt-6.1-sol · clear "
                             "(run에 저장, --produce가 읽는다. simple/rich는 「슬라이드 배치」 message_type으로 정한 장 성격)")
    p_imgd.add_argument("--model", default=None, help="produce: codex 모델 오버라이드(미지정=app/codex_runner.py IMAGE_MODEL)")
    p_imgd.add_argument("--notes-bullets", dest="notes_bullets", choices=["missing", "all"],
                        help="발표자 노트에 본문 글을 화면에 없는 줄만(missing, 기본) 또는 전부(all) 싣는다")
    p_imgd.add_argument("--jobs", type=int, default=1,
                        help="1.8 produce: 동시에 만드는 장 수(기본 1 = 한 장씩, 최대 4)")
    p_imgd.add_argument("--usage-limit", dest="usage_limit", type=float,
                        help="1.8 produce: 5시간 사용률이 이만큼(%%)이면 풀릴 때까지 기다린다(기본 80)")
    p_imgd.add_argument("--keep", type=float, help="1.85 produce: 5시간 한도를 이만큼(%%) 남긴다(codex만, 기본 20 — --usage-limit 80과 같다)")
    p_imgd.add_argument("--on-limit", dest="on_limit", choices=["wait", "stop"],
                        help="1.85 produce: 한도에 닿으면 풀릴 때까지 기다렸다 이어 가기(wait, 기본) 또는 멈추기(stop)")
    p_imgd.add_argument("--no-usage-check", dest="no_usage_check", action="store_true",
                        help="1.8 produce: codex 사용량을 확인하지 않는다(못 읽어도 만든다)")
    p_imgd.add_argument("--produce-plan", dest="produce_plan", action="store_true",
                        help="생산 전에 남은 장 수·방식별 예상 시간·지금 사용량을 보여 준다")
    p_imgd.add_argument("--trial", action="store_true",
                        help="produce: 모델 시험 - --model과 --only로 몇 장만 imagedeck_trial/<모델>/에 뽑고 지금 그림과 비교 장을 만든다(본 그림 불변)")
    p_imgd.add_argument("--effort", default=None, help="produce: codex reasoning effort 오버라이드(미지정=low)")
    p_imgd.add_argument("--adopt", metavar="DIR",
                        help="수동 루트 수거 헬퍼: DIR의 이미지(파일명=장 번호 시작, png/jpg/webp)를 "
                             "PNG 변환·기대 px 리사이즈(cover-crop)·out_name 개명 후 imagedeck/slides/에 배치(Pillow 필요)")
    p_imgd.add_argument("--manual-guide", dest="manual_guide", action="store_true",
                        help="수동 루트: 복붙 절차·장별 표(파일명·px·상태 실측) 가이드를 여정 09 폴더에 (재)생성")
    p_imgd.add_argument("--collect", action="store_true", help="run/imagedeck/slides/*.png 존재·해상도 px·커버리지·파일명 검증")
    p_imgd.add_argument("--compose", action="store_true", help="승인 이미지 + 「슬라이드 프레임」(HTML)(제목·로고) → run/deck.images.html")
    p_imgd.add_argument("--compose-pptx", dest="compose_pptx", action="store_true",
                        help="하이브리드 pptx → run/deck.images.pptx (「슬라이드 프레임」·표지·목차·간지=네이티브 수정 가능, 본문=이미지)")
    p_imgd.add_argument("--review-scaffold", dest="review_scaffold", action="store_true",
                        help="에이전트 검수표: 장별 정본 대조표 → run/imagedeck_review.md (선택 - 에이전트가 이미지 Read 후 채움)")
    p_imgd.add_argument("--export", metavar="DEST",
                        help="run 산출물(slides/*.png·manifest·deck.images.html/pptx)을 워크스페이스 밖 "
                             "DEST로 신규/갱신분만 복사(단방향, 원본 불변) - 이식용 로컬 사본의 조용한 stale 방지")
    p_imgd.add_argument("--skin", help="run/design_contract.json이 없을 때만 쓰는 폴백: 스킨 이름(skins/<name>.json) 또는 경로. "
                                       "미지정=design_brief.skin.value > _neutral(중립 템플릿)")
    p_imgd.add_argument("--wireframe-mode", dest="wireframe_mode", default="auto",
                        choices=["on", "off", "auto"], help="D13 wireframe 적용(기본 auto: 있으면 적용)")
    p_imgd.add_argument("--ref", action="append", help="레퍼런스 이미지 경로(반복, 전 장 최우선). 2종=디자인언어+승인색. 미지정=장별>전체(run/imagedeck_refs/)>시드 조회")
    p_imgd.add_argument("--ab", action="append", help="A/B 승격할 장 번호(반복): on/off 두 벌 생성")
    p_imgd.add_argument("--master-bundle", dest="master_bundle", action="store_true",
                        help="복합 입력함(발주처·자사·주제·레퍼런스·디자인지식 pull) 브리핑 → "
                             "run/master_design_prompt.md (내용 유무 무관 — 디자인 선행 가능)")
    p_imgd.add_argument("--master-apply", dest="master_apply", action="store_true",
                        help="master_design.json 검증 → design_contract에 art_direction/density 기록"
                             "(재동결 문법 — prev 보존) + 확정 시안을 imagedeck_refs/global/에 시리즈 레퍼런스로 등록")
    p_imgd.add_argument("--file", dest="master_file",
                        help="--master-apply: master_design.json 경로(기본: <run>/master_design.json)")
    p_imgd.add_argument("--frame-refs", dest="frame_refs", action="store_true",
                        help="실제 deck.html의 장마다 본문만 비워 찍어 imagedeck_refs/frames/NN.png로 둔다"
                             "(+제목·배지 글자 실측 NN.json). --only로 장 지정. 이후 bundle이 장별 '완성 틀'로 자동 동봉")
    p_imgd.add_argument("--frame-attach", dest="frame_attach", metavar="all|none|N,..",
                        help="틀 그림(frames/NN.png·deck_preview)을 이미지 생성에 첨부할 장. 기본=none(색 안내·글자 실측 글로만). "
                             "틀 디자인이 본문과 맞물려야 할 때만 켠다. run에 저장(imagedeck_refs/frame_attach.json)")
    p_imgd.add_argument("--ref-pdf", dest="ref_pdf", metavar="PDF",
                        help="PDF 문서의 특정 페이지를 디자인 레퍼런스 PNG로 들인다(--pages 필수, --to 대상, --strict 엄격)")
    p_imgd.add_argument("--pages", default="", help="--ref-pdf: 쪽 번호(1부터, 예: 3,7 또는 3-5). "
                        "--master-bundle과 함께면 쪽 없이 전체를 펼쳐 배경 계획 프롬프트에 싣는다")
    p_imgd.add_argument("--to", dest="ref_to", default="global",
                        help="--ref-pdf: global(전 장 공통, 기본) 또는 장 번호(그 장 전용). "
                             "--body-ref: all 또는 장 번호(예: 3,7-9)")
    p_imgd.add_argument("--body-ref", dest="body_ref", metavar="그림|PDF",
                        help="본문 그림에 참고할 그림을 기록한다(--as 필수, --to, PDF는 --pages, --note)")
    p_imgd.add_argument("--as", dest="body_as",
                        help="--body-ref: 이미지 화풍(그리는 방식) / 배치(장 번호 필수) / 상자 디자인 / 둘다 — 옛 말(「이미지 화풍」·구성·상자)도 받는다")
    p_imgd.add_argument("--note", dest="body_note", help="--body-ref: 사용자가 한 말 한 줄")
    p_imgd.add_argument("--capture-ai", dest="capture_ai", metavar="장|all",
                        help="실제 캡처 장을 AI가 다시 그리게 한다(캡처는 원본 그대로)")
    p_imgd.add_argument("--capture-engine", dest="capture_engine", metavar="장|all",
                        help="실제 캡처 장을 엔진이 조립한 초안 그대로 쓴다(기본)")
    p_imgd.add_argument("--body-ref-none", dest="body_ref_none", action="store_true",
                        help="참고할 본문 그림이 없다는 답을 기록(다시 묻지 않는다)")
    p_imgd.add_argument("--body-ref-drop", dest="body_ref_drop", type=int, metavar="번호", help="기록한 본문 레퍼런스를 뺀다")
    p_imgd.add_argument("--body-ref-list", dest="body_ref_list", action="store_true", help="기록한 본문 레퍼런스를 본다")
    p_imgd.add_argument("--strict", action="store_true",
                        help="--ref-pdf: 엄격 모방 레퍼런스로 표시(기본=룩만 빌린다 - 배치·글자는 베끼지 않음)")
    p_imgd.add_argument("--preview", action="store_true",
                        help="계약 동결 후 틀+배경(본문 비움) 프리뷰 PNG를 "
                             "장 클래스별로 렌더 → imagedeck_refs/deck_preview/<class>.png "
                             "(playwright 필요 — pip install playwright && playwright install chromium). "
                             "이후 --bundle이 4계층 레퍼런스(slide>global>deck_preview>seed)로 자동 동봉")

    p_research = sub.add_parser(
        "research",
        help="[1] 내용 만들기 - 기관 공개 조사(문서 밖 근거·브랜드 토큰): --bundle(조사 프롬프트) / --apply(수거 검증+스킨 등록)",
    )
    p_research.add_argument("--run", "--run-dir", dest="run_dir", required=True)
    p_research.add_argument("--bundle", action="store_true", help="조사자(LLM) 프롬프트 번들 생성 → run/research_prompt/prompt.md")
    p_research.add_argument("--institution", help="기관명(미지정 시 run/analysis/ 분석카드의 발주처 행에서 추정)")
    p_research.add_argument("--apply", action="store_true", help="institution_research.json 검증 → skins/<id>.json 등록 → design_brief 승계")
    p_research.add_argument("--skin-id", dest="skin_id", help="스킨 id(기본: 기관명 슬러그)")

    p_ref = sub.add_parser("ref", help="1.46 레퍼런스 넣기(채팅 길) - 웹 레퍼런스 표와 같은 기록: --add 파일 --use 배치|전체 디자인|상자 디자인|이미지 화풍|맞춤 슬라이드")
    p_ref.add_argument("--run", "--run-dir", dest="run_dir", required=True)
    p_ref.add_argument("--add", help="그림 또는 PDF 경로(웹에 올린 파일은 run/_uploads/ 아래)")
    p_ref.add_argument("--file", help="표에 있는 파일 이름 — --kinds와 함께")
    p_ref.add_argument("--kinds", help="그 파일의 쓰임: 구조용,디자인용")
    p_ref.add_argument("--use", help="배치|전체 디자인|상자 디자인|이미지 화풍|맞춤 슬라이드 (layout|look|box|style|drawn·옛 이름도 된다)")
    p_ref.add_argument("--pages", help="PDF 쪽(예: 4 또는 1,4)")
    p_ref.add_argument("--crop", action="append", help="영역 x,y,w,h(쪽 비율 0~1) — 「이미지 화풍」·상자. 여러 번 줄 수 있다")
    p_ref.add_argument("--to", help="특정 장에만(예: 5 또는 3,7-9) — 모르면 빼라")
    p_ref.add_argument("--note", help="무엇을 빌릴지 한 줄")
    p_company = sub.add_parser(
        "company",
        help="제안사(자사) 프로필 창고: --list(창고 표) / --bundle --id(인테이크 프롬프트) / --apply --id --file(검증·병합)",
    )
    p_company.add_argument("--list", dest="company_list", action="store_true", help="창고 회사 표(id·명칭·fictional·실적 수·최근 갱신)")
    p_company.add_argument("--bundle", action="store_true", help="intake/ 원본 목록+기존 profile 요약 동봉 정형화 프롬프트 생성")
    p_company.add_argument("--id", help="회사 id(proposal_system/companies/<id>)")
    p_company.add_argument("--apply", action="store_true", help="수거 JSON 검증(스키마·출처 누락=오류) 후 profile.json에 병합 + gaps.md 갱신")
    p_company.add_argument("--file", help="--apply: 병합할 JSON 파일 경로")

    p_curate = sub.add_parser(
        "curate",
        help="큐레이션 생애주기(DESIGN_ASSETS_LANE §5-④-③ · 전부 선택): --list(라이브러리 표) / --register <id>(창고에 담기) / --refs --run(참고자료 반입)",
    )
    p_curate.add_argument("--list", dest="curate_list", action="store_true", help="스킨·가이드 라이브러리 표 갱신 → design-assets/curation_manifest.json(+md) (기본 동작)")
    p_curate.add_argument("--register", dest="curate_register", metavar="ID", help="자산을 design-assets/로 복사·등록(싱크백). 원본 없으면 중단")
    p_curate.add_argument("--kind", choices=["skin", "guide"], help="register: id가 스킨·가이드 양쪽에 있을 때 종류 지정")
    p_curate.add_argument("--refs", action="store_true", help="참고자료 반입 통로 열기(design_refs/refs.md) + 현재 넣은 파일·링크 표면화 (--run 필요)")
    p_curate.add_argument("--sync-master", dest="curate_sync_master", action="store_true",
                          help="확정 마스터 배경·장식 자산(design_contract.chrome_contract)을 design-assets/references/로 싱크백 (--run 필요, 선택 사항)")
    p_curate.add_argument("--run", "--run-dir", dest="run_dir", help="refs / sync-master: 대상 run")

    p_appr = sub.add_parser("approve", help="승인 표면(부착형): 정적 프리뷰 승인 또는 --ingest(Claude Design 편집본 회수·가드·freeze)")
    p_appr.add_argument("--run", "--run-dir", dest="run_dir", required=True)
    p_appr.add_argument("--ingest", help="표면②: Claude Design 편집본 HTML 경로 — 텍스트 안전 가드 후 manual_layer.html로 freeze")
    p_appr.add_argument("--source", help="편집본 출처(Artifact URL 등) — provenance 기록")

    p_skin = sub.add_parser("add-skin", help="새 레퍼런스(PPTX/PDF) → 정규형 가이드(스킨) 통합: 포팅→(선택 tokens)→config 자동 등록→검증")
    p_skin.add_argument("--source", required=True, help="레퍼런스 .pptx 또는 .pdf(상대=repo 루트 기준)")
    p_skin.add_argument("--id", required=True, help="가이드 id(영숫자·_.-; --design-guide/--skins에서 사용)")
    p_skin.add_argument("--out", help="포팅 산출 폴더(기본: _source/design_guides/<id>_ported)")
    p_skin.add_argument("--process-md", dest="process_md", help="포터에 넘길 프로세스/판단기준 MD(선택)")
    p_skin.add_argument("--title", help="가이드 제목(선택)")
    p_skin.add_argument("--tokens", action="store_true", help="결정론 tokens 스킨도 생성(pptx만) → skins/<id>.json(render --skins)")
    p_skin.add_argument("--python", help="포터/추출기용 파이썬(기본: 번들 런타임→현재 인터프리터). env PORT_DESIGN_PYTHON도 가능")
    p_skin.add_argument("--no-port", dest="no_port", action="store_true", help="포팅 건너뜀(이미 --out 폴더 있음) — 등록만")
    p_skin.add_argument("--dry-run", dest="dry_run", action="store_true", help="계획만 출력, 쓰기 없음")

    p_archive = sub.add_parser(
        "archive",
        help="run 보관소 왕복: --run(보관 이동) / --restore(복귀) / --list(활성 완료+보관소 표)",
    )
    p_archive.add_argument("--run", "--run-dir", dest="run", help="보관할 활성 run(기계명 그대로 지정)")
    p_archive.add_argument("--name", help="보관 한글명(미지정 시 분석카드/last_search/기관조사/brief 순으로 자동 유도)")
    p_archive.add_argument("--restore", help="복귀시킬 보관 폴더명(`YYYY-MM_한글명`) — 원 기계 id로 runs/에 복귀")
    p_archive.add_argument("--list", dest="archive_list", action="store_true",
                           help="활성 중 완료(승인) run + 보관소 목록 표")

    args = parser.parse_args()

    if args.cmd == "image-setup":
        return image_setup_cmd(args)
    if args.cmd == "review-setup":
        return review_setup_cmd(args)
    if args.cmd == "doctor":
        return doctor_cmd(args)
    if args.cmd == "status":
        if args.run:
            try:
                return status_run_cmd(args)
            except PipelineInputError as exc:
                print(f"[ERROR] {exc}", file=sys.stderr)
                return 2
        result = status(json_mode=args.json)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.cmd in ("start", "go", "ship"):
        handler = {"start": start_cmd, "go": go_cmd, "ship": ship_cmd}[args.cmd]
        try:
            return handler(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "style":
        try:
            return style_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "add-skin":
        return add_skin_cmd(args)
    if args.cmd == "render":
        try:
            return render_run(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "stage9":
        try:
            return stage9_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "deckform":
        try:
            return deckform_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "freeedit":
        try:
            return freeedit_cmd(args)
        except PipelineInputError as exc:
            print(f"[오류] {exc}")
            return 2
    if args.cmd == "refboard":
        try:
            return refboard_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "wireframe":
        try:
            return wireframe_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "imagedeck":
        try:
            return imagedeck_cmd(args)
        except (PipelineInputError, imagedeck.ImagedeckError) as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "refine":
        try:
            return refine_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "ref":
        try:
            return ref_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "research":
        try:
            return research_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "curate":
        try:
            return curate_cmd(args)
        except (PipelineInputError, ValueError) as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "editable-pptx":
        try:
            return editable_pptx_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "company":
        try:
            return company_cmd(args)
        except (PipelineInputError, ValueError) as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "approve":
        try:
            return approve_cmd(args)
        except PipelineInputError as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    if args.cmd == "archive":
        try:
            return archive_cmd(args)
        except (PipelineInputError, archive.ArchiveError) as exc:
            print(f"[ERROR] {exc}", file=sys.stderr)
            return 2
    return 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
