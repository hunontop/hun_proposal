from __future__ import annotations

import re


REF_USE = {"layout": "배치", "look": "전체 디자인", "box": "상자 디자인", "style": "이미지 화풍", "drawn": "맞춤 슬라이드 참고"}
REF_USE_OLD = {
    "구성": "layout", "뼈대": "layout",
    "전체 룩": "look", "룩": "look",
    "상자": "box",
    "그림체": "style", "화풍": "style",
    "맞춤장": "drawn", "맞춤장 참고": "drawn", "맞춤 슬라이드": "drawn",
}


DECK_FORM = {"image": "이미지", "html": "「템플릿 슬라이드」", "drawn": "「맞춤 슬라이드」", "motion": "움직임"}
DECK_FORM_OLD = {
    "그림": "image", "그림 장": "image", "ai": "image",
    "html 조판": "html", "조판": "html", "html": "html", "템플릿": "html",
    "맞춤장": "drawn", "맞춤": "drawn",
    "애니메이션": "motion",
}


WORDS_OLD = {
    "장표": "슬라이드", "그림": "이미지", "지시문": "프롬프트", "동결": "확정",
    "이미지 생산": "이미지 생성", "합성": "조립", "기관": "발주처", "세션": "에이전트",
    "채택": "판정", "스킨": "「테마」", "크롬": "「슬라이드 프레임」", "머리": "「슬라이드 프레임」",
    "뼈대": "「슬라이드 배치」", "골격": "「슬라이드 구성」", "밑그림": "「배치 가안」", "배치 캡처": "「배치 가안」",
    "그림체": "「이미지 화풍」", "맞춤장": "「맞춤 슬라이드」", "덱 형태": "「덱 제작 방식」",
    "그림 길": "「이미지 생성 방식」", "장 표": "「레퍼런스 배정표」", "전체 룩": "「전체 디자인」",
}


def _norm(word: str) -> str:
    return re.sub(r"[\s「」\"“”'_]+", "", str(word or "")).lower()


def _lookup(word: str, keys: dict[str, str], old: dict[str, str]) -> "str | None":
    w = _norm(word)
    if not w:
        return None
    for k, name in keys.items():
        if w in (_norm(k), _norm(name)):
            return k
    for o, k in old.items():
        if w == _norm(o):
            return k
    return None


def ref_use(word: str) -> "str | None":
    return _lookup(word, REF_USE, REF_USE_OLD)


def deck_form(word: str) -> "str | None":
    return _lookup(word, DECK_FORM, DECK_FORM_OLD)
