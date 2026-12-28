import errno
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import hub


class StartupTest(unittest.TestCase):
    def test_default_can_move_but_an_explicit_port_is_exclusive(self):
        with hub.bind_hub(0) as first:
            busy = first.server_port
            with patch.object(hub, "DEFAULT_PORT", busy), hub.bind_hub() as second:
                self.assertEqual(second.server_address[0], "127.0.0.1")
                self.assertNotEqual(second.server_port, busy)
            with self.assertRaises(OSError):
                hub.bind_hub(busy)

    def test_unrelated_bind_error_is_not_retried(self):
        with patch.object(hub, "HubServer", side_effect=OSError(errno.EMFILE, "files")) as server:
            with self.assertRaises(OSError):
                hub.bind_hub()
            server.assert_called_once()

    def test_implicit_launch_keeps_the_bridge_port_for_the_same_profile(self):
        with tempfile.TemporaryDirectory() as folder, patch("hub.Room"), patch("builtins.print"), \
                patch("sys.argv", ["hub.py", "--data-dir", folder]), patch("sys.stderr"):
            seen = []
            def record(server):
                seen.append(server.server_port)
            with patch.object(hub.HubServer, "serve_forever", record), hub.bind_hub(0) as busy, \
                    patch.object(hub, "DEFAULT_PORT", busy.server_port):
                hub.main()
                self.assertNotEqual(seen[0], busy.server_port)
                busy.server_close()
                hub.main()
                self.assertEqual(seen[1], seen[0])
                with hub.bind_hub(seen[0]), self.assertRaises(SystemExit):
                    hub.main()
                with patch("sys.argv", ["hub.py", "--data-dir", folder, "--port", "0"]):
                    hub.main()
                hub.main()
                self.assertEqual(seen[-1], seen[0])
                (Path(folder) / "hub.port").write_text("99999")
                with self.assertRaises(SystemExit):
                    hub.main()

    def test_invalid_port_errors_before_opening_a_browser(self):
        with patch("sys.argv", ["hub.py", "--port", "65536"]), patch("sys.stderr"), \
                patch("webbrowser.open") as launch, self.assertRaises(SystemExit) as err:
            hub.main()
        self.assertEqual(err.exception.code, 2)
        launch.assert_not_called()

    def test_only_open_launches_the_assigned_loopback_url(self):
        with tempfile.TemporaryDirectory() as folder, patch("hub.Room"), patch("builtins.print"), \
                patch.object(hub.HubServer, "serve_forever"), patch("webbrowser.open") as launch:
            opened = threading.Event()
            launch.side_effect = lambda url: opened.set()
            args = ["hub.py", "--port", "0", "--data-dir", folder]
            for extra in ([], ["--open", "--no-open"]):
                with patch("sys.argv", args + extra):
                    hub.main()
            launch.assert_not_called()
            with patch("sys.argv", args + ["--open"]):
                hub.main()
            self.assertTrue(opened.wait(3))
            self.assertRegex(launch.call_args.args[0], r"^http://127\.0\.0\.1:[1-9]\d+$")
            launch.assert_called_once()
