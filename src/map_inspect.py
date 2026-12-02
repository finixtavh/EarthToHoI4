"""Pixel lookups for the map previews, without rerendering on mouse movement."""
import math
import threading
from collections import defaultdict

from scipy.spatial import cKDTree

import core
import landcover
import terrain


# Keep just the most recent preview per layer. A token belongs to one image,
# so a hover can never accidentally look up a different render of that layer.
_previews = {}
_lock = threading.Lock()


def remember(layer, token, size, sample):
    with _lock:
        _previews[layer] = (token, size, sample)


def clear():
    with _lock:
        _previews.clear()


def lookup(layer, token, x, y, radius):
    with _lock:
        preview = _previews.get(layer)
    if preview is None or preview[0] != token:
        raise KeyError(token)
    _, (w, h), sample = preview
    return sample(x, y, radius) if 0 <= x < w and 0 <= y < h else None


def info(title, **fields):
    return {"title": title, "rows": [(k, v) for k, v in fields.items() if v is not None and v != ""]}


_PREVIEW_LABELS = {
    "drowned": "Land submerged by sea-level rise", "hidden": "Hidden country (kept as land)",
    "separated": "Island separation gap", "suppressed": "Erased island", "grown": "Enlarged island",
    "bridged": "Diagonal connection", "speck_filled": "Filled sea speck", "micro": "Enlarged microstate",
    "sieved": "Merged small area", "carved": "Carved channel", "widened": "Widened channel",
    "channel": "Manual channel", "blocked": "Blocked point",
}


def land_sea(image, mask):
    palette = core.MASK_COLORS if mask else core.PREVIEW_COLORS
    names = {rgb: _PREVIEW_LABELS.get(k, k.capitalize()) for k, rgb in palette.items()}

    def sample(x, y, _radius):
        label = names.get(image.getpixel((x, y)))
        return info(label) if label else None

    return sample


def rivers(image, report):
    special = {
        core.RIVER_LAND: "Land (no river pixel)", core.RIVER_WATER: "Sea or lake",
        core.RIVER_SOURCE: "River source", core.RIVER_FLOW_IN: "Tributary junction",
        core.RIVER_FLOW_OUT: "River flow-out",
    }
    bounds = report.get("width_classes_cms", [])
    widths = list(core.RIVER_WIDTHS)

    def sample(x, y, _radius):
        code = image.getpixel((x, y))
        if code in special:
            return info(special[code])
        if code not in widths:
            return None
        i = widths.index(code)
        discharge = None
        if len(bounds) == len(widths) - 1:
            if i == 0:
                discharge = f"< {bounds[0]:g} m³/s"
            elif i == len(bounds):
                discharge = f"≥ {bounds[-1]:g} m³/s"
            else:
                discharge = f"{bounds[i - 1]:g}–{bounds[i]:g} m³/s"
        return info("River", **{"Width class": f"{i + 1} / {len(widths)}", "Discharge class": discharge})

    return sample


def states(labels, rows):
    by_id = {row["id"]: row for row in rows}

    def sample(x, y, _radius):
        row = by_id.get(int(labels[y, x]))
        if row:
            return info(row["name"], **{"State ID": row["id"], "Country": row["tag"],
                                        "GADM level": row["level"], "Map pixels": row["px"],
                                        "Population": row.get("population")})
        return None

    return sample


def provinces(image, definition, states_csv, state_mode):
    assignment = {}
    state_counts = defaultdict(int)
    for line in states_csv.splitlines()[1:]:
        cols = line.split(";")
        if len(cols) < 9:
            continue
        pid, _kind, state, _gid, name, country, city, _area, eez = cols[:9]
        assignment[pid] = state, name, country, city, eez, cols[9] if len(cols) > 9 else ""
        if state:
            state_counts[state] += 1

    by_color = {}
    for line in definition.splitlines()[1:]:  # province 0 is a dummy entry
        pid, r, g, b, kind, coastal, ground, _continent = line.split(";")[:8]
        state, name, country, city, eez, marine = assignment.get(pid, ("", "", "", "", "", ""))
        if state_mode:
            if not state:
                continue
            row = info(name or f"State {state}", **{"State ID": state, "Country": country,
                                                     "Provinces": state_counts[state]})
        else:
            row = info(f"Province {pid}", Type=kind.capitalize(), Terrain=ground.replace("_", " ").capitalize(),
                       Coastal=("Yes" if coastal == "true" else "No") if kind != "lake" else None,
                       State=f"{name} (#{state})" if name else state, Country=country, City=city, EEZ=eez,
                       Sea=marine)
        by_color[int(r), int(g), int(b)] = row

    return lambda x, y, _radius: by_color.get(image.getpixel((x, y)))


def strategic(province_ids, region_ids, regions):
    by_id = {g["id"]: info(g["name"], **{
        "Region ID": g["id"], "Type": g["kind"].capitalize(), "Provinces": len(g["provinces"]),
        "States": len(g["states"]), "Map pixels": g["px"],
        "Naval terrain": g["naval_terrain"].removeprefix("water_").replace("_", " ").capitalize()
        if g.get("naval_terrain") else None,
    }) for g in regions}
    return lambda x, y, _radius: by_id.get(int(region_ids[province_ids[y, x]]))


def cities(report):
    rows = report["cities"]
    if not rows:
        return lambda _x, _y, _radius: None
    index = cKDTree([(c["x"], c["y"]) for c in rows])
    half_star = report["settings"]["star_px"] // 2

    def sample(x, y, radius):
        _, i = index.query((x, y), distance_upper_bound=max(half_star + 1, radius))
        if i == len(rows):
            return None
        city = rows[i]
        base_label = {"permanent": "Permanent base", "temporary": "Temporary / seasonal base"}.get(city.get("base_type"))
        return info(city.get("label") or city["name"], Country=city["country"],
                    Population=city["population"], Type=base_label,
                    **{"City class": city["class"], "GeoNames ID": city["geoname_id"]})

    return sample


def heightmap(size, elevations, game_levels, normals=None):
    w, h = size
    eh, ew = elevations.shape

    def sample(x, y, _radius):
        # Normal map pixels represent a larger patch than heightmap pixels.
        point = (int((x + 0.5) * ew / w), int((y + 0.5) * eh / h))
        z = float(elevations[point[1], point[0]])
        return info("Heightmap", **{"Source elevation": f"{round(z):,} m" if math.isfinite(z) else None,
                                    "HOI4 level": game_levels.getpixel(point) if game_levels else None,
                                    "Normal RGB": ", ".join(map(str, normals.getpixel((x, y)))) if normals else None})

    return sample


def terrain_map(image, mode, colormap=None):
    classes = {i: (name, kind) for i, name, kind in terrain.TERRAIN_CLASSES}
    trees = {terrain.TREE_NONE: "No trees", **dict(terrain.TREE_CLASSES)}

    def sample(x, y, _radius):
        point = (x, y)
        if colormap is not None:
            r, g, b, light = colormap.getpixel(point)
            return info("City lights" if mode == "lights" else "Colour map",
                        **{"Colour": core.rgb_to_hex((r, g, b)), "Light intensity": f"{light} / 255"})
        code = image.getpixel(point)
        if mode == "trees":
            return info(trees.get(code, "Trees"), **{"Tree index": code})
        if mode == "landcover":
            return info(landcover.CLASS_NAMES.get(code, "No land-cover data" if code == 255 else "Land cover"),
                        **{"Copernicus class": code})
        name, kind = classes.get(code, ("Terrain", None))
        return info(name, **{"HOI4 type": kind, "Terrain index": code})

    return sample
