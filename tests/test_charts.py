"""Regression tests. Reference values are used only for verification, never by the app."""

import json
import math
import unittest
from pathlib import Path

import pymupdf as pdf

from extract import KINDS, extract
from tables import dms

ROOT = Path(__file__).resolve().parents[1]
INPUT = ROOT / "Kumud-IFOA"
EXAMPLES = ROOT / "examples"

# Transcribed independently from the supplied threshold tables.
CASES = {
    "UBBB": (
        [
            ("16", "40292755N", "050014949E", 161, 0),
            ("34", "40272128N", "050022916E", 341, 0),
            ("17", "40290705N", "050034611E", 173, 0),
            ("35", "40272766N", "050034761E", 353, 135),
        ],
        {"16/34": (4000, 60), "17/35": (3200, 45)},
        9,
    ),
    "VIDP": (
        [
            ("09", "28341398N", "077051728E", 91, 0),
            ("27", "28341174N", "077065530E", 271, 151),
            ("10", "28340203N", "077050554E", 104, 0),
            ("28", "28333073N", "077072127E", 284, 0),
            ("11R", "28324486N", "077041885E", 103, 645),
            ("29L", "28322704N", "077054197E", 283, 1460),
            ("11L", "28325530N", "077042938E", 103, 670),
            ("29R", "28323230N", "077061662E", 283, 730),
        ],
        {"09/27": (2816, 45), "10/28": (3813, 45), "11R/29L": (4430, 60), "11L/29R": (4400, 45)},
        16,
    ),
}


def check(test, code, d):
    ends, dimensions, nhs = CASES[code]
    test.assertEqual(d["icao"], code)
    test.assertTrue(all(k in d for k in KINDS))
    test.assertEqual({r["id"]: (r["lengthM"], r["widthM"]) for r in d["runways"]}, dimensions)
    found = {e["id"]: e for r in d["runways"] for e in r["ends"]}
    test.assertEqual(len(found), len(ends))
    for k, lat, lon, heading, offset in ends:
        e = found[k]
        test.assertEqual(e["heading"], heading)
        test.assertEqual(e["displacedM"], offset)
        test.assertEqual(e["threshold"], [dms(lat), dms(lon)])
        test.assertLessEqual(d["review"][0]["thresholdErrorsM"][k], 25)
    test.assertEqual({s["id"] for s in d["hotSpots"]}, {f"HS{i + 1}" for i in range(nhs)})
    w, h = d["review"][0]["pageSize"]
    for kind in ("hotSpots", "buildings", "lights", "stands"):
        test.assertTrue(d[kind])
        for obj in d[kind]:
            x, y = obj["page"]
            test.assertTrue(0 <= x <= w and 0 <= y <= h)
            lat, lon = obj["point"]
            test.assertTrue(-90 <= lat <= 90 and -180 <= lon <= 180)
    for label, lines in d["taxiways"].items():
        test.assertTrue(label and lines)
        for line in lines:
            test.assertGreaterEqual(len(line), 2)
            test.assertTrue(all(len(p) == 2 and all(map(math.isfinite, p)) for p in line))
    json.dumps(d, allow_nan=False)


class TestCharts(unittest.TestCase):
    def test_examples(self):
        for code in CASES:
            with self.subTest(airport=code):
                check(
                    self, code, json.loads((EXAMPLES / f"{code}.json").read_text(encoding="utf8"))
                )

    @unittest.skipUnless(
        all((INPUT / f"{c}-ADC.pdf").exists() for c in CASES), "Needs both original charts"
    )
    def test_actual_pdfs(self):
        for code in CASES:
            with self.subTest(airport=code):
                path = INPUT / f"{code}-ADC.pdf"
                self.assertTrue(path.exists())
                parsed = extract(path.read_bytes())
                check(self, code, parsed)
                self.assertEqual(
                    parsed, json.loads((EXAMPLES / f"{code}.json").read_text(encoding="utf8"))
                )

    def test_invalid_chart(self):
        with pdf.open() as doc:
            doc.new_page()
            with self.assertRaises(ValueError):
                extract(doc.tobytes())

    def test_coordinate_conversion(self):
        self.assertAlmostEqual(dms("40292755N"), 40.49098611)
        self.assertAlmostEqual(dms("050014949W"), -50.03041389)
        with self.assertRaises(ValueError):
            dms("40992755N")

    @unittest.skipUnless((INPUT / "UBBB-ADC.pdf").exists(), "Needs original multipage test input")
    def test_multiple_pages(self):
        with pdf.open(INPUT / "UBBB-ADC.pdf") as original, pdf.open() as doc:
            doc.insert_pdf(original)
            doc.insert_pdf(original)
            result = extract(doc.tobytes())
        self.assertEqual(len(result["review"]), 2)
        for k in ("hotSpots", "buildings", "lights", "stands", "runways"):
            self.assertEqual({v["pageNumber"] for v in result[k]}, {1, 2})
        for key, lines in result["taxiways"].items():
            self.assertEqual(len(lines), len(result["taxiwayPages"][key]))


if __name__ == "__main__":
    unittest.main()
