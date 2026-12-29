# -*- coding: utf-8 -*-
from __future__ import annotations

import re
import sys
import threading
import urllib.parse
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_VENDOR = REPO / "tools" / "ir_search"

SOURCES = ("bizinfo", "nipa", "kocca", "smtech")
LABEL = {"nara": "나라장터", "bizinfo": "기업마당", "nipa": "NIPA", "kocca": "KOCCA", "smtech": "SMTECH"}
PAGES = {"bizinfo": 2, "nipa": 5, "kocca": 5, "smtech": 5}
TIMEOUT = 90
BIZINFO_TITLE = "searchPblancNm"
_ID = re.compile(r"[^A-Za-z0-9._-]")


def _sc():
    if str(_VENDOR) not in sys.path:
        sys.path.insert(0, str(_VENDOR))
    import attach_download
    import sources_crawl
    return sources_crawl


def parse_query(q: str) -> list[list[str]]:
    groups = re.split(r"\s+OR\s+|\s*\|\s*", (q or "").strip(), flags=re.IGNORECASE)
    out = []
    for g in groups:
        terms = [t for t in re.split(r"\s+AND\s+|\s*&\s*|\s+", g.strip(), flags=re.IGNORECASE) if t]
        if terms:
            out.append(terms)
    return out


def _has(low: str, term: str) -> bool:
    t = term.lower()
    if t.isascii() and t.isalnum():
        return re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", low) is not None
    return t in low


def matches(title: str, groups: list[list[str]]) -> bool:
    low = (title or "").lower()
    return any(all(_has(low, t) for t in g) for g in groups)


def _close_dt(end: str) -> str:
    m = re.match(r"(\d{4})[-.](\d{2})[-.](\d{2})", end or "")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else "-"


_VAGUE_ORG = re.compile(r"^(기초|광역|지방)?\s*자치단체$|^지자체$")
_LOCAL = r"([가-힣]{1,8}(?:특별자치시|특별자치도|광역시|특별시|시|군|구|도))"


def real_org(org: str, body: str) -> str:
    parts = [x.strip() for x in str(org or "").split("/") if x.strip()]
    if not any(_VAGUE_ORG.match(x) for x in parts):
        return org
    text = re.sub(r"[ \t]+", " ", body or "")
    hit = None
    for pat in (r"문의처\s*\n?\s*" + _LOCAL + r"(?=\s|청)", r"사업개요\s*\n?\s*" + _LOCAL + r"(?=[은는이가]?\s|청)"):
        m = re.search(pat, text)
        if m and not any(m.group(1) == x for x in parts):
            hit = m.group(1)
            break
    if not hit:
        return org
    upper = next((x for x in parts if not _VAGUE_ORG.match(x)), "")
    return " / ".join((f"{upper} {hit}".strip() if _VAGUE_ORG.match(x) else x) for x in parts)


def to_bid(it: dict) -> dict:
    import build_data
    import datetime as _dt
    src = it.get("source") or ""
    bid_no = f"{src}-{_ID.sub('_', str(it.get('id') or ''))}"[:100]
    close = _close_dt(it.get("apply_end") or "")
    label, _ = build_data.dday_label(close, _dt.datetime.now())
    period = " ~ ".join(x for x in (it.get("apply_start"), it.get("apply_end")) if x)
    return {
        "dday": label if close != "-" else (it.get("apply_end") or "-"),
        "close_dt": close,
        "bid_name": it.get("title") or "",
        "inst_name": it.get("org") or LABEL.get(src, src),
        "budget_label": "-",
        "budget_num": 0,
        "bid_no": bid_no,
        "id": bid_no,
        "detail_url": it.get("url") or "",
        "source": src,
        "source_label": LABEL.get(src, src),
        "field": it.get("field") or "",
        "period": period,
    }


def _crawl_one(sc, src: str, groups: list[list[str]]) -> list[dict]:
    if src == "bizinfo":
        found = {}
        for g in groups:
            sc.BIZINFO_EXTRA_QUERY = "&" + urllib.parse.urlencode(
                {"condition": BIZINFO_TITLE, "condition1": "AND", "keyword": max(g, key=len)})
            fetch = _blocked_guard(sc, sc.make_fetcher(sc.SOURCE_DOMAINS[src])[0])
            items, _err, _st = sc.crawl(src, fetch, PAGES[src])
            for i in items:
                found.setdefault(i.get("id"), i)
        sc.BIZINFO_EXTRA_QUERY = ""
        items = list(found.values())
    else:
        fetch = _blocked_guard(sc, sc.make_fetcher(sc.SOURCE_DOMAINS[src])[0])
        items, err, _st = sc.crawl(src, fetch, PAGES[src])
        if err and not items and "page cap" not in err:
            raise RuntimeError(err)
    return [i for i in items if matches(i.get("title"), groups)]


def _blocked_guard(sc, raw):
    import attach_download

    def fetch(url, data=None):
        status, text = raw(url, data)
        if status == 200 and sc.looks_blocked(text):
            raise attach_download.ManualEscalation("접근 차단 신호")
        return status, text
    return fetch


