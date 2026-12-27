# 로그인한 CLI로 봇 연결하기

봇집을 띄운 사용자 계정에서 평소 쓰는 CLI에 로그인하세요. CLI에는 질문과 방 자료 외에도 같은 방에서 해당 봇과 나눈 최근 완료 대화 최대 3건이 전달될 수 있습니다. 요청마다 새 대화를 시작하므로 원래 앱에서 열어 둔 대화를 이어가려면 아래의 기존 봇 연결을 사용하세요. 사용량과 결제 방식은 CLI에 선택된 계정과 모델을 따릅니다. [전송 범위와 저장 위치](../SECURITY.md)

## 연결하기

1. 허브 PC에서 아래 표의 로그인 상태를 확인합니다. CLI를 새로 설치한 경우 봇집을 실행한 터미널에서도 명령이 보이는지 확인합니다.
2. 봇집의 **연결 관리 → 연결 추가 → 구독 계정**에서 이름을 입력하고 실행기를 고릅니다. 목록은 로컬 실행 파일을 찾아서 표시합니다.
3. 연결을 확인하면 해당 계정으로 짧은 질문 하나를 보냅니다. 이 단계부터 서비스 사용량이 발생할 수 있습니다. 예상한 확인 문자열을 답변에서 받으면 봇을 만들고 방에 초대할 수 있습니다.

