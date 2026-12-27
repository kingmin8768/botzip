# 기존 봇의 MCP 도구 호출

봇집이 질문할 때 MCP 서버에 연결해 지정한 도구를 한 번 호출하고 그 답을 방에 전달합니다. 연결 확인 단계에서는 서버를 초기화하고 도구 목록과 인수 형식만 확인합니다. 로컬 서버는 호출마다 별도 임시 작업 폴더에서 시작하고 끝나면 종료합니다.

## 설치된 Codex로 시작

허브를 실행하는 OS 계정에서 `codex login status`를 확인합니다. 연결 화면에서 아래 항목을 선택하고, 도구 목록을 읽은 뒤 연결을 저장합니다.

| 항목 | 값 |
| --- | --- |
| 연결 종류 | `mcp` |
| 로컬 서버 ID | `codex` |
| 도구 | `codex` |
| 질문 필드 | `prompt` |
| 고정 인수 | `{}` |

이 서버는 봇집이 제공하며 답변은 설치된 Codex CLI가 생성합니다. Codex CLI 0.154.0에서 기존 `codex mcp-server` 명령이 제거되어 봇집은 stdio MCP 도구를 `codex exec`에 연결합니다. 승인 정책 `never`, 샌드박스 `read-only`, 임시 세션, 사용자 설정과 실행 규칙 무시 옵션을 서버가 지정합니다. 셸 도구·앱·플러그인·웹 검색·다중 에이전트도 끕니다. 질문은 표준 입력에 넣고 마지막 답변 파일만 읽습니다. 클라이언트가 지정할 수 있는 인수는 `prompt` 하나입니다. [Codex 변경 기록](https://github.com/openai/codex/releases/tag/rust-v0.154.0)

## 다른 로컬 서버 등록

허브의 `room.sqlite3`가 있는 데이터 폴더에 `outbound-mcp.local.json`을 만듭니다. `hub.py --data-dir` 옵션을 사용했다면 그 폴더입니다. 파일과 폴더는 허브를 실행하는 OS 계정만 수정하도록 설정하세요. 아래는 이미 설치된 서버의 실행 경로와 실제 도구 스키마에 맞춰 바꾸는 예시입니다.

```json
{
  "servers": [{
    "id": "office-assistant",
    "label": "내 업무 비서",
    "executable": "C:/Tools/OfficeAssistant/assistant.exe",
    "args": ["--stdio"],
    "env_vars": ["OFFICE_ASSISTANT_TOKEN"],
    "tools": {
      "ask_assistant": {"field": "question", "args": ["audience"]}
    }
  }]
}
```

| 로컬 프로필 필드 | 의미 |
| --- | --- |
| `id`, `label` | 목록에서 선택할 고유 ID와 표시 이름. ID는 소문자로 시작하는 영문 소문자·숫자·밑줄·붙임표 1~48자이며 `codex`는 예약되어 있습니다. |
| `executable`, `args` | 실행 파일의 절대 경로와 고정 인수 배열. Windows는 로컬 드라이브의 `.exe`를 사용합니다. 인수가 없으면 `args`를 생략합니다. |
| `env_vars` | 이 서버에 추가로 전달할 환경 변수 **이름** 목록. 생략하면 추가 변수는 없습니다. |
| `tools` | 허용할 도구별로 질문 필드 하나와 사용자가 고정값을 지정할 수 있는 인수 이름을 등록합니다. 고정 인수가 없으면 도구 안의 `args`를 생략합니다. |

토큰을 한 번 준비하려면 허브 PC에서 원래 서비스의 토큰을 받아 허브를 시작하는 사용자 또는 서비스의 환경에 `OFFICE_ASSISTANT_TOKEN`으로 설정하세요. 터미널에서 설정했다면 **그 터미널에서** 허브를 시작합니다. 이미 실행 중인 허브는 환경을 갱신한 뒤 다시 시작합니다. 봇집은 실행에 필요한 OS 환경에 이 프로필이 지정한 변수만 추가합니다. 값이 없으면 서버 시작 전에 오류를 표시합니다. 프로필·브라우저·질문에는 토큰을 입력하지 않습니다. 목록은 ID와 설치 여부 등을 표시하며, 서버가 도구 설명이나 답변에 지정 변수의 값을 그대로 내보내면 봇집은 해당 값을 가립니다. 실행 파일은 전달받은 자격 증명을 사용할 수 있으므로 직접 신뢰하는 프로그램만 등록하세요.

위 예시의 브라우저 연결 설정은 다음과 같습니다. 허브는 질문을 `question`에 넣고 `audience`에는 저장한 값을 넣습니다.

```json
{"kind":"mcp","local":"office-assistant","tool":"ask_assistant","field":"question","args":{"audience":"team"}}
```

## 원격 MCP 서버

Streamable HTTP를 제공하는 서버는 `local` 대신 전체 `url`을 지정합니다. 서버가 요구할 때만 별도의 Bearer 토큰 입력란을 사용하세요. HTTPS와 루프백 HTTP를 지원합니다. 도구 확인과 호출은 같은 프로토콜을 사용합니다. [MCP 전송 방식](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)

```json
{"kind":"mcp","url":"https://assistant.example.org/mcp","tool":"ask_assistant","field":"question"}
```

## 호환 범위와 결과 확인

- `local_servers(data_dir)`는 `id`, `label`, `installed`를 반환합니다. 목록을 보는 동안 서버를 실행하지 않습니다.
- `discover(spec, token, data_dir)`는 `name`, 선택 가능한 문자열 질문 필드 목록 `fields`, `description`을 반환합니다. 로컬 도구는 프로필 허용 목록과 실제 서버 도구의 교집합만 보입니다.
- `verify(spec, token, data_dir)`는 도구·질문 필드·필수 인수·고정값을 확인하고 성공하면 `None`을 반환합니다. `call(spec, token, data_dir, prompt)`는 새 세션에서 다시 확인한 후 같은 세션에서 질문을 보냅니다. 호출 결과가 유실되거나 시간이 초과되어도 자동 재전송하지 않습니다.
- 객체의 명시적 속성, 필수값, JSON 기본형, 배열 항목, 중첩 객체, `anyOf`, 열거값·상수, 길이·수치 범위를 지원합니다. 자유 문자열을 받을 수 있는 필드를 질문에 쓸 수 있습니다. 정규식·외부 참조·복잡한 조건부 스키마가 필요한 필드는 사용할 수 없습니다. 지원하지 않는 선택 속성은 생략할 수 있습니다.
- 구조화된 결과의 `reply`, `answer`, `text`, `content`에 있는 답변 문자열을 우선합니다. 다른 구조를 사용하는 서버에서는 일반 MCP 텍스트 블록을 순서대로 읽습니다. 서버가 응답 ID를 일치시켜야 하며 진행 알림·이미지·빈 결과·도구 오류는 답변으로 처리하지 않습니다. 서버의 클라이언트 도구 실행 요청도 거절합니다. [MCP 수명 주기](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) · [도구 호출 결과](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)
- 목록 확인은 15초, 실제 호출은 120초 동안 대기합니다. 세션당 최대 16페이지·256도구, 메시지당 512 KiB, 수신 총량 4 MiB, 질문 96,000자, 최종 답변 16,000자입니다. 전송 바이트 제한이 문자 수 제한보다 먼저 적용될 수 있습니다.

저장소 루트에서 `python -X utf8 -m unittest -q tests.test_outbound_mcp`를 실행하면 외부 계정 사용 없이 별도 stdio 프로세스와 루프백 HTTP로 연결 과정을 테스트합니다.
