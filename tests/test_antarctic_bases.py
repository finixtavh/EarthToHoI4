"""Tests for permanent and temporary Antarctic research bases."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import antarctic_bases
import cities


class AntarcticBasesTests(unittest.TestCase):
    def test_builtin_catalogue_has_permanent_and_temporary_with_small_populations(self):
        all_bases = antarctic_bases.load_bases("all")
        perm_bases = antarctic_bases.load_bases("permanent")
        none_bases = antarctic_bases.load_bases("none")
        self.assertGreaterEqual(len(all_bases), 80)
        self.assertGreater(len(perm_bases), 30)
        self.assertLess(len(perm_bases), len(all_bases))
        self.assertEqual(none_bases, [])
        for b in all_bases:
            self.assertEqual(b["continent"], "an")
            self.assertIn(b["base_type"], ("permanent", "temporary"))
            self.assertGreaterEqual(b["population"], 10)
            self.assertLessEqual(b["population"], 1000)

    def test_render_cities_includes_bases_below_min_population_as_lowest_class(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_csv = Path(tmp) / "missing_cities.csv"
            with patch.object(cities, "CITIES_CSV_PATH", fake_csv), \
                 patch.object(cities, "_index", None), \
                 patch.object(cities.core, "load_geometries", return_value={"ATA": {"name": "Antarctica"}}), \
                 patch.dict(cities.core.PROJECTIONS, {"test": {"func": lambda x, y: (x, y)}}):
                rgb = (180, 210, 230)
                img = Image.new("RGB", (360, 180), rgb)
                view = {"projection": "test", "width": 360, "height": 180, "center": 0, "scale": 1.0,
                        "win_xmin": -180.0, "win_ymin": -90.0}
                debug = {"view": view, "country_rgb": {"ATA": rgb}}
                _, rep_all = cities.render_cities(img, debug, {"min_population": 1000, "antarctic_bases": "all", "labels": False})
                _, rep_perm = cities.render_cities(img, debug, {"min_population": 1000, "antarctic_bases": "permanent", "labels": False})
                _, rep_none = cities.render_cities(img, debug, {"min_population": 1000, "antarctic_bases": "none", "labels": False})

                self.assertGreater(len(rep_all["cities"]), len(rep_perm["cities"]))
                self.assertEqual(len(rep_none["cities"]), 0)
                for c in rep_all["cities"]:
                    self.assertEqual(c["continent"], "an")
                    self.assertEqual(c["class"], rep_all["settings"]["classes"])
                    self.assertIn(c["base_type"], ("permanent", "temporary"))


if __name__ == "__main__":
    unittest.main()
