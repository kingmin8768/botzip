"""Bundle the committed public tree with optional, pinned CPython runtimes."""

import argparse
import calendar
import gzip
import hashlib
import os
from pathlib import Path
import posixpath
import shutil
import subprocess
import tarfile
from urllib.request import urlopen
import zipfile


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
# https://www.python.org/downloads/release/python-31411/
WINDOWS = {
    "windows-x64": ("python-3.14.11-embed-amd64.zip", "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"),
    "windows-arm64": ("python-3.14.11-embed-arm64.zip", "e3468b4af2bec7dd6390a271f347213b1a18658b0bf33a9d2b73554a2fba536e"),
}
# https://github.com/astral-sh/python-build-standalone/releases/tag/20261215
BUILD = "20261215"
NOTICES = "05b0f102c23732e11ebeab2a65e5e16c378cd786eaf59c4337772ec15f023fb0"
UNIX = {
    "macos-arm64": ("aarch64-apple-darwin", "31560ea435133f1f81691492e56a84471e618ce242a835eb87e24c79c57c993c"),
    "macos-x64": ("x86_64-apple-darwin", "9e108fdb39f20ebcd1e618c3ece8d34e9b98731429e5f81729c867e94604b191"),
    "linux-x64": ("x86_64-unknown-linux-gnu", "af8720bd1e0d71d84f3da6cbf0d8ac93fc1bc381e868f173c880a3f134bd0b19"),
    "linux-arm64": ("aarch64-unknown-linux-gnu", "0d5e1d3b73331d78d11d2d8653f20fb6efb1ac2fac62845cd7fdd87dc2da2758"),
}


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def download(path, url, expected):
    if path.exists():
        if sha256(path) != expected:
            raise ValueError(f"Unexpected SHA-256 for {path}")
    else:
        with urlopen(url, timeout=90) as response:
            data = response.read(48 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Download SHA-256 mismatch for {path.name}")
        path.write_bytes(data)
    return path


def windows(source, output, target="windows-x64"):
    name, digest = WINDOWS[target]
    runtime = download(source.parent / name, f"https://www.python.org/ftp/python/3.14.11/{name}", digest)
    shutil.copyfile(source, output)
    with zipfile.ZipFile(runtime) as bundle, zipfile.ZipFile(output, "a") as archive:
        for entry in bundle.infolist():
            content = bundle.read(entry)
            if entry.filename == "python314._pth":
                content += b"..\r\n"  # Allow imports from the bundled app, independent of the working directory.
            info = zipfile.ZipInfo("botzip/runtime/" + entry.filename, entry.date_time)
            archive.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED)


def unix(source, output, target):
    triple, digest = UNIX[target]
    name = f"cpython-3.14.11+{BUILD}-{triple}-install_only_stripped.tar.gz"
    runtime = download(source.parent / name,
                       f"https://github.com/astral-sh/python-build-standalone/releases/download/{BUILD}/{name}", digest)
    notices = download(source.parent / f"python-build-standalone-{BUILD}.tar.gz",
                       f"https://codeload.github.com/astral-sh/python-build-standalone/tar.gz/refs/tags/{BUILD}", NOTICES)

    # Stream files without extracting Unix symlinks on the build host.
    with output.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as stream, \
            tarfile.open(fileobj=stream, mode="w") as archive:
        with zipfile.ZipFile(source) as app:
            for item in app.infolist():
                if not item.is_dir():
                    info = tarfile.TarInfo(item.filename)
                    info.mtime = calendar.timegm(item.date_time)
                    info.mode = 0o755 if (item.external_attr >> 16) & 0o111 else 0o644
                    info.size = item.file_size
                    with app.open(item) as data:
                        archive.addfile(info, data)
        with tarfile.open(runtime) as bundle:
            for entry in bundle:
                path = entry.name
                dest = posixpath.normpath(posixpath.join(posixpath.dirname(path), entry.linkname))
                if (not path.startswith("python/") or posixpath.normpath(path) != path
                        or not (entry.isfile() or entry.issym() and dest.startswith("python/"))):
                    raise ValueError(f"Unexpected runtime entry: {path}")
                info = tarfile.TarInfo("botzip/runtime/" + path.removeprefix("python/"))
                info.mtime = int(entry.mtime)
                info.mode = 0o755 if entry.mode & 0o111 else 0o644
                info.size, info.type, info.linkname = entry.size, entry.type, entry.linkname
                archive.addfile(info, bundle.extractfile(entry) if entry.isfile() else None)
        # The install-only archives omit the upstream third-party license directory.
        with tarfile.open(notices) as upstream:
            for entry in upstream:
                if entry.isfile() and entry.name.count("/") == 1 and posixpath.basename(entry.name).startswith("LICENSE"):
                    info = tarfile.TarInfo("botzip/runtime/licenses/" + posixpath.basename(entry.name))
                    info.mtime = int(entry.mtime)
                    info.size = entry.size
                    archive.addfile(info, upstream.extractfile(entry))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    targets = list(WINDOWS) + list(UNIX)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--windows", dest="target", action="store_const", const="windows-x64",
                         help="alias for --target windows-x64")
    options.add_argument("--target", choices=targets, help="also build this portable archive")
    options.add_argument("--all", action="store_true", help="build every portable archive")
    args = parser.parse_args()
    DIST.mkdir(exist_ok=True)
    source = DIST / "botzip-source.zip"
    tree, timestamp = subprocess.check_output(["git", "show", "-s", "--format=%T %ct", "HEAD"],
                                              cwd=ROOT, env=os.environ, text=True).split()
    # ZIP stores local date fields. Use UTC so conversion to tar never adds the builder's time offset.
    subprocess.run(["git", "archive", "--format=zip", "--prefix=botzip/", "--mtime=@" + timestamp,
                    "-o", str(source), tree], cwd=ROOT, env=dict(os.environ, TZ="UTC"), check=True)
    files = [source]
    if not args.all:
        targets = [args.target] if args.target else []
    for target in targets:
        build, suffix = (windows, "zip") if target in WINDOWS else (unix, "tar.gz")
        output = DIST / f"botzip-{target}.{suffix}"
        build(source, output, target)
        files.append(output)
    checksums = "".join(f"{sha256(path)}  {path.name}\n" for path in files)
    (DIST / "SHA256SUMS.txt").write_text(checksums, encoding="ascii", newline="\n")
    print(checksums, end="")


if __name__ == "__main__":
    main()
