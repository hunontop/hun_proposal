# hun_proposal — 전체 매뉴얼 (어떤 에이전트든 여기부터)

> 📦 **이 폴더는 hun_proposal 공개 배포판입니다.** 개발 원본에서 **실행에 필요한 최소 코어만** 떼어낸 자립 사본이에요.
> - 설치·첫 실행은 먼저 [`README.md`](README.md)를 보세요.
> - 아래 본문 중 **§6 오케스트레이션·친구협업 · §7 재사용 도구 · §9의 역사 기록(RESUME/plan/state)** 및 `CONTEXT/`·`_source/`·`scheduler/` 관련 서술은
>   개발 원본 환경의 이야기라 **이 사본에는 포함되지 않습니다.** 혼자(SOLO) 쓰는 데 아무 지장 없습니다.
> - 실 클라이언트 자산(수주작 전략 프로파일·실 제안 초안·참고 제안서 원문)도 공개판에서 빠졌습니다 — 자세한 목록은 README §5.
> - 디자인·기획 지식은 자동 주입되지 않고 [`pull-knowledge/`](pull-knowledge/)에서 검색해 당겨 씁니다(직접 채우는 폴더).


> 이 폴더에 새로 들어온 에이전트(Claude/Codex/Gemini/사람 누구든)가 **시스템 전체를 한 번에 파악**하도록 쓴 단일 매뉴얼.
> 최종 갱신 2026-07-12 (W20 반영: 기본 팩 = `core` 중립 코어·무채, 하우스 팩은 `--pack` 명시 시만 — NORTHSTAR 결정 11. 이전 2026-07-08: 공정 재정의 완주 — 동사 3개 `start/go/ship`·상태머신·두 루프·승인 전 평가·이미지 PPTX·secure 익명화. 설계 정본 = `CONTEXT/NORTHSTAR_REDESIGN.md`).
> 2026-07-21 W31 여정 정리 반영: `run5`·`build-bundles`·`copy-demo-assets`·`piece` 서브커맨드·`ship --cinematic`·대시보드 `/api/render`·`/api/storyline-prompt`·발산 라우트 2종·`/monitor`는 제거·`<개발 원본 전용 경로>`로 격리(secure 익명화 훅·고유명사 스윕도 동반 격리 — secure 모드 자체는 존치하되 자동 익명화만 빠짐, 격리분 복원법은 코드 주석). 신설: `run/journey/` 단계 폴더 여정(R7)·`run/design_contract.json`(R2·R5)·`theme_confirm` 게이트(R3, 스킵 가능)·이미지 프롬프트 오버레이 `imagedeck_prompts_local/`(R6)·대시보드 공고 고유번호 복사 버튼(R8, 착수 통로)·Go/Hold/Skip=메모 전용(R8). 정본 = `CONTEXT/JOURNEY.md`(v1)·`CONTEXT/FEATURE_MAP_W31.md`.

> 🗺 **전체 구조 한눈 도식 → [`docs/architecture.svg`](docs/architecture.svg)**

---

## 0. 한 줄 정의

**요구사항(브리프 또는 나라장터 공고) → 장표 내용 → 레이아웃 → 디자인 → 잘 디자인된 HTML 덱**을 만드는 반자동 시스템. 단일 홈 `<개발 원본 전용 경로>`(SSOT).

- **1차 목표 = 잘 디자인된 HTML 덱.** PPTX·시네마틱은 승인된 HTML의 **파생물**(선택).
- **나라장터는 입구 어댑터의 한 구현**이지 시스템의 정의가 아니다(범용 브리프 입구 동급).

## 1. 60초 실행 — 기억할 동사는 3개뿐

```powershell
# 시작: 입력(공고번호 or 브리프) + 모드만 확정
python proposal_system/scripts/proposal_pipeline.py start --bid <공고번호> --mode direct
python proposal_system/scripts/proposal_pipeline.py start --brief <요구사항.md> --mode secure

# 진행: 다음 체크포인트까지 알아서. 몇 번을 쳐도 안전(멱등). 멈추면 이유+할 일을 말해준다.
python proposal_system/scripts/proposal_pipeline.py go --run <run>
python proposal_system/scripts/proposal_pipeline.py go --run <run> --confirm   # optional 관문 통과(human 관문은 무효 - 대시보드 ack만)

# 확정: 승인 + (선택) 파생물
python proposal_system/scripts/proposal_pipeline.py ship --run <run> [--pptx --pptx-mode image|native]

# 길을 잃었으면 언제든: 코드가 현재 위치·다음 한 줄을 답한다 (문서 고고학 불필요)
python proposal_system/scripts/proposal_pipeline.py status --run <run>

python dashboard/test_smoke.py        # 회귀 스모크 29/29 (네트워크 0)
python dashboard/server.py            # 대시보드 :8754 (secure 모드 표면·나라장터 선별)
```

- **모드**: `secure` = LLM 왕복이 복사-붙여넣기(외부 미노출) / `direct` = 세션 LLM·Codex가 관통(기본값). ⚠️ **익명화 자동 왕복(고유명사 치환→수거물 복원)은 W31에서 `<개발 원본 전용 경로>`로 격리됨** — 여정 대조에서 "여정 밖(초보자용 강의 자원)"으로 확정. secure 모드 자체(복붙 왕복 뼈대)는 살아 있으나 자동 익명화 기능은 빠졌다(`anonymization.config.json` enabled=true로 켜면 격리 안내 에러로 표면화).
- 기존 세부 커맨드(render/stage9/approve/…)는 전부 살아 있으나 **go가 호출하는 부품**이다. 새 기능은 새 커맨드를 만들지 못한다(동사 3개의 내부 단계로만 편입 — NORTHSTAR §3.0 규칙). **W31에서 `run5`·`build-bundles`·`copy-demo-assets`·`piece`(구현 공정)는 제거·Reuse 격리됨** — 남은 서브커맨드가 CLI 전체다(§9 문서 인덱스 위 헤더 참조).

## 2. 공정 — 두 루프 + 사람 체크포인트 3개

```
탐색 루프 (싸고 빠르게 여러 번)                 디벨롭 루프 (내용+디자인 동시 디벨롭 — ✋② 후 go가 자동 진입)
분석→message_map→스토리라인→렌더→배지→반복 →✋②→ [3]와이어프레임(W21·무채) → [4]stage9 정련 → [4+]고도화
        ↑✋①               (핵심 주장1+전략축2~4  bundle→결정기(LLM)→apply(병합·무채 재렌더)      │
       start              +근거 슬롯 · 결정 9①)  (frame×piece 결정·R1~R9 검증·재게이트)   → 디자인 고도화(refine ④+:
                          ※[3]·[4+]는 이제 go 자동 오케스트레이션 편입          목표 명세→레퍼런스→✋검토정지→실행 핸드오프)
                                                                  │
                                                            ✋③ 디자인 게이트 ─ 승인 / Claude Design 편집 / 반려
                                                                  │
                                                                ship ─ approve → (선택) PPTX(이미지=승인 HTML의 사진
                                                                        · native=편집용)
```

> **R7 폴더 여정(2026-07-21)**: `go`가 단계 진입 시 `run/journey/01_공고찾기~14_마무리/`를 열어 `_여기서-할-일.md`(단계 매뉴얼)·가독 뷰(`*_읽기.md` — storyline/wireframe 등 JSON의 파생 렌더, 자동 재생성·편집 금지)·사람 편집물(`회의체_메모.md` 등)을 배치한다. 기계 정본은 flat 유지, 폴더는 사람·에이전트 공용 안내 층(정본 = `proposal_system/scripts/journey_folders.py`). 착수(A1) 통로는 대시보드 공고 카드의 **고유번호 복사 버튼** → 채팅 붙여넣기(R8) — Go/Hold/Skip은 A0 모니터링 요원의 **메모**일 뿐 실행 트리거가 아니다.

사람이 서는 곳은 ①시작 결정(입력+모드 — **공고 확정은 사람 전속**: 대시보드 Go/Hold/Skip 선별 또는 `start --selected-by user`로 명시 지정. LLM은 후보 요약·추천까지만, `agent`/`unspecified` 출처는 결정 8에 따라 경고로 표면화된다) ②의사결정 게이트(`message_map.json`[핵심 주장1+전략축2~4+근거 슬롯 — 결정 9①]·스토리라인 확정+`design_brief.json`+`review_resolutions.json` 검토요망 해소) ③디자인 게이트(덱+평가 리포트 보고 승인/편집/반려) — **의무는 셋뿐**. 나머지는 `go`가 진행하고 LLM 산출물이 필요한 지점에서 핸드오프(secure=복붙 경로 안내 / direct=세션 지시)로 멈춘다.
> **⚠ human 관문 = 사람 전속 ack(W27 P0·P3 → W31 마찰4 개정)**: `skeleton_review`(스켈레톤 역제안 검토 — 스토리라인 생성 전, 건너뛰기 가능)·`decision`(✋②)·`design_refs`(디자인 레퍼런스 검토, 건너뛰기 가능)·`design`(✋③)은 **`go --confirm`이 무효**(비0 종료) — 열쇠는 두 등가 채널: ⒜대시보드(:8754) 카드의 [검토 완료]/[건너뛰기] 버튼 ⒝journey 단계 폴더의 `검토_체크.md` `[x]` 체크(W31 마찰4 — 검토물 옆에서 확인, 다음 go가 수거). 둘 다 **사람 전속**(세션·Claude 대리 금지 — CLAUDE.md 규약). **체크 표기는 관대하다(W32 마찰32)** — `[x]`·`[X]`·`[x ]`·`[ x]`처럼 공백 변형을 전부 수용한다(사람 손 편집 채널은 사람의 오타를 전제해야 한다. 종전에는 `[x ]` 하나로 미체크 판정이 나고 `go`가 "ack 없음"만 반복해 사용자가 원인을 알 수 없었다). 빈 칸은 종전대로 미체크이고, 수용 범위 밖 표기(`[v]`·`[o]` 등)는 `go`가 `[SURFACE] 인식 불가 표기 … [x]로 고쳐라`로 알려 준다 — 조용한 무시는 없다. 또한 **관문 다이얼**(W31 마찰2, `gates.json` full/standard/express)이 정지 관문을 고르고, 꺼진 관문도 나쁜 신호면 조건부 재정지한다. **재무장**: 확정 이후 감시 산출물(skeleton.json / storyline.json·message_map.json / design_spec.json / deck.html)이 수정되면 관문이 다시 뜬다 — "리뷰→수정→재검토"가 불변식(수정하고 그냥 넘어가는 정주행 차단). 낡은 ack는 소비되지 않는다. 레거시(상태파일 없는 지문 추론) run은 재무장 면제. 정본 = `pipeline_state.HUMAN_CHECKPOINTS`·`HUMAN_CHECKPOINT_WATCH`.
> **⚠ 상류 개정 → 뼈대 stale (W31 리허설 마찰 2b, 2026-07-22 — 관문 다이얼[행 2]과 별건, 정본=REHEARSAL_FRICTIONS_W31.md)**: `message_map.json`을 고쳐도 **스켈레톤은 자동 재조립되지 않는다** — 스켈레톤 단계는 산출물(`manifest_skeleton.json`) 존재로 완료 판정되고, `skeleton.json`은 사람이 장표를 빼고 고치는 **편집 UI**라 말없이 덮어쓰면 사람 편집이 날아가기 때문이다(의도된 설계). 다만 예전엔 **조용히** 낡아서 옛 축으로 계속 진행됐다 — 이제 `skeleton.meta.message_map_fingerprint`로 감지해 status/go 경고로 표면화한다. 재조립 통로는 **`go --redo-skeleton`**(기존 skeleton.json·manifest를 `.bak_redo`로 보존 후 현재 메시지맵으로 재조립, `skeleton_review` 관문도 다시 무장). 지문은 조립에 실제로 쓰이는 부분(핵심 주장·축 id/메시지·근거 슬롯)만 본다 — `audience_note`만 고치면 침묵. 지문 없는 옛 run도 침묵(오탐 0). 정본 = `skeleton.stale_reason`.
> **선택 관문(의무 아님 · 결정 2026-07-14 "B")**: **⒜발주처 조사**([1], bid에서만) — `go`가 그 자리에서 한 번 멈춰 "할래? 건너뛰려면 `go --confirm`"으로 **의식적 선택**을 받는다(연구는 여전히 --confirm 가능한 optional). ⒝디자인 레퍼런스 검토([4+])는 W27 P0에서 human 관문으로 승격됨(위 참조). 조사를 이미 했으면(institution_research.json) ⒜는 자동 충족. 정본 = `pipeline_state.OPTIONAL_CHECKPOINTS`.

- 분석([1]) 단계의 선택 서브스텝으로 `research --bundle`/`--apply`가 있다 — RFP 첨부 밖의 발주기관 공개 정보(홈페이지·건학이념·특성화)를 조사해 직인용 훅(P1.3)과 브랜드 토큰(대표색→스킨)을 함께 확보한다(§9.7, W26, 목표조정 8·9).
- **디자인지식 pull (search-first · 기계주입 아님)**: 형태·시각 노하우는 vault `ref/디자인지식/`에서 **당겨** 쓴다 — 파이프라인 자동주입이 아니다(확정 결정: pull이라 오작동 위험 0. 디자인 쪽 기계배선은 조용한 오보를 낸 전례가 있어 기각 — memory `peedori-design-knowledge-rebuild`·`avoid-speculative-coverage`). **층 격리 = 검색 폴더로 강제**: [3] 와이어프레임은 `와이어프레임/`(44)만, [4]/[4+] 테마·디자인은 `테마/`(22)만 조회(색·폰트가 형태 단계로 누수 금지 — 사용자 우려). `examples/`(36)는 카드 `examples:` 링크로만 도달(직접검색X). vault MCP 불가 시 온디스크 미러 `<개발 원본 전용 경로>`. 상세=§9.5·§9.6, 지도=vault `ref/디자인지식/_MOC`.
- **상태 정본 = `run/pipeline_state.json`** (각 커맨드가 완료 시 자기 단계 기록). 레거시 run은 산출물 지문으로 역추론하되 `[추론]` 표시(모르는 걸 아는 척하지 않음).
- **관측 정본 = `run/gating_report.json`**: `applied_axes`(경로별 실제 적용 축)·`design_checks`(결정론 이상치 탐지)·`anonymization`(실측 applied)·`review_resolution`(해소 이력 — 해소지 파싱 실측)·`pptx_raster`. 전부 **실측**이지 자기보고가 아니다.
- **원칙**: HTML이 정본. `deck.json` 텍스트·수치는 어떤 파생·정련도 못 바꾼다(SSOT 가드). **검토요망 태그 제거는 사람의 명시 resolution 기록이 있을 때만**(창작금지의 대칭 — 코드는 태그를 임의로 지우지 않는다). 잔존 태그는 `ship`을 차단하지 않고 경고로 표면화한다. 숫자가 좋아지면 의심하라.
- **금지 두 체제 분리(W27 D5·D6, 2026-07-15)**: **저작권 동기 금지는 완화** — 웹 검색 이미지 임베드(`web_sample`, 출처 URL 기록)·발주처 자산 다운로드·레퍼런스 모사 허용. **정직성 동기 금지는 유지** — 내용 불변·창작 금지·검토요망 계약. evidence 이미지는 **생성 허용 + 가시 딱지 "AI 생성 예시"**(`generated:true` 영속, 딱지 제거는 사람의 `generated_resolved` 기록만 — 검토요망 대칭). 잔존 딱지·웹 수급 자산은 `ship`이 경고로 표면화(차단 아님), 관측 = `gating_report.image_provenance`.

