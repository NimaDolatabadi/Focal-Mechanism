"""Test setup: a headless QGIS application with a throw-away profile, and small catalogue fixtures.

Run with the Python that ships with QGIS, e.g. ``python -m pytest tests`` inside the qgis/qgis
Docker image, or ``/Applications/QGIS.app/Contents/MacOS/python -m pytest tests`` on macOS.
"""
import csv
import os
import sys
import tempfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from qgis.core import QgsApplication  # noqa: E402

# a separate profile folder keeps settings and caches written by the tests out of the user's QGIS profile
_PROFILE = tempfile.mkdtemp(prefix="focal-tests-")
QGIS_APP = QgsApplication([], True, _PROFILE)
QGIS_APP.initQgis()

DATA_CSV = os.path.join(ROOT, "data", "world.1962.2026.csv")
PLUGIN_DIR = os.path.join(ROOT, "focal_mechanisms")

CSV_HEADER = ["Hypocenter_reference_catalog", "date", "time", "Location", "Event", "CENTROID_Latitude",
              "CENTROID_Longitude", "Depth", "Mb", "Ms", "Scalar_moment", "Strike1", "Dip1", "Rake1", "Strike2", "Dip2", "Rake2"]

# (event, date, time, region, lat, lon, depth, mb, ms, scalar moment mantissa, exponent, plane 1, plane 2)
SAMPLE_EVENTS = [
    ("C200001010000A", "2000/01/01", "00:00:00.0", "HONSHU, JAPAN", 36.0, 140.0, 30.0, 6.0, 6.2,
     1.0, 26, (0, 45, 90), (180, 45, 90)),                       # thrust, Mw 6.63
    ("C200006150630A", "2000/06/15", "06:30:10.5", "FIJI ISLANDS REGION", -18.0, 178.0, 550.0, 5.5, 0.0,
     3.0, 25, (0, 45, -90), (180, 45, -90)),                      # normal, deep, Mw 6.28
    ("C200103030303A", "2001/03/03", "03:03:03.0", "TONGA ISLANDS", -20.0, -175.0, 15.0, 5.8, 6.0,
     2.0, 27, (0, 90, 0), (90, 90, 180)),                         # strike-slip, Mw 7.50
    ("C200211121818A", "2002/11/12", "18:18:17.0", "IRAN-IRAQ BORDER REGION", 34.9, 45.8, 18.0, 6.1, 6.5,
     5.0, 25, (200, 90, 90), (290, 0, 0)),                        # vertical plane with rake 90: oblique, Mw 6.43
    ("C200212311200A", "2002/12/31", "12:00:00.0", "NORTHERN CHILE", -22.0, -70.0, 100.0, 5.0, 4.5,
     1.0, 24, (350, 20, 110), (150, 71, 82)),                     # Mw 5.30
]


def write_catalogue(folder, events=SAMPLE_EVENTS, exponents=True, name="catalogue.csv"):
    """Write events in the plugin's CSV layout (plus the exponents file); return the CSV path."""
    path = os.path.join(str(folder), name)
    with open(path, "w", newline="", encoding="latin-1") as f:
        w = csv.writer(f)
        w.writerow(CSV_HEADER)
        for (eid, date, time, region, lat, lon, depth, mb, ms, mant, _exp, p1, p2) in events:
            w.writerow(["PDE", date, time, region, eid, lat, lon, depth, mb, ms, mant, *p1, *p2])
    if exponents:
        root, ext = os.path.splitext(path)
        with open(root + ".exponents" + ext, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Event", "Exponent_dyne_cm"])
            for ev in events:
                w.writerow([ev[0], ev[10]])
    return path


@pytest.fixture
def catalogue(tmp_path):
    return write_catalogue(tmp_path)


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Every test gets its own download cache and an empty in-memory CSV cache."""
    from focal_mechanisms import catalog
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(catalog, "cache_dir", lambda: str(cache))
    catalog._LOCAL_CACHE.clear()
    return cache


# Python's normal shutdown destroys Qt objects in an order that can crash PyQGIS on Qt6 (segfault after all
# tests have passed). Once pytest has printed its report, leave with pytest's exit status instead.
_EXIT_STATUS = [0]


def pytest_sessionfinish(session, exitstatus):
    _EXIT_STATUS[0] = int(exitstatus)


def pytest_unconfigure(config):
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(_EXIT_STATUS[0])
