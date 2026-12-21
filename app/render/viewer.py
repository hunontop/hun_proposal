# -*- coding: utf-8 -*-
"""검토·발표 표면 공용 뷰어 (W32 마찰35 → 2026-08-02 deck-stage 채택).

**왜 있나**: 같은 run이 사람에게 내미는 검토 표면이 둘인데(정본 `deck.html` = htmlgen,
이미지 장표 `deck.images.html` = imagedeck compose) 뷰어 기능이 서로 달랐다 — deck.html에는
키보드 페이지 넘김이 있는데 deck.images.html에는 0건이었고, 후자는 `width:1920px` 고정이라
전체화면에서도 장이 화면을 넘쳐 사람이 브라우저 축소로 우회해야 정독할 수 있었다.
이미지 장표 승인 관문의 **공식 검토물**이라 이 불편이 곧 공정 마찰이다.

**계약**: 뷰어 동작은 여기 한 곳에만 둔다(이중 구현 방지). 두 표면의 화면 모델이 달라
쓰는 부품이 다를 뿐이다:
  · `deck.html` = 뷰포트 단위(100vw/100vh) 슬라이드 → 맞춤 불필요, `NAV_JS`만.
  · `deck.images.html` = 고정 px 슬라이드(PNG 계약이라 px를 줄일 수 없다) → `<deck-stage>`
    (맞춤 축소 + 화면 단위 페이징 + 두 창 동기화). 덱 실물·pptx는 건드리지 않는다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# deck.html 전용(이 파일의 .navhint CSS는 htmlgen 본문 CSS에 이미 있다 — 바이트 불변 유지를 위해
# 문자열을 한 글자도 바꾸지 않는다).
NAV_JS = """
<div class="navhint">← → 이동 · 현재 슬라이드 자동 스냅</div>
<script>
  const slides = [...document.querySelectorAll('.slide')];
  let i = 0;
  function go(d){ i = Math.max(0, Math.min(slides.length-1, i+d)); slides[i].scrollIntoView({behavior:'smooth'}); }
  addEventListener('keydown', e => {
    if (['ArrowRight','ArrowDown','PageDown',' '].includes(e.key)){ e.preventDefault(); go(1); }
    if (['ArrowLeft','ArrowUp','PageUp'].includes(e.key)){ e.preventDefault(); go(-1); }
  });
