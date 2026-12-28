
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
RESOLUTIONS_NAME = "review_resolutions.json"


DECISIONS = ("fact_supplied", "no_basis_confirmed", "deferred", "waived")


_RESOLVING = ("fact_supplied", "no_basis_confirmed", "waived")


EXAMPLE_TAG_PREFIX = "[예시 데이터]"


_FIELD_TAG_RES = (
    re.compile(r"^\[필수입력 미확보\]\s*(?P<field>[^\s—]+)"),
    re.compile(r"^\[레이아웃 필수입력 부족\]\s*(?P<field>[^\s—]+)"),
)


def resolutions_path(run: Path) -> Path:
    return Path(run) / RESOLUTIONS_NAME


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def load(run: Path) -> dict[str, Any] | None:
    p = resolutions_path(Path(run))
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def save(run: Path, doc: dict[str, Any]) -> Path:
    p = resolutions_path(Path(run))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def _key(slide_id: Any, tag: str) -> str:
    return f"{slide_id}::{tag}"


def _base_title(title: Any) -> str:
    return re.sub(r"\s*\(\d+/\d+\).*$", "", str(title or "")).strip()


def locate(item: dict[str, Any], rows: list[tuple[Any, Any, list]]) -> Any:
    tag = str(item.get("tag") or "")
    if any(str(n) == str(item.get("slide_id")) and tag in [str(t) for t in tags] for n, _t, tags in rows):
        return item.get("slide_id")
    hit = [n for n, title, tags in rows if tag in [str(t) for t in tags]
           and _base_title(title) == _base_title(item.get("slide_title"))]
    return hit[0] if len(hit) == 1 else None


def _target_for(tag: str) -> dict[str, Any]:
    for rx in _FIELD_TAG_RES:
        m = rx.match(tag.strip())
        if m:
            return {"kind": "field", "name": m.group("field")}
    return {"kind": "body"}


def _entry(slide: dict, tag: str) -> dict[str, Any]:
    return {
        "slide_id": slide.get("slide_id"),
        "slide_title": slide.get("title") or "",
        "tag": tag,
        "decision": "",
        "fact": None,
        "target": _target_for(tag),
        "decided_at": None,
        "decided_by": None,
        "note": "",
    }


def tags_of(deck: dict) -> list[tuple[dict, str]]:
    out: list[tuple[dict, str]] = []
    for slide in deck.get("slides") or []:
        if not isinstance(slide, dict):
            continue
        for tag in slide.get("review_needed") or []:
            text = str(tag)
            if text:
                out.append((slide, text))
    return out


def build_skeleton(run: Path, deck: dict, existing: dict[str, Any] | None = None) -> tuple[dict[str, Any], int]:
    run = Path(run)
    prev_items = list((existing or {}).get("items") or []) if isinstance(existing, dict) else []
    by_key = {
        _key(i.get("slide_id"), str(i.get("tag") or "")): i
        for i in prev_items
        if isinstance(i, dict)
    }
    live = {_key(s.get("slide_id"), t) for s, t in tags_of(deck)}
    rows = [(s.get("slide_id"), s.get("title"), s.get("review_needed") or []) for s in deck.get("slides") or [] if isinstance(s, dict)]
    moved: dict[str, str] = {}
    for old, i in sorted(by_key.items(), key=lambda x: str(x[1].get("decided_at") or "")):
        if old not in live and i.get("decision") in DECISIONS:
            n = locate(i, rows)
            if n is not None:
                moved[_key(n, str(i.get("tag") or ""))] = old

    items: list[dict[str, Any]] = []
    added = 0
    for slide, tag in tags_of(deck):
        k = _key(slide.get("slide_id"), tag)
        found = by_key.pop(k, None)
        if k in moved and not (found or {}).get("decision"):
            found = {**by_key.pop(moved[k]), "slide_id": slide.get("slide_id")}
        if found is not None:
            found.pop("stale", None)
            items.append(found)
        else:
            items.append(_entry(slide, tag))
            added += 1
    for k, orphan in by_key.items():
        orphan["stale"] = True
        items.append(orphan)

    doc = {
        "schema_version": SCHEMA_VERSION,
        "run_id": run.name,
        "generated_at": (existing or {}).get("generated_at") or _now(),
        "updated_at": _now(),
        "generated_by": "go (의사결정 게이트 정지 시 — 결정론 골격, LLM 0토큰)",
        "editing": (
            "이 파일을 직접 수정하는 것이 편집 UI다. 항목의 decision을 채우고 `go`를 다시 쳐라. "
            "decision을 비워두면 태그는 그대로 남는다(코드는 태그를 임의로 지우지 않는다)."
        ),
        "decisions": {
            "fact_supplied": "사실을 제공했다 → fact를 target에 기입하고 태그를 제거한다. fact 필수.",
            "no_basis_confirmed": "근거 없음을 확인했다 → 콘텐츠는 그대로, 태그만 제거한다(이 기록이 근거).",
            "deferred": "보류 → 아무것도 바꾸지 않는다(태그 유지).",
            "waived": "이대로 넘어간다 → 태그를 빼고 그 장의 「(확인 필요)」 자리 줄도 뺀다(지어내지 않고 비운다).",
        },
        "invariant": "태그 제거는 사람의 명시 resolution 기록이 있을 때만. 창작금지 원칙의 대칭.",
        "items": items,
    }
    _stamp_decisions(doc)
    return doc, added


