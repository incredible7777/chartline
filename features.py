"""Read named features and vector symbols in chart space."""

import math
import re
from collections import defaultdict

import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.spatial import cKDTree

from markings import centre
from outlines import numbering, paths_of


def hotspots(paths, spans):
    circles = []
    for d in paths:
        r, g, b = (d.get("color") or (0, 0, 0))[:3]
        box = d["rect"]
        w, h = box[2] - box[0], box[3] - box[1]
        if (
            r > 0.8
            and g < 0.25
            and b < 0.35
            and 6 < w < 80
            and abs(w - h) < 1
            and len(d["items"]) >= 4
        ):
            circles.append(centre(box))
    if not circles:
        return []
    names = {}
    for t, box, _, size in spans:
        m = re.fullmatch(r"(HS\s*)?(\d{1,2})", t.strip())
        if not m:
            continue
        xy = centre(box)
        dist = min(math.dist(xy, q) for q in circles)
        if dist > (80 if m[1] else 3):
            continue
        key = "HS" + m[2]
        if key not in names or size > names[key][0]:
            names[key] = size, xy
    if not names:
        return []
    labels = list(names)
    cost = np.array([[math.dist(names[k][1], c) for c in circles] for k in labels])
    i, j = linear_sum_assignment(cost)
    hits = [(labels[a], circles[b]) for a, b in zip(i, j) if cost[a, b] < 85]
    return sorted(hits, key=lambda a: int(a[0][2:]))


def buildings(paths, spans, outlines):
    names = []
    for text, box, _, _ in spans:
        t = text.strip()
        if re.fullmatch(
            r"(?:T[- ]?\d+|(?:.+ )?HANGARS?(?: [A-Z]\d+)?|(?:.+ )?TERMINAL(?: \d+)?|TOWER|FIRE STATION \d+|SUB STN\. \w+)",
            t,
            re.I,
        ):
            if t == "TERMINAL":
                continue
            if t == "TOWER":
                t = (
                    "ATC TOWER"
                    if any(
                        v[0].strip() == "ATC" and math.dist(centre(v[1]), centre(box)) < 12
                        for v in spans
                    )
                    else t
                )
            names.append((t, centre(box)))
    # Combine stacked lines only when the words appear next to each other.
    for t, box, _, _ in spans:
        if t.strip() != "CARGO":
            continue
        pos = centre(box)
        nearby = [s.strip() for s, b, _, _ in spans if math.dist(pos, centre(b)) < 17]
        if "DOMESTIC" in nearby and "TERMINAL" in nearby:
            names.append(("DOMESTIC CARGO TERMINAL BUILDING", pos))
        elif "BLUE DART" in nearby:
            names.append(("BLUE DART CARGO", pos))
    for t, box, *_ in outlines:
        if re.fullmatch("TERMINAL[0-9]+", t):
            names.append(("Terminal " + t[8:], centre(box)))
        elif t in ("TWR", "HANGAR", "BAKUCARGO", "TECHNICAL", "TECHNICS"):
            names.append(
                (
                    {
                        "BAKUCARGO": "BAKU CARGO TERMINAL",
                        "TECHNICAL": "TECHNICAL BASE",
                        "TECHNICS": "SILK WAY TECHNICS",
                    }.get(t, t),
                    centre(box),
                )
            )
    shapes = [
        d
        for d in paths
        if re.search("BUILDING|TERMINAL|HANGAR|FIRE STATION|TOWER|SUBSTATION", d["layer"].upper())
    ]
    for t, pos in names:
        candidates = []
        for d in shapes:
            layer = d["layer"].upper()

            box = d["rect"]
            if (
                min(box[2] - box[0], box[3] - box[1]) < 4
                or max(box[2] - box[0], box[3] - box[1]) > 120
            ):
                continue
            q = centre(box)
            distance = math.dist(pos, q)
            if t == layer and distance < 40:
                candidates.append((distance - 40, q))
            elif (
                box[0] - 1 <= pos[0] <= box[2] + 1
                and box[1] - 1 <= pos[1] <= box[3] + 1
                and distance < 10
            ):
                candidates.append((distance, q))
        yield t, min(candidates)[1] if candidates else pos


def stands(paths, spans):
    aprons = []
    possible = []
    for t, box, _, size in spans:
        t = t.strip()
        q = centre(box)
        if re.fullmatch(r"APRON [A-Z0-9]+|[A-Z]+ APRON", t):
            aprons.append((q, t))
        if t == "APRON" and any(
            u.strip() == "CARGO" and math.dist(q, centre(b)) < 11 for u, b, *_ in spans
        ):
            aprons.append((q, "CARGO APRON"))
        if size > 5 or not re.fullmatch(
            r"(?:[A-Z]{1,2}\d{1,3}|\d{3}[A-Z]?)(?: +(?:[A-Z]{1,2}\d{1,3}|\d{3}[A-Z]?))*", t
        ):
            continue
        if t.startswith("HS"):
            continue
        tokens = t.split()
        for i, token in enumerate(tokens):
            xy = list(q)
            idx = int(box[3] - box[1] > box[2] - box[0])
            xy[idx] = box[idx] + (box[idx + 2] - box[idx]) * (i + 0.5) / len(tokens)
            possible.append((token, xy))
    seen = set()
    for key, q in possible:
        if key in seen:
            continue
        if sum(math.dist(q, p) < 45 for _, p in possible) < 3:
            continue
        choices = sorted((math.dist(q, p), label) for p, label in aprons)
        apron = None
        if (
            choices
            and choices[0][0] < 64
            and (len(choices) < 2 or choices[1][0] > choices[0][0] + 3)
        ):
            apron = choices[0][1]
        seen.add(key)
        yield key, q, apron
    for d in paths:
        m = re.fullmatch(r"(?:ACFT )?Stand ([A-Z]?\d+[A-Z]?)", d["layer"], re.I)
        if m and m[1] not in seen:
            seen.add(m[1])
            yield m[1], centre(d["rect"]), None


