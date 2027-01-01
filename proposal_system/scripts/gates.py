# -*- coding: utf-8 -*-

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
GATES_NAME = "gates.json"

PROFILES = ("full", "standard", "express")
DEFAULT_PROFILE = "full"


SKIPPABLE_GATE_IDS = ("design_refs", "skeleton_review", "wireframe_review", "theme_confirm")
NON_SKIPPABLE_GATE_IDS = ("imagedeck_prompt_ack", "imagedeck_ack")
GATE_IDS = SKIPPABLE_GATE_IDS + NON_SKIPPABLE_GATE_IDS


PROFILE_DEFAULTS: dict[str, dict[str, str]] = {
    "full": {g: "stop" for g in GATE_IDS},
    "standard": {
        "design_refs": "auto",
        "skeleton_review": "auto",
        "wireframe_review": "auto",
        "theme_confirm": "stop",
        "imagedeck_prompt_ack": "stop",
        "imagedeck_ack": "stop",
    },
    "express": {
        "design_refs": "auto",
        "skeleton_review": "auto",
        "wireframe_review": "auto",
        "theme_confirm": "auto",
        "imagedeck_prompt_ack": "auto",
        "imagedeck_ack": "auto",
    },
}


REVIEW_NEEDED_BAD = 3
LOW_SCORE_RATIO_BAD = 0.5
BROWSER_WARN_BAD = 5
IMAGEDECK_PROMPT_FLAG_BAD = 1
IMAGEDECK_COLLECT_FAIL_BAD = 1


BAND_VIOLATION_BAD = 3


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _load_json(p: Path) -> Any | None:
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def config_path(run: Path) -> Path:
    return Path(run) / GATES_NAME


def load_config(run: Path) -> dict[str, Any]:
    run = Path(run)
    data = _load_json(config_path(run))
    has_file = isinstance(data, dict)
    profile = (data or {}).get("profile") if has_file else None
    if profile not in PROFILES:
        profile = DEFAULT_PROFILE
    overrides = (data or {}).get("overrides") if has_file else None
    if not isinstance(overrides, dict):
        overrides = {}
    overrides = {k: v for k, v in overrides.items() if k in GATE_IDS and v in ("stop", "auto")}
    return {
        "profile": profile,
        "overrides": overrides,
        "source": "recorded" if config_path(run).is_file() else "default",
    }


def save_config(run: Path, *, profile: str | None = None,
                 overrides: dict[str, str] | None = None) -> Path:
    run = Path(run)
    if profile is not None and profile not in PROFILES:
        raise ValueError(f"profile must be one of {PROFILES}: {profile!r}")
    current = load_config(run)
    new_profile = profile or current["profile"]
    new_overrides = dict(current["overrides"])
    if overrides:
        for gate_id, mode in overrides.items():
            if gate_id not in GATE_IDS:
                raise ValueError(f"unknown gate id: {gate_id!r}")
            if mode not in ("stop", "auto"):
                raise ValueError(f"override must be stop/auto: {mode!r}")
            new_overrides[gate_id] = mode
    payload = {
        "schema_version": SCHEMA_VERSION,
        "profile": new_profile,
        "overrides": new_overrides,
        "updated_at": _now(),
    }
    p = config_path(run)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def effective_mode(run: Path, gate_id: str, config: dict[str, Any] | None = None) -> str:
    if gate_id not in GATE_IDS:
        return "stop"
    cfg = config or load_config(run)
    override = cfg["overrides"].get(gate_id)
    if override in ("stop", "auto"):
        return override
    return PROFILE_DEFAULTS[cfg["profile"]].get(gate_id, "stop")


def _repair_target_count(gating: dict[str, Any], run: "Path | None" = None, skip_void: bool = False) -> int:
    browser = ((gating or {}).get("design_checks") or {}).get("browser")
    if not browser:
        return 0
    render_dir = Path(__file__).resolve().parents[2] / "app" / "render"
    if str(render_dir) not in sys.path:
        sys.path.insert(0, str(render_dir))
    try:
        import layout_probe
    except Exception:
        return 0
    try:
        targets = layout_probe.repair_targets(browser)
    except Exception:
        return 0
    if run is not None:
        try:
            import slide_form
            skip = {n for n, v in slide_form.effective_map(run).items() if v.get("draw") in ("image", "drawn")}
            targets = [t for t in targets if str(t.get("slide_id")) not in skip]
        except Exception:
            pass
    if skip_void:
        targets = [t for t in targets if set(t.get("flags") or []) - {"void_measured"}]
    return len(targets)


def _skeleton_signal(run: Path) -> dict[str, Any]:
    sig = _generic_signal(run, skip_void=True)
    if (Path(run) / "storyline.json").is_file():
        return sig
    reasons = [r for r in sig["reasons"] if not (r.startswith("검토요망") or r.startswith("저점수"))]
    return {**sig, "bad": bool(reasons), "reasons": reasons}


