
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path


PS_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PS_ROOT / "config" / "pipeline.config.json"

SKINS_DIR = REPO_ROOT / "skins"
ASSETS_DIR = REPO_ROOT / "design-assets"
ASSET_SKINS = ASSETS_DIR / "skins"
ASSET_GUIDES = ASSETS_DIR / "guides"
ASSET_REFERENCES = ASSETS_DIR / "references"
MANIFEST_JSON = ASSETS_DIR / "curation_manifest.json"
MANIFEST_MD = ASSETS_DIR / "curation_library.md"


REFS_DIRNAME = "design_refs"
REFS_NOTE = "refs.md"
REFS_MANIFEST = "refs_manifest.json"
_URL_RE = re.compile(r"https?://\S+")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)

SCHEMA_VERSION = 1


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _relrepo(p: "str | Path") -> str:
    q = Path(p)
    try:
        return str(q.resolve().relative_to(REPO_ROOT)).replace("\\", "/")
    except ValueError:
        return str(q)


def _abs(relpath: "str | Path") -> Path:
    p = Path(relpath)
    return p if p.is_absolute() else (REPO_ROOT / p)


def _guide_path(path: "str | Path") -> Path:
    q = Path(str(path))
    if q.is_absolute():
        return q
    a = PS_ROOT / q
    if a.exists():
        return a
    b = REPO_ROOT / q
    return b if b.exists() else a


def scan_skins() -> list[dict]:
    out: list[dict] = []
    if not SKINS_DIR.is_dir():
        return out
    for p in sorted(SKINS_DIR.glob("*.json")):
        meta: dict = {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            meta = data.get("_meta") or {}
        except (OSError, json.JSONDecodeError):
            pass
        sid = meta.get("name") or p.stem
        out.append({
            "kind": "skin",
            "id": sid,
            "source_path": _relrepo(p),
            "exists": True,
            "registered": (ASSET_SKINS / f"{sid}.json").is_file(),
            "self_contained": meta.get("self_contained"),
            "provenance": str(meta.get("provenance") or ""),
            "note": str(meta.get("derivation") or ""),
        })
    return out


def scan_guides() -> list[dict]:
    try:
        config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    raw = (config.get("knowledge") or {}).get("design_guides") or []
    out: list[dict] = []
    for item in raw:
        if isinstance(item, str):
            sp = _guide_path(item)
            gid = sp.stem
            prov, note = "", ""
        elif isinstance(item, dict):
            sp = _guide_path(item.get("spec_text") or item.get("spec_md") or "")
            gid = item.get("id") or sp.stem
            prov = _relrepo(_guide_path(item["meta"])) if item.get("meta") else ""
            note = "examples_dir 있음" if item.get("examples_dir") else ""
        else:
            continue
        out.append({
            "kind": "guide",
            "id": gid,
            "source_path": _relrepo(sp),
            "exists": sp.exists(),
            "registered": (ASSET_GUIDES / f"{gid}.md").is_file(),
            "self_contained": None,
            "provenance": prov,
            "note": note,
        })
    return out


def scan_library() -> list[dict]:
    entries = scan_skins() + scan_guides()
    return sorted(entries, key=lambda e: (e["kind"], e["id"]))


def render_library_md(entries: list[dict]) -> str:
    lines = [
        "# 큐레이션 라이브러리 — 디자인 준비 라인",
        "",
        "미리 준비해둔 스타일 자산(스킨=색 토큰 · 가이드=디자인 규칙) 목록. **전부 선택 사항** — "
        "아무것도 안 골라도 덱은 무채(core)로 나온다. `curate --list`가 이 표를 갱신한다.",
        "",
        "- **창고보관** = design-assets/ 아래에 보관됨(체크아웃/싱크백 대상). `curate --register <id>`로 담는다.",
        "- 원본이 사라진 자산은 ⚠️로 표면화(지어내지 않는다).",
        "",
        "| 종류 | id | 원본 위치 | 창고보관 | 자기완결 | 출처/메모 |",
        "|---|---|---|---|---|---|",
    ]
    sc_label = {True: "예", False: "아니오", None: "-"}
    for e in entries:
        reg = "✅" if e.get("registered") else "—"
        sc = sc_label.get(e.get("self_contained"), "-")
        prov = (e.get("provenance") or e.get("note") or "").replace("|", "\\|").replace("\n", " ").strip()
        exists = "" if e.get("exists", True) else " ⚠️(원본없음)"
        lines.append(
            f"| {e['kind']} | {e['id']} | {e['source_path']}{exists} | {reg} | {sc} | {prov} |"
        )
    return "\n".join(lines) + "\n"


def write_manifest(entries: "list[dict] | None" = None) -> dict:
    entries = scan_library() if entries is None else entries
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    counts = {
        "skins": sum(1 for e in entries if e["kind"] == "skin"),
        "guides": sum(1 for e in entries if e["kind"] == "guide"),
        "registered": sum(1 for e in entries if e.get("registered")),
    }
    payload = {
        "schema_version": SCHEMA_VERSION,
        "updated_at": _now(),
        "counts": counts,
        "entries": entries,
    }
    MANIFEST_JSON.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    MANIFEST_MD.write_text(render_library_md(entries), encoding="utf-8")
    return {"counts": counts, "entries": entries, "md": _relrepo(MANIFEST_MD)}


def register(asset_id: str, kind: "str | None" = None) -> dict:
    entries = scan_library()
    matches = [
        e for e in entries
        if e["id"] == asset_id and (kind is None or e["kind"] == kind)
    ]
    if not matches:
        known = sorted({e["id"] for e in entries})
        raise ValueError(
            f"큐레이션 자산 '{asset_id}' 없음 — `curate --list`로 확인(등록 후보: {known})"
        )
    if len(matches) > 1:
        kinds = sorted({e["kind"] for e in matches})
        raise ValueError(f"id '{asset_id}'가 여러 종류에 있음({kinds}) — --kind로 지정하라")
    e = matches[0]
    src = _abs(e["source_path"])
    if not src.is_file():
        raise ValueError(f"원본 파일 없음: {src} (지어내지 않는다 — 창고에 담을 수 없음)")
    if e["kind"] == "skin":
        ASSET_SKINS.mkdir(parents=True, exist_ok=True)
        dest = ASSET_SKINS / f"{e['id']}.json"
    else:
        ASSET_GUIDES.mkdir(parents=True, exist_ok=True)
        dest = ASSET_GUIDES / f"{e['id']}.md"
    shutil.copyfile(src, dest)
    write_manifest()
    return {"kind": e["kind"], "id": e["id"], "dest": _relrepo(dest)}


def sync_master_assets(run: "str | Path", *, subdir: "str | None" = None) -> dict:
    run = Path(run)
    contract_path = run / "design_contract.json"
    if not contract_path.is_file():
        raise ValueError(f"design_contract.json 없음: {contract_path} (먼저 imagedeck --master-apply)")
    try:
        contract = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"design_contract.json 파싱 실패: {exc}") from exc
    chrome = contract.get("chrome_contract") or {}
    frame = (chrome.get("chrome") or {}).get("frame") or {}
    dest_dir = ASSET_REFERENCES / (subdir or run.name)

    copied: list[str] = []
    missing: list[str] = []

    def _copy(rel: "str | None") -> None:
        if not rel:
            return
        src = Path(str(rel))
        if not src.is_absolute():
            src = run / rel
        if not src.is_file():
            missing.append(str(rel))
            return
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / src.name
        if dest.exists() and dest.resolve() != src.resolve():
            stem, suf = src.stem, src.suffix
            i = 1
            while (dest_dir / f"{stem}_{i}{suf}").exists():
                i += 1
            dest = dest_dir / f"{stem}_{i}{suf}"
        if dest.resolve() != src.resolve():
            shutil.copyfile(src, dest)
        copied.append(_relrepo(dest))

    _copy(frame.get("image"))
    for slot in chrome.get("decor_slots") or []:
        _copy(slot.get("image"))
    if not copied and not missing:
        raise ValueError(
            f"{contract_path}에 background/decor_slots가 없다 — 싱크백할 자산이 없다"
            "(마스터 시안에 background/decor_slots를 지정해 --master-apply로 먼저 동결하라)"
        )
    return {"dest": _relrepo(dest_dir), "copied": copied, "missing": missing}


