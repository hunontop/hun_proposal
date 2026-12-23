#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import argparse
import sys
import urllib.parse
from pathlib import Path

_VENDOR = Path(__file__).resolve().parent / "ir_search"
if str(_VENDOR) not in sys.path:
    sys.path.insert(0, str(_VENDOR))

import attach_download
import sources_crawl as sc
from run_manifest import make_run, update_manifest


WHERE = {"title": "searchPblancNm", "content": "CONTS", "tag": "TAGNAME"}

EMPTY_MARKER = "등록된 게시물이 없습니다"


def _utf8_console():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def _make_bizinfo_fetch():
    raw, backend = sc.make_fetcher(sc.SOURCE_DOMAINS["bizinfo"])

    def fetch(url, data=None):
        status, text = raw(url, data)
        if status == 200 and sc.looks_blocked(text):
            raise attach_download.ManualEscalation("200 위장 차단(CAPTCHA/접근거부)")
        return status, text

    print(f"[gongo-search] fetch backend: {backend}", file=sys.stderr)
    if backend == "urllib":
        print("[gongo-search] tip: pip install 'curl_cffi>=0.15' — 차단될 때",
              file=sys.stderr)
    return fetch


def cmd_search(args):
    if args.local_filter:
        sc.BIZINFO_EXTRA_QUERY = ""
    else:
        sc.BIZINFO_EXTRA_QUERY = "&" + urllib.parse.urlencode({
            "condition": WHERE[args.where],
            "condition1": "AND",
            "keyword": args.keyword,
        })
    fetch = _make_bizinfo_fetch()
    try:
        items, error, stats = sc.crawl("bizinfo", fetch, args.max_pages)
    except attach_download.ManualEscalation as e:
        print(f"MANUAL [gongo-search] 차단 신호({e}) — 우회하지 않고 수동 확인",
              file=sys.stderr)
        sys.exit(3)

    if args.local_filter:
        kw = args.keyword.strip()
        before = len(items)
        items = [i for i in items if kw in i["title"]]
        print(f"[gongo-search] 로컬 필터: {before}건 중 제목 매치 {len(items)}건",
              file=sys.stderr)


    if error and not items and stats["pages_fetched"] <= 1 and not args.local_filter:
        page1 = (sc.BIZINFO_LIST_URL + "?rows=15&cpage=1&schEndAt=N"
                 + sc.BIZINFO_EXTRA_QUERY)
        try:
            status, h = fetch(page1)
            if status == 200 and EMPTY_MARKER in h:
                error, stats["stop_reason"] = None, "no-results"
                print(f"[gongo-search] 검색결과 0건 (키워드: {args.keyword!r})",
                      file=sys.stderr)
        except Exception:
            pass

    out = Path(args.output)
    if out.parent and not out.parent.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
    import json
    with open(out, "w", encoding="utf-8") as f:
        for i in items:
            f.write(json.dumps(i, ensure_ascii=False) + "\n")
    print(f"[gongo-search] saved: {out} ({len(items)}건)", file=sys.stderr)

    status_word = "partial" if error else "ok"
    update_manifest(str(out), [make_run(
        "bizinfo", status_word, 2 if error else 0,
        pages_fetched=stats["pages_fetched"], collected=len(items),
        stop_reason=stats["stop_reason"],
        errors=[error] if error else [], duplicates=stats["duplicates"],
    )])
    if error:
        print(f"WARNING [gongo-search] partial: {error} — 수집물은 저장됐지만 "
              "커버리지 불완전(exit 2)", file=sys.stderr)
        sys.exit(2)


def cmd_detail(args):
    fetch = sc.make_detail_fetcher()
    sc.cmd_detail(fetch, args.urls, args.output,
                  download_dir=args.download_dir, merge_into=args.merge_into)


def main():
    _utf8_console()
    ap = argparse.ArgumentParser(
        prog="gongo_search",
        description="기업마당 키워드 검색·상세/첨부 수집 (무키 경로, ir-search MIT 기반)")
    sub = ap.add_subparsers(dest="cmd")

    p_det = sub.add_parser("detail", help="상세 페이지 본문 저장 (+첨부 다운로드)")
    p_det.add_argument("urls", nargs="+", help="공고 상세 URL")
    p_det.add_argument("-o", "--output", default="details",
                       help="본문 텍스트 저장 폴더 (기본 details/)")
    p_det.add_argument("--download-dir",
                       help="첨부를 이 폴더에(공고별 하위 폴더) 다운로드")
    p_det.add_argument("--merge-into",
                       help="목록 jsonl에 content_hash/attachments 병합")

    p_srch = sub.add_parser("search", help="키워드 검색 (기본 커맨드 — 생략 가능)")
    for p in (p_srch,):
        p.add_argument("keyword", help="검색어 (예: 소셜벤처)")
        p.add_argument("--where", choices=sorted(WHERE), default="title",
                       help="검색 범위: title=지원사업명(기본)·content=내용·tag=해시태그")
        p.add_argument("--max-pages", type=int, default=5, help="페이지 상한(기본 5)")
        p.add_argument("-o", "--output", default="수집.jsonl", help="출력 JSONL")
        p.add_argument("--local-filter", action="store_true",
                       help="2안 폴백: 전량 목록 후 제목 로컬 필터")

    argv = sys.argv[1:]


    if argv and argv[0] not in ("detail", "search", "-h", "--help"):
        argv = ["search"] + argv
    args = ap.parse_args(argv)
    if args.cmd is None:
        ap.print_help()
        sys.exit(1)
    if args.cmd == "detail":
        cmd_detail(args)
    else:
        cmd_search(args)


if __name__ == "__main__":
    main()