def _stamp_decisions(doc: dict[str, Any]) -> int:
    n = 0
    for item in doc.get("items") or []:
        if not isinstance(item, dict):
            continue
        if item.get("decision") in DECISIONS and not item.get("decided_at"):
            item["decided_at"] = _now()
            n += 1
    return n


def _same_content(a: dict[str, Any] | None, b: dict[str, Any]) -> bool:
    if not isinstance(a, dict):
        return False
    strip = lambda d: {k: v for k, v in d.items() if k != "updated_at"}
    return strip(a) == strip(b)


def sync(run: Path, deck: dict) -> tuple[Path, dict[str, Any], int, int]:
    existing = load(run)
    doc, added = build_skeleton(run, deck, existing)
    stamped = _stamp_decisions(doc)
    if _same_content(existing, doc):
        return resolutions_path(Path(run)), existing, added, stamped
    return save(run, doc), doc, added, stamped


def _classify(item: dict[str, Any]) -> tuple[str, str]:
    if item.get("stale"):
        return "stale", "덱에 없는 태그"
    decision = item.get("decision") or ""
    if not decision:
        return "pending", "결정 미기록"
    if decision not in DECISIONS:
        return "invalid", f"미상 decision: {decision!r}"
    if decision == "fact_supplied" and item.get("fact") in (None, "", [], {}):
        return "invalid", "fact_supplied인데 fact가 비어 있다"
    return decision, ""


def _reproject_body(slide: dict, old_body: list, binders: dict | None, notes: list[str]) -> None:
    if not binders:
        return
    binder = binders.get(slide.get("template_id") or "") or binders.get(slide.get("role") or "")
    if not binder:
        notes.append(f"slide {slide.get('slide_id')}: 바인더 없음 — body만 갱신(렌더 반영은 템플릿에 달림)")
        return
    old_slide = dict(slide, body=old_body)
    try:
        derived_old, derived_new = binder(old_slide), binder(slide)
    except Exception:
        return
    fields = slide.setdefault("fields", {})
    for key, new_value in derived_new.items():
        if key not in derived_old or derived_old[key] == new_value:
            continue
        if fields.get(key) == derived_old[key]:
            fields[key] = new_value
        else:
            notes.append(
                f"slide {slide.get('slide_id')}: fields.{key}가 bind 파생값이 아니다 "
                f"— body에만 기입했다(렌더 반영 여부 확인 필요)"
            )


def _write_fact(slide: dict, item: dict[str, Any], binders: dict | None, notes: list[str]) -> str:
    target = item.get("target") or {}
    fact = item["fact"]
    if target.get("kind") == "field" and target.get("name"):
        slide.setdefault("fields", {})[str(target["name"])] = fact
        return f"fields.{target['name']}"
    body = slide.setdefault("body", [])
    if not isinstance(body, list):
        return "body"
    text = fact if isinstance(fact, str) else json.dumps(fact, ensure_ascii=False)
    if text in body:
        return "body"
    old_body = list(body)
    body.append(text)
    _reproject_body(slide, old_body, binders, notes)
    return "body"


PLACEHOLDER = re.compile(r"\(?\s*확인\s*필요\s*\)?")