</script>
"""


# ---------------------------------------------------------------------------
# 고정 px 검토·발표 표면 = <deck-stage> 웹 컴포넌트 (2026-08-02 사용자 채택)
# ---------------------------------------------------------------------------
# 종전에는 여기 `zoom` 한 줄짜리 자체 구현이 있었다(마찰35 최소 수리). 화면 맞춤은 됐지만
# **스크롤 문서**라 장 단위로 딱 넘어가지 않았다. 사용자 자산에 이미 검증된 컴포넌트가 있어
# 그대로 채택한다 — 원본은 app/render/vendor/(수정 금지, 반입 경위는 그쪽 README).
#
# 무서버 실증(2026-08-02, file://): 컴포넌트 등록 · transform:scale 화면 맞춤(레터박스) ·
# 화살표/End 키 페이징(활성 장만 visible) · **두 창 동기화**(BroadcastChannel·localStorage 양쪽
# 수신 확인). 즉 이 표면에 서버가 필요 없다 — 파일을 더블클릭해서 연다.

_VENDOR = Path(__file__).resolve().parent / "vendor" / "deck-stage.js"
_script_cache: "str | None" = None

# ⚠️ 인라인 필수 처리: 원본 주석(61행)에 닫는 script 토큰이 있다. HTML 파서는 JS 주석을 모르므로
# 그대로 넣으면 스크립트가 거기서 끊겨 **조용히** 깨진다(실제로 한 번 밟았다).
_CLOSE_TOKEN = "</" + "script"
_CLOSE_ESCAPED = "<\\/" + "script"


def deck_stage_script() -> str:
    """벤더 컴포넌트를 인라인 가능한 형태로 반환(캐시). 파일이 없으면 빈 문자열(우아 강등)."""
    global _script_cache
    if _script_cache is None:
        try:
            raw = _VENDOR.read_text(encoding="utf-8")
        except OSError:
            _script_cache = ""
        else:
            _script_cache = raw.replace(_CLOSE_TOKEN, _CLOSE_ESCAPED)
    return _script_cache


# 두 창 동기화 — 강사 창이 보내고 전면 창이 따라간다. 원본 호스트 앱의 배선을 같은 문법으로
# 옮기되 **채널을 이중화**했다: BroadcastChannel이 주, localStorage 이벤트가 폴백이다
# (file://에서 둘 다 전달됨을 실측 — 브라우저 편차 보험). 단, 어느 쪽이든 **같은 브라우저**
# 안에서만 오간다. 서로 다른 브라우저 둘을 잇는 것은 원리상 불가능하고 서버가 필요하다.
#
# **역할은 런타임 상태다(2026-08-09 개정)**. 종전에는 `?present`/`?clean`을 읽고 끝이었는데,
# 그러면 역할을 바꾸는 유일한 방법이 "쿼리 붙은 주소로 이동"이 된다. 그게 **서버 전제**다 —
# `file://`에서 `location.search`/`location.href` 대입이 통하지 않는 경우를 실측했다(주소가
# 그대로였다). 그래서 ⓐ쿼리는 **입구 힌트**로만 쓰고 ⓑ진짜 전환은 `window.__deck.setRole()`
# 이라는 **주소 이동 없는 런타임 API**로 한다. ⓒ새 창에는 `assign`(BroadcastChannel 방송)으로
# 역할을 건넨다 — 쿼리가 지워져도, 주소 이동이 막혀도 전달된다.
# 파라미터도 없고 아무도 setRole을 부르지 않으면 종전과 동일한 검토 모드다(변화 0).
_SYNC_JS = """
<script>
(function () {
  // 채널은 **덱 파일마다** 나뉜다. 하나로 두면 브라우저에 열린 다른 덱의 강사 창이
  // 새로 연 창을 "너는 전면"이라고 가로채고(실측), 장 넘김까지 남의 덱을 따라간다.
  // 원본 운영 코드도 덱마다 다른 채널 이름을 썼다(deck-sync-mgmt 등) - 같은 이유다.
  var KEY = 'deck-sync-' + (function (p) {
    var h = 0;
    for (var i = 0; i < p.length; i++) { h = (h * 31 + p.charCodeAt(i)) | 0; }
    return (h >>> 0).toString(36);
  })(decodeURIComponent(location.pathname || ''));
  var P = new URLSearchParams(location.search);
  var api = window.__deck = window.__deck || {};
  var bc = null;
  try { bc = new BroadcastChannel(KEY); } catch (e) {}
  var role = null;          // null(검토) | 'present'(강사) | 'clean'(전면)
  var wired = false;        // slidechange 송신 배선은 한 번만
  var timer = null;
  var subs = [];

  function ds() { return document.querySelector('deck-stage'); }
  function emit(ev, val) { subs.forEach(function (f) { try { f(ev, val); } catch (e) {} }); }
  function recv(i) { var d = ds(); if (d && typeof i === 'number' && d._go) d._go(i, 'sync'); }
  function send(i) {
    if (role !== 'present') return;
    var msg = { i: i, t: Date.now() };
    if (bc) { try { bc.postMessage(msg); } catch (e) {} }
    try { localStorage.setItem(KEY, JSON.stringify(msg)); } catch (e) {}
  }

  if (bc) bc.onmessage = function (e) {
    var d = e.data || {};
    // 갓 열린 창이 "나 뭐야?"(ask)라고 물으면 강사 창이 "너는 전면"이라고 답한다.
    // 큰 덱은 로딩이 길어 방송(assign)이 먼저 끝나 버릴 수 있어서 반대 방향도 둔다.
    if (d.ask) { if (role === 'present') api.assign('clean', 2000); return; }
    if (d.assign) { emit('assign', d.assign); return; }
    if (role === 'clean') recv(d.i);
  };
  addEventListener('storage', function (e) {
    if (e.key !== KEY || !e.newValue || role !== 'clean') return;
    try { recv(JSON.parse(e.newValue).i); } catch (err) {}
  });

  function apply() {
    var d = ds();
    if (!d) { return setTimeout(apply, 100); }
    if (role === 'clean') d.setAttribute('no-rail', '');
    else d.removeAttribute('no-rail');
    if (!wired) {
      wired = true;
      d.addEventListener('slidechange', function (e) {
        send((e.detail && typeof e.detail.index === 'number') ? e.detail.index : (d._index || 0));
      });
    }
    if (role === 'present') send(d._index || 0);
    emit('role', role);
  }

  api.role = function () { return role; };
  api.setRole = function (r) {
    role = (r === 'present' || r === 'clean') ? r : null;
    apply();
    return role;
  };
  api.on = function (f) { if (typeof f === 'function') subs.push(f); };
  // 새로 연 창에게 "너는 전면이다"라고 알린다. 주소·쿼리에 기대지 않는 통로다.
  // BroadcastChannel은 **보낸 창 자신에게는 오지 않으므로** 강사 창이 스스로를 전면으로
  // 바꿀 위험이 없다. 갓 열린 창이 아직 역할을 못 정했을 때만 받아 쓴다(수신 쪽 판단).
  api.ask = function () {
    if (!bc) return false;
    try { bc.postMessage({ ask: 1, t: Date.now() }); } catch (e) {}
    return true;
  };
  api.assign = function (r, ms) {
    if (!bc) return false;
    var until = Date.now() + (ms || 12000);
    clearInterval(timer);
    function beat() {
      if (Date.now() > until) return clearInterval(timer);
      try { bc.postMessage({ assign: r, t: Date.now() }); } catch (e) {}
    }
    timer = setInterval(beat, 250);
    beat();
    return true;
  };

  var q = (P.has('clean') || P.has('front')) ? 'clean'
        : (P.has('present') || P.has('control')) ? 'present' : null;
  function boot() { if (q) api.setRole(q); }
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', boot); else boot();
})();
</script>
"""

# ---------------------------------------------------------------------------
# 발표자 노트 — 데이터 통로(speaker_notes_block) + 그리는 화면(_NOTES_JS)
# ---------------------------------------------------------------------------
# 벤더 컴포넌트는 `#speaker-notes` JSON을 **읽어 담기만** 한다(`_loadNotes` → `this._notes`,
# 그 뒤 `window.postMessage({slideIndexChanged})`). 원본 호스트 앱이 그 메시지를 받아 자기
# 패널에 그리는 구조라서, 호스트가 없는 우리 단독 파일(file://)에서는 **노트가 어디에도
# 표시되지 않는다** — 담기만 하고 끝. 그 반쪽을 여기서 채운다(vendor 수정 금지 계약 준수:
# 감쌀 일은 viewer.py에서).
#
# 활성 조건(3중 안전장치):
#   ⓐ `#speaker-notes` 태그가 없으면 **아무 것도 하지 않는다** — 지금 나오는 덱들(htmlgen·
#      imagedeck)은 이 태그를 만들지 않으므로 동작이 종전과 완전히 같다(무해 추가).
#   ⓑ `?clean`/`?front`(청중 전면 창)에서는 절대 뜨지 않는다 — 노트가 청중에게 새면 사고다.
#   ⓒ 그 외에는 `?present`/`?control`/`?notes`면 펼친 채로, 아니면 접힌 채로 시작하고
#      `N` 키로 여닫는다(벤더 `_onKey`가 쓰지 않는 키 — ←/→·PgUp/PgDn·Space·Home/End·R·0~9와
#      충돌 없음).
# 인쇄(@media print)에서도 빠진다 — 장당 1페이지 PDF에 노트가 끼면 안 된다.


def speaker_notes_block(notes: "list[Any]") -> str:
    """장 순서대로의 노트 리스트 → 덱에 심는 데이터 태그.

    `notes[i]` = i번째 장의 노트. 문자열이거나, `text`/`note`/`body`/`md` 중 하나를 가진
    dict를 받는다(둘 다 흔한 형상). None·빈 값은 '노트 없음'으로 남는다 — 장 수와 길이가
    달라도 되고, 남는 인덱스는 그냥 비어 보인다(조용한 실패 대신 '(노트 없음)' 표기).

    반환 태그는 `<deck-stage>` **바깥**에 둔다. 안에 넣어도 컴포넌트가 script 노드를 장에서
    걸러내긴 하지만(벤더 `_collect`), 계약상 장은 직계 자식이므로 헷갈릴 여지를 두지 않는다.
    """
    out: list[str] = []
    for n in notes or []:
        if isinstance(n, dict):
            txt = n.get("text") or n.get("note") or n.get("body") or n.get("md") or ""
        else:
            txt = n if n is not None else ""
        out.append(str(txt))
    if not any(t.strip() for t in out):
        return ""   # 내용이 하나도 없으면 태그를 만들지 않는다(빈 패널 방지)
    # `<`를 전부 <로 뺀다 — JSON 문자열에서 같은 글자로 되돌아오면서 `</script`·`<!--`가
    # 원문에 있어도 HTML 파서가 태그를 조기 종료하지 못한다(벤더 인라인 때 밟은 함정의 사촌).
    payload = json.dumps(out, ensure_ascii=False).replace("<", "\\u003c")
    return ('<script type="application/json" id="speaker-notes">'
            + payload + "</script>")


_NOTES_JS = """
<script>
(function () {
  var tag = document.getElementById('speaker-notes');
  if (!tag) return;                                  // 노트 없는 덱 = 종전 그대로
  var notes;
  try { notes = JSON.parse(tag.textContent || '[]'); } catch (e) {
    console.warn('[notes] speaker-notes JSON 파싱 실패:', e); return;
  }
  if (!Array.isArray(notes) || !notes.length) return;
  var P = new URLSearchParams(location.search);
  // 전면(청중) 창에는 노트가 **존재조차 하지 않는다**: 쿼리로 들어왔으면 아예 만들지 않고,
  // 실행 중에 전면 역할로 바뀌면 DOM에서 지우고 키 바인딩까지 끊는다(아래 destroy).
  if (P.has('clean') || P.has('front')) return;
  var open = P.has('present') || P.has('control') || P.has('notes');
  var t0 = null, tick = null, mounted = false;
  var last = { index: 0, total: notes.length, slide: null };

  var style = document.createElement('style');
  style.textContent = [
    '.spn{position:fixed;left:0;right:0;bottom:0;z-index:2147483600;height:32vh;min-height:186px;',
    'background:rgba(10,10,12,.94);color:#f2f2f2;border-top:2px solid #4a4a52;',
    'font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","Malgun Gothic",sans-serif;',
    'display:flex;flex-direction:column;box-sizing:border-box;padding:10px 16px 14px}',
    '.spn[hidden]{display:none}',
    '.spn-head{display:flex;align-items:baseline;gap:14px;flex:none;',
    'border-bottom:1px solid #3a3a42;padding-bottom:7px;margin-bottom:9px}',
    '.spn-ttl{font-weight:800;letter-spacing:.06em;font-size:12px;color:#9aa0aa}',
    '.spn-pos{font-weight:800;font-size:16px}',
    '.spn-lab{color:#b9bec6;font-size:13px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}',
    '.spn-time{font-variant-numeric:tabular-nums;font-weight:800;font-size:17px;cursor:pointer;',
    'background:none;border:1px solid #4a4a52;border-radius:5px;color:inherit;padding:2px 9px;font-family:inherit}',
    '.spn-x{background:none;border:none;color:#9aa0aa;font:inherit;font-size:12px;cursor:pointer}',
    '.spn-body{display:flex;gap:20px;flex:1;min-height:0}',
    '.spn-now{flex:1.9;min-width:0;overflow:auto;white-space:pre-wrap;font-size:19px;line-height:1.6}',
    '.spn-now.spn-empty{color:#7c828c;font-style:italic;font-size:15px}',
    '.spn-next{flex:1;min-width:0;overflow:auto;border-left:1px solid #3a3a42;padding-left:18px;color:#a8adb6}',
    '.spn-next b{display:block;font-size:11px;letter-spacing:.08em;color:#7c828c;margin-bottom:5px}',
    '.spn-next-t{white-space:pre-wrap;font-size:14px}',
    '.spn-now b{color:#fff;font-weight:800}',
    '.spn-next-t b{color:#d6dae1;font-weight:800}',
    '.spn-now i,.spn-next-t i{font-style:italic}',
    '.spn-now code,.spn-next-t code{background:#26262e;border:1px solid #3a3a44;',
    'border-radius:4px;padding:1px 5px;font-family:Consolas,"D2Coding",ui-monospace,monospace;',
    'font-size:.92em}',
    '.spn-pill{position:fixed;right:14px;bottom:14px;z-index:2147483600;',
    'background:rgba(10,10,12,.82);color:#e8e8ea;border:1px solid #4a4a52;border-radius:999px;',
    'padding:5px 13px;font:600 12px/1 -apple-system,BlinkMacSystemFont,"Segoe UI","Malgun Gothic",sans-serif;',
    'cursor:pointer}',
    '.spn-pill[hidden]{display:none}',
    '@media print{.spn,.spn-pill{display:none !important}}'
  ].join('');
  var el = document.createElement('aside');
  el.className = 'spn';
  el.setAttribute('role', 'complementary');
  el.setAttribute('aria-label', '발표자 노트');
  el.innerHTML =
    '<div class="spn-head"><span class="spn-ttl">발표자 노트</span>'
    + '<span class="spn-pos"></span><span class="spn-lab"></span>'
    + '<button type="button" class="spn-time" title="클릭 = 경과 시간 리셋">00:00</button>'
    + '<button type="button" class="spn-x" title="N">닫기 (N)</button></div>'
    + '<div class="spn-body"><div class="spn-now"></div>'
    + '<div class="spn-next"><b>다음 장</b><div class="spn-next-t"></div></div></div>';
  var pill = document.createElement('button');
  pill.type = 'button';
  pill.className = 'spn-pill';
  pill.textContent = '발표자 노트 (N)';
  var $ = function (s) { return el.querySelector(s); };
  var elPos = $('.spn-pos'), elLab = $('.spn-lab'), elNow = $('.spn-now'),
      elNext = $('.spn-next-t'), elTime = $('.spn-time');

  function noteAt(i) { var n = notes[i]; return (typeof n === 'string') ? n : ''; }

  // 강사노트의 인라인 마크다운 3종만 태그로 바꾼다. `**`는 장식이 아니라 "이 대목을 강조해
  // 말하라"는 강사 지시라서 원문에서 빼는 것이 답이 아니다 - 표시 계층에서 해석한다.
  // 실측 범위(_발표노트.md 60블록 14,801자): 굵게 219 · 코드 4 · 기울임 1, 링크·리스트·
  // 제목·인용·취소선 0. 그래서 **마크다운 파서를 끌어오지 않는다** - 정규식 셋이면 끝난다.
  // ⚠️ 순서: HTML 이스케이프가 **먼저**다. 반대로 하면 노트 안의 `<`·`&`가 태그로 샌다.
  // 코드 스팬은 자리표로 빼 두었다가 마지막에 되돌린다 - 그 안의 별표를 굵게로 먹지 않도록.
  function esc(t) {
    return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  function md(t) {
    var kept = [];
    var out = esc(t).replace(/`([^`\\n]+)`/g, function (m, c) {
      return '@@CODE' + (kept.push(c) - 1) + '@@';
    });
    out = out.replace(/\\*\\*([^*\\n]+)\\*\\*/g, '<b>$1</b>')
             .replace(/(^|[^*])\\*([^*\\n]+)\\*(?!\\*)/g, '$1<i>$2</i>');
    return out.replace(/@@CODE(\\d+)@@/g, function (m, i) {
      return '<code>' + kept[i] + '</code>';
    });
  }

  function label(slide, i) {
    if (!slide) return '';
    return slide.getAttribute('data-screen-label')
        || slide.getAttribute('data-label')
        || slide.getAttribute('aria-label') || '';
  }

  function fmt(ms) {
    var s = Math.floor(ms / 1000), m = Math.floor(s / 60);
    return (m < 10 ? '0' : '') + m + ':' + ((s % 60) < 10 ? '0' : '') + (s % 60);
  }
  function paint() { elTime.textContent = t0 ? fmt(Date.now() - t0) : '00:00'; }
  function startClock() {
    if (t0) return;
    t0 = Date.now();
    tick = setInterval(paint, 1000);
  }
  elTime.addEventListener('click', function () { t0 = Date.now(); paint(); });

  function render(d) {
    last = { index: d.index || 0, total: d.total || notes.length, slide: d.slide || null };
    if (!mounted) return;
    var i = last.index, total = last.total;
    elPos.textContent = (i + 1) + ' / ' + total;
    elLab.textContent = label(last.slide, i);
    var now = noteAt(i);
    elNow.innerHTML = now ? md(now) : '(이 장의 노트 없음)';
    elNow.classList.toggle('spn-empty', !now);
    elNow.scrollTop = 0;
    var nxt = (i + 1 < total) ? noteAt(i + 1) : null;
    elNext.innerHTML = (i + 1 < total) ? (nxt ? md(nxt) : '(노트 없음)') : '(마지막 장)';
    if (d.reason && d.reason !== 'init') startClock();
  }

  // 패널이 장을 덮지 않게 무대를 그만큼 줄인다. 벤더 `_fit`이 읽는 `--deck-reserve-bottom`이
  // 정확히 이 용도로 만들어져 있다(주석: "Presenter notes dock reserves bottom space") —
  // 값을 얹고 resize를 한 번 흘려 다시 맞추게 한다. 값이 없거나 0이면 종전의 전체 높이 맞춤.
  var syncing = false;
  function reserve() {
    var ds = document.querySelector('deck-stage');
    if (!ds || syncing) return;
    ds.style.setProperty('--deck-reserve-bottom', open ? (el.offsetHeight + 'px') : '');
    syncing = true;                                  // 아래 dispatch가 이 함수를 재진입시킨다
    try { dispatchEvent(new Event('resize')); } catch (e) {} finally { syncing = false; }
  }
  addEventListener('resize', reserve);               // 패널 높이가 vh라 뷰포트 따라 변한다

  function show(v) {
    if (!mounted) return;
    open = v;
    el.hidden = !open;
    pill.hidden = open;
    reserve();
  }
  function toggle() { show(!open); }

  // 전면(청중) 역할에서는 **숨기는 게 아니라 걷어낸다** — 숨기기만 하면 N 키 한 번에 청중
  // 화면으로 노트가 튀어나온다. 다만 **왕복 가능해야 한다**: 새로 연 창이 자동으로 전면이
  // 됐다가 사람이 강사로 바꾸는 흐름이 실제로 있다(그때 노트가 영영 안 돌아오면 그게 결함).
  function mount() {
    if (mounted) return;
    mounted = true;
    document.head.appendChild(style);
    document.body.appendChild(el);
    document.body.appendChild(pill);
    addEventListener('keydown', onKey);
    render(last);
  }
  function unmount() {
    if (!mounted) return;
    show(false);
    mounted = false;
    removeEventListener('keydown', onKey);
    [el, pill, style].forEach(function (n) { if (n && n.parentNode) n.parentNode.removeChild(n); });
    var d = document.querySelector('deck-stage');
    if (d) { d.style.removeProperty('--deck-reserve-bottom'); }
    try { dispatchEvent(new Event('resize')); } catch (e) {}
    clearInterval(tick);
    tick = null;
  }

  function onKey(e) {
    if (!mounted || e.metaKey || e.ctrlKey || e.altKey) return;
    var t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    if (e.key === 'n' || e.key === 'N') { e.preventDefault(); toggle(); }
  }
  $('.spn-x').addEventListener('click', function () { show(false); });
  pill.addEventListener('click', function () { show(true); });
  mount();
  show(open);

  // 역할 전환(런처 등)에 따라붙는다 - 주소 이동 없이 강사/전면이 갈린다.
  if (window.__deck && window.__deck.on) window.__deck.on(function (ev, val) {
    if (ev !== 'role') return;
    if (val === 'clean') unmount();
    else { mount(); if (val === 'present') show(true); }
  });

  // 컴포넌트의 최초 slidechange('init')는 slotchange 뒤 비동기로 뜬다 — 우리 스크립트가
  // 먼저 붙을지 뒤에 붙을지 보장되지 않으므로, _SYNC_JS와 같은 재시도 idiom으로 붙이고
  // 현재 상태를 한 번 직접 읽어 그린다(놓친 init 보정).
  function start() {
    var ds = document.querySelector('deck-stage');
    if (!ds) { return setTimeout(start, 100); }
    ds.addEventListener('slidechange', function (e) { render(e.detail || {}); });
    var slides = ds._slides || [];
    var i = ds._index || 0;
    render({ index: i, total: slides.length || notes.length, slide: slides[i] || null, reason: 'init' });
    reserve();   // 컴포넌트가 올라온 뒤 한 번 더 — 최초 _fit이 예약 높이를 반영하게
  }
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', start); else start();
})();
</script>
"""


# ---------------------------------------------------------------------------
# 시작 런처 - "강사용 / 학생용(전면)" 두 창을 여기서 띄운다
# ---------------------------------------------------------------------------
# 출처: 데모데이 운영에서 쓰던 **별도 런처 페이지**(`데모데이_정본/index.html` - 덱마다
# `?present`(강사 모드) / `?clean`(전면·수강생) 링크 두 개). 운영 매뉴얼도 그 두 창 구성을
# 전제한다(`발표_운영_매뉴얼.md` §1·§2). 단일 파일 덱에는 그 페이지를 같이 둘 수 없어
# **파라미터를 아는 사람만 쓸 수 있는 기능**이 되어 있었다 - 파일 안으로 들여온다.
#
# ⚠️ **opt-in이다**: `stage_close()`에 자동으로 붙이지 않는다. `deck.html`·`deck.images.html`은
# 승인 관문의 **검토물**이라 열자마자 시작 화면이 뜨면 그게 회귀다. 부르는 쪽이 명시로 넣는다.
# 파라미터가 이미 있으면(present/clean/control/front/notes) 런처는 뜨지 않는다 - 두 창을 연
# 다음부터는 방해하지 않는다.

_LAUNCHER_JS = """
<script>
(function () {
  var P = new URLSearchParams(location.search);
  if (P.has('present') || P.has('control') || P.has('clean') || P.has('front') || P.has('notes')) return;
  var BASE = location.href.split('#')[0].split('?')[0];

  var style = document.createElement('style');
  style.textContent = [
    '.dl-wrap{position:fixed;inset:0;z-index:2147483640;display:flex;align-items:center;',
    'justify-content:center;background:rgba(8,9,13,.94);color:#f2f4f8;padding:40px;',
    'font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","Malgun Gothic",sans-serif}',
    '.dl-wrap[hidden]{display:none}',
    '.dl-box{width:100%;max-width:660px;text-align:center}',
    '.dl-t{font-size:24px;font-weight:800;letter-spacing:-.01em;margin:0 0 6px}',
    '.dl-s{color:#8b93a3;font-size:14px;margin:0 0 26px}',
    '.dl-grid{display:grid;grid-template-columns:1fr 1fr;gap:14px}',
    '.dl-b{appearance:none;border:1px solid #2b3446;border-radius:14px;padding:20px 18px;',
    'background:#161a22;color:#f2f4f8;font:inherit;text-align:left;cursor:pointer}',
    '.dl-b:hover{background:#1d2230;border-color:#3a4256}',
    '.dl-b h3{margin:0 0 6px;font-size:17px;font-weight:800}',
    '.dl-b p{margin:0;color:#8b93a3;font-size:13px}',
    '.dl-b--main{grid-column:1/-1;border-top:4px solid #1f5cff}',
    '.dl-x{margin-top:22px;background:none;border:none;color:#6c7486;font:inherit;',
    'font-size:13px;cursor:pointer;text-decoration:underline}',
    '.dl-hint{color:#6c7486;font-size:12px;margin-top:18px}',
    '.dl-hint code{background:#1c2230;padding:1px 6px;border-radius:5px;color:#aeb6c6}',
    '.dl-warn{display:none;margin-top:16px;color:#ffb4a2;font-size:13px}',
    '@media print{.dl-wrap{display:none !important}}'
  ].join('');
  document.head.appendChild(style);

  // 노트가 실려 있는지 보고 문구를 맞춘다. 없는데 "목록 + 발표자 노트"라고 써 두면
  // 사람은 기능이 고장 났다고 읽는다(실제로 밟았다 - 노트 없이 구운 덱에서 N을 눌러도
  // 아무 반응이 없어 "강사노트가 안 열린다"가 됐다). 없으면 없다고 말한다.
  var HAS_NOTES = !!document.getElementById('speaker-notes');

  var el = document.createElement('div');
  el.className = 'dl-wrap';
  el.setAttribute('role', 'dialog');
  el.setAttribute('aria-label', '발표 시작');
  el.innerHTML =
    '<div class="dl-box">'
    + '<h1 class="dl-t">발표 시작</h1>'
    + '<p class="dl-s">강사 화면은 목록과 노트가 보이고, 전면(학생) 화면은 장만 보입니다. '
    + '강사 화면에서 넘기면 전면이 따라옵니다.</p>'
    + (HAS_NOTES ? '' : '<p class="dl-s" style="margin-top:-18px">이 덱에는 발표자 노트가 들어 있지 않습니다.</p>')
    + '<div class="dl-grid">'
    + '<button class="dl-b dl-b--main" data-go="both"><h3>강사 화면 + 전면 창 함께 열기</h3>'
    + '<p>전면 창이 새로 열립니다. 프로젝터로 끌어다 F11. 이 창은 강사 화면이 됩니다.</p></button>'
    + '<button class="dl-b" data-go="present"><h3>강사 화면만</h3>'
    + '<p>' + (HAS_NOTES ? '목록 + 발표자 노트' : '목록만 (이 덱에는 노트가 없습니다)') + '</p></button>'
    + '<button class="dl-b" data-go="clean"><h3>전면(학생) 화면만</h3>'
    + '<p>목록·노트 없음</p></button>'
    + '</div>'
    + '<button class="dl-x" data-go="none">그냥 보기 (검토용)</button>'
    + '<p class="dl-hint">이전/다음 <code>&larr; &rarr;</code>'
    + (window.__deckReplay ? ' · 이 장 다시 재생 <code>R</code>' : '')
    + (HAS_NOTES ? ' · 노트 토글 <code>N</code>' : '')
    + (document.querySelector('.dz-frame') ? ' · 확대 <code>Z</code>(휠 = 배율)' : '') + '</p>'
    + '<p class="dl-warn">새 창이 열리지 않았습니다(팝업 차단). 서버 없이 되는 길: '
    + '<b>이 파일을 한 번 더 열어</b>(더블클릭) 그 창에서 <b>전면(학생) 화면만</b>을 고르세요. '
    + '두 창은 자동으로 이어집니다.</p>'
    + '</div>';
  document.body.appendChild(el);

  // 런처가 떠 있는 동안 키가 뒤 컴포넌트로 새면 보이지 않는 곳에서 장이 넘어간다.
  // 벤더는 window에 bubble로 붙으므로 capture 단계에서 끊는다.
  function guard(e) {
    if (el.hidden) return;
    if (e.key === 'Escape') { close(); }
    e.stopPropagation();
  }
  addEventListener('keydown', guard, true);

  function close() { el.hidden = true; }
  function pick(r) { if (window.__deck) window.__deck.setRole(r); close(); }

  // ⚠️ **주소 이동으로 역할을 바꾸지 않는다.** `location.search`/`location.href`에 쿼리를 붙여
  // 다시 여는 방식은 서버로 띄운 페이지에서나 통한다 - `file://`에서는 주소가 그대로인 채
  // 아무 일도 일어나지 않는 걸 실측했다. 역할은 런타임 API로 그 자리에서 바꾸고(setRole),
  // 새 창에는 BroadcastChannel 방송(assign)으로 건넨다. 서버도, 별도 런처 페이지도 없다.
  el.addEventListener('click', function (e) {
    var b = e.target.closest ? e.target.closest('[data-go]') : null;
    if (!b) return;
    var go = b.getAttribute('data-go');
    if (go === 'none') return close();
    if (go === 'clean' || go === 'present') return pick(go);

    // 함께 열기: 새 창을 띄우고 그 창에게 "너는 전면" 방송. 쿼리는 힌트로만 붙인다
    // (지워져도 방송이 도착하면 전면이 된다).
    var w = null;
    try { w = window.open(BASE + '?clean', 'deck-clean', 'width=1280,height=800'); } catch (err) {}
    if (!w) {                                   // 팝업 차단 - 서버 없이 되는 길을 안내한다
      el.querySelector('.dl-warn').style.display = 'block';
      return;
    }
    if (window.__deck) window.__deck.assign('clean');
    pick('present');
  });

  // 다른 창이 "너는 전면"이라고 보내오면 받는다. 조건 둘: ⓐ아직 사람이 아무 것도 고르지
  // 않았고(런처가 떠 있고) ⓑ이 창이 **막 열린 창**일 때만. ⓑ가 없으면 발표 도중에 검토하려고
  // 파일을 또 연 창까지 조용히 전면이 되어 버린다.
  var BORN = Date.now();
  if (window.__deck && window.__deck.on) {
    window.__deck.on(function (ev, val) {
      if (ev !== 'assign' || el.hidden || Date.now() - BORN > 15000) return;
      if (val === 'clean' || val === 'present') pick(val);
    });
    if (window.__deck.ask) window.__deck.ask();   // 이미 강사 창이 있으면 답을 받는다
  }
})();
</script>
"""


def launcher_block() -> str:
    """시작 런처(강사용/학생용 두 창). **부르는 쪽이 명시로** 넣는다 - 위 주석의 opt-in 계약."""
    return _LAUNCHER_JS


# ---------------------------------------------------------------------------
# 확대 짚기 - 장 전체를 키운 채 마우스로 보이는 자리만 옮긴다 (2026-12-09 사용자 요청)
# ---------------------------------------------------------------------------
# ZoomIt · PowerToys 같은 화면 도구는 **마우스가 있는 화면**에만 그린다. 강사 창(노트북)을 보며
# 짚으면 프로젝터에는 아무것도 안 나온다. 그래서 덱 안에서 한다:
#   · 강사 창(present) = 확대하지 않는다. 장 전체 위에 **청중에게 보이는 영역을 틀**로 그리고,
#     마우스로 틀을 옮긴다. 노트 · 다음 장 미리보기는 그대로 남는다.
#   · 전면 창(clean)  = 실제로 확대된다. 강사 창이 보낸 {배율, 중심}을 따라간다.
#   · 역할 없음(검토 · 한 창 발표) = 그 창이 직접 확대된다.
# 키: `Z` 켜고 끄기 · 켠 동안 휠 = 배율(1.5~4) · `Esc` 끄기 · 장을 넘기면 풀린다.
# 마우스가 장의 어디에 있느냐 = 확대 화면의 중심(가장자리 밖은 막는다). 살짝 늦게 따라가게
# 해서 손떨림이 프로젝터에 그대로 비치지 않게 한다.
#
# 구현: 확대는 **활성 장 요소 자체**에 transform + clip-path를 건다(벤더 수정 금지 - 그림자 DOM의
# .canvas는 건드리지 않는다). 장을 키우면 캔버스 밖 레터박스로 번지므로, 장 자신의 좌표로
# 보이는 창만 남기도록 clip-path를 같이 건다(clip-path는 transform과 함께 변환된다).
# 동기화 채널은 장 동기화(deck-sync-<해시>)와 같은 해시의 별도 채널(deck-zoom-<해시>)이다.
# ⚠ 장 그림이 1920 래스터면 2배 이상에서 조금 흐려진다(그림 해상도의 한계).

_ZOOM_JS = """
<script>
(function () {
  var H = (function (p) {
    var h = 0;
    for (var i = 0; i < p.length; i++) { h = (h * 31 + p.charCodeAt(i)) | 0; }
    return (h >>> 0).toString(36);
  })(decodeURIComponent(location.pathname || ''));
  var bc = null;
  try { bc = new BroadcastChannel('deck-zoom-' + H); } catch (e) {}
  var MIN = 1.5, MAX = 4, DEF = 2, EASE = 0.22;
  var on = false, want = DEF;          // 켜짐 · 목표 배율
  var tx = 0.5, ty = 0.5;              // 목표 중심(장 비율 0~1)
  var s = 1, cx = 0.5, cy = 0.5;       // 지금 값(부드럽게 따라간다)
  var raf = 0, applied = null, sent = '';

  function ds() { return document.querySelector('deck-stage'); }
  function role() { return (window.__deck && window.__deck.role) ? window.__deck.role() : null; }
  function slide() {
    var d = ds();
    return d ? d.querySelector(':scope > [data-deck-active]') : null;
  }
  function launcherOpen() { var l = document.querySelector('.dl-wrap'); return !!(l && !l.hidden); }
  function clamp(v, a, b) { return v < a ? a : (v > b ? b : v); }
  // 배율 k에서 중심이 갈 수 있는 범위 - 보이는 창이 장 밖으로 나가지 않게
  function lim(v, k) { var h = 0.5 / k; return clamp(v, h, 1 - h); }

  // ---- 틀(강사 창 전용) ----
  var style = document.createElement('style');
  style.textContent = [
    '.dz-frame{position:fixed;z-index:2147483500;pointer-events:none;box-sizing:border-box;',
    'border:3px solid #ff8a1f;border-radius:4px;box-shadow:0 0 0 100vmax rgba(0,0,0,.38);display:none}',
    '.dz-frame b{position:absolute;left:-3px;top:-26px;background:#ff8a1f;color:#111;',
    'font:800 13px/1 -apple-system,"Segoe UI","Malgun Gothic",sans-serif;padding:5px 8px;border-radius:4px 4px 0 0}',
    'body.dz-aim deck-stage{cursor:crosshair}',
    '@media print{.dz-frame{display:none !important}}'
  ].join('');
  document.head.appendChild(style);
  var frame = document.createElement('div');
  frame.className = 'dz-frame';
  frame.innerHTML = '<b></b>';
  document.body.appendChild(frame);

  // ---- 확대 걸기(전면 · 역할 없음) ----
  function unzoom() {
    if (!applied) return;
    applied.el.style.transform = applied.t;
    applied.el.style.transformOrigin = applied.o;
    applied.el.style.clipPath = applied.c;
    applied = null;
  }
  function zoomOn(el) {
    if (applied && applied.el !== el) unzoom();
    if (!applied) applied = { el: el, t: el.style.transform, o: el.style.transformOrigin, c: el.style.clipPath };
    var w = 100 / s, x0 = clamp((cx - 0.5 / s) * 100, 0, 100 - w), y0 = clamp((cy - 0.5 / s) * 100, 0, 100 - w);
    el.style.transformOrigin = '0 0';
    el.style.transform = 'scale(' + s + ') translate(' + (-x0) + '%,' + (-y0) + '%)';
    el.style.clipPath = 'inset(' + y0 + '% ' + (100 - x0 - w) + '% ' + (100 - y0 - w) + '% ' + x0 + '%)';
  }

  function paint() {
    var r = role(), el = slide();
    if (r === 'present') {
      unzoom();
      if (s > 1.001 && el) {
        var b = el.getBoundingClientRect();
        frame.style.display = 'block';
        frame.style.left = (b.left + (cx - 0.5 / s) * b.width) + 'px';
        frame.style.top = (b.top + (cy - 0.5 / s) * b.height) + 'px';
        frame.style.width = (b.width / s) + 'px';
        frame.style.height = (b.height / s) + 'px';
        frame.firstChild.textContent = s.toFixed(1) + '\\u00d7';
      } else frame.style.display = 'none';
    } else {
      frame.style.display = 'none';
      if (s > 1.001 && el) zoomOn(el); else unzoom();
    }
  }
  function send() {
    if (role() !== 'present' || !bc) return;
    var m = { s: +s.toFixed(4), cx: +cx.toFixed(4), cy: +cy.toFixed(4) };
    var k = m.s + ',' + m.cx + ',' + m.cy;
    if (k === sent) return;
    sent = k;
    try { bc.postMessage(m); } catch (e) {}
  }
  function step() {
    raf = 0;
    var ts = on ? want : 1;
    var gx = on ? lim(tx, want) : cx, gy = on ? lim(ty, want) : cy;
    s += (ts - s) * EASE; cx += (gx - cx) * EASE; cy += (gy - cy) * EASE;
    if (Math.abs(ts - s) < 0.002) s = ts;
    if (Math.abs(gx - cx) < 0.0005) cx = gx;
    if (Math.abs(gy - cy) < 0.0005) cy = gy;
    if (s <= 1.001 && !on) { s = 1; cx = cy = 0.5; }
    // 배율이 줄어드는 중에도 창이 장 밖으로 나가지 않게
    cx = lim(cx, s); cy = lim(cy, s);
    paint(); send();
    if (s !== ts || cx !== gx || cy !== gy) raf = requestAnimationFrame(step);
  }
  function kick() { if (!raf) raf = requestAnimationFrame(step); }

  function setOn(v) {
    on = v;
    document.body.classList.toggle('dz-aim', on && role() === 'present');
    kick();
  }

  // ---- 입력 ----
  function aim(e) {
    var el = slide();
    if (!el) return;
    var b;
    if (applied && role() !== 'present') {
      // 확대된 창에서 마우스로 옮길 때: 확대 전 장 자리(캔버스)를 기준으로 잰다
      var d = ds(), c = d && d.shadowRoot && d.shadowRoot.querySelector('.canvas');
      b = (c || el).getBoundingClientRect();
    } else b = el.getBoundingClientRect();
    if (!b.width || !b.height) return;
    tx = clamp((e.clientX - b.left) / b.width, 0, 1);
    ty = clamp((e.clientY - b.top) / b.height, 0, 1);
  }
  addEventListener('mousemove', function (e) {
    if (role() === 'clean') return;    // 전면은 강사 창을 따른다
    aim(e);
    if (on) kick();
  }, true);
  addEventListener('wheel', function (e) {
    if (!on || role() === 'clean') return;
    e.preventDefault();
    want = clamp(want * (e.deltaY < 0 ? 1.15 : 1 / 1.15), MIN, MAX);
    kick();
  }, { passive: false });
  addEventListener('keydown', function (e) {
    if (e.metaKey || e.ctrlKey || e.altKey || launcherOpen()) return;
    var t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    if (role() === 'clean') return;
    if (e.key === 'z' || e.key === 'Z') { e.preventDefault(); setOn(!on); }
    else if (e.key === 'Escape' && on) { setOn(false); }
  });
  addEventListener('beforeprint', function () { on = false; s = 1; unzoom(); frame.style.display = 'none'; });

  // 전면 창: 강사 창이 보낸 값을 그대로 쓴다(이미 부드럽게 만든 값)
  if (bc) bc.onmessage = function (e) {
    if (role() !== 'clean') return;
    var m = e.data || {};
    if (typeof m.s !== 'number') return;
    s = m.s; cx = m.cx; cy = m.cy; on = s > 1.001;
    paint();
  };

  function start() {
    var d = ds();
    if (!d) return setTimeout(start, 100);
    // 장을 넘기면 확대를 바로 푼다(애니메이션 없이 - 다음 장이 키운 채로 보이면 안 된다)
    d.addEventListener('slidechange', function () {
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
      on = false; s = 1; cx = cy = 0.5; tx = ty = 0.5;
      document.body.classList.remove('dz-aim');
      unzoom(); paint(); send();
    });
    if (window.__deck && window.__deck.on) window.__deck.on(function (ev) {
      if (ev === 'role') { document.body.classList.toggle('dz-aim', on && role() === 'present'); paint(); }
    });
  }
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', start); else start();
})();
</script>
"""


def zoom_block() -> str:
    """확대 짚기(Z). 런처처럼 **부르는 쪽이 명시로** 넣는다 - 검토 표면에는 붙지 않는다."""
    return _ZOOM_JS


# ---------------------------------------------------------------------------
# 리모컨 키 맞추기 (2026-12-09 - 사용자 리모컨 실측: ↓ 다음 · ↑ 이전 · Tab)
# ---------------------------------------------------------------------------
# 벤더는 →/←/PgUp/PgDn/Space로만 넘기고, ↑/↓는 **썸네일에 포커스가 있을 때만** 쓴다. 그래서
# ↑/↓만 보내는 리모컨으로는 장이 넘어가지 않았다. Tab은 기본 동작이 포커스 이동이라 누를수록
# 단추 사이를 돌아다닌다(그 뒤 키가 엉뚱한 단추로 간다).
# 바꾸는 방법: 창 capture 단계에서 원래 키를 끊고, **body에 바꾼 키를 다시 쏜다**(실제 키와 같은 경로). 그러면
# 벤더 넘김 · 움직이는 장의 단계(motion_deck, capture 단계 → 처리) · 노트 · 확대가 모두 실제 키를
# 받은 것처럼 그대로 돈다. ↓ = →, ↑ = ←, Tab = Z(확대 켜고 끄기).
# 시작 런처가 떠 있을 때와 글 입력 칸에서는 건드리지 않는다. 벤더 수정 없음.
#
# **R = 이 장 다시 재생**(2026-12-09 사용자 요청 - 벤더의 R은 "처음 장으로"였다). **Home(처음 장)은 막는다** -
# 처음 장으로 가는 키는 두지 않는다(같은 날 사용자 요청). End · 숫자 키 · 썸네일 클릭은 그대로.
#   · 움직이는 장(motion_deck): 그 엔진은 document의 `slidechange`를 받으면 그 장을 처음부터 다시
#     연다. 그래서 **document에만** 같은 모양의 slidechange를 쏜다 - deck-stage에 붙은 동기화 · 노트 ·
#     확대는 이 신호를 받지 않는다(document에서 쏜 이벤트는 자식으로 내려가지 않는다).
#   · 그 밖의 장: CSS 애니메이션을 cancel → play로 처음부터.
#   · 강사 창이면 전면 창에도 `deck-replay-<경로해시>`로 알려 같은 장이면 같이 다시 재생한다.

_REMOTE_JS = """
<script>
(function () {
  var MAP = { ArrowDown: 'ArrowRight', ArrowUp: 'ArrowLeft', Tab: 'z' };
  function launcherOpen() { var l = document.querySelector('.dl-wrap'); return !!(l && !l.hidden); }
  function ds() { return document.querySelector('deck-stage'); }
  function role() { return (window.__deck && window.__deck.role) ? window.__deck.role() : null; }
  var H = (function (p) {
    var h = 0;
    for (var i = 0; i < p.length; i++) { h = (h * 31 + p.charCodeAt(i)) | 0; }
    return (h >>> 0).toString(36);
  })(decodeURIComponent(location.pathname || ''));
  window.__deckReplay = 1;   // 시작 런처가 안내 문구를 고를 때 본다
  var bc = null;
  try { bc = new BroadcastChannel('deck-replay-' + H); } catch (e) {}

  function replay() {
    var d = ds();
    if (!d) return;
    var i = d._index || 0, sl = (d._slides || [])[i];
    if (!sl) return;
    if (sl.classList && sl.classList.contains('mv')) {
      document.dispatchEvent(new CustomEvent('slidechange', {
        detail: { index: i, total: (d._slides || []).length, slide: sl, reason: 'replay' } }));
    } else {
      sl.getAnimations({ subtree: true }).forEach(function (a) {
        try { a.cancel(); a.play(); } catch (e) {}
      });
    }
    return i;
  }
  if (bc) bc.onmessage = function (e) {
    var m = e.data || {}, d = ds();
    if (role() === 'clean' && d && typeof m.replay === 'number' && (d._index || 0) === m.replay) replay();
  };

  addEventListener('keydown', function (e) {
    if (e.__remote || e.metaKey || e.ctrlKey || e.altKey || launcherOpen()) return;
    var t = e.target;
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    // 처음 장으로 가는 키는 없앤다(2026-12-09 사용자 요청 - 발표 중 잘못 눌러 1장으로 튀는 사고 방지)
    if (e.key === 'Home') { e.preventDefault(); e.stopImmediatePropagation(); return; }
    if (e.key === 'r' || e.key === 'R') {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (e.repeat) return;
      var i = replay();
      if (role() === 'present' && bc && typeof i === 'number') { try { bc.postMessage({ replay: i }); } catch (err) {} }
      return;
    }
    var k = MAP[e.key];
    if (!k || (e.key === 'Tab' && e.shiftKey)) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (e.repeat && k === 'z') return;
    var ev = new KeyboardEvent('keydown', { key: k, bubbles: true, cancelable: true });
    ev.__remote = 1;
    // ⚠ window가 아니라 body에 쏜다 - 실제 키처럼 window(capture) → body → window(bubble) 경로를 타야
    // 움직이는 장의 capture 단계 stopPropagation이 벤더 넘김(window bubble)을 막는다. window에 쏘면
    // 둘이 같은 대상이라 stopPropagation이 듣지 않아 단계를 건너뛰고 장이 넘어갔다(12-09 실측).
    (document.body || document.documentElement).dispatchEvent(ev);
  }, true);
})();
</script>
"""


def remote_block() -> str:
    """리모컨 키(↓ ↑ Tab) 맞추기 + R = 이 장 다시 재생. 발표용 덱에만 - 부르는 쪽이 명시로 넣는다."""
    return _REMOTE_JS


# 컴포넌트가 :host{position:fixed;inset:0}로 화면을 덮고 ::slotted(*)에 position:absolute를
# !important로 강제하므로, 셸이 슬라이드에 준 width/height/margin은 자동으로 무력화된다.
# 남는 건 정의 전 깜빡임(FOUC) 차단뿐이다.
STAGE_CSS = "  deck-stage:not(:defined){visibility:hidden}"


def stage_open(width: int, height: int) -> str:
    """슬라이드를 감싸는 여는 태그."""
    return f'<deck-stage width="{int(width)}" height="{int(height)}">'


def stage_close() -> str:
    """닫는 태그 + 인라인 컴포넌트 + 동기화 배선 + 발표자 노트 패널.

    컴포넌트를 못 읽으면 태그만 남는데, 그때도 내용은 그대로 보인다(정의되지 않은 커스텀
    엘리먼트는 그냥 투명한 컨테이너다) — 우아 강등. 노트 패널도 같이 빠진다(패널은
    `slidechange`로 살아 있어 컴포넌트 없이는 할 일이 없다).
    """
    script = deck_stage_script()
    if not script:
        return "</deck-stage>"
    return ("</deck-stage>\n<script>\n" + script + "\n</script>\n"
            + _SYNC_JS + _NOTES_JS)
