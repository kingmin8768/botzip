# 공개 전 점검

## 배포할 소스 확인

- [ ] 대상 커밋과 `git status --short`를 확인합니다. 아래 패키징 명령에는 커밋하지 않은 변경이 들어가지 않습니다.
- [ ] 최초 공개 전에는 **공개할 브랜치와 태그의 전체 이력**에서 이름·이메일, 고객 자료, 개인 경로, 인증 정보를 확인합니다. 최신 파일에서 지워도 이력에는 남을 수 있습니다. 이전 이력을 공유하지 않으려면 검토한 소스 ZIP을 별도 빈 저장소의 첫 커밋으로 사용하고 기존 저장소를 보존합니다. 원저작자 표시와 라이선스를 유지합니다.
- [ ] `python -m unittest -v tests.test_repository`로 Git 제외 규칙과 문서 링크를 검사합니다. 파일명 검사는 내용 검토를 대신하지 않습니다. 공개할 파일 목록과 실제 내용을 모두 확인하세요.
- [ ] [보안 신고](../SECURITY.md) 경로를 확인하고 공개 저장소에 비공개 신고 수단을 마련합니다.

## 검사와 묶음 만들기

1. [기여 안내](../CONTRIBUTING.md)의 기본 검사와 브라우저 검사를 실행합니다. 새 실행기를 추가했다면 `git ls-files -s`에서 셸 파일의 모드가 `100755`인지 확인합니다.
2. `git archive --mtime`을 지원하는 Git과 Python 3.10 이상으로 다음 명령을 실행합니다. 소스 ZIP만 만들 때는 옵션을 생략합니다. `--target macos-arm64`처럼 한 종류만 지정할 수도 있습니다.

```sh
python scripts/package.py --all
python -m zipfile -t dist/botzip-source.zip
```

3. [패키징 코드](../scripts/package.py)는 다운로드와 캐시 파일 모두 SHA-256을 대조합니다. Windows는 [CPython 3.14.11 임베디드 ZIP](https://www.python.org/downloads/release/python-31411/)을 사용하고 `python314._pth`에 상위 경로를 추가합니다. Mac과 Linux는 [Astral의 CPython 3.14.11 빌드](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215)의 `install_only_stripped`를 사용합니다. 같은 태그의 [런타임 라이선스](https://github.com/astral-sh/python-build-standalone/tree/20261215)를 `runtime/licenses/`에 함께 넣습니다. 버전을 바꾸면 대상별 출처, 체크섬, 필수 고지와 실행 경로를 함께 확인합니다.
4. 각 압축 파일에 앱의 `LICENSE`, [웹 리소스 출처와 라이선스](../web/vendor/PROVENANCE.md), 테스트, 예제가 포함됐는지 검사합니다. `.git`, 첨부파일, 대화 DB, 개인 연결 파일, 모델은 제외합니다. 소스 ZIP을 빈 위치에 풀고 `botzip`에서 `python -B -X utf8 -m unittest discover -s tests -t .`를 다시 실행합니다. Git 체크아웃이 필요한 검사는 소스 ZIP에서 생략됩니다.
5. 해당 OS와 CPU에서 직접 만든 아카이브로 `python scripts/check_portable.py dist/botzip-linux-x64.tar.gz`처럼 실행합니다. 이 검사는 임시 작업실을 사용하며 예제 서버용 로컬 9090 포트가 필요합니다. 실행, 폴더 목록, 글자봇, 결과 비교, 재시작 후 대화 복원과 봇의 새 답변을 확인합니다. 데스크톱에서는 브라우저 자동 열기, 언어 전환, 작은 화면도 확인하세요. Mac 공증 여부와 실제 기기에서 확인한 범위는 구분합니다.
6. [CI](../.github/workflows/ci.yml)는 여섯 환경에서 각 실행기를 검사합니다. main 푸시의 성공한 실행에서 배포 파일을 하루 동안 받을 수 있습니다. CI 결과를 사용한다면 업로드한 파일을 감싼 보관용 ZIP을 먼저 풀고, 그 안의 실제 배포 파일을 검사하세요.
7. 소스 ZIP과 실행용 여섯 파일의 최종 SHA-256을 `SHA256SUMS.txt`에 기록하고 같은 커밋의 릴리스에 첨부합니다. 실행기별 압축 방식이 달라지면 내부 파일과 실행 권한까지 대조하세요. 로그인 없이 다시 다운로드해 Windows에서는 `Get-FileHash`, Linux에서는 `sha256sum -c SHA256SUMS.txt`, Mac에서는 `shasum -a 256 -c SHA256SUMS.txt`로 확인합니다.

## 공개 기록

변경점, 이전 작업실을 다시 여는 방법, 검증한 OS와 CPU, 실제로 호출한 연결과 모의 검사한 연결을 기록합니다. 자동 검사와 서명·공증 상태를 구분하세요.