def _generic_signal(run: Path, skip_void: bool = False) -> dict[str, Any]:
    gating = _load_json(Path(run) / "gating_report.json")
    if gating is None:
        return {"available": False, "bad": False, "reasons": [], "detail": {}}
    reasons: list[str] = []
    detail: dict[str, Any] = {}

    review_needed = gating.get("review_needed_total")
    if isinstance(review_needed, int):
        detail["review_needed_total"] = review_needed
        if review_needed >= REVIEW_NEEDED_BAD:
            reasons.append(f"검토요망 {review_needed}장(임계 {REVIEW_NEEDED_BAD}+)")

    counts = ((gating.get("review_badges") or {}).get("counts")) or {}
    total_badges = sum(v for v in counts.values() if isinstance(v, int))
    if total_badges:
        low = counts.get("발산추천", 0) + counts.get("밋밋", 0)
        ratio = low / total_badges
        detail["low_score_ratio"] = round(ratio, 2)
        detail["low_score_slides"] = low
        if ratio >= LOW_SCORE_RATIO_BAD:
            reasons.append(
                f"저점수(밋밋+발산추천) {low}/{total_badges}장"
                f"({ratio:.0%}, 임계 {LOW_SCORE_RATIO_BAD:.0%}+)"
            )

    warn_n = _repair_target_count(gating, run, skip_void=skip_void)
    if warn_n:
        detail["browser_warn"] = warn_n
        if warn_n >= BROWSER_WARN_BAD:
            reasons.append(f"디자인 실측 결함(browser) {warn_n}건(임계 {BROWSER_WARN_BAD}+)")

    return {"available": bool(detail), "bad": bool(reasons), "reasons": reasons, "detail": detail}


def split_band(run: Path, viol: "list[dict] | None") -> "tuple[list[dict], list[dict]]":
    viol = [v for v in viol or [] if isinstance(v, dict)]
    under = [v for v in viol if v.get("kind") == "under"]
    try:
        import volume
        if (volume.load_mode(run) or volume.recommend_mode(run)[0]) != "handout":
            under = []
    except Exception:
        under = []
    return [v for v in viol if v.get("kind") != "under"], under


def _band_violation_signal(run: Path) -> dict[str, Any]:
    gating = _load_json(Path(run) / "gating_report.json")
    lr = (gating or {}).get("length_rhythm") if isinstance(gating, dict) else None
    if not isinstance(lr, dict):
        return {"available": False, "bad": False, "reasons": [], "detail": {}}
    viol, _under = split_band(run, lr.get("band_violations"))
    detail = {"band_violations": len(viol)}
    reasons: list[str] = []
    if len(viol) >= BAND_VIOLATION_BAD:
        ids = ", ".join(str(v.get("slide_id")) for v in viol[:6])
        more = " 등" if len(viol) > 6 else ""
        reasons.append(
            f"글이 많은 슬라이드 {len(viol)}장({ids}{more}) — 이미지에서 글이 칸 밖으로 넘칠 수 있다(임계 {BAND_VIOLATION_BAD}장)."
        )
    return {"available": True, "bad": bool(reasons), "reasons": reasons, "detail": detail}


def _imagedeck_prompt_signal(run: Path) -> dict[str, Any]:
    band = _band_violation_signal(run)
    manifest = _load_json(Path(run) / "imagedeck_manifest.json")
    if manifest is None:

        if band["available"]:
            return band
        return {"available": False, "bad": False, "reasons": [], "detail": {}}
    slides = manifest.get("slides") or []
    flagged = [
        s for s in slides
        if isinstance(s, dict) and s.get("render") != "html" and (s.get("flags") or s.get("missing_binds"))
    ]
    detail = {"flagged_slides": len(flagged), **band["detail"]}
    reasons: list[str] = []
    if len(flagged) >= IMAGEDECK_PROMPT_FLAG_BAD:
        ids = ", ".join(str(s.get("n")) for s in flagged[:6])
        more = " 등" if len(flagged) > 6 else ""
        reasons.append(f"프롬프트 단계 flag/누락바인드 보유 장 {len(flagged)}건(n={ids}{more})")
    reasons.extend(band["reasons"])
    return {"available": True, "bad": bool(reasons), "reasons": reasons, "detail": detail}


def _imagedeck_collect_signal(run: Path) -> dict[str, Any]:
    collect = _load_json(Path(run) / "imagedeck_collect.json")
    if collect is None:
        return {"available": False, "bad": False, "reasons": [], "detail": {}}
    slides = collect.get("slides") or []
    fails = [s for s in slides if isinstance(s, dict) and s.get("status") not in ("ok", "html")]
    detail = {"collect_fail": len(fails)}
    reasons: list[str] = []
    if len(fails) >= IMAGEDECK_COLLECT_FAIL_BAD:
        ids = ", ".join(str(s.get("n")) for s in fails[:6])
        more = " 등" if len(fails) > 6 else ""
        reasons.append(f"수거 검증 불합격 {len(fails)}건(n={ids}{more})")
    return {"available": True, "bad": bool(reasons), "reasons": reasons, "detail": detail}


