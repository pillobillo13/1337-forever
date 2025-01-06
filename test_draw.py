"""Run: python -m unittest test_draw  (needs git on PATH for the last test)."""
import datetime as dt
import subprocess
import tempfile
import unittest
from pathlib import Path

import draw


class Layout(unittest.TestCase):
    def test_glyphs_are_rectangular(self):
        for ch, g in draw.FONT.items():
            self.assertEqual(len(g), draw.GLYPH_HEIGHT, ch)
            self.assertEqual(len({len(r) for r in g}), 1, ch)

    def test_grid_2025(self):
        self.assertEqual(draw.grid_start(2025), dt.date(2024, 12, 29))  # a Sunday
        self.assertEqual(draw.grid_columns(2025), 53)

    def test_default_text_fits_2025_on_weekdays(self):
        dates = draw.pixels("1337 FOREVER", 2025)
        self.assertTrue(dates)
        self.assertTrue(all(d.year == 2025 for d in dates))
        self.assertTrue(all(d.weekday() < 5 for d in dates))  # row 1..5 = Mon..Fri
        self.assertEqual(len(dates), len(set(dates)))

    def test_every_drawing_fits_its_year(self):
        drawings = draw.load_drawings(Path(draw.__file__).with_name("drawings.txt"))
        self.assertTrue(drawings)
        for year, text, col in drawings:
            dates = draw.pixels(text, year, start_col=col)
            self.assertTrue(all(d.year == year for d in dates), (year, text))

    def test_drawings_file_pins_a_column(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, "drawings.txt")
            f.write_text("2026@3 1337 FOREVER\n2025 HI\n", encoding="utf-8")
            self.assertEqual(draw.load_drawings(f), [(2025, "HI", None), (2026, "1337 FOREVER", 3)])
            f.write_text("2026@x HI\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                draw.load_drawings(f)

    def test_2026_drawing_covers_the_joined_day(self):
        # The account's "joined GitHub" contribution (2026-07-09) would otherwise be a stray dot.
        drawings = draw.load_drawings(Path(draw.__file__).with_name("drawings.txt"))
        year, text, col = next(d for d in drawings if d[0] == 2026)
        self.assertIn(dt.date(2026, 7, 9), draw.pixels(text, year, start_col=col))

    def test_drawings_file_rejects_duplicate_years(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp, "drawings.txt")
            f.write_text("2024 A\n2024 B\n", encoding="utf-8")
            with self.assertRaises(SystemExit):
                draw.load_drawings(f)

    def test_current_year_text_moves_left_of_today(self):
        today = dt.date(2026, 12, 3)
        dates = draw.pixels("1337 FOREVER", 2026, today=today)
        self.assertLessEqual(max(dates), today)
        self.assertTrue(all(d.year == 2026 for d in dates))
        # centred it would end on Fri 4 Dec 2026; moved one week left it ends on 27 Nov
        self.assertEqual(max(dates), dt.date(2026, 11, 27))

    def test_explicit_column_in_future_is_refused(self):
        with self.assertRaises(SystemExit):
            draw.pixels("1337 FOREVER", 2026, start_col=6, today=dt.date(2026, 12, 3))

    def test_too_long_text_is_refused(self):
        with self.assertRaises(SystemExit):
            draw.pixels("THIS IS FAR TOO LONG TEXT", 2025)


class History(unittest.TestCase):
    def test_push_batches_stay_under_githubs_1000_limit(self):
        for total in (1, 499, 500, 501, 1000, 2860):
            stops = draw.batch_stops(total)
            self.assertEqual(stops[-1], total - 1)
            sizes = [b - a for a, b in zip([-1] + stops, stops)]
            self.assertTrue(all(0 < s <= draw.PUSH_BATCH < 1000 for s in sizes), (total, sizes))
        self.assertEqual(len(draw.batch_stops(2860)), 6)

    def test_fast_import_builds_expected_commits(self):
        dates = draw.pixels("13", 2025)
        stream = draw.fast_import_stream(dates, 3, "t", "t@example.invalid", {"README.md": b"hi\n"})
        with tempfile.TemporaryDirectory() as tmp:
            run = lambda *a, **k: subprocess.run(["git", *a], cwd=tmp, check=True,
                                                  capture_output=True, **k)
            run("init", "-q", "-b", "main")
            run("fast-import", "--quiet", input=stream)
            count = int(run("rev-list", "--count", "main").stdout)
            self.assertEqual(count, len(dates) * 3)
            # --date=short prints each commit's own timezone, which is +0000 here
            days = run("log", "--format=%ad", "--date=short", "main").stdout.decode().split()
            self.assertEqual(sorted(set(days)), [d.isoformat() for d in dates])
            self.assertIn(b"README.md", run("ls-tree", "--name-only", "main").stdout)


if __name__ == "__main__":
    unittest.main()
