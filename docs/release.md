# 공개 전 점검

## 배포할 소스 확인

- [ ] 대상 커밋과 `git status --short`를 확인합니다. 아래 ZIP 명령에는 커밋하지 않은 변경이 들어가지 않습니다.
- [ ] 최초 공개 전에는 **공개할 브랜치와 태그의 전체 이력**에서 이름·이메일, 고객 자료, 개인 경로, 인증 정보를 확인합니다. 최신 파일에서 지워도 이력에는 남을 수 있습니다. 이전 이력을 공유하지 않으려면 검토한 소스 ZIP을 별도 빈 저장소의 첫 커밋으로 사용하고 기존 저장소를 보존합니다. 원저작자 표시와 라이선스를 유지합니다.
- [ ] `python -m unittest -v tests.test_repository`로 Git 제외 규칙과 문서 링크를 검사합니다. 파일명 검사는 내용 검토를 대신하지 않습니다. 공개할 파일 목록과 실제 내용을 모두 확인하세요.
- [ ] [보안 신고](../SECURITY.md) 경로를 확인하고 공개 저장소에 비공개 신고 수단을 마련합니다.

## 검사와 묶음 만들기

1. [기여 안내](../CONTRIBUTING.md)에 따라 기본 검사와 브라우저 검사를 실행합니다. 변경한 연결의 실제 계정 검사 여부는 따로 기록합니다.
2. 아래 명령으로 검토한 Git 트리만 압축합니다. 작업 폴더 전체를 압축하면 무시된 개인 파일까지 포함될 수 있습니다.

```sh
git archive --format=zip --prefix=botzip/ --output=botzip-source.zip "HEAD^{tree}"
python -m zipfile -t botzip-source.zip
python -m zipfile -l botzip-source.zip
```

3. 압축에 `LICENSE`, `web/vendor/LICENSE`, `web/vendor/Pretendard-LICENSE.txt`, [출처와 체크섬](../web/vendor/PROVENANCE.md), 테스트와 예제가 포함됐는지 확인합니다. `.git`, 첨부파일, 대화 DB, 개인 연결 파일은 없어야 합니다.
4. 빈 폴더에 풀고 그 안의 `botzip`으로 이동합니다. `python -m unittest -v`를 다시 실행합니다. Git 정보가 없는 ZIP에서는 Git 검사 한 건이 생략됩니다.
5. `python hub.py --port 0`으로 시작합니다. [첫 대화](../README.md)와 [글자봇 연결](../examples/README.md) 모두 터미널에 표시된 허브 주소에서 확인합니다. 8765번에는 기존 작업실이 열려 있을 수 있습니다. 새로고침 후 기록과 지식 그래프도 확인합니다.

## 공개 기록

변경 사항, 필요한 Python 버전, 데이터 이전 방법, 검증한 OS와 미검증 연결, ZIP의 SHA-256을 기록합니다. 플랫폼별 CI가 실제로 끝난 뒤 결과를 표시하세요. 연결 확인 요청만 성공한 봇은 실제 답변까지 검증한 봇과 구분하세요.
