#!/usr/bin/env python3
import argparse
import html as htmllib
import json
import os
import re
import sys
import time

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
from run_manifest import make_run, update_manifest
import attach_download

DELAY = 0.4
MAX_REDIRECTS = 5
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15"
)


def follow_redirects(do_request, url, data=None, allowed_domains=None,
                     robots_disallowed=()):
    import urllib.parse

    current, body = url, data


    if not host_allowed(current, allowed_domains):
        raise RuntimeError(f"initial url not allowed: {current[:80]}")
    if robots_disallowed and not attach_download.robots_allowed(
            current, robots_disallowed):
        raise RuntimeError(f"initial url robots-disallowed: {current[:80]}")
    for _ in range(MAX_REDIRECTS + 1):
        status, text, location = do_request(current, body)
        if status in REDIRECT_STATUSES and location:
            nxt = urllib.parse.urljoin(current, location)
            if not host_allowed(nxt, allowed_domains):
                raise RuntimeError(f"redirect to non-source url blocked: {nxt[:80]}")
            if robots_disallowed and not attach_download.robots_allowed(
                    nxt, robots_disallowed):
                raise RuntimeError(
                    f"redirect to robots-disallowed url blocked: {nxt[:80]}")
            if status == 303 or body is not None:
                body = None
            current = nxt
            continue
        if status in (401, 403):


            raise attach_download.ManualEscalation(f"HTTP {status} — 차단 신호")
        return status, text
    raise RuntimeError(f"redirect chain exceeded {MAX_REDIRECTS} hops")


def make_fetcher(allowed_domains=None, robots_disallowed=()):
    try:
        from curl_cffi import requests as cr

        sess = cr.Session(impersonate="safari")

        def do_request(url, data=None):

            if data is None:
                r = sess.get(url, timeout=30, allow_redirects=False)
            else:
                r = sess.post(url, data=data, timeout=30, allow_redirects=False)
            return r.status_code, r.text, r.headers.get("location")

        backend = "curl_cffi"
    except ImportError:
        import urllib.error
        import urllib.parse
        import urllib.request

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect())

        def do_request(url, data=None):
            body = urllib.parse.urlencode(data).encode() if data is not None else None
            req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
            try:
                with opener.open(req, timeout=30) as resp:
                    return resp.status, resp.read().decode("utf-8", "replace"), None
            except urllib.error.HTTPError as e:
                if e.code in REDIRECT_STATUSES:
                    return e.code, "", e.headers.get("Location")
                if e.code in (401, 403):


                    return e.code, "", None
                raise

        backend = "urllib"

    def fetch(url, data=None):
        return follow_redirects(do_request, url, data, allowed_domains,
                                robots_disallowed)

    return fetch, backend


def clean(s):
    return re.sub(r"\s+", " ", htmllib.unescape(s or "")).strip()


def looks_blocked(html):
    return attach_download.looks_blocked(html)


def norm_date(s):
    s = clean(s)
    m = re.search(r"(\d{4})[.\-/\s]+(\d{1,2})[.\-/\s]+(\d{1,2})", s)
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.search(r"(\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})", s)
    if m:
        return f"20{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return s


def split_period(s):
    parts = re.split(r"~|∼|～", s)
    if len(parts) == 2:
        return norm_date(parts[0]), norm_date(parts[1])
    return "", norm_date(s)


BIZINFO_LIST_URL = "https://www.bizinfo.go.kr/sii/siia/selectSIIA200View.do"


BIZINFO_EXTRA_QUERY = ""


def page_bizinfo(fetch, page):

    url = (
        BIZINFO_LIST_URL
        + f"?rows=15&cpage={page}&schEndAt=N" + BIZINFO_EXTRA_QUERY
    )
    status, h = fetch(url)
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    items = []
    for row in re.findall(r"<tr>[\s\S]*?</tr>", h):
        m = re.search(r'href\s*=\s*"([^"]*pblancId=(PBLN_\d+)[^"]*)"[^>]*>\s*([\s\S]*?)</a>', row)
        if not m:
            continue
        tds = [clean(re.sub(r"<[^>]+>", " ", td)) for td in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)]

        start, end = split_period(tds[3]) if len(tds) > 3 else ("", "")
        items.append(
            {
                "source": "bizinfo",
                "id": m.group(2),
                "title": clean(m.group(3)),
                "field": tds[1] if len(tds) > 1 else "",
                "org": " / ".join(x for x in tds[4:6] if x) if len(tds) > 5 else "",
                "apply_start": start,
                "apply_end": end,
                "reg_date": tds[6] if len(tds) > 6 else "",
                "url": f"https://www.bizinfo.go.kr/sii/siia/selectSIIA200Detail.do?pblancId={m.group(2)}",
            }
        )
    return items, bool(items)


