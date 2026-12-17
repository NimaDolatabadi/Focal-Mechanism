"""The background task end to end: selection, filters, EarthScope merge and the GeoPackage it writes."""
import datetime as dt
import os

import pytest
from conftest import DATA_CSV, SAMPLE_EVENTS
from qgis.core import QgsVectorLayer

from focal_mechanisms import catalog
from focal_mechanisms.task import (AXES_LAYER, SOURCE_EARTHSCOPE, SOURCE_LOCAL, SOURCE_LOCAL_PLUS,
                                   FocalTask)


def make_params(csv_path, out_dir, **kw):
    p = dict(csv_path=csv_path, source=SOURCE_LOCAL, start=dt.date(2000, 1, 1), end=dt.date(2002, 12, 31),
             extent=(-180, -90, 180, 90), polygon_wkt=None, mag_min=0, mag_max=10, depth_min=0,
             depth_max=1000, out_dir=str(out_dir), layer_name="Test layer", index_order="time", axes="")
    p.update(kw)
    return p


def run_task(params):
    done = []
    task = FocalTask(params, lambda t, ok: done.append(ok))
    ok = task.run()
    assert task.error is None, task.error
    return task, ok


def ids(events):
    return [e.event_id for e in events]


def collect(catalogue, tmp_path, **kw):
    task = FocalTask(make_params(catalogue, tmp_path, **kw), None)
    return task._spatial_filter(task._collect(None))


def test_time_range(catalogue, tmp_path):
    got = collect(catalogue, tmp_path, start=dt.date(2000, 6, 1), end=dt.date(2001, 12, 31))
    assert ids(got) == ["C200006150630A", "C200103030303A"]


def test_end_date_includes_the_whole_day(catalogue, tmp_path):
    got = collect(catalogue, tmp_path, start=dt.date(2002, 12, 31), end=dt.date(2002, 12, 31))
    assert ids(got) == ["C200212311200A"]


def test_dates_before_the_catalogue_give_nothing(catalogue, tmp_path):
    task = FocalTask(make_params(catalogue, tmp_path, start=dt.date(1950, 1, 1), end=dt.date(1961, 12, 31)), None)
    assert task._collect(None) == []


def test_magnitude_and_depth_filters(catalogue, tmp_path):
    assert ids(collect(catalogue, tmp_path, mag_min=7.0)) == ["C200103030303A"]
    assert ids(collect(catalogue, tmp_path, depth_min=100, depth_max=600)) == ["C200006150630A",
                                                                               "C200212311200A"]


def test_bounding_box(catalogue, tmp_path):
    got = collect(catalogue, tmp_path, extent=(40, 30, 150, 40))     # Japan and Iran
    assert ids(got) == ["C200001010000A", "C200211121818A"]
    assert [e.x for e in got] == [140.0, 45.8]


def test_bounding_box_across_the_antimeridian(catalogue, tmp_path):
    got = collect(catalogue, tmp_path, extent=(170, -25, 190, -10))  # Fiji and Tonga
    assert ids(got) == ["C200006150630A", "C200103030303A"]
    assert [e.x for e in got] == [178.0, 185.0]                      # Tonga is shifted east of 180


def test_polygon_area(catalogue, tmp_path):
    wkt = "POLYGON((-80 -30, -60 -30, -60 -10, -80 -10, -80 -30))"   # around northern Chile
    got = collect(catalogue, tmp_path, polygon_wkt=wkt, extent=None)
    assert ids(got) == ["C200212311200A"]


def test_earthscope_fills_dates_outside_the_database(catalogue, tmp_path, monkeypatch):
    fetched = []

    def fake_year(year, feedback=None, log=None):
        fetched.append(year)
        ev = lambda name, t, **kw: {   # noqa: E731
            "EventName": name, "Time": t, "Latitude": kw.get("lat", 0.0), "Longitude": 10.0, "Depth": 10.0,
            "Magnitude": 6.0, "MagnitudeType": "Mw", "Region": "R",
            "NodalPlanes": {"NodalPlane1": {"Strike": 0, "Dip": 45, "Rake": 90},
                            "NodalPlane2": {"Strike": 180, "Dip": 45, "Rake": 90}}}
        if year == 2002:
            return {"dup": ev("C200212311200A", "2002-12-31T12:00:00Z"),        # already in the database
                    "inside": ev("C200206010000A", "2002-06-01T00:00:00Z")}      # inside database coverage
        if year == 2003:
            return {"new": ev("C200302020202A", "2003-02-02T02:02:02Z"),
                    "late": ev("C200312310000A", "2003-12-31T00:00:00Z")}        # after the requested end
        return {}

    monkeypatch.setattr(catalog, "fetch_earthscope_year", fake_year)
    task = FocalTask(make_params(catalogue, tmp_path, source=SOURCE_LOCAL_PLUS, end=dt.date(2003, 6, 30)), None)
    events = task._collect(None)
    assert fetched == [2002, 2003]
    assert ids(events)[-1] == "C200302020202A"
    assert len(events) == len(SAMPLE_EVENTS) + 1
    assert task.stats == {"local_in_time_range": len(SAMPLE_EVENTS), "earthscope_in_time_range": 1}
    assert events[-1].source == "earthscope"