_REFS_TEMPLATE = """# 참고자료 — {run_id}

이 폴더(`{refs}/`)는 **이 덱의 디자인에 참고할 자료**를 담는 곳입니다. **선택 사항**입니다 —
아무것도 안 넣어도 디자인은 진행됩니다.

## 파일로 주기
참고 이미지·PDF·덱을 이 폴더에 그냥 넣으세요. 디자인 고도화 핸드오프(`refine --handoff`)가
자동으로 목록에 넣어 실행자에게 함께 전달합니다.
(시스템이 만든 조각 프리뷰 png·{manifest}·이 파일은 자동 제외됩니다.)

## 링크로 주기
아래에 URL을 붙여넣으세요 — 한 줄에 하나, 뒤에 메모를 달아도 됩니다:

<!-- 링크를 이 줄 아래에 추가 (예: https://example.com/moodboard  발주처가 좋아한 톤) -->
"""


def open_intake(run: "str | Path") -> Path:
    run = Path(run)
    refs = run / REFS_DIRNAME
    refs.mkdir(parents=True, exist_ok=True)
    note = refs / REFS_NOTE
    if not note.exists():
        note.write_text(
            _REFS_TEMPLATE.format(run_id=run.name, refs=REFS_DIRNAME, manifest=REFS_MANIFEST),
            encoding="utf-8",
        )
    return note


def _system_ref_names(run: Path) -> set[str]:
    mani = run / REFS_DIRNAME / REFS_MANIFEST
    names: set[str] = set()
    if not mani.is_file():
        return names
    try:
        data = json.loads(mani.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return names
    for items in (data.get("per_slide") or {}).values():
        for it in items or []:
            f = it.get("file")
            if f:
                names.add(Path(f).name)
    return names


def scan_intake(run: "str | Path") -> dict:
    run = Path(run)
    refs = run / REFS_DIRNAME
    if not refs.is_dir():
        return {"files": [], "links": []}
    reserved = {REFS_NOTE, REFS_MANIFEST}
    system = _system_ref_names(run)
    files: list[str] = []
    for p in sorted(refs.iterdir()):
        if not p.is_file() or p.name in reserved or p.name in system:
            continue
        files.append(p.name)
    links: list[str] = []
    note = refs / REFS_NOTE
    if note.is_file():
        text = _COMMENT_RE.sub("", note.read_text(encoding="utf-8"))
        seen: set[str] = set()
        for url in _URL_RE.findall(text):
            url = url.rstrip(").,>")
            if url not in seen:
                seen.add(url)
                links.append(url)
    return {"files": files, "links": links}
