"""Distribution checks that do not need a network connection."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from urllib.parse import unquote, urlsplit
import zipfile

from scripts import package


ROOT = Path(__file__).resolve().parents[1]


class RepositoryTest(unittest.TestCase):
    def test_portable_build_requires_the_pinned_runtime_and_keeps_its_license(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "source.zip"
            runtime = folder / package.RUNTIME
            output = folder / "windows.zip"
            with zipfile.ZipFile(source, "w") as archive:
                archive.writestr("botzip/hub.py", "print('botzip')")
            with zipfile.ZipFile(runtime, "w") as archive:
                archive.writestr("python314._pth", "python314.zip\r\n.\r\n")
                archive.writestr("LICENSE.txt", "Python license")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                package.windows(source, output)
            self.assertFalse(output.exists())
            with patch.object(package, "SHA256", hashlib.sha256(runtime.read_bytes()).hexdigest()):
                package.windows(source, output)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(archive.read("botzip/hub.py"), b"print('botzip')")
                self.assertEqual(archive.read("botzip/runtime/LICENSE.txt"), b"Python license")
                self.assertIn(b"..", archive.read("botzip/runtime/python314._pth").splitlines())
                self.assertEqual(archive.comment, b"")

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
