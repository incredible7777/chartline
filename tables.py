"""Read ruled coordinate tables, including CAD text converted to stroke outlines."""

import re
from functools import lru_cache

import cv2 as cv
import numpy as np
import pymupdf as pdf


def render(page, rect, zoom=10):
    pix = page.get_pixmap(matrix=pdf.Matrix(zoom, zoom), clip=pdf.Rect(rect), colorspace=pdf.csGRAY)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)


def normalize(img):
    y, x = np.where(img > 0)
    crop = img[y.min() : y.max() + 1, x.min() : x.max() + 1]
    m = cv.resize(crop, (28, 40), interpolation=cv.INTER_AREA).astype("float32")
    m = cv.GaussianBlur(m, (7, 7), 1.45)
    return m.ravel() / max(1, np.linalg.norm(m)), crop.shape[1] / crop.shape[0]


@lru_cache(None)
def templates(chars):
    rows = []
    for ch in chars:
        for font in (cv.FONT_HERSHEY_SIMPLEX, cv.FONT_HERSHEY_DUPLEX, cv.FONT_HERSHEY_PLAIN):
            img = np.zeros((104, 108), np.uint8)
            cv.putText(img, ch, (5, 85), font, 7 if font == cv.FONT_HERSHEY_PLAIN else 3, 255, 3)
            rows.append((ch, *normalize(img)))
        # PDF base fonts cover common sans-serif and bold tables.
        for font in ("helv", "hebo"):
            with pdf.open() as doc:
                p = doc.new_page(width=100, height=105)
                p.insert_text((6, 82), ch, fontname=font, fontsize=80)
                rows.append((ch, *normalize(255 - render(p, p.rect, 1))))
    return rows


def classify(crop, chars):
    v, aspect = normalize(crop)
    scores = {}
    for ch, t, a in templates(chars):
        score = float(np.dot(v, t)) - 0.19 * abs(np.log(aspect / a))
        scores[ch] = max(scores.get(ch, -1), score)
    winner = max(scores, key=scores.get)
    if winner == "5" and "3" in scores and v.reshape(40, 28)[7:15, :7].max() < 0.008:
        return "3"
    return winner


def read_cell(img, chars="0123456789", hemisphere=False):
    # Skip degree marks, punctuation, and rule fragments.
    bw = cv.morphologyEx(
        (img < 228).astype("uint8") * 255, cv.MORPH_CLOSE, np.ones((3, 3), np.uint8)
    )
    boxes = [
        cv.boundingRect(c) for c in cv.findContours(bw, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)[0]
    ]
    boxes = [b for b in boxes if 10 < b[3] < img.shape[0] * 0.94 and b[2] < 1.5 * b[3]]
    if not boxes:
        return ""
    h = max(b[3] for b in boxes)
    boxes = sorted(b for b in boxes if b[3] > 0.68 * h)
    return "".join(
        classify(bw[y : y + h, x : x + w], "NSEW" if hemisphere and i == len(boxes) - 1 else chars)
        for i, (x, y, w, h) in enumerate(boxes)
    )


def dms(s):
    hemi = s[-1:]
    if hemi not in ("N", "S", "W", "E"):
        raise ValueError()
    n = 2 if hemi in "NS" else 3
    if len(s) != n + 7:
        raise ValueError()
    d, m, sec = int(s[:n]), int(s[n : n + 2]), int(s[n + 2 : -1]) / 100
    if d > (90 if n == 2 else 180) or m >= 60 or sec >= 60:
        raise ValueError()
    return round((-1 if hemi in "SW" else 1) * (d + m / 60 + sec / 3600), 8)


def distinct(values):
    result = []
    for a in sorted(values):
        if not result or a - result[-1] > 1:
            result.append(a)
    return result


def native_rows(spans, displaced):
    """Handle unruled rows of selectable text with runway, heading, latitude and longitude."""
    rows = {}
    for text, box, *_ in spans:
        y = (box[1] + box[3]) / 2
        group = next((v for k, v in rows.items() if abs(k - y) < 1.5), None)
        if group is None:
            group = []
            rows[y] = group
        group.append((box[0], text))
    result = {}
    for row in rows.values():
        text = " ".join(t for _, t in sorted(row)).upper()
        label = re.search(r"\b(?:RWY\s*)?(\d\d[LRC]?)\s+(\d{3})\b", text)
        if not label:
            continue
        k, hd = label.groups()
        if not 1 <= int(k[:2]) <= 36 or abs(int(hd) - int(k[:2]) * 10) > 10:
            continue
        parts = re.findall(r'(\d{2,3})[ °]+(\d\d)[ ′\x27]+(\d\d)\.(\d{1,4})[ ″"”]*([NSEW])\b', text)
        if len(parts) != 2 or parts[0][-1] not in "NS" or parts[1][-1] not in "EW":
            continue
        coords = []
        for d, m, s, f, h in parts:
            if int(m) >= 60 or int(s) >= 60 or int(d) > (90 if h in "NS" else 180):
                break
            coords.append(
                round(
                    (-1 if h in "WS" else 1) * (int(d) + int(m) / 60 + float(s + "." + f) / 3600), 8
                )
            )
        if len(coords) == 2:
            result[k] = dict(
                id=k, heading=int(hd), threshold=coords, displacedM=displaced.get(k, 0)
            )
    return result


