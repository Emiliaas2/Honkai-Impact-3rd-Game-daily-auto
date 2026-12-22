"""通过临时发布目录验证一键打包，不调用真实编译器。"""

from datetime import date
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from 安装包 import one_click


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.release = self.root / "发布"
        self.release.mkdir()
        self.today = date(2026, 12, 23)

    def test_revision_resets_on_new_date(self):
        self.assertEqual(one_click.next_version(self.today, "2026.12.22.9", self.release), "2026.12.23.1")

    def test_revision_uses_highest_existing_number(self):
        for suffix in ("2", "10", "bad"):
            (self.release / f"BH3Daily-Setup-v2026.12.23.{suffix}.exe").touch()
        for current, expected in ((3, 11), (14, 15)):
            self.assertEqual(one_click.next_version(self.today, f"2026.12.23.{current}", self.release),
                             f"2026.12.23.{expected}")

    def test_invalid_versions_stop_build(self):
        for current in ("", "2026.2.30.1", "2026.12.24.1", "2026.12.23.65535"):
            with self.subTest(current=current), self.assertRaises(ValueError):
                one_click.next_version(self.today, current, self.release)

    def test_double_click_opens_release_directory(self):
        target = self.release / "BH3Daily-Setup-v2026.12.23.1.exe"
        with patch.object(one_click, "build", return_value=target), patch("sys.argv", ["one_click.py"]), \
                patch("os.startfile") as open_folder, patch("builtins.print"):
            self.assertEqual(one_click.main(), 0)
            open_folder.assert_called_once_with(str(self.release))

    @patch("builtins.print")
    def test_version_changes_only_after_successful_publication(self, _output):
        version = self.root / "VERSION"
        version.write_bytes(b"2026.12.22.3\n")
        target = self.release / "BH3Daily-Setup-v2026.12.23.1.exe"
        with patch.multiple(one_click, ROOT=self.root, VERSION=version, RELEASE=self.release), \
                patch.object(one_click, "find_compiler", return_value="ISCC.exe"), \
                patch.object(one_click, "date", wraps=date) as clock, patch.object(subprocess, "run") as run:
            clock.today.return_value = self.today
            run.side_effect = [None, subprocess.CalledProcessError(1, "tests")]
            with self.assertRaises(subprocess.CalledProcessError):
                one_click.build()
            self.assertEqual(run.call_count, 2)
            run.side_effect = None
            with self.assertRaisesRegex(RuntimeError, "未生成安装包"):
                one_click.build()
            self.assertEqual(version.read_bytes(), b"2026.12.22.3\n")

            def publish(command, **kwargs):
                if "-ReleaseVersion" in command:
                    self.assertIn("2026.12.23.1", command)
                    target.write_bytes(b"test")

            run.side_effect = publish
            self.assertEqual(one_click.build(), target)
            self.assertEqual(version.read_bytes(), b"2026.12.23.1\n")
