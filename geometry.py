"""Fit one metric similarity transform per chart, with the PDF y-axis reversed."""

import math
from itertools import permutations, product

import numpy as np


def metric(origin):
    phi = math.radians(origin[0])
    # WGS84 radii at the airport latitude, metres per degree.
    w = math.sqrt(1 - 0.00669437999 * math.sin(phi) ** 2)
    return np.array(
        [math.pi / 180 * 6335439.327 / w**3, math.pi / 180 * 6378137 * math.cos(phi) / w]
    )


def complex_xy(xy):
    return complex(xy[0], -xy[1])


def fit(rows, strips):
    """Match threshold markings to reciprocal runway pairs without assuming north is up."""
    pairs = []
    for key, val in rows.items():
        other = f"{(int(key[:2]) + 17) % 36 + 1:02}" + key[2:].translate(str.maketrans("RL", "LR"))
        if key < other and other in rows:
            pairs.append((val, rows[other]))
    if not pairs or len(strips) < len(pairs):
        raise ValueError("Could not match the printed threshold pairs to runway strips.")
    origin = np.mean([e["threshold"] for pair in pairs for e in pair], axis=0)
    coeff = metric(origin)
    if len(pairs) == 1 and not any("label" in e for e in pairs[0]):
        raise ValueError(
            "Runway orientation is ambiguous without an endpoint label or a second pair."
        )
    g = np.array(
        [complex(*((e["threshold"] - origin) * coeff)[::-1]) for pair in pairs for e in pair]
    )
    g0 = g - g.mean()
    if len(pairs) > 6:
        raise ValueError("More than six reciprocal pairs on one chart are unsupported.")
    best = None
    # Prune correspondences using strip lengths before fitting rotation and scale.
    lengths = abs(g[1::2] - g[::2])
    for choice in permutations(strips[: len(pairs) + 2], len(pairs)):
        ratios = lengths / np.array([abs(a - b) for a, b, *_ in choice])
        if ratios.max() > 1.25 * ratios.min():
            continue
        for flip in product([False, True], repeat=len(pairs)):
            p = np.array(
                [
                    v
                    for strip, rev in zip(choice, flip)
                    for v in (strip[1::-1] if rev else strip[:2])
                ]
            )
            p0 = p - p.mean()
            a = np.vdot(p0, g0) / np.vdot(p0, p0)
            b = g.mean() - a * p.mean()
            errors = abs(p * a + b - g)
            score = np.mean(errors**2)
            if len(pairs) == 1:
                # For a single strip the caller must resolve the direction from chart labels.
                score = round(float(score), 3)
                for j, e in enumerate(pairs[0]):
                    if "label" in e:
                        score += abs(p[j] - complex_xy(e["label"])) ** 2
            if best is None or score < best[0]:
                best = score, p, a, b, errors, choice
    if not best or best[0] > 25**2:
        raise ValueError("Runway geometry disagrees with the coordinate table. Alignment withheld.")
    _, p, a, b, errors, choice = best

    def point(xy):
        loc = complex_xy(xy) * a + b
        return [round(float(v), 8) for v in origin + np.array([loc.imag, loc.real]) / coeff]

    aligned = []
    for i, pair in enumerate(pairs):
        ends = []
        for j, e in enumerate(pair):
            k = i * 2 + j
            pos = p[k]
            ends.append(
                {
                    **{key: val for key, val in e.items() if key != "label"},
                    "page": [round(float(pos.real), 3), round(float(-pos.imag), 3)],
                }
            )
        aligned.append(
            (
                ends,
                float(lengths[i]) + sum(e["displacedM"] or 0 for e in pair),
                float(choice[i][2] * abs(a)),
            )
        )
    return (
        aligned,
        point,
        dict(
            metresPerPoint=round(float(abs(a)), 5),
            rotationDeg=round(math.degrees(np.angle(a)), 3),
            thresholdErrorsM={
                e["id"]: round(float(err), 2)
                for e, err in zip((e for pair in pairs for e in pair), errors)
            },
        ),
    )