def _strip_placeholders(slide: dict) -> str:
    removed = []

    def clean_str(s: str) -> "str | None":
        if not PLACEHOLDER.search(s):
            return s
        rest = re.sub(r"\s{2,}", " ", PLACEHOLDER.sub("", s)).strip(" ·—-:→\t")
        return rest or None

    def walk(v: Any) -> Any:
        if isinstance(v, str):
            return clean_str(v)
        if isinstance(v, list):
            out = []
            for x in v:
                if isinstance(x, str) and PLACEHOLDER.search(x):
                    removed.append(x[:30])
                    continue
                y = walk(x)
                if y is not None:
                    out.append(y)
            return out
        if isinstance(v, dict):
            out_d = {}
            for k, x in v.items():
                y = walk(x)
                out_d[k] = "" if y is None else y
            return out_d
        return v

    if isinstance(slide.get("body"), list):
        slide["body"] = walk(slide["body"])
    if isinstance(slide.get("fields"), dict):
        slide["fields"] = walk(slide["fields"])
    for k in ("title", "key_message"):
        if isinstance(slide.get(k), str) and PLACEHOLDER.search(slide[k]):
            slide[k] = clean_str(slide[k]) or ""
    return f"빈 자리 {len(removed)}곳 뺌" if removed else ""


ACCEPT_NAME = "review_accept.json"


def accepted(run: Path) -> set[str]:
    try:
        doc = json.loads((Path(run) / ACCEPT_NAME).read_text(encoding="utf-8"))
        return {str(k) for k in doc.get("keys") or []}
    except (OSError, ValueError, AttributeError):
        return set()