## 3. 아키텍처 — 3계층 (노하우 분리)

| 계층 | 위치 | 역할 |
|---|---|---|
| **엔진** | `app/` | SlideModel 바인딩·렌더(HTML/PPTX)·design_checks·익명화 훅. **도메인 노하우 0.** |
| **노하우 팩** | `packs/<name>/` | 주입식 디자인/템플릿 팩. **기본 = `core`(중립 코어·무채, W20 — 어휘 계약 frames/pieces.json)**. `lecture`=강의 트랙 전용 |
| **⛔ 격리 팩** | ~~`packs_excluded/`~~ → **W31에서 `<개발 원본 전용 경로>`로 완전 이전**(`house_a`·`house_b` + 짝인 `layouts_house_b`/`layouts_house_a` 렌더 플러그인·`pack_paths` 모듈). 로컬엔 폴더가 없다 — 코드의 `--pack` 폴백 경로는 상시 부재로 조용히 실패(크래시 아님). 재현 필요 시 격리분을 되돌려라. |
| **데이터** | `proposal_system/workspace/runs/` | run 산출물(state·deck·리포트·브리핑·평가·파생물) |

운용 본체 = `proposal_system/`(파이프라인+상태머신+동사 3개, vendor 스냅샷으로 자기완결).

### 3.5 렌더 구조도 (3축 분리 + 디스패치 + 폴백 가시화)

정본 SlideModel(`deck.json`)이 어떻게 그림이 되는가. **엔진 노하우 0** — 색/폰트/틀은 전부 팩·스킨·카탈로그에서 주입.

```
                        정본 SlideModel (deck.json)
                          slides[ {template_id, role, fields, ...} ]
                                        │
      ┌──── 3축 주입 (독립·조합, CSS처럼 캐스케이드) ──────────────────────┐
      │  ① 패턴셋 (무엇을 논증)   stage6 strategy_pattern_sets            │
      │  ② 카탈로그 (어떤 틀·공유) catalogs/layout_templates.json         │
      │  ③ 스킨 (어떻게 보임)     packs/<p>/tokens.json + skins/*.json     │
      │      + 규칙층: 디자인 가이드(md·비전 판단 기준) + design_brief     │
      └───────────────────────────────┬──────────────────────────────────┘
                                       ▼
                 app/render/dispatch.py  Deck(pack, skins=[...], mode=)
                                       │  슬라이드마다: REGISTRY(renderer명→role→generic 폴백)
             ┌─────────────────────────┼──────────────────────────────┐
             ▼ (HTML 정본)              ▼ (PPTX native — render/ship)   ▼ (PPTX image — ship 전용)
   app/render/htmlgen.py       app/render/renderers.py 11종     rasterize.html_to_slide_pngs()
   55 렌더러(SVG 리치)          (편집가능 도형/표/차트)            = 승인된 deck.html의 사진
             │                          │                        (override·이미지 그대로. 편집불가)
             ▼                          ▼                              ▼
        deck.html  ─ stage9 정련 ─→ deck.pptx(초안용)            deck.pptx(확정본)
             폴백 가시화: 필드 불일치→generic 폴백은 warnings로 보고(조용한 폴백 금지)
```

- **핵심 원리**: 같은 정본 덱 + 다른 축 = 다른 산출. 렌더러는 `fields`만 읽고 색은 tokens에서(하드코딩 금지).
- **PPTX 두 경로의 용도**: `native`(render 시점 가능) = 편집 가능한 초안·나라장터 제출용 / `image`(ship 전용) = **디자인 확정본** — stage9 정련·이미지가 픽셀 그대로. 후자가 "HTML이 정본"의 귀결.
- **fields shape 계약 (W32 마찰28)**: `fields`는 LLM 산출물이라 **문자열을 기대하는 자리에 객체가 들어오는 오답**이 잦다(shape가 프롬프트에 미문서인 template일수록). 종전에는 `str(dict)`가 그대로 조판돼 `{'name'` 같은 원시 dict가 장표에 노출됐고 `warnings=0`이라 사람 정독 전엔 아무도 못 잡았다. 이제 두 층으로 막는다 — ⒜**프롬프트**가 shape를 명시하고("shape 미문서 template의 fields는 문자열/문자열 배열이 기본") ⒝**렌더러**가 관용 코어스한다: 객체는 `라벨: 상세`로 접되 **`warnings`로 표면화**한다(살리되 숨기지 않는다 — 고칠 곳은 상류 storyline이므로 조용한 정상화는 정직성 계약 위반). 정본 = `app/render/text_coerce.py` 한 곳이고 렌더 경로 4개(`htmlgen`·`compose`·`layouts_core`·`docgen`)가 공유한다(각자 `_esc`를 갖고 있어 한 곳만 고치면 나머지가 샌다). str·숫자 입력은 종전과 바이트 동일.
- **청중 계약 = 제작용 어휘를 장표에 그리지 않는다 (W32 마찰29·31)**: 이 덱을 받는 것은 **수신 기관(심사위원)**이므로 내부 추적·검수용 표기는 장표에 나가면 안 된다. 실측 사고 2건이 근거다 — ①N2 프롬프트가 `message`에 `(axis1 지지)` 축 표기를 지시해 심사위원 노출(추적은 `supports_axis` **필드**가 전담, 표기 지시는 제거·수거 시 잔존 패턴을 경고) ②목차 조각이 relief 미신고 시 "해소수단 미배정" 배지를 장표에 그림(→ relief 있을 때만 표기하고 미신고는 **검수 채널**로). **검수 신호는 `warnings`가 아니라 리포트의 `review_notes`로 간다** — 선택 필드 미기입은 결함이 아니라서, `warnings`에 섞으면 "warnings=0 = 무결" 계약이 깨진다(전수 렌더 테스트가 그 계약에 의존). 같은 계약이 **이미지 프롬프트에도** 적용된다(W32 마찰36⑸) — storyline 덤프의 작업용 키(`visual`·`evidence`·`supports_axis` 등)는 생성기에게도 "청중"이므로 `_PROMPT_WORKING_KEYS` 필터로 걸러 싣는다(§9.8 `--bundle`).

## 4. 표면 2개 — 대시보드(정문) + CLI(진행). 모드(direct/secure)는 별개 축.

**핵심(오해 금지)**: **대시보드 = 시작의 정문**이지 "secure 전용"이 아니다. **표면(대시보드 vs CLI)과 모드(direct vs secure)는 다른 축**이다 — 대시보드로 시작해도 모드는 `direct`(세션 LLM 관통)일 수 있다. 시동어 "제안 시작" = 대시보드로 출발(CLAUDE.md). 같은 공정 지도를 두 표면이 공유한다.

- **대시보드(:8754) = 전체 공정의 1급 진입 표면**: 나라장터 검색→분석카드→**Go/Hold/Skip(2026-07-21부터 실행 트리거 아닌 A0 모니터링 요원의 메모 층, R8)**→**공고 고유번호 복사 버튼**(R8 신설)으로 공고 확정(A1 착수 판단) → 채팅에 붙여넣으면 그것이 곧 `start` 실행 통로다(클릭 실행 아님). **run 시작 후엔 카드가 현황(다음 단계)+이어가기 CLI 명령을 표면**해 자연스럽게 CLI로 넘긴다(2026-07-15). ⚠️ **클릭형 실행 트리거(옛 "제안서 생성" 버튼=`/api/render`, 스토리라인 복붙=`/api/storyline-prompt`, 발산 라우트 2종)는 W31에서 전부 제거·Reuse 격리됨** — 정본 실행 통로는 CLI `go`뿐이다.
- **모드 = `start`에서 정한다**(대시보드 진입과 무관): `direct`=세션 LLM/Codex가 분석·스토리라인·정련을 관통(복붙 없음, 기본값) / `secure`=외부 LLM 복붙 왕복(내부 데이터 미노출 — 자동 익명화는 격리됨, §1 참조).

- 반자동화의 정의: 무인이 아니라 — LLM이 산출물을 만들고 **사람은 관문에서 검수·Go**만 한다.
- **대시보드→CLI 핸드오프(2026-07-15)**: 공고 카드에 상태머신 **현황**(다음 단계 라벨)과 **이어가기 CLI 명령**(복사 버튼)을 노출한다 — 대시보드에서 시작해 자연스럽게 CLI로 넘어가고, 이후 대시보드는 현황을 보여주는 흐름(선택 관문 2개는 CLI `go`에만 — 사용자 결정). 정본 = `dashboard/server._run_status_summary`(pipeline_state.resolve 재사용, 엔진 신규 0).
- 대시보드 백로그(비차단): 레퍼런스 선택 UI, ~~status/next 시각화(N4)~~ → **기본 완료**(카드 현황+핸드오프), run_render의 --skins/--pptx-mode 노출.

## 5. 디렉터리 지도

| 경로 | 용도 |
|---|---|
| `app/` | 렌더 엔진 + design_checks + codex_runner.py(공용 Codex 단발 위임 러너, W31 신설) — anonymize_hook은 W31에서 Reuse 격리(엔진계층에서 빠짐) |
| `packs/` | core(중립 코어·기본) — 렌더러가 바인딩하는 어휘. 강의 팩은 공개판에서 제외 — 격리 하우스(house_a·house_b)는 `<개발 원본 전용 경로>`로 완전 이전(로컬에 `packs_excluded/` 없음) |
| `proposal_system/scripts/` | **파이프라인 본체**: proposal_pipeline.py(동사 3개)·pipeline_state.py·design_brief.py·deck_review.py·storyline_prompt.py·design_contract.py(W31 R2·R5)·journey_folders.py(W31 R7). `cinematic.py`는 W31에서 Reuse 격리(제거) |
| `proposal_system/workspace/runs/` | run 산출물(gitignore) — `journey/` 단계 폴더 포함(W31 R7) |
| `dashboard/` | 전체 공정 1급 진입 표면(:8754, secure 전용 아님·§4)·나라장터 선별 UI + test_smoke.py |
| `scheduler/` | 무인 정기수집(collect_job.py)·친구 워처(watch.py) |
| `tools/` | port_design_guide.py(가이드 임포터)·piece_catalog.py(조각 어휘 사전 보존) — `proper_noun_sweep.py`는 W31에서 Reuse 격리(secure 익명화 동반 이동) |
| `skins/` | 결정론 tokens 스킨(`_meta.provenance`=기록용·`self_contained` 명시) |
| `CONTEXT/` | 오케스트레이션 레이어(§6) |
| `_source/` | 원본 실험실(heavy). **인덱스만, 전체 훑기 금지.** |

## 6. 오케스트레이션 / 친구 협업 레이어 (`CONTEXT/`)

- **공정 안내는 문서가 아니라 `status --run`이 한다.** RESUME/plan/state는 역사 기록(§9).
- `agents/<codex|gemini>/{inbox,outbox}.md` — 친구 메시지 버스. `agents/CONTROL.md` — 친구 제어 정본.
- ⚠️ **협업은 단계 다이얼**: `CONTEXT/collab_state.json` tier. **0 SOLO**(기본)=Claude 단독 · **2 ACTIVE** · **3 UNATTENDED**. 단발 위임(예: Codex 이미지 생성)은 다이얼 무관. 변경은 사용자만. 정본 = `CONTEXT/COLLAB_TIERS.md`.

## 7. 재사용 도구 (이 프로젝트 밖)

범용 협업 도구는 **`<개발 원본 전용 경로>`**(독립 git): trim_outbox.py·watch.py·monitor/. 모니터는 공통 런처 — `monitor_start.bat "<개발 원본 전용 경로>"` / `monitor_stop.bat`, `.port` reuse.

## 8. 현재 상태·정책 (2026-07-08 공정 재정의 완주)

- ✅ **트랙 ①길·②덱·③출력 전부 완료** (W1~W4·W-anon, 커밋 `0a07f5c`→`7973f93`, main 병합됨): 상태머신+동사 3개, 브리프 입구, 디자인 브리핑, Codex 이미지 공급, design_checks, 승인 전 LLM 평가, 시네마틱 파생, secure 익명화 왕복, 이미지 PPTX. **스모크 29/29.**
- 설계 정본 = `CONTEXT/NORTHSTAR_REDESIGN.md`(북극성·진단·결정 기록). 세션 인계 기록 = `<개발 원본 전용 경로>`.
- ⚠️ **"스모크 통과"가 "UI 경로 검증"은 아니다**: 스모크는 모듈 단위만 돈다. 종단 주장을 하려면 실제 관문을 밟아라. 같은 원리 — **산출물이 없으면 실행된 것이 아니다**(W4 교훈).
- 남은 후속(비차단): 실전 공고 1건 start→go→ship 완전 종단 · design_checks 임계값 사람 대조 · 시네마틱 모드별 임계값 · 대시보드 status 뷰 개조(N4).
- 친구 협업 기본 tier 0 SOLO. 공유뇌(Obsidian) 유지. 검증 원칙: **자기보고 불신 → 코드/로그/테스트로 검증.**

## 9. 문서 인덱스 — 살아있는 문서 vs 역사 기록

**살아있는 문서 (여기만 보면 된다):**

| 목적 | 문서 |
|---|---|
| **여기부터(트리거)** | `README.md` |
| **전체 매뉴얼** | `MANUAL.md` (이 문서) |
| **지금 공정 위치·다음 할 일** | ~~문서 아님~~ → `status --run <run>` (코드가 답한다) |
| **공정 설계 정본·결정 기록** | `CONTEXT/NORTHSTAR_REDESIGN.md` |
| 디자인 디렉터(stage9) 스펙 | `CONTEXT/DESIGN_DIRECTOR_PASS.md` |
| 대시보드 사용법 | `QUICKSTART.md` |
| 스킨 추가 | `SKIN_INTEGRATION.md` (내부: `DESIGN_GUIDE_PORTING.md`) |
| 친구 제어 | `CONTEXT/agents/CONTROL.md` · 협업 다이얼 `CONTEXT/COLLAB_TIERS.md` |
| 에이전트 부트스트랩 | `CLAUDE.md` · `AGENTS.md` · `GEMINI.md` |
| 튜토리얼(7관문 정주행) | `docs/`(mkdocs) |

**역사 기록 (콜드스타트 진입점 아님 — 과거 결정의 근거를 찾을 때만):**

| 문서 | 성격 |
|---|---|
| `CONTEXT/RESUME.md` | 2026-06~07 세션 인계 카드 누적(공정 서사는 status로 대체됨) |
| `CONTEXT/QUALITY_PLAN.md` | Phase 1~3 품질개선 설계·실측 기록 |
| `CONTEXT/plan.md` · `state.md` | M1 계약·상세 로그 |
| `proposal_system/docs/PIPELINE.md` | 1~8단계 원 설계 |

## 9.4 문체 검토 (1.4, 2026-12-20 — ✋② decision 관문 안, `go` 자동 편입)

**그림에 글자가 구워지기 전, 내용을 확정하기 직전의 한 번.** 정본 = `proposal_system/scripts/style_review.py`. 관문을 막지 않는다 — 쓰지 않고 확정해도 된다.