def test_earthscope_only(tmp_path, monkeypatch):
    fetched = []
    monkeypatch.setattr(catalog, "fetch_earthscope_year", lambda y, *a, **k: fetched.append(y) or {})
    task = FocalTask(make_params(None, tmp_path, source=SOURCE_EARTHSCOPE, start=dt.date(1999, 5, 1),
                                 end=dt.date(2001, 2, 1)), None)
    assert task._collect(None) == []
    assert fetched == [1999, 2000, 2001]


@pytest.mark.parametrize("order, expected", [
    ("time", ["C200001010000A", "C200006150630A", "C200103030303A", "C200211121818A", "C200212311200A"]),
    ("magnitude", ["C200103030303A", "C200001010000A", "C200211121818A", "C200006150630A", "C200212311200A"]),
])
def test_run_writes_a_geopackage(catalogue, tmp_path, order, expected):
    task, ok = run_task(make_params(catalogue, tmp_path / "out", index_order=order))
    assert ok and task.count == len(SAMPLE_EVENTS)
    assert task.gpkg_path == str(tmp_path / "out" / "Test_layer.gpkg")
    assert not task.axes_written

    layer = QgsVectorLayer(task.gpkg_path + "|layername=focal_mechanisms", "t", "ogr")
    assert layer.isValid() and layer.featureCount() == len(SAMPLE_EVENTS)
    assert layer.crs().authid() == "EPSG:4326"
    feats = sorted(layer.getFeatures(), key=lambda f: f["idx"])
    assert [f["event_id"] for f in feats] == expected
    assert [f["idx"] for f in feats] == [1, 2, 3, 4, 5]

    by_id = {f["event_id"]: f for f in feats}
    assert [by_id[e[0]]["mech_type"] for e in SAMPLE_EVENTS[:4]] == ["Thrust", "Normal", "Strike-slip", "Oblique"]
    japan = by_id["C200001010000A"]
    assert japan["date"] == "2000-01-01"
    assert japan["mag_type"] == "Mw" and japan["mag"] == pytest.approx(6.63)
    assert (japan["t_plunge"], japan["p_plunge"]) == (90.0, 0.0)
    assert japan["source"] == "local"
    tonga = by_id["C200103030303A"]
    assert tonga.geometry().asPoint().x() == pytest.approx(-175.0)   # no dateline shift with a world extent
    for f in feats:
        assert os.path.isfile(f["svg_path"])
        assert open(f["svg_path"]).read().startswith("<svg")


def test_run_writes_the_principal_axes_layer(catalogue, tmp_path):
    task, ok = run_task(make_params(catalogue, tmp_path, axes="PTB"))
    assert ok and task.axes_written
    axes = QgsVectorLayer(task.gpkg_path + "|layername=" + AXES_LAYER, "a", "ogr")
    assert axes.isValid() and axes.featureCount() == 3 * len(SAMPLE_EVENTS)
    feats = list(axes.getFeatures())
    assert {f["axis"] for f in feats} == {"P", "T", "B"}
    t_japan = next(f for f in feats if f["event_id"] == "C200001010000A" and f["axis"] == "T")
    assert t_japan["plunge"] == 90.0
    assert (t_japan["ball_x"], t_japan["ball_y"]) == pytest.approx((0, 0), abs=1e-5)   # vertical: centre
    for f in feats:
        assert f["ball_x"] ** 2 + f["ball_y"] ** 2 <= 1 + 1e-4   # stored rounded


def test_run_with_only_some_axes(catalogue, tmp_path):
    task, _ = run_task(make_params(catalogue, tmp_path, axes="T"))
    axes = QgsVectorLayer(task.gpkg_path + "|layername=" + AXES_LAYER, "a", "ogr")
    assert {f["axis"] for f in axes.getFeatures()} == {"T"}


def test_run_never_overwrites_an_earlier_result(catalogue, tmp_path):
    first, _ = run_task(make_params(catalogue, tmp_path))
    second, _ = run_task(make_params(catalogue, tmp_path))
    assert first.gpkg_path != second.gpkg_path
    assert second.gpkg_path.endswith("Test_layer_1.gpkg")


def test_run_with_no_matching_events_writes_nothing(catalogue, tmp_path):
    task, ok = run_task(make_params(catalogue, tmp_path / "out", mag_min=9.5))
    assert ok and task.count == 0 and task.gpkg_path is None
    assert not (tmp_path / "out").exists()


def test_run_reports_errors(tmp_path):
    task = FocalTask(make_params(str(tmp_path / "missing.csv"), tmp_path), None)
    assert task.run() is False
    assert task.error


def test_cancelled_task_stops(catalogue, tmp_path):
    task = FocalTask(make_params(catalogue, tmp_path), None)
    task.cancel()
    assert task.run() is False
    assert task.gpkg_path is None


def test_run_on_the_real_database(tmp_path):
    """2017-11-12 Iran-Iraq border earthquake from the database shipped with the plugin."""
    task, ok = run_task(make_params(DATA_CSV, tmp_path, start=dt.date(2017, 11, 12), end=dt.date(2017, 11, 12),
                                    extent=(44, 33, 47, 36), mag_min=7))
    assert ok and task.count == 1
    f = next(QgsVectorLayer(task.gpkg_path + "|layername=focal_mechanisms", "t", "ogr").getFeatures())
    assert f["event_id"] == "C201711121818A"
    assert f["mag"] == pytest.approx(7.44)
