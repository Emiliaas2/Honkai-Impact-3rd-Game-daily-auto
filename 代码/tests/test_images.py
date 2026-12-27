"""仅用标记图和临时文件核对 GDI+ 解码与实时预览。"""

from base64 import b64decode
from contextlib import redirect_stdout
import ctypes
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bh3.paths import DEFAULT_FRAMES
from bh3.storage.debug_trace import LIVE_EVENT_PREFIX, LiveTrace
from bh3.windows import win32
from bh3.windows.win32 import HEIGHT, WIDTH, Images, bitmap_pixels, preview_png


class ImageTests(unittest.TestCase):
    def test_rgb_direct_read_matches_rendered_pixels(self):
        path = next(DEFAULT_FRAMES.glob("05 *.png"))
        with Images(), patch.object(win32, "resized", wraps=win32.resized) as render:
            direct = Images.from_file(path, 5)
            render.assert_not_called()
            # 模拟非 RGB24 的源格式，强制使用原本的 GDI+ 绘制路径。
            with patch.object(win32, "image_format", return_value=0):
                self.assertEqual(Images.from_file(path, 5), direct)
            render.assert_called_once()

    def test_bottom_up_padded_bitmap_and_unlock(self):
        stride = WIDTH * 3
        rows = [bytes([y % 256]) * stride for y in range(HEIGHT)]
        data = ctypes.create_string_buffer(b"".join(row + b"xxxx" for row in reversed(rows)))

        def lock(_bitmap, _region, _mode, _format, buffer):
            info = ctypes.cast(buffer, ctypes.POINTER(win32.BitmapData)).contents
            info.stride = -(stride + 4)
            info.scan = ctypes.addressof(data) + (HEIGHT - 1) * (stride + 4)
            return 0

        with patch.object(win32, "lock", side_effect=lock), patch.object(win32, "unlock") as unlock:
            self.assertEqual(bitmap_pixels(None), b"".join(rows))
            unlock.assert_called_once()

    def test_live_preview_is_lossless_and_does_not_change_original(self):
        with Images(), TemporaryDirectory() as folder:
            original = Images.from_file(next(DEFAULT_FRAMES.glob("10 *.png")), 10)
            point = (34, 63)
            output = StringIO()
            with redirect_stdout(output):
                LiveTrace().record("预演", "任务", original, point)
            line = output.getvalue()
            self.assertTrue(line.startswith(LIVE_EVENT_PREFIX))
            entry = json.loads(line[len(LIVE_EVENT_PREFIX):])
            self.assertEqual(entry["点击坐标"], list(point))
            path = Path(folder) / "预演.png"
            path.write_bytes(b64decode(entry["截图数据"], validate=True))
            live = Images.from_file(path, None)
            path.write_bytes(preview_png(original, point))
            self.assertEqual(Images.from_file(path, None), live)
            offset = (point[1] * WIDTH + point[0]) * 3
            self.assertEqual(live[offset:offset + 3], b"\0\xff\0")
            self.assertNotEqual(live, original)
