"""Reading the CSV database, merging EarthScope events, and keeping the GitHub database up to date."""
import datetime as dt
import json
import os
import time

import pytest
from conftest import DATA_CSV, SAMPLE_EVENTS, write_catalogue

from focal_mechanisms import catalog


def test_moment_to_mw():
    assert catalog.moment_to_mw(1e27) == pytest.approx(7.3)
    assert catalog.moment_to_mw(10 ** (1.5 * (5.0 + 10.7))) == pytest.approx(5.0)


def test_parse_datetime():
    assert catalog._parse_dt("2001/02/03", "04:05:06.5") == dt.datetime(2001, 2, 3, 4, 5, 6, 500000)
    assert catalog._parse_dt("2001-02-03", "04:05:06") == dt.datetime(2001, 2, 3, 4, 5, 6)
    # NDK files can have seconds == 60
    assert catalog._parse_dt("2001/12/31", "23:59:60.0") == dt.datetime(2002, 1, 1)


def test_exponents_path():
    assert catalog.exponents_path_for(os.path.join("a", "world.csv")) == os.path.join("a", "world.exponents.csv")


def test_load_local_with_exponents_gives_mw(catalogue):
    events = catalog.load_local(catalogue)
    assert [e.event_id for e in events] == [e[0] for e in SAMPLE_EVENTS]
    first = events[0]
    assert first.mag_type == "Mw"
    assert first.mw == pytest.approx(round(catalog.moment_to_mw(1e26), 2))
    assert first.time == dt.datetime(2000, 1, 1)
    assert (first.lat, first.lon, first.depth) == (36.0, 140.0, 30.0)
    assert (first.strike1, first.dip1, first.rake1) == (0, 45, 90)
    assert first.region == "HONSHU, JAPAN"
    assert first.source == "local"


def test_load_local_without_exponents_falls_back_to_mb_ms(tmp_path):
    path = write_catalogue(tmp_path, exponents=False)
    events = catalog.load_local(path)
    assert events[0].mw == 6.2 and events[0].mag_type == "Ms"
    assert events[1].mw == 5.5 and events[1].mag_type == "mb"


def test_load_local_skips_broken_rows(tmp_path):
    path = write_catalogue(tmp_path)
    with open(path, "a", encoding="latin-1") as f:
        f.write("PDE,2003/01/01,00:00:00,SOMEWHERE,BROKEN,not-a-number,0,10,5,5,1,0,45,90,180,45,90\n")
        f.write("PDE,2003/01/02,00:00:00,SHORT ROW\n")
    assert len(catalog.load_local(path)) == len(SAMPLE_EVENTS)


