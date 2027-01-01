"""Command line interface and shared extraction pipeline. All evidence comes from the PDF."""

import argparse
import json
import re
import time
from pathlib import Path

import pymupdf as pdf

from features import buildings, hotspots, lights, stands, taxiways
from geometry import fit
from markings import centre, thresholds
from outlines import outlined
from tables import table_rows

KINDS = ("runways", "taxiways", "stands", "buildings", "hotSpots", "lights")


def read_spans(page):
    return [
        (s["text"].strip(), s["bbox"], line["dir"], s["size"])
        for block in page.get_text("dict", flags=pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES)[
            "blocks"
        ]
        for line in block.get("lines", [])
        for s in line["spans"]
        if s["text"].strip()
    ]


def runway_dimensions(ends, length, width, spans, extra):
    candidates = []
    for t, *_ in spans + extra:
        if "STRIP" in t.upper() or "RESA" in t.upper():
            continue
        for a, b in re.findall(
            r"(\d{3,4})\s*[mM]?\s*[xX×]\s*(\d{2})\b", re.sub(r"(\d)[mM]\b", r"\1", t)
        ):
            if int(b) > 15:
                candidates.append((int(a), int(b)))
    nearby = [(a, b) for a, b in candidates if abs(a - length) < max(12, length * 0.005)]
    if nearby:
        return min(nearby, key=lambda p: abs(p[0] - length))
    # A chart can label separate usable distances in the two directions.
    match = [
        (a, b)
        for a, b in candidates
        if a < length and abs(a - length) < max(e["displacedM"] for e in ends) + 20
    ]
    widths = {b for a, b in match if abs(b - width) < width * 0.32}
    return round(length) if abs(length - round(length)) < 0.5 else None, next(iter(widths)) if len(
        widths
    ) == 1 else None


def parse_page(page):
    spans = read_spans(page)
    match = re.search(
        r"\b(?:AD\s*2\s+([A-Z]{4})|([A-Z]{4})\s+AD\s*2)\b", " ".join(t for t, *_ in spans)
    )
    ident = (match[1] or match[2]) if match else None
    paths = page.get_cdrawings()
    rows = table_rows(page, paths, spans)
    strips = thresholds(paths)
    if len(rows) == 2 and strips:
        for k, e in rows.items():
            labels = [
                centre(b)
                for t, b, *_ in spans
                if t == k
                and min(abs(complex(centre(b)[0], -centre(b)[1]) - z) for z in strips[0][:2]) < 25
            ]
            if len(labels) == 1:
                e["label"] = labels[0]
    runways, point, quality = fit(rows, strips)
    if max(quality["thresholdErrorsM"].values()) > 25:
        raise ValueError(
            "At least one threshold misses the 25 m tolerance. Check the printed table."
        )
    extra = [(t, b, angle) for t, b, angle, _ in outlined(paths) if t]
    chart = {
        "icao": ident,
        "runways": [],
        "taxiways": {},
        "stands": [],
        "buildings": [],
        "hotSpots": [],
        "lights": [],
    }
    issues = []
    if len(rows) != len(runways) * 2 or len(strips) != len(runways):
        issues.append("Unpaired runway markings or table entries were omitted.")
    for ends, length, width in runways:
        l, w = runway_dimensions(ends, length, width, spans, extra)
        key = "/".join(e["id"] for e in ends)
        chart["runways"].append(dict(id=key, lengthM=l, widthM=w, ends=ends))
        if not w or not l:
            issues.append(f"Runway {key} has incomplete dimensions.")
        if any(e["heading"] is None for e in ends):
            issues.append(f"Missing magnetic heading on {key}.")

    def add(kind, key, q, **kwargs):
        chart[kind].append(
            dict(id=key, page=[round(float(x), 3) for x in q], point=point(q), **kwargs)
        )

    for k, q in hotspots(paths, spans):
        add("hotSpots", k, q)
    for k, q in buildings(paths, spans, extra):
        add("buildings", k, q)
    for k, q, apron in stands(paths, spans):
        add("stands", k, q, apron=apron)
    for k, q in lights(paths, spans):
        add("lights", k, q)
    chart["taxiways"], left, missed = taxiways(paths, spans, extra, point)
    if left or missed:
        issues.append(
            f"Taxiways are partial. {left} sampled segments and {missed} labels could not be matched confidently."
        )
    count = sum(s["apron"] is None for s in chart["stands"])
    if count:
        issues.append(f"{count} stand labels have no reliable apron assignment.")
    if len(chart["stands"]) < 3:
        issues.append(
            "Detailed numbered stand layout unavailable. No separate parking chart was supplied."
        )
    if not ident:
        issues.append("Airport code not found in the chart heading.")
    missing_lights = {"PAPI", "Stop bar", "Approach light"} - {x["id"] for x in chart["lights"]}
    if missing_lights:
        issues.append("No confirmed symbols for " + ", ".join(sorted(missing_lights)) + ".")
    for k in KINDS:
        if not chart[k]:
            issues.append(f"No {k} could be extracted.")
    issues.append(
        "Building centres and apron matches need review. Unlabelled structures and light symbols may be missing."
    )
    quality.update(
        pageNumber=page.number + 1, pageSize=[page.rect.width, page.rect.height], warnings=issues
    )
    chart["review"] = [quality]
    return chart


def extract(source):
    with pdf.open(stream=source, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("Unlock the PDF before uploading.")
        if not 1 <= len(doc) <= 12:
            raise ValueError("Upload a PDF of 1 to 12 pages.")
        pages = []
        skipped = []
        for page in doc:
            if page.rect.get_area() > 8e6:
                raise ValueError("PDF page dimensions are too large.")
            try:
                chart = parse_page(page)
            except ValueError as exc:
                skipped.append(dict(pageNumber=page.number + 1, warnings=[str(exc)]))
                continue
            if len(doc) > 1:
                for category in KINDS:
                    if category == "taxiways":
                        continue
                    for item in chart[category]:
                        item["pageNumber"] = page.number + 1
            pages.append(chart)
        if not pages:
            raise ValueError("No chart could be aligned. " + skipped[0]["warnings"][0])
        out = pages[0]
        if len(doc) > 1:
            if len({p["icao"] for p in pages if p["icao"]}) > 1:
                raise ValueError("Upload a separate file for each airport.")
            out["taxiwayPages"] = {}
            for p in pages:
                for name, lines in p["taxiways"].items():
                    out["taxiwayPages"].setdefault(name, []).extend(
                        [p["review"][0]["pageNumber"]] * len(lines)
                    )
            for p in pages[1:]:
                for k in KINDS:
                    if k == "taxiways":
                        for name, lines in p[k].items():
                            out[k].setdefault(name, []).extend(lines)
                    else:
                        out[k].extend(p[k])
                out["review"].extend(p["review"])
            out["review"].extend(skipped)
        return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("pdf", type=Path, nargs="+")
    parser.add_argument("-o", "--output", type=Path, default=Path("examples"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for fn in args.pdf:
        start = time.monotonic()
        result = extract(fn.read_bytes())
        code = result["icao"] or fn.stem
        (args.output / (code + ".json")).write_text(
            json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf8"
        )
        print(code, round(time.monotonic() - start, 1), {k: len(result[k]) for k in KINDS})
        print(result["runways"], result["review"])
