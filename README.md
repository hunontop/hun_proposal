# hun_proposal — 요구사항에서 잘 디자인된 덱까지

브리프나 나라장터 공고를 넣으면 **장 내용 → 배치 → 디자인 → 잘 디자인된 HTML 덱**까지 만들어 주는 반자동 제안서·발표 덱 공정입니다.
글과 배치와 그림은 대화형 AI 에이전트가 만들고, **사람은 정해진 자리에서 웹 화면으로 보고 고르고 확인**합니다.

- **어떤 에이전트든** — Claude Code · Codex · Gemini CLI · agy 등 셸과 파일을 다루는 에이전트면 됩니다. 안내는 [`AGENTS.md`](AGENTS.md) 하나를 모두가 읽습니다.
- **결과물** — 1차는 HTML 덱, 필요하면 PPTX로 내보냅니다.
- **어디에 두든 실행** — 경로가 박혀 있지 않은 자립 폴더입니다.

## 무엇이 다른가

- **14단계 여정과 run 화면** — 공고 고르기부터 승인까지 단계마다 폴더와 웹 화면이 있고, 맨 위 띠가 지금 누구 차례인지(사람 · 에이전트 · 자동 진행) 알려 줍니다. AI 추천이 미리 골라져 있어 사람은 확인하거나 바꾸기만 합니다.
- **사람 관문은 사람만** — 내용 확정·디자인 승인 같은 확인은 사람이 누를 때만 열립니다. 확정 뒤에 고치면 관문이 다시 열립니다.
- **맞춤장 밑그림 → 그림** — 장마다 배치와 글을 먼저 HTML로 정확히 짜고(맞춤장), 그 캡처를 「배치 정답」으로 붙여 같은 배치의 그림으로 다시 그립니다. 그림의 표현력과 글자·배치의 정확성을 함께 얻는 길이고, 본문 장의 기본 추천입니다.
- **레퍼런스를 쓰임새대로** — PDF나 그림을 올려 전체 룩 · 그림체 · 상자 모양 · 구성(배치)으로 나눠 씁니다. 쪽의 일부만 네모로 잘라 넣을 수도 있습니다. 테마는 레퍼런스에서 읽어 온 적용안이나 준비된 테마 01~11, 맞춤 테마(CSS·배경 그림) 중에서.
- **그림 생산 세 길** — 엔진이 Codex CLI로 자동 생산 · 쓰는 에이전트가 자기 그림 도구로 직접 · 사람이 웹 이미지 도구에 복붙. 어느 길이든 크기와 빠진 장을 엔진이 검사합니다.
- **완성 뒤 자유 수정** — 완성 덱에서 특정 장을 엔진 틀 밖에서 고쳐도 원본은 보존되고, 전후를 비교하며 되돌릴 수 있습니다.
- **지식은 당겨 쓴다** — 기획·디자인 노하우를 자동 주입하지 않고 [`pull-knowledge/`](pull-knowledge/)의 카드를 필요한 단계에서 찾아 쓰며, 무엇을 썼는지 원장에 남깁니다.
- **지어내지 않는다** — 확인이 필요한 곳은 「검토요망」으로 남기고, 생성한 예시 그림에는 「AI 생성 예시」 딱지를 붙입니다. 확정한 글과 숫자는 디자인 단계가 바꾸지 못합니다.

## 시작하기

### 가장 쉬운 길 — 에이전트에게 맡기기

쓰는 대화형 에이전트(Claude Code · Codex · Gemini CLI · agy 등)에게 이렇게 붙여 넣으세요.

```text
https://github.com/hunontop/hun_proposal 을 내 컴퓨터에 설치하고, 점검까지 마친 다음 사용법을 안내해줘.
```

에이전트가 내려받기 → 파이썬 패키지·브라우저 엔진 설치 → 점검(`doctor`)까지 하고, 어떻게 쓰는지 알려 줍니다.
설치 명령은 실행 전에 보여 주고 허락을 받습니다. 그다음부터는 에이전트에게 **「제안 시작」**이라고 말하면 됩니다.

### 직접 설치하기

1. **설치·점검** — [`docs/처음_설정.md`](docs/처음_설정.md) 순서대로(파이썬 패키지 · 브라우저 엔진 · 에이전트 고르기 · 그림 생산 길 · 공고 검색 인증키). 막히면 언제든:

   ```powershell
   python proposal_system/scripts/proposal_pipeline.py doctor
   ```

2. **에이전트를 이 폴더에서 열고** 「제안 시작」이라고 말합니다. 에이전트가 대시보드(http://127.0.0.1:8754)를 띄웁니다.
3. 대시보드에서 공고를 고르거나 「브리프로 새 run 시작하기」 → 이후는 run 화면과 채팅으로 진행합니다.
   검색 칸 하나가 기업마당·NIPA·KOCCA·SMTECH 공고를 **키 없이** 찾습니다. 나라장터 입찰공고까지 함께 찾으려면 공공데이터포털 인증키를 넣으세요(받는 법 = [`docs/처음_설정.md`](docs/처음_설정.md) 「공고 검색 인증키」).

에이전트 없이 쓰려면 `secure` 모드 — 지시문을 복사해 웹 LLM에 붙이고 답을 다시 붙여 넣습니다.

전체 사용법 → **[`MANUAL.md`](MANUAL.md)** · 구조 도식 → [`docs/architecture.svg`](docs/architecture.svg)

## 직접 명령으로 — 동사 셋

```powershell
python proposal_system/scripts/proposal_pipeline.py start --brief <요구사항.md> --mode direct   # 또는 --bid <공고번호>
python proposal_system/scripts/proposal_pipeline.py go --run <run>       # 다음 멈춤까지. 몇 번 쳐도 안전
python proposal_system/scripts/proposal_pipeline.py status --run <run>   # 지금 위치와 다음 한 줄
python proposal_system/scripts/proposal_pipeline.py ship --run <run> [--pptx]
```

## 공고 수집 (명령으로, API 키 없이)

대시보드 검색 칸이 같은 수집기를 씁니다. 명령으로 따로 모으려면:

```powershell
python tools/gongo_search.py "소셜벤처" --max-pages 5 -o 수집.jsonl          # 기업마당 키워드 검색 → JSONL
python tools/gongo_search.py detail <공고URL> --download-dir attachments/   # 상세 + 첨부
```

vendored [ir-search](tools/ir_search/)(MIT) 기반. 첫 실행에서는 수집한 공고가 0건입니다.

## 잘 됐는지 확인

```powershell
python dashboard/test_smoke.py     # 회귀 시험(네트워크 없음) — OK (skipped=N)이면 정상
```

skip은 이 사본에 없는 원본 전용 검증과, 브라우저 엔진이 없을 때의 실측 검증입니다.

## 라이선스

MIT — [`LICENSE`](LICENSE). 서드파티 고지는 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
