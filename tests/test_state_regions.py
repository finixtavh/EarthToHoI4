"""Regression tests for small states at world-map scale."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import app
import states
import strategic


class StateRegionTests(unittest.TestCase):
    def test_auto_keeps_adm1_below_the_country_merge_size(self):
        country = "CHL"
        rgb = (50, 70, 90)
        index = {"by_tag": {country: np.arange(2)}, "cx": np.array([1, 2]), "cy": np.array([1, 2]),
                 "type": np.array(["Region", "Region"])}

        def choose(size, settings=None):
            view = {"projection": "test", "width": size, "height": size, "center": 0, "scale": 1,
                    "win_xmin": 0, "win_ymin": 0}
            return states.choose_levels(Image.new("RGB", (size, size), rgb),
                                        {"view": view, "country_rgb": {country: rgb}}, settings)["chosen"][country]

        with (patch.dict(states.core.PROJECTIONS, {"test": {"func": lambda x, y: (x, y)}}),
              patch.object(states.core, "load_geometries", return_value={country: {"name": "Chile"}}),
              patch.object(states, "level_index", side_effect=lambda lv: index if lv == 1 else None),
              patch.object(states.gadm_names, "field_for", return_value="NAME_1")):
            self.assertEqual(choose(20), 1)
            self.assertEqual(choose(4), 0)
            self.assertEqual(choose(20, {"levels": "CHL:0"}), 0)

    def test_automatic_merges_cannot_swallow_substantial_regions(self):
        rows = [
            None,
            {"tag": "CHL", "gid": "CHL.1.1_1", "level": 2},  # two districts of the same region
            {"tag": "CHL", "gid": "CHL.1.2_1", "level": 2},
            {"tag": "CHL", "gid": "CHL.2_1", "level": 1},    # a tiny, dense intervening region
            {"tag": "CHL", "gid": "CHL.3_1", "level": 1},
        ]
        labels = np.repeat(np.arange(1, 5), [25, 25, 5, 60]).reshape(1, -1)
        counts = np.bincount(labels.ravel(), minlength=len(rows))
        pops = np.array([0., 20., 40., 10_000., 50.])
        anchors = states._admin1_anchors(rows, counts, states.normalize_settings({}))
        self.assertEqual(anchors, [None, ("CHL", "CHL.1"), ("CHL", "CHL.1"), None, ("CHL", "CHL.3")])
        final, _, _ = states._merge_small_states(labels, rows, counts, pops, 2_000, admin1=anchors)
        self.assertEqual(final[1], final[2])
        self.assertNotEqual(final[2], final[4])
        self.assertIn(final[3], (final[2], final[4]))  # the tiny region cannot rename its host

        override = states.normalize_settings({"country_merge": "CHL:1"})
        anchors = states._admin1_anchors(rows, counts, override)
        final, _, _ = states._merge_small_states(labels, rows, counts, None, 2_000, admin1=anchors)
        self.assertEqual(len(set(final[1:])), 1)

    def test_crop_with_both_region_centres_outside(self):
        country = "TEST"
        rgb = (50, 70, 90)
        view = dict(projection="test", width=20, height=20, center=0, scale=1, win_xmin=0, win_ymin=0)
        idx = {"by_tag": {country: np.arange(2)}, "cx": np.array([-40, 55]), "cy": np.array([10, 10]),
               "type": np.array(["Region", "Region"])}
        def record(_idx, i):
            left, right = [(-90, 10), (10, 100)][i]
            return [(False, np.array([[left, 0], [left, 20], [right, 20], [right, 0], [left, 0]]))]
        with (patch.dict(states.core.PROJECTIONS, {"test": {"func": lambda x, y: (x, y)}}),
              patch.object(states.core, "load_geometries", return_value={country: {"name": country}}),
              patch.object(states, "level_index", side_effect=lambda lv: idx if lv == 1 else None),
              patch.object(states, "_record_rings", side_effect=record),
              patch.object(states.gadm_names, "field_for", return_value="NAME_1")):
            result = states.choose_levels(Image.new("RGB", (20, 20), rgb), {"view": view, "country_rgb": {country: rgb}})
            self.assertEqual(result["chosen"][country], 1)
            self.assertEqual(result["countries"][0]["candidates"][1]["n"], 2)

    def test_combined_requests_keep_state_and_province_settings_separate(self):
        query = ("/?density_factor=3&country_factors=CHL:2"
                 "&st_density_factor=5&st_country_factors=CHL:0.5")
        with app.app.test_request_context(query):
            self.assertEqual(app._state_settings_from_args()["density_factor"], 5)
            self.assertEqual(app._state_settings_from_args()["country_factors"], {"CHL": .5})
        with app.app.test_request_context("/?density_factor=3&country_factors=CHL:2"):
            self.assertEqual(app._state_settings_from_args()["density_factor"], 3)
            self.assertEqual(app._state_settings_from_args()["country_factors"], {"CHL": 2.})

    def test_land_regions_stay_inside_borders_below_the_size_target(self):
        image = Image.new("RGB", (80, 20))
        for i in range(4):
            image.paste((40 + i, 60, 90), (i * 20, 0, (i + 1) * 20, 20))
        definition = ["0;0;0;0;land;false;unknown;0"]
        mapping = ["province;type;state;state_name;country"]
        for i, country in enumerate(("CHL", "CHL", "ARG", "ARG"), start=1):
            definition.append(f"{i};{39 + i};60;90;land;false;plains;1")
            mapping.append(f"{i};land;{i};State {i};{country}")
        for by_country in (1, 0):
            settings = {"land_min": 1000, "land_max": 5000, "island_px": 0, "by_country": by_country}
            regions, report, _, _ = strategic.build_regions(image, "\n".join(definition), "\n".join(mapping), settings)
            self.assertTrue(report["check"]["ok"], report["check"])
            self.assertEqual(any(len(g["countries"]) > 1 for g in regions), not by_country)


def _fractioned_fixture(prov_px, unit_px, kinds):
    """A _Regions plus the arrays `_repair_fractioned` needs, from a tiny map."""
    h, w = prov_px.shape
    nu = max(kinds) + 1
    upx = np.bincount(unit_px.ravel(), minlength=nu).astype(float)
    ys, xs = np.mgrid[0:h, 0:w]
    usy = np.bincount(unit_px.ravel(), weights=ys.ravel(), minlength=nu)
    usx = np.bincount(unit_px.ravel(), weights=xs.ravel(), minlength=nu)
    pids = sorted(set(prov_px.ravel().tolist()) - {0})
    uprov = {u: [] for u in range(nu)}
    upn = np.zeros(nu)
    upcy = np.zeros(nu)
    upcx = np.zeros(nu)
    for p in pids:
        yy, xx = np.nonzero(prov_px == p)
        u = int(unit_px[yy[0], xx[0]])
        uprov[u].append(p)
        upn[u] += 1
        upcy[u] += yy.mean()
        upcx[u] += xx.mean()
    unit = np.full(max(pids) + 1, -1, dtype=np.int64)
    for u, ps in uprov.items():
        for p in ps:
            unit[p] = u
    pnbr = {}
    for a, b in ((prov_px[:, :-1], prov_px[:, 1:]), (prov_px[:-1, :], prov_px[1:, :])):
        m = a != b
        for x, y in zip(a[m].tolist(), b[m].tolist()):
            if x and y:
                pnbr.setdefault(x, set()).add(y)
                pnbr.setdefault(y, set()).add(x)
    unbr = [dict() for _ in range(nu)]
    for a, b in ((unit_px[:, :-1], unit_px[:, 1:]), (unit_px[:-1, :], unit_px[1:, :])):
        m = a != b
        for x, y in zip(a[m].tolist(), b[m].tolist()):
            unbr[x][y] = unbr[x].get(y, 0) + 1
            unbr[y][x] = unbr[y].get(x, 0) + 1
    R = strategic._Regions(unit_px, upx, usy, usx, upcy, upcx, upn,
                           [{} for _ in range(nu)], unbr)
    R.wt = upx.copy()
    R.unit_px, R.unit_sy, R.unit_sx = upx, usy, usx
    R.unit_pcy, R.unit_pcx, R.unit_pn = upcy, upcx, upn.astype(float)
    R.unit_country = [{} for _ in range(nu)]
    R.unit_nbr = [dict(d) for d in unbr]
    R.unit_wt = upx.copy()
    R.unit_link = lambda a, b: True
    ukind = np.array([kinds[u] for u in range(nu)], dtype=np.int8)

    def is_sea(r):
        sea = sum(R.unit_px[u] for u in R.units[r] if ukind[u] == strategic.SEA)
        return 2 * sea > R.px[r]

    return R, uprov, unit, ukind, pnbr, is_sea


class FractionedRegionTests(unittest.TestCase):
    def test_sea_region_gives_split_island_state_to_a_neighbour(self):
        # S has two provinces; W1 touches only one, the other is cut off by
        # W2, a separate sea region that touches both. Moving S there whole
        # fixes the region without splitting the state.
        unit_px = np.full((5, 5), 2)
        prov = np.full((5, 5), 4)
        for (y, x), p, u in (((1, 1), 1, 0), ((3, 3), 2, 0),
                             ((2, 0), 3, 1), ((2, 1), 3, 1),
                             ((3, 0), 3, 1), ((3, 1), 3, 1)):
            prov[y, x] = p
            unit_px[y, x] = u
        R, uprov, unit, ukind, pnbr, is_sea = _fractioned_fixture(
            prov, unit_px, {0: strategic.LAND, 1: strategic.SEA, 2: strategic.SEA})
        R.merge(0, 1)  # S + W1: the state's second province is detached
        provs = [p for u in R.units[0] for p in uprov[u]]
        self.assertTrue(is_sea(0))
        self.assertEqual(len(strategic._province_pieces(provs, pnbr)), 2)
        moved, split, left = strategic._repair_fractioned(R, uprov, unit, ukind, pnbr, is_sea)
        self.assertEqual(left, [])
        self.assertEqual(moved, 1)
        self.assertEqual(R.units[0], [1])   # W1 left alone
        self.assertIn(0, R.units[2])        # S moved, whole, to W2

    def test_land_region_gives_its_sea_units_away(self):
        # A mainland state S with an island, plus two small sea pockets; the
        # island is cut off by another country's land, so S cannot move. The
        # sea leaves instead and the region stops being naval.
        prov = np.zeros((3, 13), dtype=np.int64)
        for x in range(7):
            prov[:, x] = 1 + x          # S mainland, one province per column
        prov[:, 7] = 9                  # W1
        prov[:, 8] = 10                 # W2
        prov[:, 9] = 11                 # L
        prov[:, 10:] = 8                # S island
        unit_px = np.zeros_like(prov)
        unit_px[:, :7] = 0
        unit_px[:, 7] = 1
        unit_px[:, 8] = 2
        unit_px[:, 9] = 3
        unit_px[:, 10:] = 0
        R, uprov, unit, ukind, pnbr, is_sea = _fractioned_fixture(
            prov, unit_px, {0: strategic.LAND, 1: strategic.SEA,
                            2: strategic.SEA, 3: strategic.LAND})
        R.merge(0, 1)
        R.merge(0, 2)  # S + both pockets: land region, island detached by L
        self.assertFalse(is_sea(0))
        self.assertEqual(len(strategic._province_pieces(
            [p for u in R.units[0] for p in uprov[u]], pnbr)), 2)
        moved, split, left = strategic._repair_fractioned(R, uprov, unit, ukind, pnbr, is_sea)
        self.assertEqual(left, [])
        self.assertEqual(moved, 2)
        self.assertFalse(any(ukind[u] == strategic.SEA for u in R.units[0]))
        self.assertEqual(R.units[0], [0])


if __name__ == "__main__":
    unittest.main()