def search(query: str, crawl_one=None) -> tuple[list[dict], list[str]]:
    groups = parse_query(query)
    if not groups:
        return [], []
    try:
        sc = _sc() if crawl_one is None else None
    except Exception as exc:
        return [], [f"키 없는 검색 수집기를 불러오지 못했습니다({type(exc).__name__})"]
    run = crawl_one or (lambda src, g: _crawl_one(sc, src, g))
    results: dict[str, list] = {}
    errors: dict[str, str] = {}

    def work(src):
        try:
            results[src] = run(src, groups)
        except Exception as exc:
            name = type(exc).__name__
            errors[src] = "접근이 막혀 건너뜀(우회하지 않음)" if name == "ManualEscalation" else f"실패({name}: {str(exc)[:80]})"

    order = SOURCES if crawl_one is not None else ("kocca", "nipa", "smtech", "bizinfo")
    threads = [threading.Thread(target=work, args=(s,), daemon=True) for s in order]
    for t in threads:
        t.start()
    for t in threads:
        t.join(TIMEOUT)
    bids, notes = [], []
    for src in SOURCES:
        if src in errors:
            notes.append(f"{LABEL[src]}: {errors[src]}")
        elif src not in results:
            notes.append(f"{LABEL[src]}: 응답이 늦어 이번엔 빠짐")
        else:
            bids += [to_bid(i) for i in results[src]]
    return bids, notes


def _body_text(text: str, limit: int = 15000) -> str:
    lines = [re.sub(r"^#+\s*", "", ln.strip()) for ln in (text or "").splitlines()]
    lines = [ln for ln in lines if not re.fullmatch(r"(//)?\s*-->|<!--.*|//", ln)]
    body = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return body[:limit] + ("\n\n(…원문이 길어 여기까지 옮김 — 나머지는 원문 링크에서)" if len(body) > limit else "")


def fetch_detail(bid: dict, files_dir: Path) -> dict:
    out = {"body": "", "files": [], "notes": []}
    src, url = bid.get("source"), bid.get("detail_url") or ""
    try:
        sc = _sc()
        import attach_download
        if not sc.host_allowed(url, sc.ATTACH_HOSTS.get(src)):
            out["notes"].append("원문 주소가 허용 목록 밖이라 받지 않았습니다")
            return out
        fetch = sc.make_detail_fetcher()
        status, h = fetch(url)
        if status != 200 or sc.looks_blocked(h):
            out["notes"].append(f"원문을 받지 못했습니다(HTTP {status})")
            return out
        starts, ends = sc.BODY_MARKERS[src]
        out["body"] = _body_text(sc.extract_body(h, starts, ends))
        try:
            atts = sc.collect_attachments(src, h)
        except Exception as exc:
            atts, _ = [], out["notes"].append(f"첨부 목록을 읽지 못했습니다({type(exc).__name__})")
        if atts:
            files_dir.mkdir(parents=True, exist_ok=True)
            try:
                attach_download.process_attachments(atts, str(files_dir), sc.DELAY, sc.ATTACH_HOSTS[src],
                                                    sc.ATTACH_ROBOTS[src], subdir=None)
            except Exception as exc:
                out["notes"].append(f"첨부 일부를 받지 못했습니다({type(exc).__name__})")
            for a in atts:
                lp = a.get("local_path")
                if a.get("download_status") == "ok" and lp:
                    out["files"].append(Path(lp))
                else:
                    out["notes"].append(f"첨부 못 받음: {a.get('filename') or a.get('url')} ({a.get('download_status') or '?'})")
    except Exception as exc:
        out["notes"].append(f"원문을 받지 못했습니다({type(exc).__name__}: {str(exc)[:80]})")
    return out


def brief_text(bid: dict, detail: dict, rel=lambda p: Path(p).as_posix()) -> str:
    org = real_org(bid.get("inst_name") or "", detail.get("body") or "")
    lines = [f"# {bid.get('bid_name') or bid.get('bid_no')}", "",
             f"- 공고 출처: {bid.get('source_label') or bid.get('source')} · 기관: {org or '-'}",
             f"- 접수: {bid.get('period') or '-'}" + (" (마감 시각은 공고문에서 확인)" if bid.get("period") else "") + (f" · 분야: {bid['field']}" if bid.get("field") else ""),
             f"- 원문: {bid.get('detail_url') or '-'}", "",
             "이 공고에 낼 신청서·발표 덱을 만든다. 아래는 공고 원문에서 옮긴 것이다 — 지원 자격·평가 항목·제출 양식을 먼저 확인할 것.", ""]
    if detail.get("files"):
        lines += ["## 첨부(받아 둔 파일 — 공고문·양식은 여기서 읽는다)", ""]
        lines += [f"- {rel(p)}" for p in detail["files"]] + [""]
    if detail.get("locked"):
        lines += ["## 끝까지 읽히지 않는 첨부", "",
                  *[f"- {rel(p)}: 잠긴(배포용) 문서라 앞부분만 읽힌다." for p in detail["locked"]],
                  "- 원문 링크의 「바로보기」(쪽 그림)에서 배점·마감 시각·제출 서류·심사 일정을 옮겨 run 폴더 `공고문_옮김.md`에 적는다. 04에서 그 글이 공고 원문으로 실린다.", ""]
    if detail.get("notes"):
        lines += ["## 받지 못한 것", ""] + [f"- {n}" for n in detail["notes"]] + [""]
    lines += ["## 공고 본문(원문에서 옮김)", "", detail.get("body") or "(본문을 받지 못했습니다 — 위 원문 링크에서 확인)", ""]
    return "\n".join(lines)