def _wireframe_signal(run: Path) -> dict[str, Any]:
    sig = _generic_signal(run, skip_void=True)
    gating = _load_json(Path(run) / "gating_report.json") or {}
    browser = ((gating.get("design_checks") or {}).get("browser")) or {}
    over = [str(r.get("slide_id")) for r in (browser.get("slides") or [])
            if {"overflow_measured", "overflow_measured_x"} & set(r.get("flags") or [])]
    reasons = list(sig["reasons"])
    detail = dict(sig["detail"])
    if over:
        detail["overflow_slides"] = over
        reasons.append(f"화면이나 상자 밖으로 넘친 장 {len(over)}장(slide {', '.join(over[:6])}"
                       f"{' 등' if len(over) > 6 else ''}) — 그 장의 글이나 그림이 청중 화면에서 잘린다")
    elif gating and browser.get("status") == "unmeasured":
        detail["overflow_unmeasured"] = True
        reasons.append("화면 넘침을 재지 못했다(브라우저 없음) — 장을 직접 넘겨 보고 확인하라")
    return {"available": bool(detail) or sig["available"], "bad": bool(reasons),
            "reasons": reasons, "detail": detail}


_SIGNAL_FUNCS = {
    "design_refs": _generic_signal,
    "skeleton_review": _skeleton_signal,
    "wireframe_review": _wireframe_signal,
    "theme_confirm": _generic_signal,
    "imagedeck_prompt_ack": _imagedeck_prompt_signal,
    "imagedeck_ack": _imagedeck_collect_signal,
}


def _knowledge_web_signal(run: Path, gate_id: str) -> dict[str, Any]:
    try:
        import knowledge_ledger
    except Exception:
        return {"available": False, "bad": False, "reasons": [], "detail": {}}
    try:
        return knowledge_ledger.web_signal_for_gate(run, gate_id)
    except Exception:
        return {"available": False, "bad": False, "reasons": [], "detail": {}}


def signal(run: Path, gate_id: str) -> dict[str, Any]:
    fn = _SIGNAL_FUNCS.get(gate_id)
    base = fn(Path(run)) if fn is not None else {"available": False, "bad": False, "reasons": [], "detail": {}}
    web = _knowledge_web_signal(Path(run), gate_id)
    if not web.get("bad"):
        return base
    return {
        "available": True,
        "bad": True,
        "reasons": list(base.get("reasons") or []) + list(web.get("reasons") or []),
        "detail": {**(base.get("detail") or {}), "knowledge_web": web.get("detail") or {}},
    }


def decide(run: Path, gate_id: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    run = Path(run)
    cfg = config or load_config(run)
    mode = effective_mode(run, gate_id, cfg)
    result: dict[str, Any] = {
        "gate": gate_id, "profile": cfg["profile"], "mode": mode,
        "action": "stop", "reason": "", "signal": None,
    }
    if mode == "stop":
        result["reason"] = f"프로파일={cfg['profile']} — 이 관문은 정지 대상(설정상 항상 사람 확인)."
        return result

    sig = signal(run, gate_id)
    result["signal"] = sig
    if sig["available"] and sig["bad"]:
        result["reason"] = (
            "자동 통과 대상이나 신호가 나쁘다(조건부 승격 - 재정지): " + "; ".join(sig["reasons"])
        )
        return result
    if not sig["available"]:
        if gate_id in NON_SKIPPABLE_GATE_IDS:
            result["action"] = "stop"
            result["reason"] = "신호 데이터 없음 — 비스킵 관문은 보수적으로 정지."
        else:
            result["action"] = "auto_pass"
            result["reason"] = "신호 데이터 없음 — 스킵 가능 관문은 기본 통과(보수적 정지 대상 아님)."
        return result

    result["action"] = "auto_pass"
    tail = f" ({'; '.join(sig['reasons'])})" if sig["reasons"] else ""
    result["reason"] = f"신호 깨끗 — 자동 통과.{tail}"
    return result


def write_auto_ack(run: Path, gate_id: str, decision_result: dict[str, Any]) -> Path:
    import pipeline_state
    payload = {
        "gate": gate_id,
        "decision": "auto",
        "via": "auto",
        "at": dt.datetime.now().isoformat(timespec="microseconds"),
        "profile": decision_result.get("profile"),
        "reason": decision_result.get("reason"),
        "signal": decision_result.get("signal"),
    }
    path = pipeline_state.ack_path(Path(run), gate_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def summary_line(run: Path, config: dict[str, Any] | None = None) -> str:
    cfg = config or load_config(run)
    line = f"관문 프로파일: {cfg['profile']}"
    if cfg["overrides"]:
        line += f" (개별 조정: {cfg['overrides']})"
    return line


def gate_note(run: Path, gate_id: str, config: dict[str, Any] | None = None) -> str:
    cfg = config or load_config(run)
    if gate_id not in GATE_IDS:
        return "이 관문은 프로파일 다이얼 밖(항상 정지 — 회의 관문)."
    mode = effective_mode(run, gate_id, cfg)
    if mode == "auto":
        return f"프로파일={cfg['profile']} — 자동 통과 대상(신호 나쁘면 정지로 재무장)."
    return f"프로파일={cfg['profile']} — 정지 관문(항상 사람 확인)."
