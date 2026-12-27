<p align="center">
  <img src="web/botzip.svg" width="80" alt="">
</p>
<h1 align="center">봇집 · Botzip</h1>
<p align="center"><strong>쓰던 봇을 한 방에 초대해 함께 일하세요.</strong></p>
<p align="center">
  <a href="https://github.com/kingmin8768/botzip/actions/workflows/ci.yml"><img src="https://github.com/kingmin8768/botzip/actions/workflows/ci.yml/badge.svg?branch=main" alt="Botzip checks"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/Python-3.10%2B-25658c" alt="Python 3.10+"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-087869" alt="MIT"></a>
</p>
<p align="center"><a href="README.en.md">English</a> · <a href="examples/README.md">내 봇 연결</a> · <a href="CONTRIBUTING.md">기여하기</a> · <a href="SECURITY.md">데이터 보호</a> · <a href="https://github.com/kingmin8768/botzip/releases">릴리스</a></p>

봇집은 내 컴퓨터에서 실행하는 1인용 채팅 작업실입니다. 방마다 필요한 봇을 초대하고 `@이름`으로 직접 부르세요. `@메인`에게 일을 나눠 맡기면 각 봇의 답과 종합 결과가 같은 방에 남습니다.

Botzip brings your own bots, models and devices into local project chats. [Read the English guide →](README.en.md)

![동네 책방 프로젝트에서 폴더봇으로 행사 자료를 찾고 글자봇으로 안내 문구 길이를 확인한 화면](docs/chat.png)

<details>
<summary>지식 그래프와 모바일 화면 보기</summary>

![Knowledge graph for a fictional book club](docs/graph.png)

<p align="center">
  <img src="docs/mobile.png" width="35%" alt="Mobile chat">
  <img src="docs/mobile-graph.png" width="35%" alt="Mobile knowledge graph">
</p>
</details>

## 로그인 없이 시작하기

