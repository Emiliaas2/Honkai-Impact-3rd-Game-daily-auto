"""从小块 BGR 画面提取字形，用整行像素差识别数字。"""

from functools import lru_cache

from bh3.windows.win32 import WIDTH


def columns(frame, x, y, width, height, italic=False, *, threshold=165, red=False):
    columns = [0] * width
    for row in range(height):
        # 反向校正斜体，避免相邻数字在水平方向上重叠。
        shift = round((height // 2 - row) / 4) if italic else 0
        start = ((y + row) * WIDTH + x + shift) * 3
        for col in range(width):
            index = start + 3 * col
            b, g, r = frame[index:index + 3]
            ink = r > 175 and g < 145 and b < 145 if red else min(b, g, r) >= threshold
            if ink:
                columns[col] |= 1 << row
    return tuple(columns)


def recognize(columns, font):
    # 邻近数字可能连在一起。尝试不同字宽，按整行像素差挑选切分方式。
    @lru_cache(None)
    def candidates(x):
        while x < len(columns) and not columns[x]:
            x += 1
        if x == len(columns):
            return [(0, "")]
        scores = {}
        for char, variants in font.items():
            for glyph in variants:
                end = x + len(glyph)
                if end > len(columns):
                    continue
                error = sum((a ^ b).bit_count() for a, b in zip(columns[x:end], glyph))
                if error > (7 if char == "/" else 12):
                    continue
                for rest, suffix in candidates(end):
                    text = char + suffix
                    scores[text] = min(scores.get(text, 1000), error + rest)
        return sorted((score, text) for text, score in scores.items())[:2]

    matches = candidates(0)
    if not matches:
        return None
    score, text = matches[0]
    # 平均每字最多 6 个像素差，最佳和次佳读数过于接近时放弃。
    if score > 6 * len(text) or (len(matches) > 1 and matches[1][0] - score < 3):
        return None
    return text