def lights(paths, spans):
    seen = set()
    for d in paths:
        x, y, X, Y = d["rect"]
        w, h = X - x, Y - y
        layer = d["layer"].upper()
        circle = len(d["items"]) == 4 and d["items"][0][0] == "c"
        kind = None
        if "PAPI" in layer and circle and max(w, h) < 3:
            kind = "PAPI"
        elif re.search("STOP ?BAR", layer) and circle and max(w, h) < 3:
            kind = "Stop bar"
        elif re.search("APPROA?CH LIGHT|AFL-LIGHT", layer):
            if circle and 0.1 < w < 2 and abs(h - w) < 0.15:
                kind = "Approach light"
            if (
                len(d["items"]) == 4
                and d["items"][0][0] == "l"
                and d["type"] == "s"
                and 1 < max(w, h) < 6
            ):
                kind = "Approach light"
            if (
                len(d["items"]) == 1
                and d["items"][0][0] == "qu"
                and 0.2 < w < 0.7
                and abs(w - h) < 0.1
            ):
                kind = "Approach light"
        if kind:
            q = centre(d["rect"])
            key = kind, round(q[0], 1), round(q[1], 1)
            if key not in seen:
                seen.add(key)
                yield kind, q
    # Use the row of four point symbols next to PAPI captions on unlabelled layers.
    if not any(k[0] == "PAPI" for k in seen):
        labels = [centre(b) for t, b, *_ in spans if t.startswith("PAPI")]
        dots = [
            centre(d["rect"])
            for d in paths
            if 0.10 < d["rect"][2] - d["rect"][0] < 0.7
            and 0.10 < d["rect"][3] - d["rect"][1] < 0.7
            and len(d["items"]) == 4
            and d["items"][0][0] == "c"
        ]
        for q in labels:
            local = [p for p in dots if math.dist(p, q) < 25]
            if len(local) == 4:
                for p in local:
                    yield "PAPI", p


def taxiways(paths, spans, outlines, point):
    labels = []
    for t, b, *_ in list(spans) + list(outlines):
        m = re.fullmatch(r"TWY\s+([A-Z]\d{0,2})", t.strip())
        if m:
            labels.append((m[1], centre(b)))
    for name, q, _ in numbering(paths):
        if re.fullmatch("[A-Z][0-9]?", name):
            labels.append((name, q))
    segments = []
    for d in paths:
        layer = d["layer"].upper()
        rgb = d.get("color") or (0, 0, 0)
        if not re.search(r"TAXIWAYS?$|(?:TWY|TAXIWAY) CENT(?:ER|RE)LINES?|TAXI LANE", layer):
            continue
        if not (rgb[0] > 0.8 and rgb[1] > 0.6 and rgb[2] < 0.45):
            continue
        for line in paths_of(d["items"]):
            # Divide long compound paths at junctions before matching names.
            for a, b in zip(line, line[1:]):
                if math.dist(a, b) > 0.15:
                    segments.append((a, b))
    if not segments or not labels:
        return {}, len(segments), len(labels)
    lines = np.array(segments)
    starts = lines[:, 0]
    vec = lines[:, 1] - starts
    sq = np.sum(vec**2, axis=1)
    tagged = {}
    unmatched = 0
    for name, q in labels:
        ratio = np.clip(np.sum((q - starts) * vec, axis=1) / sq, 0, 1)
        dist = np.linalg.norm(q - starts - ratio[:, None] * vec, axis=1)
        idx = int(np.argmin(dist))
        if dist[idx] > 7:
            unmatched += 1
            continue
        if idx not in tagged or tagged[idx][0] > dist[idx]:
            tagged[idx] = (dist[idx], name)
    # Extend along a connected, nearly straight continuation but never cross a competing label.
    ends = lines.reshape(-1, 2)
    tree = cKDTree(ends)
    unit = vec / np.sqrt(sq[:, None])
    frontier = list(tagged)
    for i in frontier:
        for side in (0, 1):
            candidates = []
            for k in tree.query_ball_point(lines[i, side], 0.45):
                j = k // 2
                if j == i or j in tagged:
                    continue
                cos = np.dot(unit[i], unit[j]) * (1 if k % 2 != side else -1)
                if cos > 0.95:
                    candidates.append((cos, j))
            if len(candidates) == 1:
                j = candidates[0][1]
                tagged[j] = tagged[i]
                frontier.append(j)
    groups = defaultdict(list)
    for i, (_, name) in tagged.items():
        groups[name].append(segments[i])
    out = {}
    for name, parts in groups.items():
        chains = []
        while parts:
            chain = list(parts.pop())
            while True:
                for i, (a, b) in enumerate(parts):
                    if math.dist(chain[-1], a) < 0.45:
                        chain.append(b)
                    elif math.dist(chain[-1], b) < 0.45:
                        chain.append(a)
                    elif math.dist(chain[0], a) < 0.45:
                        chain.insert(0, b)
                    elif math.dist(chain[0], b) < 0.45:
                        chain.insert(0, a)
                    else:
                        continue
                    parts.pop(i)
                    break
                else:
                    break
            chains.append([point(q) for q in chain])
        out[name] = chains
    return dict(sorted(out.items())), len(segments) - len(tagged), unmatched
