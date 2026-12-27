"""Optional per-user bearer storage. Persist only the opaque bytes returned by save."""

from pathlib import Path
import os
import re
import secrets
import shutil
import subprocess
import sys


PREFIX = b"botzip-vault:v1:"
SERVICE = "org.botzip.connections"
TIMEOUT = 4
_UNAVAILABLE = 75
_ERROR = "시스템 자격 증명 저장소 작업을 완료하지 못했습니다."


def _account(ref):
    if (not isinstance(ref, bytes) or not ref.startswith(PREFIX)
            or not re.fullmatch(rb"[0-9a-f]{32}", ref[len(PREFIX):])):
        raise ValueError("자격 증명 참조 형식을 확인하세요.")
    return ref[len(PREFIX):].decode("ascii")


def _run(argv, env, data=b""):
    # Only anonymous pipes carry credential bytes. Never expose a child diagnostic,
    # exception with partial output, inherited debug logging, or a terminal prompt.
    try:
        return subprocess.run(argv, input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                              start_new_session=True, timeout=TIMEOUT, check=False)
    except (OSError, subprocess.SubprocessError):
        pass
    raise RuntimeError(_ERROR)


def _linux(action, account, data, env):
    tool = shutil.which("secret-tool", path=os.defpath)
    dbus = shutil.which("gdbus", path=os.defpath)
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS")
    if not address:
        bus = Path(env.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "bus"
        if not bus.is_socket():
            return _UNAVAILABLE, b""
        address = "unix:path=" + str(bus)
    if not tool or not dbus or not all(a.startswith("unix:") for a in address.split(";")):
        return _UNAVAILABLE, b""
    env.update(DBUS_SESSION_BUS_ADDRESS=address, SECRET_BACKEND="service")
    root = "/org/freedesktop/secrets"
    call = [dbus, "call", "--session", "--timeout", "2", "--dest", "org.freedesktop.secrets", "--object-path"]
    alias = _run([*call, root, "--method", "org.freedesktop.Secret.Service.ReadAlias", "default"], env)
    match = re.fullmatch(rb"\(objectpath '(/[A-Za-z0-9_/]+)',\)\s*", alias.stdout)
    if alias.returncode or not match or match[1] == b"/org/freedesktop/secrets/collection/session":
        return _UNAVAILABLE, b""
    collection = match[1].decode("ascii")
    locked = _run([*call, collection, "--method", "org.freedesktop.DBus.Properties.Get",
                   "org.freedesktop.Secret.Collection", "Locked"], env)
    if locked.returncode or locked.stdout.strip() != b"(<false>,)":
        return _UNAVAILABLE, b""
    if action == "probe":
        return 0, b""

    attrs = ["application", SERVICE, "botzip-ref", account]
    if action == "save":
        args = ["store", "--collection", collection, "--label", "Botzip connection"]
    else:
        # Check both result sets before lookup: secret-tool lookup can otherwise
        # try to unlock an item. clear deletes every match, so require a unique item.
        query = "{'application': '" + SERVICE + "', 'botzip-ref': '" + account + "'}"
        found = _run([*call, root, "--method", "org.freedesktop.Secret.Service.SearchItems", query], env)
        paths = found.stdout.strip()
        if found.returncode == 0 and paths == b"(@ao [], @ao [])":
            return (0 if action == "remove" else 1), b""
        if (found.returncode or not re.fullmatch(
                rb"\(\[objectpath '/[A-Za-z0-9_/]+'\], @ao \[\]\)", paths)):
            return 1, b""
        args = ["lookup" if action == "load" else "clear"]
    run = _run([tool, *args, *attrs], env, data)
    return run.returncode, run.stdout if action == "load" and not run.returncode else b""


def _operation(action, account="", data=b""):
    env = {k: os.environ[k] for k in ("HOME", "XDG_RUNTIME_DIR", "TMPDIR") if k in os.environ}
    env.update(PATH=os.defpath, LC_ALL="C")
    if sys.platform == "darwin":
        result = _run([sys.executable, "-I", "-S", str(Path(__file__).resolve()), action, account], env, data)
        return result.returncode, result.stdout
    if sys.platform.startswith("linux"):
        return _linux(action, account, data, env)
    return _UNAVAILABLE, b""


def available() -> bool:
    """Check for an unlocked native vault without writing a probe credential."""
    try:
        return _operation("probe")[0] == 0
    except (RuntimeError, OSError):
        return False


def save(token: str) -> bytes | None:
    """Create a fresh item; None permits the caller's memory-only fallback."""
    if not isinstance(token, str) or not re.fullmatch(r"[!-~]{1,8192}", token):
        raise ValueError("인증 키 형식을 확인하세요.")
    account = secrets.token_hex(16)
    status, _ = _operation("save", account, token.encode("ascii"))
    if status == _UNAVAILABLE:
        return None
    if status:
        raise RuntimeError(_ERROR)
    return PREFIX + account.encode("ascii")


def load(ref: bytes) -> str:
    status, data = _operation("load", _account(ref))
    if status or not re.fullmatch(rb"[!-~]{1,8192}", data):
        raise RuntimeError(_ERROR)
    return data.decode("ascii")


def remove(ref: bytes) -> None:
    """Delete only the named item. Already absent succeeds; backend failures raise."""
    status, _ = _operation("remove", _account(ref))
    if status:
        raise RuntimeError(_ERROR)


def _mac_worker(action, account):
    # One isolated, time-limited process per operation. User-interaction policy is
    # process-wide, so changing it here never affects other Keychain clients.
    import ctypes as c

    lib = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
    ptr, uint, string = c.c_void_p, c.c_uint32, c.c_char_p
    scope = [ptr, uint, string, uint, string]
    lib.SecKeychainSetUserInteractionAllowed.argtypes = [c.c_ubyte]
    lib.SecKeychainCopyDefault.argtypes = [c.POINTER(ptr)]
    lib.SecKeychainGetStatus.argtypes = [ptr, c.POINTER(uint)]
    lib.SecKeychainAddGenericPassword.argtypes = [*scope, uint, ptr, c.POINTER(ptr)]
    lib.SecKeychainFindGenericPassword.argtypes = [*scope, c.POINTER(uint), c.POINTER(ptr), c.POINTER(ptr)]
    lib.SecKeychainItemDelete.argtypes = [ptr]
    lib.SecKeychainItemFreeContent.argtypes = [ptr, ptr]
    keychain, flags = ptr(), uint()
    if (lib.SecKeychainSetUserInteractionAllowed(0) or lib.SecKeychainCopyDefault(c.byref(keychain))
            or lib.SecKeychainGetStatus(keychain, c.byref(flags)) or flags.value & 7 != 7):
        return _UNAVAILABLE
    if action == "probe":
        return 0
    service = SERVICE.encode("ascii")
    key = account.encode("ascii")
    args = (keychain, len(service), service, len(key), key)
    if action == "save":
        data = sys.stdin.buffer.read(8193)
        if not re.fullmatch(rb"[!-~]{1,8192}", data):
            return 1
        return int(lib.SecKeychainAddGenericPassword(*args, len(data), data, None) != 0)
    size, password, item = uint(), ptr(), ptr()
    if action == "remove":
        status = lib.SecKeychainFindGenericPassword(*args, None, None, c.byref(item))
        if status == -25300:  # errSecItemNotFound
            return 0
        return int(bool(status or lib.SecKeychainItemDelete(item)))
    status = lib.SecKeychainFindGenericPassword(*args, c.byref(size), c.byref(password), None)
    if status:
        return 1
    try:
        if not 0 < size.value <= 8192:
            return 1
        sys.stdout.buffer.write(c.string_at(password, size.value))
    finally:
        lib.SecKeychainItemFreeContent(None, password)
    return 0


if __name__ == "__main__":
    import stat
    if (sys.platform != "darwin" or len(sys.argv) != 3
            or not all(stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in (0, 1))):
        sys.exit(1)
    op, identity = sys.argv[1:]
    if op != "probe" and (op not in ("save", "load", "remove") or not re.fullmatch("[0-9a-f]{32}", identity)):
        sys.exit(1)
    try:
        sys.exit(_mac_worker(op, identity))
    except (OSError, AttributeError):
        sys.exit(_UNAVAILABLE)
