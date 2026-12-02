"""Tests for permanent and temporary Antarctic research bases."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import antarctic_bases
import cities


class AntarcticBasesTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.data = Path(directory)
        self.enterContext(patch.object(antarctic_bases, "COMNAP_CSV_PATH", self.data / "comnap.csv"))
        self.enterContext(patch.object(antarctic_bases, "LEGACY_COMNAP_CSV", self.data / "legacy.csv"))
        self.enterContext(patch.object(antarctic_bases, "CUSTOM_BASES_CSV", self.data / "custom.csv"))
        self.enterContext(patch.object(cities, "CITIES_CSV_PATH", self.data / "missing_cities.csv"))
        self.enterContext(patch.object(cities, "_index", None))
        self.enterContext(patch.object(cities, "_index_key", None))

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

    def test_download_schema_and_city_index_reload(self):
        self.assertIn("AQ-MCM", cities.load_city_index()["id"])
        antarctic_bases.COMNAP_CSV_PATH.write_text(
            'Record ID#,English Name,Official Name,Operator (primary),Seasonality,Status,Latitude (DD),Longitude (DD),Peak Population\n'
            '1,McMurdo,McMurdo Station,United States,Year-Round,Open,-77.85,166.7,"1,200"\n'
            '90,Halley,Halley VI,United Kingdom,Seasonal,Open,-75.57,-25.47,45\n'
            '99,Closed,Closed,United States,Seasonal,Temporarily Closed,-80,-120,0\n',
            encoding="utf-8",
        )
        permanent, seasonal = antarctic_bases.load_bases()
        self.assertEqual((permanent["country"], permanent["population"], permanent["base_type"]), ("US", 1200, "permanent"))
        self.assertEqual((seasonal["country"], seasonal["base_type"]), ("GB", "temporary"))
        index = cities.load_city_index()
        self.assertEqual(index["id"].tolist(), ["COMNAP-1", "COMNAP-90"])
        self.assertIs(cities.load_city_index(), index)
        antarctic_bases.COMNAP_CSV_PATH.unlink()
        self.assertIn("AQ-MCM", cities.load_city_index()["id"])

    def test_bad_override_row_does_not_discard_valid_stations(self):
        antarctic_bases.CUSTOM_BASES_CSV.write_text(
            "name;lat;lon;population;base_type\nInvalid;nan;0;50;permanent\nLocal;-75;20;bad;temporary\n",
            encoding="utf-8",
        )
        base, = antarctic_bases.load_bases()
        self.assertEqual((base["name"], base["population"], base["base_type"]), ("Local", 25, "temporary"))

    def test_render_cities_filters_bases_independently_of_population(self):
        antarctic_bases.CUSTOM_BASES_CSV.write_text(
            "name,lat,lon,population,base_type\nSmall,-70,-40,30,permanent\nLarge,-80,40,1200,temporary\n",
            encoding="utf-8",
        )
        with patch.object(cities.core, "load_geometries", return_value={"ATA": {"name": "Antarctica"}}), \
             patch.dict(cities.core.PROJECTIONS, {"test": {"func": lambda x, y: (x, y)}}):
            rgb = (180, 210, 230)
            img = Image.new("RGB", (360, 180), rgb)
            view = {"projection": "test", "width": 360, "height": 180, "center": 0, "scale": 1.0,
                    "win_xmin": -180.0, "win_ymin": -90.0}
            debug = {"view": view, "country_rgb": {"ATA": rgb}}

            def render(mode):
                return cities.render_cities(img, debug, {
                    "min_population": 1000, "antarctic_bases": mode, "labels": False,
                })[1]

            rep = render("all")
            self.assertEqual({c["name"] for c in rep["cities"]}, {"Large", "Small"})
            self.assertEqual([c["name"] for c in render("permanent")["cities"]], ["Small"])
            self.assertEqual(render("none")["cities"], [])
            self.assertFalse(rep["geonames_available"])
            antarctica = next(c for c in rep["continents"] if c["code"] == "an")
            self.assertEqual([b["count"] for b in antarctica["classes"]],
                             [0] * (rep["settings"]["classes"] - 1) + [2])
            for c in rep["cities"]:
                self.assertEqual(c["continent"], "an")
                self.assertEqual(c["class"], rep["settings"]["classes"])


if __name__ == "__main__":
    unittest.main()