def page_nipa(fetch, page):

    status, h = fetch(f"https://www.nipa.kr/home/2-2?curPage={page}")
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    items = []
    for row in re.findall(r"<tr>[\s\S]*?</tr>", h):
        m = re.search(r'href="(/home/2-2/(\d+))"[^>]*>([\s\S]*?)</a>', row)
        if not m:
            continue
        period = re.search(r"신청기간\s*:\s*([^<]+)", row)
        start, end = split_period(period.group(1)) if period else ("", "")
        prog = re.search(r'<span class="box[^"]*">([^<]+)</span>', row)
        reg = re.findall(r'<span class="bco">\s*(\d{4}-\d{2}-\d{2})\s*</span>', row)
        items.append(
            {
                "source": "nipa",
                "id": m.group(2),
                "title": clean(re.sub(r"<!--[\s\S]*?-->", "", m.group(3))),
                "field": clean(prog.group(1)) if prog else "",
                "org": "NIPA",
                "apply_start": start,
                "apply_end": end,
                "reg_date": reg[-1] if reg else "",
                "url": f"https://www.nipa.kr{m.group(1)}",
            }
        )
    return items, bool(items)


def page_kocca(fetch, page):


    status, h = fetch(
        "https://www.kocca.kr/kocca/pims/list.do",
        data={"menuNo": "204104", "pageIndex": str(page)},
    )
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    items = []
    for row in re.findall(r"<tr>[\s\S]*?</tr>", h):
        m = re.search(r'href="(/kocca/pims/view\.do\?intcNo=([^&"]+)[^"]*)"[^>]*>([\s\S]*?)</a>', row)
        if not m:
            continue
        cat = re.search(r'<span class="category_color\d+">([^<]+)</span>', row)
        period = re.search(r'data-label="접수기간">\s*([^<]+)', row)
        notice = re.search(r'data-label="공고일">\s*([^<]+)', row)
        start, end = split_period(period.group(1)) if period else ("", "")
        items.append(
            {
                "source": "kocca",
                "id": m.group(2),
                "title": clean(m.group(3)),
                "field": clean(cat.group(1)) if cat else "",
                "org": "KOCCA",
                "apply_start": start,
                "apply_end": end,
                "reg_date": norm_date(notice.group(1)) if notice else "",
                "url": "https://www.kocca.kr" + htmllib.unescape(m.group(1)),
            }
        )
    return items, bool(items)


def page_smtech(fetch, page):

    status, h = fetch(
        f"https://www.smtech.go.kr/front/ifg/no/notice02_list.do?pageIndex={page}"
    )
    if status != 200:
        raise RuntimeError(f"HTTP {status}")
    items = []
    for row in re.findall(r"<tr>[\s\S]*?</tr>", h):
        m = re.search(r'href="(/front/ifg/no/notice02_detail\.do[^"]*ancmId=([^&"]+)[^"]*)"[^>]*>([\s\S]*?)</a>', row)
        if not m:
            continue
        tds = [clean(re.sub(r"<[^>]+>", " ", td)) for td in re.findall(r"<td[^>]*>([\s\S]*?)</td>", row)]
        period = next((t for t in tds if "~" in t), "")
        start, end = split_period(period) if period else ("", "")
        reg = next((t for t in tds if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t)), "")

        path = re.sub(r";jsessionid=[^?]*", "", htmllib.unescape(m.group(1)))
        items.append(
            {
                "source": "smtech",
                "id": m.group(2),
                "title": clean(m.group(3)),
                "field": tds[1] if len(tds) > 1 else "",
                "org": "SMTECH(중소기업기술정보진흥원)",
                "apply_start": start,
                "apply_end": end,
                "reg_date": reg,
                "url": f"https://www.smtech.go.kr{path}",
            }
        )
    return items, bool(items)


SOURCES = {
    "bizinfo": page_bizinfo,
    "nipa": page_nipa,
    "kocca": page_kocca,
    "smtech": page_smtech,
}


SOURCE_DOMAINS = {
    "bizinfo": ("=www.bizinfo.go.kr", "=bizinfo.go.kr"),
    "nipa": ("=www.nipa.kr", "=nipa.kr"),
    "kocca": ("=www.kocca.kr", "=kocca.kr"),
    "smtech": ("=www.smtech.go.kr", "=smtech.go.kr"),
}


