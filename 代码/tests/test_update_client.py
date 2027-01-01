"""更新交接测试，所有附件和更新程序均为临时替身。"""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bh3.updates import client
from bh3.updates.github import Release, UpdateCancelled, UpdateError


class UpdateClientTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "程序 和数据"
        self.root.mkdir()
        self.cache = self.root / "更新缓存"
        self.installed = self.root / client.HELPER
        self.installed.write_bytes(b"helper")
        self.version = self.root / "release-version.txt"
        self.version.write_text("2027.1.1.9", encoding="ascii")
        self.release = Release("2027.1.1.10", "", 7, "unused")
        self.patch = patch.multiple(client, APP_DIR=self.root, DATA_DIR=self.root, FROZEN=True,
                                    RESOURCE_DIR=self.root, CACHE=self.cache)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    @staticmethod
    def download(release, directory, *_):
        package = directory / release.filename
        package.write_bytes(b"package")
        package.with_suffix(".exe.sig").write_bytes(b"test")
        return package

    def prepare(self, cancelled=False):
        with patch.object(client, "download", side_effect=self.download):
            return client.prepare_update(self.release, None, lambda: cancelled)

    def test_sources_and_old_packages_never_install(self):
        with patch.object(client, "FROZEN", False):
            self.assertIsNone(client.current_version())
            with self.assertRaises(UpdateError):
                self.prepare()
        for version in ("2027.1.1.10", "2027.1.1.11", "2027.2.29.1"):
            self.version.write_text(version, encoding="ascii")
            with self.assertRaises(UpdateError):
                self.prepare()
        self.version.unlink()
        with self.assertRaises(UpdateError):
            client.current_version()
        self.assertFalse(self.cache.exists())

    @patch("bh3.updates.client.subprocess.Popen")
    @patch("bh3.updates.client.subprocess.run")
    def test_verified_update_starts_once_outside_app(self, run, spawn):
        run.return_value.returncode = 0
        plan = self.prepare()
        spawn.assert_not_called()
        self.assertEqual(run.call_args.args[0], [self.installed, "--verify",
                         plan.directory / self.release.filename, self.release.version])
        plan.launch()
        args = spawn.call_args.args[0]
        self.assertEqual(args[:3], [plan.directory / client.HELPER, "--apply", str(os.getpid())])
        self.assertEqual(args[-2:], [self.release.version, self.root])
        self.assertEqual(args[0].read_bytes(), b"helper")
        self.assertEqual(spawn.call_args.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")
        with self.assertRaises(UpdateError):
            plan.launch()
        spawn.assert_called_once()
        plan.cleanup()
        self.assertTrue(plan.directory.exists())

    @patch("bh3.updates.client.subprocess.run")
    def test_failed_check_cancel_and_failed_handoff_remove_only_own_files(self, run):
        run.return_value.returncode = 1
        with self.assertRaisesRegex(UpdateError, "签名"):
            self.prepare()
        run.return_value.returncode = 0
        with self.assertRaises(UpdateCancelled):
            self.prepare(cancelled=True)
        plan = self.prepare()
        with patch("bh3.updates.client.subprocess.Popen", side_effect=OSError), self.assertRaises(UpdateError):
            plan.launch()
        plan.cleanup()
        self.assertEqual(list(self.cache.iterdir()), [])
        self.assertTrue(self.installed.exists())

    def test_shared_lock_prevents_exclusive_install(self):
        import ctypes
        from ctypes import wintypes
        create = ctypes.WinDLL("kernel32", use_last_error=True).CreateFileW
        create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        create.restype = wintypes.HANDLE
        with client.hold_installation(), client.hold_installation():
            handle = create(str(self.root / "BH3Daily.update.lock"), 0xC0000000, 0, None, 3, 0, None)
            self.assertEqual(handle, wintypes.HANDLE(-1).value)
            self.assertEqual(ctypes.get_last_error(), 32)  # ERROR_SHARING_VIOLATION
