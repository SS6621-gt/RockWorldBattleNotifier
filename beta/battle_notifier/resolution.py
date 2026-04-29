from __future__ import annotations

from .models import RelativeRegion, Region


BASE_WIDTH = 1600
BASE_HEIGHT = 900
EXPECTED_RATIO = BASE_WIDTH / BASE_HEIGHT


def to_relative_point(point: tuple[int, int]) -> tuple[float, float]:
    return point[0] / BASE_WIDTH, point[1] / BASE_HEIGHT


def scale_relative_point(point: tuple[float, float], width: int, height: int) -> tuple[int, int]:
    return int(round(point[0] * width)), int(round(point[1] * height))


def scale_relative_region(region: RelativeRegion, width: int, height: int) -> Region:
    x = int(round(region.x * width))
    y = int(round(region.y * height))
    w = int(round(region.width * width))
    h = int(round(region.height * height))

    x = max(0, min(x, width - 1))
    y = max(0, min(y, height - 1))
    w = max(1, min(w, width - x))
    h = max(1, min(h, height - y))
    return Region(x=x, y=y, width=w, height=h)


def is_supported_16_9(width: int, height: int, tolerance: float = 0.03) -> bool:
    if width <= 0 or height <= 0:
        return False
    ratio = width / height
    return abs(ratio - EXPECTED_RATIO) <= tolerance
