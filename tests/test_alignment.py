"""Independent point checks and a synthetic rotation/scale test."""

import cmath
import json
import math
import unittest
from pathlib import Path

import numpy as np

from geometry import fit, metric

ROOT = Path(__file__).resolve().parents[1]


class TestAlignment(unittest.TestCase):
    def test_rotated_geometry(self):
        # Synthetic reciprocal pairs, deliberately shuffled and reversed.
        origin = np.array([19.123, 72.32])
        factor = 4.1 * cmath.exp(0.72j)

        def coords(z):
            c = (z - (400 - 350j)) * factor
            return (origin + [c.imag, c.real] / metric(origin)).tolist()

        locations = {"05": 100 - 200j, "23": 680 - 200j, "06": 160 - 460j, "24": 710 - 500j}
        rows = {k: dict(id=k, threshold=coords(z), displacedM=0) for k, z in locations.items()}
        _, point, diag = fit(rows, [(710 - 500j, 160 - 460j, 8), (100 - 200j, 680 - 200j, 9)])
        self.assertLess(max(diag["thresholdErrorsM"].values()), 1)
        expected = coords(400 - 320j)
        self.assertLess(math.dist(point([400, 320]), expected) * 111320, 1)

    def test_sample_reference_points(self):
        # These are the sample coordinates printed in the assignment, independent
        # of the chart measurement used in the actual fitting process.
        data = json.loads((ROOT / "examples/UBBB.json").read_text(encoding="utf8"))

        def delta(p, origin):
            return (np.array(p) - origin) * metric(origin)

        terminal = next(b for b in data["buildings"] if b["id"] == "Terminal 1")
        self.assertLess(np.linalg.norm(delta(terminal["point"], [40.4657405, 50.0518632])), 60)
        hs = next(h for h in data["hotSpots"] if h["id"] == "HS1")
        self.assertLess(math.dist(hs["page"], [684.5, 261.9]), 1)
        for ref in ([40.4617482, 50.0436105], [40.4669555, 50.0410719]):
            dists = []
            for line in data["taxiways"]["L"]:
                for p, q in zip(line, line[1:]):
                    a, b = delta(p, ref), delta(q, ref)
                    v = b - a
                    t = np.clip(-np.dot(a, v) / max(1e-10, np.dot(v, v)), 0, 1)
                    dists.append(np.linalg.norm(a + t * v))
            self.assertLess(min(dists), 40)

    def test_unmatched_strips(self):
        with self.assertRaises(ValueError):
            fit({}, [])

    def test_different_chart_layout(self):
        import pymupdf as pdf

        from extract import extract

        # A synthetic single-runway chart with unruled text, rectangular
        # markings and an arbitrary ICAO identifier, generated in memory.
        with pdf.open() as doc:
            page = doc.new_page(width=600, height=400)
            page.insert_text((30, 30), "ZZZZ AD 2.24")
            page.insert_text((40, 80), "09 090 10 00 00.00 N 020 00 00.00 E")
            page.insert_text((40, 100), "27 270 10 00 00.00 N 020 01 05.67 E")
            page.insert_text((40, 130), "RWY 09/27 2000m x 45m")
            page.draw_rect((100, 195, 500, 205), fill=(0, 0, 0))
            for x in (100, 495):
                for i in range(12):
                    y = 196 + i * 0.7
                    page.draw_rect((x, y, x + 5, y + 0.35), color=None, fill=(1, 1, 1))
            page.insert_text((108, 202), "09", fontsize=6, color=(1, 1, 1))
            page.insert_text((484, 202), "27", fontsize=6, color=(1, 1, 1))
            result = extract(doc.tobytes())
        self.assertEqual(result["icao"], "ZZZZ")
        self.assertEqual(result["runways"][0]["id"], "09/27")
        self.assertEqual(result["runways"][0]["lengthM"], 2000)
        self.assertLess(result["runways"][0]["ends"][0]["page"][0], 110)
