# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

APP = Path(__file__).resolve().parent
import slide_model as sm


def _load(p: str | Path) -> Any:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def adapt_stage6(doc: dict) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for s in doc.get("slides", []):
        sid = s.get("slide_id")
        if sid is None:
            continue
        cc = s.get("copy_candidates") or {}
        body = cc.get("bullets") or s.get("supporting_points") or (
            [s["expanded_body"]] if s.get("expanded_body") else [])
        evidence = [
            {"source": e.get("source", ""), "fact": e.get("quote_or_fact", e.get("fact", "")),
             "confidence": e.get("confidence", "medium")}
            for e in (s.get("evidence") or [])
        ]
        out[sid] = {
            "slide_id": sid,
            "role": s.get("role", ""),
            "template_id": None,
            "title": cc.get("title") or s.get("original_title", ""),
            "key_message": cc.get("key_message") or s.get("claim", ""),
            "body": body,
            "fields": {},
            "evidence": evidence,
            "review_needed": list(s.get("review_needed") or []),
            "open_questions": list(s.get("open_questions") or []),
            "style": {},
        }
    return out


def patch_stage7(slides: dict[int, dict], doc: dict) -> None:
    for s in doc.get("slides", []):
        sid = s.get("slide_id")
        if sid not in slides:
            continue
        slides[sid]["template_id"] = s.get("selected_template_id") or slides[sid].get("template_id")
        for mi in (s.get("missing_inputs") or []):
            slides[sid]["review_needed"].append(f"[레이아웃 필수입력 부족] {mi}")

        if isinstance(s.get("fields"), dict):
            slides[sid]["fields"].update(s["fields"])


def patch_stage8(slides: dict[int, dict], doc: dict) -> None:
    for s in doc.get("slides", []):
        sid = s.get("slide_id")
        if sid not in slides:
            continue
        style = {k: s[k] for k in ("color_direction", "typography_direction", "shape_language", "design_intent")
                 if s.get(k)}
        if s.get("image_prompt", {}).get("needed"):
            slides[sid].setdefault("review_needed", []).append("[이미지 생성 필요] " + s["image_prompt"].get("subject", ""))
        slides[sid]["style"].update(style)


def _load_templates(pack: str) -> dict[str, dict]:
    p = APP.parent / "packs" / pack / "templates.json"
    if not p.exists():

        p = APP.parent / "packs_excluded" / pack / "templates.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    items = data.get("templates", data) if isinstance(data, dict) else data
    return {t["id"]: t for t in items}


def merge(project: str, pack: str, s6: dict, s7: dict | None, s8: dict | None) -> tuple[dict, dict]:
    import bind

    slides = adapt_stage6(s6)
    if s7:
        patch_stage7(slides, s7)
    if s8:
        patch_stage8(slides, s8)
    deck = {
        "meta": {"project": project, "pack": pack},
        "slides": [slides[k] for k in sorted(slides)],
    }

    bind_report = bind.bind_deck(deck, _load_templates(pack))

    stage_docs = {"6": s6}
    if s7:
        stage_docs["7"] = s7
    if s8:
        stage_docs["8"] = s8
    report = {
        "slides": len(deck["slides"]),
        "schema_errors": sm.validate(deck, "slide_model"),
        "cross_validate": sm.cross_validate(stage_docs),
        "review_needed_total": sum(len(s["review_needed"]) for s in deck["slides"]),
        "open_questions_total": sum(len(s["open_questions"]) for s in deck["slides"]),
        "no_template": [s["slide_id"] for s in deck["slides"] if not s.get("template_id")],
        "fields_bound": bind_report["bound"],
        "fields_missing": bind_report["flagged"],

        "template_fallback": bind_report.get("template_fallback") or [],
    }
    return deck, report


def main() -> int:
    ap = argparse.ArgumentParser(description="ingest 6/7/8 → 정본 deck")
    ap.add_argument("--stage6", required=True)
    ap.add_argument("--stage7")
    ap.add_argument("--stage8")
    ap.add_argument("--project", default="제안 검토덱")
    ap.add_argument("--pack", default="core")
    ap.add_argument("--out", required=True)
    ap.add_argument("--render", help="HTML 출력 경로(선택)")
    a = ap.parse_args()


    for stage, path in (("6", a.stage6), ("7", a.stage7), ("8", a.stage8)):
        if not path:
            continue
        errs = sm.validate(_load(path), f"stage{stage}")
        if errs:
            print(f"[게이트 실패] stage{stage} 스키마 위반 {len(errs)}건:")
            for e in errs[:10]:
                print(f"  - {e}")
            return 2

    deck, report = merge(a.project, a.pack,
                         _load(a.stage6),
                         _load(a.stage7) if a.stage7 else None,
                         _load(a.stage8) if a.stage8 else None)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(deck, ensure_ascii=False, indent=2), encoding="utf-8")

    print("=== ingest 게이팅 리포트 ===")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"[정본 deck] {a.out}")

    if a.render:
        from render.htmlgen import render_html
        rep = render_html(deck, a.pack, a.render)
        print(f"[HTML] {rep['out']} ({rep['bytes']}B, slides={rep['slides']}, warnings={len(rep['warnings'])})")
    return 0


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(APP))
    raise SystemExit(main())
