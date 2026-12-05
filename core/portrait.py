"""Natural palette matching and scanline planning for the portrait mode."""

import math
import cv2
import numpy as np

from core.gartic_palette import PALETTE_NAMES, PALETTE_RGB_ARRAY


PORTRAIT_BLACK_MODES = ("Yumuşak", "Kapalı", "Doğal")

_PALETTE_LAB = cv2.cvtColor(PALETTE_RGB_ARRAY[None] / 255, cv2.COLOR_RGB2LAB)[0]
_BLACK = PALETTE_NAMES.index("black")
_WHITE = PALETTE_NAMES.index("white")
_WARM_SHADES = [PALETTE_NAMES.index(name) for name in ("brown", "terracotta", "skin_peach")]
_GRAY = PALETTE_NAMES.index("gray")
_LIGHT_GRAY = PALETTE_NAMES.index("light_gray")
_COLOR_ORDER = np.argsort(-_PALETTE_LAB[:, 0])
# Use small ordered clusters so the shading forms short strokes instead of isolated dots.
_DITHER = (np.array([
    [0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5],
], dtype=np.float32) + 0.5) / 16


def quantize_portrait(rgb: np.ndarray, black_mode: str, preserve_details: bool) -> np.ndarray:
    """Match colors in Lab and blend nearby shades without introducing black contours."""
    sigma = 13 if preserve_details else 26
    filtered = cv2.bilateralFilter(rgb, 5, sigma, 2.2)
    lab = cv2.cvtColor(filtered.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    lightness, redness, yellowness = lab.transpose(2, 0, 1)
    warm = (
        (redness > 4) & (redness < 35) & (yellowness > 5)
        & (yellowness < 42) & (yellowness < redness * 1.65 + 11)
    )
    black_threshold = {"Yumuşak": 14, "Doğal": 25}.get(black_mode, -1)
    neutral = redness ** 2 + yellowness ** 2 < 85
    allowed = np.ones((*lab.shape[:2], len(PALETTE_NAMES)), dtype=bool)
    allowed[warm | neutral] = False
    allowed[..., _WARM_SHADES] = (~neutral)[..., None]
    allowed[..., _GRAY] |= neutral | (warm & (lightness < 46))
    allowed[..., _LIGHT_GRAY] |= neutral
    allowed[..., _WHITE] |= neutral | (warm & (lightness > 76))
    allowed[..., _BLACK] = lightness <= black_threshold

    # Work in row blocks to keep peak memory small when the detail slider is at maximum.
    height, width = lab.shape[:2]
    result = np.empty((height, width), dtype=np.uint8)
    x_phase = (np.arange(width) // 3) % 4
    for top in range(0, height, 32):
        bottom = min(top + 32, height)
        target = lab[top:bottom]
        permitted = allowed[top:bottom]
        distance = np.sum((_PALETTE_LAB - target[..., None, :]) ** 2, axis=-1)
        first = np.argmin(np.where(permitted, distance, np.inf), axis=-1)
        base = _PALETTE_LAB[first]
        axes = _PALETTE_LAB - base[..., None, :]
        squared_lengths = np.sum(axes ** 2, axis=-1)
        residual = (target - base)[..., None, :]
        projection = np.sum(residual * axes, axis=-1)
        mix = np.clip(projection / np.maximum(squared_lengths, 1), 0, 0.5)
        # Penalize widely separated colors so subtle shading doesn't turn into speckles.
        blend_error = (mix ** 2 + 0.38 * mix) * squared_lengths - 2 * mix * projection
        second = np.argmin(np.where(permitted, blend_error, np.inf), axis=-1)
        weight = np.take_along_axis(mix, second[..., None], axis=-1)[..., 0]
        gain = np.take_along_axis(blend_error, second[..., None], axis=-1)[..., 0]
        y_phase = (np.arange(top, bottom) // 2) % 4
        pattern = _DITHER[y_phase[:, None], x_phase]
        result[top:bottom] = np.where((gain < -26) & (weight > pattern), second, first)
    return result


def trace_color_runs(indices: np.ndarray):
    """Join adjacent runs of the same color without dragging through other regions."""
    strokes = []
    colors = []
    previous_row = {}
    band = -1
    paths_by_color = [[] for _ in PALETTE_NAMES]

    def append_band():
        for color in _COLOR_ORDER:
            paths = paths_by_color[color]
            strokes.extend(paths)
            colors.extend([PALETTE_NAMES[color]] * len(paths))
            paths.clear()

    for y, row in enumerate(indices):
        row_band = 3 * y // len(indices)
        if row_band != band:
            append_band()
            previous_row.clear()
            band = row_band
        breaks = np.flatnonzero(np.r_[True, row[1:] != row[:-1], True])
        next_row = {}
        for start, stop in zip(breaks[:-1], breaks[1:]):
            color = int(row[start])
            if color == _WHITE:
                continue
            left, right = int(start), int(stop - 1)
            if y % 2:
                start_x, end_x = right, left
            else:
                start_x, end_x = left, right

            # With alternating scan direction, neighboring runs often share an endpoint.
            # Keep a path short enough for responsive pause, stop and browser input handling.
            join_x = start_x
            path = None
            step = -1 if y % 2 else 1
            for near_x in range(start_x, start_x + step * min(4, stop - start), step):
                path = previous_row.pop((color, near_x), None)
                if path is not None:
                    join_x = near_x
                    break
            if path is None or len(path) >= 48:
                path = []
                paths_by_color[color].append(path)
            elif join_x != start_x:
                # The endpoint is inside both runs. Step vertically, then cover the new run.
                path.append((join_x, y))
            path.append((start_x, y))
            if start_x != end_x:
                path.append((end_x, y))
            next_row[(color, end_x)] = path
        previous_row = next_row
    append_band()
    return strokes, colors


def portrait_interpolation_step(point_delay: float) -> int:
    return 6 if point_delay >= 0.0035 else 9


def estimate_portrait_seconds(strokes, colors, image_size, canvas_size, point_delay, stroke_delay):
    """Account for brush clicks, scanline travel and palette changes."""
    scale = min(max(20, canvas - 20) / source for canvas, source in zip(canvas_size, image_size))
    travel = scale / portrait_interpolation_step(point_delay)
    moves = 0
    for path in strokes:
        moves += max(1, sum(
            max(1, int(math.hypot(x1 - x0, y1 - y0) * travel))
            for (x0, y0), (x1, y1) in zip(path, path[1:])
        ))
    changes = sum(color != previous for color, previous in zip(colors, [None, *colors]))
    return len(strokes) * (0.016 + stroke_delay) + moves * point_delay + changes * 0.09


def render_portrait(size, strokes, colors):
    """Preview the actual planned paths, including any resolution reduction."""
    width, height = size
    canvas = np.full((height, width, 3), 255, dtype=np.uint8)
    color_by_name = {
        name: tuple(int(channel) for channel in rgb)
        for name, rgb in zip(PALETTE_NAMES, PALETTE_RGB_ARRAY)
    }
    for path, name in zip(strokes, colors):
        color = color_by_name[name]
        if len(path) == 1:
            x, y = path[0]
            canvas[y, x] = color
        else:
            cv2.polylines(canvas, [np.asarray(path, dtype=np.int32)], False, color)
    return canvas
