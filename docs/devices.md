# Windows, Mac, Linux 컴퓨터를 SSH 기기로 연결하기

봇집의 **연결 관리 → 연결 추가 → 내 기기**에서 워커 설치 ZIP을 내려받으세요. **허브**는 봇집이 실행되는 컴퓨터이고, **기기**는 프로젝트 폴더가 있는 컴퓨터입니다. 다음 예시는 기기의 호스트 이름이 `macbook.local`, SSH 계정이 `min`인 경우입니다. SSH 별칭 `my-device`는 허브에서 기기를 부르는 이름이고, 프로젝트 별칭 `work`는 그 기기에서 폴더를 가리키는 이름입니다.

## 1. 기기에서 로그인과 워커 준비

- **Mac**에서 시스템 설정 → 일반 → 공유 → 원격 로그인을 켜고, 접근을 허용할 사용자에 해당 계정을 지정하세요. [Apple 원격 로그인 안내](https://support.apple.com/guide/mac-help/allow-a-remote-computer-to-access-your-mac-mchlp1066/mac)
- **Linux**는 배포판의 OpenSSH 서버를 준비하고 SSH 로그인 계정으로 `python3 --version`을 확인하세요. Ubuntu에서 설치와 서비스 상태 확인은 [Ubuntu OpenSSH 안내](https://documentation.ubuntu.com/server/how-to/security/openssh-server/)를 따르세요. 신뢰하는 네트워크의 해당 계정에만 접속을 허용하세요.
- **Windows**에서 설정 → 선택적 기능에서 **OpenSSH 서버**를 설치합니다. 관리자 PowerShell에서 아래 두 줄을 실행하고, 허브에서 접속할 네트워크에 OpenSSH 서버 인바운드 규칙이 허용되어 있는지 확인하세요. 워커 설치와 키 등록에는 프로젝트에 접근할 수 있는 **일반 사용자 계정**을 권장합니다. [Microsoft OpenSSH 시작 안내](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_install_firstuse)

```powershell
Start-Service sshd
Set-Service -Name sshd -StartupType Automatic
```

ZIP을 기기로 옮겨 **새 폴더에 모두** 풉니다. SSH 로그인에 사용할 계정으로 그 폴더에서 터미널을 열고 다음 중 해당하는 명령을 실행합니다. 워커 ZIP에는 Python이 포함되지 않습니다. 기기의 SSH 세션에서 Python 3.10 이상을 실행할 수 있어야 합니다.

| 기기 | 설치 명령 |
| --- | --- |
| Mac · Linux | `python3 -I setup.py` |
| Windows | `python -I setup.py` |

설치기에 이 기기의 프로젝트 **폴더 전체 경로**, **별칭**, **허용 작업**을 차례로 입력합니다. 별칭은 영문·숫자로 시작하는 최대 64자의 영문, 숫자, 밑줄, 붙임표 조합입니다. 허용 작업은 다음과 같습니다.

| 입력값 | 허용하는 범위 |
| --- | --- |
| `folders` | 지정한 폴더 바로 아래에 있는 폴더 수와 이름을 최대 50개까지 응답 |
| `codex` | 지정한 폴더에서 읽기 전용 Codex 실행. 질문과 방 문맥이 기기의 Codex에 전달됨 |
| `folders,codex` | 두 작업 모두 허용 |

`codex`를 선택하려면 이 계정에 Codex CLI를 설치하고 `codex login status`로 로그인을 확인하세요. 실제로 읽을 수 있는 파일 범위에는 기기 계정과 Codex 샌드박스 권한이 적용됩니다.

표시된 폴더와 권한을 확인하고 `yes`를 입력합니다. 같은 ZIP을 다시 실행하면 새 별칭을 추가하거나 선택한 별칭의 폴더·작업만 바꿀 수 있습니다. 설정이 같으면 재확인 없이 완료됩니다. 기존 워커 소스와 다운로드한 버전이 충돌하면 파일 이름을 표시하고 중단합니다. 버전을 교체할 때는 워커 사용을 멈춘 뒤 기존 폴더를 비공개 위치에 백업하고, 유지할 프로젝트와 권한을 확인해 새 설치기에 등록하세요.

## 2. 허브의 공개 키 한 개 등록

허브에서 봇집을 실행할 **같은 OS 계정**으로 진행하세요. 아래 명령은 전용 키가 없을 때 키 쌍을 생성하고 공개 키와 SHA256 지문을 표시합니다. 암호 문구를 설정했다면 같은 계정에서 SSH 에이전트에 키를 추가하세요. 개인 키는 허브의 OpenSSH에 두며, 봇집에 입력하거나 기기로 복사할 값은 없습니다. 기기로 전달할 것은 `.pub` 파일의 **공개 키 한 줄**입니다.

**허브가 Mac 또는 Linux인 경우**

```sh
mkdir -p ~/.ssh
chmod 700 ~/.ssh
if [ ! -e ~/.ssh/botzip_device ] && [ ! -e ~/.ssh/botzip_device.pub ]; then
  ssh-keygen -t ed25519 -f ~/.ssh/botzip_device
fi
ssh-keygen -E sha256 -lf ~/.ssh/botzip_device.pub
cat ~/.ssh/botzip_device.pub
ssh-add ~/.ssh/botzip_device
```

**허브가 Windows인 경우** (PowerShell)

```powershell
$sshDir = Join-Path $HOME '.ssh'
New-Item -ItemType Directory -Force -Path $sshDir | Out-Null
$key = Join-Path $sshDir 'botzip_device'
if (!(Test-Path -LiteralPath $key) -and !(Test-Path -LiteralPath "$key.pub")) {
    ssh-keygen -t ed25519 -f $key
}
ssh-keygen -E sha256 -lf "$key.pub"
Get-Content -LiteralPath "$key.pub"
ssh-add $key
```

Windows에서 에이전트가 꺼져 있으면 관리자 PowerShell에서 `Set-Service ssh-agent -StartupType Manual`, `Start-Service ssh-agent`를 한 번 실행하고 원래 허브 계정에서 `ssh-add $key`를 다시 실행하세요. [Microsoft 키 기반 인증 안내](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_keymanagement)

**기기에서** SSH 로그인 계정으로 아래 명령을 실행합니다. 허브에서 직접 가져온 공개 키와 비교한 뒤, 같은 키가 이미 있으면 그대로 두고 없으면 **새 줄에 그 한 줄만** 추가해 저장합니다. 설치기는 SSH 설정과 인증 키 파일을 수정하지 않습니다.

- **Mac 또는 Linux**에서 다음 명령은 기존 등록 키를 유지한 채 편집기를 엽니다. 저장 후 `ssh-keygen -E sha256 -lf ~/.ssh/authorized_keys`로 허브에서 본 지문을 확인하세요.

```sh
mkdir -p ~/.ssh
chmod 700 ~/.ssh
touch ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
nano ~/.ssh/authorized_keys
```

- **Windows 일반 사용자**는 아래 명령으로 메모장을 열고 `authorized_keys`에 UTF-8로 저장합니다. 파일 이름에 `.txt`가 붙지 않았는지 확인하세요. Windows 기본 OpenSSH 설정에서 관리자 그룹은 공용 `%ProgramData%\ssh\administrators_authorized_keys`를 사용합니다. 계정별로 권한을 분리하려면 일반 사용자로 진행하세요. [Microsoft 키 등록 경로](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh_keymanagement)

```powershell
$sshDir = Join-Path $HOME '.ssh'
New-Item -ItemType Directory -Force -Path $sshDir | Out-Null
$auth = Join-Path $sshDir 'authorized_keys'
if (!(Test-Path -LiteralPath $auth)) { New-Item -ItemType File -Path $auth | Out-Null }
notepad $auth
```

## 3. 호스트 이름과 계정으로 SSH 별칭 만들기

**허브에서** Mac과 Linux는 `nano ~/.ssh/config`, Windows PowerShell은 `notepad "$HOME\.ssh\config"`를 엽니다. 처음이라면 확장자 없는 `config` 파일을 만드세요. 아래 블록에서 **HostName**을 실제 기기 주소로, **User**를 SSH 로그인 계정으로 바꿉니다. 이미 쓰는 별칭과 겹치지 않게 정하고, 구체적인 Host 블록을 기존 `Host *` 설정보다 위에 추가합니다. [OpenSSH 클라이언트 설정](https://man.openbsd.org/ssh_config)

```sshconfig
Host my-device
    HostName macbook.local
    User min
    IdentityFile ~/.ssh/botzip_device
    IdentitiesOnly yes
```

**기기에서** SSH 서버의 호스트 공개 키 지문을 확인하세요. 이는 2단계에서 본 허브 사용자의 공개 키 지문과 별개의 값입니다.

| 기기 | 호스트 키 지문 명령 |
| --- | --- |
| Mac · Linux | `ssh-keygen -E sha256 -lf /etc/ssh/ssh_host_ed25519_key.pub` |
| Windows PowerShell | `ssh-keygen -E sha256 -lf "$env:ProgramData\ssh\ssh_host_ed25519_key.pub"` |

**허브에서** 다음 명령으로 처음 접속합니다. 터미널에 표시된 SHA256 지문이 **기기에서 직접 확인한 호스트 지문과 일치할 때만** `yes`를 입력하세요. 불일치하면 주소와 기기 설정부터 다시 확인합니다.

```sh
ssh -o HostKeyAlgorithms=ssh-ed25519 -o StrictHostKeyChecking=ask -o PreferredAuthentications=publickey my-device whoami
```

그다음 아래 명령으로 허브가 키보드 입력 없이 공개 키로 접속할 수 있고 워커에서 쓸 Python이 실행되는지 확인합니다. Mac과 Linux 기기는 첫 줄, Windows 기기는 둘째 줄을 사용합니다.

```sh
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o PreferredAuthentications=publickey my-device python3 --version
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o PreferredAuthentications=publickey my-device python --version
```

## 4. 방에서 실제 작업 확인

**연결 → 내 기기 → 작업할 기기**에서 워커가 설치된 운영체제를 선택합니다. Linux는 `Linux`를 고르세요. Mac과 Linux 워커는 `python3`, Windows 워커는 `python`을 사용합니다.

허브의 **내 기기** 연결에 연결 이름, 기기 플랫폼, SSH 별칭(`my-device`), 프로젝트 별칭(`work`), 설치 시 허용한 작업을 입력합니다. **연결 확인 및 저장**을 누른 뒤 이 연결로 봇을 만들고 방에서 직접 부르세요. 예를 들어 폴더 조회를 허용한 봇 이름이 `맥북1`이면 `@맥북1 폴더 목록 보여 줘`로 실제 기기의 결과를 확인합니다. 별칭 추천은 허브의 `~/.ssh/config`에 적힌 명시적 이름입니다. 이름이 목록에 있어도 접속 상태를 뜻하지 않습니다.

설정 파일은 기기 로그인 계정의 `~/.botzip/worker/projects.json`입니다. UTF-8 JSON의 최상위 키가 프로젝트 별칭이며, 각 항목에는 실제 절대 경로와 허용 작업만 들어갑니다.

```json
{
  "work": {
    "path": "/Users/example/Projects/site",
    "actions": ["folders"]
  }
}
```

워커는 요청마다 허용 목록을 읽습니다. 권한을 회수하려면 해당 작업 또는 프로젝트 항목을 제거하세요. Mac과 Linux는 파일 모드 `600`, Windows는 소유 계정 전용 ACL을 사용하세요. Windows 시스템·관리자 권한은 OS의 관리 경계에 포함됩니다. `denied` 응답은 프로젝트 별칭과 허용 작업을, `config`는 파일 형식과 권한을, `project`는 실제 경로와 접근 권한을 확인하세요. SSH 오류는 3단계의 비대화형 접속으로 확인할 수 있습니다. 허브는 알려진 호스트 키 확인과 공개 키 인증을 요구합니다.

`folders`를 허용했다면 기기 안에서도 아래 명령으로 워커를 점검할 수 있습니다. `reply`에는 프로젝트의 폴더 목록이, 실패하면 `error`에 오류 코드가 들어갑니다.

**Mac · Linux**

```sh
printf '%s' '{"project":"work","action":"folders"}' | python3 -I "$HOME/.botzip/worker/devices.py" worker
```

**Windows PowerShell**

```powershell
'{"project":"work","action":"folders"}' | python -I "$HOME\.botzip\worker\devices.py" worker
```

기존 `--team-config` 방식에서는 `team.local.json`의 `specialists` 배열에 아래와 같은 항목을 두고 `python hub.py --team-config team.local.json`으로 허브를 시작합니다. `name`은 채팅에서 부르는 이름이고, `host`와 `project`는 각각 3단계와 1단계의 별칭입니다. 방에 초대한 기기는 직접 호출하거나 `@메인`을 통해 사용할 수 있습니다.

```json
{"name":"맥북1","role":"작업 폴더 조회","kind":"device","host":"my-device","project":"work","action":"folders","platform":"macos"}
```

SSH 호출은 최대 130초이며 JSON 요청과 응답의 크기 제한은 각각 128 KiB입니다. `folders` 요청에는 프로젝트 별칭과 작업 이름만 전송합니다.
