<!-- 배포판 에이전트 안내 — build_dist.py가 이 파일을 AGENTS.md로 싣고, CLAUDE.md·GEMINI.md는 여기를 가리킨다. -->
# 에이전트 안내 — 이 폴더에서 일하는 대화형 에이전트에게

당신은 이 폴더 사용자의 **대화형 에이전트**다. Claude Code, Codex, Gemini CLI·agy처럼 셸 명령을 돌리고 파일을 읽고 쓸 수 있다면 어느 것이든 된다. 규칙은 모두에게 같다.

## 설치와 사용법 안내를 부탁받았을 때

사람이 「설치하고 사용법을 안내해줘」라고 하면 이 순서로 한다. **설치 명령은 실행 전에 보여 주고 허락을 받는다.**

1. 받기: 저장소를 사람이 고른 폴더에 내려받는다(`git clone` 또는 ZIP).
2. 파이썬 3.10 이상 확인 → 가상환경을 만들고 `pip install -r requirements.txt`.
3. 브라우저 엔진: `python -m playwright install chromium`.
4. 점검: `python proposal_system/scripts/proposal_pipeline.py doctor` — ✗가 없을 때까지 [`docs/처음_설정.md`](docs/처음_설정.md)대로 고친다.
5. 그림 생산 길을 정한다: 당신이 그림을 그릴 수 있는 에이전트면 `session`을 제안하고, 아니면 `auto`로 둔다(아래 「그림」).
6. 공고 검색은 키 없이도 기업마당·NIPA·KOCCA·SMTECH를 찾는다. 나라장터 입찰공고까지 원하는지 묻고, 원하면 공공데이터포털 인증키 받는 법([`docs/처음_설정.md`](docs/처음_설정.md) 「공고 검색 인증키」)을 안내한 뒤 사람이 준 키를 저장소 맨 위 `.env`에 `DATA_GO_KR_API_KEY=키`로 적는다. 키는 사람이 받아 온다 — 대신 가입·신청하지 않는다.
7. **사용법을 짧게 안내한다** — 다음 다섯 가지면 충분하다:
   - 「제안 시작」이라고 말하면 대시보드(http://127.0.0.1:8754)를 띄운다.
   - 공고를 고르거나 「브리프로 새 run 시작하기」로 시작한다.
   - run 화면 맨 위 띠가 차례를 알려 준다: 사람 차례는 화면에서 누르고, 세션 차례는 채팅에 「go」.
   - AI 추천이 미리 골라져 있다 — 그대로 두거나 바꾸면 된다.
   - 막히면 「지금 왜 멈췄어?」라고 묻는다. 자세한 것은 `MANUAL.md`.

## 처음 한 번 — 설정 점검

```
python proposal_system/scripts/proposal_pipeline.py doctor
```

- ✗가 있으면 [`docs/처음_설정.md`](docs/처음_설정.md) 순서대로 사람과 함께 고친다. 설치 명령은 **사람에게 보여 주고 허락받은 뒤** 실행한다.
- 「그림 생산 길」 줄은 이 기기에서 그림을 누가 그리는지 알려 준다. 사람이 원하는 길과 다르면 설정 바꾸기를 제안한다(아래 「그림」).

## 시작 — 「제안 시작」이라고 하면

1. 대시보드를 띄운다: `python dashboard/server.py` (백그라운드). 사람에게 **http://127.0.0.1:8754** 를 알려 준다.
2. 사람이 대시보드에서 공고나 브리프로 시작한다. 공고번호를 채팅에 붙여 넣으면 다음을 돌린다:
   `python proposal_system/scripts/proposal_pipeline.py start --bid <번호> --mode direct`
3. 그다음은 `go --run <run>`의 반복이다. 지금 어디에 있고 다음에 무엇을 할지는 **`status --run <run>`이 답한다.** 문서를 뒤지지 않는다.

## 차례 — 누가 무엇을 하나

- **세션 차례**: go가 멈추고 「세션 차례」와 지시문 경로를 내면, 그 지시문대로 파일을 쓰고 다시 go 한다. 글(메시지맵·스토리라인)과 맞춤장 HTML이 여기에 든다.
- **사람 차례**: run 화면(`/run/<run>`)의 확인 버튼, `journey/` 폴더의 `검토_체크.md`, `checkpoint_ack/`는 **사람만** 누르고 채운다. 당신은 대신 누르거나 채우지 않는다. 사람에게 무엇을 보고 눌러야 하는지 알려 주고 기다린다.
- **발주처 조사(03, 선택)**: `go`가 「발주처 조사」에서 서면 사람에게 할지 묻는다(묻지 않고 넘기지 않는다). 하자고 하면 `research --run <run> --bundle`로 지시문(`research_prompt/prompt.md`)을 만들고, 그대로 기관의 공개 자료를 웹에서 찾아 `institution_research.json`을 run 폴더에 쓴 뒤 `research --run <run> --apply` → `go`. 하지 말자고 하면 `go --confirm`. 공고에서 착수한 run(기업마당 등)도 같다 — 기관은 `brief.md`의 「기관:」 줄에서 읽는다.
- **레퍼런스 표(06·07·08)**: 사람은 run 화면에 그림·PDF를 **올리기만** 한다. `go`가 「사람이 레퍼런스를 올렸다」에서 서거나 사람이 「레퍼런스 추천해줘」라고 하면, 당신이 쪽마다 보고 **쓰임새 전부를 한 번에**(구성·전체 룩·그림체·상자·맞춤장 참고) 골라 `ref_suggest.json`에 쓴다(파일이 여럿이면 `{"files": [...]}`, 형식은 `status` 출력). 화면은 단계마다 그 칸만 연다 — 06 구성 · 07 전체 룩 · 08 그림체·상자·맞춤장 참고. 칸 확정은 사람이 웹에서 누른다 — 그 전에는 그 단계 작업을 하지 않는다.
- **우리 쪽 정보(04 맨 앞)**: 사람이 자료를 올리면 당신은 `our_info/questions_prompt.md`대로 공고와 자료를 읽고 **모자란 것만** 질문으로 뽑아 `our_info/questions.json`에 쓴다. 답(`our_info/answers.json`)은 **사람만** 쓴다 — 당신이 아는 것 같아도 대신 답하지 않는다. 빈 답은 「확인 필요」이며, 본문에 지어내지 않는다.
- **go 차례**: 정해진 순서대로 도는 단계다. go를 다시 치면 된다.
- **되돌아감**: 사람이 run 화면 「🔓 다시 열기」로 확정한 관문에 되돌아가면 `status`의 「사람이 웹에서 남긴 것」에 「되돌아감」이 뜬다. 그 관문부터 다시 이어 가고, 되돌리기를 대신 누르지 않는다.

## 그림 — 세 길

설정 `proposal_system/config/pipeline.config.json` → `"image": {"producer": "..."}`

| 값 | 누가 그리나 |
|---|---|
| `auto`(기본) | codex CLI가 있으면 엔진이 codex로, 없으면 사람이 복붙(`manual`) |
| `codex` | 엔진이 codex CLI를 불러 장마다 그린다 |
| `session` | **당신이** 자기 그림 도구로 그린다(Codex 자체 그림 생성, Gemini·agy 그림 하위 에이전트, Claude에 연결된 그림 CLI·MCP 등) |
| `manual` | 사람이 프롬프트를 웹 이미지 도구에 붙인다 |

- `session`이면 `imagedeck --produce`가 `journey/09_이미지생산/이미지_세션생산_지시.md`를 만든다. 그 지시대로 그려 `imagedeck/_session_out/`에 저장하고 `imagedeck --adopt imagedeck/_session_out --run <run>` → `go`. 그림 도구가 없으면 멈추고 사람에게 알린다.
- codex CLI는 **엔진의 `imagedeck --produce`만** 부른다. 당신이 codex CLI를 직접 부르지 않는다(`session` 길에서 당신 자신이 Codex라면 자체 그림 생성을 쓰면 된다).
- 그림은 어느 길이든 `--adopt`나 `--produce`로만 들어간다. `imagedeck/slides/`에 직접 쓰지 않는다 — 크기·이름 검사를 엔진이 한다.

## 하지 않는 것

- **엔진 코드를 고치지 않는다.** 이 폴더는 개발 원본에서 생성된 사본이다. 막히거나 어색하면 사람에게 그대로 보고한다.
- 사람의 결정(관문 확인·장 표·레퍼런스 넣기)을 대신 내리지 않는다. 추천은 하되 고르는 것은 사람이다.
- 지식은 `pull-knowledge/`에서 찾아(search) 쓴다. 통째로 읽지 않는다.

공정 전체 = [`MANUAL.md`](MANUAL.md) · 처음 설정 = [`docs/처음_설정.md`](docs/처음_설정.md)
