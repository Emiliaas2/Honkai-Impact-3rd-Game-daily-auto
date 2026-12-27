"""按远征列表的按钮状态判断是否可派遣及派遣结果。"""

from .targets import EXPEDITION_OFFSETS


def expedition_buttons(vision, image, state):
    """列表下半部有渐暗效果，第三、四行使用第三行实机模板。"""
    return sum(
        vision.has(image, state, dy=offset) if row < 2 else
        vision.has(image, state + "_dim", dy=offset - EXPEDITION_OFFSETS[2])
        for row, offset in enumerate(EXPEDITION_OFFSETS)
    )
