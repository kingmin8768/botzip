"""Build source and optional Windows x64 archives from the committed public tree."""

import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
from urllib.request import urlopen
import zipfile


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
RUNTIME = "python-3.14.11-embed-amd64.zip"
# https://www.python.org/downloads/release/python-31411/
SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def windows(source, output):
    runtime = source.parent / RUNTIME
    if not runtime.exists():
        with urlopen(f"https://www.python.org/ftp/python/3.14.11/{RUNTIME}", timeout=60) as response:
            data = response.read(16 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError("Python download SHA-256 mismatch")
        runtime.write_bytes(data)
    if sha256(runtime) != SHA256:
        raise ValueError(f"Unexpected SHA-256 for {runtime}")
    shutil.copyfile(source, output)
    with zipfile.ZipFile(runtime) as bundle, zipfile.ZipFile(output, "a") as archive:
        for entry in bundle.infolist():
            content = bundle.read(entry)
            if entry.filename == "python314._pth":
                content += b"..\r\n"  # Allow imports from the bundled app, independent of the working directory.
            info = zipfile.ZipInfo("botzip/runtime/" + entry.filename, entry.date_time)
            archive.writestr(info, content, compress_type=zipfile.ZIP_DEFLATED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows", action="store_true", help="also bundle the pinned Windows x64 CPython runtime")
    args = parser.parse_args()
    DIST.mkdir(exist_ok=True)
    source = DIST / "botzip-source.zip"
    tree, timestamp = subprocess.check_output(["git", "show", "-s", "--format=%T %ct", "HEAD"],
                                              cwd=ROOT, text=True).split()
    subprocess.run(["git", "archive", "--format=zip", "--prefix=botzip/", "--mtime=@" + timestamp,
                    "-o", str(source), tree], cwd=ROOT, check=True)
    files = [source]
    if args.windows:
        files.append(DIST / "botzip-windows-x64.zip")
        windows(source, files[-1])
    checksums = "".join(f"{sha256(path)}  {path.name}\n" for path in files)
    (DIST / "SHA256SUMS.txt").write_text(checksums, encoding="ascii", newline="\n")
    print(checksums, end="")


if __name__ == "__main__":
    main()
