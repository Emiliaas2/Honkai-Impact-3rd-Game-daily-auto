"""只从固定 GitHub 仓库发现正式版并下载，发布者签名由独立更新器核验。"""

from collections.abc import Callable
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import date
import hashlib
from http.client import HTTPException
import json
from pathlib import Path
import re
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


REPOSITORY = "Emiliaas2/Honkai-Impact-3rd-Game-daily-auto"
LATEST = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
ASSET_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com",
               "github-releases.githubusercontent.com"}
MAX_METADATA = 1024 * 1024
MAX_INSTALLER = 256 * 1024 * 1024
SIGNATURE_SIZE = 384
VERSION_PATTERN = re.compile(r"[1-9][0-9]{3}\.[1-9][0-9]?\.[1-9][0-9]?\.[1-9][0-9]{0,4}")


class UpdateError(RuntimeError):
    """可以直接显示给用户的更新错误。"""


class UpdateCancelled(UpdateError):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    size: int
    url: str
    digest: str | None = None
    signature_digest: str | None = None

    @property
    def filename(self):
        return f"BH3Daily-Setup-v{self.version}.exe"


def parse_version(version: str) -> tuple[int, int, int, int]:
    if not isinstance(version, str) or not VERSION_PATTERN.fullmatch(version):
        raise UpdateError("版本号无效，应为「年.月.日.序号」。")
    year, month, day, revision = map(int, version.split("."))
    try:
        date(year, month, day)
    except ValueError as error:
        raise UpdateError("版本号中的日期无效。") from error
    if revision > 65535:
        raise UpdateError("版本序号超过 65535。")
    return year, month, day, revision


class _GitHubRedirect(HTTPRedirectHandler):
    # 拒绝 API 转址。Release 附件只允许转至 GitHub 专用的 HTTPS 文件域名。
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if req.full_url == LATEST or target.scheme != "https" or target.netloc not in ASSET_HOSTS:
            raise UpdateError("GitHub 返回了非预期的跳转地址，已中止更新。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@contextmanager
def _response(url):
    accept = "application/vnd.github+json" if url == LATEST else "application/octet-stream"
    req = Request(url, headers={"User-Agent": "BH3Daily-Updater", "Accept": accept})
    try:
        with build_opener(_GitHubRedirect()).open(req, timeout=12) as response:
            if response.status != 200:
                raise UpdateError(f"GitHub 响应异常（HTTP {response.status}）。")
            yield response
    except HTTPError as error:
        error.close()
        if error.code == 404:
            raise UpdateError("GitHub 上没有可用的正式版或对应更新附件。") from error
        if error.code in (403, 429):
            raise UpdateError("GitHub 限制了当前请求，请稍后再试。") from error
        raise UpdateError(f"访问 GitHub 失败（HTTP {error.code}）。") from error
    except (OSError, HTTPException, ValueError) as error:
        raise UpdateError("无法完成 GitHub 请求，请检查网络后重试。") from error


def _chunks(response, limit, seconds):
    # read1 从底层至多读取一次，慢速下载时也能及时检查取消信号和总时限。
    deadline = monotonic() + seconds
    while True:
        chunk = response.read1(min(65536, limit + 1))
        if monotonic() > deadline:
            raise UpdateError("GitHub 响应超时，请稍后重试。")
        if not chunk:
            return
        limit -= len(chunk)
        if limit < 0:
            raise UpdateError("GitHub 响应超过预期大小。")
        yield chunk


def _asset(assets, version, filename):
    matches = [a for a in assets if isinstance(a, dict) and a.get("name") == filename]
    if len(matches) != 1 or matches[0].get("state") != "uploaded":
        raise UpdateError(f"GitHub 正式版缺少唯一可用的更新附件 {filename}。")
    asset = matches[0]
    if asset.get("browser_download_url") != f"{RELEASES}/download/v{version}/{filename}":
        raise UpdateError("更新附件地址与当前仓库及版本不符。")
    size = asset.get("size")
    if type(size) is not int or not 0 < size <= MAX_INSTALLER:
        raise UpdateError(f"更新附件大小无效：{filename}")
    digest = asset.get("digest")
    if digest is not None:
        if not isinstance(digest, str) or not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", digest):
            raise UpdateError("GitHub 提供的附件摘要格式无效。")
        digest = digest[7:].lower()
    return size, digest


def check_latest(current: str) -> Release | None:
    installed = parse_version(current)
    with _response(LATEST) as response:
        raw = b"".join(_chunks(response, MAX_METADATA, 30))
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise UpdateError("无法解析 GitHub 版本信息。") from error
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise UpdateError("GitHub 返回的版本不是已发布的正式版。")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise UpdateError("GitHub 正式版标签应以 v 开头。")
    version = tag[1:]
    if parse_version(version) <= installed:
        return None
    assets = data.get("assets")
    if not isinstance(assets, list):
        raise UpdateError("GitHub 正式版未提供附件列表。")
    name = f"BH3Daily-Setup-v{version}.exe"
    size, digest = _asset(assets, version, name)
    sig_size, sig_digest = _asset(assets, version, name + ".sig")
    if sig_size != SIGNATURE_SIZE:
        raise UpdateError("更新签名文件长度不正确。")
    body = data.get("body")
    return Release(version, body.strip()[:12000] if isinstance(body, str) else "",
                   size, f"{RELEASES}/tag/{tag}", digest, sig_digest)


def download(release: Release, directory: Path, progress: Callable[[int, int], None],
             cancelled: Callable[[], bool]) -> Path:
    """下载到本轮专用目录。即使出错，也只移除本次独占创建的文件。"""
    parse_version(release.version)
    if type(release.size) is not int or not 0 < release.size <= MAX_INSTALLER:
        raise UpdateError("安装包大小无效。")
    installer = directory / release.filename
    signature = directory / (release.filename + ".sig")
    created = []

    def check_cancel():
        if cancelled():
            raise UpdateCancelled("已取消下载。")

    try:
        for path, size, digest in ((signature, SIGNATURE_SIZE, release.signature_digest),
                                   (installer, release.size, release.digest)):
            check_cancel()
            url = f"{RELEASES}/download/v{release.version}/{path.name}"
            received = 0
            sha = hashlib.sha256()
            with path.open("xb") as output:
                created.append(path)
                with _response(url) as response:
                    for chunk in _chunks(response, size, 900):
                        check_cancel()
                        received += len(chunk)
                        sha.update(chunk)
                        try:
                            output.write(chunk)
                        except OSError as error:
                            raise UpdateError("无法写入更新文件，请检查磁盘空间。") from error
                        if path == installer:
                            progress(received, size)
                            check_cancel()
            if received != size:
                raise UpdateError("更新文件下载不完整，请重新下载。")
            if digest is not None and sha.hexdigest() != digest:
                raise UpdateError("更新文件与 GitHub 提供的 SHA-256 摘要不符。")
        check_cancel()
        return installer
    except Exception as error:
        for path in reversed(created):
            with suppress(OSError):
                path.unlink()
        if isinstance(error, OSError):
            raise UpdateError("无法保存更新文件，请检查目录权限和磁盘空间。") from error
        raise
