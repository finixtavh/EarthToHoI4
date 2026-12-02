"""Optional Antarctic claim layout for the game, not a sovereignty map.

Sources: Antarctic Treaty Art. IV, Australian Antarctic Division's claims
overview, and COMNAP 2024 for the locations of year-round stations. The
sector boundaries and station tiebreaker work without any extra downloads.
"""
from collections import namedtuple

import numpy as np


TERRA_TAG = "TNL"
TERRA_NAME = "Terra Nullius"
TERRA_RGB = (149, 162, 178)
CLAIM_PREFIX = "ATA-CLAIM-"
TREATY_URL = "https://www.ats.aq/e/antarctictreaty.html"
CLAIMS_URL = "https://www.antarctica.gov.au/about-antarctica/law-and-treaty/history/antarctic-territorial-claims/"

Sector = namedtuple("Sector", "tag name limits")
# Half-open longitude intervals; the two Ross intervals meet at the date line.
SECTORS = (
    Sector("ARG", "Argentine Antarctica", ((-74, -25),)),
    Sector("CHL", "Chilean Antarctic Territory", ((-90, -53),)),
    Sector("GBR", "British Antarctic Territory", ((-80, -20),)),
    Sector("NOR", "Norwegian Antarctic Territory", ((-20, 44 + 38 / 60),)),
    Sector("AUS", "Australian Antarctic Territory", ((44 + 38 / 60, 136 + 11 / 60), (142 + 2 / 60, 160))),
    Sector("FRA", "Adélie Land", ((136 + 11 / 60, 142 + 2 / 60),)),
    Sector("NZL", "Ross Dependency", ((160, 180), (-180, -150))),
    Sector(TERRA_TAG, "Marie Byrd Land", ((-150, -90),)),
)
INDEX = {s.tag: i for i, s in enumerate(SECTORS, 1)}
SECTOR_BY_TAG = {s.tag: s for s in SECTORS}

# (longitude, latitude); year-round posts of the three overlapping claimants.
# Several coastal stations put each country's actual station sites on its own
# side wherever the raster can resolve them. The nearest post is only a game
# rule to resolve shared pixels; it does not imply control beyond the station.
OVERLAP_STATIONS = {
    "ARG": ((-44.7374, -60.7376), (-56.9981, -63.3970), (-56.6232, -64.2418),
            (-56.2307, -63.4783), (-58.6668, -62.2379), (-67.1029, -68.1303),
            (-34.6278, -77.8739)),
    "CHL": ((-58.9626, -62.2002), (-57.8998, -63.3210), (-59.6636, -62.4787)),
    "GBR": ((-68.1249, -67.5695),),  # Rothera; Halley VI is seasonal.
}


def claim_tag(gid):
    """A synthetic state belongs to this Antarctic sector (not its GADM ADM0)."""
    if isinstance(gid, str) and gid.startswith(CLAIM_PREFIX):
        tag = gid[len(CLAIM_PREFIX):].split("-", 1)[0]
        return tag if tag in INDEX else None
    return None


def claim_ids(lon, lat):
    """Sector IDs at lon/lat (0 outside the treaty area). Input land mask is separate."""
    lon, lat = np.broadcast_arrays(lon, lat)
    shape = lon.shape
    lon, lat = (lon.ravel() + 180) % 360 - 180, lat.ravel()
    south = lat <= -60
    labels = np.zeros(lon.shape, dtype=np.uint8)
    best = np.full(lon.shape, -np.inf)
    phi, lam = np.radians(lat), np.radians(lon)
    for s in SECTORS:
        inside = south & np.logical_or.reduce([(lo <= lon) & (lon < hi) for lo, hi in s.limits])
        if s.tag not in OVERLAP_STATIONS:
            labels[inside] = INDEX[s.tag]
            continue
        # Maximizing the spherical dot product minimizes great-circle distance.
        p, l = phi[inside], lam[inside]
        score = np.full(p.shape, -np.inf)
        for x, y in OVERLAP_STATIONS[s.tag]:
            sy, cy = np.sin(np.radians(y)), np.cos(np.radians(y))
            score = np.maximum(score, np.sin(p) * sy + np.cos(p) * cy * np.cos(l - np.radians(x)))
        keep = inside.copy()
        keep[inside] = score > best[inside]
        best[inside] = np.maximum(best[inside], score)
        labels[keep] = INDEX[s.tag]

    # Peter I Island, a separate Norwegian claim. The bounds are only used
    # on GADM Antarctic land, not to create land or claim the surrounding sea.
    peter = (lon >= -90.8) & (lon <= -90.35) & (lat >= -69.0) & (lat <= -68.7)
    labels[peter] = INDEX["NOR"]
    return labels.reshape(shape)


def paint_claims(canvas, view, colors):
    """Paint only existing Antarctic land and return its sector IDs."""
    import core

    mask = np.all(canvas == colors["ATA"], axis=2)
    first = np.flatnonzero(mask.any(axis=1))
    if not len(first):
        return None
    y0, y1 = int(first[0]), int(first[-1]) + 1
    subview = dict(view, height=y1 - y0, win_ymin=view["win_ymin"] + (view["height"] - y1) / view["scale"])
    labels = np.zeros(mask.shape, dtype=np.uint8)
    for a, b, lon, lat, inside in core._view_lonlat_chunks(subview, chunk_px=250_000):
        local = inside & mask[y0 + a:y0 + b]
        labels[y0 + a:y0 + b][local] = claim_ids(lon[local], lat[local])
    if not labels.any():
        return None
    for i, s in enumerate(SECTORS, 1):
        canvas[labels == i] = colors[s.tag]
    return labels


def state_parts(mask):
    """Keep a claim in one state unless its projected centre falls outside.

    This can happen when a sector straddles the map seam, or in a heavy crop.
    Cut along pixel columns/rows, not through neighbouring claims.
    """
    split = []

    def cut(y, x):
        cy, cx = y.mean(), x.mean()
        if all(mask[yy, xx] for yy in {int(np.floor(cy)), int(np.ceil(cy))}
               for xx in {int(np.floor(cx)), int(np.ceil(cx))}) or len(y) < 16:
            split.append((y, x))
            return
        # Split near the largest gap when there is one (e.g. a wrap seam).
        axis = x if np.ptp(x) >= np.ptp(y) else y
        cols = np.unique(axis)
        gaps = np.diff(cols)
        edge = cols[int(gaps.argmax())] if gaps.size and gaps.max() > 1 else cols[(len(cols) - 1) // 2]
        left = axis <= edge
        cut(y[left], x[left])
        cut(y[~left], x[~left])

    ys, xs = np.nonzero(mask)
    if len(ys):
        cut(ys, xs)
    return sorted(split, key=lambda p: (-len(p[0]), int(p[0][0]), int(p[1][0])))
