"""Antarctic claim geography and its dedicated strategic regions."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import antarctica
import core
import hoi4mod
import strategic
import states


class AntarcticClaimTests(unittest.TestCase):
    def test_sectors_include_terra_nullius_peter_i_and_both_sides_of_ross(self):
        # Unclaimed, Norwegian island, Norway, both Australian sectors,
        # France, then the Ross Dependency on both sides of the date line.
        lon = [-125, -90.58, 10, 120, 150, 140, 175, -170]
        lat = [-80, -68.85, -80, -80, -80, -80, -80, -80]
        tags = [antarctica.SECTORS[i - 1].tag for i in antarctica.claim_ids(lon, lat)]
        self.assertEqual(tags, ["TNL", "NOR", "NOR", "AUS", "AUS", "FRA", "NZL", "NZL"])
        self.assertEqual(antarctica.claim_ids(-60, -59), 0)

    def test_disputed_land_at_year_round_stations_uses_the_operator(self):
        stations = [(-58.9626, -62.2002), (-56.9981, -63.3970), (-68.1249, -67.5695)]
        lon, lat = zip(*stations)
        tags = [antarctica.SECTORS[i - 1].tag for i in antarctica.claim_ids(lon, lat)]
        self.assertEqual(tags, ["CHL", "ARG", "GBR"])

    def test_only_existing_antarctic_land_is_painted(self):
        # A 3 x 2 crop of western Antarctica, entirely inside Marie Byrd Land.
        scale = 1 / core._KM_PER_DEG
        view = {"projection": "equirectangular", "center": 0, "win_xmin": -121 / scale,
                "win_ymin": -81 / scale, "height": 2, "width": 3, "scale": scale}
        colors = {s.tag: (10 + i, 20, 30) for i, s in enumerate(antarctica.SECTORS)}
        colors["ATA"] = (201, 202, 203)
        canvas = np.full((2, 3, 3), 90, np.uint8)
        canvas[1, 0] = colors["ATA"]
        labels = antarctica.paint_claims(canvas, view, colors)
        self.assertEqual(labels[1, 0], antarctica.INDEX["TNL"])
        self.assertEqual(np.count_nonzero(labels), 1)
        self.assertEqual(tuple(canvas[1, 0]), colors["TNL"])
        self.assertTrue((canvas[0] == 90).all())

    def test_claim_split_only_when_projected_centre_is_outside(self):
        mask = np.zeros((8, 30), bool)
        mask[:, :5] = True
        self.assertEqual(len(antarctica.state_parts(mask)), 1)
        mask[:, -5:] = True
        parts = antarctica.state_parts(mask)
        self.assertEqual(sorted(len(y) for y, _ in parts), [40, 40])

    def test_states_keep_claim_owners_and_do_not_copy_homeland_populations(self):
        size = (30, 10)
        img = Image.new("RGB", size)
        claim_ids = np.zeros(size[::-1], dtype=np.uint8)
        tags = ("CHL", "ARG", "TNL")
        rgb = {tag: (50 + i * 50, 50, 150) for i, tag in enumerate(tags)}
        for i, tag in enumerate(tags):
            img.paste(rgb[tag], (i * 10, 0, (i + 1) * 10, 10))
            claim_ids[:, i * 10:(i + 1) * 10] = antarctica.INDEX[tag]
        debug = {"view": {"projection": "equirectangular", "width": 30, "height": 10},
                 "country_rgb": rgb, "antarctic_claim_ids": claim_ids}
        geoms = {"CHL": {"name": "Chile"}, "ARG": {"name": "Argentina"}}
        with (patch.object(core, "load_geometries", return_value=geoms),
              patch.object(states, "_state_populations", return_value=np.array([0., 15., 10., 0.])),
              patch("population.available", return_value=True),
              patch("population.population_of", side_effect=AssertionError("used national population for a claim"))):
            _, report = states.render_states(img, debug)
        self.assertEqual({s["tag"]: s["population"] for s in report["states"]}, {"CHL": 10, "ARG": 15, "TNL": 0})
        self.assertEqual([c["name"] for c in report["countries"] if c["tag"] == "TNL"], ["Terra Nullius"])
        self.assertEqual(len(np.unique(report["_labels"])), 3)

    def test_claim_regions_do_not_merge_regardless_of_country_setting(self):
        rgb = [(151, 22, 31), (33, 180, 22), (30, 100, 170), (40, 50, 150)]
        image = Image.new("RGB", (24, 8))
        keys = [("CHL", "Chilean Antarctic Territory"), ("ARG", "Argentine Antarctica"),
                ("TNL", "Marie Byrd Land")]
        definition = ["0;0;0;0;land;false;unknown;0"]
        rows = ["province;type;state;state_gadm;state_name;country"]
        for i, color in enumerate(rgb, 1):
            image.paste(color, (6 * (i - 1), 0, 6 * i, 8))
            definition.append(f"{i};{';'.join(map(str, color))};"
                              + ("land;false;plains;8" if i < 4 else "sea;false;ocean;0"))
            if i < 4:
                tag, name = keys[i - 1]
                rows.append(f"{i};land;{i};ATA-CLAIM-{tag}-1;{name};{tag}")
            else:
                rows.append("4;sea;;;;")
        regions, report, _, _ = strategic.build_regions(image, "\n".join(definition), "\n".join(rows),
                                                        {"by_country": 0, "mode": "random"})
        self.assertEqual(set(report["antarctic_claims"]), {"CHL", "ARG", "TNL"})
        self.assertEqual({g["name"] for g in regions if g["kind"] == "land"}, {name for _, name in keys})
        self.assertTrue(all(len(g["provinces"]) == 1 for g in regions))
        self.assertTrue(report["check"]["ok"], report["check"])
        tag, vanilla = hoi4mod.assign_tags(["TNL"], None)["TNL"]
        self.assertEqual((tag, vanilla), ("TNL", None))
        with tempfile.TemporaryDirectory() as tmp:
            hoi4mod.write_localisation(Path(tmp), [], {}, regions,
                                       {"TNL": {"tag": tag, "name": antarctica.TERRA_NAME}}, None)
            loc = Path(tmp) / "localisation/english/map_tool_countries_l_english.yml"
            self.assertIn('TNL:0 "Terra Nullius"', loc.read_text(encoding="utf-8-sig"))
