#!/usr/bin/env python3
"""Attach Indonesian province / regency names to point data by spatial join.

FIRMS only gives coordinates, so administrative names have to come from
boundary polygons. This module reads one local GeoJSON of kabupaten/kota
polygons in which each feature carries both its regency and its province name,
and resolves points against it with a shapely STRtree.

Why one file with both fields
----------------------------
An earlier version joined against geoBoundaries ADM2 for the regency and took
the province from a separate table. Any arrangement that sources the two levels
independently can disagree with itself — geoBoundaries publishes Indonesian
ADM1 and ADM2 from different projects, and their edges differ enough to put
Kepulauan Seribu in Banten. Reading both names off the *same* feature makes a
mismatch impossible: whatever polygon contains the point supplies both values.

Expected input
--------------
A GeoJSON FeatureCollection in EPSG:4326 with a province field and a regency
field, by default ``WADMPR`` and ``WADMKK`` — the naming used by Badan
Informasi Geospasial (BIG) / Ina-Geoportal. Both the path and the two field
names are configurable, so any equivalent layer works.

Features whose regency field is blank are dropped from the index. In the BIG
layer these are 27 tiny unattributed islets totalling about 10 km2; leaving
them in would emit rows with a province but no regency. Points there fall to
the nearest real regency via ``snap_km`` instead.
"""

from __future__ import annotations

import json
import logging
import os

import numpy as np
import shapely
from shapely.geometry import shape

log = logging.getLogger("hotspot")

DEFAULT_BOUNDARIES = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "boundaries", "kab_kota_indo.geojson"
)
DEFAULT_PROVINCE_FIELD = "WADMPR"
DEFAULT_REGENCY_FIELD = "WADMKK"

# Degrees of latitude per kilometre — used to turn snap_km into a tolerance in
# the CRS the polygons are stored in (EPSG:4326). Longitude degrees are shorter
# away from the equator, so this slightly over-estimates the snap distance.
# Close enough for a coastline nudge of a few km.
_DEG_PER_KM = 1.0 / 111.32


def load_boundaries(path, province_field, regency_field):
    """Read (geometries, regencies, provinces) from a boundary GeoJSON."""
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"boundary file not found: {path}\n"
            "Supply a kabupaten/kota GeoJSON (EPSG:4326) at that path, or pass "
            "--boundaries. See the README for the expected fields."
        )

    with open(path, encoding="utf-8") as fh:
        collection = json.load(fh)

    features = collection.get("features")
    if not features:
        raise ValueError(f"no features in {path}")

    sample = features[0].get("properties") or {}
    for field in (province_field, regency_field):
        if field not in sample:
            raise ValueError(
                f"field {field!r} not present in {path}; "
                f"available fields: {sorted(sample)}"
            )

    geoms, regencies, provinces = [], [], []
    unnamed = 0
    for feature in features:
        geometry = feature.get("geometry")
        if not geometry:
            continue
        props = feature.get("properties") or {}
        regency = str(props.get(regency_field) or "").strip()
        if not regency:
            unnamed += 1
            continue
        geoms.append(shape(geometry))
        regencies.append(regency)
        provinces.append(str(props.get(province_field) or "").strip() or None)

    if not geoms:
        raise ValueError(f"no named {regency_field} features in {path}")
    if unnamed:
        log.info("[admin] skipped %d features with a blank %s", unnamed, regency_field)
    return geoms, regencies, provinces


class AdminIndex:
    """Point-in-polygon lookup for Indonesian regencies and provinces."""

    def __init__(
        self,
        path=DEFAULT_BOUNDARIES,
        snap_km=2.0,
        province_field=DEFAULT_PROVINCE_FIELD,
        regency_field=DEFAULT_REGENCY_FIELD,
    ):
        self.snap_deg = max(snap_km, 0.0) * _DEG_PER_KM
        self._geoms, self._regencies, self._provinces = load_boundaries(
            path, province_field, regency_field
        )
        self._tree = shapely.STRtree(self._geoms)
        log.info(
            "[admin] %d polygons indexed — %d regencies in %d provinces (%s)",
            len(self._geoms),
            len(set(self._regencies)),
            len({p for p in self._provinces if p}),
            os.path.basename(path),
        )

    def _resolve(self, lons, lats):
        """Return the index of the polygon covering each point, or -1.

        Containment first; whatever is left over — typically a pixel whose
        centre lands just offshore — snaps to the nearest polygon within
        ``snap_deg``. Points genuinely outside Indonesia stay at -1, which is
        the common case for a rectangular bbox that clips Malaysia,
        Timor-Leste and Papua New Guinea.
        """
        points = shapely.points(lons, lats)
        found = np.full(len(points), -1, dtype="int64")

        hit_point, hit_poly = self._tree.query(points, predicate="intersects")
        # A point on a shared border matches two polygons; iterating in reverse
        # leaves the lowest-indexed match in place.
        for point_idx, poly_idx in zip(hit_point[::-1], hit_poly[::-1]):
            found[point_idx] = poly_idx

        if self.snap_deg <= 0:
            return found

        missing = np.flatnonzero(found < 0)
        if missing.size == 0:
            return found

        stray = points[missing]
        nearest = self._tree.nearest(stray)
        distance = shapely.distance(stray, np.asarray(self._tree.geometries)[nearest])
        snapped = np.flatnonzero(distance <= self.snap_deg)
        found[missing[snapped]] = nearest[snapped]
        return found

    def annotate(self, df, lon_col="longitude", lat_col="latitude"):
        """Return a copy of `df` with `province` and `regency` columns added."""
        df = df.copy()
        if df.empty:
            df["province"] = None
            df["regency"] = None
            return df

        found = self._resolve(
            df[lon_col].to_numpy(dtype="float64"),
            df[lat_col].to_numpy(dtype="float64"),
        )
        # Both names come off the same feature, so they can never disagree.
        df["regency"] = [self._regencies[i] if i >= 0 else None for i in found]
        df["province"] = [self._provinces[i] if i >= 0 else None for i in found]

        outside = int((found < 0).sum())
        if outside:
            log.info(
                "[admin] %d of %d rows outside Indonesia or offshore",
                outside,
                len(df),
            )
        return df
