"""Permanent and seasonal Antarctic and subantarctic research stations.

  - Built-in curated catalogue (offline fallback; approximate populations)
  - COMNAP 2024 snapshot hosted by PGC (educational/non-commercial use):
    data/antarctic_bases/comnap_facilities.csv (Download tab)
  - Optional user override CSV: data/cities/antarctic_bases.csv
"""
from __future__ import annotations

import csv
import math
from pathlib import Path

import core

COMNAP_RESOURCE = "antarctic_bases"
COMNAP_SOURCE = "https://github.com/PolarGeospatialCenter/comnap-antarctic-facilities"
COMNAP_CSV_URL = (
    "https://raw.githubusercontent.com/PolarGeospatialCenter/"
    "comnap-antarctic-facilities/v3.5.0/dist/csv/COMNAP_Antarctic_Facilities_Master.csv"
)
COMNAP_CSV_PATH = core.DATA_DIR / COMNAP_RESOURCE / "comnap_facilities.csv"
LEGACY_COMNAP_CSV = core.DATA_DIR / "cities" / "comnap_facilities.csv"
CUSTOM_BASES_CSV = core.DATA_DIR / "cities" / "antarctic_bases.csv"
COMNAP_LICENSE = "Educational and non-commercial use only; cite COMNAP 2024"

_OPERATORS = {
    "argentina": "AR", "australia": "AU", "belgium": "BE", "brazil": "BR", "bulgaria": "BG",
    "chile": "CL", "china": "CN", "czech republic": "CZ", "ecuador": "EC", "finland": "FI",
    "france": "FR", "germany": "DE", "india": "IN", "italy": "IT", "japan": "JP",
    "netherlands": "NL", "new zealand": "NZ", "norway": "NO", "peru": "PE", "poland": "PL",
    "republic of belarus": "BY", "republic of korea": "KR", "russia": "RU", "south africa": "ZA",
    "spain": "ES", "sweden": "SE", "türkiye": "TR", "ukraine": "UA", "united kingdom": "GB",
    "united states": "US", "uruguay": "UY",
}