1. `go`가 decision에서 멈추면 **표현 패턴 점검**(코드·토큰 0)을 하고 `journey/05_…/문체_제안.md`를 낸다. 갈래 = 「X가 아니라 Y」·대시 뒤 반전·격언 투·같은 틀 반복·문장 끝 혼용. 전부 경고다.
2. **교정안**(선택): `run/style_review/prompt.md`의 답을 `run/style_review/suggestions.json`으로 저장하고 `go`. direct 모드면 세션 LLM이 쓴다. 원문이 다르거나 숫자·`[예시]` 딱지를 건드린 제안은 버린다. fluent-korean 지침은 `~/.claude/commands/fluent-ko.md`에서 읽는다(없으면 패턴만 보고 그 사실을 알린다).
3. **고르기는 사람 몫, 채팅으로 한 번(1.9.2, 마찰 61)**: `문체_제안.md`는 번호 붙은 읽기용 표다(체크 칸 없음). `go`가 세션에게 「채팅으로 한 번 물어라」고 알리면 세션이 사용자에게 「전부 반영 / 이 번호만 / 반영 안 함」을 묻고 답을 `style --run <run> --pick all|none|1,3 [--edit 3="고친 글"]`로 적는다 — 그 자리에서 반영된다. 답한 목록은 다시 묻지 않는다(새 교정안이 오면 다시 묻는다). 세션이 사용자 답 없이 고르지 않는다. 옛 표의 `[x]`도 다음 `go`가 그대로 읽는다. 기록 = `style_review/적용기록.md`, 반영 전 사본도 같은 폴더에 남는다.
4. **`검토_체크.md`는 그다음에** 한다 — 반영하면 storyline이 바뀌어 앞서 한 체크는 무효다.

- 보는 글 = `title`·`message`·`bullets`·`fields`. 발표자 노트(`note`)는 보지 않는다(그림에 안 들어가고, 문장 손보기는 리허설 뒤).
- 교정안은 한 차례가 기본이다. 새로 받으려면 `suggestions.json`을 지우고 `go`.
- ⚠️ 밖의 스크립트로 storyline을 만드는 run(강의 덱 `fill_storyline.py`)은 고친 글을 그 원본에도 옮겨야 한다. 다시 만들면 되돌아간다.

## 9.5 와이어프레임 루프 (W21, 결정 10 [3]·결정 12 — `go` 자동 편입: ✋② 후 자동 진입)

**형태 결정 = 원전 표현원칙의 몫** (하우스 지식 아님). 내용 동결(✋②) 후, 테마(stage9) 전.
**go 자동 오케스트레이션 편입**: ✋② 통과 후 `go`가 `wireframe_bundle`(프롬프트→정지·핸드오프)→[결정기 LLM이 `wireframe.json` 수거]→`wireframe_apply`(검증·병합·무채 재렌더)를 자동 진행한다. `decision` 체크포인트가 게이트 — 동결 전 탐색 루프에선 wireframe이 `go`의 next로 뜨지 않는다. 서브커맨드(`wireframe --bundle/--apply`)는 그대로 살아 있다(수동 루프·재적용용).

- `wireframe --run <run> --bundle` → `run/wireframe_prompt/prompt.md`(동결 내용+어휘 frame 7·piece 25+R1~R9+스키마, 자기완결). 결정기(LLM)가 장별 메시지 유형(수치/비교/구조/성과/서사)을 판별해 frame×piece를 결정한 `wireframe.json`을 run 루트에 쓴다. **내용 불변**(binds/기존 값 재배열만), 없는 형태는 `catalog_gap` 선언.
- `wireframe --run <run> --apply` → 계약 검증(오류=중단·SSOT 안전 / R1·R2·R9·requires=경고 표면화) → deck.json 병합(`deck.pre_wireframe.json` 백업) → **무채 core 재렌더** → 재게이트(`gating_report.wireframe` 블록: selected_by·조합 통계·layout_groups·갭 / `applied_axes.html.wireframe` / design_checks·리듬 재실측).
- 루프 = 결정기 재실행+재적용(싸게 반복). [4] 테마의 조정권은 T1(토큰)/T2(파라미터·rendition)/T3(구조=이 루프 재진입만) — `CONTEXT/W21_CATALOG_REBUILD.md` §4.5.
- **지식 색인 동봉(W27 P4, 2026-07-15 — pull의 배선 강화)**: `wireframe --bundle` 프롬프트에 **와이어프레임 층 카드 색인(name+claim 한 줄×44)이 결정론으로 실린다**(pull을 세션 기억에 맡기지 않음 — 루트=config `knowledge.reference_images_root`, 부재 시 "색인 없음" 명시). **`테마/`(색·폰트)는 절대 미포함**(누수 차단). 결정기는 장별 적용 카드를 `knowledge_cards`로 인용하고, apply가 `gating_report.wireframe.applied_knowledge`에 기록한다(적용 관측 가능).
- **✋ wireframe_review human 관문(W27 P4)**: `wireframe --apply`(무채 재조판) 후·design_brief 전 정지 — 대시보드 [검토 완료]/[건너뛰기]만 통과(--confirm 무효). **재무장 감시 = wireframe.json** — 결정기 재실행·T3 재진입 등 뼈대가 갱신될 때마다 관문이 다시 뜬다(업데이트마다 정지). design_brief가 이미 있는 레거시 run엔 첫 표면화가 뜨지 않는다.
- **전개 꼴 `flow`(1.4, 2026-12-20)**: 결정기가 장마다 **어떤 순서로 읽히는가**를 정한다 — `build`(손장: 변화·수치·원리, 도표 하나의 끝 모습)·`walk`(칸 걷기: `order`에 슬롯 번호)·`reveal`(한 덩어리: 표지·간지·선언)·`still`(없음). 강의 덱의 움직임 네 꼴에서 움직임을 떼고 구성만 가져왔다. 뼈대 가독 뷰에 표시된다. 이미지 프롬프트에는 `build`(크고 작음을 막대·크기로 보여 주되 없는 숫자는 적지 않는다)와 `reveal`만 지시로 실린다 — `walk`는 A/B(장 72)에서 차이가 없어 기록만 한다(1.4.1). 선택 필드라 없는 장은 종전과 같다. `build`가 많으면(10장에 한 장꼴 초과) 경고한다. **움직임을 입히는 일과는 별개다**(`tools/motion_deck.py`, §9.11.1).
- **🔬 form_intent 통로 (W32 마찰36 — 시험 적용, 되돌림 조항 발효 중)**: 스토리라인 계약에 `form_intent`(장별 형태 의도, 선택)·`art_note`(분위기 메모, 선택)가 등재됐다 — 스토리라인 단계가 `디자인지식/와이어프레임`을 pull 하게 되면서 생성 LLM이 형태 의도를 남길 수 있게 된 것(실측 근거: 지식을 실은 세션은 계약에 키가 없어도 `visual`을 스스로 적었다 — 강의 덱 60장). 결정기는 이를 **권장 입력**으로 받아 원전 원칙과 대조한다(그대로 베끼면 실패 신호). `art_note`는 이미지 프롬프트의 명시 구획으로만 전달되고, `visual`·`evidence`·`supports_axis` 등 **작업용 키는 이미지 프롬프트 덤프에서 필터**된다(내부 어휘 유출 차단 — 마찰29·31 계열). 정본·되돌림 기준 = `CONTEXT/REHEARSAL_FRICTIONS_W31.md` 행 36(가역: config 한 줄 원복이 1차 스위치).

## 9.6 디자인 고도화 루프 (W23, 결정 15·16·17 — ④ 기본 디자인 후·`go` 자동 편입)

**다짜고짜 디자인하지 않는다.** ④ 기본 디자인(stage9) 후·평가(deck_review) 전 위치. 정본 = `app/render/design_spec.py`(wireframe.py의 자매 — 같은 문법: 오류=계약 위반·SSOT 안전 / 경고=표면화·catalog_gap).

- **(a) 목표 명세** `refine --run <run> --bundle` → `run/refine_prompt/prompt.md`(deck.json 현행 형태+design_brief 요약+frame 7·piece 25 어휘+스키마, 자기완결). 명세자(LLM)가 **장표별 디자인 목표를 텍스트로 먼저** 쓴다(무엇을·왜=`goal`, `treatment`, `image_kind`[evidence|mood|conceptual|none — **none은 `none_reason` 필수·none 아니면 `source_route` 수급처**(W27 P2)], `knowledge_cards`[적용할 디자인지식 카드 슬러그 — W27 P1a], `form_needs`[형태 축 질의 — 의미 범주 아님], `content_gap`[디자인이 내용을 더 요구하면 여기, 임의 창작 금지])을 `design_spec.json`으로 run 루트에 수거.
- **(b+) 레퍼런스 실물 수집(W27 P1a)**: `--collect`가 `knowledge_cards` → 카드 `examples:` 링크 → (비면) 카드 자신 `source:` 순으로 **레퍼런스 jpg를 `run/design_refs/knowledge/`에 복사**(카드당 6장·멱등, 루트=config `knowledge.reference_images_root`). `refs_manifest.knowledge_refs`에 claim·조작적정의(`watch_for`)·갭 기록. 핸드오프 번들에 "레퍼런스 실물 (반드시 보고 작업)" 섹션으로 실린다 — 텍스트 claim만으로는 시각 정보가 0비트라는 실증(배경 네모상자 사건) 후속.
- **(b) 레퍼런스 결정론 수집** `refine --run <run> --collect` → design_spec.json 검증(오류=중단) → `form_needs`의 (kind,id)를 형태 축으로 조회해 `run/design_refs/`에 piece 프리뷰 png 복사(frame은 정의 요약만, file=null) + `refs_manifest.json`(레퍼런스↔장표 목적 추적성). 미지 형태는 지어내지 않고 `catalog_gap`으로 표면화.
- **[사람 체크포인트]** design_spec.json + design_refs/를 검토·조정 — 완성 디자인보다 **먼저, 값싸게** 고친다.
- **(c) 실행 핸드오프** `refine --run <run> --handoff` → `run/refine_handoff/prompt.md`(계약 5조: 내용 불변·정직성 장치 보존·evidence 생성 시 딱지 필수(W27 D6)·산출물 회수 2택·content_gap 임의보강 금지). **⚠ human 관문(W27 P0)**: `design_refs` ack(대시보드 검토/건너뛰기 버튼) 없이는 `--handoff`가 비0 종료 — `go --confirm`도 무효. `design` 게이트(approve/ship)도 동일. 실행자(Claude Design 등)의 산출물 회수는 **기존 채널 재사용**: (A) `design_overrides.json` 확장 → `stage9 --apply`로 검증·병합(권장) 또는 (B) 완성 HTML → `approve --ingest`로 diff 심판·freeze.
- **지식 pull(§2, 층 격리 유지)**: 명세자가 목표를 쓸 때 **필드별로 조회 폴더를 가른다** — `form_needs`(형태 축)는 `ref/디자인지식/와이어프레임/`, `treatment`·`image_kind`(색·이미지·장식)는 `ref/디자인지식/테마/`(22)만. `examples/`는 링크로만. 한 단계에 두 층을 다뤄도 **필드↔폴더 매핑**으로 색↔형태 격리가 산다. 자동주입 아님(pull).
- **go 자동 오케스트레이션 편입**(와이어프레임과 같은 위치): stage9(④) 적용 후·평가(deck_review) 전 `go`가 `refine_bundle`(프롬프트→정지·핸드오프)→[명세자 LLM이 `design_spec.json` 수거]→`refine_collect`(검증·레퍼런스 수집→**사람 검토 1회 정지**)→`refine_handoff`(실행 핸드오프→정지)를 자동 진행한다. `design` 게이트가 게이트 — 이미 승인된 run엔 소급 요구하지 않는다. 핸드오프는 선택적 정련이라 산출물 없이 `go`를 다시 쳐도 평가로 진행한다. 서브커맨드(`refine --bundle/--collect/--handoff`)는 그대로 살아 있다.

## 9.7 기관 조사 서브스텝 (W26, 목표조정 8·9 — 분석[1] 안의 선택지)

**같은 조사 1소스에서 내용과 형태가 함께 나온다.** RFP 첨부 파싱만으로는 발주기관의 미션·건학이념·특성화 같은 "문서 밖 근거"(P1.3: 발주처의 숨은 관심사는 문서 밖에서 수집해 도입에 직인용)를 모을 수 없다. 정본 = `app/render/institution_research.py`(wireframe.py·design_spec.py의 자매).

- `research --run <run> --bundle [--institution <이름>]` → `run/research_prompt/prompt.md`(조사자 LLM/사람에게 발주기관 공개 조사를 지시 — 미션·건학이념·특성화·직인용 후보·브랜드 토큰[대표색 hex·서체·로고 소재 URL, 다운로드 금지]). 기관명 미지정 시 분석카드의 발주처 행에서 추정. 결과는 `institution_research.json`으로 run 루트에 수거.
- `research --run <run> --apply [--skin-id <id>]` → 검증(오류=중단: institution·sources 없으면 직인용 불가 / 경고: content_hooks의 source 없음=출처요망) → `brand_tokens.colors.primary` 있으면 `skins/<id>.json` 등록(대표색→렌더러 navy·accent→orange 어휘 승격) + `design_brief.skin.skins`/`brand.client_name` 자동 승계.
- 직인용 훅 요약은 message_map/storyline 핸드오프 번들에 자동 동봉(design_brief 동봉과 같은 패턴) — 도입 직인용·홍보 축 정합에 바로 쓰인다.
- 웹 조사 자체는 이 서브스텝의 몫이 아니다(LLM/사람) — 파이프라인은 프롬프트 번들·검증·스킨 생성만 한다(결정론). **의무화는 아니지만 이제 `go`가 [1]에서 선택 관문으로 한 번 제안한다**(bid 모드·조사 전, 결정 2026-07-14 "B" — §2 선택 관문 ⒜). institution_research.json이 있으면 자동 충족. 건너뛰기 = `go --confirm`.

## 9.8 이미지 렌더 라우트 (W28, D8~D13 — `image_infographic`: 장표를 이미지가 통째로 그린다)

**렌더 2분기.** ✋②(내용 동결) ack 화면에서 `render_route`를 고른다(→`run/render_route.json`, 대시보드/`set_render_route`가 기록). 두 라우트의 상류(storyline·wireframe·message_map)는 완전 공유 — 렌더러만 갈린다.
- **`image_infographic`(메인 — W29 승격, 2026-07-20 사용자 결정)**: `imagedeck` 관통(하이브리드 크롬 §9.8.1). **신규 run은 `start`(init)가 이 라우트를 기본 기록**하며, ✋②에서 사람이 바꿀 수 있다. 정본 = `proposal_system/scripts/imagedeck.py`. 최종 pptx는 ship `--pptx-mode image`(파일럿 실증 완료).
- **`html_editable`(보조 — `CONTEXT/JOURNEY.md` Part C 표기로는 "수정형 pptx 루트", 조건부 존치)**: 기존 stage9→refine 루트. 편집 가능한 산출물(HTML·pptx native)이 꼭 필요할 때 — 사용자가 LLM에 명시 요청한 경우에만 열고, 열 때 "완성도 낮음"을 먼저 고지한다(JOURNEY Part C). **레거시 run(render_route.json 없음)은 이 경로**(하위호환·바이트 동일).

**B1 테마 확정 = `run/design_contract.json` (W31 R2·R5 신설, 정본 = `proposal_system/scripts/design_contract.py`)**: 전역 스킨(차용 없으면 중립 템플릿 `skins/_neutral.json`)+design_brief+run 조정을 병합한 **run별 1회성 디자인 정본**(`chrome_contract`=HTML/pptx 조립 전용·`image_contract`=이미지 프롬프트 주입 전용, 2계약 분리). bundle/compose가 소비하는 유일한 디자인 정본 — 전역 `skins/*`를 직접 프롬프트에 요약 주입하던 옛 방식은 대체됨. **`theme_confirm` 게이트**(선택 관문·스킵 가능)가 동결 확인을 담당한다. 스킨(창고)은 **졸업본**(프로젝트 종료 후 `curate`로 등록)이며 시스템이 자동 적용하지 않는다 — **inkline 자동 폴백은 W31에서 제거됨**(차용 없으면 중립 템플릿에서 시작). 창고 입고 경로 2개: ①졸업(끝난 run의 design_contract를 `curate`로 등록) ②외부 이식(잘 만든 외부 덱을 `add-skin`으로 분해해 반입) — 용어 정의 상세는 `CONTEXT/JOURNEY.md`.