def crawl(source, fetch, max_pages, smoke=False):
    pager = SOURCES[source]
    seen = {}
    error = None
    no_new_streak = 0
    stop_reason = None
    pages_done = 0
    duplicates = 0
    for page in range(1, max_pages + 1):
        try:
            items, has_more = pager(fetch, page)
        except attach_download.ManualEscalation:
            raise
        except Exception as e:
            code = getattr(e, "code", None)
            error = f"page {page}: " + (f"HTTP {code}" if code is not None else str(e))
            stop_reason = "error"
            break


        pages_done = page
        if page == 1 and not items:
            error = "page 1 parsed 0 items — site structure may have changed"
            stop_reason = "error"
            break
        new = [i for i in items if i["id"] not in seen]
        duplicates += len(items) - len(new)
        for i in items:
            seen[i["id"]] = i
        print(
            f"[ir-search] {source} p{page}: {len(items)} parsed, {len(new)} new, total {len(seen)}",
            file=sys.stderr,
        )
        if not has_more or not items:
            stop_reason = "reached-total"
            break
        if not new:

            no_new_streak += 1
            if no_new_streak >= 2:
                stop_reason = "no-new-2pages"
                break
        else:
            no_new_streak = 0
        time.sleep(DELAY)
    if stop_reason is None:
        stop_reason = "page-cap"
        if no_new_streak == 0 and not smoke:


            error = f"page cap reached at p{max_pages} — collection may be INCOMPLETE"
    print(f"[ir-search] {source}: stop reason: {stop_reason}"
          + (f" ({error})" if error else ""), file=sys.stderr)
    stats = {
        "pages_fetched": pages_done,
        "duplicates": duplicates,
        "stop_reason": stop_reason,
    }
    return list(seen.values()), error, stats


def strip_html(text):
    text = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", "", text)
    text = re.sub(r"<[^>]+>", "\n", text)
    text = htmllib.unescape(text)
    return re.sub(r"\n\s*\n+", "\n", text)


ALLOWED_DOMAINS = ("bizinfo.go.kr", "nipa.kr", "kocca.kr", "smtech.go.kr", "k-startup.go.kr")


def host_allowed(url, domains=None):
    import urllib.parse
    if domains is None:
        domains = ALLOWED_DOMAINS
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if parts.scheme != "https":
        return False
    for d in domains:
        if d.startswith("="):
            if host == d[1:]:
                return True
        elif host == d or host.endswith("." + d):
            return True
    return False


BIZINFO_ROBOTS_DISALLOWED = ("/super", "/upload", "/html", "/images", "/agspa",
                             "/error", "/common", "/lib", "/WEB-INF",
                             "/download", "/direct_do")


BIZINFO_START_MARKERS = (r'<div[^>]+class="[^"]*view_cont[^"]*"',
                         r'<div[^>]+id="print_area"')

BIZINFO_END_MARKERS = (r'<div[^>]+id="footer"', r'<footer\b',
                       r'<div[^>]+class="[^"]*footer',
                       r'<div[^>]+class="[^"]*btn_area',
                       r'<div[^>]+class="[^"]*paging',
                       r'목록으로|이전글|다음글')


def extract_body(h, start_markers=BIZINFO_START_MARKERS,
                 end_markers=BIZINFO_END_MARKERS):
    sm = None
    for p in start_markers:
        sm = re.search(p, h)
        if sm:
            break
    seg = h[sm.start():] if sm else h
    ends = [m.start() for p in end_markers for m in [re.search(p, seg)] if m]
    if ends:
        seg = seg[:min(ends)]
    return strip_html(seg)


def parse_bizinfo_attachments(h):
    attach = [htmllib.unescape(u) for u in
              re.findall(r'href="(/cmm/fms/[^"]+|/uploads/[^"]+)"', h)]
    seen = []
    for a in attach:
        if a not in seen:
            seen.append(a)
    return [{"url": "https://www.bizinfo.go.kr" + a,
             "filename": a.rsplit("/", 1)[-1].split("?")[0]} for a in seen]


NIPA_ROBOTS_DISALLOWED = ()


KOCCA_ROBOTS_DISALLOWED = (
    "/kocca/member/", "/kocca/online", "/*/FileDown.do", "/kocca/counsel/",
    "/kocca/bbs/view/userInstRegPage.do", "/kocca/bbs/view/regContent.do",
    "/story/requestResult/", "/story/request/", "/curoms/", "/gamehubpms/",
    "/ourcharacter/", "/bestgame/", "/seriousgame/", "/gameguide/",
    "/broadcastdb.", "/cop/", "/portal/", "/kocca/searchList.do",
    "/kocca/*/list.do", "/kocca/bbs/list/*.do",
)


