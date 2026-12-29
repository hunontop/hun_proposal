
from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
CONTRACT_NAME = "design_contract.json"
NEUTRAL_SKIN_NAME = "_neutral"


CHROME_KEYS = ("canvas", "export", "chrome", "slide_classes", "variants", "colors", "typography",
               "decor_slots")


IMAGE_KEYS = ("colors", "color_roles", "typography", "layout", "components",
              "content_limits", "overflow_policy", "generation_rules", "contract")


RUN_OVERRIDES_NAME = "design_contract_overrides.json"


ENGINE_CHROME_READS: dict[str, tuple[str, ...] | None] = {
    "canvas": None,
    "export": ("width", "height", "w", "h"),
    "chrome": ("header_h", "footer_h", "frame", "body_margin"),

    "slide_classes": None,
    "variants": None,
    "decor_slots": None,
    "colors": ("ink", "ink_deep", "accent", "bg", "gray_text", "line", "line_strong"),
    "typography": ("family", "minimum_body_size"),
}


ENGINE_IMAGE_READS: dict[str, tuple[str, ...] | None] = {
    "content_limits": None,
    "overflow_policy": None,
}

RECORD_ONLY_KEYS = ("_meta", "contract", "note", "notes")


def unconsumed_keys(skin: dict[str, Any]) -> list[str]:
    if not isinstance(skin, dict):
        return []
    reads: dict[str, tuple[str, ...] | None] = {**ENGINE_CHROME_READS, **ENGINE_IMAGE_READS}
    frame_color = ((skin.get("chrome") or {}).get("frame") or {}).get("color")
    out: list[str] = []
    for key, value in skin.items():
        if key in RECORD_ONLY_KEYS:
            continue
        if key not in reads:
            out.append(key)
            continue
        allowed = reads[key]
        if allowed is None or not isinstance(value, dict):
            continue
        for sub in value:
            if sub in allowed:
                continue
            if str(sub).startswith("_") or sub in ("note", "notes"):
                continue
            if key == "colors" and sub == frame_color:
                continue
            out.append(f"{key}.{sub}")
    return out


def surface_lines(contract: dict[str, Any]) -> list[str]:
    meta = contract.get("meta") or {}
    keys = meta.get("unconsumed_keys") or []
    if not keys:
        return []
    shown = ", ".join(keys[:12]) + (f" 외 {len(keys) - 12}개" if len(keys) > 12 else "")
    lines = [f"[SURFACE] 차용 스킨·run 조정의 다음 선언은 엔진이 읽지 않는다"
             f"(조판·이미지 프롬프트 어디에도 안 실림): {shown}"]
    if meta.get("full_skin"):
        lines.append("[SURFACE] full_skin=True는 '스키마가 완전하다'는 뜻이지 "
                     "'엔진이 다 그린다'는 뜻이 아니다 - 위 키는 로컬 조판 빌더 어휘이거나 기록용이다.")
    return lines


REQUIRED_STRUCTURE_KEYS = ("canvas", "export")


class DesignContractError(Exception):
    pass


def path(run: Path) -> Path:
    return Path(run) / CONTRACT_NAME


def exists(run: Path) -> bool:
    return path(run).is_file()


def load(run: Path) -> dict[str, Any] | None:
    p = path(Path(run))
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return _run_overlay(Path(run), data) if isinstance(data, dict) else None


def _run_overlay(run: Path, data: dict) -> dict:
    try:
        import page_structure
        import typo
    except Exception:
        return data
    ch = data.get("chrome_contract")
    if not isinstance(ch, dict):
        return data
    exp = ch.get("export") or ch.get("canvas") or {}
    canvas_h = int((exp.get("height") or exp.get("h") or 1080) if isinstance(exp, dict) else 1080)
    default_h = int((ch.get("chrome") or {}).get("header_h") or 184)
    plan = page_structure.header_plan(run, canvas_h, default_h)
    fam = typo.effective_family(run)
    try:
        import look
        key = look.key_color(run)
    except Exception:
        key = None
    try:
        import recolor
        bg = ch.get("background_plan")
        c = recolor.choice(run) if isinstance(bg, dict) else {}
        moved = recolor.apply_plan(bg, c["key"], c["scope"], c["point"]) if c else bg
    except Exception:
        moved = bg = None
    if not plan and not fam and not key and moved is bg:
        return data
    ch = dict(ch)
    if moved is not bg:
        ch["background_plan"] = moved
    if key:
        ch["_key_accent"] = key
    if plan:
        ch["chrome"] = {**(ch.get("chrome") or {}), "header_h": plan["header_h"]}
        ch["_structure_header_h"] = plan["header_h"]
        ch["_structure_title_px"] = plan["title_px"]
    if fam:
        ch["typography"] = {**(ch.get("typography") or {}), "family": fam}
    return {**data, "chrome_contract": ch}


