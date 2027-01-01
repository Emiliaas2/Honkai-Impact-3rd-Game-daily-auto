"""GitHub 正式版发现和附件下载。测试完全离线，验签由独立更新器负责。"""

from dataclasses import replace
import hashlib
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request

from bh3.updates import github


VERSION = "2027.1.2.10"
FILENAME = f"BH3Daily-Setup-v{VERSION}.exe"
BASE = f"{github.RELEASES}/download/v{VERSION}/"
SIGNATURE = b"S" * 384
INSTALLER = b"X" * 70000


def response(data):
    stream = BytesIO(data if isinstance(data, bytes) else json.dumps(data).encode())
    stream.status = 200
    return stream


def asset(name, data):
    return dict(name=name, state="uploaded", size=len(data), browser_download_url=BASE + name,
                digest="sha256:" + hashlib.sha256(data).hexdigest())


class GitHubTests(unittest.TestCase):
    def setUp(self):
        opener = patch.object(github, "build_opener")
        self.open = opener.start().return_value.open
        self.addCleanup(opener.stop)
        self.exe = asset(FILENAME, INSTALLER)
        self.sig = asset(FILENAME + ".sig", SIGNATURE)
        self.info = dict(draft=False, prerelease=False, tag_name="v" + VERSION,
                         body="  更新日志  ", assets=[self.exe, self.sig])
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def latest(self, current="2027.1.2.9", **changes):
        self.open.return_value = response(self.info | changes)
        return github.check_latest(current)

    def test_stable_release_uses_numeric_version_and_fixed_repository(self):
        release = self.latest(html_url="https://example.org/")
        self.assertEqual(release.version, VERSION)
        self.assertEqual(release.notes, "更新日志")
        self.assertEqual(release.url, f"{github.RELEASES}/tag/v{VERSION}")
        self.assertEqual(release.size, len(INSTALLER))
        self.assertEqual(self.open.call_args.args[0].full_url, github.LATEST)
        self.assertGreater(self.open.call_args.kwargs["timeout"], 0)
        self.assertIsNone(self.latest(VERSION, assets=[]))
        self.assertIsNone(self.latest("2027.1.2.11", assets=[]))
        self.assertIsNone(self.latest("2028.1.1.1", assets=[]))
        self.assertEqual(self.latest("2026.12.31.20", body=None).notes, "")

    def test_invalid_or_nonstable_version(self):
        for data in (dict(draft=True), dict(prerelease=True), dict(draft=None), dict(tag_name=VERSION),
                     dict(tag_name="v2027.2.29.1"), dict(tag_name="v2027.1.1.01"),
                     dict(tag_name="v2027.1.1.0"), dict(tag_name="v2027.1.1.65536"),
                     dict(tag_name="v2027.1.1.1-beta"), dict(tag_name="v2027.1.1.1/../x")):
            with self.subTest(data=data), self.assertRaises(github.UpdateError):
                self.latest(**data)

    def test_ambiguous_missing_or_malformed_assets(self):
        for assets in ([], [self.exe], [self.sig], [self.exe, self.exe, self.sig],
                       [self.exe, self.sig | dict(size=383)], [self.exe | dict(state="new"), self.sig],
                       [self.exe | dict(size=github.MAX_INSTALLER + 1), self.sig],
                       [self.exe | dict(size=True), self.sig], [self.exe | dict(digest="md5:abc"), self.sig],
                       [self.exe | dict(browser_download_url="https://example.org/" + FILENAME), self.sig]):
            with self.subTest(assets=assets), self.assertRaises(github.UpdateError):
                self.latest(assets=assets)

    def test_redirect_only_to_github_asset_hosts(self):
        req = Request(BASE + FILENAME)
        handler = github._GitHubRedirect()
        valid = "https://release-assets.githubusercontent.com/repo/file"
        self.assertEqual(handler.redirect_request(req, None, 302, "", {}, valid).full_url, valid)
        for bad in ("http://release-assets.githubusercontent.com/file",
                    "https://objects.githubusercontent.com.invalid/file",
                    "https://github.com@example.org/file", "file:///x"):
            with self.subTest(url=bad), self.assertRaises(github.UpdateError):
                handler.redirect_request(req, None, 302, "", {}, bad)
        with self.assertRaises(github.UpdateError):
            handler.redirect_request(Request(github.LATEST), None, 302, "", {}, valid)

    def test_bad_responses_raise_user_errors(self):
        for raw in (b"not-json", b" " * (github.MAX_METADATA + 1), b"[]"):
            self.open.return_value = response(raw)
            with self.assertRaises(github.UpdateError):
                github.check_latest("2027.1.2.9")
        for status in (403, 404, 429, 500):
            self.open.side_effect = HTTPError(github.LATEST, status, "", {}, None)
            with self.assertRaises(github.UpdateError):
                self.latest()

    def test_download_and_progress_without_github_digest(self):
        release = self.latest(assets=[self.exe | dict(digest=None), self.sig])
        self.open.side_effect = [response(SIGNATURE), response(INSTALLER)]
        progress = Mock()
        result = github.download(release, self.directory, progress, lambda: False)
        self.assertEqual(result, self.directory / FILENAME)
        self.assertEqual(result.read_bytes(), INSTALLER)
        self.assertEqual((self.directory / (FILENAME + ".sig")).read_bytes(), SIGNATURE)
        self.assertEqual([call.args[0].full_url for call in self.open.call_args_list],
                         [github.LATEST, BASE + FILENAME + ".sig", BASE + FILENAME])
        progress.assert_called_with(len(INSTALLER), len(INSTALLER))

    def test_rejected_downloads_leave_no_partial_files(self):
        release = self.latest()
        for replies in ([TimeoutError()], [response(SIGNATURE), TimeoutError()],
                        [response(SIGNATURE[:-1])], [response(b"!" * len(SIGNATURE))],
                        [response(SIGNATURE), response(INSTALLER + b"x")],
                        [response(SIGNATURE), response(INSTALLER[:-1])],
                        [response(SIGNATURE), response(b"!" * len(INSTALLER))]):
            self.open.side_effect = replies
            with self.assertRaises(github.UpdateError):
                github.download(release, self.directory, Mock(), lambda: False)
            self.assertEqual(list(self.directory.iterdir()), [])
        with self.assertRaises(github.UpdateError):
            github.download(replace(release, version="../x"), self.directory, Mock(), lambda: False)

    def test_cancel_and_existing_file_preserved(self):
        release = self.latest()
        self.open.side_effect = [response(SIGNATURE), response(INSTALLER)]
        progress = Mock()
        with self.assertRaises(github.UpdateCancelled):
            github.download(release, self.directory, progress, lambda: progress.called)
        self.assertEqual(list(self.directory.iterdir()), [])
        existing = self.directory / FILENAME
        existing.write_bytes(b"previous")
        self.open.side_effect = [response(SIGNATURE), response(INSTALLER)]
        with self.assertRaises(github.UpdateError):
            github.download(release, self.directory, Mock(), lambda: False)
        self.assertEqual(list(self.directory.iterdir()), [existing])
        self.assertEqual(existing.read_bytes(), b"previous")
