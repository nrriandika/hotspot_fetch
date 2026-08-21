#!/usr/bin/env python3
"""
Fetch active fire / hotspot data from NASA FIRMS (rolling 24 hours).

Sources (NASA FIRMS near real-time, no API key needed):
  - MODIS Collection 6.1  -> Terra + Aqua        (~1 km)
  - VIIRS C2 Suomi-NPP    -> SNPP                (~375 m)
  - VIIRS C2 NOAA-20      -> NOAA-20 / JPSS-1    (~375 m)

Output: a single CSV with a normalised schema, plus a dated history copy.

Usage:
    python fetch_hotspot.py
    python fetch_hotspot.py --outdir ./data --region SouthEast_Asia
    python fetch_hotspot.py --products modis snpp --bbox 95 141 -11 6

Data courtesy of NASA FIRMS (https://firms.modaps.eosdis.nasa.gov/).
"""

import argparse
import datetime as dt
import io
import logging
import os
import sys

import pandas as pd
import requests

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

FIRMS_BASE = "https://firms2.modaps.eosdis.nasa.gov/data/active_fire"

# product key -> (url path template, instrument label)
PRODUCTS = {
    "modis": ("modis-c6.1/csv/MODIS_C6_1_{region}_24h.csv", "MODIS"),
    "snpp": ("suomi-npp-viirs-c2/csv/SUOMI_VIIRS_C2_{region}_24h.csv", "VIIRS"),
    "noaa20": ("noaa-20-viirs-c2/csv/J1_VIIRS_C2_{region}_24h.csv", "VIIRS"),
}

# FIRMS satellite codes are inconsistent between products; normalise them.
SATELLITE_MAP = {
    "terra": "Terra",
    "aqua": "Aqua",
    "t": "Terra",
    "a": "Aqua",
    "n": "Suomi-NPP",
    "npp": "Suomi-NPP",
    "snpp": "Suomi-NPP",
    "1": "NOAA-20",
    "n20": "NOAA-20",
    "noaa-20": "NOAA-20",
    "j1": "NOAA-20",
}

# The brightness column is named differently per instrument.
BRIGHTNESS_FIELD = {"MODIS": "brightness", "VIIRS": "bright_ti4"}

OUTPUT_COLUMNS = [
    "latitude",
    "longitude",
    "acq_date",
    "acq_time_utc",
    "acq_datetime_utc",
    "satellite",
    "instrument",
    "confidence_raw",
    "confidence_level",
    "brightness_k",
    "frp_mw",
    "daynight",
    "scan_km",
    "track_km",
    "source",
    "product",
    "fetched_at_utc",
]

# Default area of interest: Indonesia.
DEFAULT_BBOX = (95.0, 141.0, -11.0, 6.0)  # lon_min, lon_max, lat_min, lat_max

log = logging.getLogger("hotspot")


# --------------------------------------------------------------------------
# Normalisation helpers
# --------------------------------------------------------------------------


