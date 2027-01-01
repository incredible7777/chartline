"""Local recognition of small labels which are PDF paths rather than selectable text."""

import re

import cv2 as cv
import numpy as np

from tables import classify

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def paths_of(items):
    trace = []
    for cmd, *args in items:
        if cmd not in ("l", "c"):
            continue
        if trace and trace[-1] != args[0]:
            yield trace
            trace = []
        if not trace:
            trace.append(args[0])
        if cmd == "c":
            for t in (0.25, 0.5, 0.75):
                trace.append(
                    tuple(
                        (1 - t) ** 3 * x
                        + 3 * (1 - t) ** 2 * t * y
                        + 3 * (1 - t) * t * t * z
                        + t**3 * w
                        for x, y, z, w in zip(*args)
                    )
                )
        trace.append(args[-1])
    if trace:
        yield trace


def decode(img, letters=ALPHABET):
    # Split vertically separated glyphs by gaps along the baseline.
    cols = np.flatnonzero(img.max(axis=0))
    if not len(cols):
        return ""
    parts = np.split(cols, np.where(np.diff(cols) > 1)[0] + 1)
    result = ""
    for part in parts:
        cut = img[:, part[0] : part[-1] + 1]
        ys = np.where(cut)[0]
        if np.ptp(ys) < img.shape[0] * 0.35:
            continue
        if cut.shape[1] > 1.7 * img.shape[0]:
            return ""
        result += classify(cut, letters)
    return result


def outlined(paths):
    for i, d in enumerate(paths):
        x, y, X, Y = d["rect"]
        if not d.get("fill") or not 26 < len(d["items"]) < 650 or max(X - x, Y - y) > 125:
            continue
        lines = [np.array(path, "float32") for path in paths_of(d["items"])]
        if not lines:
            continue
        (a, b), (w, h), angle = cv.minAreaRect(np.concatenate(lines))
        if h > w:
            w, h, angle = h, w, angle + 90
        if h < 1.5 or h > 10 or w < 1.65 * h:
            continue
        if angle > 90:
            angle -= 180
        if angle < -90:
            angle += 180
        scale = 48 / h
        rot = cv.getRotationMatrix2D((a, b), angle, scale)
        rot[:, 2] += [w * scale / 2 + 3 - a, 27 - b]
        mask = np.zeros((55, int(w * scale) + 7), np.uint8)
        cv.fillPoly(
            mask, [np.rint(line @ rot[:, :2].T + rot[:, 2]).astype(np.int32) for line in lines], 255
        )
        name = decode(mask)
        # Some export tools separate a taxiway prefix and its designator into two paths.
        if not name and mask.shape[1] >= 145:
            prefix = "".join(
                classify(mask[:, l:r], ALPHABET) for l, r in [(3, 42), (43, 105), (106, 151)]
            )
            if prefix == "TWY":
                suffix = mask[:, 154:]
                if not suffix.any() and i + 1 < len(paths):
                    nxt = paths[i + 1]
                    if nxt.get("fill") == d.get("fill") and len(nxt["items"]) < 65:
                        letters = [
                            np.rint(np.asarray(line) @ rot[:, :2].T + rot[:, 2]).astype(np.int32)
                            for line in paths_of(nxt["items"])
                        ]
                        if letters:
                            full = np.zeros((55, 310), np.uint8)
                            cv.fillPoly(full, letters, 255)
                            suffix = full[:, 151:]
                tail = decode(suffix) if suffix.size else ""
                if re.fullmatch("[A-Z][0-9]?", tail):
                    name = "TWY " + tail
        yield name, d["rect"], angle, mask


def numbering(paths):
    labels = [
        d for d in paths if re.search(r"(TWY|TAXIWAY).*?(NUMBER|LABEL|NAME)", d["layer"], re.I)
    ]
    if not labels:
        return
    x0, y0 = np.min([d["rect"][:2] for d in labels], axis=0)
    right, bottom = np.max([d["rect"][2:] for d in labels], axis=0)
    z = 10
    if (right - x0) * (bottom - y0) > 2e6:
        return
    height, width = int((bottom - y0) * z) + 12, int((right - x0) * z) + 12
    # Keep only the strokes near each tile. The overlap covers the largest
    # accepted label (150 x 56) plus the stroke and dilation margins.
    tile, pad_x, pad_y = 1024, 162, 64
    tiles = {}
    for d in labels:
        x, y, X, Y = d["rect"]
        if max(X - x, Y - y) > 6:
            continue
        for line in paths_of(d["items"]):
            pts = np.rint((np.array(line) - [x0, y0]) * z + 5).astype(np.int32)
            x, y, w, h = cv.boundingRect(pts)
            last_row = min(height - 1, y + h + pad_y) // tile
            last_col = min(width - 1, x + w + pad_x) // tile
            for row in range(max(0, y - pad_y) // tile, last_row + 1):
                for col in range(max(0, x - pad_x) // tile, last_col + 1):
                    tiles.setdefault((row * tile, col * tile), []).append(pts)

    kernel = np.ones((5, 15), np.uint8)
    regions = []
    for (top, left), strokes in tiles.items():
        a, b = max(0, left - pad_x), max(0, top - pad_y)
        rows = min(height, top + tile + pad_y) - b
        cols = min(width, left + tile + pad_x) - a
        img = np.zeros((rows, cols), np.uint8)
        offset = np.array([a, b], dtype=np.int32)
        cv.polylines(img, [s - offset for s in strokes], False, 255, 2)
        grouped = cv.dilate(img, kernel)
        for c in cv.findContours(grouped, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]:
            x, y, w, h = cv.boundingRect(c)
            if not (25 <= h <= 56 and 12 < w <= 150):
                continue
            # Only the tile owning the top-left corner emits the result.
            if not (left <= x + a < left + tile and top <= y + b < top + tile):
                continue
            cut = img[y + 2 : y + h - 2, x + 6 : x + w - 6].copy()
            regions.append((x + a, y + b, w, h, cut))
    # Match the reverse scan order of the original full-page contour pass.
    for x, y, w, h, cut in sorted(regions, key=lambda r: (r[1], r[0]), reverse=True):
        label = decode(cut)
        if re.fullmatch(r"[A-Z][A-Z0-9]{0,3}", label):
            yield label, (x0 + (x + w / 2 - 5) / z, y0 + (y + h / 2 - 5) / z), cut
