"""Geometric grouping of vector threshold stripes."""

import numpy as np

from geometry import complex_xy


def centre(box):
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def stripe_groups(paths):
    groups = []
    for d in paths:
        if min(d.get("fill") or d.get("color") or [0]) < 0.91:
            continue
        items = d["items"]
        if len(items) == 1 and items[0][0] == "qu":
            pts = items[0][1]
        elif len(items) == 1 and items[0][0] == "re":
            x, y, X, Y = items[0][1]
            pts = [(x, y), (X, y), (x, Y), (X, Y)]
        elif len(items) == 4 and all(a[0] == "l" for a in items):
            pts = [a[1] for a in items]
        else:
            continue
        q = complex_xy(centre(d["rect"]))
        offsets = [complex_xy(t) - q for t in pts]
        e = max(offsets, key=abs)
        if not 1 < abs(e) < 9:
            continue
        v = max((f + e for f in offsets if f != e), key=abs)
        if abs(v) < 1 or max(abs((f / v).imag) for f in offsets) > 0.12:
            continue
        if v.real < 0:
            v = -v
        a = v / abs(v)
        for group in groups:
            z, axis, length = group[0]
            delta = (q - z) / a
            if (
                abs(delta.real) < 0.7
                and abs(delta.imag) < 2.3 * length
                and abs((axis / a).imag) < 0.09
                and abs(abs(v) - length) < length * 0.15
            ):
                group.append((q, a, abs(v)))
                break
        else:
            groups.append([(q, a, abs(v))])
    for group in groups:
        if len(group) < 8:
            continue
        c, u, h = map(lambda vals: sum(vals) / len(vals), zip(*group))
        u /= abs(u)
        shifts = [((z - c) / u).imag for z, _, _ in group]
        width = max(shifts) - min(shifts)
        if width > h * 0.5:
            yield c, u, h, width, len(group)


def thresholds(paths, debug=False):
    clusters = list(stripe_groups(paths))
    if debug:
        print(
            [
                (
                    round(c.real, 1),
                    round(-c.imag, 1),
                    round(np.angle(u), 2),
                    round(h, 1),
                    round(w, 1),
                    n,
                )
                for c, u, h, w, n in clusters
            ]
        )
    options = []
    for i, (c, u, h, w, n) in enumerate(clusters):
        for j, (b, v, l, t, k) in enumerate(clusters[:i]):
            if abs(b - c) < 0.01:
                continue
            axis = (b - c) / abs(b - c)
            err = max(abs((u / axis).imag), abs((v / axis).imag))
            if abs(c - b) > h * 20 and err < 0.075 and abs(l / h - 1) < 0.25:
                options.append((err, i, j, c - axis * h * 0.5, b + axis * l * 0.5, (w + t) / 2))
    used = set()
    result = []
    for _, i, j, a, b, width in sorted(options):
        if not {i, j} & used:
            used.update((i, j))
            result.append((a, b, width))
    return sorted(result, key=lambda x: -abs(x[0] - x[1]))
