# 내 첫 HTTP 봇

글자봇은 Python 표준 라이브러리만 사용합니다. [word_count.py](word_count.py)의 입력 처리와 응답 형식을 그대로 두고 글자 수를 계산하는 부분에 자신의 기능을 넣을 수 있습니다.

## 글자봇과 대화하기

1. [봇집을 실행](../README.md)하고 단체방을 엽니다. Windows는 **`examples/word_count.cmd`**, Mac은 **`examples/word_count.command`**를 더블클릭하세요. Linux는 봇집 폴더에서 새 터미널을 열고 `sh start.sh --word-count`를 실행하세요. 배포판에 포함된 Python으로 글자봇이 실행됩니다.
2. **연결**을 열고 **글자봇 예제**를 선택하세요. 기존 연결이 있으면 먼저 **연결 추가**를 누릅니다. 서버 주소가 `127.0.0.1:9090`인지 확인하세요. 토큰은 비워 둡니다.
3. **연결 확인 및 저장**을 누릅니다. 이름과 역할을 확인한 뒤 **봇 만들고 대화방에서 부르기**를 누르세요.
4. 이름 뒤에 `봇집 첫 연결`을 적고 전송하세요. `@글자봇 봇집 첫 연결`에 `공백 포함 7자 · 3어절`이 돌아옵니다. 개인톡에서는 이름을 생략하세요.

연결이 안 되면 예제 터미널을 열어 둔 채 다시 시도하세요. 9090번이 사용 중이면 예제 마지막의 포트와 **서버 주소와 인증 설정**의 URL을 같은 빈 포트로 변경합니다. URL 끝에 `/ask`가 필요합니다. 이 예제는 로컬 실습용입니다. 실습을 마치면 예제 터미널에서 Ctrl+C를 누르세요.

## HTTP contract

Start the hub. Open `examples/word_count.cmd` on Windows or `examples/word_count.command` on Mac. On Linux, run `sh start.sh --word-count` in another terminal from the Botzip folder. Keep it running.

In a group chat, open **Connect → Word count bot**. Select **Add connection** first if you already have a connection. The preset fills in `http://127.0.0.1:9090/ask`. Choose **Verify and save** without a token, then **Create bot and open chat**. Send `@글자봇 hello world`. The example replies in Korean with a count of 11 characters and 2 words.

Botzip sends a UTF-8 JSON object via `POST /ask`. This abbreviated example omits the real room context. Bots registered through a team file receive no `role` field.

```json
{"agent":"글자봇","role":"Count characters","instruction":"hello world","context":""}
```

Return HTTP 200 with a nonempty string in `reply`.

```json
{"reply":"공백 포함 11자 · 2어절"}
```

The bot counts Unicode code points and whitespace-separated words in `instruction`. It ignores `context`, which can contain room data and previous messages. Saving a connection also sends a probe. Keep this unauthenticated sample on loopback and use synthetic text. See [data handling](../SECURITY.md).
