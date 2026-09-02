# 큐레이션 라이브러리 — 디자인 준비 라인

미리 준비해둔 스타일 자산(스킨=색 토큰 · 가이드=디자인 규칙) 목록. **전부 선택 사항** — 아무것도 안 골라도 덱은 무채(core)로 나온다. `curate --list`가 이 표를 갱신한다.

- **창고보관** = design-assets/ 아래에 보관됨(체크아웃/싱크백 대상). `curate --register <id>`로 담는다.
- 원본이 사라진 자산은 ⚠️로 표면화(지어내지 않는다).

| 종류 | id | 원본 위치 | 창고보관 | 자기완결 | 출처/메모 |
|---|---|---|---|---|---|
| guide | DESIGN_SYSTEM | proposal_system/vendor/pj_pt/DESIGN_SYSTEM.md | — | - |  |
| guide | quartz_guide | <개발 원본 전용 경로> | — | - | <개발 원본 전용 경로> |
| guide | ppt_design_guide_경제형 | proposal_system/knowledge/design_guides/ppt_design_guide_경제형.md | — | - |  |
| skin | _neutral | skins/_neutral.json | — | 예 | W31 R5 — design_contract의 기본 초안(차용 없음일 때). skins/*.json 창고 스킨과 달리 등록/졸업 대상이 아니다. |
| skin | inkline | skins/inkline.json | — | 예 | W29 하이브리드 크롬 디자인 규칙 - 세션 시안 승인(2026-07-20) |
| skin | lecture-brown | skins/lecture-brown.json | — | 예 | lecture `projects/제안자동화/decks/venue-예시강의/skin.json`(2026-08-09판, _meta.name=paper-brown) 토큰화. 그 덱은 정식 공정을 거치지 않고 로컬 조판으로 만들어졌으나 스킨 파일 자체는 이미 계약 형태(_neutral 스키마)였다 — 창고에 없었을 뿐이다. 이 파일이 그 졸업본이다. |
| skin | lecture-dark | skins/lecture-dark.json | — | 예 | <개발 원본 전용 경로> 덱 룩(#0c0e13 다크, Pretendard) 토큰화 |
| skin | quartz | skins/quartz.json | — | 예 | <개발 원본 전용 경로> |
| skin | quartz_infographic | skins/quartz_infographic.json | — | 예 | generated_quartz 15-page infographic set |
| skin | univ_sample | skins/univ_sample.json | — | 아니오 | https://www.univ_sample.ac.kr/univ_sample/intro/vision02.do |
| skin | today-ai | skins/today-ai.json | — | 예 | <개발 원본 전용 경로> 덱 룩(blue #1F5CFF 액센트, 크림/화이트 라이트 본문 + 니어블랙 섹션, Pretendard) 토큰화 |
| skin | 예시_제조사 | skins/예시_제조사.json | — | 아니오 | https://example.com/ |
| skin | 예시공공기관 | skins/예시공공기관.json | — | 아니오 | https://example.org/ |