# (id, name, operator_iso2, base_type: "permanent"|"temporary", inhabitants, lat, lon)
BUILTIN_BASES = [
    # --- Permanent bases (year-round) ---
    ("AQ-MCM", "McMurdo Station", "US", "permanent", 850, -77.8463, 166.6682),
    ("AQ-AMS", "Amundsen-Scott South Pole Station", "US", "permanent", 150, -89.9975, 139.2728),
    ("AQ-PAL", "Palmer Station", "US", "permanent", 44, -64.7743, -64.0531),
    ("AQ-FRE", "Base Presidente Eduardo Frei Montalva", "CL", "permanent", 80, -62.2000, -58.9667),
    ("AQ-VLE", "Villa Las Estrellas", "CL", "permanent", 95, -62.2006, -58.9653),
    ("AQ-OHI", "Base General Bernardo O'Higgins", "CL", "permanent", 44, -63.3208, -57.8997),
    ("AQ-PRA", "Base Naval Capitán Arturo Prat", "CL", "permanent", 30, -62.4789, -59.6642),
    ("AQ-ESC", "Base Profesor Julio Escudero", "CL", "permanent", 20, -62.2014, -58.9622),
    ("AQ-ESP", "Base Esperanza", "AR", "permanent", 55, -63.3981, -56.9972),
    ("AQ-MAR", "Base Marambio", "AR", "permanent", 75, -64.2417, -56.6267),
    ("AQ-CAR", "Base Carlini", "AR", "permanent", 60, -62.2383, -58.6675),
    ("AQ-ORC", "Base Orcadas", "AR", "permanent", 45, -60.7381, -44.7375),
    ("AQ-SMA", "Base San Martín", "AR", "permanent", 20, -68.1300, -67.1014),
    ("AQ-BEL", "Base Belgrano II", "AR", "permanent", 21, -77.8739, -34.6264),
    ("AQ-ROT", "Rothera Research Station", "GB", "permanent", 100, -67.5681, -68.1258),
    ("AQ-KEP", "King Edward Point", "GS", "permanent", 22, -54.2833, -36.4939),
    ("AQ-DAV", "Davis Station", "AU", "permanent", 90, -68.5764, 77.9694),
    ("AQ-CAS", "Casey Station", "AU", "permanent", 90, -66.2822, 110.5281),
    ("AQ-MAW", "Mawson Station", "AU", "permanent", 60, -67.6028, 62.8736),
    ("AQ-SCO", "Scott Base", "NZ", "permanent", 85, -77.8492, 166.7681),
    ("AQ-DDU", "Dumont d'Urville Station", "FR", "permanent", 90, -66.6628, 140.0014),
    ("AQ-CON", "Concordia Station", "FR", "permanent", 60, -75.1000, 123.3333),
    ("AQ-VOS", "Vostok Station", "RU", "permanent", 25, -78.4644, 106.8372),
    ("AQ-MIR", "Mirny Station", "RU", "permanent", 50, -66.5528, 93.0153),
    ("AQ-NOV", "Novolazarevskaya Station", "RU", "permanent", 40, -70.7767, 11.8228),
    ("AQ-BLG", "Bellingshausen Station", "RU", "permanent", 40, -62.1981, -58.9603),
    ("AQ-PRG", "Progress Station", "RU", "permanent", 50, -69.3781, 76.3881),
    ("AQ-NEU", "Neumayer Station III", "DE", "permanent", 50, -70.6744, -8.2742),
    ("AQ-SAN", "SANAE IV", "ZA", "permanent", 80, -71.6728, -2.8403),
    ("AQ-TRO", "Troll Station", "NO", "permanent", 45, -72.0114, 2.5350),
    ("AQ-SYO", "Syowa Station", "JP", "permanent", 40, -69.0042, 39.5819),
    ("AQ-GWA", "Great Wall Station", "CN", "permanent", 40, -62.2167, -58.9622),
    ("AQ-ZHO", "Zhongshan Station", "CN", "permanent", 60, -69.3733, 76.3722),
    ("AQ-QIN", "Qinling Station", "CN", "permanent", 50, -74.9333, 163.7167),
    ("AQ-KSJ", "King Sejong Station", "KR", "permanent", 60, -62.2233, -58.7875),
    ("AQ-JBO", "Jang Bogo Station", "KR", "permanent", 60, -74.6239, 164.2289),
    ("AQ-MAI", "Maitri Station", "IN", "permanent", 45, -70.7667, 11.7333),
    ("AQ-BHA", "Bharati Station", "IN", "permanent", 40, -69.4072, 76.1872),
    ("AQ-FER", "Estação Antártica Comandante Ferraz", "BR", "permanent", 60, -62.0850, -58.3917),
    ("AQ-VER", "Akademik Vernadsky Station", "UA", "permanent", 24, -65.2458, -64.2575),
    ("AQ-ARC", "Henryk Arctowski Polish Antarctic Station", "PL", "permanent", 40, -62.1600, -58.4731),
    ("AQ-ART", "Base Científica Antártica Artigas", "UY", "permanent", 25, -62.1844, -58.9039),

    # --- Temporary / seasonal bases (summer-only) ---
    ("AQ-HAL", "Halley VI Research Station", "GB", "temporary", 50, -75.5681, -25.5083),
    ("AQ-MZU", "Mario Zucchelli Station", "IT", "temporary", 80, -74.6944, 164.1150),
    ("AQ-UGR", "Union Glacier Camp", "CL", "temporary", 50, -79.7667, -82.8667),
    ("AQ-YEL", "Sub-base Yelcho", "CL", "temporary", 28, -64.8758, -63.5836),
    ("AQ-GON", "Base Gabriel González Videla", "CL", "temporary", 15, -64.8239, -62.8575),
    ("AQ-RIS", "Base Doctor Guillermo Mann", "CL", "temporary", 12, -64.4667, -61.5333),
    ("AQ-PAR", "Estación Polar Científica Conjunta Glaciar Unión", "CL", "temporary", 35, -79.7714, -82.9125),
    ("AQ-BRO", "Base Brown", "AR", "temporary", 18, -64.8953, -62.8706),
    ("AQ-DEC", "Base Decepción", "AR", "temporary", 22, -62.9753, -60.6981),
    ("AQ-PET", "Base Petrel", "AR", "temporary", 30, -63.4783, -56.2314),
    ("AQ-PRI", "Base Primavera", "AR", "temporary", 18, -64.1558, -60.9550),
    ("AQ-MEL", "Base Melchior", "AR", "temporary", 15, -64.3256, -62.9764),
    ("AQ-CAM", "Base Cámara", "AR", "temporary", 15, -62.5944, -59.9192),
    ("AQ-MAT", "Base Matienzo", "AR", "temporary", 15, -64.9758, -60.0708),
    ("AQ-SIG", "Signy Research Station", "GB", "temporary", 14, -60.7083, -45.5950),
    ("AQ-FOS", "Fossil Bluff", "GB", "temporary", 10, -71.3233, -68.2833),
    ("AQ-SKY", "Sky Blu Logistics Facility", "GB", "temporary", 12, -74.8500, -71.5667),
    ("AQ-BYR", "Byrd Surface Camp", "US", "temporary", 25, -80.0167, -119.5333),
    ("AQ-WAI", "WAIS Divide Camp", "US", "temporary", 35, -79.4675, -112.0858),
    ("AQ-SIP", "Siple Dome Camp", "US", "temporary", 15, -81.6583, -148.8117),
    ("AQ-PEL", "Princess Elisabeth Antarctica", "BE", "temporary", 40, -71.9499, 23.3471),
    ("AQ-KOH", "Kohnen Station", "DE", "temporary", 20, -75.0017, 0.0683),
    ("AQ-GND", "Gondwana Station", "DE", "temporary", 25, -74.6353, 164.2219),
    ("AQ-DAL", "Dallmann Laboratory", "DE", "temporary", 16, -62.2381, -58.6667),
    ("AQ-GDC", "Base Antártica Gabriel de Castilla", "ES", "temporary", 28, -62.9769, -60.6753),
    ("AQ-JCI", "Base Antártica Juan Carlos I", "ES", "temporary", 25, -62.6631, -60.3889),
    ("AQ-MAC", "Base Machu Picchu", "PE", "temporary", 30, -62.0914, -58.4703),
    ("AQ-MAL", "Base Pedro Vicente Maldonado", "EC", "temporary", 22, -62.4489, -59.7422),
    ("AQ-BOL", "St. Kliment Ohridski Base", "BG", "temporary", 25, -62.6414, -60.3647),
    ("AQ-MEN", "Mendel Polar Station", "CZ", "temporary", 20, -63.8006, -57.8825),
    ("AQ-LAW", "Law-Racoviță-Negoiță Station", "RO", "temporary", 13, -69.3878, 76.3806),
    ("AQ-WAS", "Wasa Station", "SE", "temporary", 16, -73.0428, -13.4094),
    ("AQ-ABO", "Aboa Station", "FI", "temporary", 16, -73.0422, -13.4072),
    ("AQ-TOR", "Tor Station", "NO", "temporary", 10, -71.8894, 5.1597),
    ("AQ-DOM", "Dome Fuji Station", "JP", "temporary", 15, -77.3167, 39.7000),
    ("AQ-ASU", "Asuka Station", "JP", "temporary", 12, -71.5256, 24.1381),
    ("AQ-KUN", "Kunlun Station", "CN", "temporary", 25, -80.4169, 77.1161),
    ("AQ-TAI", "Taishan Station", "CN", "temporary", 20, -73.8639, 76.9742),
    ("AQ-MOL", "Molodyozhnaya Station", "RU", "temporary", 20, -67.6656, 45.8408),
    ("AQ-LEN", "Leningradskaya Station", "RU", "temporary", 15, -69.5008, 159.3889),
    ("AQ-RUS", "Russkaya Station", "RU", "temporary", 15, -74.7667, -136.8667),
    ("AQ-VEC", "Vechernyaya Station", "BY", "temporary", 12, -67.6606, 46.1583),
    ("AQ-DIR", "Dirck Gerritsz Laboratory", "NL", "temporary", 10, -67.5689, -68.1244),
    ("AQ-JUA", "Juan Carlos Ruche / Ellsworth", "AR", "temporary", 12, -77.6500, -41.0333),
]


