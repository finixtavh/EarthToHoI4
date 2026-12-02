"""Rebuild the bundled 0.05 degree atlas. Usage: python tools/build_marine_atlas.py ZIP

Public domain, Natural Earth 1:10m marine areas v5.1.0:
https://naturalearth.s3.amazonaws.com/10m_physical/ne_10m_geography_marine_polys.zip
"""
import sys
from pathlib import Path

import numpy as np
import shapefile
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import core


def xyz(rows, cols, step):
    lat = np.deg2rad(90 - (rows + .5) * step)
    lon = np.deg2rad((cols + .5) * step - 180)
    return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))


def build(path):
    atlas = np.zeros((3600, 7200), np.uint16)
    names = ["Map-edge waters"]
    features = []
    for feature in shapefile.Reader(str(path)).iterShapeRecords():
        rec, shape = feature.record, feature.shape
        if not rec["name"] or rec["featurecla"] in ("reef", "river"):
            continue
        ocean = rec["featurecla"] == "ocean"
        name = rec["name"].title() if ocean else rec["name_en"] or rec["name"]
        rings = np.split(np.array(shape.points), shape.parts[1:])
        area = abs(sum(np.sum(r[:-1, 0]*r[1:, 1] - r[1:, 0]*r[:-1, 1]) for r in rings))
        features.append((ocean, area, name, rings))
    # Broadest polygons first: a named gulf wins over its enclosing sea.
    for ocean, _, name, rings in sorted(features, key=lambda f: f[:2], reverse=True):
        if name not in names:
            names.append(name)
        pixels = [(r - [-180, 90]) * [20, -20] for r in rings]
        core._scanline_fill(atlas, pixels, names.index(name))

    # The outlines are cartographic, not a complete water mask. Nearshore
    # gaps get the nearest mapped water; farther inland (flooded maps) use
    # the nearest ocean basin. Spherical distances wrap at the antimeridian.
    coarse = atlas[2::5, 2::5].copy()
    ry, rx = np.nonzero(coarse == 0)
    points = xyz(ry, rx, .25)
    oy, ox = np.nonzero(np.isin(coarse, [names.index(f[2]) for f in features if f[0]]))
    _, oi = cKDTree(xyz(oy, ox, .25)).query(points)
    ny, nx = np.nonzero(coarse)
    d, ni = cKDTree(xyz(ny, nx, .25)).query(points)
    coarse[ry, rx] = np.where(d < np.deg2rad(1), coarse[ny[ni], nx[ni]], coarse[oy[oi], ox[oi]])
    for y, row in enumerate(atlas):
        missing = row == 0
        row[missing] = coarse[y // 5, np.flatnonzero(missing) // 5]
    np.savez_compressed(ROOT / "src/marine_atlas.npz", grid=atlas, names=np.array(names))


if __name__ == "__main__":
    build(sys.argv[1])
