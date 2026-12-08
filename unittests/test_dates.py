"""parse_iso_date(), which reads the data's own date for the IFC time stamps. Both
pipelines carry their own copy (each folder is self-contained), so every case
runs against both, which also keeps the copies from drifting apart."""

import unittest
from datetime import datetime, timedelta, timezone

import support

COPIES = {
    "GML2IFC": support.load_module(support.GML_TO_IFC).parse_iso_date,
    "Detaljplan2IFC": support.load_module(support.CITYJSON_TO_IFC).parse_iso_date,
}

PLUS_TWO = timezone(timedelta(hours=2))


class ParseIsoDate(unittest.TestCase):

    def test_accepted(self):
        cases = {
            # CityGML core:creationDate is xs:date: no time means midnight, no zone UTC.
            "2026-03-27": datetime(2026, 3, 27, tzinfo=timezone.utc),
            "2026-03-27Z": datetime(2026, 3, 27, tzinfo=timezone.utc),
            "2026-03-27+02:00": datetime(2026, 3, 27, tzinfo=PLUS_TWO),
            " 2026-03-27 ": datetime(2026, 3, 27, tzinfo=timezone.utc),
            # Detaljplan versionGiltigFran: 7 fractional digits, dropped.
            "2026-08-17T14:22:22.5344983+02:00": datetime(2026, 8, 17, 14, 22, 22, tzinfo=PLUS_TWO),
            "2026-08-17T14:22:22Z": datetime(2026, 8, 17, 14, 22, 22, tzinfo=timezone.utc),
            "2026-08-17T14:22:22": datetime(2026, 8, 17, 14, 22, 22, tzinfo=timezone.utc),
            "2026-08-17T14:22:22-05:30": datetime(2026, 8, 17, 14, 22, 22,
                                                  tzinfo=timezone(-timedelta(hours=5, minutes=30))),
        }
        for name, parse in COPIES.items():
            for text, expected in cases.items():
                with self.subTest(copy=name, text=text):
                    got = parse(text)
                    self.assertEqual(got, expected)
                    self.assertEqual(got.utcoffset(), expected.utcoffset())

    def test_refused(self):
        cases = ["", "2026", "2026-3-27", "27/03/2026", "2026-13-01", "2026-02-30",
                 "2026-08-17T14:22", "2026-08-17T25:00:00", "2026-08-17 14:22:22",
                 "2026-08-17T14:22:22+2", "2026-08-17T14:22:22+24:00", "yesterday"]
        for name, parse in COPIES.items():
            for text in cases:
                with self.subTest(copy=name, text=text):
                    with self.assertRaises(ValueError):
                        parse(text)


if __name__ == "__main__":
    unittest.main()
