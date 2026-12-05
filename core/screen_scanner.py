"""
Gartic AutoDraw Pro - Computer Vision Screen Scanner & Multi-Resolution Engine
Automatically detects Gartic Phone canvas, 18-color palette, and brush tools
across any screen resolution (1080p, 2K, 4K, laptop screens, or custom zooms)
using OpenCV color cluster centroid geometry.
Author: Toprak Ahmet Aydoğmuş
"""

import ctypes
from typing import Dict, Tuple, Optional, List
import numpy as np
import cv2
from PIL import ImageGrab
import win32api
import win32con

from core.gartic_palette import GARTIC_PALETTE_GRID, GARTIC_PALETTE_RGB

_BRIGHT_SWATCH_ROWS = (
    ((0, 0, 0), (169, 169, 169), (0, 135, 255)),
    ((255, 255, 255), (255, 255, 255), (68, 255, 255)),
    ((3, 191, 59), (250, 0, 0), (245, 111, 37)),
    ((35, 255, 103), (255, 0, 38), (255, 198, 73)),
    ((255, 185, 52), (250, 0, 131), (255, 150, 146)),
    ((255, 255, 68), (255, 0, 234), (255, 255, 255)),
)
_BRIGHT_SWATCH_RGB = {
    name: rgb
    for palette_row, bright_row in zip(GARTIC_PALETTE_GRID, _BRIGHT_SWATCH_ROWS)
    for (name, _), rgb in zip(palette_row, bright_row)
}


class ScreenResolutionPresets:
    """
    Standard calibrated presets for all major display resolutions and scaling modes.
    Ensures pixel-perfect drawing even before running auto-detection.
    """
    PRESETS = {
        "2K (2560x1440 - Önerilen)": {
            "canvas": (490, 220, 1560, 1050),
            "palette_black": (155, 598),
            "palette_peach": (335, 1115),
            "pen_thin": (2142, 605),
            "pen_medium": (660, 1348),
        },
        "1080p Full HD (1920x1080)": {
            "canvas": (368, 165, 1170, 788),
            "palette_black": (116, 449),
            "palette_peach": (251, 836),
            "pen_thin": (1606, 454),
            "pen_medium": (495, 1011),
        },
        "4K Ultra HD (3840x2160)": {
            "canvas": (735, 330, 2340, 1575),
            "palette_black": (233, 897),
            "palette_peach": (503, 1673),
            "pen_thin": (3213, 908),
            "pen_medium": (990, 2022),
        },
        "Laptop HD (1366x768)": {
            "canvas": (261, 117, 832, 560),
            "palette_black": (83, 319),
            "palette_peach": (179, 595),
            "pen_thin": (1143, 323),
            "pen_medium": (352, 719),
        },
        "Laptop FHD (1536x864 / %125 DPI)": {
            "canvas": (294, 132, 936, 630),
            "palette_black": (93, 359),
            "palette_peach": (201, 669),
            "pen_thin": (1285, 363),
            "pen_medium": (396, 809),
        },
    }

    @classmethod
    def get_auto_preset_for_screen(cls) -> Tuple[str, dict]:
        """Detects current screen resolution and picks the best matching preset."""
        w = win32api.GetSystemMetrics(win32con.SM_CXSCREEN)
        h = win32api.GetSystemMetrics(win32con.SM_CYSCREEN)

        if w >= 3400:
            name = "4K Ultra HD (3840x2160)"
        elif w >= 2400:
            name = "2K (2560x1440 - Önerilen)"
        elif w >= 1800:
            name = "1080p Full HD (1920x1080)"
        elif w >= 1500:
            name = "Laptop FHD (1536x864 / %125 DPI)"
        else:
            name = "Laptop HD (1366x768)"

        return name, cls.PRESETS[name]