공정(전부 `go` 자동 편입, 정지는 `_next_step`이 판단):
- `imagedeck --run <run> --bundle` → `run/imagedeck_prompts/NN.md`(장별) + `imagedeck_manifest.json`. storyline+wireframe+design_contract를 프롬프트로 결정론 조립. **캔버스 역산(D12)**: 생성 px = export − 크롬밴드(스킨 `chrome.header_h/footer_h`, 0이면 export 그대로). **wireframe 모드(D13)**: `on/off/auto` — `off`면 `go`가 뼈대(bundle/apply/review)를 통째 스킵. A/B 승격 = `--ab <장번호>`(on/off 두 벌). **프롬프트 오버레이(W31 R6)**: 사람이 `run/journey/.../imagedeck_prompts_local/NN.md`에 장별 추가 지시를 얹으면 재번들에도 살아남게 병합 주입된다 — 페이지별 JSON 분리 대신 이 통로로 수정. **작업용 키 필터(W32 마찰36⑸)**: storyline 덤프에서 `visual`·`form_intent`·`evidence`·`supports_axis`·`deck_class` 등 내부 키를 걸러 싣는다(종전에는 통째 `json.dumps`라 세션 작업 메모가 생성기에 유출됐다). `art_note`만 "Art-direction note" 명시 구획으로 전달(의도 참고 — 결정값은 계약이 우선).
- ✋ `imagedeck_prompt_ack`(사람 전속·건너뛸 수 없음, W30) — **생산 전** 장별 프롬프트(`imagedeck_prompts/`)와 레퍼런스 이미지를 확인·수정하는 관문. 기대와 다른 이미지에 토큰을 태우기 전에 방향을 확정한다. 프롬프트·스킨·레퍼런스 수정 후 재번들하면 **재무장**(감시=manifest). 승인=대시보드.
- `imagedeck --run <run> --produce` (W29 승격) — 미생산 이미지 장을 Codex에 순차 단발 위임(D9)·장별 px 즉시 실측·재실행 안전(있는 장 skip). `--only 3,5`는 그 장만 처리(있는 그림은 건너뜀) — **다시 그리려면 `--redo --only 3,5`**(지금 그림은 `imagedeck/slides_prev/`에 보관, 1.19), `--timeout`(기본 900초/장). direct 모드 `go` 정지 안내가 이 명령을 가리킨다. (secure 모드는 종전대로 프롬프트 수동 반출.) **codex CLI 미감지면 수동 생산 루트로 자동 전환**(가이드를 여정 09 폴더에 생성, 복붙→`--adopt` 수거 — §9.8.3 부록).
  - **모델·effort (W32 마찰33)**: `--model`/`--effort`로 오버라이드한다. 미지정 시 모델은 `app/codex_runner.py`의 `IMAGE_MODEL`(**`gpt-6.2-sol`**, 1.4.1 — 종전 `gpt-5.5`), **effort는 produce 한정 `low`**다 — A/B/C 실측(2026-08-02) 결과 **시간 주범은 모델이 아니라 effort**였다(5.5/high 4:10/장·위반0 · 5.5/low 2:14/장·위반0 · luna/high 2:26/장·**위반 33%**). 텍스트 경로(`stage9 --fill-images`)의 기본값 `high`는 불변. produce 시작 시 `모델=… · effort=…`를 콘솔에 찍어 조용한 기본값 대신 사람이 판단할 통로를 준다.
  - **새 모델이 나오면 시험하고 정한다(1.4.1, 2026-12-20 사용자 결정)**: 기본 모델은 저절로 바뀌지 않는다. codex 목록(`~/.codex/models_cache.json`)에 더 새 sol 모델이 보이면 produce가 `[새 버전]`으로 알린다(목록은 설치된 codex 기준이라 CLI가 낡으면 안 보일 수 있다). 시험 = `imagedeck --run <run> --produce --trial --model <새 모델> --only <대표 장 3개>` → `imagedeck_trial/<모델>/`에 뽑고 지금 그림과 위아래로 붙인 `비교_*.png`를 만든다. **본 생산 그림은 건드리지 않는다.** 바꾸기로 하면 `IMAGE_MODEL` 한 줄을 고친다.
  - **실패분 재위임 (W32 마찰34)**: px 불일치 장은 불량본을 **`<이름>.rejected[N].png`로 개명**해 남긴다 — 증거는 보존하되(무엇이 왜 틀렸는지 눈으로 대조) skip 판정(존재 기반)을 벗어나 **재실행하면 그 장을 다시 위임**한다. 종전에는 불량 파일이 그대로 남아 `생성 0 · skip N`이 되어 자기 안내("재실행하면 실패분만 다시 위임")와 모순됐고, 탈출구가 "산출물 손삭제"(금지 원칙과 충돌)뿐이었다. 반려본은 생산 장수 집계·`--export` 반출에서 제외된다.
  - **진행률 (W32 마찰27)**: `status`가 `이미지 5/20장 생산됨 — 나머지를 이어서 그려야 한다(재실행하면 미생산 장만 처리한다)`로 표시한다(판정 로직 불변·표시만). 장당 수십 초~수 분 × 20장이라 중단·재개가 잦은 구간인데, 종전에는 "생산 이미지가 아직 없다"만 말해 돌아온 사람이 처음부터 다시 도는 줄 알았다.
- `imagedeck --run <run> --collect` → PNG 헤더 px 실측(stdlib·신규의존성 0)·커버리지·파일명 검증. 불합격(px 불일치·누락)이면 `go`가 루프 없이 정지하고 재생성 지시(`collect_report.md`).
- `imagedeck_ack`(사람 전속 관문·건너뛸 수 없음): 이미지 정독 후 채택. **검수는 선택** — 대시보드에서 `[🔍 Claude 검수 요청]`(→`imagedeck_review.md` scaffold, 세션이 이미지 Read 후 정본 대조) 또는 `[바로 정독·채택]`. 이미지 갱신(재번들·재수거)마다 **재무장**(감시=manifest/collect).
- `imagedeck --run <run> --compose` → `deck.images.html`(크롬=상단 제목·하단 발주처/제안사 로고 밴드[D11 실자산 필수·생성 금지], 본문=이미지). 이후 디자인 게이트·`ship --pptx --pptx-mode image`(deck.images.html 래스터) 합류.
  - **검토·발표 표면 = `<deck-stage>` (W32 마찰35, 2026-08-02 채택)**: 이 파일은 이미지 장표 승인 관문의 **공식 검토물**인데 종전에는 `width:1920px` 고정이라 전체화면에서도 넘쳐 브라우저 축소로 우회해야 했고 키보드 넘김도 없었다. 이제 컴포넌트를 **HTML에 인라인**한다 — `transform:scale` 화면 맞춤(레터박스)·**화면 단위 페이징**(활성 장만 표시, 나머지 `visibility:hidden`이라 상태 보존)·썸네일 레일·`←/→`·`PgUp/PgDn`·`Home/End`·숫자키·인쇄 시 장당 1페이지 PDF.
  - **발표 모드(두 창 동기화)**: 창 두 개를 열고 URL 뒤에 `?present`(발표자 — 송신) / `?clean`(전면 — 수신·레일 자동 off)을 붙인다. `BroadcastChannel` 주 + `localStorage` 폴백 이중화. **⚠️ 같은 브라우저 안에서만** 오간다 — 서로 다른 브라우저 둘(Chrome↔Edge)은 원리상 불가이고 그건 서버가 필요하다.
  - **발표자 노트 (2026-08-09)**: 벤더 컴포넌트는 `#speaker-notes` JSON을 **읽어 담기만** 하고 호스트 앱에 `postMessage`로 넘긴다 — 호스트가 없는 우리 단독 파일에서는 **아무 데도 표시되지 않았다.** 그 반쪽을 `viewer.py`가 채운다(vendor 수정 없이). 심는 쪽은 `viewer.speaker_notes_block([장1 노트, 장2 노트, …])` — 문자열 또는 `text`/`note`/`body`/`md` dict를 받고, **내용이 하나도 없으면 태그를 만들지 않는다**(빈 패널 방지). 보는 쪽은 하단 독 — 현재 장 노트·다음 장 미리보기·장 번호·경과 시간(클릭=리셋). `?present`면 펼친 채로 시작, 그 외에는 접힌 채로 시작하고 **`N` 키**로 여닫는다. **`?clean`(청중 전면 창)에서는 아예 생성되지 않고 인쇄에서도 빠진다.** 실행 중에 전면 역할로 바뀌어도 **숨기는 게 아니라 DOM에서 걷어내고 `N` 키 바인딩까지 끊는다** — 숨기기만 하면 키 한 번에 청중 화면으로 노트가 튀어나온다. 패널이 장을 가리지 않도록 벤더가 마련해 둔 `--deck-reserve-bottom` 훅에 패널 높이를 얹어 무대를 그만큼 줄인다. **노트 태그를 만드는 공정은 아직 없다** — 지금 나오는 덱들(htmlgen·imagedeck)은 이 태그를 심지 않으므로 동작이 종전과 동일하고, 노트를 실으려면 호출부가 위 함수를 써야 한다.
  - **서버 불필요**: 자기완결 HTML이라 `file://` 더블클릭으로 연다. 무서버 실증(2026-08-02) — 컴포넌트 등록·맞춤·키 페이징·두 창 동기화 전부 동작, 실물 run 덱(19장)에서 콘솔 오류 0.
  - 원본은 `app/render/vendor/deck-stage.js`(**수정 금지** — 고칠 일은 `app/render/viewer.py`에서 감싼다, 경위는 `vendor/README.md`). ⚠️ **인라인 함정**: 원본 주석에 닫는 script 토큰이 있어 이스케이프하지 않으면 HTML 파서가 스크립트를 거기서 끊어 **조용히** 깨진다. **PNG 래스터라이즈(덱 프리뷰) 경로는 컴포넌트 비활성** — 활성 장만 보이고 축소돼 실물 px가 어긋난다. `deck.html`(htmlgen)은 `100vh` 스크롤 스냅이라 종전 내비 유지(별도 축).

### 9.8.1 하이브리드 크롬 · 장 클래스 (W29, D14 — 스킨 `inkline`)

**스킨이 `slide_classes`를 선언하면**(정본 예 = `skins/inkline.json`) 이미지 라우트가 **하이브리드**로 동작한다 — 헤더(섹션배지·제목·부제·제안사 로고·flag 딱지)와 푸터(발주처 로고·프로젝트명·페이지)는 **HTML 크롬이 조립**하고, **이미지는 본문 콘텐츠만** 그린다. 미선언 스킨(quartz)은 종전 그대로(전 장 통짜 이미지 — 하위호환 게이트).
- **장 클래스 5종**: `content`(기본 — 본문만 이미지, edge-to-edge로 생성하고 여백은 HTML `chrome.body_margin`이 고정 예약[페이지간 좌우 여백 일관성] — inkline은 1792×784) · `full_image`(전체 이미지 + 오버레이 푸터, storyline `deck_class`로 지정) · `cover`/`toc`/`divider`(**풀 HTML** — 프롬프트 없음, compose가 storyline에서 렌더. template_id `cover_slide`/`toc`/`divider` 자동 매핑).
- **flag 승격**: `[예시]`·`검토요망`이 content 장에서는 이미지가 아닌 **HTML 딱지** — 실데이터 확정 시 이미지 재생성 없이 딱지만 제거.
- **유연성 계약**(같은 덱 안 변주): 푸터/헤더 높이 = 클래스 spec·장별 `chrome_override`(장별 기대 px가 manifest·collect에 따라감) · 바깥 프레임 띠 = 스킨 `chrome.frame`(**inset 밴드** — 오버레이 금지, 안쪽 전체·이미지 px가 역산 연동돼 콘텐츠 가림 없음) · 구간별 스타일 전환 = 스킨 `variants` + storyline `style_variant`(크롬 CSS 변수 오버라이드) · 배경이미지 = HTML 장(표지·목차·간지)은 `fields.background_image`가 z-바닥 레이어+스크림, content 장은 같은 필드(또는 덱 공통 `chrome.frame.image`)가 **바깥층 배경**이 되어 띠·본문 여백으로 자연스럽게 비침(.inner 투명화). 레이어 구조 `.slide(띠/배경)>.inner>[.bg]>크롬/본문`.
- 검수 대조표에 크롬 분리 항목 추가(제목·배지가 이미지 안에 **중복되면 fix**). 스모크 = `HybridChromeSmoke`.
- **하이브리드 pptx = 정본 산출물 (W30, 사용자 결정 2026-07-20)**: `imagedeck --run <run> --compose-pptx` → `deck.images.pptx` — 크롬(배지·제목·부제·푸터·페이지)과 표지·목차·간지를 **pptx 네이티브 텍스트박스·도형**으로 조립(PowerPoint에서 직접 수정 가능), 본문 콘텐츠 이미지만 픽셀. deck.images.html과 같은 정본에서 결정론 조립(스킨 토큰·variants·frame 띠·배경이미지 동일 반영). **image 라우트에서 `ship --pptx`의 기본 산출(deck.pptx)이 이 하이브리드**이며, 전량 픽셀본이 필요할 때만 `--pptx-mode image`.

### 9.8.2 덱 우선(Deck-First) 아키텍처 — 디자인 SSOT = HTML 틀 (W28 DF1~DF6, 2026-07-24 구현 완료)

**디자인 정본은 하나뿐 — `design_contract.json`의 `chrome_contract`(HTML/PPTX 조립 틀)다.** 강의 덱 실전(`CONTEXT/LECTURE_DECK_FRICTIONS_2026-07-24.md`)에서 "덱 디자인용 값"과 "이미지 프롬프트 주입용 값"이 각기 SSOT를 주장해 품질이 요동친 것(L5·L6·L9·L10)을 구조로 해소한 재설계다. 상세 스펙·마찰 근거 = `CONTEXT/DECK_FIRST_DESIGN.md`(정본, ①~⑦ 확정 모델).