def table_rows(page, drawings, spans, debug=False):
    horizontals = []
    verticals = []
    for path in drawings:
        if max(path.get("color") or [1]) > 0.48 or len(path["items"]) > 12:
            continue
        x, y, X, Y = path["rect"]
        if X - x > 80 and Y - y < 0.6:
            horizontals.append((x, y, X))
        if X - x < 0.6 and Y - y > 24:
            verticals.append((x, y, Y))
        for line in path["items"]:
            if line[0] in ("re", "qu"):
                a, b, c, d = line[1] if line[0] == "re" else path["rect"]
                if c - a > 80 and d - b > 20:
                    horizontals.extend([(a, b, c), (a, d, c)])
                    verticals.extend([(a, b, d), (c, b, d)])
    page = page.get_displaylist()
    result = {}
    notes = " ".join(s[0] for s in spans)
    displaced = {
        k: int(m)
        for k, m in re.findall(
            r"(?:RWY|RUNWAY)\s*(\d{2}[LRC]?)\s+THR(?:ESHOLD)?\s+(?:is\s+)?displaced\s+(?:by\s+)?(\d+)\s*m",
            notes,
            re.I,
        )
    }
    done = set()
    for left, _, right in horizontals:
        if any(abs(left - a) < 1 for a in done):
            continue
        done.add(left)
        right = min(
            (X for x, y, X in horizontals if abs(left - x) < 1),
            key=lambda X: -sum(abs(X - U) < 1 and abs(x - left) < 1 for x, y, U in horizontals),
        )
        rows = distinct(y for x, y, X in horizontals if abs(left - x) < 1)
        if len(rows) < 4:
            continue
        for y, Y in zip(rows, rows[1:]):
            if not 6 < Y - y < 36:
                continue
            cols = distinct(
                [left]
                + [
                    u
                    for u, v, V in verticals
                    if left + 1 < u < right - 0.5 and v < y + 1 and V >= Y - 1
                ]
                + [right]
            )
            if len(cols) < 3 or len(cols) > 7:
                continue

            def cell(i, part=None, chars="0123456789"):
                a, b = cols[i], cols[i + 1]
                y1, y2 = (
                    (y, Y)
                    if part is None
                    else (y + (Y - y) * part / 2, y + (Y - y) * (part + 1) / 2)
                )
                if b - a < 3 or b - a > 180:
                    return ""
                return read_cell(
                    render(page, (a + 0.7, y1 + 0.45, b - 0.7, y2 - 0.45)), chars, part is not None
                )

            if len(cols) == 3 and Y - y < 14:
                # Extract the runway designator between the two long words.
                img = render(page, (left + 0.6, y + 0.5, cols[1] - 0.6, Y - 0.5))
                bands = np.where((img < 220).any(axis=0))[0]
                words = np.split(bands, np.sort(np.argsort(np.diff(bands))[-3:]) + 1)
                if len(words) >= 4 and len(words[0]) > 80:
                    k = read_cell(img[:, words[1][0] : words[1][-1] + 1], "0123456789LR")
                    m = cell(1)
                    if debug:
                        print("disp", k, m)
                    if re.fullmatch(r"\d\d[LR]?", k) and m.isdigit():
                        displaced[k] = int(m)
                continue
            if len(cols) < 5 or Y - y < 11 or cols[1] - cols[0] > 55:
                continue
            k = cell(0, chars="0123456789LR")
            heading = cell(1)
            if not re.fullmatch(r"\d\d[LR]?", k) or not 1 <= int(k[:2]) <= 36:
                continue
            native = [
                (b[1], t)
                for t, b, *_ in spans
                if cols[-3] < b[0] < cols[-2]
                and y < (b[1] + b[3]) / 2 < Y
                and re.search(r"\d\s*[NSEW]$", t)
            ]
            if len(native) == 2:
                coords = [re.sub("[^0-9NSEW]", "", t) for _, t in sorted(native)]
            else:
                coords = [cell(len(cols) - 3, i) for i in (0, 1)]
            if debug:
                print("row", round(y, 1), [round(u) for u in cols], k, heading, coords)
            if not re.fullmatch(r"\d\d[LR]?", k) or not 1 <= int(k[:2]) <= 36:
                continue
            try:
                if coords[0][-1:] not in ("N", "S") or coords[1][-1:] not in ("E", "W"):
                    continue
                lat, lon = map(dms, coords)
            except ValueError:
                continue
            hd = (
                int(heading)
                if heading.isdigit() and abs(int(heading) - 10 * int(k[:2])) <= 10
                else None
            )
            result[k] = dict(id=k, heading=hd, threshold=[lat, lon], displacedM=displaced.get(k, 0))
    result.update(native_rows(spans, displaced))
    return result