SMTECH_ROBOTS_DISALLOWED = (
    "/SBA/SA/SbjtAppl_selectSbjtApplList.do",
    "/SBA/SA/HealthMngSbjtRcpt_selectSbjtApplPrg.do",
    "/SBA/ETC/EtcSbjtAppl_forwardEtcSbjtApplList.do",
    "/SBA/ETC/RechSbjtAppl_forwardRechSbjtApplList.do?RECH_ANCM_ID=S20131",
    "/SBA/ETC/RechSbjtAppl_forwardRechSbjtApplList.do?RECH_ANCM_ID=S20132",
    "/SBA/SA/SbjtAppl_selectSbjtPtcpList.do?gMenu=SBA",
    "/SBA/SA/SA_SbjtMbrSprtAncmList.do", "/SBA/SA/SA_SbjtNseeTdpList.do",
    "/sba/ee/ElecEvalSbjtLst.do", "/sba/se/OnlineEval.do",
    "/sba/se/SvorgnSelfEval.do",
    "/SBA/RE/PosnRechEqpm_getPosnRechEqpmMain.do",
    "/SBA/RE/RechEqpmRead_getRechEqpmRead.do",
    "/SBA/RE/BexpPayReq_viewBexpPayReq.do",
    "/SBA/RE/RechEqpmUseSituSv_viewRechEqpmUseSitu.do",
    "/SBA/RE/RechEqpmRevSv_viewRechEqpmRev.do",
    "/SBA/RE/PtcpReqListSv_viewPtcpReqList.do",
    "/SBA/RE/RechEqpmMentor_viewMentorList.do",
    "/SBA/RE/RechEqpmMentorAns_viewMentoringList.do",
    "/SBA/RE/VchrReqSitu_viewVchrReqSitu.do",
    "/SBA/RE/RechEqpmRev_viewRechEqpmRev.do",
    "/SBA/RE/RechEqpmUseSitu_viewRechEqpmUseSitu.do",
    "/SBA/RE/OftnUseEqpm_viewOftnUseEqpm.do",
    "/SBA/RE/PtcpReqList_viewPtcpReqList.do",
    "/SBA/RE/PtcpObjtSbjt_selectPtcpObjtSbjt.do",
    "/SBA/RE/RechEqpmMentoring_viewMentoringList.do",
    "/SBA/EA/AgreAppl_selectAgreWrtSbjt.do",
    "/SBA/EA/StepAgreAppl_selectAgreWrtSbjt.do",
    "/SBA/EA/AgreChng_selectAgreChngObjtSbjt.do",
    "/SBA/EA/ChrgrChng_selectChrgrChngSbjtLst.do",
    "/SBA/EA/MngAdmn_viewMngAdmn.do", "/SBA/EA/AgreRead_selectAgreRead.do",
    "/SBA/RR/PrgrtRptpLst_getPrgrtRptLst.do",
    "/SBA/RR/StepRptpLst_getStepRptLst.do",
    "/SBA/RR/LastRptpLst_getLastRptLst.do",
    "/SBA/RR/MngRsltRptp_viewMngRsltRptp.do",
    "/SBA/RN/RechNoteList_viewRechNoteList.do",
    "/SBA/FA/RechMtrsEstmAdmn.do", "/SBA/FA/KldgPrgtAdmn.do",
    "/SBA/FA/SbjtThesAdmn.do", "/sba/sc/SmbaSancAct.do",
    "/sba/sc/OgovdSancAct.do",
    "/SBA/DR/DemResearch_forwardDemResearchApplMain.do",
    "/SBA/DR/DemResearch_forwardDemResearchApplTeclMain.do",
    "/main/bankLoginGW.do", "/main/bankFrame.do",
    "/OSA/BR/BR_RtrtGuid.do", "/OSA/BR/BR_RtrtSituRead.do",
    "/OSA/BR/BR_PntRtrt.do", "/OSA/BR/BR_CardRtrt.do",
    "/OSA/BR/BR_CardCanRtrt.do", "/OSA/BR/BR_StaxRtrt.do",
    "/OSA/BR/BR_TrstDvlpRtrt.do", "/OSA/PS/PS_PaymPlanRead.do",
    "/OSA/PS/PaymPlanWriteRead.do", "/OSA/OS/OS_CommEvdn.do",
    "/OSA/OS/OS_ExecBrdnRead.do", "/OSA/OS/OS_SetlRpt.do",
    "/OSA/OS/OS_SetlRslt.do", "/csg/qn/qna_list.do",
    "/csg/hi/confirmationInfo.do", "/csg/hi/confirmation.do",
    "/gpin/gPinAuthRequest.do", "/front/nmbi/", "/nmbi/",
    "/csg/cr/crn_list.do", "/csg/id/insusDclr.do",
    "/csg/id/insusDclr_safDclr.do",
)


ATTACH_HOSTS = {
    "bizinfo": ("=www.bizinfo.go.kr", "=bizinfo.go.kr"),
    "nipa": ("=www.nipa.kr", "=nipa.kr"),
    "kocca": ("=www.kocca.kr",),
    "smtech": ("=www.smtech.go.kr", "=smtech.go.kr"),
}


