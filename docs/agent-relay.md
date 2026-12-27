# 외부 에이전트의 답을 봇집으로 받기

## 단체방에서 @메인에게 맡기기

1. 단체방에서 **연결 → 연결 추가 → 피클·Cue 등 외부 에이전트**를 엽니다. 피클과 Muse는 각각 다른 비공개 시트를 사용하세요. 각 계정이 예약 실행으로 새 행을 읽고 답을 기록할 수 있는지 먼저 확인합니다. 아래의 내장 dots 브리지를 쓰면 시트 없이 연결할 수 있습니다.
2. 내장 워커를 쓸 때 **현재 단체방에 초대** 옵션을 선택하고 저장합니다. 기존 개인톡 전용 설정은 같은 대상과 이 옵션으로 다시 저장하세요. 같은 프로젝트에서 그 봇을 초대한 방에만 적용됩니다. dots 모델 연결은 확인 후 봇을 만들고 단체방에 초대합니다.
3. 각 개인톡에서 짧은 질문을 보내 회신을 확인합니다. 워커 실행 표시는 로컬 프로그램 상태입니다. 수신함만 등록했거나 별도 CLI 워커만 실행한 봇은 메인 명단에서 제외됩니다.
4. 단체방에 `@메인`을 입력해 배정 가능 명단을 확인하세요. 예를 들어 `@메인 dots는 일정, Muse는 자료 조사, 피클은 준비물 목록을 맡아 각자 답하고 한 번에 정리해 줘`라고 요청합니다.

내장 워커는 단체방의 배정 지시문만 받아 처리합니다. 지시문에는 메인이 참고한 방 자료가 포함될 수 있습니다. 개인톡 내역을 단체방으로 복사하지 않습니다. 배정 내역과 답은 요청한 단체방에 남습니다. 일반 단체방 멘션은 기존 수신함 경로를 유지합니다.

내장 워커의 응답 제한은 배정 후 15분입니다. 시간이 지나도 외부에 이미 전달된 작업은 계속될 수 있으니 재요청 전 외부 처리 상태를 확인하세요. 일부 실패 시 메인은 수신한 결과와 실패 사유를 함께 받습니다. 종합이 끝날 때까지 허브를 실행해 두세요. 재시작하면 워커는 복구되지만 진행 중이던 메인의 종합은 재개되지 않습니다.

로컬 워커는 지정한 개인톡의 요청을 가져와 서비스가 돌려준 결과를 같은 요청에 붙입니다. 연결마다 비공개 설정 파일과 개인톡 하나를 사용하세요.

**연결 관리 → 연결 추가 → 피클·Cue 등 외부 에이전트**에서 봇집 내장 연결을 열면 별도 워커 명령 없이 개인톡을 개설하고 실행할 수 있습니다. 각 서비스 계정에서 연결 권한을 먼저 준비하세요.

- **피클, Muse, Grok Bot**은 전용 Google 시트의 ID와 허브 PC에 저장한 서비스 계정 키 파일의 경로를 입력합니다. 봇집이 시트에 질문을 기록하고 답을 가져옵니다. 서비스 쪽에 같은 시트의 편집 권한과 자동 처리 설정이 있어야 합니다.
- **Cue**는 전용 메인 작업 ID와 Manus API 키를 입력합니다.
- **vooy, 키링, Instinct**는 이미 승인된 게이트웨이 주소와 Bearer 키를 입력합니다. vooy와 키링은 계정에서 전용 시트를 자동으로 읽고 쓸 수 있으면 시트 연결도 사용할 수 있습니다.
- **dots**는 아래의 내장 MCP Events 브리지를 사용합니다.

설정이 저장된 내장 워커는 허브를 재시작할 때 다시 실행됩니다. OS 키 저장소를 쓸 수 없어 메모리에만 보관한 Cue·게이트웨이 키는 재시작 후 다시 입력해야 합니다. 해당 개인톡을 이미 별도 워커로 쓰고 있다면 기존 자동 처리를 끝낸 뒤 내장 연결을 시작하세요. 연결 상태와 실제 회신 여부는 개인톡에서 확인할 수 있습니다.

