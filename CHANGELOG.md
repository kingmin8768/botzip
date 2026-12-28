# Botzip releases

## [0.2.0-beta.3](https://github.com/kingmin8768/botzip/releases/tag/v0.2.0-beta.3)

- Windows, macOS, Linux용 실행 패키지를 x64와 ARM64로 제공합니다. 대화와 글자봇 예제에 필요한 Python이 들어 있습니다.
- **연결 → 내 기기**에서 Linux 워커를 선택할 수 있습니다. 원격 워커에는 OpenSSH와 Python 3.10 이상이 필요합니다.
- Portable builds include CPython 3.14.11 for Windows, macOS and glibc Linux. The same browser UI and workspace format run on all six targets. Each computer keeps its own data.
- Mac packages are not notarized. [Download the right build](README.en.md#download) or run from source.

## [0.2.0-beta.2](https://github.com/kingmin8768/botzip/releases/tag/v0.2.0-beta.2)

- 채팅방이 준비된 뒤 입력창이 열립니다. 연결 화면에서 돌아오자마자 `@lead`를 입력하고 Enter를 눌렀을 때 자동완성 대신 줄이 바뀌던 문제를 고쳤습니다.
- The composer now waits for the room to load. Pressing Enter after the first `@lead` completes the mention, even on a slow page load.

## [0.2.0-beta.1](https://github.com/kingmin8768/botzip/releases/tag/v0.2.0-beta.1)

### 첫 실행과 대화

- Windows x64 ZIP에 Python을 포함했습니다. 압축을 풀고 `start.cmd`를 실행하면 브라우저가 열립니다.
- **함께 묻기**에서 2~4개 도구와 봇을 선택하고, 답을 나란히 비교하거나 Markdown으로 저장할 수 있습니다. 할 일, 링크, 글자 통계는 계정 없이 실행합니다.
- 단체방에서 `@`로 팀원을 찾아 선택할 수 있습니다. **English**를 누르면 대화와 초안을 그대로 둔 채 화면 언어가 바뀝니다.
- 로컬 모델 목록 조회와 글자봇 연결 예제를 추가했습니다. 메인으로 쓸 모델에는 작업 목록의 JSON 형식을 지정할 수 있습니다.
- 응답 대기 중 중복 호출과 시간 초과 뒤의 결과 변경을 막았습니다. 바뀌지 않은 대화를 다시 내려받는 양을 줄였습니다.

### Upgrade notes

Use the same starting project path or the same private `--data-dir` to reopen a workspace. Back up the data directory with the hub stopped. The default launcher remembers its chosen port. For clients paired to a custom port, keep passing that port explicitly. Use the source package and a full Python installation for integrations that require pip or venv.

The English controls cover the main chat, knowledge graph and connection flows. Existing handles, saved text and third-party replies retain their original language. Some integration instructions and server errors are still in Korean.

## [0.1.0-beta.2](https://github.com/kingmin8768/botzip/releases/tag/v0.1.0-beta.2)

Initial public source package with project rooms, direct bot messages, team delegation and a knowledge graph with links back to the original messages.
