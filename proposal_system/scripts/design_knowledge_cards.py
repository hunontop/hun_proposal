# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
PIPELINE_CONFIG_PATH = ROOT / "proposal_system" / "config" / "pipeline.config.json"


_CARD_LAYER_DIRS = {"wireframe": "와이어프레임", "theme": "테마"}


_LEGACY_KNOWHOW_FALLBACK = Path("<개발 원본 전용 경로>")

_DESIGN_URI_PREFIX = "design://"
_LIST_ITEM_COMMENT_RE = re.compile(r"\s+#")

_EXCERPT_MARKERS = ("**조작적 정의**", "**교정 규칙**")
CARD_EXCERPT_LIMIT = 600
IMAGE_LIMIT_PER_SLIDE = 4

CARRY_HEADER = "## 장 구조 지식(뼈대 결정기 선택 - 운반)"


def _load_pipeline_config() -> dict:
    try:
        return json.loads(PIPELINE_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _vault_dir() -> "Path | None":
    raw = (_load_pipeline_config().get("design_knowledge") or {}).get("vault_dir")
    if not raw:
        return None
    p = Path(raw)
    if not p.is_absolute():
        p = ROOT / p
    return p if p.is_dir() else None


def _knowhow_root() -> "Path | None":
    cfg = _load_pipeline_config().get("design_knowledge") or {}
    raw = cfg.get("knowhow_root_file")
    if raw is None:
        return None
    root_file = Path(os.path.expanduser(os.path.expandvars(raw)))
    if root_file.is_file():
        try:
            lines = root_file.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        content = lines[0].strip() if lines else ""
        if content:
            p = Path(content)
            return p if p.is_dir() else None
    return _LEGACY_KNOWHOW_FALLBACK if _LEGACY_KNOWHOW_FALLBACK.is_dir() else None


def resolve_design_uri(uri: str, knowhow_root: "Path | None") -> "Path | None":
    if not isinstance(uri, str) or not uri.startswith(_DESIGN_URI_PREFIX):
        return None
    if knowhow_root is None:
        return None
    rel = uri[len(_DESIGN_URI_PREFIX):].strip()
    if not rel:
        return None
    return knowhow_root / "design" / Path(rel)


def _maybe_list(raw: str) -> Any:
    s = (raw or "").strip()
    if s.startswith("[") and s.endswith("]"):
        return [x.strip() for x in s[1:-1].split(",") if x.strip()]
    return raw


def _parse_card(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    meta: dict[str, Any] = {}
    body_lines: list[str] = []
    in_fm = False
    fm_done = False
    list_key: "str | None" = None
    for line in lines:
        if not fm_done and line.strip() == "---":
            if not in_fm:
                in_fm = True
            else:
                in_fm = False
                fm_done = True
            continue
        if in_fm:
            stripped = line.strip()
            if list_key is not None and stripped.startswith("- "):
                item = stripped[2:].strip()
                item = _LIST_ITEM_COMMENT_RE.split(item, 1)[0].strip()
                if item:
                    meta.setdefault(list_key, []).append(item)
                continue
            list_key = None
            if ":" not in line:
                continue
            key, _, val = line.partition(":")
            key = key.strip()
            val = val.strip()
            if not val:
                list_key = key
                meta.setdefault(key, [])
                continue
            meta[key] = _maybe_list(val)
        elif fm_done:
            body_lines.append(line)
    meta["_body"] = "\n".join(body_lines)
    return meta


def _truncate(text: str, limit: int = CARD_EXCERPT_LIMIT) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + " ...(절단)"


def _extract_excerpt(body: str, fallback_claim: str) -> str:
    lines = (body or "").splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        for marker in _EXCERPT_MARKERS:
            if not stripped.startswith(marker):
                continue
            collected: list[str] = []
            rest = stripped[len(marker):].lstrip(": ").strip()
            if rest:
                collected.append(rest)
            for nxt in lines[i + 1:]:
                nxt_s = nxt.strip()
                if not nxt_s:
                    if collected:
                        break
                    continue
                if nxt_s.startswith("[["):
                    break
                collected.append(nxt_s)
            if collected:
                return _truncate("\n".join(collected))
    paragraph: list[str] = []
    for line in lines:
        s = line.strip()
        if not s:
            if paragraph:
                break
            continue
        if s.startswith("[["):
            break
        paragraph.append(s)
    if paragraph:
        return _truncate("\n".join(paragraph))
    return _truncate(fallback_claim or "")


def _find_card_file(vault: Path, name: str) -> "tuple[Path, str] | None":
    for layer, dirname in _CARD_LAYER_DIRS.items():
        p = vault / dirname / f"{name}.md"
        if p.is_file():
            return p, layer
    p = vault / "examples" / f"{name}.md"
    if p.is_file():
        return p, "example"
    return None


def load_card(name: str, *, vault: "Path | None" = None) -> dict:
    if vault is None:
        vault = _vault_dir()
    if vault is None:
        return {
            "name": name, "found": False, "layer": None, "claim": "", "excerpt": "",
            "images": [], "gap": "vault 미설정/부재 - 카드 운반 생략(config: design_knowledge.vault_dir)",
        }
    found = _find_card_file(vault, name)
    if not found:
        return {
            "name": name, "found": False, "layer": None, "claim": "", "excerpt": "",
            "images": [], "gap": f"카드 파일 없음: {name}",
        }
    path, dir_layer = found
    meta = _parse_card(path)
    layer = meta.get("layer") or dir_layer
    claim = meta.get("claim") or meta.get("proves") or ""
    excerpt = _extract_excerpt(meta.get("_body", ""), claim)

    images: list[dict] = []
    for uri in meta.get("ref_images") or []:
        if isinstance(uri, str) and uri.strip():
            images.append({"uri": uri.strip(), "via": name})
    for ex_name in meta.get("examples") or []:
        if not isinstance(ex_name, str) or not ex_name.strip():
            continue
        ex_path = vault / "examples" / f"{ex_name.strip()}.md"
        if not ex_path.is_file():
            continue
        ex_meta = _parse_card(ex_path)
        for uri in ex_meta.get("ref_images") or []:
            if isinstance(uri, str) and uri.strip():
                images.append({"uri": uri.strip(), "via": ex_name.strip()})

    return {
        "name": name, "found": True, "layer": layer, "claim": claim, "excerpt": excerpt,
        "images": images, "gap": None,
    }


def carry_knowledge(names: "list[str] | None") -> dict:
    clean_names = [n.strip() for n in (names or []) if isinstance(n, str) and n.strip()]
    result: dict = {"requested": clean_names, "cards": [], "missing": [], "images": [], "images_gap": []}
    if not clean_names:
        return result

    vault = _vault_dir()
    knowhow = _knowhow_root()
    if vault is None:
        print(
            "[design_knowledge_cards] vault 미설정/부재 - 카드 운반 생략"
            "(config: design_knowledge.vault_dir)"
        )

    budget_exhausted = False
    for name in clean_names:
        card = load_card(name, vault=vault)
        result["cards"].append(card)
        if not card["found"]:
            result["missing"].append(name)
            continue
        if budget_exhausted:
            continue
        for img in card.get("images", []):
            if len(result["images"]) >= IMAGE_LIMIT_PER_SLIDE:
                budget_exhausted = True
                break
            resolved = resolve_design_uri(img["uri"], knowhow)
            if resolved is None or not resolved.is_file():
                print(
                    f"[design_knowledge_cards] 이미지 실재 확인 실패 - 생략: "
                    f"card={name} uri={img['uri']}"
                )
                result["images_gap"].append({"card": name, "uri": img["uri"], "via": img["via"]})
                continue
            result["images"].append({
                "card": name, "layer": card.get("layer"), "uri": img["uri"],
                "via": img["via"], "path": str(resolved),
            })
    return result


def structure_reference_role(img: dict) -> str:
    return f"구조 레퍼런스 - 디자인지식 카드 '{img.get('card')}'(layer={img.get('layer')})"


def render_prompt_block(carry: dict) -> "str | None":
    if not carry.get("requested"):
        return None
    lines = [
        CARRY_HEADER,
        "",
        "와이어프레임 결정기(A6)가 이 장에 적용을 선택한 디자인지식 카드다 - 기계가 무차별로",
        "주입한 것이 아니라 LLM이 pull로 고른 카드를 결정론으로 운반(본문+실물 이미지 동봉)할",
        "뿐이다. 아래 조작적 정의를 실제로 적용하라.",
        "",
    ]
    for card in carry.get("cards", []):
        if not card.get("found"):
            lines.append(f"- **{card['name']}** [카드 미발견]")
            continue
        claim = card.get("claim") or "(claim 없음)"
        lines.append(f"- **{card['name']}** (layer={card.get('layer')}): {claim}")
        excerpt = card.get("excerpt")
        if excerpt:
            for exline in excerpt.splitlines():
                lines.append(f"    {exline}")
    return "\n".join(lines)