def test_load_local_reports_missing_columns(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("date,time,Event\n2000/01/01,00:00:00,X\n")
    with pytest.raises(ValueError, match="missing columns"):
        catalog.load_local(str(path))


def test_load_local_is_cached_until_the_file_changes(catalogue):
    a = catalog.load_local(catalogue)
    assert catalog.load_local(catalogue) is a
    t = os.path.getmtime(catalogue) + 10
    os.utime(catalogue, (t, t))
    assert catalog.load_local(catalogue) is not a


def test_local_coverage(catalogue):
    assert catalog.local_coverage(catalogue) == (dt.datetime(2000, 1, 1), dt.datetime(2002, 12, 31, 12))


def test_local_coverage_finds_columns_by_name(tmp_path):
    """Columns in another order still work, as they do for load_local (issue #5)."""
    path = tmp_path / "reordered.csv"
    path.write_text("Event,time,Depth,date\n"
                    "A,01:02:03.0,10,1990/05/06\n"
                    "B,23:59:59.0,20,1999/12/31\n")
    assert catalog.local_coverage(str(path)) == (dt.datetime(1990, 5, 6, 1, 2, 3),
                                                 dt.datetime(1999, 12, 31, 23, 59, 59))


def test_local_coverage_reports_missing_columns(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("Event,Depth\nA,10\n")
    with pytest.raises(ValueError, match="missing columns: date, time"):
        catalog.local_coverage(str(path))


@pytest.mark.parametrize("start, end, expected", [
    ((2001, 1, 1), (2001, 12, 31), []),
    ((1999, 1, 1), (2001, 1, 1), [((1999, 1, 1), (2000, 1, 1))]),
    ((2001, 1, 1), (2004, 1, 1), [((2003, 1, 1), (2004, 1, 1))]),
    ((1999, 1, 1), (2004, 1, 1), [((1999, 1, 1), (2000, 1, 1)), ((2003, 1, 1), (2004, 1, 1))]),
    ((2005, 1, 1), (2006, 1, 1), [((2005, 1, 1), (2006, 1, 1))]),
])
def test_missing_intervals(start, end, expected):
    d = lambda t: dt.datetime(*t)   # noqa: E731
    got = catalog.missing_intervals(d(start), d(end), d((2000, 1, 1)), d((2003, 1, 1)))
    assert got == [(d(a), d(b)) for a, b in expected]


def test_missing_intervals_without_local_data():
    a, b = dt.datetime(2000, 1, 1), dt.datetime(2001, 1, 1)
    assert catalog.missing_intervals(a, b, None, None) == [(a, b)]


def earthscope_event(name, time_s, mag=6.1, lat=10.0, lon=20.0):
    return {"EventName": name, "Time": time_s, "Latitude": lat, "Longitude": lon, "Depth": 12.0,
            "Magnitude": mag, "MagnitudeType": "MW", "Region": "SOMEWHERE",
            "NodalPlanes": {"NodalPlane1": {"Strike": 10, "Dip": 40, "Rake": 80},
                            "NodalPlane2": {"Strike": 200, "Dip": 50, "Rake": 98}}}


def test_parse_earthscope():
    data = {"a": earthscope_event("C202501020304A", "2025-01-02T03:04:05Z"),
            "broken": {"EventName": "X", "Time": "2025-01-01T00:00:00Z"},
            "bad-number": dict(earthscope_event("Y", "2025-01-01T00:00:00Z"), Magnitude="n/a")}
    events = catalog.parse_earthscope(data)
    assert len(events) == 1
    e = events[0]
    assert e.event_id == "C202501020304A"
    assert e.time == dt.datetime(2025, 1, 2, 3, 4, 5)
    assert (e.mw, e.mag_type, e.source) == (6.1, "Mw", "earthscope")
    assert (e.strike1, e.dip1, e.rake1, e.strike2, e.dip2, e.rake2) == (10, 40, 80, 200, 50, 98)


def test_fetch_earthscope_year_uses_a_fresh_cache(isolated_cache):
    data = {"a": earthscope_event("C200501010000A", "2005-01-01T00:00:00Z")}
    (isolated_cache / "2005.json").write_text(json.dumps(data))
    assert catalog.fetch_earthscope_year(2005) == data


# --- GitHub database -----------------------------------------------------------------------------

class FakeGitHub:
    def __init__(self, monkeypatch, shas, fail=False):
        self.shas, self.fail, self.downloads, self.api_calls = dict(shas), fail, [], 0
        monkeypatch.setattr(catalog, "_remote_shas", self.remote_shas)
        monkeypatch.setattr(catalog, "_get", self.get)

    def remote_shas(self, feedback=None):
        self.api_calls += 1
        if self.fail:
            raise RuntimeError("offline")
        return dict(self.shas)

    def get(self, url, feedback=None, progress=None):
        if self.fail:
            raise RuntimeError("offline")
        name = url.rsplit("/", 1)[1]
        self.downloads.append(name)
        return ("content of %s %s" % (name, self.shas.get(name))).encode()


EXP_NAME = "world.1962.2026.exponents.csv"


def make_stale(path):
    old = time.time() - catalog.DB_CHECK_INTERVAL - 60
    os.utime(path + ".checked", (old, old))


def test_online_database_first_download(monkeypatch):
    gh = FakeGitHub(monkeypatch, {catalog.DB_NAME: "a1", EXP_NAME: "b1"})
    path = catalog.ensure_online_database()
    assert path == catalog.online_database_path()
    assert sorted(gh.downloads) == sorted([catalog.DB_NAME, EXP_NAME])
    assert open(path).read() == "content of %s a1" % catalog.DB_NAME
    assert open(path + ".sha").read() == "a1"
    assert os.path.exists(path + ".checked")


def test_online_database_is_checked_at_most_once_a_day(monkeypatch):
    gh = FakeGitHub(monkeypatch, {catalog.DB_NAME: "a1", EXP_NAME: "b1"})
    catalog.ensure_online_database()
    catalog.ensure_online_database()
    assert gh.api_calls == 1 and len(gh.downloads) == 2


def test_online_database_downloads_only_changed_files(monkeypatch):
    gh = FakeGitHub(monkeypatch, {catalog.DB_NAME: "a1", EXP_NAME: "b1"})
    path = catalog.ensure_online_database()
    make_stale(path)
    gh.downloads.clear()
    catalog.ensure_online_database()
    assert gh.downloads == []                              # nothing changed
    make_stale(path)
    gh.shas[catalog.DB_NAME] = "a2"
    catalog.ensure_online_database()
    assert gh.downloads == [catalog.DB_NAME]
    assert open(path).read().endswith("a2")


def test_online_database_uses_cached_copy_when_offline(monkeypatch):
    gh = FakeGitHub(monkeypatch, {catalog.DB_NAME: "a1", EXP_NAME: "b1"})
    path = catalog.ensure_online_database()
    make_stale(path)
    gh.fail = True
    logs = []
    assert catalog.ensure_online_database(log=logs.append) == path
    assert any("cached copy" in m for m in logs)


def test_online_database_without_cache_or_internet_fails(monkeypatch):
    FakeGitHub(monkeypatch, {}, fail=True)
    with pytest.raises(RuntimeError, match="Could not download"):
        catalog.ensure_online_database()


def test_online_database_without_api_downloads_directly(monkeypatch):
    gh = FakeGitHub(monkeypatch, {})
    monkeypatch.setattr(catalog, "_remote_shas", lambda feedback=None: (_ for _ in ()).throw(RuntimeError("403")))
    path = catalog.ensure_online_database()
    assert os.path.exists(path) and len(gh.downloads) == 2


# --- the database shipped in the repository ---------------------------------------------------------

@pytest.fixture(scope="module")
def database():
    return catalog.load_local(DATA_CSV)


def test_database_coverage_and_order(database):
    first, last = catalog.local_coverage(DATA_CSV)
    assert first.year == catalog.FIRST_YEAR
    assert (first, last) == (database[0].time, database[-1].time)
    times = [e.time for e in database]
    assert times == sorted(times)


def test_database_events_are_complete(database):
    assert len(database) > 60000
    assert len({e.event_id for e in database}) == len(database)
    assert all(e.mag_type == "Mw" for e in database)          # every event has its moment exponent
    for e in database:
        assert -90 <= e.lat <= 90 and -180 <= e.lon <= 180
        assert 0 <= e.depth <= 800
        assert 3 <= e.mw <= 10
        assert 0 <= e.dip1 <= 90 and -180 <= e.rake1 <= 180


def test_database_contains_a_known_event(database):
    e = next(e for e in database if e.event_id == "C201711121818A")    # 2017 Iran-Iraq border earthquake
    assert e.time.date() == dt.date(2017, 11, 12)
    assert e.mw == pytest.approx(7.44)                  # M0 = 1.596e27 dyne-cm in the NDK file
    assert "IRAN" in e.region
