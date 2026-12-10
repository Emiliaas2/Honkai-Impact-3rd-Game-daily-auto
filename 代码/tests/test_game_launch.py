import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from bh3.runtime import game_launch as launch


class LaunchTests(unittest.TestCase):
    path = Path("C:/Games/BH3.exe")

    @patch.object(launch, "open_game")
    @patch.object(launch, "running_games", return_value=[])
    def test_invalid_signature_blocks_saved_and_discovered_paths(self, games, open_game):
        found = SimpleNamespace(matches=[SimpleNamespace(path=self.path)], timed_out=False)
        for saved in (None, self.path):
            with self.subTest(saved=saved), patch.object(launch, "load_game_path", return_value=saved), \
                    patch.object(launch, "find_game", return_value=found), patch.object(Path, "is_dir", return_value=True), \
                    patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"")):
                with self.assertRaisesRegex(RuntimeError, "数字签名"):
                    launch.launch_or_attach(Path("settings.json"), Mock(), Mock())
                open_game.assert_not_called()

    def test_incomplete_search_is_not_unique(self):
        found = SimpleNamespace(matches=[SimpleNamespace(path=self.path)], timed_out=True)
        with patch.object(launch, "load_game_path", return_value=None), patch.object(launch, "find_game", return_value=found):
            with self.assertRaisesRegex(RuntimeError, "超时"):
                launch.choose_executable(Path("settings.json"), Mock(), Mock())

    def test_verification_fails_closed(self):
        with patch.object(Path, "is_dir", return_value=False), patch.object(subprocess, "run") as run:
            with self.assertRaises(RuntimeError):
                launch.verify_executable(self.path)
            run.assert_not_called()
        with patch.object(Path, "is_dir", return_value=True), patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, b"verified\r\n")
            launch.verify_executable(self.path)
            run.side_effect = subprocess.TimeoutExpired("powershell", 20)
            with self.assertRaises(RuntimeError):
                launch.verify_executable(self.path)