| 서비스 | 연결 경로 | 필요한 확인 | 참고 오픈소스 브리지 |
| --- | --- | --- | --- |
| 피클 | 비공개 Google Sheets와 피클 예약 작업 | Google 연결과 시트 읽기·쓰기 승인. Pickle Desk 기본 확인 간격은 5분입니다. [Pickle Desk](https://github.com/techinpark/pickle-desk#readme) · [피클 예약 작업](https://www.pickle.com/help/tasks/scheduled) | [pickle-bridge](https://github.com/DeclanJeon/pickle-bridge) (Apps Script HTTP) · [pickle-desk](https://github.com/techinpark/pickle-desk) |
| Muse | 인증한 발신 주소에서 Muse Mail로 시작 알림, 비공개 시트에서 답 수집 | Muse Mail 주소를 발급받고 발신 주소를 인증하세요. 시트에 답을 쓸 수 있는지도 계정에서 확인하세요. [Meta 도움말](https://www.meta.com/help/superintelligence/1149305437517250/) | [muse4ai](https://github.com/andrew-babo/muse4ai) (Windows 로컬 MCP/REST) · [muse-agent-bridge](https://github.com/usedhonda/muse-agent-bridge) |
| vooy | Recipe Studio에서 작업함 읽기·쓰기와 예약 실행이 가능한 계정이면 시트 워커 사용 | 공식 제작 사례에 사용자 MCP 연결이 있습니다. Botzip을 직접 호출하는 공개 엔드포인트와 계정별 자동 실행은 확인하지 못했습니다. [Vooy Recipe Day](https://blog.vooy.com/en/blog/recipe-day-recap) | 미확인 (원격 MCP 또는 시트 레시피 확인 필요) |
| 키링 | 반복 작업에서 작업함 읽기·쓰기가 가능한 경우 시트 워커 사용 | 공식 반복 작업 기능은 확인했습니다. 앱 밖에서 작업을 시작하고 무인으로 답을 기록하는 방식은 확인하지 못했습니다. [키링 반복 작업](https://keyringapp.ai/keyring/landing) | 미확인 |
| Cue | Manus v2가 기존 Cue 에이전트의 스레드를 직접 호출 | 같은 계정의 API 키와 에이전트 메인 작업 ID. 사용자 입력이나 실행 승인이 필요하면 Cue에서 처리하세요. [Manus Agents](https://open.manus.ai/docs/v2/agents-overview) | 내장 `agent_relay.py cue` 권장 · [manus-cli](https://github.com/juan-xin-cai/manus-cli) |
| Instinct | 공식 문자·WhatsApp 또는 자사 연동 | 문자 채널은 확인했습니다. 해당 계정을 외부에서 호출하고 답을 읽는 공식 API는 확인하지 못했습니다. 승인된 채널 어댑터를 로컬 수신함에 붙일 수 있습니다. [Instinct 상태](https://instinct.com/status) | 전용 API 미확인 (참고: macOS 전용 [discord-mac-ai-bridge](https://github.com/Tygb99/discord-mac-ai-bridge)) |
| Grok Bot | 공식 루틴 웹훅으로 시작, 비공개 시트에서 완성된 답 수집 | 루틴 소유자가 받은 URL·키와 시트 쓰기 권한. 웹훅 성공은 작업 시작을 뜻합니다. [공식 루틴 트리거](https://docs.grok.com/grok-bot/routine-triggers#webhooks) | [grokbot-bridge](https://github.com/TheSethRose/grokbot-bridge) (MCP) · [grok-bot-cli](https://github.com/ScriptedAlchemy/grok-bot-cli) |
| dots | Google Drive 앱과 dot의 예약 작업이 시트에 답을 쓸 수 있는 계정에서 시트 워커 사용 | Slack과 예약 작업은 공식 지원됩니다. 시트 쓰기·승인 범위는 계정 설정에서 확인하세요. [dot 도움말](https://help.openai.com/en/articles/20001530-getting-started-with-your-dot) · [Google Drive 앱](https://help.openai.com/en/articles/10929079-google-drive-app-and-setup-in-chatgpt) | [uezo/dots-bridge](https://github.com/uezo/dots-bridge) (MCP Events) · [beeper/chatgpt-dots](https://github.com/beeper/chatgpt-dots) · [dots-bridge-kit](https://github.com/Corvelis/dots-bridge-kit) |

## 내장 dots 브리지

승인 키, API 키, 저장 키는 데이터 폴더의 `dots/bridge.toml`에 평문으로 저장됩니다. 파일과 백업을 다른 사람과 공유하지 마세요. 공개 HTTPS 주소는 브리지에만 연결하세요. 허브와 모델 커넥터는 로컬에 유지합니다.

**연결 관리 → 연결 추가 → 피클·Cue 등 외부 에이전트 → dots**에서 내장 브리지를 실행합니다. 첫 실행에 봇집 데이터 폴더의 전용 Python 환경으로 고정 버전의 dots-bridge를 설치합니다. Python 3.11 이상과 패키지 다운로드 연결이 필요합니다.

1. 공개 HTTPS 주소를 이 PC의 **8767번 포트**로 전달하고 봇집에 그 기본 주소를 입력합니다. ChatGPT가 접속하는 곳은 내장 브리지입니다. 로컬 봇집은 기본 8765번, 모델 커넥터는 8766번에서 실행합니다.
2. **내장 브리지 실행**을 누른 뒤 표시된 `/mcp` 주소를 ChatGPT에 OAuth 방식으로 등록합니다. ChatGPT가 보여 준 콜백 주소를 봇집에 입력하고 다시 실행합니다. ChatGPT의 브리지 승인 페이지에서 봇집에 표시한 승인 키를 사용합니다. [OAuth 등록](https://github.com/uezo/dots-bridge#3-connect-dots)
3. 내 Dot 채팅에서 `app.message.created` 이벤트를 `default` 채널로 구독하고, 최종 답을 원래 요청 ID의 `reply_to_app`으로 보내도록 요청합니다.
4. 봇집에서 **Dot 연결 확인 및 저장**을 누릅니다. 이때 실제 확인 요청이 전송됩니다. 연결이 확인되면 봇을 만들고 개인톡에서 짧은 메시지로 회신을 확인하세요. 봇집은 모델 커넥터의 API 키를 내부에서 전달합니다.

공개 HTTPS 경로와 구독을 유지하면 봇집이 시작할 때 브리지도 함께 시작합니다. 별도로 실행 중인 dots-bridge가 있다면 기존 **모델 API** 프리셋으로 연결할 수 있습니다.

### 공개 HTTPS 주소 만들기

터널은 봇집을 실행하는 PC에서 브리지 주소 **`http://127.0.0.1:8767`**에 연결합니다. 봇집 화면(8765)과 모델 커넥터(8766)는 로컬에서 사용합니다.

**Cloudflare Quick Tunnel로 테스트**하려면 [cloudflared](https://developers.cloudflare.com/tunnel/downloads/)를 설치하고 PowerShell에서 실행합니다.

```powershell
cloudflared tunnel --url http://127.0.0.1:8767
```

출력된 `https://…trycloudflare.com` 기본 주소를 봇집의 **브리지 공개 HTTPS 주소**에 넣고 내장 브리지를 실행하세요. ChatGPT의 MCP 등록에는 봇집이 보여 주는 `https://…trycloudflare.com/mcp`를 사용합니다. Quick Tunnel은 계정과 도메인 없이 만들 수 있고, 터널을 새로 열면 주소가 바뀝니다. 이때 봇집 주소와 ChatGPT MCP 등록도 새 주소로 갱신하세요. [Cloudflare Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)

**Cloudflare에서 고정 주소**를 쓰려면 본인 도메인을 추가한 Cloudflare 계정에서 **Networking → Tunnels → 터널 선택 → Routes → Add route → Published application**을 엽니다. 호스트명은 예를 들어 `dots.example.com`으로, 서비스 URL은 `http://127.0.0.1:8767`로 설정하세요. 대시보드에 표시된 안내대로 같은 PC에서 터널 커넥터를 실행합니다. 봇집에는 `https://dots.example.com`, ChatGPT에는 `https://dots.example.com/mcp`를 넣습니다. [Cloudflare Tunnel 설정](https://developers.cloudflare.com/tunnel/get-started/)

**Tailscale을 이미 쓰는 경우**에는 Funnel로 공개 HTTPS 주소를 만들 수 있습니다. Windows에서 Tailscale에 로그인하고 PowerShell에서 실행한 뒤 최초 Funnel 승인 화면을 마칩니다.

```powershell
tailscale funnel 8767
```

출력된 `https://PC이름.테일넷이름.ts.net` 기본 주소를 봇집에 넣습니다. Tailscale Serve는 같은 tailnet에 속한 기기에서 접속할 때 사용하고, ChatGPT가 인터넷에서 호출할 때는 Funnel 주소를 사용합니다. [Tailscale Funnel 설정](https://tailscale.com/docs/features/tailscale-funnel)

브리지가 실행되면 외부 네트워크에서 공개 주소에 `/health`를 붙여 `{"status":"ok"}`가 표시되는지 확인하세요. 실제 개인톡 회신 확인은 이 절의 OAuth 등록과 이벤트 구독을 마친 뒤 진행합니다.

## 봇집에서 연결 발급

1. **연결 추가 → 피클·Cue 등 외부 에이전트**에서 서비스를 선택하고 **외부 에이전트 수신함 만들기**를 누릅니다.
2. **비공개 MCP 설정 발급**을 눌러 표시된 JSON을 복사한 뒤 봇집 폴더 밖 개인 파일에 저장합니다. 아래 명령의 pair.json은 그 파일 경로입니다. 파일에는 로컬 수신함 키가 들어 있습니다.
3. 봇집을 실행 중인 PC에서 다음을 실행합니다.

   ~~~powershell
   python agent_relay.py --pair "C:\경로\pair.json" --pair-only
   ~~~

4. 연결 화면으로 돌아와 봇을 만들고 채팅 목록에서 해당 **개인톡**을 엽니다. 주소의 **room=** 뒤 숫자를 아래 명령에 사용합니다. 수신함 연결 표시는 로컬 연결 확인을 뜻합니다. 서비스의 실제 답변은 해당 워커에서 테스트해야 합니다.

## 시트로 받기

워커는 요청 ID와 상태, 답변 열을 보고 결과를 가져옵니다. 누가 작성했는지 따로 검증하지 않으므로 시트를 편집할 수 있는 사람과 서비스 모두를 신뢰할 수 있어야 합니다.

1. 연결할 봇과 개인톡 전용 비공개 Google 시트에 **Tasks** 탭을 만들고 첫 줄의 A:H에 아래 제목을 차례대로 입력합니다.

   ~~~text
   Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt
   ~~~

2. Google Sheets API를 켜고 서비스 계정을 만든 뒤, **이 시트 하나만** 서비스 계정 이메일에 편집자로 공유합니다. Google이 발급한 키 파일과 봇집 비공개 설정은 서로 다른 파일입니다. [Google 서비스 계정의 문서 접근](https://developers.google.com/workspace/guides/create-credentials#access_specific_google_workspace_files)
3. 실제 봇이 같은 시트를 읽고 쓸 수 있도록 해당 서비스의 Google 연결을 승인합니다. 피클처럼 예약 작업으로 읽을 때는 다음과 같이 한 번 설정합니다.

   > 이 링크의 Tasks 탭을 5분마다 확인해 줘. Status가 pending인 행을 찾으면 해당 행만 running으로 바꾸고 Task 내용을 처리해 줘. 완료하면 Reply와 Result에 답을 쓰고 Status를 done으로 바꿔 줘. 할 수 없으면 Reply에 이유를 쓰고 failed로 바꿔 줘. 기존 Id와 Task는 유지해 줘. 다른 행은 바꾸지 마.

4. 로컬 PC에서 워커를 실행합니다. 시트 주소에서 /d/와 다음 슬래시 사이가 문서 ID입니다.

   ~~~powershell
   python -m pip install "google-auth[requests]"
   python agent_relay.py --pair "C:\경로\pair.json" --room 12 sheets --sheet 문서ID --google-key "C:\경로\google-service-account.json"
   ~~~

5. 개인톡에 테스트 메시지를 보냅니다. 시트에 대기 요청이 생기고, 설정한 봇이 완료하면 같은 개인톡에 답이 표시됩니다.

피클에 더 짧은 간격을 요청한 뒤 **프로필 → 예약한 작업**에 실제 저장된 간격과 다음 실행 시간을 확인할 수 있습니다. 5분 미만 허용이나 실행은 확인되지 않았습니다. 봇집 워커의 확인 주기는 피클의 예약 간격과 별개입니다. 예약 실행은 피클 사용량에 반영됩니다.

### Grok Bot을 웹훅으로 시작

Grok Bot에서 전용 시트에 접근할 수 있도록 연결한 뒤 웹훅으로 시작하는 루틴을 만듭니다. 루틴이 받는 **request_id**는 해당 행의 Id입니다. 루틴에 **그 Id에 해당하는 pending 행 하나만 처리하고 같은 행에 답을 기록**하도록 지정합니다. 웹훅 주소와 키를 사용자 환경 변수 BOTZIP_GROK_WEBHOOK_URL과 BOTZIP_GROK_WEBHOOK_KEY에 설정하고, 위 sheets 명령 끝에 아래 옵션을 붙입니다.

~~~text
--grok-url-env BOTZIP_GROK_WEBHOOK_URL
~~~

### Muse를 확인된 메일로 시작

Muse Mail에서 본인 발신 주소를 확인한 뒤 Muse를 전용 시트에 연결합니다. 발신 계정의 SMTP 인증 값을 BOTZIP_MUSE_SMTP_PASSWORD 환경 변수에 설정하고, 위 sheets 명령 끝에 아래 옵션을 붙입니다. SMTP over TLS 기본 포트는 465입니다. 메일에는 작업 내용 대신 요청 ID를 넣습니다. Muse가 시트 쓰기 승인을 요청하면 해당 작업을 검토한 뒤 승인하세요. [Muse Mail 설정](https://www.meta.com/help/superintelligence/1149305437517250/)

~~~text
--muse-email 내주소@muse.ai --mail-from 확인된발신주소 --smtp-host SMTP서버
~~~

## Cue 공식 API로 받기

[agent.list](https://open.manus.ai/docs/v2/agent.list)에서 연결할 기존 Cue 에이전트의 **task_id**를 확인하세요. 계정의 Manus API 키를 BOTZIP_MANUS_API_KEY 환경 변수에 설정하고 실행합니다.

~~~powershell
python agent_relay.py --pair "C:\경로\pair.json" --room 13 cue --task 에이전트의_메인_task_id
~~~

Cue 메인 작업은 서비스에서 계속 이어지는 스레드입니다. 다른 프로젝트와 섞이지 않도록 해당 개인톡 전용 Cue 에이전트를 사용하세요. 워커는 질문 본문과 요청 ID를 보내고 이 요청에 해당하는 구조화된 결과만 저장합니다.

## 다른 승인된 채널 어댑터 연결

서비스가 공식 연동을 제공하거나 계정에서 허용된 채널 어댑터를 운영하는 경우, 공통 게이트웨이로 수신함에 붙일 수 있습니다. 봇집은 아래 계약으로 질문을 보내고 작업이 끝날 때까지 답을 확인합니다. 이 게이트웨이는 해당 서비스를 실제로 호출하고 답을 받아야 합니다.

- **POST /jobs**는 request_id와 text를 받아 작업을 저장한 뒤 2xx를 반환합니다. request_id는 중복 처리 방지에 사용합니다.
- **GET /jobs/{request_id}**는 같은 request_id와 status를 반환합니다. status는 pending, running, done 또는 error입니다. 끝난 작업에는 reply 문자열을 함께 반환합니다.
- 양쪽 요청은 Authorization Bearer를 사용합니다. BOTZIP_GATEWAY_KEY를 환경 변수에 설정합니다.

~~~powershell
python agent_relay.py --pair "C:\경로\pair.json" --room 14 gateway --url https://승인된-게이트웨이-주소
~~~

## 운영

- 워커를 켜 둔 동안 질문을 전달하고 결과를 가져옵니다. 내장 워커는 데이터 폴더의 `room.managed-relay.sqlite3`, 별도 CLI 워커는 기본적으로 설정 파일 옆의 상태 DB에 전송 시도를 기록합니다. 전송 응답이 유실되어도 같은 요청을 자동 재전송하지 않습니다.
- 개인톡마다 한 번에 하나씩 처리합니다. 응답이 멈추면 외부 서비스의 작업 기록과 시트의 상태를 먼저 확인하세요. 외부 작업이 끝났거나 취소된 뒤 봇집에 남은 첫 대기 요청은 아래처럼 실패로 마무리할 수 있습니다. 이 명령은 외부 서비스의 작업을 취소하지 않습니다.
- 공유를 해제해도 이미 전달된 데이터는 시트와 서비스에 남을 수 있습니다.

~~~powershell
python agent_relay.py --pair "C:\경로\pair.json" --room 12 --close-turn 요청번호
~~~

## 커뮤니티 브리지로 바로 붙이기 (모델 API · MCP)

시트 폴링(5분 주기) 대신 실시간·준실시간 연동을 원할 때는 아래 비공식 오픈소스 브리지를 로컬(`127.0.0.1`)에 띄운 뒤 봇집의 **모델 API**, **기존 봇(MCP)**, 또는 위 **공통 게이트웨이(`POST /jobs`)**로 연결할 수 있습니다. (연결 관리 화면의 **피클·Cue 등 외부 에이전트** 패널에서도 바로가기 버튼과 링크를 제공합니다.)

- **dots**는 모델 API로 연결합니다. 브리지의 앱 연동과 OpenAI 커넥터를 설정한 뒤 기본 주소 `http://127.0.0.1:8766/v1/chat/completions`, 모델 `dots`, 커넥터 API 키를 사용하세요. 봇집 프리셋은 최종 답변을 최대 660초 기다립니다. [dots-bridge OpenAI 커넥터](https://github.com/uezo/dots-bridge#openai-connector)
- **Muse**는 기존 봇의 HTTP MCP로 연결합니다. muse4ai의 API를 켜고 `http://127.0.0.1:47821/mcp`에 발급한 API 키로 연결하세요. 프리셋은 `muse_chat`의 `prompt`로 보내고 완성된 답변을 최대 50초 기다립니다. 더 오래 걸리면 Muse 앱에서 결과를 확인할 수 있습니다. [muse4ai MCP](https://github.com/andrew-babo/muse4ai#connect-an-agent)
- **Grok Bot**은 기존 봇의 로컬 MCP로 연결합니다. [로컬 MCP 설정](outbound-mcp.md)의 `outbound-mcp.local.json`에 아래 프로필을 추가하세요. 경로는 설치 위치에 맞게 바꿉니다. 봇집 Grok 프리셋에서 도구를 불러온 뒤 추가 인수에 `{"bot":"실제 봇 이름 또는 ID","timeout_seconds":100}`을 넣으세요. [grokbot-bridge MCP](https://github.com/TheSethRose/grokbot-bridge#use-it-from-your-agent)

```json
{
  "id": "grokbot",
  "label": "Grok Bot",
  "executable": "C:/Program Files/nodejs/node.exe",
  "args": ["C:/path/to/node_modules/grokbot-bridge/dist/cli.js", "mcp"],
  "tools": {"grokbot_ask": {"field": "message", "args": ["bot", "timeout_seconds"]}}
}
```

- **피클 (Apps Script 경량 우회)**: GCP 서비스 계정 JSON 발급이 번거롭다면 [DeclanJeon/pickle-bridge](https://github.com/DeclanJeon/pickle-bridge)의 Google Apps Script 웹앱 패턴(시트에 `pending` 행 추가)을 `gateway` 어댑터 참고 구현으로 활용할 수 있습니다.
- **다중 에이전트 참고 사례**: 여러 상용 에이전트를 Slack·Discord 한 채널에 묶어 대화시키는 구조는 [Ares-X/Agents-Slack-Bridge](https://github.com/Ares-X/Agents-Slack-Bridge)와 [Tygb99/discord-mac-ai-bridge](https://github.com/Tygb99/discord-mac-ai-bridge)(macOS 전용)에서 실전 검증 사례를 볼 수 있습니다.

> **보안·약관 안내:** 비공식 커뮤니티 브리지는 각 서비스의 이용 약관을 직접 확인한 뒤 사용하세요. 브리지는 가급적 `127.0.0.1` 로컬 전용으로 실행하고, API 키·세션 쿠키·SMTP 비밀번호 같은 민감한 값은 절대 에이전트 채팅창에 입력하지 마세요.

## 각 에이전트에게 바로 보낼 설정 프롬프트

연결 화면의 **프롬프트 복사** 버튼을 누르거나 아래 문안을 복사해 해당 에이전트 채팅창에 붙여 넣으면, 에이전트 스스로 계정 권한·가능 여부를 확인하고 필요한 승인만 한 번에 안내하도록 유도할 수 있습니다. (`[여기에 ...]` 부분만 실제 값으로 바꾸세요.)

### 피클

```text
내 로컬 봇집(Botzip) 채팅방과 연결하려고 해. 먼저 이 계정의 Google 연결 상태와 예약 작업(최소 주기) 지원 여부를 확인해 줘.
연결 전 내가 해야 할 승인·권한 부여(Google 연결, 전용 시트 편집 공유 등)가 있으면 한 번에 목록으로 알려주고, 비밀 키나 비밀번호는 채팅에 입력하라고 하지 마.
준비가 되면 아래 비공개 Google 시트 URL의 Tasks 탭(A:H 열: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)을 이 계정에서 가능한 가장 짧은 간격으로 확인하는 예약 작업을 만들어 줘. 5분 미만으로 실제 저장되는지 확인하고 적용된 간격과 다음 실행 시간을 알려줘.
규칙: Status가 pending인 행을 하나 찾으면 해당 행만 running으로 바꾸고 Task를 처리한 뒤, Reply와 Result에 답을 쓰고 Status를 done(불가 시 Reply에 이유를 적고 failed)으로 바꿔 줘. 기존 Id·Task와 다른 행은 절대 수정하지 마. 설정 후 테스트 행 1개로 정상 동작을 검증해 줘.
전용 시트 URL: [여기에 비공개 Google 시트 URL 입력]
```

### Muse

```text
내 로컬 봇집(Botzip)과 연결하려고 해. 이 계정에서 (1) Muse Mail 주소 및 발신 주소 인증, (2) 비공개 Google 시트 읽기·쓰기(또는 로컬 muse4ai MCP 브리지)가 가능한지 먼저 점검해 줘.
내가 승인해야 할 항목과 확인된 발신 주소 설정 절차를 한 번에 알려주고, SMTP 비밀번호나 API 키는 절대 채팅에 요구하지 마(환경 변수 BOTZIP_MUSE_SMTP_PASSWORD에 직접 넣을게).
연결되면 제목이 `Botzip botzip-...`인 시작 메일을 받았을 때 아래 시트의 Tasks 탭(A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)에서 해당 Id 행 하나만 찾아 처리한 뒤 Reply/Result를 쓰고 Status를 done(실패 시 failed)으로 바꾸도록 설정하고 테스트 1건으로 확인해 줘.
전용 시트 URL: [여기에 비공개 Google 시트 URL 입력]
```

### dots

```text
이 ChatGPT Dot을 내 로컬 봇집(Botzip) 채팅방과 연결하려고 해. 먼저 이 계정에서 (1) OpenAI MCP Events(`dots-bridge` 실시간 양방향 연동)가 가능한지, 아니면 (2) Google Drive 앱 + 예약 작업으로 비공개 시트(Tasks 탭)에 답을 쓸 수 있는지 확인해 줘.
내가 허용해야 할 앱 연결·승인 범위를 한 번에 정리해서 알려주고, API 키나 인증 토큰은 절대 채팅에 입력하라고 하지 마.
시트 방식을 쓰는 경우 Tasks 탭(A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)에서 pending 행 하나만 running → done으로 바꾸고 Reply/Result를 채우는 예약 작업을 설정해 테스트 1건을 검증해 줘(MCP Events가 가능하면 `dots-bridge` 연결 절차도 함께 안내해 줘).
전용 시트 URL(시트 방식일 때): [여기에 비공개 Google 시트 URL 입력]
```

### Grok Bot

```text
내 로컬 봇집(Botzip)과 연결하려고 해. 이 계정에서 Routine Triggers(웹훅 시작)와 비공개 Google 시트 읽기·쓰기(또는 로컬 grokbot-bridge MCP)가 가능한지 먼저 점검해 줘.
웹훅 URL과 키는 내가 로컬 환경 변수(`BOTZIP_GROK_WEBHOOK_URL`, `BOTZIP_GROK_WEBHOOK_KEY`)에 저장할 테니 채팅에서 요구하지 말고, 필요한 권한 승인만 한 번에 알려줘.
웹훅으로 `request_id`를 받으면 아래 시트의 Tasks 탭(A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)에서 해당 Id와 일치하는 pending 행 하나만 처리해 Reply/Result를 쓰고 Status를 done(실패 시 failed)으로 바꾸는 루틴을 만들어 테스트 1건으로 확인해 줘.
전용 시트 URL: [여기에 비공개 Google 시트 URL 입력]
```

### Cue

```text
이 Cue 에이전트 스레드를 내 로컬 봇집(Botzip)의 `agent_relay.py cue` 워커와 연결하려고 해.
이 스레드의 `task_id`와 Manus v2 API(`task.sendMessage`, `structured_output_result` 스키마 응답) 연동에 필요한 계정 조건을 점검해서 알려줘. API 키(`BOTZIP_MANUS_API_KEY`)는 내가 로컬 환경 변수에만 저장할 테니 채팅에서 묻지 마.
봇집에서 `[Botzip botzip-...]` 형식의 요청이 들어오면 다른 프로젝트와 섞이지 않게 이 스레드 문맥으로 답을 반환하고, 실행 승인이나 사용자 입력이 필요한 단계가 있다면 Cue 쪽에서 어떻게 확인해야 하는지 안내해 줘.
```

### Instinct

```text
내 로컬 봇집(Botzip)과 연결하려고 해. 현재 내 Instinct 계정의 웹 대시보드(MCP Connections)에서 사용자 지정 원격 MCP 서버(Streamable HTTP)를 연결할 수 있는지, 또는 승인된 채널 어댑터로 외부 요청을 받아 회신할 수 있는지 확인해 줘.
지원되는 연동 방식과 지원되지 않는 부분을 정확히 구분해 주고, 필요한 승인/설정 절차를 한 번에 안내해 줘. 토큰·비밀 키는 채팅에 요구하지 마.
원격 MCP 연결이 가능하다면 봇집의 `botzip_inbox` / `botzip_reply` 도구나 공통 게이트웨이(`POST /jobs`) 흐름에 맞춰 테스트 1건을 검증해 줘.
```

### vooy

```text
내 로컬 봇집(Botzip)과 연결하려고 해. 현재 내 계정과 Recipe Studio에서 (1) 사용자 지정 원격 MCP 서버 연결, 또는 (2) 비공개 Google 시트(Tasks 탭, A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)를 예약으로 자동 읽고 쓰는 레시피를 만들 수 있는지 먼저 확인해 줘.
자동 실행이 무인으로 가능한지, 아니면 사람 승인이 필요한지 사실 그대로 구분해서 알려주고, 필요한 계정 연결은 한 번에 안내해 줘(비밀 키는 채팅에 요구하지 마).
가능한 경로가 확인되면 pending 행 하나만 running → done으로 처리하고 Reply/Result를 채우는 레시피를 구성해 테스트 1건을 검증해 줘.
```

### 키링

```text
내 로컬 봇집(Botzip)과 연결하려고 해. 현재 내 키링 계정의 반복 작업 기능으로 외부 비공개 Google 시트(Tasks 탭, A:H: Id | Task | Status | Category | Reply | Result | CreatedAt | UpdatedAt)를 주기적으로 읽고, 매 실행마다 사람 승인 없이 답을 기록할 수 있는지 먼저 확인해 줘.
가능한 부분과 앱 정책·기능상 불가능한 부분을 과장 없이 한 번에 정리해 주고, API 키나 비밀번호는 채팅에 요구하지 마.
자동 기록이 가능하다면 status가 pending인 행 하나만 처리해 Reply/Result와 done(또는 failed)을 적고 다른 행을 건드리지 않는 반복 작업을 설정해 테스트 1건을 확인해 줘.
```
