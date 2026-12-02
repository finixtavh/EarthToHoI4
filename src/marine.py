"""Offline marine names and basin IDs shared by province and region generation."""
from functools import lru_cache
from pathlib import Path

import numpy as np

import core


@lru_cache(maxsize=1)
def atlas():
    with np.load(Path(__file__).with_name("marine_atlas.npz"), allow_pickle=False) as data:
        return data["grid"], data["names"].tolist()


def bands(view):
    grid, _ = atlas()
    h, w = grid.shape
    for y0, y1, lon, lat, inside in core._view_lonlat_chunks(view, chunk_px=250_000):
        x = ((lon + 180) * (w / 360)).astype(np.int32) % w
        y = np.clip(((90 - lat) * (h / 180)).astype(np.int32), 0, h - 1)
        yield y0, y1, np.where(inside, grid[y, x], 0)


def zones(view):
    out = np.empty((view["height"], view["width"]), np.uint16)
    for y0, y1, ids in bands(view):
        out[y0:y1] = ids
    return out


def region_names(view, provinces, region_of, sea, count):
    """Vote by actual sea pixels, not a centroid that might lie on an island."""
    names = atlas()[1]
    width = len(names)
    votes = np.zeros((count + 1, width), dtype=np.int64)
    for y0, y1, ids in bands(view):
        p = provinces[y0:y1]
        m = sea[p] & (ids != 0)
        keys = region_of[p[m]] * width + ids[m]
        votes += np.bincount(keys, minlength=votes.size).reshape(votes.shape)
    return [names[i] for i in votes.argmax(axis=1)]