def save(run: Path, contract: dict[str, Any]) -> Path:
    p = path(Path(run))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(contract, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _load_json(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def _split(skin: dict[str, Any]) -> tuple[dict, dict]:
    chrome = {k: skin[k] for k in CHROME_KEYS if k in skin}
    image = {k: skin[k] for k in IMAGE_KEYS if k in skin}
    return chrome, image


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def validate_structure(contract: dict[str, Any]) -> None:
    chrome = contract.get("chrome_contract") or {}
    missing = [k for k in REQUIRED_STRUCTURE_KEYS if not chrome.get(k)]
    if missing:
        raise DesignContractError(
            f"계약(design_contract.json)에 {'/'.join(missing)}가 없다 — 중립 병합이 누락된 "
            "구 계약인지 확인하라. 조치: design_contract.json을 지우고 `go`로 재생성하거나, "
            "`go --refreeze-contract`로 재동결하라."
        )


def resolve_source(brief: dict[str, Any] | None) -> str:
    value = ((brief or {}).get("skin") or {}).get("value")
    return str(value).strip() if value else "neutral"


def _run_overrides(run: Path) -> dict[str, Any]:
    p = Path(run) / RUN_OVERRIDES_NAME
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def build(run: Path, *, brief: dict[str, Any] | None, skins_dir: Path) -> dict[str, Any]:
    run = Path(run)
    brief = brief or {}
    source = resolve_source(brief)

    neutral_path = Path(skins_dir) / f"{NEUTRAL_SKIN_NAME}.json"
    neutral = _load_json(neutral_path)

    merged: dict[str, Any] = json.loads(json.dumps(neutral, ensure_ascii=False))

    borrowed_path: Path | None = None
    borrowed: dict[str, Any] = {}
    if source != "neutral":
        cand = Path(skins_dir) / f"{source}.json"
        if cand.is_file():
            borrowed_path = cand
    if borrowed_path is not None:
        borrowed = _load_json(borrowed_path)
        merged = _deep_merge(merged, borrowed)
    else:
        source = "neutral"
    draft_path = borrowed_path or neutral_path


    full_skin = bool(borrowed_path is not None and (borrowed.get("_meta") or {}).get("self_contained"))


    overrides = _run_overrides(run)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value


    accent_rec = None

    auto_skin = not full_skin and "institution_research" in str((brief.get("skin") or {}).get("source") or "")
    if (borrowed_path is None or auto_skin) and not (isinstance(overrides.get("colors"), dict) and overrides["colors"].get("accent")):
        try:
            import look
            accent_rec = look.recommended(run)
        except Exception:
            accent_rec = None
        if accent_rec:
            merged["colors"] = {**(merged.get("colors") or {}), "accent": accent_rec["hex"].lstrip("#")}

    chrome_contract, image_contract = _split(merged)

    digest = hashlib.sha256(
        json.dumps(brief, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]

    contract = {
        "schema_version": SCHEMA_VERSION,
        "meta": {
            "source": source,
            "frozen_at": _now(),
            "brief_digest": digest,
            "draft_path": str(draft_path),
            "neutral_path": str(neutral_path),
            "merged_with_neutral": borrowed_path is not None,
            "run_overrides_applied": bool(overrides),
            **({"accent_recommended": accent_rec} if accent_rec else {}),
            "full_skin": full_skin,


            "run_generation_rules": overrides.get("generation_rules") or None,
            "unconsumed_keys": (
                (unconsumed_keys(borrowed) if borrowed_path is not None else [])
                + [f"{u} (run 조정)" for u in unconsumed_keys(overrides)
                   if u != "generation_rules" and not u.startswith("generation_rules.")]
            ),
        },
        "chrome_contract": chrome_contract,
        "image_contract": image_contract,
    }
    validate_structure(contract)
    return contract


def is_full_skin(contract: dict[str, Any] | None) -> bool:
    if not contract:
        return False
    return bool((contract.get("meta") or {}).get("full_skin"))


def summary(contract: dict[str, Any]) -> str:
    meta = contract.get("meta") or {}
    chrome = contract.get("chrome_contract") or {}
    image = contract.get("image_contract") or {}
    colors = chrome.get("colors") or {}
    typo = (chrome.get("typography") or {}).get("family")

    spec_mode = ("완전 스킨(스키마 자기완결)" if meta.get("full_skin")
                 else "중립/부분(프롬프트 축소판)")
    unconsumed = meta.get("unconsumed_keys") or []
    if unconsumed:
        spec_mode += f" 미소비 선언 {len(unconsumed)}개"
    line = (f"출처={meta.get('source')} 폰트={typo or '(없음)'} "
            f"accent={colors.get('accent') or '(없음)'} "
            f"chrome_contract 키={list(chrome.keys())} image_contract 키={list(image.keys())} "
            f"프롬프트={spec_mode}")

    art = contract.get("art_direction") or {}
    if art.get("look") or contract.get("density"):
        line += f" | art_direction={'있음' if art.get('look') else '(없음)'} density={contract.get('density') or '(없음)'}"
    return line


def describe_for_view(contract: dict[str, Any]) -> dict[str, Any]:
    meta = contract.get("meta") or {}
    chrome = contract.get("chrome_contract") or {}
    image = contract.get("image_contract") or {}
    colors = chrome.get("colors") or {}
    ch = chrome.get("chrome") or {}
    art = contract.get("art_direction") or {}
    return {
        "source": meta.get("source"),
        "frozen_at": meta.get("frozen_at"),
        "font_family": (chrome.get("typography") or {}).get("family"),
        "primary_color": colors.get("ink") or colors.get("primary"),
        "accent_color": colors.get("accent"),
        "header_h": ch.get("header_h"),
        "footer_h": ch.get("footer_h"),
        "chrome_contract_keys": list(chrome.keys()),
        "image_contract_keys": list(image.keys()),
        "full_skin": bool(meta.get("full_skin")),

        "unconsumed_keys": list(meta.get("unconsumed_keys") or []),

        "art_direction_look": art.get("look"),
        "density": contract.get("density"),
    }