ATTACH_ROBOTS = {
    "bizinfo": BIZINFO_ROBOTS_DISALLOWED,
    "nipa": NIPA_ROBOTS_DISALLOWED,
    "kocca": KOCCA_ROBOTS_DISALLOWED,
    "smtech": SMTECH_ROBOTS_DISALLOWED,
}
ATTACH_ID_PATTERNS = {
    "bizinfo": r"pblancId=(PBLN_\d+)",
    "nipa": r"/home/2-2/(\d+)",
    "kocca": r"intcNo=([A-Za-z0-9]+)",
    "smtech": r"ancmId=([A-Za-z0-9]+)",
}

BODY_MARKERS = {
    "bizinfo": (BIZINFO_START_MARKERS, BIZINFO_END_MARKERS),
    "nipa": ((r'<div[^>]+class="[^"]*tbWrap[^"]*gonggo[^"]*"',
              r'<div[^>]+class="[^"]*hwp_editor_board_content[^"]*"'),
             (r'<footer\b', r'<div[^>]+id="footer"')),
    "kocca": ((r'<div[^>]+id="contents_body"',),
              (r'<footer\b', r'<div[^>]+id="footer"')),
    "smtech": ((r'<div[^>]+id="subcontent"',),
               (r'<div[^>]+id="footer"', r'<footer\b')),
}


def parse_nipa_attachments(h):
    out, seen = [], set()
    for m in re.finditer(r'href="(/comm/getFile\?[^"]+)"[^>]*>([\s\S]*?)</a>', h):
        url = "https://www.nipa.kr" + htmllib.unescape(m.group(1))
        if url in seen:
            continue
        seen.add(url)
        name = clean(re.sub(r"<[^>]+>", " ",
                            re.sub(r"\(파일크기[\s\S]*$", "", m.group(2))))
        out.append({"url": url, "filename": name or None})
    return out


def parse_smtech_attachments(h):
    out, seen = [], set()
    for m in re.finditer(
            r"<a[^>]*cfn_AtchFileDownload\('([0-9A-Fa-f]+)'\s*,\s*'([^']*)'"
            r"[^>]*>([\s\S]*?)</a>", h):
        fid, ctx = m.group(1), m.group(2) or "/front"
        url = f"https://www.smtech.go.kr{ctx}/comn/AtchFileDownload.do?atchFileId={fid}"
        if url in seen:
            continue
        seen.add(url)
        name = clean(re.sub(r"<[^>]+>", " ", m.group(3)))
        out.append({"url": url, "filename": name or None})
    return out


def fetch_kocca_popup(purl):
    import urllib.error
    try:
        with attach_download.open_validated(
                purl, ATTACH_HOSTS["kocca"], timeout=30,
                robots_disallowed=KOCCA_ROBOTS_DISALLOWED) as r:
            status = getattr(r, "status", None) or 200
            return status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise attach_download.ManualEscalation(
                f"kocca 파일팝업 HTTP {e.code}") from e
        raise


def _kocca_popup_looks_valid(ph):
    return "해당자료가 존재하지 않습니다" in ph


def parse_kocca_attachments(h, popup_fetch=None):
    if popup_fetch is None:
        popup_fetch = fetch_kocca_popup
    out, seen = [], set()
    for intc in dict.fromkeys(re.findall(r"openNoticeFileList1\('([^']+)'\)", h)):
        purl = ("https://www.kocca.kr/kocca/noticeFilePop.do?intcNo="
                + urllib_quote(intc))
        try:
            status, ph = popup_fetch(purl)
            if status != 200:
                raise RuntimeError(f"HTTP {status}")
        except attach_download.ManualEscalation:
            raise
        except Exception as e:
            out.append({"url": purl, "filename": None,
                        "download_status": "failed",
                        "download_reason": f"popup fetch failed: {e}"})
            print(f"WARNING [ir-search] kocca 파일팝업 실패 — 첨부 미확인, "
                  f"partial로 강등: {purl[:70]}: {e}", file=sys.stderr)
            time.sleep(DELAY)
            continue
        rows = list(re.finditer(
            r"<a[^>]*fn_fileDownload\('([^']+)'\s*,\s*'?(\d+)'?\)"
            r"[^>]*>([\s\S]*?)</a>", ph))
        if not rows and not _kocca_popup_looks_valid(ph):


            out.append({"url": purl, "filename": None,
                        "download_status": "failed",
                        "download_reason": "popup parsed 0 rows and expected "
                                           "structure markers missing — "
                                           "차단/개편 의심 (fail-closed)"})
            print(f"WARNING [ir-search] kocca 파일팝업 구조 미확인(행 0건) — "
                  f"첨부 미확인, partial로 강등: {purl[:70]}", file=sys.stderr)
            time.sleep(DELAY)
            continue
        for m in rows:
            url = ("https://www.kocca.kr/kocca/noticeFileDown.do?intcNo="
                   f"{urllib_quote(m.group(1))}&seqNo={m.group(2)}")
            if url in seen:
                continue
            seen.add(url)
            out.append({"url": url,
                        "filename": clean(re.sub(r"<[^>]+>", " ", m.group(3)))
                        or None})
        time.sleep(DELAY)
    for pid in dict.fromkeys(re.findall(r"openNoticeFileList2\('([^']+)'\)", h)):
        url = ("https://pms.kocca.kr/pblanc/pblancPopupViewPage.do?pblancId="
               + urllib_quote(pid))
        if url in seen:
            continue
        seen.add(url)
        out.append({"url": url, "filename": None,
                    "download_status": "skipped_unverified",
                    "download_reason": "pms.kocca.kr 팝업 — 다운로드 계약 미확정 "
                                       "(링크만 기록)"})
    return out