- **프롬프트 다이어트(DF1, `3d1d869`)**: 이미지 프롬프트에서 테마(색·폰트·레이아웃) 정의를 뺐다 — 프롬프트에 남는 건 **행동 규칙**(캔버스 px·정직성·바인딩·텍스트 무결성·분량/오버플로 정책)뿐. 색·폰트·배치는 HTML 틀(chrome_contract)의 몫.
- **자산 슬롯**(`decor_slots` — 배경 외 장식 자산의 위치·크기·경로 계약, DF2 `dcfd6e0`): `chrome_contract.decor_slots`에 코너 장식 등을 선언하면 HTML·PPTX 양쪽 compose가 공용으로 렌더한다. 장 클래스별 opt-out 가능, 자산 부재 시 조용히 넘어가지 않고 경고.
- **마스터 자산 동결**(DF3 `3e5af7b`, R10과 연동 — `CONTEXT/JOURNEY.md` B1): `imagedeck --master-apply`가 확정 마스터 시안의 배경 PNG·장식을 `chrome_contract.chrome.frame.image`/`decor_slots`로 동결한다 — "디자인 타임 1회 생성 → 사람 검수 → 동결"이라는 기존 마스터 시안 절차에 배경·장식 자산 생성이 편입됐다. 확정 자산은 `curate --sync-master --run <run>`으로 design-assets 레인(`CONTEXT/DESIGN_ASSETS_LANE.md`)에 싱크백할 수 있다(선택).
- **테마 미리보기(1.4.2, 마찰47)**: `go`가 `theme_confirm`에서 멈출 때 대표 장(표지·목차·간지·본문) 그림과 색 견본을 자동으로 그려 `journey/07_테마확정/산출물.html` 맨 위에 놓는다(원본 = `run/theme_preview/`). **확정은 이 화면을 보고 한다.** 이미지 덱은 최종 조립과 같은 틀에 이 run의 제목을 얹고, HTML 덱은 지금 `deck.html`의 대표 장을 찍는다. 못 그리면 `[SURFACE]`로 이유를 알리고 관문은 막지 않는다. 아래 `--preview`는 생성기 레퍼런스용이라 용도가 다르다.
- **배경 계획(1.5, 마찰50·64)**: 이미지 덱의 07은 「이 덱에 필요한 배경을 만드는 단계」다. 배경 = **모양**(장의 역할이 정함: 설명·캡처·간지…) × **색**(단락이 정함). `go`가 `theme_confirm`에서 멈출 때 계획이 없으면 `master_design_prompt.md`를 만들어 준다 — 장별 내용 특징표, 레퍼런스 **원본 문서 전체** 펼침 그림, 쪽마다 잰 띠 색이 들어 있다. 직결 세션이 그것을 보고 `master_design.json`의 `background_plan`(색 규칙과 근거 쪽 · 결론 · 모양 · 색 · 적용 장)을 쓰고 `go`를 다시 치면, 검사 → 적용 → 배경마다 실제 제목을 얹은 그림과 「어느 장에 어느 배경」 표까지 07 화면에 나온다. 새 명령은 없다(손으로 하려면 `--master-bundle [--ref-pdf <PDF>]` · `--master-apply`). 모든 장은 모양 하나·색 하나에 배정돼야 적용되고, 적어 둔 규칙과 배정이 어긋나면 알린다(막지는 않음). 배경은 코드가 그린 PNG 한 장이라 HTML과 PPTX가 **같은 파일**을 깔고, 제목은 그 위의 편집 가능한 글자다. 장별 그림 크기·지시문의 색 안내는 그 장의 배경을 따른다(모양이나 여백을 바꾸면 `--bundle`부터 다시). 계획이 없으면 조립 결과는 종전과 같다. 코드 = `background_plan.py`.
- **본문 레퍼런스(1.6, 마찰66)**: 배경과 별개로 본문 그림에 참고할 그림을 **그림체**(선·채색·질감·그리는 방식)와 **구성**(배치·관계·강조 순서)으로 나눠 받는다. 뼈대(06)를 정하기 직전에 `go`가 세션에게 「사용자에게 채팅으로 한 번 물어라」고 알리고, 세션이 답을 기록한다 — `imagedeck --body-ref <그림|PDF> --as 그림체|구성|둘다 --to <장 번호|all> [--pages N] [--note ".."]`, 없으면 `--body-ref-none`(다시 묻지 않음), 빼기 `--body-ref-drop <번호>`. 사람이 체크할 파일은 늘지 않는다. 구성은 장 번호가 필수이고 뼈대 지시문의 그 장에 실린다(`layout_ref`에 따른 점·바꾼 점 기록). **뼈대를 정한 뒤 들어온 구성**은 그 장만 다시 정한다: `wireframe_prompt/patch_prompt.md` → `wireframe_patch.json` → `go`. 그림 지시문에는 종류마다 빌릴 것과 빌리지 않을 것이 따로 적히고 실제 그림도 첨부된다. 한 장에 종류마다 2장까지, 장별로 준 것이 먼저이고 전체용도 함께 붙는다. 그림체를 따로 준 장에는 배경 레퍼런스를 붙이지 않는다(색은 배경 계획이 글로 전한다). 어느 장에 무엇이 붙었는지는 `08_프롬프트확인/산출물.html`에서 본다. 기존 `global/`·`slides/NN/`·`.strict` 방식은 그대로다. 코드 = `body_refs.py`.
- **실제 화면 캡처 장(1.6.1·1.7, 마찰68)**: 뼈대가 `image_evidence`(실물 그림)를 정한 장은 `imagedeck --bundle`이 원본 캡처·캡션·정리 글·본문 글로 **초안**을 조립하고 08 화면에 보여 준다. 장마다 **초안을 그대로 쓸지(기본), AI로 다시 그릴지** 고른다 — `go`가 08에서 세션에게 「채팅으로 한 번 물어라」고 알리고, 세션이 `imagedeck --capture-ai <장|all>` / `--capture-engine <장|all>`로 적는다. AI를 고르면 `--produce`가 장 전체를 다시 그리되 캡처 자리는 비우게 하고, **실제로 비운 판을 찾아** 그 안에 원본 캡처를 비율 그대로 맞춰 끼운다(글·캡션을 가리지 않는다). 판이 요청한 자리의 80%보다 좁거나 차 있으면 그 장만 글 영역을 따로 그려 초안의 캡처 옆에 넣는다(그 장은 두 번 그린다). 어느 길이든 캡처는 원본이라 가짜 화면이 되지 않는다. 초안과 AI 그림은 `imagedeck/captures/`에 둘 다 남아 나중에 다시 그리지 않고 바꿔 쓸 수 있고, 글이나 캡처가 바뀌면 옛 AI 그림은 쓰지 않는다. 사람이 `--adopt`로 넣은 그림은 덮지 않는다. 캡처 파일이나 브라우저가 없으면 이유를 알리고 비워 둔다. 코드 = `capture_slides.py`.
- **생산 방식과 사용량(1.8, 마찰70)**: 그림을 만들기 전에 세션이 `imagedeck --produce-plan`(남은 장 수·방식별 예상 시간·지금 codex 사용량)을 보여 주고 **한 장씩인지 동시에 여러 장인지** 채팅으로 한 번 묻는다(`go`가 08에서 알린다). 동시 생산은 `--produce --jobs N`(최대 4). 이미 만든 장은 건너뛰고, 한 장이 실패해도 나머지는 계속한다. **사용량 확인**(lecture `produce_all.py`의 방식): 묶음 사이마다(한 장씩이면 4장마다, 동시면 한 번에 도는 장마다) 짧은 codex 호출로 `~/.codex/sessions`의 사용률을 읽어, 5시간 사용률이 80% 이상이면 풀리는 시각까지 기다렸다가 이어 가고 남은 시간을 보여 준다. 주간 사용률이 95% 이상이거나 사용량을 못 읽으면 만들지 않고 멈춘다(같은 명령을 다시 치면 남은 장만). 기준 바꾸기 `--usage-limit 70`, 끄기 `--no-usage-check`. 장마다 모델·effort·걸린 시간·직전 사용률이 `imagedeck/produce_log.jsonl`에 남는다. 코드 = `codex_usage.py`.
- **딱지와 발표자 노트(1.8.1, 마찰71·72)**: `review_resolutions.json`에서 정리(`fact_supplied`·`no_basis_confirmed`)한 「확인 필요」 딱지는 이미지 덱 지시문·HTML·PPTX 어디에도 다시 나오지 않는다. 딱지는 조립 때 지금 내용으로 다시 계산하므로 정리한 뒤 `--compose`만 다시 하면 된다(다시 묶지 않아도 된다). 뼈대가 묶지 않아 **화면에 나오지 않는 본문 글(bullets)**과 storyline의 `note`는 그 장의 **발표자 노트**로 간다 — HTML은 발표자 창(`?notes`, 청중 창에는 없음), PPTX는 슬라이드 노트 칸. 조립할 때 몇 장·몇 줄이 노트로 갔는지 알린다. 기본은 화면에 없는 줄만이고, 본문 글 전부를 싣으려면 `imagedeck --notes-bullets all`.
- **작은 수리 묶음(1.9, 마찰 49⑴·52·54·55·57·60·63)**: ① **생성 규칙** — run 조정(`design_contract_overrides.json`)에 적은 `generation_rules`(글·목록·사전)는 그림 지시문에 「이 run의 생성 규칙」으로 실린다. 스킨의 기본 `generation_rules`는 싣지 않는다. 분량 한계 덤프에서 `shrink_font`(축소 금지)는 빠진다(하한까지 축소 허용과 어긋나던 줄). ② **대시보드** — 저장된 검색 결과를 열 때마다 남은 날짜를 다시 세고 지난 공고는 「마감」으로 맨 뒤에 둔다. 부제에 검색한 날짜와 엔진 버전이 보이고, 켜 둔 서버가 옛 엔진으로 돌면 맨 위에 「다시 켜 주세요」가 뜬다. ③ **도구 점검** — `start`·`status --run`이 Playwright(화면 캡처)와 codex(그림 생산)를 점검해 없는 것만 알린다(지금 파이썬이 가상환경인지 포함). codex는 PATH에 없으면 데스크톱 앱 자리(`%LOCALAPPDATA%\OpenAI\Codex\bin\<해시>\codex.exe`)에서 찾는다. 코드 = `tool_check.py`. ④ **지식 카드** — 이 기기에 공유뇌 경로(`design_knowledge.vault_dir`)가 없으면 카드를 강등하지 않고 「❔확인 못 함」으로 적는다. ⑤ **제목 영역** — 기본 제목 영역은 이름표·제목·부제를 세로로 쌓아 184px가 필요하다. 모자란 장은 07 미리보기와 `--compose`가 알린다. `lecture-brown` 스킨은 184로 고쳤다.
- **덱 형태와 웹 run 화면(1.14, 마찰 74)**: ① **덱 형태**는 초반(스켈레톤 정지 화면)에 한 번, 두 가지를 **따로** 정한다 — 그리는 방식: `ai`(AI 그림 덱, image_infographic 라우트) · `hand`(직접 짠 디자인, HTML을 그대로 최종본으로, html_editable 라우트) / 움직이는 덱: 예·아니요. 세션이 채팅으로 묻고 `deckform --run <run> --draw ai|hand --motion yes|no`로 적거나 웹에서 고른다(`deck_form.json`). 움직이는 덱 = 예면 뼈대가 장마다 `motion: true|false`를 적고(간지와 그림 아닌 장만 true), 레퍼런스 장 표가 글이 HTML로 남는 방식을 앞세우고, `tools/motion_deck.py --suggest`가 그 표시를 장 표 초안에 넣는다. ② **run 화면** — 대시보드 카드의 「여정·체크 화면 열기」 또는 `http://127.0.0.1:8754/run/<run>`. 지금 위치와 사람 관문 버튼(검토 완료·건너뛰기), 덱 형태 고르기, 여정 14칸(지금 칸 강조, 산출물·할 일·체크 파일 링크, 체크 여부), 레퍼런스 장 표 후보를 눌러 고르기(스케치 미리보기), 문체 교정안 한 번에 답하기(전부·번호만·반영 안 함). 폴더의 `검토_체크.md` 체크와 웹 버튼은 같은 급 통로다 — 어느 쪽으로 해도 되고 먼저 온 쪽이 쓰인다. 웹에서 장 표를 고른 뒤 뼈대 지시문에 반영하려면 세션이 `wireframe --bundle`을 다시 돌린다.
- **웹에서 시작·바로 반영(1.15)**: 대시보드 첫 화면의 「브리프로 새 run 시작하기」에 run 이름과 브리프(마크다운)를 붙여 넣으면 `workspace/briefs/<이름>.md`(git 제외)에 저장하고 `start --brief --mode direct`를 돌린 뒤 그 run의 여정·체크 화면 링크를 준다. 이후 공정은 세션에게 「<이름> run go」라고 하면 잇는다. 공고 착수는 종전대로 번호 복사 → 채팅이다(R8). run 화면에서 레퍼런스 장 표를 고르면 뼈대가 아직 없을 때 뼈대 지시문을 바로 다시 만든다(뼈대가 있으면 그대로 두고 알린다).
- **웹 클릭 착수·run 화면 중심(1.16, 마찰 75 — 2026-12-21 사용자 정책 변경)**: ① 공고 카드의 「▶ 착수」를 누르면(확인 창) `start --bid --mode direct --selected-by dashboard`로 run을 만들고 그 run 화면으로 넘어간다. 이미 시작한 공고는 「🧭 run 화면」. 번호 복사 → 채팅 길도 그대로이고 Go/Hold/Skip은 여전히 메모다. ② 브리프 시작도 끝나면 run 화면으로 넘어간다. run 화면 머리의 run 고르기로 다른 run을 연다 — 공고 선별 화면을 거치지 않는다. ③ run 화면 「골격 — 장 구성」: 골격 전에는 브리프의 장 목록을 미리 보여 주고, 골격(`skeleton.json`)이 생기면 장마다 구획·제목·핵심을 고치고 빼기·순서(↑↓)·장 추가를 한 뒤 「저장하고 미리보기 다시 그리기」 — 이전 판은 `skeleton.web_bak.json`, 미리보기는 `render --skeleton`으로 바로 다시 그린다. 고친 장은 원래 장의 예시 칸·메모를 지닌다. 내용(storyline)이 생긴 뒤에는 보기만 한다.
- **AI 추천 기본 선택·보기 방식(1.17)**: 레퍼런스 장 표에서 AI가 추천한 후보가 처음부터 골라져 있다(확정 전). 다른 후보로 바꿔도 추천 후보에는 「AI 추천」 표시가 남고, 장마다 「AI 추천대로 / 바꿈 / 확정」 상태가 보인다. run 화면의 덱 미리보기 위에서 보기 방식을 고른다(1.17.1 — 페이지는 원래 반응형이라 페이지 전체에는 두지 않는다) — 「화면에 맞춤」(한 장이 칸 너비에 16:9로 꼭 맞음, 처음 기본) / 「크게 보기」(− + 로 125~300%, 칸 안에서 위아래·좌우로 움직여 본다). 고른 것은 그 브라우저에 남는다.
- **웹 「다음 단계 진행」(1.18, 마찰 76)**: run 화면 「지금 위치」의 버튼이 `go --run <run>`을 서버에서 따로 띄운다(디스크의 엔진으로 — 마찰 55). go가 하는 결정론 단계만 돌고 진행 로그를 보여 준다. 멈춘 자리에 따라 ① 세션(LLM) 차례 → 채팅에 칠 말(「<run> run go」)과 복사 버튼 ② 사람 확인 차례 → 버튼이 잠기고 「검토 완료」를 먼저 누르라고 알림(확인이 기록되면 다시 열림) ③ 자동 관문 → 「이 관문 넘기고 진행」(`--confirm`, 서버가 상태로 판단) ④ 그림 생산(`--produce`, codex 사용량)·출하(`ship`) → 웹에서 돌리지 않고 명령을 보여 준다. 한 run에 하나만 돈다(30분 넘으면 멈춤). ⚠️ `go`는 --pack·--skins를 안 주면 지난 렌더(`pipeline_state`의 render 단계) 값을 이어 쓴다 — 디자인 단계의 스킨 해석(--skins > design_brief > 지난 렌더)은 그대로.
- **07·08·11 정독을 run 화면 안에서(1.19, 마찰 77)**: 해당 산출물이 생기면 run 화면에 펼침 칸이 나타나고, 지금 관문인 칸은 주황 테두리로 열린 채 그 자리에 「검토 완료」가 있다. ① 07 테마 확정 — `theme_preview/`의 대표 장 그림(장·역할·배경)과 견본 전체·디자인 계약 읽기 링크 ② 08 프롬프트 확인 — 장마다 그림 모델(장 지정/장 성격/기본값), 붙는 레퍼런스(구성·그림체·틀), 배경, 살필 것(빠진 칸·딱지·지식 없음), 지시문 「열기」 ③ 11 장표 정독 — 장마다 그림과 정본(제목·메시지·필드·딱지)을 나란히 놓고 사람이 「맞음 / 고칠 곳 있음(어디가 어떻게, 한 줄 필수)」을 고른다. 판정은 `imagedeck/human_review.json`(사람 전속 — 세션은 대신 채우지 않는다)이고, 그림이 다시 그려지면 그 장의 판정은 풀린다. 세션이 `imagedeck_review.md`에 적은 대조 의견은 「참고」로만 보인다. 고칠 장을 모아 `imagedeck --produce --redo --only N,..` 명령을 복사 버튼과 함께 보여 준다(그림 생산은 codex 사용량이라 웹에서 돌리지 않는다).
- **한 run은 한 탭·장 단위 미리보기·장마다 그리는 방식(1.20, 마찰 81·82·83)**: ① run 화면의 링크(덱·산출물·할 일·그림)는 새 탭이 아니라 화면 안 보기 창에서 열린다(Esc·닫기, 필요하면 「따로 새 탭으로」). 화면은 4초마다 스스로 진행 상황을 확인해, 세션이 제 차례를 끝내거나 go가 끝나면 다음 할 일이 그 자리에 뜬다(「다음 단계 진행」이 켜지면 강조, 탭 제목 앞 ▶ 진행 가능 · ● 확인할 차례 · … 세션 차례). 고치던 칸이 있으면 덮어쓰지 않고 「새로 보기」 알림만 띄운다. ② 덱 미리보기에 ◀이전 / 다음▶ · 장 번호·제목 · 키보드 ←→, 골격 표의 장 행을 누르면 그 장으로 간다(덱이 다시 그려져도 보던 장에 머문다). ③ 스토리라인이 생기면 「장마다 그리는 방식」 표가 뜬다 — 장마다 그림 / HTML 조판 / 움직이는 장 / 맞춤장(준비 중) 중 추천이 미리 골라져 있고(스토리라인이 적은 `form_choice_rec` = 「AI 추천」, 없으면 「규칙 추천」), 사람이 장마다 바꿔 「고른 대로 정하기」를 누르면 `slide_form.json`(사람 전속)에 남는다. 그림 장이 하나라도 있으면 그림 경로로 만들고, HTML 조판·움직이는 장·맞춤장은 이미지 모델에 맡기지 않고 검토 덱(deck.html)의 그 장을 찍어 싣는다(`imagedeck --bundle` 때). 움직이는 장은 `tools/motion_deck.py --suggest`가 이 선택을 읽는다. 덱 형태(`deck_form.json`)는 이제 기본값이다. ⚠️ 맞춤장(틀에 없는 모양을 그 장만을 위해 새로 짠 장)은 고를 수만 있고 만드는 단계는 아직 없다 — 그동안 HTML 조판으로 대신 그린다. 사람이 정하지 않고 스토리라인 추천도 없는 옛 run은 종전과 같다(규칙 추천은 화면에 보이기만 한다).
- **덱 형태 켜고 끄기·장마다 두 칸·맞춤장(1.21, 마찰 84·83)**: ① 덱 형태는 쓸 수 있는 방식(그림 · HTML 조판 · 맞춤장 · 움직임)을 켜고 끄는 목록이다(`deck_form.json`의 `allow`, CLI `deckform --allow image,html,drawn,motion`). 장마다 추천은 켜 둔 방식 안에서만 고른다. ② 「장마다 그리는 방식」 표는 장마다 두 칸 — 그리는 방식(그림 / HTML 조판 / 맞춤장)과 움직임(있음/없음, 그림 장은 움직이지 않는다). 스토리라인은 `form_choice_rec: {draw, motion, why}`로 추천을 적는다. ③ **맞춤장** = 틀에 없는 모양을 그 장만을 위해 HTML/SVG로 새로 짠 장(lecture 1210 견본 덱의 「손으로 만든 장」 방식). 그림 단계에서 번들이 장마다 `drawn_prompts/NN.md`를 쓰고 go가 세션 차례로 멈춘다 → 세션이 `drawn/NN.html`(`<section class="slide drawn" id="drawn-NN">` 한 장, 글은 storyline에서만)을 짠다 → go가 점검하고 찍어(`imagedeck --drawn`) 그림 덱에 싣는다. 움직임을 고른 맞춤장은 `motion_deck --suggest --write-spec`이 끼울 장(`맞춤장_NN.mv.html`)으로 넣는다. 맞춤장이 하나라도 있으면 그림 경로로 만든다(찍어 싣기 때문).
- **그림 덱 조립 묶음(1.22, 마찰 89·92·93·95)**: 찍어 싣는 장(HTML 조판·맞춤장)도 본문 자리만 찍고 머리(이름표·제목·부제·쪽 번호)는 조립이 모든 장에 같은 양식으로 얹는다 — 맞춤장은 본문만 짠다(지시문 캔버스 = 본문 px). 조판 장은 머리를 숨기고 내용을 본문 높이에 맞춰 키워 가운데에 찍는다. 조립 덱의 run 안 그림은 상대 경로라 웹에서도 보인다. 번들·맞춤장 찍기·생산·수거 때마다 `deck.preview.html`(조립 미리보기 — 공정 기록 없음)을 새로 만들고, run 화면 미리보기는 그림 경로면 이것(또는 완성 덱)을 보인다. 11 정독 칸의 「조립 모습 보기」가 미리보기를 그 장으로 옮긴다.
- **레퍼런스와 룩(1.23, 마찰 86·87·90·91)**: run 화면 「레퍼런스와 룩」에서 그림·PDF 경로를 붙여 넣고 쓰임새(전체 룩 / 구성 / 그림체 / 맞춤장 참고)와 장을 골라 넣는다. 키 컬러는 레퍼런스에서 뽑은 대표색 후보(첫 후보 추천)·스킨·중립·직접 입력 중에서 고른다(`look.json`, 사람 전속) — 키 컬러는 계약 accent(`design_contract_overrides.json`)로, 스킨은 차용 스킨으로 들어가고 계약이 있으면 다시 동결한다(07 테마 확정이 다시 열린다). 그림 지시문과 맞춤장 지시문에 키 컬러 단락이, 맞춤장 지시문에 참고 그림 목록이 실린다.
- **저장 안 한 선택 경고·진행 막대(1.24, 마찰 96·97)**: run 화면에서 고친 칸은 제목 옆에 「● 저장 안 됨」이 붙고, 그 상태로 검토 완료·건너뛰기·다음 단계 진행·다른 칸 저장을 누르면 먼저 묻는다(확인 = 저장하지 않고 진행). 건너뛰기는 늘 한 번 더 묻는다. 「지금 위치」 칸이 화면 밖으로 나가면 아래에 진행 막대(검토 완료·건너뛰기·다음 단계 진행·맨 위로)가 뜬다.
- **정주행 3차 수리(1.25, 마찰 98~106)**: 그림 지시문은 내부 표시([검토요망])를 그리라고 하지 않고, 고정 화풍을 두지 않는다(사진풍은 번들 경고만). 그림 단계 뒤 키 컬러를 바꾸면 07이 다시 열리고 확인 뒤 새 색으로 다시 묶는다 · 다시 그리면 11·디자인 관문이 다시 열린다 · 고친 wireframe.json은 go가 다시 적용한다. run 화면은 키 컬러 없이 확정할 때와 판정 안 한 장이 있는 11 승인 때 확인 창을 띄운다. HTML 조판 장도 키 컬러를 쓰고, 브리프 run 표지는 영문 라벨 대신 핵심 한 줄이다.
- **HTML 검토 덱 = 최종 틀(1.13, 마찰 51·50)**: 2026-10-01 결정대로 HTML 검토 덱(deck.html, stage9로 다듬은 것)을 최종 틀로 쓸 수 있다. ① `imagedeck --bind-html --run <run>`이 생산한 본문 그림(`imagedeck/slides/*.png`)을 장마다 본문 자리(`.compose`·`.dov-slot`·`.slide__body`)에 얹어 `deck.final.html`을 만든다. deck.html은 바꾸지 않고, 뼈대 글은 감추기만 하며, 제목·부제·꼬리말은 실제 글자로 남는다. 표지·간지 같은 html 장은 건드리지 않는다. ② `ship --pptx --pptx-mode image --source-html final`이 그것을 장마다 찍어 PPTX로 담는다(`deck`·`images`로 다른 HTML을 고를 수도 있고 `auto`는 종전 규칙). ③ 래스터 PPTX에도 발표자 노트(화면에 없는 본문 줄 + note)가 실린다. 편집 가능 PPTX(보이는 글자를 텍스트 상자로)는 아직 없다.
- **레퍼런스 장 표(1.12, 마찰 73)**: 미리 만든 틀(엔진 카탈로그)을 기본값으로 두지 않고, 장마다 만드는 방식 셋 — `catalog`(미리 만든 틀) · `reference`(준 레퍼런스의 구성) · `bespoke`(이 장만을 위해 그때그때 짠다, lecture 방식 = 맞춤장) — 을 같은 급 후보로(1.27 마찰 108: 화풍 칸 `handdrawn`을 뺐다 — 장 표는 배치만, 화풍은 그림체 레퍼런스로) 추천받는다. 뼈대 지시문에서 `go`가 멈추면 세션에게 「장마다 방식을 추천받아 보시겠어요?」를 묻게 한다. 한다면 ① `refboard --bundle --run <run>` → `ref_board/prompt.md` ② 세션이 장마다 후보 둘(a·b)·추천·이유·배치 스케치 HTML(1920×1080, 인라인 상자, 그 장의 글만)을 `ref_board.json`에 쓴다 ③ `refboard --apply`가 06 폴더에 `레퍼런스_장표.html`(후보 스케치를 16:9로 나란히)을 그린다 ④ 사람은 채팅으로 「추천대로」 또는 「2장은 b」만 답하고 세션이 `refboard --pick rec|2=b,5=a`로 적는다. 고른 방식과 스케치는 뼈대 지시문의 그 장 아래에 실리고(뼈대가 아직 없으면 지시문을 다시 만든다), 손그림·그때그때를 고른 장은 그림 지시문에도 한 줄 이어진다. 레퍼런스는 단계마다 다를 수 있다 — 이 표는 뼈대(배치) 결정이고 테마·그림 레퍼런스는 각 단계가 따로 받는다. 안 하면 `refboard --none`(다시 묻지 않음). 코드 = `ref_board.py`.
- **브리프 장 목록 골격·강의 골격(1.11, 마찰 56⑴)**: 스켈레톤을 짤 때 `go`가 브리프(`brief.md`)를 먼저 본다. ① 「### 1. 제목 (메모)」 꼴 번호 제목이 1부터 3개 이상 이어지면 그 목록을 **그대로** 골격으로 쓴다(시나리오 안 씀) — `- 핵심:`은 핵심 메시지, `- 내용:` 아래 들여쓴 줄은 본문 글, `- 화면 캡처: <경로>`는 그 캡처를 담은 image_board, `- 원본 형태:`는 form_intent가 된다. 「제작 메모」 같은 나머지 줄은 싣지 않는다. ② 목록이 없고 브리프가 강의 덱(「교안」「강의 덱」「강의 화면」 등)을 말하면 `lecture` 시나리오(표지·오늘 할 것·질문으로 열기·개념·전과 후·실제 화면·실습·정리)로 짜고 공공 제안 대목차를 쓰지 않는다. `go --scenario <id>`로 정하면 그것이 이긴다.
- **장마다 그림 모델(1.10, 마찰 53)**: 기본 모델 하나로 다 그리지 않고 장마다 고를 수 있다 — `imagedeck --run <run> --slide-model 11,47=gpt-6.1-sol`(그 장), `--slide-model simple=gpt-5.6-sol` · `--slide-model rich=gpt-6.1-sol`(장 성격), `--slide-model clear`(비우기). 여러 번 줄 수 있고 `imagedeck/model_plan.json`에 남는다. 우선순위 = 장 지정 > 장 성격 > 기본값(`--model` 또는 `IMAGE_MODEL`). 장 성격은 뼈대의 `message_type`으로 정한다 — 서사 = 그림 비중 큰 장(rich), 수치·비교·구조·성과 = 간단한 배치(simple). `--produce-plan`과 생산 시작 화면이 장별 모델을 묶어 보이고, `produce_log.jsonl`에 장마다 실제로 쓴 모델이 남는다. luna 계열(2026-09-30 비교에서 실패 3번)은 기본 후보가 아니며 고르면 경고한다.
- **검토 화면 정확성(1.9.1, 마찰 48·56⑵·58·59·62)**: ① `image_board`(근거 그림 1~4장·캡션·정리)를 검토 HTML이 실제 그림으로 그린다. 못 그리는 장도 JSON·파일 경로 대신 글 목록으로 보인다. 문체 검토는 파일 경로를 빼고 본다. ② 처음 확정하기 전에 `skeleton.json`이나 `storyline.json`을 고치면 다음 `go`가 고친 내용으로 검토 덱을 다시 그린다(골격은 다시 만들지 않는다). ③ 뼈대 적용(`wireframe --apply`) 때 브라우저로 넘침을 재고, 넘친 장이 한 장이라도 있으면 뼈대 관문이 자동 통과하지 않는다. ④ 뼈대의 칸에 `title`(선택, 그 장에 있는 말만)을 적으면 칸 위 제목 탭으로 실제 글자로 그린다. 아래 칸(footer)은 어느 골격에서나 전폭이고, 본문에만 있는 글은 뼈대 지시문에 따로 보이며 `binds: "body"`로 담을 수 있다. ⑤ 대시보드에 「브리프로 시작한 run」 칸이 생기고, 정지 화면과 `status`에 대시보드 대신 체크할 `검토_체크.md` 경로가 나온다.
- **덱 프리뷰**(`imagedeck --run <run> --preview`, DF4 `cbc0511`): 계약 동결 후 "틀+배경(본문 비움)" 완성 슬라이드를 장 클래스별로 실제 렌더해(**playwright/chromium 정식 채택** — 미설치면 명확한 오류로 중단) `imagedeck_refs/deck_preview/<class>.png`에 저장한다. 레퍼런스 조회가 3계층(slide>global>seed)에서 **4계층**(slide>global>**deck-preview**>seed)으로 확장 — 개별 지정이 없는 장은 "자기가 끼워질 완성 틀"을 실물 레퍼런스로 자동 받는다(`resolve_slide_refs`).
- **틀 + 디자인 레퍼런스 두 층**(마찰 49⑵⑶·52⑴⑵⑶⑸, 2026-12-16 — 위 4계층 "하나만 고르기"를 대체): 이미지 프롬프트는 이제 **틀**과 **디자인 레퍼런스**를 역할을 나눠 **함께** 받는다.
  - **틀 그림은 기본으로 첨부하지 않는다**(2026-12-16 A/B 결정 — 붙이면 글자 위계는 나아지나 삽화가 단순해지고 글꼴이 이탈했다. 색 조화는 글만으로 같았다). 틀 캡처는 그래도 찍는다 — 제목·배지 **글자 실측**과 본문 목표 크기가 글로 간다. 틀 디자인이 본문과 맞물려야 할 때(본문 칸이 사각형이 아님 · 장식·배경이 본문 안으로 이어짐 · 칸 위치를 정확히 맞춰야 하는 장)만 판단해서 켠다: `imagedeck --run <run> --frame-attach 15,23|all|none` (run의 `imagedeck_refs/frame_attach.json`에 저장 — 재번들해도 유지).
  - **틀**(첨부할 때 Image 1, 배치 기준) = `imagedeck --run <run> --frame-refs [--only 15,23]`가 **실제 `deck.html`**(stage9로 다듬은 교시 색 띠·제목·푸터 그대로)의 장마다 본문만 회색 점선으로 비워 찍은 `imagedeck_refs/frames/NN.png` > 엔진 견본 `deck_preview/<class>.png`. 같은 캡처가 제목·배지 글자 크기를 재서(`NN.json`) 크롬 브리핑이 계약 기본값 대신 실측을 쓰고, 본문 **목표** 글자 크기(제목의 약 0.5배, 최대 0.8배)를 함께 준다. deck.html을 고치면 다시 찍는다. 강의 쪽 `_덱빌드/make_frame_ref.py` 우회를 흡수한 것.
  - **디자인 레퍼런스**(Image 2~) = 장별 `imagedeck_refs/slides/NN/` > 전체 `global/`. 기본 역할은 **룩만 빌린다**(색·장식·상자/띠 처리 — 배치·글자·내용은 베끼지 않음). 파일 이름에 `strict` 토큰(`x.strict.png`)이 있으면 엄격 모방. 확정 마스터 시안은 `*.strict.png`로 등록된다.
  - **PDF 페이지를 레퍼런스로**: `imagedeck --run <run> --ref-pdf <문서.pdf> --pages 6[,9|3-5] [--to 23|global] [--strict]` — 기관 업무보고 PT 같은 문서의 특정 쪽을 PNG로 들인다(pymupdf).
  - **시드**(레거시 기본값)는 틀도 디자인도 없을 때만 붙는다. `--ref`는 디자인 층만 대체한다(틀은 유지).