class ScreenScannerCV:
    """
    Real-time Computer Vision Screen Scanner.
    Captures live desktop and locates Gartic Phone canvas and 18-color palette buttons.
    """

    @staticmethod
    def capture_screen() -> Optional[np.ndarray]:
        """
        Safely captures the active Windows desktop image using Win32 OpenInputDesktop
        to bypass permission issues, returning an RGB numpy array.
        """
        user32 = ctypes.windll.user32
        hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
        img = None
        if hdesk:
            user32.SetThreadDesktop(hdesk)
            try:
                img = ImageGrab.grab()
            except Exception:
                pass
            user32.CloseDesktop(hdesk)

        if img is None:
            try:
                img = ImageGrab.grab()
            except Exception:
                return None

        return np.array(img)

    @classmethod
    def scan_and_calibrate(cls) -> Tuple[bool, str, dict]:
        """
        Scans screen for Gartic Phone and returns detected coordinates:
        Returns:
            (success: bool, status_message: str, data: dict)
            data contains:
                'canvas': (cx, cy, cw, ch)
                'palette_black': (x, y)
                'palette_peach': (x, y)
                'palette_coords': dict of 18 color coords
                'pen_thin': (x, y)
                'pen_medium': (x, y)
        """
        screen_rgb = cls.capture_screen()
        if screen_rgb is None:
            preset_name, preset = ScreenResolutionPresets.get_auto_preset_for_screen()
            coords = cls.generate_all_palette_coords(preset["palette_black"], preset["palette_peach"])
            preset["palette_coords"] = coords
            return False, f"Ekran görüntüsü alınamadı, '{preset_name}' ayarı uygulandı.", preset

        return cls.detect_from_image_array(screen_rgb)

    @classmethod
    def detect_palette(cls, screen_rgb: np.ndarray) -> Dict[str, Tuple[int, int]]:
        """Locate and verify the Gartic Phone swatch grid in a single window image."""
        standard = cls._detect_palette_colors(screen_rgb, GARTIC_PALETTE_RGB)
        if len(standard) == len(GARTIC_PALETTE_RGB):
            return standard
        bright = cls._detect_palette_colors(screen_rgb, _BRIGHT_SWATCH_RGB)
        return max((standard, bright), key=len)

    @classmethod
    def _detect_palette_colors(cls, screen_rgb, swatch_rgb):
        height, width = screen_rgb.shape[:2]

        def centers(name):
            rgb = np.array(swatch_rgb[name], dtype=np.int16)
            mask = cv2.inRange(screen_rgb, np.maximum(rgb - 8, 0).astype(np.uint8),
                               np.minimum(rgb + 8, 255).astype(np.uint8))
            _, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
            return [
                (float(x), float(y))
                for (x, y), (_, _, w, h, area) in zip(centroids[1:], stats[1:])
                if 6 <= w <= 160 and 6 <= h <= 160
                and 0.5 <= w / h <= 2 and area >= w * h * 0.35
            ]

        def verified(grid, pitch):
            result = {}
            radius = max(3, round(pitch * 0.28))
            for name, (x, y) in grid.items():
                if radius <= x < width - radius and radius <= y < height - radius:
                    rgb = np.array(swatch_rgb[name], dtype=np.int16)
                    patch = screen_rgb[y - radius:y + radius + 1, x - radius:x + radius + 1]
                    if np.mean(np.all(np.abs(patch - rgb) <= 12, axis=2)) >= 0.5:
                        result[name] = (x, y)
            return result

        yellow, pink, peach = (centers(name) for name in ("yellow", "hot_pink", "skin_peach"))
        anchors = [(centers("dark_blue"), 2, 5), (centers("red"), 1, 2),
                   (centers("dark_green"), 0, 3)]
        best = {}
        for x, bottom_y in yellow:
            for pink_x, pink_y in pink:
                pitch = pink_x - x
                if not 8 <= pitch <= 180 or abs(bottom_y - pink_y) > pitch * 0.18:
                    continue
                if not any(abs(px - x - 2 * pitch) <= pitch * 0.18
                           and abs(py - bottom_y) <= pitch * 0.18 for px, py in peach):
                    continue
                for positions, column, rows in anchors:
                    for ax, ay in positions:
                        row_pitch = (bottom_y - ay) / rows
                        if not 0.65 * pitch <= row_pitch <= 1.55 * pitch:
                            continue
                        if abs(ax - x - column * pitch) > pitch * 0.18:
                            continue
                        grid = cls.generate_all_palette_coords(
                            (round(x), round(bottom_y - 5 * row_pitch)),
                            (round(x + 2 * pitch), round(bottom_y)),
                        )
                        found = verified(grid, pitch)
                        if len(found) > len(best):
                            best = found
                        if len(best) == len(GARTIC_PALETTE_RGB):
                            return best
        return best if len(best) >= 12 else {}

    @classmethod
    def detect_from_image_array(cls, screen_rgb: np.ndarray) -> Tuple[bool, str, dict]:
        """Runs computer vision detection on any given RGB numpy image."""
        palette_coords = cls.detect_palette(screen_rgb)
        pt_black = palette_coords.get("black")
        pt_peach = palette_coords.get("skin_peach")
        best_canvas = cls.find_drawing_canvas(screen_rgb, palette_coords)
        if best_canvas and pt_black and pt_peach:
            cx, cy, cw, ch = best_canvas
            col_step = (pt_peach[0] - pt_black[0]) / 2
            row_step = (pt_peach[1] - pt_black[1]) / 5
            pen_tool, brush_buttons = cls.detect_brush_controls(screen_rgb, best_canvas, palette_coords)
            eraser_tool = (int(cx + cw + col_step * 2.12), int(pt_black[1] + 7))
            bucket_tool = (int(cx + cw + col_step * 2.12), int(pt_black[1] + row_step * 3.1))
            result = {
                "canvas": best_canvas,
                "palette_black": pt_black,
                "palette_peach": pt_peach,
                "palette_coords": palette_coords,
                "pen_tool": pen_tool,
                "eraser_tool": eraser_tool,
                "bucket_tool": bucket_tool,
                "pen_thin": pen_tool,
                "pen_medium": brush_buttons[0] if brush_buttons else None,
            }
            msg = f"Gartic tuvali algılandı · {cw} × {ch} px · {len(palette_coords)} renk"
            return True, msg, result

        # If palette was NOT found on screen:
        preset_name, preset = ScreenResolutionPresets.get_auto_preset_for_screen()
        palette_coords = cls.generate_all_palette_coords(preset["palette_black"], preset["palette_peach"])
        preset["palette_coords"] = palette_coords
        msg = f"⚠️ Gartic Phone penceresi görünürde bulunamadı. Ekran çözünürlüğünüze uygun '{preset_name}' ayarı uygulandı."
        return False, msg, preset

    @staticmethod
    def find_drawing_canvas(screen_rgb, swatches):
        """Locate the light drawing surface to the right of the visible palette."""
        first = swatches.get("black")
        last = swatches.get("skin_peach")
        if first is None or last is None:
            return None
        pitch = (last[0] - first[0]) / 2
        if pitch < 8:
            return None
        start_x = last[0] + round(pitch * 0.45)
        light = cv2.inRange(screen_rgb[:, start_x:], (220, 220, 220), (255, 255, 255))
        gap = max(3, round(pitch * 0.25) | 1)
        closed = cv2.morphologyEx(light, cv2.MORPH_CLOSE, np.ones((gap, gap), dtype=np.uint8))
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        candidates = []
        for contour in contours:
            x, y, w, h = cv2.boundingRect(contour)
            x += start_x
            if (w >= 6 * pitch and h >= 4 * pitch and 1.15 <= w / h <= 2.6
                    and 0.55 <= (x - last[0]) / pitch <= 4.1
                    and y < first[1] and last[1] < y + h < last[1] + 8 * pitch
                    and cv2.contourArea(contour) > 0.55 * w * h):
                candidates.append((x, y, w, h))
        return max(candidates, key=lambda rect: rect[2] * rect[3], default=None)

    @staticmethod
    def detect_brush_controls(screen_rgb, canvas, swatches):
        """Find the pen button and five horizontal brush-size buttons at live screen scale."""
        first = swatches.get("black")
        last = swatches.get("skin_peach")
        if first is None or last is None:
            return None, []
        pitch = (last[0] - first[0]) / 2
        if pitch < 8:
            return None, []

        height, width = screen_rgb.shape[:2]
        x, y, w, h = canvas
        bottom, right = y + h, x + w
        left = max(0, round(x - 0.4 * pitch))
        top = min(height, round(bottom + 0.52 * pitch))
        brush_roi = screen_rgb[top:min(height, round(bottom + 2.7 * pitch)),
                              left:min(width, round(x + 7.6 * pitch))]
        buttons = []
        if min(brush_roi.shape[:2]) >= pitch:
            gray = cv2.cvtColor(brush_roi, cv2.COLOR_RGB2GRAY)
            circles = cv2.HoughCircles(
                cv2.GaussianBlur(gray, (5, 5), 1.1), cv2.HOUGH_GRADIENT, 1,
                minDist=round(0.9 * pitch), param1=75, param2=17,
                minRadius=round(0.30 * pitch), maxRadius=round(0.61 * pitch),
            )
            if circles is not None:
                points = sorted((round(u + left), round(v + top)) for u, v, _ in circles[0])
                for i in range(len(points) - 4):
                    row = points[i:i + 5]
                    gaps = np.diff([u for u, _ in row])
                    ys = [v for _, v in row]
                    if (0.35 * pitch <= row[0][0] - x <= 1.45 * pitch
                            and np.all((gaps >= 1.05 * pitch) & (gaps <= 1.85 * pitch))
                            and np.ptp(gaps) <= 0.35 * pitch and max(ys) - min(ys) <= 0.24 * pitch):
                        buttons = row
                        break

        left = min(width, round(right + 0.35 * pitch))
        top = max(0, round(first[1] - 1.05 * pitch))
        tools_roi = screen_rgb[top:min(height, round(first[1] + 1.20 * pitch)),
                              left:min(width, round(right + 4.35 * pitch))]
        if min(tools_roi.shape[:2]) < pitch:
            return None, buttons
        edges = cv2.Canny(cv2.cvtColor(tools_roi, cv2.COLOR_RGB2GRAY), 35, 90)
        contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        centers = []
        for contour in contours:
            u, v, bw, bh = cv2.boundingRect(contour)
            if (0.85 * pitch <= bw <= 1.8 * pitch and 0.85 * pitch <= bh <= 1.85 * pitch
                    and cv2.contourArea(contour) >= 0.72 * bw * bh):
                centers.append((round(left + u + bw / 2), round(top + v + bh / 2)))
        candidates = [
            (u, v) for u, v in centers
            if 0.85 * pitch <= u - right <= 2.05 * pitch and abs(v - first[1]) <= 0.30 * pitch
            and any(1.10 * pitch <= other_x - u <= 2.05 * pitch and abs(other_y - v) <= 0.22 * pitch
                    for other_x, other_y in centers)
        ]
        pen = min(candidates, key=lambda pt: abs(pt[0] - right - 1.55 * pitch), default=None)
        return pen, buttons

    @staticmethod
    def focus_gartic_browser_window() -> Optional[int]:
        """Return the foreground Gartic browser window handle, if activation succeeds."""
        import win32gui

        candidates = []

        def _enum_cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd):
                title = win32gui.GetWindowText(hwnd).lower()
                browser = win32gui.GetClassName(hwnd) in ("Chrome_WidgetWin_1", "MozillaWindowClass")
                if browser and ("gartic phone" in title or "gartic.io" in title):
                    candidates.append(hwnd)

        try:
            win32gui.EnumWindows(_enum_cb, None)
            active = win32gui.GetForegroundWindow()
            if active in candidates:
                return active
            if candidates:
                target = candidates[0]
                if win32gui.IsIconic(target):
                    win32gui.ShowWindow(target, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(target)
                if win32gui.GetForegroundWindow() == target:
                    return target
        except Exception:
            pass
        return None

    @staticmethod
    def generate_all_palette_coords(pt_black: Tuple[int, int], pt_peach: Tuple[int, int]) -> Dict[str, Tuple[int, int]]:
        """Computes exact center coordinates for all 18 colors from Black and Peach corners."""
        tl_x, tl_y = pt_black
        br_x, br_y = pt_peach
        col_step = (br_x - tl_x) / 2.0
        row_step = (br_y - tl_y) / 5.0

        coords = {}
        for r in range(6):
            for c in range(3):
                name, _ = GARTIC_PALETTE_GRID[r][c]
                bx = int(round(tl_x + c * col_step))
                by = int(round(tl_y + r * row_step))
                coords[name] = (bx, by)
        return coords
