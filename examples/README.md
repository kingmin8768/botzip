# 내 첫 HTTP 봇

글자봇은 Python 표준 라이브러리만 사용합니다. [word_count.py](word_count.py)의 입력 처리와 응답 형식을 그대로 두고 글자 수를 계산하는 부분에 자신의 기능을 넣을 수 있습니다.

## 두 터미널에서 실행하기

봇집 소스 폴더에서 첫 번째 터미널로 `python hub.py`를 실행합니다. 이미 실행 중이면 그대로 두세요. 두 번째 터미널에서는 다음 명령을 실행합니다.

```sh
python examples/word_count.py
```

1. 첫 번째 터미널에 표시된 허브 주소를 엽니다. [기본 주소](http://127.0.0.1:8765)는 8765번을 사용할 때만 해당합니다. 프로젝트 대화방에서 **연결**을 여세요. 기존 연결이 보이면 **연결 추가**를 누릅니다.
2. **봇 API**를 선택하고 연결 이름에 `로컬 글자 수`, 요청을 받을 전체 URL에 `http://127.0.0.1:9090/ask`를 입력합니다. 토큰을 비워 둔 채 **연결 확인 및 저장**을 누르세요.
3. **봇 만들기**에서 이름을 `글자봇`, 역할을 `글자 수 확인`으로 지정한 뒤 **봇 만들고 대화방에서 부르기**를 누르세요.
4. 단체방에 `@글자봇 봇집 첫 연결`을 보내면 `공백 포함 7자 · 3어절`이 돌아옵니다. 개인톡에서는 `봇집 첫 연결`만 보내세요.

연결이 안 되면 두 번째 터미널의 실행 상태와 URL 끝의 `/ask`를 확인하세요. 9090번이 사용 중이면 예제 마지막의 포트와 입력할 URL을 같은 빈 포트로 변경합니다. 예제는 로컬 실습용입니다. 외부에 공개하지 말고 실습을 마치면 두 번째 터미널에서 Ctrl+C를 누르세요.

## HTTP contract

Run `python examples/word_count.py` alongside the hub. Choose **봇 API** in **연결**, enter a label and `http://127.0.0.1:9090/ask`, then save without a token. Create a bot named `글자봇` with any short role. Send `@글자봇 hello world` in the group room.

Botzip sends a UTF-8 JSON object via `POST /ask`. This abbreviated example omits the real room context. Bots registered through a team file receive no `role` field.

```json
{"agent":"글자봇","role":"Count characters","instruction":"hello world","context":""}
```

Return HTTP 200 with a nonempty string in `reply`.

```json
{"reply":"공백 포함 11자 · 2어절"}
```

The bot counts Unicode code points and whitespace-separated words in `instruction`. It ignores `context`, which can contain room data and previous messages. Saving a connection also sends a probe. Keep this unauthenticated sample on loopback and use synthetic text. See [data handling](../SECURITY.md).
