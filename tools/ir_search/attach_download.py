#!/usr/bin/env python3
import hashlib
import html
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

MAX_REDIRECTS = 5
_REDIRECT_CODES = (301, 302, 303, 307, 308)
MAX_ATTACH_BYTES = 50 * 1024 * 1024
HASH_VERSION_BODY = 2
HASH_VERSION_ATTACH = 3
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15")


class ManualEscalation(RuntimeError):
    pass


class RedirectBlocked(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect())


def _urlopen(req, timeout):
    return _opener.open(req, timeout=timeout)


def host_allowed(url, allowed_hosts):
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    if parts.scheme != "https":
        return False
    host = (parts.hostname or "").lower().rstrip(".")
    for a in allowed_hosts:
        if a.startswith("="):
            if host == a[1:]:
                return True
        elif host == a or host.endswith("." + a):
            return True
    return False


def open_validated(url, allowed_hosts, timeout, robots_disallowed=()):
    if not host_allowed(url, allowed_hosts):
        raise RedirectBlocked(f"URL host/scheme 불허: {url[:80]}")
    if not robots_allowed(url, robots_disallowed):
        raise RedirectBlocked(f"robots 불허 경로 — 요청 차단: {url[:80]}")
    for _ in range(MAX_REDIRECTS + 1):
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        try:
            return _urlopen(req, timeout)
        except urllib.error.HTTPError as e:
            if e.code not in _REDIRECT_CODES:
                raise
            loc = e.headers.get("Location") if e.headers else None


            if getattr(e, "fp", None) is not None:
                e.close()
            if not loc:
                raise RedirectBlocked(f"리다이렉트 Location 없음: {url[:80]}")
            nxt = urllib.parse.urljoin(url, loc)
            if not host_allowed(nxt, allowed_hosts):
                raise RedirectBlocked(f"리다이렉트 대상 불허 — 요청 차단: {nxt[:80]}")
            if not robots_allowed(nxt, robots_disallowed):
                raise RedirectBlocked(
                    f"리다이렉트 대상이 robots 불허 경로 — 요청 차단: {nxt[:80]}")
            url = nxt
    raise RedirectBlocked(f"리다이렉트 {MAX_REDIRECTS}홉 초과: {url[:80]}")


def content_hash_of(body_text, attachment_hashes):
    payload = body_text + "\n" + "\n".join(sorted(attachment_hashes))
    return hashlib.sha256(payload.encode()).hexdigest()


def safe_filename(name, idx):
    base = re.sub(r"[^\w.\-가-힣()\[\] ]", "_",
                  (name or "").replace("\\", "/").rsplit("/", 1)[-1])
    return f"{idx:02d}_{base[:120]}" if base else f"{idx:02d}_attach"


_BLOCK_MARKERS = (
    "captcha", "recaptcha", "verify you are human", "are you a robot",
    "access denied", "forbidden", "접근이 제한", "접근이 차단", "비정상적인 접근",
    "자동입력 방지", "로봇이 아닙", "일시적으로 차단",
)


def looks_blocked(html):
    low = (html or "")[:4000].lower()
    return any(m in low for m in _BLOCK_MARKERS)


def _looks_like_html_error(first_bytes, content_type, filename):
    name = (filename or "").lower()
    if name.endswith((".html", ".htm", ".xhtml", ".xml", ".svg", ".xsl")):
        return False
    head = first_bytes[:512]
    if head[:3] == b"\xef\xbb\xbf":
        head = head[3:]
    return head.lstrip()[:1] == b"<"


_MAX_UNQUOTE = 5
_MAX_UNESCAPE = 5


def _robots_path_match(path, pattern):
    if "*" not in pattern and not pattern.endswith("$"):
        return path.startswith(pattern)
    anchored = pattern.endswith("$")
    if anchored:
        pattern = pattern[:-1]
    regex = "".join(".*" if ch == "*" else re.escape(ch) for ch in pattern)
    return re.match(regex + ("$" if anchored else ""), path) is not None


