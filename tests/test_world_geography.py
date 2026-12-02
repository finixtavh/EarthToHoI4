"""Geographic regressions, independent of optional downloads and a game install."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import core
import hoi4mod
import marine
import provinces
import strategic
import terrain


def view_at(lon, lat, width=1, height=1, degrees_per_pixel=.1, center=0):
    sc = 1 / (core._KM_PER_DEG * degrees_per_pixel)
    x, y = core.PROJECTIONS["equirectangular"]["func"](core._relative_lon(lon, center), np.asarray(lat))
    return dict(projection="equirectangular", center=center, scale=sc, width=width, height=height,
                win_xmin=x-width/(2*sc), win_ymin=y-height/(2*sc))


class GeographyTests(unittest.TestCase):
    def test_named_waters_including_wrap_and_southern_ocean(self):
        for x, y, name in [(5, 56, "North Sea"), (-90, 25, "Gulf of Mexico"),
                           (135, 20, "Philippine Sea"), (-45, -75, "Weddell Sea"),
                           (179.9, 25, "North Pacific Ocean"), (-179.9, 25, "North Pacific Ocean")]:
            for center in [0, 90]:
                ids = marine.zones(view_at(x, y, center=center))
                self.assertEqual(marine.atlas()[1][ids.item()], name)

    def test_real_sea_boundary_and_export_name(self):
        # North/South Atlantic meet at the equator. No land or EEZ needed.
        view = view_at(-30, 0, width=50, height=50)
        sea = np.ones((50, 50), bool)
        ids = marine.zones(view)
        labels, _, groups, names, _ = provinces._make_sea(sea, None, provinces.normalize_settings({}), view=view)
        for pid in np.unique(labels):
            original = np.unique(ids[labels == pid])
            self.assertEqual(len(original), 1)
            self.assertEqual(names[groups[pid]], marine.atlas()[1][original.item()])
        found = marine.region_names(view, labels, np.arange(len(groups)), np.ones(len(groups), bool), len(groups)-1)
        self.assertEqual(set(found[1:]), {"North Atlantic Ocean", "South Atlantic Ocean"})
        regions = [{"id": 1, "kind": "sea", "provinces": [1], "marine_name": found[1]}]
        hoi4mod.name_regions(regions, {1: {"owner": "BRA", "name": "Island"}}, SimpleNamespace(n=2, area=[0, 100]))
        self.assertIn(regions[0]["name"], found[1:])
        self.assertIn(regions[0]["name"], strategic.localisation(regions))

    def test_ocean_sectors_share_a_label_but_keep_distinct_export_ids(self):
        water_names = ["", "South Pacific Ocean", "South Pacific Ocean", "North Sea", "North Sea"]
        regions = [{"id": i, "kind": "sea", "provinces": [i]} for i in range(1, len(water_names))]
        strategic._name_regions(regions, {}, None, {i: i for i in range(1, len(water_names))}, None, water_names)
        expected = ["South Pacific Ocean", "South Pacific Ocean", "North Sea", "North Sea 2"]
        self.assertEqual([g["name"] for g in regions], expected)
        hoi4mod.name_regions(regions, {}, SimpleNamespace(n=len(water_names)))
        self.assertEqual([g["name"] for g in regions], expected)
        loc = strategic.localisation(regions)
        for i in (1, 2):
            self.assertIn(f'STRATEGICREGION_{i}:0 "South Pacific Ocean"', loc)
            self.assertIn(f'id={i}\n', strategic.region_file(regions[i - 1]))

    def test_polar_cap_fill_at_rotated_meridians(self):
        # GADM-style artificial bottom edge, including exactly half a turn.
        ring = np.array([[-100, -75], [0, -75], [100, -75], [180, -75], [180, -90],
                         [4.506813, -90], [5.68434e-14, -90], [-180, -90], [-180, -75], [-100, -75]])
        for center in (0, 5, -45, 160, 180):
            xy, _, _, wraps, _ = core._project_rings([(False, ring)], lambda x, y: (x, y), center)
            parts = [xy[0][1]] + [p for _, _, p in wraps]
            pixels = np.zeros((180, 360), bool)
            core._scanline_fill(pixels, [(p - [-180, 90]) * [1, -1] for p in parts], True)
            self.assertTrue(pixels[-15:].all(), center)
            self.assertFalse(pixels[:-15].any(), center)

    def test_small_playable_state_survives_province_cleanup(self):
        P = np.ones((6, 10), np.int32)
        P[:4, :4] = 2
        provinces._merge_tiny(P, [0, 0, 0], [0, 1, 2], lambda _: "same country", 20)
        self.assertEqual(np.count_nonzero(P == 2), 16)
        provinces._merge_tiny(P, [0, 0, 0], [0, 1, 1], lambda _: "same country", 20)
        self.assertFalse((P == 2).any())

    def test_polar_landcover_gap_is_ice_not_borrowed_vegetation(self):
        view = view_at(20, -80, width=24, height=20)
        image = Image.new("RGB", (24, 20), (128, 128, 128))
        image.paste(tuple(core.BACKGROUND_COLOR), (0, 0, 2, 20))
        out, report, raw = terrain.render_terrain(image, {"view": view}, np.zeros((20, 24)))
        self.assertEqual(report["antarctic_ice_fallback_px"], 22 * 20)
        self.assertTrue(np.all(np.asarray(out)[:, 2:] == terrain.SNOW_PLAINS))
        self.assertTrue(np.all(np.asarray(out)[:, :2] == terrain.OCEAN))
        self.assertTrue(np.all(np.asarray(raw) == 255))  # inferred ice isn't a Copernicus observation
