"""Distribution checks that do not need a network connection."""

import calendar
from contextlib import redirect_stdout
import hashlib
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote, urlsplit
import zipfile

from scripts import package


ROOT = Path(__file__).resolve().parents[1]


class RepositoryTest(unittest.TestCase):
    @unittest.skipUnless((ROOT / ".git").exists() and shutil.which("git"), "requires a Git checkout")
    def test_archive_dates_use_utc_even_when_built_in_korea(self):
        epoch = int(subprocess.check_output(["git", "show", "-s", "--format=%ct", "HEAD"],
                                            cwd=ROOT, env=os.environ))
        with tempfile.TemporaryDirectory() as tmp, patch.object(package, "DIST", Path(tmp)), \
                patch.dict(os.environ, TZ="KST-9"), patch.object(sys, "argv", ["package.py"]), \
                redirect_stdout(io.StringIO()):
            package.main()
            with zipfile.ZipFile(Path(tmp) / "botzip-source.zip") as archive:
                date = archive.getinfo("botzip/start.sh").date_time
                self.assertAlmostEqual(calendar.timegm(date), epoch, delta=1)  # ZIP rounds to two seconds.

    def test_portable_build_requires_the_pinned_runtime_and_keeps_its_license(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "source.zip"
            runtime = folder / package.WINDOWS["windows-x64"][0]
            output = folder / "windows.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("botzip/hub.py", "print('botzip')")
            with zipfile.ZipFile(runtime, "w") as archive:
                archive.writestr("python314._pth", "python314.zip\r\n.\r\n")
                archive.writestr("LICENSE.txt", "Python license")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                package.windows(source, output)
            self.assertFalse(output.exists())
            with patch.dict(package.WINDOWS, {"windows-x64": (runtime.name, package.sha256(runtime))}):
                package.windows(source, output)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.read("botzip/hub.py"), b"print('botzip')")
                self.assertEqual(archive.read("botzip/runtime/LICENSE.txt"), b"Python license")
                self.assertIn(b"..", archive.read("botzip/runtime/python314._pth").splitlines())
                self.assertEqual(archive.comment, b"")

    def test_unix_archive_keeps_executable_files_internal_links_and_licenses(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "source.zip"
            output = folder / "botzip.tar.gz"
            with zipfile.ZipFile(source, "w") as archive:
                script = zipfile.ZipInfo("botzip/start.sh")
                script.external_attr = 0o100755 << 16
                archive.writestr(script, b"#!/bin/sh\n")
                archive.writestr("botzip/hub.py", b"pass")
            runtime, notices = folder / "runtime.tar.gz", folder / "notices.tar.gz"
            with tarfile.open(notices, "w:gz") as archive:
                notice = tarfile.TarInfo("source/LICENSE.sqlite.txt")
                notice.size = 4
                archive.addfile(notice, io.BytesIO(b"text"))
            for target in ["python3.14", "../../../outside", "/usr/bin/python"]:
                with tarfile.open(runtime, "w:gz") as archive:
                    binary = tarfile.TarInfo("python/bin/python3.14")
                    binary.mode = 0o775
                    archive.addfile(binary)
                    link = tarfile.TarInfo("python/bin/python3")
                    link.type, link.linkname = tarfile.SYMTYPE, target
                    archive.addfile(link)
                with patch.object(package, "download", side_effect=[runtime, notices]):
                    if target != "python3.14":
                        with self.assertRaises(ValueError):
                            package.unix(source, output, "macos-arm64")
                        continue
                    package.unix(source, output, "macos-arm64")
                with tarfile.open(output) as archive:
                    self.assertEqual(archive.getmember("botzip/start.sh").mode, 0o755)
                    self.assertEqual(archive.getmember("botzip/hub.py").mode, 0o644)
                    self.assertEqual(archive.getmember("botzip/runtime/bin/python3.14").mode, 0o755)
                    self.assertEqual(archive.getmember("botzip/runtime/bin/python3").linkname, "python3.14")
                    self.assertEqual(archive.extractfile("botzip/runtime/licenses/LICENSE.sqlite.txt").read(), b"text")

    def test_failed_download_is_not_cached(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(package, "urlopen", return_value=io.BytesIO(b"damaged")):
            dest = Path(tmp) / "runtime.tar.gz"
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                package.download(dest, "https://example.org/runtime", "0" * 64)
            self.assertFalse(dest.exists())

    def test_local_documentation_links(self):
        for folder in (ROOT, ROOT / "docs", ROOT / "examples", ROOT / "web/vendor"):
            for document in folder.glob("*.md"):
                content = document.read_text(encoding="utf-8")
                links = re.findall(r"\]\(([^)]+)\)", content)
                links.extend(re.findall(r'<(?:img|a)\s+(?:src|href)="([^"]+)"', content))
                for link in links:
                    url = urlsplit(link)
                    if not url.scheme and url.path:
                        with self.subTest(document=document.name, link=link):
                            target = (document.parent / unquote(url.path)).resolve()
                            self.assertTrue(target.is_relative_to(ROOT) and target.exists())

    @unittest.skipUnless((ROOT / ".git").exists() and shutil.which("git"), "requires a Git checkout")
    def test_private_files_stay_out_of_git(self):
        private = [".codex-attachments/clip.mp4", ".env.local", "team.local.json",
                   "subscription-runners.json", "outbound-mcp.local.json", "pair.json",
                   "google-service-account.json", "data/dots/bridge.toml",
                   "room.sqlite3-wal", "room.managed-relay.sqlite3", "data/hub.port", "worker/projects.json"]
        # On Windows, patch.dict restores empty values in os.environ but not in the native environment.
        ignored = subprocess.check_output(
            ["git", "check-ignore", "--no-index", "--", *private], cwd=ROOT, env=os.environ, text=True)
        self.assertCountEqual(ignored.splitlines(), private)
        tracked = subprocess.check_output(
            ["git", "ls-files", "--cached", "--ignored", "--exclude-per-directory=.gitignore"],
            cwd=ROOT, env=os.environ)
        self.assertFalse(tracked, "Review tracked files that match .gitignore before sharing")
