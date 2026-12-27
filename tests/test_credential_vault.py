import hmac
import os
from pathlib import Path
import secrets
import subprocess
import sys
import unittest
from unittest.mock import patch

import credential_vault as vault


class VaultTest(unittest.TestCase):
    def test_unsupported_platform_and_invalid_data(self):
        token = secrets.token_urlsafe(48)
        with patch.object(sys, "platform", "win32"), patch.object(vault, "_run") as run:
            self.assertFalse(vault.available())
            self.assertIsNone(vault.save(token))
            with self.assertRaises(ValueError):
                vault.save(token + "\n")
            for ref in (b"", b"anything", vault.PREFIX, vault.PREFIX + b"*" * 32, "ref"):
                for operation in (vault.load, vault.remove):
                    with self.assertRaises(ValueError):
                        operation(ref)
            run.assert_not_called()

    def test_save_returns_unique_opaque_refs_and_surfaces_failures(self):
        token = secrets.token_urlsafe(48)
        with patch.object(vault, "_operation", return_value=(0, b"")):
            a, b = vault.save(token), vault.save(token)
            self.assertNotEqual(a, b)
            self.assertFalse(token.encode() in a)
            self.assertRegex(a, rb"^botzip-vault:v1:[0-9a-f]{32}$")
        with patch.object(vault, "_operation", return_value=(1, token.encode())):
            for fn, arg in ((vault.save, token), (vault.load, a), (vault.remove, a)):
                with self.assertRaises(RuntimeError) as raised:
                    fn(arg)
                self.assertFalse(token in str(raised.exception))

    def test_linux_checks_native_vault_before_sending_secret_on_stdin(self):
        token = secrets.token_urlsafe(48)
        wire = []

        def run(argv, **kwargs):
            self.assertTrue(all(token not in arg for arg in argv))
            self.assertTrue(all(token not in v for v in kwargs["env"].values()))
            self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
            self.assertGreater(kwargs["timeout"], 0)
            if argv[0].endswith("gdbus"):
                if argv[-2:] == ["org.freedesktop.Secret.Service.ReadAlias", "default"]:
                    output = b"(objectpath '/org/freedesktop/secrets/collection/login',)\n"
                else:
                    output = b"(<false>,)\n"
                self.assertEqual(kwargs["input"], b"")
            else:
                wire.append(argv)
                self.assertTrue(hmac.compare_digest(kwargs["input"], token.encode()))
                output = b""
            return subprocess.CompletedProcess(argv, 0, output)

        with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {
                "DBUS_SESSION_BUS_ADDRESS": "unix:path=/test-bus", "G_DBUS_DEBUG": "message",
                "SECRET_BACKEND": "file"}), patch.object(vault.shutil, "which", side_effect=lambda n, path: "/usr/bin/" + n), \
                patch.object(subprocess, "run", side_effect=run):
            ref = vault.save(token)
        self.assertEqual(len(wire), 1)
        self.assertIn("store", wire[0])
        self.assertIn(vault._account(ref), wire[0])

    def test_locked_missing_or_ephemeral_collection_allows_memory_fallback(self):
        def response(data):
            return subprocess.CompletedProcess([], 0, data)

        valid = response(b"(objectpath '/org/freedesktop/secrets/collection/login',)")
        for sequence in ([response(b"(objectpath '/',)")],
                         [response(b"(objectpath '/org/freedesktop/secrets/collection/session',)")],
                         [valid, response(b"(<true>,)")]):
            with patch.object(sys, "platform", "linux"), patch.dict(os.environ, {
                    "DBUS_SESSION_BUS_ADDRESS": "unix:path=/test-bus"}), patch.object(vault.shutil, "which", return_value="/usr/bin/gdbus"), \
                    patch.object(vault, "_run", side_effect=sequence):
                self.assertIsNone(vault.save(secrets.token_urlsafe()))

    def test_mac_helper_uses_only_private_pipes_and_redacts_timeout(self):
        token = secrets.token_urlsafe(48)

        def timeout(argv, **kwargs):
            self.assertTrue(all(token not in arg for arg in argv))
            self.assertIs(kwargs["stdout"], subprocess.PIPE)
            self.assertIs(kwargs["stderr"], subprocess.DEVNULL)
            self.assertTrue(hmac.compare_digest(kwargs["input"], token.encode()))
            raise subprocess.TimeoutExpired(argv, 4, output=kwargs["input"])

        with patch.object(sys, "platform", "darwin"), patch.object(subprocess, "run", side_effect=timeout):
            with self.assertRaises(RuntimeError) as raised:
                vault.save(token)
        self.assertFalse(token in str(raised.exception))
        self.assertIsNone(raised.exception.__context__)

    @unittest.skipUnless(os.environ.get("BOTZIP_TEST_NATIVE_VAULT") == "1", "requires an unlocked test vault")
    def test_real_native_vault_survives_separate_python_process(self):
        self.assertTrue(vault.available())
        token = secrets.token_urlsafe(48)
        ref = vault.save(token)
        self.assertIsInstance(ref, bytes)
        self.addCleanup(vault.remove, ref)
        sibling = vault.save(secrets.token_urlsafe(48))
        self.assertIsInstance(sibling, bytes)
        self.addCleanup(vault.remove, sibling)
        child = (
            "import hmac,sys; sys.path.insert(0,sys.argv[1]); import credential_vault as v; "
            "sys.exit(0 if hmac.compare_digest(v.load(bytes.fromhex(sys.argv[2])).encode(),"
            "sys.stdin.buffer.read()) else 1)"
        )
        run = subprocess.run([sys.executable, "-I", "-c", child, str(Path(vault.__file__).parent), ref.hex()],
                             input=token.encode(), capture_output=True, timeout=20)
        self.assertEqual(run.returncode, 0)
        self.assertFalse(run.stdout or run.stderr)
        vault.remove(ref)
        vault.remove(ref)
        with self.assertRaises(RuntimeError):
            vault.load(ref)
        self.assertTrue(bool(vault.load(sibling)))


if __name__ == "__main__":
    unittest.main()