| 실행기 ID | 계정 준비 | 봇집이 답변을 받는 방법 |
| --- | --- | --- |
| `codex` | `codex login status`에서 원하는 ChatGPT 계정을 확인합니다. | 기존 봇집 Codex 헬퍼가 프로젝트에서 승인 거절, 읽기 전용, 임시 세션으로 실행해 마지막 답변을 읽습니다. [Codex CLI](https://developers.openai.com/codex/cli/reference/) |
| `claude` | Claude Code에서 로그인한 뒤 같은 계정으로 `claude auth status`를 확인합니다. | `claude -p`에 표준 입력으로 질문을 줍니다. 안전 모드에서 기본 도구, MCP 도구, 슬래시 명령을 끄며 성공 JSON의 `result`만 사용합니다. `--safe-mode`를 지원하는 버전이 필요합니다. [CLI 옵션](https://code.claude.com/docs/en/cli-reference) · [Claude Code 인증](https://code.claude.com/docs/en/authentication) |
| `gemini` | Gemini CLI에서 기존 Google 계정을 선택합니다. 설치본의 `gemini --help`에서 `--acp`, `--skip-trust`, `--approval-mode`, `--admin-policy`, `--policy`를 확인합니다. | 봇집이 만든 임시 작업 폴더에서 ACP로 시작하고 `plan` 모드를 확인합니다. 도구 허용 목록을 비우고 모든 도구를 거절하는 정책을 적용합니다. [CLI 설정](https://geminicli.com/docs/reference/configuration/) · [정책](https://geminicli.com/docs/reference/policy-engine/) · [로그인](https://geminicli.com/docs/get-started/authentication/) |

Claude와 ACP 실행기는 요청마다 별도 임시 폴더를 사용합니다. 필요한 프로젝트 내용은 방 자료로 첨부하세요. 봇집의 로그인 입력란이나 토큰 복사 단계는 없습니다. CLI에 다시 로그인하라는 메시지가 나오면 해당 CLI에서 직접 처리한 뒤 봇집에서 다시 연결합니다.

## 로컬 ACP 실행기 추가하기

허브 PC의 봇집 데이터 폴더에 UTF-8 파일 `subscription-runners.json`을 만듭니다. `hub.py --data-dir`로 지정한 폴더 또는 기본 설정에서 해당 프로젝트의 `room.sqlite3`가 있는 폴더입니다. 파일과 상위 폴더는 자신의 OS 계정만 수정할 수 있게 두세요. 봇집이 목록을 다시 읽으면 새 실행기가 표시됩니다.

예를 들어 OpenCode V2는 `opencode acp`로 ACP v1을 제공합니다. 기존 OpenCode에 로그인하고, 사용자 설정의 `agents`에 아래와 같은 전용 에이전트를 추가합니다. 이렇게 하면 봇집에서 선택한 에이전트에만 도구 거절 규칙을 적용할 수 있습니다. [OpenCode ACP](https://opencode.ai/docs/cli/acp/) · [에이전트 설정](https://opencode.ai/docs/agents/) · [권한 규칙](https://opencode.ai/docs/permissions/)

```json
{
  "agents": {
    "botzip-review": {
      "mode": "primary",
      "permissions": [
        {"action": "*", "resource": "*", "effect": "deny"}
      ]
    }
  }
}
```

그다음 아래의 `executable`을 직접 확인한 OpenCode 실행 파일의 절대 경로로 바꿔 봇집 데이터 폴더에 저장합니다. Windows에서는 역슬래시를 두 번 쓰거나 슬래시를 사용합니다.

```json
{
  "runners": [
    {
      "id": "personal-review",
      "label": "내 검토 도우미",
      "executable": "C:/Tools/OpenCode/opencode.exe",
      "args": ["acp"],
      "mode_id": "botzip-review"
    }
  ]
}
```

| 필드 | 규칙 |
| --- | --- |
| `id` | 영문 소문자로 시작하는 1~48자. 뒤에는 소문자, 숫자, 밑줄, 붙임표를 쓸 수 있습니다. 내장 ID와 중복될 수 없습니다. |
| `label` | 목록에 표시할 이름, 1~80자. |
| `executable` | 로컬 ACP 실행 파일의 절대 경로. Windows는 로컬 드라이브의 `.exe`를 사용합니다. |
| `args` | 선택 사항. 최대 32개의 고정 문자열입니다. 인수 하나를 배열 원소 하나로 넣습니다. |
| `mode_id` | 선택한 실행기가 제공하는 제한 모드의 실제 ID. 모드 선택 기능이 없는 실행기는 자체적으로 도구를 제한한 상태에서 등록합니다. |

ACP 권한은 실행기와 봇집 양쪽에 걸쳐 있습니다. 실행기는 자신의 OS 권한으로 시작하므로 자체 셸, 파일 변경, 외부 도구를 제한한 실행기만 등록하세요. 봇집은 `initialize → session/new → session/prompt` 순서로 통신하고, 필요한 경우 질문 전에 제한 모드를 선택합니다. 권한 요청에는 취소를, 파일·터미널 등 클라이언트 기능 요청에는 미지원 오류를 반환합니다. 해당 세션에서 받은 에이전트의 텍스트 조각만 모아 `end_turn`이 확인될 때 답변을 전달합니다. 응답 대기는 120초, 최종 답변은 16,000자, ACP 수신 총량은 2 MiB입니다. [ACP 초기화](https://agentclientprotocol.com/protocol/v1/initialization) · [모드 선택](https://agentclientprotocol.com/protocol/v1/session-config-options) · [응답 처리](https://agentclientprotocol.com/protocol/v1/prompt-turn)

## 이미 쓰는 봇의 설정과 계정으로 실행하기

특정 봇의 프로필을 선택하는 ACP 실행기가 있다면 그 프로필을 지정하는 고정 인수로 등록하세요. 봇이 MCP 작업 도구나 HTTP API를 제공한다면 **연결 관리**에서 해당 도구나 API를 지정할 수 있습니다. 방에서 호출할 때마다 봇집이 선택한 대상으로 요청을 전달합니다. [기존 봇 자동 호출](outbound-mcp.md)

봇집 수신함을 읽는 방식으로 연결했던 봇도 이전 연결에서 **자동 실행 연결 지정**을 선택할 수 있습니다. 이때 대상은 해당 봇의 설정과 권한을 가진 실행기로 지정하세요. [수신함 연결](local-bridge.md)

## 서버 연동

`runners(data_dir)`는 `id`, `label`, `installed`, `help`를 반환합니다. `installed`는 실행 파일 발견 여부입니다. 연결 설정에는 `{"kind":"subscription","runner":"codex"}`처럼 ID만 담습니다. `validate(runner, data_dir)`는 실행기를 확인하며, `call(runner, question, project_path, data_dir)`도 호출 시점에 같은 목록을 다시 검사한 뒤 답변 문자열을 반환합니다.

모델 호출 없이 기본 목록과 등록되지 않은 ID 거절을 확인하려면 저장소 루트에서 `python -X utf8 -m doctest docs/subscriptions.md`를 실행합니다.

```pycon
>>> from tempfile import TemporaryDirectory
>>> import subscription
>>> with TemporaryDirectory() as data:
...     rows = subscription.runners(data)
...     assert {r["id"] for r in rows} == {"codex", "claude", "gemini"}
...     assert all(set(r) == {"id", "label", "installed", "help"} for r in rows)
...     try:
...         subscription.validate("unregistered-runner", data)
...     except ValueError:
...         pass
...     else:
...         raise AssertionError("등록되지 않은 실행기를 허용했습니다.")

```