def urllib_quote(s):
    import urllib.parse
    return urllib.parse.quote(str(s), safe="")


def collect_attachments(source, h):
    if source == "bizinfo":
        return parse_bizinfo_attachments(h)
    if source == "nipa":
        return parse_nipa_attachments(h)
    if source == "smtech":
        return parse_smtech_attachments(h)
    if source == "kocca":


        return parse_kocca_attachments(h)
    return []


def source_of_url(url):
    for name, domains in SOURCE_DOMAINS.items():
        if host_allowed(url, domains):
            return name
    return None


def make_detail_fetcher():
    fetchers = {}
    shown = [False]

    def get(source):
        if source not in fetchers:
            if source is None:
                f, backend = make_fetcher()
            else:
                f, backend = make_fetcher(ATTACH_HOSTS[source],
                                          ATTACH_ROBOTS[source])
            if not shown[0]:
                print(f"[ir-search] fetch backend: {backend}", file=sys.stderr)
                if backend == "urllib":
                    print("[ir-search] tip: pip install 'curl_cffi>=0.15' "
                          "if requests get blocked", file=sys.stderr)
                shown[0] = True
            fetchers[source] = f
        return fetchers[source]

    def fetch(url, data=None):
        return get(source_of_url(url))(url, data)

    return fetch