def open_items(run: Path, undecided: bool = False) -> list[dict[str, Any]]:
    try:
        deck = json.loads((Path(run) / "deck.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    acc = accepted(run)
    if undecided:
        rows = [(s.get("slide_id"), s.get("title"), s.get("review_needed") or []) for s in deck.get("slides") or [] if isinstance(s, dict)]
        for i in (load(run) or {}).get("items") or []:
            n = locate(i, rows) if i.get("decision") in _RESOLVING else None
            if n is not None:
                acc = acc | {_key(n, str(i.get("tag") or ""))}
    out = []
    for slide, tag in tags_of(deck):
        k = _key(slide.get("slide_id"), tag)
        if k in acc:
            continue
        out.append({"slide_id": slide.get("slide_id"), "slide_title": slide.get("title") or "", "tag": tag, "key": k})
    return out


def final_gaps(run: Path) -> list[dict[str, Any]]:
    run = Path(run)
    try:
        story = json.loads((run / "storyline.json").read_text(encoding="utf-8")).get("slides") or []
    except (OSError, ValueError, AttributeError):
        return []
    rows = []
    for s in story:
        fl = s.get("flag") if isinstance(s, dict) else None
        if fl:
            rows.append((str(s.get("n")), s.get("title"), [str(t) for t in (fl if isinstance(fl, list) else [fl]) if t]))
    how: dict[str, str] = {}
    for i in sorted((load(run) or {}).get("items") or [], key=lambda x: str(x.get("decided_at") or "")):
        n = locate(i, rows) if i.get("decision") in _RESOLVING else None
        if n is not None:
            how[_key(n, str(i.get("tag") or ""))] = i["decision"]
    out = []
    for n, _title, tags in rows:
        for t in tags:
            h = how.get(_key(n, t), "open")
            if h in ("open", "waived"):
                out.append({"n": n, "tag": t, "how": h})
    return out


def waive_all(run: Path, by: str = "dashboard") -> int:
    run = Path(run)
    deck = json.loads((run / "deck.json").read_text(encoding="utf-8"))
    doc, _added = build_skeleton(run, deck, load(run))
    n = 0
    for item in doc.get("items") or []:
        if item.get("stale") or item.get("decision") in _RESOLVING:
            continue
        item.update({"decision": "waived", "decided_at": _now(), "decided_by": by})
        n += 1
    if n:
        save(run, doc)
    return n


def accept_all(run: Path, by: str = "dashboard") -> int:
    run = Path(run)
    keys = sorted(accepted(run) | {i["key"] for i in open_items(run)})
    (run / ACCEPT_NAME).write_text(json.dumps({"keys": keys, "by": by, "at": _now(),
                                               "note": "출하 직전 사람이 이대로 확정한 확인 필요 항목 — 덱 내용은 그대로"},
                                              ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(keys)


def fill(run: Path, slide_id: Any, tag: str, fact: str, by: str = "dashboard") -> None:
    run = Path(run)
    deck = json.loads((run / "deck.json").read_text(encoding="utf-8"))
    doc, _added = build_skeleton(run, deck, load(run))
    k = _key(slide_id, tag)
    for item in doc.get("items") or []:
        if _key(item.get("slide_id"), str(item.get("tag") or "")) == k and not item.get("stale"):
            item.update({"decision": "fact_supplied", "fact": fact, "decided_at": _now(), "decided_by": by})
            save(run, doc)
            return
    raise KeyError(k)


def apply(deck: dict, doc: dict[str, Any] | None, *, binders: dict | None = None) -> dict[str, Any]:
    counts = {k: 0 for k in DECISIONS}
    counts.update({"pending": 0, "invalid": 0, "stale": 0})
    applied: list[dict[str, Any]] = []
    problems: list[str] = []
    unmatched: list[str] = []
    notes: list[str] = []
    tags_removed = 0
    facts_applied = 0

    items = list((doc or {}).get("items") or [])
    slides = {s.get("slide_id"): s for s in (deck.get("slides") or []) if isinstance(s, dict)}


    rows = [(k, s.get("title"), list(s.get("review_needed") or [])) for k, s in slides.items()]
    for item in items:
        if not isinstance(item, dict):
            counts["invalid"] += 1
            continue
        bucket, reason = _classify(item)
        if bucket == "pending":
            _sl = slides.get(item.get("slide_id"))
            if _sl is None or str(item.get("tag") or "") not in (_sl.get("review_needed") or []):
                bucket, reason = "stale", "덱에 없는 태그"
        counts[bucket] = counts.get(bucket, 0) + 1
        if bucket == "invalid":
            problems.append(f"slide {item.get('slide_id')}: {reason}")
            continue
        if bucket not in _RESOLVING:
            continue

        slide = slides.get(locate(item, rows))
        tag = str(item.get("tag") or "")
        if slide is None or tag not in (slide.get("review_needed") or []):
            unmatched.append(f"slide {item.get('slide_id')}: {tag[:30]}")
            continue

        where = ""
        example_cleared = False
        if bucket == "fact_supplied":
            where = _write_fact(slide, item, binders, notes)
            facts_applied += 1


            if tag.startswith(EXAMPLE_TAG_PREFIX) and slide.get("example"):
                slide.pop("example", None)
                example_cleared = True
        if bucket == "waived":
            where = _strip_placeholders(slide)
        slide["review_needed"] = [t for t in slide["review_needed"] if str(t) != tag]
        tags_removed += 1
        applied.append({
            "slide_id": item.get("slide_id"),
            "tag": tag,
            "decision": bucket,
            "decided_at": item.get("decided_at"),
            "wrote": where or None,
            **({"example_cleared": True} if example_cleared else {}),
        })

    return {
        "items_total": len(items),
        "counts": counts,
        "tags_removed": tags_removed,
        "facts_applied": facts_applied,
        "applied": applied,
        "unmatched": unmatched,
        "problems": problems,
        "notes": notes,
    }


def summarize(report: dict[str, Any], path: Path | str | None) -> dict[str, Any]:
    counts = report.get("counts") or {}
    return {
        "resolutions_file": str(path) if path else None,
        "items_total": report.get("items_total", 0),
        "resolved": counts.get("fact_supplied", 0) + counts.get("no_basis_confirmed", 0) + counts.get("waived", 0),
        "fact_supplied": counts.get("fact_supplied", 0),
        "waived": counts.get("waived", 0),
        "no_basis_confirmed": counts.get("no_basis_confirmed", 0),
        "deferred": counts.get("deferred", 0),
        "pending": counts.get("pending", 0),
        "invalid": counts.get("invalid", 0),
        "stale": counts.get("stale", 0),
        "tags_removed": report.get("tags_removed", 0),
        "facts_applied": report.get("facts_applied", 0),
        "unmatched": list(report.get("unmatched") or []),
        "problems": list(report.get("problems") or []),
        "notes": list(report.get("notes") or []),
        "note": "태그 제거 수는 해소지의 결정 기록 수와 대조 가능해야 한다(tags_removed ≤ resolved).",
    }


def summary_line(rep: dict[str, Any]) -> str:
    c = rep.get("counts") or rep
    def g(k: str) -> int:
        return int((c.get(k) if isinstance(c, dict) else 0) or 0)
    return (
        f"해소 {g('fact_supplied') + g('no_basis_confirmed') + g('waived')}건 "
        f"(사실기입 {g('fact_supplied')} · 근거없음확정 {g('no_basis_confirmed')} · 이대로 {g('waived')}) / "
        f"보류 {g('deferred')} / 미결 {g('pending')} / 무효 {g('invalid')} "
        f"→ 태그 제거 {int(rep.get('tags_removed') or 0)}건"
    )