- **마무리 오버라이드**(`run/deck_overrides.json`, DF6 `fd1ffec`): 특정 장만 storyline 재동결 없이 색·`style_variant`(ⓐ 재조립만으로 반영·본문 px 불변) 또는 `chrome_override`/`deck_class`(ⓑ 구조 변형 — 본문 생성 px가 바뀌어 재생성 필요, `collect`의 px 실측이 안전망)를 조정하는 "오버레이 수정 → 재조립" 루프. `bundle`/`compose`가 콘솔에 장별 ⓐ/ⓑ 분류를 안내한다. 파일이 없으면 조립 결과는 이전과 바이트 동일(하위호환).
- **R10 마스터 시안(`CONTEXT/JOURNEY.md` B1, "덱 마스터 디자인 공정")**: 테마 확정을 "계약 값 동결"에서 **실물 룩 확정**으로 승격 — 발주처 브랜드(기관 조사)+자사 아이덴티티+주제 적합색+사용자 레퍼런스+디자인지식 pull을 종합해 마스터 시안(공통 배경·크롬·대표 장 1~2개 실물)을 만들고, `theme_confirm` 관문에서 사람이 검토한 뒤 위 `--master-apply`로 계약에 동결한다. 확정 시안은 시리즈 레퍼런스로 등록되어 이후 전 장 생성에 자동 동봉된다(시리즈 일관성의 근본 장치). 진입 루트는 내용 선행(기본)·디자인 선행·급행(스킵) 3갈래(상세는 JOURNEY B1·R10).

