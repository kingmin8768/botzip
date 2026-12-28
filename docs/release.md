# 공개 전 점검

## 배포할 소스 확인

- [ ] 대상 커밋과 `git status --short`를 확인합니다. 아래 ZIP 명령에는 커밋하지 않은 변경이 들어가지 않습니다.
- [ ] 최초 공개 전에는 **공개할 브랜치와 태그의 전체 이력**에서 이름·이메일, 고객 자료, 개인 경로, 인증 정보를 확인합니다. 최신 파일에서 지워도 이력에는 남을 수 있습니다. 이전 이력을 공유하지 않으려면 검토한 소스 ZIP을 별도 빈 저장소의 첫 커밋으로 사용하고 기존 저장소를 보존합니다. 원저작자 표시와 라이선스를 유지합니다.
- [ ] `python -m unittest -v tests.test_repository`로 Git 제외 규칙과 문서 링크를 검사합니다. 파일명 검사는 내용 검토를 대신하지 않습니다. 공개할 파일 목록과 실제 내용을 모두 확인하세요.
- [ ] [보안 신고](../SECURITY.md) 경로를 확인하고 공개 저장소에 비공개 신고 수단을 마련합니다.

## 검사와 묶음 만들기

1. [기여 안내](../CONTRIBUTING.md)에 따라 기본 검사와 브라우저 검사를 실행합니다. 변경한 연결의 실제 계정 검사 여부는 따로 기록합니다.
2. 아래 명령으로 HEAD의 Git 트리만 압축합니다. `git archive --mtime`을 지원하는 Git이 필요합니다. 소스 ZIP만 준비하려면 `--windows`를 생략합니다.

```sh
python scripts/package.py --windows
python -m zipfile -t dist/botzip-source.zip
python -m zipfile -t dist/botzip-windows-x64.zip
```

3. Windows용 빌드는 [CPython 3.14.11 x64 임베디드 ZIP](https://www.python.org/downloads/release/python-31411/)의 SHA-256을 확인하고 `runtime/`에 포함합니다. `python314._pth`에 상위 경로 `..`를 추가하고 `runtime/LICENSE.txt`는 원문 그대로 유지합니다. 버전을 바꾸면 출처, 체크섬, 경로 파일과 테스트를 함께 확인합니다.
4. `python -m zipfile -l`로 두 묶음에 `LICENSE`, `web/vendor/LICENSE`, `web/vendor/Pretendard-LICENSE.txt`, [출처와 체크섬](../web/vendor/PROVENANCE.md), 테스트와 예제가 포함됐는지 확인합니다. `.git`, 첨부파일, 대화 DB, 개인 연결 파일, 모델 파일은 없어야 합니다.
5. 소스를 빈 폴더에 풀고 `botzip` 안에서 `python -B -X utf8 -m unittest discover -s tests -t .`를 다시 실행합니다. Git 정보가 없는 ZIP에서는 Git 검사 한 건이 생략됩니다.
6. Windows ZIP을 별도로 풀고 시스템 Python 없이 `start.cmd`로 엽니다. [첫 대화](../README.md), [글자봇 연결](../examples/README.md), 언어 전환, 작은 화면, 저장과 재실행을 확인하세요. 기본 포트가 사용 중이면 처음에 선택한 포트와 다시 열었을 때 주소가 일치하는지도 확인합니다.
7. 릴리스에 두 ZIP과 `dist/SHA256SUMS.txt`를 첨부한 뒤 로그인하지 않은 환경에서 내려받아 해시를 대조합니다. Windows에서는 `Get-FileHash`, Linux에서는 `sha256sum -c SHA256SUMS.txt`, macOS에서는 `shasum -a 256 -c SHA256SUMS.txt`를 쓸 수 있습니다.

## 공개 기록

변경 사항, 필요한 Python 버전, 데이터 이전 방법, 검증한 OS와 미검증 연결, ZIP의 SHA-256을 기록합니다. 플랫폼별 CI가 실제로 끝난 뒤 결과를 표시하세요. 연결 확인 요청만 성공한 봇은 실제 답변까지 검증한 봇과 구분하세요.
