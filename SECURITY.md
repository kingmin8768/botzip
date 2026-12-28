# Data handling and private reports · 데이터 보호와 보안 신고

## Report privately · 비공개 신고

보안 문제는 공개 이슈나 PR에 올리지 마세요. 저장소에 **Report a vulnerability**가 보이면 비공개로 신고하세요. 없으면 공개 이슈에는 비공개 연락 방법만 요청해 주세요.

Use [GitHub private reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately) when available. Otherwise open an issue asking only for a private contact. In the private report, include the revision, platform, affected connection type, impact and a minimal reproduction with fictional data. Omit tokens, configuration files, account IDs, local paths, logs, screenshots of real rooms and chat databases.

## Before connecting a bot

Botzip is for one user on a trusted computer. Keep the hub on loopback. Do not publish the hub, its administration endpoints or a model connector through a reverse proxy or tunnel. The optional dots integration has a separate [bridge setup](docs/agent-relay.md).

| Action | Information involved |
| --- | --- |
| Group note or built-in folder listing | Saved locally. Forwarding a result, using it as evidence or asking a model for suggestions can send it to the selected tool. |
| Ask together | The current message goes to 2–4 selected recipients when you send. Botzip leaves out previous exchanges and attached evidence. Built-in text tools run locally. A selected CLI can read files or contact its provider. The Markdown download includes the message and replies. |
| Local model list | Only requested when you click the button. The hub queries one predefined loopback server without a token. Verification is a separate request to the displayed destination and can consume quota. |
| Model, CLI, MCP tool or HTTP bot | A request can include project and room names, goals, folder names, related facts and sources. Connected bots and direct chats can receive up to three completed exchanges with that bot in the same room, up to 600 characters per question and 1,200 per reply. |
| Built-in Codex | Runs in the project directory with read-only settings. The prompt can include trusted paths, up to 50 top-level directory names and a forwarded answer. Relationship suggestions use up to 6,000 characters of the selected source. |
| `@메인` | The coordinator sees the eligible roster, goal and context. Assigned work goes to selected bots and their results return to the coordinator. A managed relay can receive room information inside the assigned instruction. |
| Devices, relays and saved connections | Connection checks can send real requests. Remote tools run with their own permissions. An SSH folder request uses the configured project alias and action. Treat everyone with write access to a relay sheet as a trusted responder. |

Use a new room with fictional content for the first test. Review executables, installation sources, allowed folders, remote addresses and account permissions. A local CLI can still contact its provider. Do not assume another tool inherits Codex's read-only settings.

## Storage and revocation

- The language switch stores only the language choice in browser local storage. The chosen default port is recorded in `hub.port` under the workspace data directory. Paired apps rely on that port.

- Keep the entire data directory private. The default is `~/.botzip/<project-hash>/`. SQLite stores messages, results, evidence, file paths and connection metadata without application-level database encryption. Backups need the same protection.
- Saved API tokens use Windows user protection or the available macOS Keychain / Linux Secret Service. On Linux this requires `secret-tool`, `gdbus` and an unlocked default Secret Service collection. When no supported vault is available, re-enter the session-only key after restart. CLI logins are managed by their respective tools.
- **The managed dots bridge stores generated owner, API and storage keys in plaintext in `dots/bridge.toml`.** Keep that file, service account JSON, MCP pairing JSON and any custom runner profiles outside the repository.
- Disconnecting a paired bot revokes the inbox key. It does not erase previous messages, managed relay settings or credentials stored separately, or revoke access at a provider. Revoke provider permissions and rotate any exposed credentials at their source. Check external jobs before retrying a timed-out request.

## 한국어 요약

봇집은 신뢰하는 PC에서 한 사람이 사용합니다. 허브와 모델 커넥터를 인터넷에 공개하지 마세요. 외부 봇을 처음 연결할 때는 예시 자료만 있는 새 방에서 테스트하세요. 연결 확인도 실제 요청을 보낼 수 있습니다.

**함께 묻기**에서는 보낼 때 선택한 2~4개 대상에 현재 메시지를 전달하고, 방의 대화 이력과 첨부 지식은 제외합니다. 기본 텍스트 도구는 이 PC에서 실행합니다. CLI는 폴더를 읽거나 외부 서비스에 접속할 수 있습니다. Markdown 파일에는 원문과 답변이 담깁니다. 모델 목록 조회는 버튼을 누를 때만 지정된 로컬 서버에 토큰 없이 요청합니다.

연결한 봇에는 질문 외에 방과 프로젝트 정보, 관련 지식과 출처, 같은 방에서 해당 봇과 나눈 최근 완료 대화 최대 3건이 전달될 수 있습니다. 각 질문은 최대 600자, 답변은 최대 1,200자입니다. 메인은 담당자의 결과를 받아 종합합니다. 로컬 CLI도 서비스에 정보를 보낼 수 있습니다.

대화 DB와 내장 dots의 키 파일은 평문입니다. 데이터 폴더와 백업을 비공개로 유지하세요. 연결을 해제해도 대화 기록과 내장 워커 설정, 별도 저장된 인증 정보가 남을 수 있습니다. 외부 계정의 권한은 해당 서비스에서 회수하세요.