def robots_allowed(url, disallowed_prefixes):
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return False
    target = parts.path + (("?" + parts.query) if parts.query else "")
    candidates = []
    cur = target
    for _ in range(_MAX_UNQUOTE + 1):


        if re.search(r"%(?![0-9A-Fa-f]{2})", cur):
            return False
        candidates.append(cur)
        try:


            nxt = urllib.parse.unquote(cur, errors="strict")
        except (ValueError, UnicodeDecodeError):
            return False
        if nxt == cur:
            break
        cur = nxt
    else:
        return False
    for c in list(candidates):


        p_, sep, q_ = c.partition("?")
        n = os.path.normpath(p_) + sep + q_
        candidates.extend([n, re.sub(r"^/+", "/", c), re.sub(r"^/+", "/", n)])
    return not any(_robots_path_match(c, p)
                   for c in candidates for p in disallowed_prefixes)


def _unescape_fixed_point(s):
    for _ in range(_MAX_UNESCAPE):
        un = html.unescape(s)
        if un == s:
            return s
        s = un
    return s


def filename_from_content_disposition(cd_header):
    if not cd_header:
        return None
    m = re.search(r"filename\*\s*=\s*([^;]+)", cd_header, re.IGNORECASE)
    if m:
        parts = m.group(1).strip().split("'", 2)
        if len(parts) == 3:
            charset, _lang, enc = parts
            try:
                return urllib.parse.unquote(
                    enc, encoding=charset or "utf-8", errors="strict")
            except (LookupError, UnicodeDecodeError, ValueError):
                pass
    m = re.search(r'filename\s*=\s*"([^"]*)"', cd_header, re.IGNORECASE)
    if m:
        return m.group(1)
    m = re.search(r"filename\s*=\s*(.+)$", cd_header, re.IGNORECASE)
    if not m:
        return None

    return _unescape_fixed_point(m.group(1)).split(";", 1)[0].strip() or None


def _has_mojibake_run(raw):
    run = 0
    for b in raw:
        if b >= 0x80:
            run += 1
            if run >= 2:
                return True
        else:
            run = 0
    return False


def recover_filename(cd_name):
    if not cd_name:
        return cd_name
    try:
        raw = cd_name.encode("latin-1")
    except UnicodeEncodeError:
        raw = None
    if raw is not None and _has_mojibake_run(raw):
        try:
            cd_name = raw.decode("utf-8")
        except UnicodeDecodeError:
            try:
                cd_name = raw.decode("cp949")
            except UnicodeDecodeError:
                pass
    cd_name = _unescape_fixed_point(cd_name)
    if "%" in cd_name:
        cd_name = urllib.parse.unquote(cd_name)
    return cd_name


