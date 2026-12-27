# 기존 비서에 봇집 수신함 연결하기

봇집과 **같은 PC**에서 실행되는 MCP 호스트가 `bridge_stdio.py`를 시작합니다. 호스트는 연결 하나로 여러 봇의 요청을 받을 수 있습니다. 각 요청의 `address`와 `role`로 어느 봇에게 어떤 역할을 맡겼는지 알 수 있습니다. 원격 서버에서만 실행되는 앱은 이 PC의 루프백에 접속할 수 없습니다.

## 연결과 확인

1. 봇집의 **연결 관리 → 연결 추가 → 수신함 · 사용자 전달**에서 **외부 앱 수신함**을 고릅니다. 연결 이름을 입력하고 **비공개 MCP 설정 발급**을 누릅니다.
2. 발급된 JSON을 로컬 MCP 호스트에 등록합니다. OpenBot은 **Marketplace → Apps → Add custom**에서 로컬 stdio 서버를 추가합니다. 입력칸이 나뉜 경우 JSON의 `command`, `args`, `env`를 해당 칸에 옮깁니다. OpenBot에서는 연결한 앱을 여러 에이전트가 사용할 수 있으므로, 이 연결의 수신함을 공유할 범위를 확인하세요. [OpenBot 공식 변경 기록](https://openbot.run/changelog)
3. Orca는 **Settings → MCP servers → Custom server**에 JSON을 붙여 넣고 대상 에이전트와 작업 공간을 고릅니다. 해당 봇의 **Tools → Your MCP servers**를 켜세요. 다른 로컬 앱에서 설정 파일을 쓰는 경우 기존 `mcpServers`에 발급된 서버 항목을 추가합니다. [Orca MCP 설정](https://orca.dev/docs/agents/mcp-servers)
4. 호스트에서 연결을 테스트하거나 다시 로드하고 두 도구를 활성화합니다. 봇집은 호스트의 초기화 완료 알림이나 첫 도구 호출을 실제로 인증한 뒤 `paired`를 표시합니다. 이 값은 연결 확인 이력입니다. 호스트를 종료해도 이력은 유지됩니다.
5. 봇집에서 이 연결을 선택해 이름과 역할을 정하고 봇을 방에 초대합니다. 방에서 `@검토봇 초안 검토해 줘`처럼 요청한 뒤, 비서에게 `botzip_inbox`를 호출하고 해당 번호로 `botzip_reply`를 보내 달라고 하세요. 브리지는 호스트가 호출할 때 요청을 처리합니다.

방에서 봇을 바로 실행하거나 메인이 작업을 맡기게 하려면 이 봇의 자동 실행 대상을 등록하고 기존 연결에서 **자동 실행 연결 지정**을 선택하세요. 대기 중이던 요청에는 기존 수신함으로 회신할 수 있습니다. [자동 호출 설정](outbound-mcp.md)

## 실제 설정 JSON 받기

발급 화면과 동일한 로컬 관리 API를 PowerShell에서도 호출할 수 있습니다. 다음 명령은 기본 포트 8765에서 실행 중인 봇집의 1번 방에 새 연결을 한 번 만들고, 호스트에 넣을 **완성된 JSON**을 출력합니다. 다른 포트나 방을 쓰면 해당 숫자를 바꾸세요.

```powershell
$botzipBase = 'http://127.0.0.1:8765'
$botzipHeaders = @{ 'X-Botzip' = '1'; Origin = $botzipBase }
$botzipSetup = Invoke-RestMethod -Method Post -Uri "$botzipBase/api/connections/connect" `
    -Headers $botzipHeaders -ContentType 'application/json' `
    -Body '{"room":1,"label":"Local MCP","spec":{"kind":"paired"}}'
$botzipSetup.config | ConvertTo-Json -Depth 8
```

각 서버 항목의 `command`는 봇집을 시작한 Python 실행 파일의 절대 경로입니다. `args`에는 같은 설치 폴더에 있는 `bridge_stdio.py`의 절대 경로 하나가 들어갑니다. `env.BOTZIP_BRIDGE_PORT`에는 실제 수신 포트가, `env.BOTZIP_BRIDGE_TOKEN`에는 이 연결 전용 256비트 난수가 들어갑니다. 여러 연결을 한 설정 파일에 병합할 수 있도록 서버 이름에는 연결 UUID가 붙습니다. 발급 결과는 호스트의 비공개 설정에 보관하세요.

페이지를 새로 열어 대기 중인 설정을 잃었다면 **같은 연결**에서 설정을 다시 발급하세요. 이 동작은 이전 대기 키를 즉시 무효화합니다. 이미 페어링한 연결은 먼저 **연결 해제**를 눌러야 재발급할 수 있습니다. 연결 해제 시 해당 키가 폐기되고 앱이 대기 중인 작업을 중단 처리합니다.

연결 해제 후에도 기존 대화, 내장 워커의 대상 주소·키 파일 경로·보관된 인증 정보가 남을 수 있습니다. 외부 서비스의 접근 권한은 해당 서비스에서 별도로 회수하세요. [데이터 보호 안내](../SECURITY.md)

## 도구와 데이터

| MCP 도구 | 인수 | 성공 결과 |
| --- | --- | --- |
| `botzip_inbox` | `{}` 또는 `{"limit":2}` | 오래된 순서로 최대 8건. 각 항목에는 `turn`, `bot`, `address`, `role`, `text`, `evidence`가 있습니다. |
| `botzip_reply` | `{"turn":17,"reply":"초안을 검토했습니다."}` | `{"turn":17,"status":"done"}`. 같은 내용을 재전송하면 같은 결과를 돌려줍니다. |

조회와 답변 시마다 연결에 속한 봇과 현재 방의 초대 목록을 확인합니다. 수신함에는 `waiting_agent` 작업만 나타납니다. 작업에서 선택하거나 검색해 저장한 지식은 최대 8개이며, 각 항목에는 출처 번호와 관계 필드만 담습니다. 출처가 다른 방에 있거나 확인할 수 없는 항목, 로컬 경로나 알려진 인증 정보 형식이 포함된 관계는 제외합니다. 받은 `text`는 해당 작업의 원문이므로 사용자가 직접 적은 내용이 비서에게 전달됩니다. 프로젝트 폴더, 연결 설정, 다른 대화 기록을 별도로 첨부하지 않습니다.

답변은 공백을 다듬은 뒤 1~4,000자여야 합니다. 응답이 유실되면 같은 턴과 답변으로 재시도할 수 있습니다. 다른 답변으로 완료된 턴을 덮어쓸 수 없습니다. 답변과 여기서 추출된 지식은 한 트랜잭션으로 저장됩니다.

## Python 및 HTTP 계약

| 함수 | 동작 |
| --- | --- |
| `install(db)` | `bridge_agents`에 연결 UUID, 토큰의 SHA-256 해시, 첫 인증 시각을 저장할 스키마를 만듭니다. `bridge_replies`는 완료된 턴과 연결 UUID만 기록합니다. 설치 시 `connection_bots`가 없어도 됩니다. |
| `pair(db, name, port)` | `name`은 연결 UUID입니다. 신규·대기·해제된 연결에 대해 `{"state":"awaiting_pair","config":{"mcpServers":…}}`를 반환합니다. 실제 포트 번호는 서버가 제공합니다. |
| `state(db, name)` | `awaiting_pair` 또는 `paired`를 반환합니다. 앱에 저장된 `disconnected` 상태가 우선합니다. |
| `revoke(db, connection_id)` | 해당 연결의 해시를 삭제합니다. 반복 호출해도 안전합니다. |
| `handle(db, token, operation, payload)` | `hello`는 빈 객체를 받아 `{"state":"paired"}`를 반환합니다. `inbox`와 `reply`는 위 도구와 같은 인수 및 결과를 사용합니다. |

호출자가 SQLite 트랜잭션을 커밋하거나 예외 시 롤백합니다. 쓰기 요청은 `BEGIN IMMEDIATE`로 시작합니다. 브라우저의 발급·재발급·해제 요청에는 앱의 기존 루프백 Host, Origin 및 `X-Botzip: 1` 검사를 적용합니다. 발급 응답에는 비밀 키가 있으므로 `Cache-Control: no-store`로 반환하고 로그, 상태, 이벤트에 넣지 않습니다.

비서 요청은 정확히 `POST /api/bridge/hello`, `POST /api/bridge/inbox`, `POST /api/bridge/reply` 중 하나입니다. 서버는 루프백 Host, `application/json`, `Authorization: Bearer` 인증과 65,536바이트 본문 제한을 적용하고 Origin이 있는 비서 요청을 거부합니다. stdio 클라이언트는 지정한 포트의 `127.0.0.1`로 직접 연결하며 리디렉션을 따라가지 않습니다.

로컬 [외부 에이전트 워커](agent-relay.md)는 HTTP 수신함 요청에 `room` 번호를 넣어 조회할 개인톡을 한정합니다. 답변 요청에 `failed: true`를 보내면 같은 요청에 실패 이유를 표시합니다.

`InvalidCredential`은 `PermissionError`이며 상태 코드는 401입니다. `BridgeError`는 `ValueError`이며 `status`에 잘못된 입력 400, 접근할 수 없는 턴 404, 이미 완료된 답변이나 페어링과의 충돌 409를 담습니다. HTTP 핸들러는 이 두 예외를 일반 예외보다 먼저 처리합니다.

stdio는 UTF-8 JSON-RPC를 한 줄에 한 메시지씩 처리합니다. 초기화에서 지원하는 버전을 협상하며 2025-11-25와 2025-06-18에서는 성공 결과에 `structuredContent`와 같은 데이터의 텍스트 표현을 함께 보냅니다. 2024-11-05에서는 텍스트 표현을 사용합니다. [MCP 초기화](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle) · [stdio 전송](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) · [도구 결과](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)

루프백 HTTP, 실제 stdio 자식 프로세스, 권한 범위, 지식 및 재시도를 검사하려면 저장소에서 `python -m unittest -v tests.test_bridge`를 실행하세요.