### 9.8.3 수동 이미지 생산 루트 (W32 — codex/agy CLI 없는 사용자, 부록)

> **연결하는 법은 [`docs/codex_연결.md`](docs/codex_연결.md)에 있다**(2026-09-02 신설). 종전에는 「codex 미감지」라고만 말하고 어디를 봐야 하는지 가리키지 않았다 — 그 지식이 사람 머릿속에만 있었다. `--produce`의 전환 안내도 이제 그 경로를 찍는다.


**파이프라인의 이미지 계약은 "누가 그렸는가"가 아니라 "정확한 px의 PNG가 매니페스트 `out_name`으로 `imagedeck/slides/`에 존재"뿐이다** — codex는 그 파일을 만드는 드라이버 하나일 뿐이므로, CLI가 없는 환경에서는 사람이 같은 계약을 손으로 이행한다. 이후 공정(`--collect` 검증 → `--compose` 조합)은 경로 무분기로 동일하다.

- **자동 감지·전환**: `imagedeck --bundle` 말미와 `--produce` 진입 시 `codex`/`agy` CLI를 감지(`imagedeck.detect_producers`, `shutil.which` 실측)한다. codex 미감지면 `--produce`는 **실패가 아니라 경로 전환**이다 — 수동 생산 가이드를 여정 폴더에 만들고(아래) 절차를 안내한 뒤 종료 0(+state에 `imagedeck_manual_guide` 기록). agy는 참고 감지만 한다(이미지 생산 러너는 codex 전용 — agy 이미지 생성은 미실증이라 배선하지 않음, speculative 금지).
- **가이드 = 여정 폴더 산출물**: `run/journey/09_이미지생산/이미지_수동생산_가이드.md` — 절차 5단계 + 장별 표(프롬프트 파일·최종 파일명·기대 px·**상태 실측**). `--manual-guide`로 언제든 재생성(상태 열 갱신), `--adopt`가 끝날 때마다 자동 갱신. journey 09 `_여기서-할-일.md`도 가이드 존재 시 수동 루트 안내로 바뀐다.
- **절차 요약**: ①`imagedeck_prompts/NN.md`를 이미지 생성 LLM(ChatGPT·Gemini 등)에 복붙 — **Reference roles의 레퍼런스 이미지는 채팅에 직접 첨부**(경로 문자열은 웹 LLM이 못 읽음), "저장 경로" 문구는 무시 ②생성 이미지를 한 폴더에 다운로드, **파일명은 장 번호로 시작**(`05.png`, A/B 장은 `05A.png` — png/jpg/webp 무관) ③`imagedeck --adopt <폴더> --run <run>` ④`--collect` → `--compose`.
- **adopt 수거 헬퍼**(`imagedeck.adopt`, Pillow 필수 — `pip install Pillow`): 파일명(장 번호 시작 또는 `out_name` 정확 일치)으로만 매칭하고 나머지는 unmatched 보고한다(브라우저 기본명 "image (3).png" 순서 추측 배치 금지 — 오배치 침묵 통과보다 거부가 낫다). 매칭분은 PNG 변환 + 기대 px로 비율 유지 cover-crop 리사이즈 + `out_name` 개명 후 배치. 이미 있는 장은 **교체**(replaced — produce의 skip-존재와 다른 문법: adopt는 사람이 파일을 넣은 명시 행동). `--only 3,5` 국소 처리 가능.
- **stage9(html_editable) 슬롯도 같은 원리**: `--fill-images`는 규약 경로(`run/stage9_design/slots/slide<키>_<슬롯id>.png|svg|jpg`)에 자산이 있으면 cached로 건너뛴다 — codex 미감지 시 degrade 사유와 수동 대안(직접 그 경로에 넣고 `--apply`)을 콘솔에 안내한다. 이쪽은 px 계약 없음.
- 스모크 = `W32ManualProduceRouteSmoke`(dashboard/test_smoke.py).

## 9.9 지식 체크 3+1 절차 (KC, 2026-07-24 확정 — 커밋 `e45b8ee`)

**경험설계지식이 새 참조 도메인이다** — 기존 `ref/디자인지식/`(형태·시각)과 별개로, 발주처·수혜집단이 겪는 여정·터치포인트·기회정의를 다루는 `ref/기획지식/경험설계/`을 도입했다. 지식 pull은 여전히 search-first(§2 원칙과 동일 — 기계 자동주입 아님, 세션이 `obsidian_search`로 능동 조회).

- **① 기획 입구**: `decision` 관문 진입 전 message_map 핸드오프 프롬프트가 `ref/기획지식/메시지설계/`·`ref/기획지식/경험설계/` pull 요구 문구를 동봉한다(`message_map.knowledge_pull_text`). 반영한 카드는 message_map.json의 기존 문자열 필드(전략 축 message·근거 슬롯 desc)에 대괄호 슬러그 인용으로 남긴다 — 스키마 변경 없음.
- **② 디자인 입구**: 기존 W27 P1a(§9.6 "(b+) 레퍼런스 실물 수집")가 이 자리를 이미 담당 — `refine --collect`가 `knowledge_cards`→카드 `examples:`→`source:` 순으로 레퍼런스 실물을 `run/design_refs/knowledge/`에 수집한다. KC는 이 기존 절차를 ①·③과 같은 3+1 모델의 한 지점으로 재확인할 뿐 신규 구현이 아니다.
- **③ 산출 출구**: `imagedeck_ack` 관문 직전 `imagedeck_review.md`(검수 scaffold)에 "지식 대조" 섹션이 자동 삽입된다(`imagedeck._knowledge_check_lines`) — 테마 카드 기준 역검사(강조색 과다·여백·위계)와 여정 논리 대조를 사람이 체크한다.
- **발동 = 단계 전환 1회**(반복 재발동 없음 — 매 `go`마다 다시 뜨지 않는다). **프로파일 연동**(`gates.json`, §9.8 위·`REHEARSAL_FRICTIONS_W31.md` 관문 다이얼과 동일 축): `standard`(기본)=①③ 수행·`express`=전부 생략(속도 우선)·`full`=③에 장별 샘플링 심화 문항 추가.
- **`검토_체크.md` 항목**: `decision`(①)·`imagedeck_ack`(③) 관문의 검토_체크.md에 지식 체크 확인용 정보 체크박스가 덧붙는다 — **판정에는 관여하지 않는다**(검토 완료/건너뛰기 판정과 별개, 순수 확인용).
- **온디맨드**: 위 3지점 밖에서도 사용자가 세션에게 **"지식 체크"**라고 트리거하면 그 자리에서 즉시 pull·대조를 수행한다(코드 트리거가 아니라 세션 관례 — 3고정 지점 + 1 온디맨드 = "3+1").

### 9.9.1 지식 원장 읽는 법 (`지식_사용.md` — W32 마찰30 개정)

원장 정본은 `run/knowledge_ledger.json`, 사람이 읽는 파생 뷰는 각 journey 단계 폴더의 `지식_사용.md`다(신설 경위 = `CONTEXT/JOURNEY.md` R11③). **덱에 반영된 지식은 두 종류이고 뷰에서 절이 갈린다**:

- **단계별 기록(pull)** = 세션이 vault를 조회해 쓰고 `knowledge_used`로 **신고**한 것. 카드마다 vault 실제 폴더를 병기한다.
- **구운 지식(baked)** = 조각(piece) 카탈로그에 **이미 구워져 있는** 원전 원칙. 조회 이벤트가 없어 pull 채널로는 안 잡히지만 장표에는 반영돼 있다(예: 목차 조각의 해소 근거 배지 = `[[목차는-상대의-두려움-목록이다]]`). 덱이 실제로 쓴 조각에서 **자동 도출**하며 신고물이 아니다 — 그래서 절을 분리해 표기한다. 관문 검토자가 "이 표기 왜 붙었지"의 출처를 여기서 찾는다. pull 기록이 0건이어도 표시한다(그때가 구운 지식이 **유일한** 반영 흔적이다).

두 가지 표시를 읽을 줄 알아야 한다:
- **⚠️ 1차 범위 밖** — 그 단계에 지정된 pull 폴더 밖에서 가져온 카드. **열람은 자유이므로 그 자체는 잘못이 아니다**(감사 표시일 뿐). 다만 정당한 참조가 매번 찍히면 경고가 무뎌지므로, 범위는 `pipeline.config.json`의 `knowledge_stages` 표에서 조정한다 — 2026-08-02 기준 기획지식 계열 4단계는 루트 `기획지식`을 포함한다(3WR 계열 핵심 카드가 하위 폴더가 아니라 루트에 있다는 vault 실측 반영). 판정이 prefix 매칭이라 **루트를 넣으면 하위 폴더도 전부 범위 안**이 된다.
- **⛔ 강등: vault 실물 미확인** — 카드 이름으로 vault에서 파일을 못 찾았다는 뜻이고 **지식으로 인정하지 않는다**(`status`/`go`의 지식 줄에도 건수·이름이 표면화된다). 실측된 원인 1위는 **유령노트**(Obsidian 인덱스에는 있는데 디스크에 `.md` 파일이 없음 — 메모리 `obsidian-mcp-md-extension-trap` 계열). 이때는 vault를 고쳐야 한다: 인덱스에서 본문을 회수해 실제 파일로 다시 쓰고, **디스크 실물로 대조**한다(인덱스는 이 상황에서 근거가 못 된다).

## 9.10 외부 콘텐츠 인입 규약 (구 DF7 — lecture 등)

강의 덱(`<개발 원본 전용 경로>`) 등 이 프로젝트 밖 콘텐츠를 만들 때도 **엔진은 이 저장소가 SSOT**다 — 엔진 함수를 조각으로 빌려오지 않는다. 정문은 **`start --brief` 인입 → 표준 공정(go) → `imagedeck --export DEST` 반출**뿐이다(memory `lecture-deck-reuses-hun_proposal-engine`: 엔진SSOT=hun_proposal·콘텐츠/트리거SSOT=외부 프로젝트).

- **포맷 정본**: `<개발 원본 전용 경로>` — 외부 콘텐츠를 브리프로 어떻게 정리해 넣을지의 계약.
- **금지선 4개**(강의 덱 마찰 L3·L8이 실측한 우회로 — `CONTEXT/LECTURE_DECK_FRICTIONS_2026-07-24.md`): ①엔진 함수 직접 호출(임포트해서 조각만 쓰기) ②수동 codex 호출(정규 경로 `imagedeck --produce` 밖에서 샌드박스 우회) ③산출물 손 수정(`deck.images.html` 등 — compose 재실행에서 소실, §9.8.2 "마무리 오버라이드" 채널이 정식 답) ④수동 사본 복사(엔진 산출물을 손으로 다른 저장소에 복사 — 재생성분이 사본에 반영 안 돼 조용히 낡음, 정식 답은 `imagedeck --export DEST`).

## 9.11 발표용 덱 래퍼 `tools/deckify.py` (2026-08-09 — 파이프라인 우회 통로)

**밖에서 이미 만들어진 HTML**(강의 조판 등 — 이 공정을 밟지 않은 산출물)을 발표 표면으로만 올린다. run·storyline·스킨·관문·대시보드와 **결합 0**이다. 발주 정본 = `<개발 원본 전용 경로>`.

```bash
python tools/deckify.py 조판_전체.html --notes _발표노트.md --font-dir _assets/fonts -o 발표용덱.html
```

