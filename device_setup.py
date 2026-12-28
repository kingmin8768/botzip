"""Downloadable SSH worker setup for Botzip's device connection."""

from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import re
import shlex
import stat
import subprocess
import sys
import tempfile
import zipfile

from devices import ACTIONS, ALIAS, MAX_BYTES


ROOT = Path(__file__).resolve().parent
MODULES = ("hub.py", "team.py", "knowledge.py", "workspace.py", "device_setup.py",
           "subscription.py", "connections.py", "bridge.py", "devices.py", "outbound_mcp.py", "outbound_http.py",
           "credential_vault.py")
LAUNCHER = """from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from device_setup import main

if __name__ == "__main__":
    sys.exit(main())
"""
README = """# 내 컴퓨터를 SSH 기기로 연결하기

1. 허브에서 받은 ZIP을 연결할 Windows, Mac 또는 Linux 컴퓨터로 옮겨 새 폴더에 모두 풉니다.
2. SSH로 로그인할 계정에서 터미널을 열고 압축을 푼 폴더로 이동합니다.
   Python 3.10 이상에서 Mac과 Linux는 `python3 -I setup.py`, Windows는 `python -I setup.py`를 실행하세요.
3. 이 기기의 프로젝트 폴더, 프로젝트 별칭, 허용할 작업을 입력하고 표시된 내용을 확인합니다.
   `folders`는 최상위 폴더 이름, `codex`는 질문과 방 문맥을 사용하는 읽기 전용 Codex 작업입니다.
4. 같은 ZIP의 [SSH 연결 안내](docs/devices.md)에 따라 원격 로그인, 허브 공개 키 등록,
   기기 지문 확인을 마치세요. 호스트 이름과 계정만 아는 경우 사용할 SSH 설정 예시도 있습니다.
5. 허브의 기기 연결에 SSH 별칭, 기기 플랫폼, 방금 정한 프로젝트 별칭과 작업을 입력합니다.
   방에서 기기 이름을 불러 실제 응답을 확인하세요.

설치 위치는 로그인 계정의 `~/.botzip/worker`입니다. 다른 프로젝트를 추가하거나
권한을 바꿀 때 같은 설치기를 다시 실행할 수 있습니다. SSH 개인 키는 허브의 OpenSSH에서 관리합니다.
"""


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _regular(path):
    info = path.lstat()
    if _linked(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError(f"일반 파일이어야 합니다: {path}")
    return info


def bundle() -> bytes:
    """Return a ZIP from this installation, independent of the hub's working directory."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in (*MODULES, "docs/devices.md"):
            source = ROOT / name
            _regular(source)
            archive.writestr(name, source.read_bytes())
        archive.writestr("setup.py", LAUNCHER)
        archive.writestr("README.md", README)
    return buf.getvalue()


def _local(path):
    if os.name != "nt":
        return True
    from ctypes import windll
    # Check before resolving a UNC path or touching a mapped network drive.
    return (re.fullmatch(r"[A-Za-z]:", path.drive) is not None
            and windll.kernel32.GetDriveTypeW(path.anchor) in (2, 3, 6))


def ssh_aliases() -> list[str]:
    """Read literal Botzip-compatible Host names only. Never run ssh or follow Include."""
    path = Path.home() / ".ssh/config"
    aliases = {}
    try:
        if not _local(path) or any(_linked(p.lstat()) for p in (path.parent.parent, path.parent)):
            return []
        if _regular(path).st_size > 1024 * 1024:
            return []
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.fullmatch(r"\s*Host(?:\s*=\s*|\s+)(.+)", line, re.I)
            if match:
                try:
                    names = shlex.split(match[1], comments=True)
                except ValueError:
                    continue
                for name in names:
                    if ALIAS.fullmatch(name):
                        aliases.setdefault(name.lower(), name)
    except (OSError, ValueError):
        return []
    return sorted(aliases.values(), key=str.lower)


# Create Windows directories with a protected DACL at creation. Check reused
# paths before trusting an old allowlist. No account names or user input in PS code.
WINDOWS_ACCESS = r"""
$ErrorActionPreference = 'Stop'
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$allowed = @($sid.Value, 'S-1-5-18', 'S-1-5-32-544')
$sidType = [System.Security.Principal.SecurityIdentifier]
$acl = New-Object System.Security.AccessControl.DirectorySecurity
$acl.SetOwner($sid)
$acl.SetAccessRuleProtection($true, $false)
$rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
    $sid, 'FullControl', 'ContainerInherit, ObjectInherit', 'None', 'Allow')