def source_paths():
    return CUSTOM_BASES_CSV, COMNAP_CSV_PATH, LEGACY_COMNAP_CSV


def _parse_csv(path: Path, custom=False) -> list[dict]:
    """Read the pinned COMNAP schema, legacy aliases, or a user override."""
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        header = f.readline()
        f.seek(0)
        reader = csv.DictReader(f, delimiter=";" if custom and ";" in header else ",")
        seen = set()
        for i, r in enumerate(reader, 1):
            row = {k.strip().casefold(): (v or "").strip() for k, v in r.items() if k is not None}

            def get(*keys):
                return next((row[k] for k in keys if row.get(k)), "")

            name = get("official name", "english name", "name_eng", "name", "facility_name")
            status = get("status").lower()
            if not name or (not custom and ("closed" in status or "decommissioned" in status)):
                continue
            try:
                lat = float(get("latitude (dd)", "lat_dd", "latitude", "lat"))
                lon = float(get("longitude (dd)", "lon_dd", "longitude", "lon"))
            except ValueError:
                continue
            if not (-90 <= lat <= -50 and -180 <= lon <= 180):
                continue
            season = get("base_type", "seasonality", "facility_type").lower()
            permanent = ("year" in season or "perm" in season) if not custom else season != "temporary"
            btype = "permanent" if permanent else "temporary"
            try:
                capacity = float(get("population", "peak population", "winter_pop", "max_pop", "peak_pop",
                                     "capacity").replace(",", ""))
                pop = max(1, round(capacity)) if math.isfinite(capacity) and capacity > 0 else None
            except ValueError:
                pop = None
            operator = get("operator (primary)", "operator_1", "country_1", "country")
            cc = (operator.upper() if len(operator) == 2 and operator.isascii() and operator.isalpha()
                  else _OPERATORS.get(operator.casefold(), "AQ"))
            # Don't let a station's record ID collide with a numeric GeoNames ID.
            key = get("record id#", "fac_id", "id") or str(i)
            bid = f"AQ-CUSTOM-{key}" if custom else f"COMNAP-{key}"
            if bid in seen:
                continue
            seen.add(bid)
            rows.append({
                "id": bid,
                "name": name,
                "alt": get("alternate_names", "name_alt", "english name"),
                "feature": "PPL",
                "country": cc,
                "continent": "an",
                "population": pop if pop is not None else (25 if custom else 45 if permanent else 18),
                "lon": lon,
                "lat": lat,
                "admin1": bid,
                "base_type": btype,
            })
    return rows


def load_bases(mode: str = "all") -> list[dict]:
    """Return Antarctic bases as records compatible with cities.py.
    `mode`: 'all' (permanent + temporary), 'permanent' (permanent only), 'none'."""
    if mode == "none":
        return []
    rows = []
    for path in source_paths():
        try:
            rows = _parse_csv(path, custom=path == CUSTOM_BASES_CSV)
        except (OSError, UnicodeError, csv.Error):
            continue
        if rows:
            break

    if not rows:
        for bid, name, cc, btype, pop, lat, lon in BUILTIN_BASES:
            rows.append({
                "id": bid,
                "name": name,
                "alt": "",
                "feature": "PPL",
                "country": cc,
                "continent": "an",
                "population": int(pop),
                "lon": float(lon),
                "lat": float(lat),
                "admin1": bid,
                "base_type": btype,
            })

    if mode == "permanent":
        return [r for r in rows if r["base_type"] == "permanent"]
    return rows