- **장 수확**: 기본은 `<body>` 직계 자식 = 1장(`<deck-stage>` 계약과 같은 축). `--split .클래스`(`.page` 안의 `section.slide` 같은 계열 — 중첩은 바깥쪽만)·`h2`·`hr`도 있다.
- **자기완결화**: `<img src>`·`srcset`·`poster`·CSS `url()`이 가리키는 **로컬 파일을 전부 data URI로 인라인**하고, 로컬 `<link rel=stylesheet>`도 본문으로 끌어온다. 외부 참조가 하나라도 남으면 "발표용 단독 파일"이 아니다 — **산출물이 커지는 것은 부작용이 아니라 요구사항**이다(예시강의 60장 = 이미지 27.6MB + 폰트 3.7MB → 41.9MB). 못 찾은 참조·남은 원격 참조는 조용히 넘기지 않고 콘솔에 표면화한다.
- **시작 런처**(기본 켜짐 · `--no-launcher`로 끔): 파라미터 없이 열면 "강사 화면 / 전면(학생) 화면" 선택 화면이 뜬다. 종전 운영의 런처는 **별도 페이지 + 서버**였는데(`데모데이_정본/index.html` 옆에 `서버시작.bat`), 단일 파일 계약에서는 그 방식을 쓸 수 없다. ⛔ **주소 이동으로 역할을 바꾸지 않는다** — `file://`에서 `location.search`/`location.href` 대입이 통하지 않는 것을 실측했다(주소가 그대로였다). 역할은 `window.__deck.setRole()`로 **그 자리에서** 바뀌고, 새 창에는 BroadcastChannel 방송(`assign`/`ask` 양방향)으로 건넨다 — 쿼리가 지워져도 도착한다. `?present`/`?clean`은 **입구 힌트**로만 남는다(종전 URL 그대로 유효). 팝업이 막히면 "파일을 한 번 더 열어 그 창에서 전면을 고르라"고 안내한다(서버 없이 되는 길). 검토물(`deck.html`·`deck.images.html`)에는 **붙지 않는다** — `viewer.launcher_block()`은 opt-in이다.
- **확대 짚기**(기본 켜짐 · `--no-zoom`으로 끔 · 2026-12-09): `Z`로 장을 키우고(기본 2배, 켠 동안 휠 = 1.5~4배, `Esc` = 끄기) **마우스가 장의 어디에 있느냐가 확대 화면의 중심**이 된다. ZoomIt · PowerToys 같은 화면 도구는 마우스가 있는 화면에만 그려서, 강사 창을 보며 짚으면 프로젝터에는 안 나온다 — 그래서 덱 안에 넣었다. **강사 창(present)은 확대하지 않고** 장 전체 위에 청중에게 보이는 영역을 주황 틀로 그린다(노트 · 다음 장은 그대로). **전면 창(clean)이 실제로 확대**되고, 강사 창이 `deck-zoom-<경로해시>` BroadcastChannel로 보낸 `{s, cx, cy}`를 따른다. 역할 없는 한 창이면 그 창이 직접 확대된다. 장을 넘기면 풀린다. 구현은 활성 장 요소에 `transform` + `clip-path`(벤더 수정 없음). ⚠️ 장 그림이 1920 래스터면 2배 이상에서 조금 흐려진다. 움직이는 장에서 → 는 여전히 단계에 쓰인다(확대한 채 단계를 넘길 수 있다). 검토물에는 붙지 않는다 — `viewer.zoom_block()`은 opt-in.
- **리모컨 키**(2026-12-09): ↓ = 다음 · ↑ = 이전 · Tab = 확대(Z). ↑/↓만 보내는 리모컨이 있다(사용자 리모컨 실측 - 벤더는 ↑/↓를 썸네일 포커스 때만 쓴다). Tab은 그냥 두면 포커스가 단추 사이를 돈다. `viewer.remote_block()`이 창 capture 단계에서 원래 키를 끊고 바꾼 키를 **body에** 다시 쏜다 — window에 쏘면 움직이는 장의 capture stopPropagation이 벤더 넘김을 막지 못해 단계를 건너뛴다(실측).
- **R = 이 장 다시 재생**(2026-12-09 사용자 요청): 벤더의 R("처음 장으로")을 대신한다. **처음 장으로 가는 키는 없앴다**(`Home`도 막는다 - 같은 날 사용자 요청). End · 숫자 키 · 썸네일은 그대로. 움직이는 장은 motion_deck 엔진이 받는 `slidechange`를 **document에만** 쏴서 그 장을 처음부터 다시 연다(deck-stage에 붙은 동기화 · 노트 · 확대는 받지 않는다). 그 밖의 장은 CSS 애니메이션을 처음부터. 강사 창이면 `deck-replay-<경로해시>`로 전면 창도 같이 다시 재생한다. `remote_block()` 안에 있다.
- **폰트**: `--font 가족:굵기:경로`(반복) 또는 `--font-dir`(`<가족>-<굵기>.woff2` 규약 폴더). **서브셋은 하지 않는다**(fontTools 미도입). 이름으로만 부르는 폰트는 미설치 기기에서 조용히 폴백해 자간·굵기가 틀어지므로, 고정 px 캔버스에서는 임베드가 안전하다.
- **발표자 노트**: 강사노트 md의 `### N. 제목` 블록만 수확해 장 번호로 맞춘다(§9.8 "발표자 노트"의 `speaker_notes_block`에 넘긴다). 시간 배분 표·`# 파트명` 구획은 버리고, 제목 줄은 남긴다(배분 시간 마커가 거기에만 있다). 패널은 **인라인 마크다운 3종**(`**굵게**`·`` `코드` ``·`*기울임*`)만 태그로 바꿔 그린다 — `**`는 장식이 아니라 "이 대목을 강조해 말하라"는 강사 지시라 원문에서 뺄 수 없고, 표시 계층에서 해석하는 게 맞다. 실측 범위가 인라인뿐이라(예시강의 60블록: 굵게 219·코드 4·기울임 1 / 링크·리스트·제목·인용 0) **마크다운 파서를 끌어오지 않는다** — 정규식 셋이다. ⚠️ HTML 이스케이프가 **먼저**고 그다음이 마크다운 치환이다(뒤집으면 노트 안의 `<`·`&`가 태그로 샌다). 줄바꿈 보존은 종전 그대로. **`--notes`는 선택**이고 **부분 작성 상태를 견딘다** — 60장 중 몇 장만 쓰였어도 돌고, 빠진 장은 빈 채로 둔다. ⛔ `message`·`evidence`로 노트를 **합성하지 않는다**(가짜 노트가 박힌다). `op_cue`(운영 큐)도 층이 달라 자동 병합하지 않는다.
- ⚠️ **상속 사슬 되잇기**(실측 결함, 예시강의 60장): 원본이 `body{font-family:…}` 하나로 서체를 정하는데, 장이 `<deck-stage>` 슬롯 안으로 들어가면 **그 상속이 끊긴다** — 상속은 평탄화 트리를 따르고 벤더 `:host`가 `font-family`·`color`를 명시하기 때문이다. 눈에 잘 안 띄는 게 더 나쁘다(비슷하지만 다른 서체로 조용히 조판되고, 고정 px + `overflow:hidden`이라 잘림으로 번진다). deckify가 원본의 `body`/`html`/`:root` 상속 선언을 `deck-stage > *`에 되돌려 놓는다. `color`는 못 찾아도 `#000`을 박는다 — `:host{color:#fff}`가 남으면 흰 바탕에 흰 글씨가 된다.
- **⛔ 래스터라이즈(PNG 촬영) 경로에 붙이지 말 것** — 활성 장만 보이고 화면에 맞춰 축소돼 실물 px가 어긋난다(덱 폴더의 `_shoot_slides.py` 계열과 절대 섞지 않는다).
- **§9.10 금지선①과의 관계**: 저 금지선은 **외부 프로젝트가 엔진 함수를 조각으로 임포트해 가는 것**을 막는다. deckify는 엔진 안(`tools/`)에 있고 **명령으로 호출해 파일을 내는** 형태라 `imagedeck --export`와 같은 등급의 정문이다. 외부 저장소에서 `viewer.py`를 직접 임포트하는 것은 여전히 금지다.

### 9.11.1 움직이는 장이 낀 발표용 덱 `tools/motion_deck.py` (2026-12-07)

강의 덱(엔진 run)을 **원본 디자인 그대로** 둔 채 일부 장만 움직이게 해서 deckify로 감싼다. 1210 핵심리더 덱의 `make_발표용덱.py`를 공용으로 떼어 냈다. 원본 장 그림(`_덱빌드/_pptx/slides_본편/NN.png`)을 바탕에 깔고, 원본 `deck.html`에서 글 층을 따로 찍어(Playwright · webp) 층마다 움직인다. deckify · 원본 덱 · run은 읽기만 한다.

```bash
# 1) 후보 표(간지 · 표 · 주소 장 · 그림 아닌 장) - 장 표 초안도 쓴다
python tools/motion_deck.py --deck <덱 프로젝트> --run <엔진 run> --suggest --write-spec 장표.json
# 2) 장 표에서 고른 뒤 만들기
python tools/motion_deck.py --deck <덱 프로젝트> --run <엔진 run> --spec 장표.json -o <출력 폴더> --font-dir <Pretendard 폴더>
```

- **장 표**(JSON, 또는 같은 꼴의 `SPEC`을 둔 .py): `{"title", "dividers": "auto", "dot_color", "slides": {"N": {...}}}`. 장마다 프리셋(`cover` · `divider` · `addr` · `table-cols` · `table-rows`)을 고르거나, 층을 직접 적는다: `{"steps": k, "layers": [[이름, [고르개], "auto"|"step"|"fixed", 값, "up"|"left"|"pop"]]}`. 고르개는 원본 `deck.html`의 `#slide-N` 안 CSS 고르개이고, `"::after"`는 간지 큰 번호다. `auto`는 들어오면 값 초 뒤, `step`은 값 번째 누름이다.
- **간지는 자동**: `deck.html`의 `is-divider` 장을 찾아 넣는다. 빼려면 `"N": null`.
- **표지 · 간지 = 누름 한 번**(12-07 1209 덱에서 정함, 기본 `"press": true`): 들어오면 바탕(얼룩 · 흘러가는 낱말)만 움직이고 글은 없다. 한 번 누르면 글이 나오고(간지는 큰 번호 윤곽선이 그려진 뒤 채워진다), 다음 누름에 다음 장으로 간다. 낱말은 장 표 맨 위 `"words"`(장마다 바꿀 수 있다)이고, 간지 낱말 색은 원본 큰 번호 색이다. `"press": false`면 예전처럼 들어오자마자 글까지 나온다. `"fx": false`면 간지 바탕을 끈다.
- **실습 주소 장은 원본 그대로가 기본**(12-07 1209 「이펙트가 없는 게 좋다」): `--suggest` 초안에 넣지 않는다. 움직이려면 `{"preset": "addr"}`를 직접 적는다.
- **사용자 원칙**: 움직임은 간지와 그림이 아닌 장에만 넣는다. 그림 장은 원본 그대로 둔다. `--suggest`는 그림 장을 표에서 빼고 수만 알려 준다.
- **엔진(공용)**: 단계 점(강사 창만) · 빨리 감기(움직이는 중 → = 끝 모습, 타이머를 시간 순으로 바로 실행 + `getAnimations().finish()`) · 강사→전면 단계 방송(BroadcastChannel `mv-step-<경로해시>`) · capture 단계 keydown(남은 단계를 deck-stage보다 먼저 쓴다) · 간지 윤곽선(`::after` 글자 · 색, `measureText` 잉크 상자로 맞추기).
- **선택 끼우기 지점**: 한 덱 전용 움직임(1210의 1교시 견본 장 같은 것)은 공용에 넣지 않는다. 장 표의 `raw`(장 번호 → `<section class="mv">` 파일) · `raw_css` · `raw_js`(엔진 안에서 `HOOK[id] = {reset, enter, step}` · `later` · `count`를 쓴다)로 끼운다.
- 검증(12-07): 1210 덱을 이 도구로 다시 만들었다. 층 73개가 지금 `발표용덱.html`의 층과 픽셀까지 같고, 16장(표지 · 주소 6 · 간지 7 · 38 · 42)의 움직임 · 단계 · 빨리 감기 · 전면 창 따라가기를 Playwright 두 창으로 맞대 같음을 확인했다. 같은 날 누름 한 번 규칙을 넣고 1210을 다시 만들어 두 창으로 확인했다. 표지 · 간지 두 장씩 보았고, 들어오면 글 0 · 바탕만 · 누름 1에 글이 나오고 · 누름 2에 다음 장 · 빨리 감기와 전면 창 따라가기가 모두 맞았다.

- ⚠️ **나온 층은 전환 없이 숨긴다**(2026-12-09): 장을 처음부터 열 때(`show`) 층이 사라지는 전환을 돌리면 그게 「움직이는 중」으로 잡혀, R(다시 재생) 바로 뒤의 → 가 단계가 아니라 빨리 감기에 쓰였다(1210 덱에서 발견 · 1209 덱으로 전후 비교 확인).

## 10. 종장 공정 상세 — stage9 · 평가 · 파생 (전부 `go`/`ship` 내부)

**stage9 = 렌더 후 비전 정련** (표준 공정, 옵션 아님). `deck.json` 본문(사실·수치·검토게이트) 불변, override는 append-only+css(SSOT 가드).

- **입력 4원천**: deck.json + 디자인 가이드(규칙층) + **스크린샷**(`stage9` 번들이 `deck.html`을 래스터해 `<run>/assets/slides/slide-NN.png`로 굽고 경로를 실첨부 — direct=세션이 Read / secure=사람이 첨부. playwright 없으면 "스크린샷 없음 — 텍스트만으로 판단 중"을 번들에 명시) + **design_brief.json**(의사결정 게이트 산출물 — 출력모드·스킨·리듬·이미지 슬롯 계획. 사람이 파일을 직접 수정하는 게 편집 UI).
- **디자인 게이트 2계층**(`gating_report.design_checks`): 정적 파싱(렌더 매회) + **브라우저 실측**(`design_checks.browser` — `stage9 --apply`·평가 직전에만. 오버플로 px·슬롯↔본문 겹침. playwright 없으면 `unmeasured` — 가짜 pass 없음).
- **이미지 슬롯**: `mood|conceptual|evidence` Codex 생성(`--fill-images`, 단발 위임 가능 — tier 무관). **생성된 evidence는 가시 딱지 "AI 생성 예시"**(W27 D6: 금지→표시 전환 2026-07-15) — 실자산 교체 또는 사람의 `generated_resolved` 기록 전까지 딱지가 남고 ship이 잔존 수를 표면화한다. 수급 route = `codex_gen|user_asset|client_asset|web_sample`(design_spec `source_route`, web_sample은 출처 URL 기록).
- **승인 전 LLM 평가**: stage9 후 평가 번들 → `deck_review.md` 수거(계약 검증 통과 필수 — 파일 존재≠평가) → 디자인 게이트의 판단 자료.
- **채점(review_badges) = 디자인 지표 재활용(W31 R9)**: `gating_report.json.review_badges`(장별 발산추천/충실/밋밋 판정)는 A5 회의 라운드의 품질 신호이자, 점수 낮은 장을 B1~B2(배경이미지 생성 권장·디자인지식 적용 대상)로 전달하는 지표다. 발산 팬아웃·복붙 병합 등 나머지 divergence 기계·대시보드 발산 라우트는 W31에서 초보자용 강의 자원으로 Reuse 격리됨 — 채점만 여정에 존치.
- **`ship` 파생물**: `--pptx --pptx-mode image`(승인 HTML의 슬라이드 사진 — 편집불가·확정본) / `native`(편집용). ~~`--cinematic`~~은 W31에서 폐기(scripts/cinematic.py와 함께 Reuse 격리).
- **테마 라벨**: **기본=`core`(중립 코어·무채 — go/render/stage9의 `--pack` 기본값, NORTHSTAR 결정 11·W20)** · 격리 하우스(`house_a`·`house_b` — W31에서 `<개발 원본 전용 경로>`로 완전 이전, 로컬에 `packs_excluded/` 없음·참조 금지) · 스킨: 오렌지=`quartz`/`quartz_guide`(가이드) · 강의=`lecture`+`lecture-dark`. 새 하우스 스타일(창고 외부 이식) 추가 = `add-skin --source <ref.pptx|pdf> --id <id>` (`SKIN_INTEGRATION.md`).
- **브랜드 크롬(W22)**: 스킨/design_brief의 `brand`(클라이언트·제안사 로고 — 실자산 필수·생성 금지)를 렌더러 `_frame`이 매 장 크롬으로 삽입. 디자인 적용(stage9/wireframe --apply)이 design_brief.skin+brand를 자동 승계.
