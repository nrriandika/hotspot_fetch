#!/usr/bin/env python3
"""Run the hotspot fetcher against a local scratch folder.

A convenience entry point for trying things out without touching the real
output directory: everything lands under ./test_run/, which is gitignored.

This deliberately imports fetch_hotspot rather than copying it. A forked copy
would drift from the original, and a test that exercises stale logic is worse
than no test at all. Only the default paths differ here.

    python fetch_hotspot_test.py                      # all products
    python fetch_hotspot_test.py --products modis     # flags pass through
    python fetch_hotspot_test.py --outdir ./elsewhere # and still override

Paths are resolved from this file's location, so the working directory you
launch from does not matter.
"""

import os
import sys

import fetch_hotspot

HERE = os.path.dirname(os.path.abspath(__file__))

# Scratch output. Keep this name in sync with the .gitignore entry.
TEST_OUTDIR = os.path.join(HERE, "test_run", "data")

# The boundary file is shared with the real run rather than copied — it is
# 7.8 MB and read-only as far as this script is concerned.
TEST_BOUNDARIES = os.path.join(HERE, "boundaries", "kab_kota_indo.geojson")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)

    # Only supply a default when the caller has not passed the flag itself, so
    # an explicit --outdir on the command line still wins.
    injected = []
    for flag, default in (("--outdir", TEST_OUTDIR), ("--boundaries", TEST_BOUNDARIES)):
        overridden = any(a.split("=")[0] == flag for a in argv)
        if not overridden:
            injected += [flag, default]
        # Report what will actually be used, not the default we would have
        # supplied — a banner that contradicts the run log is worse than none.
        label = flag.lstrip("-")
        shown = "(from command line)" if overridden else default
        print(f"[test] {label:<10} -> {shown}", file=sys.stderr, flush=True)

    return fetch_hotspot.main(injected + argv)


if __name__ == "__main__":
    sys.exit(main())