def download_attachment(url, dirpath, fallback_name, idx, allowed_hosts,
                        robots_disallowed=()):
    if not host_allowed(url, allowed_hosts):
        raise RuntimeError(f"첨부 URL host/scheme 불허: {url[:80]}")
    dirpath = str(pathlib.Path(dirpath).resolve())
    path = None
    tmp = None
    try:
        with open_validated(url, allowed_hosts, timeout=60,
                            robots_disallowed=robots_disallowed) as r:

            final = r.geturl() if hasattr(r, "geturl") else url
            if not host_allowed(final, allowed_hosts):
                raise RuntimeError(f"리다이렉트 최종 URL host 불허: {final[:80]}")
            length = r.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > MAX_ATTACH_BYTES:
                raise RuntimeError(f"첨부 Content-Length가 상한 초과: {length}")


            raw_name = filename_from_content_disposition(
                r.headers.get("Content-Disposition"))
            if raw_name is None:
                raw_name = r.headers.get_filename()
            ctype = (r.headers.get("Content-Type") or "").lower()
            cd_name = recover_filename(raw_name)
            fname = safe_filename(cd_name or fallback_name, idx)
            path = (pathlib.Path(dirpath) / fname).resolve()
            if os.path.commonpath([str(path), dirpath]) != dirpath \
                    or path.is_symlink():
                raise RuntimeError("path_escape_blocked")


            tmp_path = path.with_name(f".part-{os.getpid()}-{idx}-{path.name}"[:200])
            nofollow = getattr(os, "O_NOFOLLOW", 0)
            try:
                fd = os.open(tmp_path,
                             os.O_CREAT | os.O_EXCL | os.O_WRONLY | nofollow, 0o644)
            except FileExistsError:
                raise RuntimeError(f"tmp_preexists_blocked: {tmp_path.name}") from None
            tmp = tmp_path
            read = 0
            first = b""
            with os.fdopen(fd, "wb") as fh:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    if not first:
                        first = chunk[:512]
                    read += len(chunk)
                    if read > MAX_ATTACH_BYTES:
                        raise RuntimeError(
                            f"첨부가 {MAX_ATTACH_BYTES // (1 << 20)}MB 상한 초과")
                    fh.write(chunk)


            if _looks_like_html_error(first, ctype, path.name):
                raise RuntimeError("soft_block_html — 첨부가 아닌 HTML 오류/차단 페이지")
            os.replace(tmp, path)
            tmp = None
            return path
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ManualEscalation(f"첨부 다운로드 HTTP {e.code}") from e
        raise
    except (RuntimeError, OSError):
        if tmp is not None:
            tmp.unlink(missing_ok=True)
        raise


def safe_subdir(name):
    return re.sub(r"[^\w.\-가-힣]", "_", str(name))[:80] or "_"


def process_attachments(attachments, download_dir, delay, allowed_hosts,
                        robots_disallowed_prefixes, tag="ir-search",
                        subdir=None):
    base = pathlib.Path(download_dir).resolve()
    d = base
    if subdir is not None:
        d = base / safe_subdir(subdir)


        if d.is_symlink():
            raise RuntimeError(f"subdir_symlink_blocked: {d.name}")
    d.mkdir(parents=True, exist_ok=True)
    real_d = pathlib.Path(os.path.realpath(d))
    real_base = pathlib.Path(os.path.realpath(base))
    if real_d != real_base and \
            os.path.commonpath([str(real_d), str(real_base)]) != str(real_base):
        raise RuntimeError(f"subdir_escape_blocked: {d}")
    d = real_d
    attach_hashes = []
    for idx, f in enumerate(attachments):
        if f.get("download_status"):


            continue
        if not robots_allowed(f["url"], robots_disallowed_prefixes):
            f["download_status"] = "skipped_robots"
            print(f"[{tag}] robots 불허 경로 — 다운로드 생략(링크만): "
                  f"{f['url'][:80]}", file=sys.stderr)
            continue
        time.sleep(delay)
        try:
            path = download_attachment(f["url"], d, f.get("filename"), idx,
                                       allowed_hosts,
                                       robots_disallowed=robots_disallowed_prefixes)
        except ManualEscalation:
            raise
        except RedirectBlocked as e:
            f["download_status"] = "blocked_redirect"
            f["download_reason"] = str(e)
            print(f"WARNING [{tag}] attachment {f.get('filename') or '?'}: "
                  f"리다이렉트 차단 — {e}", file=sys.stderr)
            continue
        except (urllib.error.URLError, urllib.error.HTTPError,
                RuntimeError, OSError, TimeoutError) as e:
            f["download_status"] = "failed"
            f["download_reason"] = str(e)
            print(f"WARNING [{tag}] attachment {f.get('filename') or '?'}: {e}",
                  file=sys.stderr)
            continue
        f["local_path"] = str(path)
        f["filename"] = path.name
        f["download_status"] = "ok"
        f["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        attach_hashes.append(f["sha256"])
    return attach_hashes