$acl.AddAccessRule($rule)
function Check-Access($path) {
    $item = Get-Item -Force -LiteralPath $path
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'reparse point' }
    $security = $item.GetAccessControl()
    if ($allowed -notcontains $security.GetOwner($sidType).Value) { throw 'owner' }
    $raw = [Security.AccessControl.RawSecurityDescriptor]::new($security.GetSecurityDescriptorSddlForm('All'))
    if ($null -eq $raw.DiscretionaryAcl) { throw 'missing DACL' }
    foreach ($ace in $raw.DiscretionaryAcl) {
        if ($ace.AceType -ne 'AccessDenied' -and
            ($ace.AceType -ne 'AccessAllowed' -or
             ($ace.SecurityIdentifier.Value -ne 'S-1-3-4' -and $allowed -notcontains $ace.SecurityIdentifier.Value))) {
            throw 'shared access'
        }
    }
}
$paths = ConvertFrom-Json $env:BOTZIP_SETUP_PATHS
foreach ($path in $paths.dirs) {
    if (-not [IO.Directory]::Exists($path)) { [void][IO.Directory]::CreateDirectory($path, $acl) }
    Check-Access $path
}
if ($paths.newConfig) {
    $private = New-Object System.Security.AccessControl.FileSecurity
    $private.SetOwner($sid)
    $private.SetAccessRuleProtection($true, $false)
    $private.AddAccessRule([Security.AccessControl.FileSystemAccessRule]::new($sid, 'FullControl', 'Allow'))
    [IO.File]::SetAccessControl($paths.newConfig, $private)
}
foreach ($path in $paths.files) {
    if (Test-Path -LiteralPath $path) { Check-Access $path }
}
"""


def _access(dirs, files, *, new_config=None):
    if os.name == "nt":
        ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        paths = json.dumps({"dirs": list(map(str, dirs)), "files": list(map(str, files)),
                            "newConfig": str(new_config) if new_config else None})
        run = subprocess.run([str(ps), "-NoProfile", "-NonInteractive", "-Command", WINDOWS_ACCESS],
                             env={**os.environ, "BOTZIP_SETUP_PATHS": paths},
                             capture_output=True, timeout=30)
        if run.returncode:
            raise ValueError("설치 경로의 소유자와 비공개 Windows ACL을 확인하세요.")
        return
    for path in (*dirs, *files):
        if path in dirs:
            path.mkdir(mode=0o700, exist_ok=True)
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        private_file = path.name == "projects.json" or path.name.startswith(".setup-")
        if (_linked(info) or info.st_uid != os.getuid()
                or info.st_mode & (0o077 if private_file else 0o022)
                or (path in dirs and not stat.S_ISDIR(info.st_mode))):
            raise ValueError(f"설치 경로의 소유자와 권한을 확인하세요: {path}")
        if sys.platform == "darwin":
            mode = subprocess.check_output(["/bin/ls", "-lde", str(path)]).split(None, 1)[0]
            if b"+" in mode:
                raise ValueError(f"설치 경로의 추가 ACL을 확인하세요: {path}")


@contextmanager
def _install_lock(worker):
    lock = worker / ".setup-lock"
    if os.path.lexists(lock):
        _regular(lock)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise ValueError("다른 설치가 진행 중입니다. 완료 후 다시 실행하세요.") from None
    try:
        yield
    finally:
        os.close(fd)


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("projects.json에 중복 키가 있습니다.")
    return obj


def _projects(config):
    if not os.path.lexists(config):
        return {}
    if _regular(config).st_size > MAX_BYTES:
        raise ValueError("projects.json 크기 제한을 초과했습니다.")
    data = json.loads(config.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    if not isinstance(data, dict):
        raise ValueError("projects.json에 프로젝트별 객체가 필요합니다.")
    for key, entry in data.items():
        if (not ALIAS.fullmatch(key) or not isinstance(entry, dict)
                or entry.keys() != {"path", "actions"} or not isinstance(entry["path"], str)
                or not Path(entry["path"]).is_absolute() or not isinstance(entry["actions"], list)
                or any(action not in ACTIONS for action in entry["actions"])):
            raise ValueError("기존 projects.json의 프로젝트 형식을 확인하세요.")
    return data


def _install(project, alias, actions):
    worker = Path.home() / ".botzip/worker"
    config = worker / "projects.json"
    if not _local(worker) or _linked(worker.parent.parent.lstat()):
        raise ValueError("설치에는 이 계정의 로컬 홈 폴더가 필요합니다.")
    # Validate each ancestor before creating anything beneath it.
    _access([worker.parent, worker], [worker / ".setup-lock"])
    with _install_lock(worker):
        _access([], [config, *(worker / name for name in MODULES)])
        projects = _projects(config)
        entry = {"path": str(project), "actions": actions}
        missing = []
        for name in MODULES:
            source, dest = ROOT / name, worker / name
            info = _regular(source)
            if not os.path.lexists(dest):
                missing.append(name)
            elif _regular(dest).st_size != info.st_size or dest.read_bytes() != source.read_bytes():
                raise ValueError(f"기존 파일의 내용이 다릅니다. 백업 후 별도로 검토하세요: {dest}")

        changed = alias not in projects or projects[alias] != entry
        if changed:
            if alias in projects:
                print("기존 설정", json.dumps(projects[alias], ensure_ascii=False))
            print(alias, "새 설정", json.dumps(entry, ensure_ascii=False))
            if input("이 프로젝트에 적용하려면 yes 입력: ").strip().lower() != "yes":
                print("설치를 취소했습니다.")
                return False
        updated = {**projects, alias: entry}
        data = (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if changed and len(data) > MAX_BYTES:
            raise ValueError("병합한 projects.json이 워커의 크기 제한을 초과합니다.")
        # Stage whole files first. Link missing modules exclusively, then commit
        # the selected grant atomically. A stopped install can simply be retried.
        if missing or changed:
            with tempfile.TemporaryDirectory(dir=worker, prefix=".setup-") as directory:
                stage = Path(directory)
                temp_config = stage / config.name
                if changed:
                    fd = os.open(temp_config, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    with os.fdopen(fd, "wb") as out:
                        _access([], [temp_config], new_config=temp_config)
                        out.write(data)
                for name in missing:
                    fd = os.open(stage / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                    with os.fdopen(fd, "wb") as out:
                        out.write((ROOT / name).read_bytes())
                if _projects(config) != projects:
                    raise ValueError("설치 중 projects.json이 변경되었습니다. 다시 실행하세요.")
                for name in missing:
                    os.link(stage / name, worker / name)
                if changed:
                    os.replace(temp_config, config)
    return True


def main():
    try:
        print("SSH로 로그인할 이 계정에 Botzip 워커를 설치합니다. SSH 준비 절차는 docs/devices.md에 있습니다.")
        path = Path(input("허용할 프로젝트 폴더의 전체 경로: ").strip()).expanduser()
        if not path.is_absolute() or not _local(path):
            raise ValueError("로컬 폴더의 절대 경로를 입력하세요.")
        project = path.resolve(strict=True)
        if not project.is_dir() or not _local(project):
            raise ValueError("존재하는 로컬 폴더를 선택하세요.")
        alias = input("프로젝트 별칭 (예: work): ").strip()
        if not ALIAS.fullmatch(alias):
            raise ValueError("별칭은 영문·숫자로 시작하는 영문, 숫자, _, - 조합 1~64자입니다.")
        print("folders는 최상위 폴더 조회, codex는 질문과 방 문맥을 전달하는 읽기 전용 Codex 실행입니다.")
        choice = input("허용할 작업 (folders / codex / folders,codex): ").strip()
        selected = {part.strip() for part in choice.split(",")}
        if not selected.issubset(ACTIONS):
            raise ValueError("허용할 작업을 표시된 이름으로 선택하세요.")
        actions = [action for action in ACTIONS if action in selected]
        if _install(project, alias, actions):
            print(f"워커 준비 완료. 허브 기기 연결에 프로젝트 별칭 {alias} 및 허용 작업 {', '.join(actions)} 입력.")
            print("SSH 연결 확인 방법은 docs/devices.md를 열어 보세요.")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\n설치를 취소했습니다.", file=sys.stderr)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(f"설치 중단: {error}", file=sys.stderr)
    return 1
