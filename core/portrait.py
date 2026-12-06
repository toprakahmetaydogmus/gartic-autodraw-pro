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
_DITHER = (np.array([
    [0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5],
], dtype=np.float32) + 0.5) / 16


def _palette_blends():
    """Enumerate the colors a small pattern of real palette strokes can approximate."""
    first, second = np.triu_indices(len(PALETTE_NAMES), k=1)
    first = np.r_[np.arange(len(PALETTE_NAMES)), np.repeat(first, 3)]
    second = np.r_[np.arange(len(PALETTE_NAMES)), np.repeat(second, 3)]
    pair_count = (len(first) - len(PALETTE_NAMES)) // 3
    weight = np.r_[np.zeros(len(PALETTE_NAMES)), np.tile([0.25, 0.5, 0.75], pair_count)].astype(np.float32)
    rgb = PALETTE_RGB_ARRAY[first] * (1 - weight[:, None]) + PALETTE_RGB_ARRAY[second] * weight[:, None]
    lab = cv2.cvtColor(rgb[None] / 255, cv2.COLOR_RGB2LAB)[0]
    spread = np.sum((_PALETTE_LAB[first] - _PALETTE_LAB[second]) ** 2, axis=1)
    penalty = 0.09 * weight * (1 - weight) * spread
    return first, second, weight, lab, penalty


_FIRST, _SECOND, _WEIGHT, _BLEND_LAB, _PENALTY = _palette_blends()
_HAS_BLACK = (_FIRST == _BLACK) | (_SECOND == _BLACK)
_HAS_WHITE = (_FIRST == _WHITE) | (_SECOND == _WHITE)
_WARM_OPTIONS = np.isin(_FIRST, [*_WARM_SHADES, _BLACK, _GRAY, _LIGHT_GRAY, _WHITE])
_WARM_OPTIONS &= np.isin(_SECOND, [*_WARM_SHADES, _BLACK, _GRAY, _LIGHT_GRAY, _WHITE])
_HAS_WARM = np.isin(_FIRST, _WARM_SHADES) | np.isin(_SECOND, _WARM_SHADES)


def quantize_portrait(rgb: np.ndarray, black_mode: str, preserve_details: bool) -> np.ndarray:
    """Match the perceived blend, preserving warm skin and desaturated shadows."""
    sigma = 13 if preserve_details else 26
    filtered = cv2.bilateralFilter(rgb, 5, sigma, 2.2)
    lab = cv2.cvtColor(filtered.astype(np.float32) / 255, cv2.COLOR_RGB2LAB)
    chroma = cv2.GaussianBlur(lab[..., 1:], (0, 0), 2.0)
    redness, yellowness = chroma.transpose(2, 0, 1)
    warm = (redness > 2) & (yellowness > 1) & (yellowness < redness * 2 + 10)
    # Slightly prioritize tonal detail while avoiding neon colors in skin and hair.
    lab[..., 1:] = 0.65 * lab[..., 1:] + 0.35 * chroma
    black_threshold = {"Yumuşak": 24, "Doğal": 35}.get(black_mode, -1)

    height, width = lab.shape[:2]
    result = np.empty((height, width), dtype=np.uint8)
    x_coords = np.arange(width) // 2
    for top in range(0, height, 8):
        bottom = min(top + 8, height)
        target = lab[top:bottom]
        lightness = target[..., 0, None]
        error = 1.35 * (lightness - _BLEND_LAB[:, 0]) ** 2
        error += (target[..., 1, None] - _BLEND_LAB[:, 1]) ** 2
        error += (target[..., 2, None] - _BLEND_LAB[:, 2]) ** 2
        error += _PENALTY
        warm_pixels = warm[top:bottom, :, None]
        error += 150 * (warm_pixels & ~_HAS_WARM)
        error = np.where(warm_pixels & ~_WARM_OPTIONS, np.inf, error)
        neutral = (np.sum(chroma[top:bottom] ** 2, axis=-1) < 16)[..., None]
        error += 130 * (neutral & ~_WARM_OPTIONS)
        error = np.where((lightness > black_threshold) & _HAS_BLACK, np.inf, error)
        error = np.where((lightness < 60) & _HAS_WHITE, np.inf, error)
        blend = np.argmin(error, axis=-1)
        rows = np.arange(top, bottom)
        y_phase = rows % 4
        x_phase = (x_coords + (rows[:, None] // 4) * 3) % 4
        pattern = _DITHER[y_phase[:, None], x_phase]
        result[top:bottom] = np.where(_WEIGHT[blend] > pattern, _SECOND[blend], _FIRST[blend])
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
    palette_delay = 0.16 if point_delay >= 0.0035 else 0.09
    expected = len(strokes) * (0.016 + stroke_delay) + moves * point_delay + changes * palette_delay
    return 0.4 + 1.10 * expected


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
