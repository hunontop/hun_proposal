# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from pathlib import Path

NAME = "DATA_GO_KR_API_KEY"
REPO_ROOT = Path(__file__).resolve().parents[2]
CORE = REPO_ROOT / "proposal_system" / "vendor" / "proposal_core"
PLACES = (REPO_ROOT / ".env", CORE / ".env")

HOWTO = (
    "공고 검색에는 공공데이터포털(data.go.kr) 인증키가 필요합니다. 한 번만 하면 됩니다.\n"
    "① data.go.kr 가입 → 「조달청_나라장터 입찰공고정보서비스」 검색 → 활용신청(자동 승인, 키가 실제로 듣기까지 1~2시간 걸릴 수 있음)\n"
    "② 마이페이지 → 개발계정에서 「일반 인증키(Decoding)」 복사\n"
    f"③ 저장소 맨 위에 .env 파일을 만들고 한 줄: {NAME}=복사한키   (.env.example을 복사해 써도 됩니다)\n"
    "대시보드는 다시 띄울 필요 없이 바로 다시 검색하면 됩니다. 키 없이도 「브리프로 새 run 시작하기」는 됩니다."
)


def _read(path: Path) -> str:
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if k.strip() == NAME:
                return v.strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


def _usable(v: str) -> bool:
    return bool(v) and "여기에" not in v and "복사한키" not in v


def find_key() -> tuple[str, str]:
    v = os.environ.get(NAME, "").strip()
    if _usable(v):
        return v, f"환경변수 {NAME}"
    for p in PLACES:
        v = _read(p)
        if _usable(v):
            return v, str(p.relative_to(REPO_ROOT))
    return "", ""
