"""Distribution checks that do not need a network connection."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]


class RepositoryTest(unittest.TestCase):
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
                   "room.sqlite3-wal", "room.managed-relay.sqlite3", "worker/projects.json"]
        # On Windows, patch.dict restores empty values in os.environ but not in the native environment.
        ignored = subprocess.check_output(
            ["git", "check-ignore", "--no-index", "--", *private], cwd=ROOT, env=os.environ, text=True)
        self.assertCountEqual(ignored.splitlines(), private)
        tracked = subprocess.check_output(
            ["git", "ls-files", "--cached", "--ignored", "--exclude-per-directory=.gitignore"],
            cwd=ROOT, env=os.environ)
        self.assertFalse(tracked, "Review tracked files that match .gitignore before sharing")