def normalize_confidence(value, instrument):
    """Map a raw FIRMS confidence value to Low / Medium / High.

    The two instruments use different scales, and conflating them is a common
    bug: MODIS reports an integer percentage (0-100) while VIIRS reports a
    text class. Applying a 0-10 threshold to MODIS labels almost everything
    "High".

    MODIS thresholds follow the FIRMS FAQ: <30 low, 30-79 nominal, >=80 high.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "Unknown"

    text = str(value).strip().lower()
    if text == "":
        return "Unknown"

    # VIIRS: categorical
    if text in ("l", "low"):
        return "Low"
    if text in ("n", "nominal", "medium", "med"):
        return "Medium"
    if text in ("h", "high"):
        return "High"

    # MODIS: percentage
    try:
        pct = float(text)
    except ValueError:
        return "Unknown"

    if instrument == "MODIS":
        if pct < 30:
            return "Low"
        if pct < 80:
            return "Medium"
        return "High"

    # Unexpected numeric confidence from VIIRS; don't guess a scale.
    return "Unknown"


def normalize_satellite(value, product):
    """Resolve FIRMS satellite codes to readable names.

    Note MODIS C6.1 files mix Terra and Aqua in one file, so the per-row
    value matters and must not be overwritten with the product name.
    """
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return product
    return SATELLITE_MAP.get(str(value).strip().lower(), str(value).strip())


def build_datetime_utc(acq_date, acq_time):
    """Combine FIRMS acq_date (YYYY-MM-DD) and acq_time (HHMM, UTC)."""
    padded = acq_time.astype("string").str.strip().str.zfill(4)
    combined = acq_date.astype("string").str.strip() + " " + padded
    return pd.to_datetime(combined, format="%Y-%m-%d %H%M", errors="coerce", utc=True)


# --------------------------------------------------------------------------
# Fetch + transform
# --------------------------------------------------------------------------


def fetch_product(product, region, bbox, fetched_at, timeout=60, verify_ssl=True):
    """Download one FIRMS product and return it in the normalised schema."""
    path_template, instrument = PRODUCTS[product]
    url = f"{FIRMS_BASE}/{path_template.format(region=region)}"

    log.info("[%s] GET %s", product, url)
    response = requests.get(url, timeout=timeout, verify=verify_ssl)
    response.raise_for_status()

    raw = pd.read_csv(io.StringIO(response.text))
    raw.columns = [c.strip().lower() for c in raw.columns]

    missing = {"latitude", "longitude", "acq_date"} - set(raw.columns)
    if missing:
        raise ValueError(f"unexpected FIRMS schema, missing columns: {sorted(missing)}")

    lon_min, lon_max, lat_min, lat_max = bbox
    inside = (
        raw["longitude"].between(lon_min, lon_max)
        & raw["latitude"].between(lat_min, lat_max)
    )
    df = raw[inside].copy()
    log.info("[%s] %d rows in bbox (of %d in region)", product, len(df), len(raw))

    if df.empty:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    brightness_col = BRIGHTNESS_FIELD[instrument]
    confidence_raw = df.get("confidence")
    acq_time = df.get("acq_time", pd.Series(["0000"] * len(df), index=df.index))

    out = pd.DataFrame(
        {
            "latitude": df["latitude"],
            "longitude": df["longitude"],
            "acq_date": df["acq_date"],
            "acq_time_utc": acq_time.astype("string").str.strip().str.zfill(4),
            "acq_datetime_utc": build_datetime_utc(df["acq_date"], acq_time),
            "satellite": [
                normalize_satellite(v, product) for v in df.get("satellite", [None] * len(df))
            ],
            "instrument": instrument,
            "confidence_raw": confidence_raw,
            "confidence_level": [
                normalize_confidence(v, instrument)
                for v in (
                    confidence_raw
                    if confidence_raw is not None
                    else [None] * len(df)
                )
            ],
            "brightness_k": df.get(brightness_col),
            "frp_mw": df.get("frp"),
            "daynight": df.get("daynight"),
            "scan_km": df.get("scan"),
            "track_km": df.get("track"),
            "source": "NASA_FIRMS",
            "product": product,
            "fetched_at_utc": fetched_at.strftime("%Y-%m-%d %H:%M:%S"),
        }
    )
    return out[OUTPUT_COLUMNS]


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Fetch NASA FIRMS hotspots (rolling 24h) into a normalised CSV."
    )
    parser.add_argument(
        "--outdir",
        default=os.environ.get("HOTSPOT_OUTDIR", "./data"),
        help="output directory (default: ./data, or $HOTSPOT_OUTDIR)",
    )
    parser.add_argument(
        "--region",
        default=os.environ.get("HOTSPOT_REGION", "SouthEast_Asia"),
        help="FIRMS region slug, e.g. SouthEast_Asia, Global, Australia_NewZealand",
    )
    parser.add_argument(
        "--products",
        nargs="+",
        choices=sorted(PRODUCTS),
        default=sorted(PRODUCTS),
        help="which products to fetch (default: all)",
    )
    parser.add_argument(
        "--bbox",
        nargs=4,
        type=float,
        metavar=("LON_MIN", "LON_MAX", "LAT_MIN", "LAT_MAX"),
        default=DEFAULT_BBOX,
        help="bounding box filter (default: Indonesia)",
    )
    parser.add_argument(
        "--no-history",
        action="store_true",
        help="skip writing the dated history copy",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="disable TLS verification (only for broken corporate proxies)",
    )
    return parser.parse_args(argv)


def setup_logging(logs_dir, date_tag):
    os.makedirs(logs_dir, exist_ok=True)
    log.setLevel(logging.INFO)
    log.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    file_handler = logging.FileHandler(
        os.path.join(logs_dir, f"hotspot_{date_tag}.log"), mode="a", encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    log.addHandler(file_handler)

    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(fmt)
    log.addHandler(stream_handler)


def main(argv=None):
    args = parse_args(argv)

    fetched_at = dt.datetime.now(dt.timezone.utc)
    date_tag = fetched_at.strftime("%Y-%m-%d")

    outdir = os.path.abspath(args.outdir)
    history_dir = os.path.join(outdir, "history")
    os.makedirs(outdir, exist_ok=True)
    setup_logging(os.path.join(outdir, "logs"), date_tag)

    log.info("=" * 60)
    log.info("NASA FIRMS rolling 24h — region=%s bbox=%s", args.region, tuple(args.bbox))

    if args.insecure:
        import urllib3

        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        log.warning("TLS verification disabled")

    frames, failures = [], []
    for product in args.products:
        try:
            frames.append(
                fetch_product(
                    product,
                    args.region,
                    tuple(args.bbox),
                    fetched_at,
                    verify_ssl=not args.insecure,
                )
            )
        except Exception as exc:  # noqa: BLE001 - keep going on partial failure
            log.error("[%s] FAILED — %s", product, exc)
            failures.append(product)

    if not frames:
        log.error("no data fetched from any product")
        return 1

    merged = pd.concat(frames, ignore_index=True)[OUTPUT_COLUMNS]
    merged = merged.sort_values("acq_datetime_utc", ascending=False, na_position="last")

    merged_path = os.path.join(outdir, "hotspot_data.csv")
    merged.to_csv(merged_path, index=False, date_format="%Y-%m-%d %H:%M:%S")
    log.info("wrote %d rows -> %s", len(merged), merged_path)

    if not args.no_history:
        os.makedirs(history_dir, exist_ok=True)
        history_path = os.path.join(history_dir, f"hotspot_{date_tag}.csv")
        merged.to_csv(history_path, index=False, date_format="%Y-%m-%d %H:%M:%S")
        log.info("wrote history -> %s", history_path)

    log.info("-" * 60)
    log.info("SUMMARY")
    for product in args.products:
        subset = merged[merged["product"] == product]
        by_conf = subset["confidence_level"].value_counts().to_dict()
        log.info("  %-8s %5d rows  %s", product, len(subset), by_conf or "-")
    if failures:
        log.warning("failed products: %s", ", ".join(failures))
    log.info("=" * 60)

    return 2 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