def merge_detail(jsonl_path, source, rec_id, content_hash, attachments, complete,
                 hash_version):
    import json as _json
    tmp = jsonl_path + ".tmp"
    found = False
    with open(jsonl_path, encoding="utf-8") as src, \
            open(tmp, "w", encoding="utf-8") as dst:
        for line in src:
            if not line.strip():
                continue
            r = _json.loads(line)
            if r.get("source") == source and str(r.get("id")) == str(rec_id):
                r["content_hash"] = content_hash
                if content_hash is not None:
                    r["hash_version"] = hash_version
                else:
                    r.pop("hash_version", None)
                r["attachments"] = attachments
                r["attachments_complete"] = complete
                found = True
            dst.write(_json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(tmp, jsonl_path)
    return found


def cmd_detail(fetch, urls, outdir, download_dir=None, merge_into=None):
    import hashlib
    import json as _json
    import os

    os.makedirs(outdir, exist_ok=True)
    results = []
    for url in urls:
        if not host_allowed(url):
            results.append((url, "FAIL non-source host"))
            print(f"[ir-search] skip non-source url: {url[:60]}", file=sys.stderr)
            continue
        try:
            status, h = fetch(url)
            if status in (401, 403):


                results.append((url, f"FAIL MANUAL HTTP {status} — 차단 신호"))
                print(f"MANUAL [ir-search] {url[:60]}: HTTP {status} 차단 — "
                      "우회하지 않고 수동 확인", file=sys.stderr)
                continue
            if status != 200:
                results.append((url, f"FAIL HTTP {status}"))
                print(f"[ir-search] {url[:60]}: HTTP {status}", file=sys.stderr)
                continue
            if looks_blocked(h):


                results.append((url, "FAIL MANUAL 200 위장 차단(CAPTCHA/접근거부)"))
                print(f"MANUAL [ir-search] {url[:60]}: 200 위장 차단 감지 — "
                      "우회하지 않고 수동 확인", file=sys.stderr)
                continue
            digest8 = hashlib.sha1(url.encode("utf-8")).hexdigest()[:8]
            name = re.sub(r"\W+", "_", url.split("://", 1)[1])[:80]
            path = f"{outdir}/{name}_{digest8}.txt"

            source = source_of_url(url)
            if (download_dir or merge_into) and source is None:
                print("[ir-search] NOTE: 이 소스는 첨부 다운로드/병합 미지원 "
                      "(K-Startup은 kstartup_crawl.py detail --download-dir) — "
                      f"본문만 저장: {url[:60]}", file=sys.stderr)

            if source is not None and (download_dir or merge_into):
                m = re.search(ATTACH_ID_PATTERNS[source], url)
                rec_id = m.group(1) if m else None
                manual = None
                try:
                    attachments = collect_attachments(source, h)
                except attach_download.ManualEscalation as e:


                    manual = e
                    attachments = [{"url": url, "filename": None,
                                    "download_status": "failed",
                                    "download_reason": f"manual: {e}"}]
                start_markers, end_markers = BODY_MARKERS[source]
                text = extract_body(h, start_markers, end_markers)
                content_hash = hashlib.sha256(text.encode()).hexdigest()
                hash_version = attach_download.HASH_VERSION_BODY
                complete = not attachments
                if download_dir and attachments and manual is None:
                    try:
                        attach_hashes = attach_download.process_attachments(
                            attachments, download_dir, DELAY,
                            ATTACH_HOSTS[source], ATTACH_ROBOTS[source],
                            subdir=rec_id or digest8)
                    except attach_download.ManualEscalation as e:


                        manual = e
                        for f in attachments:
                            if "download_status" not in f:
                                f["download_status"] = "failed"
                                f["download_reason"] = f"manual: {e}"
                        complete = False
                    except Exception as e:


                        for f in attachments:
                            if "download_status" not in f:
                                f["download_status"] = "failed"
                                f["download_reason"] = f"error: {e}"
                        complete = False
                        print(f"WARNING [ir-search] 첨부 처리 오류 — v2/incomplete 병합 "
                              f"후 partial: {e}", file=sys.stderr)
                    else:
                        complete = all(f.get("download_status") == "ok"
                                       for f in attachments)
                        if complete:

                            content_hash = attach_download.content_hash_of(
                                text, attach_hashes)
                            hash_version = attach_download.HASH_VERSION_ATTACH


                with open(path, "w", encoding="utf-8") as f:
                    f.write(url + "\n")
                    f.write("CONTENT_HASH: " + content_hash + "\n")
                    f.write(f"HASH_VERSION: {hash_version}\n")
                    f.write("ATTACHMENTS: "
                            + _json.dumps(attachments, ensure_ascii=False) + "\n\n")
                    f.write(text)
                if merge_into:
                    if rec_id and not merge_detail(merge_into, source, rec_id,
                                                   content_hash, attachments,
                                                   complete, hash_version):
                        results.append((url, f"FAIL merge: {rec_id} not in "
                                             f"{merge_into}"))
                        print(f"[ir-search] WARNING: {rec_id} 레코드를 "
                              f"{merge_into}에서 못 찾음", file=sys.stderr)
                        time.sleep(DELAY)
                        continue
                if manual is not None:
                    results.append((url, f"FAIL MANUAL {manual}"))
                    print(f"MANUAL [ir-search] 첨부 401/403 — 우회하지 않고 수동 "
                          f"확인으로 전환 (v2/incomplete 병합 완료): {manual}",
                          file=sys.stderr)
                elif not complete:


                    bad = [f.get("filename") or "?" for f in attachments
                           if f.get("download_status") != "ok"]
                    results.append((url, f"PARTIAL attachments incomplete "
                                         f"({len(bad)}): {', '.join(bad[:5])}"))
                    print(f"WARNING [ir-search] 첨부 {len(bad)}건 실패/생략 — "
                          "hash v2 유지, attachments_complete=false (partial)",
                          file=sys.stderr)
                else:
                    results.append((url, f"OK {path}"))
                print(f"[ir-search] saved: {path}", file=sys.stderr)
            else:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(url + "\n\n" + strip_html(h))
                results.append((url, f"OK {path}"))
                print(f"[ir-search] saved: {path}", file=sys.stderr)
        except attach_download.ManualEscalation as e:
            results.append((url, f"FAIL MANUAL {e}"))
            print(f"MANUAL [ir-search] 첨부 401/403 — 우회하지 않고 수동 확인으로 "
                  f"전환: {e}", file=sys.stderr)
        except Exception as e:
            results.append((url, f"FAIL {e}"))
            print(f"[ir-search] {url[:60]}: error {e}", file=sys.stderr)
        time.sleep(DELAY)
    failures = [r for r in results if r[1].startswith(("FAIL", "PARTIAL"))]
    manuals = [r for r in results if r[1].startswith("FAIL MANUAL")]
    print(
        f"[ir-search] detail summary: {len(results) - len(failures)} ok, "
        f"{len(failures)} failed/partial",
        file=sys.stderr,
    )
    for url, res in results:
        print(f"[ir-search]   {url[:70]}: {res}", file=sys.stderr)
    if manuals:
        sys.exit(3)
    if failures:
        sys.exit(2)


def main():
    ap = argparse.ArgumentParser(
        description="Crawl Korean support-program announcement boards (ir-search)"
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="crawl announcement lists")
    p_list.add_argument("source", choices=[*SOURCES, "all"], help="source to crawl")
    p_list.add_argument("-o", "--output", default="sources.jsonl")
    p_list.add_argument(
        "--max-pages",
        type=int,
        default=30,
        help="page cap per source (bizinfo lists many announcements — "
        "recent pages usually suffice)",
    )
    p_list.add_argument(
        "--smoke",
        action="store_true",
        help="저부하 CI 스모크: page-cap coverage 검증만 완화(page-1 파싱 0건·"
        "네트워크 실패는 그대로 실패). --max-pages 1 과 함께 첫 페이지 계약만 확인",
    )

    p_det = sub.add_parser("detail", help="save detail-page text for given URLs")
    p_det.add_argument("urls", nargs="+", help="announcement detail URLs")
    p_det.add_argument("-o", "--output", default="details")
    p_det.add_argument(
        "--download-dir",
        help="bizinfo/NIPA/KOCCA/SMTECH 첨부를 이 폴더에(공고별 하위 폴더) "
        "다운로드 — 전부 성공 시에만 hash v3 스탬프, 불완전이면 본문 v2 유지 "
        "+ attachments_complete:false + exit 2",
    )
    p_det.add_argument(
        "--merge-into",
        help="목록 jsonl에 content_hash/hash_version/attachments를 병합",
    )

    args = ap.parse_args()

    if args.cmd == "detail":

        fetch = make_detail_fetcher()
        cmd_detail(fetch, args.urls, args.output,
                   download_dir=args.download_dir, merge_into=args.merge_into)
        return

    names = list(SOURCES) if args.source == "all" else [args.source]
    out = []
    failed = {}
    blocked = []
    runs = []
    backend_shown = False
    for name in names:

        raw_fetch, backend = make_fetcher(SOURCE_DOMAINS[name])

        def fetch(url, data=None, _f=raw_fetch):


            status, text = _f(url, data)
            if status == 200 and looks_blocked(text):
                raise attach_download.ManualEscalation("200 위장 차단(CAPTCHA/접근거부)")
            return status, text
        if not backend_shown:
            print(f"[ir-search] fetch backend: {backend}", file=sys.stderr)
            if backend == "urllib":
                print(
                    "[ir-search] tip: pip install 'curl_cffi>=0.15' if requests get blocked",
                    file=sys.stderr,
                )
            backend_shown = True
        try:
            items, error, stats = crawl(name, fetch, args.max_pages, smoke=args.smoke)
        except attach_download.ManualEscalation as e:

            items, error = [], f"MANUAL {e}"
            stats = {"pages_fetched": 0, "duplicates": 0, "stop_reason": "blocked"}
            blocked.append(name)
        except Exception as e:
            items, error = [], str(e)
            stats = {"pages_fetched": 0, "duplicates": 0, "stop_reason": "error"}
        out.extend(items)
        if error:
            failed[name] = error
        is_blocked = name in blocked
        runs.append(make_run(
            name,
            "manual" if is_blocked else ("partial" if error else "ok"),
            3 if is_blocked else (2 if error else 0),
            pages_fetched=stats["pages_fetched"],
            collected=len(items),
            stop_reason=stats["stop_reason"],
            errors=[error] if error else [],
            duplicates=stats["duplicates"],
        ))
        time.sleep(DELAY)
    with open(args.output, "w", encoding="utf-8") as f:
        for i in out:
            f.write(json.dumps(i, ensure_ascii=False) + "\n")
    print(f"[ir-search] saved: {args.output} ({len(out)} items)", file=sys.stderr)
    manifest_path = update_manifest(args.output, runs)
    print(f"[ir-search] manifest: {manifest_path}", file=sys.stderr)
    if failed:
        detail = "; ".join(f"{k}: {v}" for k, v in failed.items())
        print(f"FAILED sources: {detail}", file=sys.stderr)
        if blocked:

            print(f"MANUAL [ir-search] 차단 신호 소스: {', '.join(blocked)} — "
                  "우회하지 않고 수동 확인으로 전환", file=sys.stderr)
            sys.exit(3)
        print(
            "WARNING: coverage INCOMPLETE — treat this run as partial (exit 2)",
            file=sys.stderr,
        )
        sys.exit(2)


if __name__ == "__main__":
    main()