**Python 3.10 이상**과 웹 브라우저가 있으면 됩니다. 기본 허브에는 패키지 설치나 API 키가 필요 없습니다. [소스 ZIP](https://github.com/kingmin8768/botzip/archive/refs/heads/main.zip)을 받았다면 압축을 풀고 `hub.py`가 있는 폴더에서 마지막 줄만 실행하세요.

```sh
git clone https://github.com/kingmin8768/botzip.git
cd botzip
python hub.py
```

1. [로컬 작업실](http://127.0.0.1:8765)을 여세요. 채팅 목록이 먼저 보이면 **프로젝트 대화방**을 선택합니다.
2. **프로젝트 폴더 살펴보기**를 누른 뒤 전송하세요. 기본 프로젝트는 명령을 실행한 폴더입니다. 소스 폴더에서는 `docs`, `examples`, `tests`, `web` 등이 보입니다.
3. 같은 단체방에 `독서 모임 → 열린다 → 토요일 오후 3시`를 보내세요. **지식 그래프**에서 관계를 선택하면 원문을 확인할 수 있습니다.
4. [글자봇 연결 예제](examples/README.md)를 따라 첫 HTTP 봇을 추가해 보세요. 이 단계까지는 AI 계정이 필요 없습니다.

Windows에서는 `py -3 hub.py`, macOS와 Linux에서는 `python3 hub.py`로도 실행할 수 있습니다. 포트가 사용 중이면 `python hub.py --port 0`을 실행하고 터미널에 표시된 주소를 여세요. 종료하려면 터미널에서 Ctrl+C를 누르세요.

방과 봇을 찾을 때는 **Ctrl+K** (Mac은 **⌘K**)를 누르세요. 답변 옆 복사 버튼으로 내용을 가져오거나 책갈피 버튼으로 지식 그래프에 저장할 수 있습니다.

## 사용할 기능 고르기

| 하고 싶은 일 | 필요한 준비 |
| --- | --- |
| 폴더 조회, 메모, 지식 그래프 | 로컬 허브만 실행 |
| `@메인` 업무 분담 | 기본 Codex CLI 로그인 또는 해당 방에 연결한 구독·모델 API와 배정 가능한 봇 |
| 쓰던 봇 직접 호출 | [구독 CLI·ACP](docs/subscriptions.md), [MCP 도구](docs/outbound-mcp.md) 또는 [HTTP API](examples/README.md) |
| 다른 기기에 작업 요청 | [기기별 SSH와 허용 작업 설정](docs/devices.md) |
| 외부 앱에서 요청을 받고 답변 | [로컬 MCP 수신함](docs/local-bridge.md) 또는 [외부 에이전트 워커](docs/agent-relay.md) |

외부 연결은 서비스별 계정, 권한과 실행 환경에 따라 동작합니다. 내장 dots에는 Python 3.11 이상이 필요합니다. **연결 확인** 후에는 개인톡에서 실제 답이 돌아오는지도 확인하세요.

### 프로젝트와 방

- **프로젝트**에 작업 목표와 우선 작업 폴더 하나를 지정합니다. 로컬 Codex는 그 폴더에서 읽기 전용으로 시작합니다.
- **추가 신뢰 폴더**는 로컬 Codex에게 참고할 수 있는 경로로 전달됩니다. **참고 폴더**는 폴더봇이 하위 폴더 목록을 조회할 수 있습니다. 이 설정은 봇집이 작업에 제공할 경로와 목록을 정합니다. OS 파일 권한과 Codex의 샌드박스는 별도로 적용됩니다.
- **대화방**은 프로젝트 폴더 설정을 상속합니다. 방별로 작업 목적과 참여자를 정하고, 대화와 지식을 따로 보관합니다. 예를 들어 같은 프로젝트 안에서 ‘제품 설계’ 방에는 분석봇을, ‘맥북 확인’ 방에는 맥북 담당자를 초대할 수 있습니다.

### 직접 지시와 분담

| 입력 예시 | 실제 동작 |
| --- | --- |
| `@폴더봇 목록을 보여줘` | 우선 작업 폴더와 추가로 지정한 폴더의 최상위 목록을 조회합니다. 로그인 없이 사용할 수 있습니다. |
| `@코드봇 프로젝트 구조를 설명해 줘` | 로컬 Codex CLI가 해당 프로젝트에서 답합니다. |
| `@맥북1 작업 폴더를 확인해 줘` | 그 이름으로 등록하고 방에 초대한 기기의 워커가 허용된 작업을 수행합니다. |
| `@메인 담당을 나눠 구조를 검토해 줘` | 메인 모델이 이 방의 명단과 역할을 보고 1~4개 작업을 배정합니다. 각 작업의 지시, 상태, 결과가 원래 방에 저장되고 메인이 결과를 종합합니다. |
| 멘션 없는 메시지 | 단체방에서는 메모로 저장하고 개인톡에서는 상대 봇에 보냅니다. |

기본 대화방에는 폴더봇과 코드봇이 참여합니다. 코드봇과 메인은 기본적으로 로컬 Codex CLI를 사용합니다. Codex CLI를 설치하고 같은 OS 계정에서 `codex login`으로 로그인하세요. `codex exec --help`에서 `--sandbox read-only`, `--ignore-user-config`, `--ignore-rules`, `--ephemeral`, `--output-last-message` 지원 여부를 확인할 수 있습니다. [Codex CLI 안내](https://developers.openai.com/codex/cli/)

### 내 구독과 기존 봇을 같은 방에서 쓰기

1. 대화방 상단의 **연결 → 연결 추가 → 구독 계정**에서 이 PC에 로그인한 CLI를 고릅니다. **연결 확인 및 저장**을 누르면 짧은 확인 요청이 해당 계정으로 실행됩니다. [구독 및 ACP 실행기 연결](docs/subscriptions.md)
2. 저장한 연결에서 **봇 만들기**를 눌러 이름과 역할을 적고 **봇 만들고 대화방에서 부르기**를 누릅니다. 예를 들어 같은 구독으로 `@개발`과 `@검토`를 만들어 서로 다른 방에 초대할 수 있습니다. 같은 연결에서 **연결 설정 → 이 방의 @메인으로 사용**을 누르면 그 구독이 해당 방의 업무 배정과 결과 종합을 맡습니다.
3. 기존 봇은 **연결 추가 → 기존 봇**에서 등록합니다. 로컬 실행기나 봇 운영자가 제공한 서버 주소를 선택해 도구 목록을 불러오세요. 요청받을 도구와 질문 필드를 고르고, 도구가 봇 ID 등을 요구하면 고정 인수로 지정합니다. 저장 후 이 연결로 봇을 방에 초대합니다. HTTP 봇 API나 해당 봇의 ACP 실행기도 사용할 수 있습니다. [봇 실행기와 도구 연결 방법](docs/outbound-mcp.md)
4. `@검토 이 변경 사항을 검토해 줘`처럼 직접 부르거나 `@메인 검토 담당에게 맡겨 줘`라고 요청하세요. 봇집이 선택한 도구를 호출하고 답을 해당 방에 저장합니다. 메인이 맡긴 일도 담당자의 답변과 메인의 종합을 같은 방에서 확인할 수 있습니다.

이전에 수신함이나 사용자 전달 방식으로 등록한 봇은 연결 관리에서 **자동 실행 연결 지정**으로 전환할 수 있습니다. 그 봇이 실제로 사용하는 실행 대상을 선택하면, 이미 초대된 모든 방에서 기존 이름과 대화 기록으로 다음 요청부터 자동 실행합니다. 전환 전에 보낸 요청은 중복 실행을 막기 위해 기존 전달 방식으로 마무리합니다. 자동 호출에는 봇을 실행하는 CLI, MCP 도구 또는 요청에 답하는 API가 필요합니다. 대화 화면만 제공하는 서비스에서는 사용자 전달 방식을 쓸 수 있습니다.

| 다른 연결 방식 | 필요한 것 | 방에서 하는 일 |
| --- | --- | --- |
| 모델 API | Chat Completions 호환 URL, 모델 ID, 필요한 경우 Bearer 토큰 | 담당 봇이나 방의 메인으로 사용할 수 있습니다. |
| 봇 API / 게이트웨이 | 권한이 있는 봇의 HTTP 엔드포인트 | 봇집이 `{agent,role,instruction,context}`를 POST하고 `{"reply":"…"}`를 받습니다. 서비스마다 다른 메시지 형식은 게이트웨이에서 변환합니다. |
| 내 기기 | SSH 별칭, 기기의 프로젝트 별칭과 허용 작업 | 연결 화면에서 워커 ZIP을 내려받아 설치합니다. 집 PC와 맥북마다 봇 이름을 정해 해당 기기에서 폴더 조회나 읽기 전용 Codex를 실행합니다. [기기 연결 방법](docs/devices.md) |
| 사용자 전달 | 기존 봇을 쓰던 앱이나 대화 주소 | 해당 봇을 직접 불러 요청을 복사하고, 원래 앱에서 받은 답을 그 요청에 저장합니다. |

고정된 팀을 쓰려면 [팀 설정 예시](team.example.json)를 `team.local.json`으로 복사하고 사용할 항목만 남겨 주소와 환경 변수 이름을 바꾸세요. `python hub.py --team-config team.local.json`으로 시작한 뒤 **대화방 설정**에서 초대합니다. 파일로 등록한 HTTP 봇에는 `role` 필드가 생략됩니다.

### 외부로 전달되는 정보

봇을 호출하면 질문과 함께 프로젝트·방 목표, 폴더 이름, 관련 지식과 출처가 전달될 수 있습니다. 연결한 봇에는 같은 방에서 그 봇과 나눈 **최근 완료 대화 최대 3건**도 포함될 수 있습니다. `@메인`은 배정한 작업 결과를 받아 종합합니다. 연결 확인과 호출에는 해당 계정의 사용량이 적용될 수 있습니다. [연결별 전송 범위와 저장 위치](SECURITY.md)

구독 로그인은 해당 CLI가 보관합니다. 연결 화면에 입력한 API 토큰은 Windows에서 현재 사용자 계정으로 암호화합니다. macOS에서는 키체인, Linux에서는 사용 가능한 Secret Service에 저장합니다. 키 저장소가 없는 환경에서는 연결 상세에 재입력 안내가 표시됩니다. 상시 운영하는 HTTP 봇은 팀 설정의 `api_key_env`로 미리 준비한 환경 변수를 사용할 수도 있습니다.

피클, Muse, Cue, Grok Bot, dots 등은 연결 관리의 외부 에이전트 메뉴에서 내장 연결을 설정할 수 있습니다. 각 서비스에서 승인한 계정·작업함·게이트웨이를 사용합니다. [외부 에이전트 연결 안내](docs/agent-relay.md)

### 대화에서 지식으로

아래 두 줄을 방에 메모로 보내고 **지식 그래프**를 엽니다.

```text
봇집 → 사용한다 → SQLite
SQLite → 저장한다 → 대화 기록
```

각 줄은 출처가 있는 관계 하나가 됩니다. 평소처럼 쓴 문장이나 봇 답변에서도 관계를 추가할 수 있습니다. 코드봇을 초대한 방에서는 **Codex로 관계 제안받기**를 누르면 선택한 원문의 처음 6,000자를 Codex로 보내 근거 인용이 붙은 후보를 받습니다. 내용을 확인하고 저장한 후보만 그래프에 들어갑니다. 직접 주체·관계·대상을 적어도 됩니다. 그래프에서 항목을 고르면 연결된 관계를 살펴보고 원문으로 돌아가거나 그 관계를 붙여 질문할 수 있습니다. 봇에게 새 질문을 보낼 때는 같은 방에서 질문에 언급된 개념과 이웃 관계를 찾아 근거로 제공합니다. 답변에는 그때 사용한 관계와 출처가 남습니다.

관계 데이터와 출처는 SQLite에 저장하고 탐색 화면은 로컬에 포함된 Cytoscape.js 3.35.0으로 그립니다. 자동 등록 문법은 한 줄의 명시적인 관계 선언입니다. 일반 대화를 임의의 사실로 확정하지 않습니다. [Cytoscape.js 원본](https://github.com/cytoscape/cytoscape.js) · [동봉 파일과 라이선스](web/vendor/PROVENANCE.md)

## 데이터와 검증

허브는 `127.0.0.1`에서 실행됩니다. 기본 DB 위치는 사용자 홈의 `.botzip/<시작 프로젝트 경로 해시>/room.sqlite3`입니다. 한 DB에 그 작업실의 모든 프로젝트와 방이 들어갑니다. 기존 단일 방을 업그레이드하면 이전 대화와 답변이 첫 프로젝트의 방에 남습니다.

같은 작업실로 돌아오려면 같은 시작 경로를 사용하세요. `--project`로 시작 폴더를 지정하거나 `--data-dir`로 데이터 폴더를 고정할 수 있습니다. 데이터 폴더는 저장소 밖의 비공개 위치를 권장합니다. 대화 DB와 내장 dots의 `dots/bridge.toml`에는 각각 대화 원문과 키가 평문으로 남습니다.

소스 폴더에서 기본 검사를 실행합니다.

```sh
python -m unittest -v
```

기본 검사는 임시 DB와 로컬 테스트 상대를 사용합니다. [프로젝트 구조와 선택 검사](CONTRIBUTING.md) · [공개 전 점검](docs/release.md) · [MIT 라이선스](LICENSE)
