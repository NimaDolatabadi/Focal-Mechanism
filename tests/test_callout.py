"""Beachballs outside an outline polygon with leader lines: placement, the task, the style and the dialog."""
import datetime as dt
import math
import random

import pytest
from qgis.core import (QgsCoordinateReferenceSystem, QgsExpression, QgsExpressionContext, QgsFeature, QgsFields,
                       QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsRenderContext, QgsVectorLayer)

from focal_mechanisms import callout, style
from focal_mechanisms.compat import MARKER_FOUR_POINTED_STAR
from focal_mechanisms.task import AXES_LAYER, SOURCE_LOCAL, FocalTask, _field

SIZE = dict(size_mode="magnitude", size=5.0, mag_lo=5.0, mag_hi=8.0, size_lo=3.0, size_hi=12.0)
SQUARE = QgsGeometry.fromWkt("POLYGON((0 0, 10 0, 10 10, 0 10, 0 0))")
# a U shape: a narrow bay between two arms, where balls must not face each other
U_SHAPE = QgsGeometry.fromWkt("POLYGON((0 0, 10 0, 10 6, 6 6, 6 2, 4 2, 4 6, 0 6, 0 0))")


def check_layout(outline, points, radii, centres, gap, pad, tol=1e-3):
    """No two balls overlap, and each keeps its gap from the outline (up to the buffer's curve approximation)."""
    for i, (c, r) in enumerate(zip(centres, radii)):
        assert QgsGeometry.fromPointXY(QgsPointXY(*c)).distance(outline) >= r + gap - tol, i
        for j in range(i):
            assert math.dist(c, centres[j]) >= r + radii[j] + pad * 0.5, (i, j)


def random_points(outline, n, seed=1):
    rnd = random.Random(seed)
    bb = outline.boundingBox()
    pts = []
    while len(pts) < n:
        p = (rnd.uniform(bb.xMinimum(), bb.xMaximum()), rnd.uniform(bb.yMinimum(), bb.yMaximum()))
        if outline.contains(QgsGeometry.fromPointXY(QgsPointXY(*p))):
            pts.append(p)
    return pts


# --- sizes -----------------------------------------------------------------

@pytest.mark.parametrize("mag", [4.0, 5.0, 6.3, 8.0, 9.1])
def test_size_at_matches_the_size_expression(mag):
    ctx = QgsExpressionContext()
    fields = QgsFields()
    fields.append(_field("mag", "float"))
    f = QgsFeature(fields)
    f.setAttributes([mag])
    ctx.setFeature(f)
    want = QgsExpression(style.size_expression(SIZE)).evaluate(ctx)
    assert callout.size_at(mag, SIZE) == pytest.approx(want)
    assert callout.size_at(mag, dict(SIZE, size_mode="fixed")) == 5.0


# --- spacing along the ring -------------------------------------------------

def test_spread_keeps_free_items_where_they_want_to_be():
    got = callout.spread_on_ring([10, 30, 50], [1, 1, 1], 100, 0.5)
    assert got == pytest.approx([10, 30, 50])


def test_spread_pushes_crowded_items_apart_symmetrically():
    got = callout.spread_on_ring([50, 50, 50], [1, 1, 1], 100, 0)
    assert got == pytest.approx([48, 50, 52])


def test_spread_across_the_start_of_the_ring():
    got = callout.spread_on_ring([99.5, 0.5], [1, 1], 100, 0)
    assert got == pytest.approx([99, 1])


def test_spread_fills_the_ring_evenly_when_it_is_tight():
    got = callout.spread_on_ring([0, 1, 2, 3], [1, 1, 1, 1], 8, 0)
    gaps = sorted((got[(k + 1) % 4] - got[k]) % 8 for k in range(4))
    assert gaps == pytest.approx([2, 2, 2, 2])


def test_spread_reports_items_that_do_not_fit():
    assert callout.spread_on_ring([0, 1, 2], [1, 1, 1], 5, 0) is None
    assert callout.spread_on_ring([], [], 5, 0) == []
    assert callout.spread_on_ring([7], [1], 5, 0) == [2]


# --- placement ----------------------------------------------------------------

@pytest.mark.parametrize("outline", [SQUARE, U_SHAPE], ids=["square", "u-shape"])
@pytest.mark.parametrize("n", [1, 2, 12, 60])
def test_place_outside_without_overlap(outline, n):
    pts = random_points(outline, n)
    radii = [0.15 + 0.1 * (k % 3) for k in range(n)]
    centres, distance = callout.place(outline, pts, radii, 0.3, 0.1)
    assert len(centres) == n
    assert distance >= 0.3 + max(radii) - 1e-9
    check_layout(outline, pts, radii, centres, 0.3, 0.1)


def test_place_puts_balls_next_to_their_events():
    pts = [(0.5, 5), (9.5, 5), (5, 0.5), (5, 9.5)]     # one event near the middle of each side
    centres, distance = callout.place(SQUARE, pts, [0.2] * 4, 0.3, 0.1)
    for p, c in zip(pts, centres):
        assert math.dist(p, c) == pytest.approx(0.5 + distance, abs=0.05)


def test_place_untangles_leader_lines():
    pts = random_points(SQUARE, 40, seed=7)
    centres, _ = callout.place(SQUARE, pts, [0.3] * 40, 0.3, 0.1)
    assert callout.crossings(pts, centres) == 0


def test_place_moves_the_ring_out_when_the_balls_do_not_fit():
    pts = random_points(SQUARE, 50)
    radii = [0.5] * 50                       # 50 balls of 1 unit need more than the 40-unit square around
    centres, distance = callout.place(SQUARE, pts, radii, 0.2, 0.1)
    assert distance > 0.2 + 0.5 + 1
    check_layout(SQUARE, pts, radii, centres, 0.2, 0.1)


def test_place_needs_an_outline():
    with pytest.raises(ValueError):
        callout.place(QgsGeometry(), [(0, 0)], [1], 1, 1)
    assert callout.place(SQUARE, [], [], 1, 1) == ([], 0.0)


# --- the task ---------------------------------------------------------------------

def callout_params(outline_wkt, units_per_mm=0.1):
    return dict(SIZE, outline_wkt=outline_wkt, crs_wkt=QgsCoordinateReferenceSystem("EPSG:4326").toWkt(),
                transform_context=QgsProject.instance().transformContext(), units_per_size=units_per_mm,
                units_per_mm=units_per_mm, gap_mm=2.0, spacing_mm=1.0)


def run(catalogue, tmp_path, outline_wkt, **kw):
    params = dict(csv_path=catalogue, source=SOURCE_LOCAL, start=dt.date(2000, 1, 1), end=dt.date(2002, 12, 31),
                  extent=None, polygon_wkt=None, mag_min=0, mag_max=10, depth_min=0, depth_max=1000,
                  out_dir=str(tmp_path), layer_name="callout", index_order="time", axes="PT",
                  callout=callout_params(outline_wkt))
    params.update(kw)
    task = FocalTask(params, None)
    assert task.run(), task.error
    balls = QgsVectorLayer(task.gpkg_path + "|layername=focal_mechanisms", "b", "ogr")
    axes = QgsVectorLayer(task.gpkg_path + "|layername=" + AXES_LAYER, "a", "ogr")
    assert balls.isValid() and axes.isValid()
    return task, balls, axes


def test_task_moves_the_beachballs_outside_the_outline(catalogue, tmp_path):
    outline = "POLYGON((30 30, 50 30, 50 40, 30 40, 30 30))"       # around the Iran-Iraq border event
    task, balls, axes = run(catalogue, tmp_path, outline, extent=(30, 30, 50, 40))
    assert task.count == 1 and task.callout_distance > 2
    f = next(balls.getFeatures())
    assert (f["epi_x"], f["epi_y"]) == pytest.approx((f["lon"], f["lat"]))
    ball = f.geometry().asPoint()
    assert QgsGeometry.fromPointXY(ball).distance(QgsGeometry.fromWkt(outline)) > 0.2
    for a in axes.getFeatures():                                 # axis points sit on the moved ball
        assert a.geometry().asPoint() == ball


def test_task_without_callout_keeps_epicentres(catalogue, tmp_path):
    task, balls, _ = run(catalogue, tmp_path, None, callout=None)
    assert balls.fields().indexOf("epi_x") < 0
    for f in balls.getFeatures():
        assert f.geometry().asPoint() == QgsPointXY(f["lon"], f["lat"])
    assert task.callout_distance is None


def test_task_keeps_balls_on_the_epicentres_side_of_the_dateline(catalogue, tmp_path):
    outline = "POLYGON((170 -25, 190 -25, 190 -10, 170 -10, 170 -25))"
    task, balls, _ = run(catalogue, tmp_path, outline, extent=(170, -25, 190, -10))
    assert task.count == 2
    for f in balls.getFeatures():
        assert abs(f.geometry().asPoint().x() - f["epi_x"]) < 20
        assert f["epi_x"] > 170                                   # Tonga's -175 is plotted as 185


def test_task_reports_an_outline_that_is_too_small_for_the_balls(catalogue, tmp_path, monkeypatch):
    monkeypatch.setattr(callout, "MAX_GROW_STEPS", 1)
    outline = "POLYGON((0 0, 0.001 0, 0.001 0.001, 0 0))"
    params = dict(csv_path=catalogue, source=SOURCE_LOCAL, start=dt.date(2000, 1, 1), end=dt.date(2002, 12, 31),
                  extent=None, polygon_wkt=None, mag_min=0, mag_max=10, depth_min=0, depth_max=1000,
                  out_dir=str(tmp_path), layer_name="x", index_order="time", axes="",
                  callout=dict(callout_params(outline, units_per_mm=100), gap_mm=0))
    task = FocalTask(params, None)
    assert not task.run()
    assert "do not fit" in task.error


# --- the style ----------------------------------------------------------------------

STYLE = dict(SIZE, unit="Millimeters", color_mode="mechanism", color="#000000", numbered=True,
             legend_template=style.DEFAULT_LEGEND_TEMPLATE, show_labels=True, label_size=8.0,
             axes_colors=dict(style.DEFAULT_AXIS_COLORS), axes_size=1.5, callout=True, leader_color="#123456",
             leader_width=0.3, epicentre_size=1.0)


@pytest.mark.parametrize("opts", [dict(), dict(numbered=False), dict(numbered=False, color_mode="single")],
                         ids=["numbered", "by-mechanism", "single"])
def test_callout_style_draws_line_dot_and_ball(catalogue, tmp_path, opts):
    _, balls, _ = run(catalogue, tmp_path, "POLYGON((30 30, 50 30, 50 40, 30 40, 30 30))", extent=(30, 30, 50, 40))
    style.apply_style(balls, dict(STYLE, **opts))
    r = balls.renderer()
    assert r.usingSymbolLevels()
    symbols = r.symbols(QgsRenderContext())
    assert symbols
    for sym in symbols:
        kinds = [sl.layerType() for sl in sym.symbolLayers()]
        assert kinds == ["GeometryGenerator", "GeometryGenerator", "SvgMarker"]
        leader, epi, ball = sym.symbolLayers()
        assert leader.geometryExpression() == style.LEADER_EXPRESSION
        assert epi.geometryExpression() == style.EPICENTRE_EXPRESSION
        assert (leader.renderingPass(), epi.renderingPass(), ball.renderingPass()) == (0, 1, 2)
        star = epi.subSymbol().symbolLayer(0)
        assert star.shape() == MARKER_FOUR_POINTED_STAR
        assert star.color().name() == "#000000" and star.size() == 1.0


def test_callout_style_without_epicentre_star(catalogue, tmp_path):
    _, balls, _ = run(catalogue, tmp_path, "POLYGON((30 30, 50 30, 50 40, 30 40, 30 30))", extent=(30, 30, 50, 40))
    style.apply_style(balls, dict(STYLE, numbered=False, color_mode="single", epicentre_size=0))
    sym = balls.renderer().symbol()
    assert [sl.layerType() for sl in sym.symbolLayers()] == ["GeometryGenerator", "SvgMarker"]


def test_leader_colour_is_transparent_without_a_feature():
    expr = QgsExpression(style.leader_color_expression("#123456"))
    assert expr.evaluate(QgsExpressionContext()) == "0,0,0,0"
    fields = QgsFields()
    fields.append(_field("epi_x", "float"))
    f = QgsFeature(fields)
    f.setAttributes([1.0])
    ctx = QgsExpressionContext()
    ctx.setFeature(f)
    assert expr.evaluate(ctx) == "18,52,86,255"



# --- the dialog -------------------------------------------------------------------------

@pytest.fixture
def dialog(catalogue, tmp_path):
    from test_plugin import FakeIface

    from focal_mechanisms.dialog import FocalDialog
    iface = FakeIface()
    iface.canvas.resize(800, 600)
    iface.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
    iface.canvas.setExtent(QgsRectangle(20, 20, 60, 50))
    runs = []
    dlg = FocalDialog(iface, lambda params, style_: runs.append((params, style_)))
    dlg.runs = runs
    dlg.db_mode.setCurrentIndex(dlg.db_mode.findData("local"))
    dlg.csv.setFilePath(catalogue)
    dlg.source.setCurrentIndex(dlg.source.findData(SOURCE_LOCAL))
    dlg.extent.setOutputExtentFromUser(QgsRectangle(30, 30, 50, 40), dlg.extent.outputCrs())
    dlg.out_dir.setFilePath(str(tmp_path / "out"))
    yield dlg
    dlg.deleteLater()


@pytest.fixture
def outline_layer():
    lyr = QgsVectorLayer("Polygon?crs=EPSG:4326", "outline", "memory")
    f = QgsFeature()
    f.setGeometry(QgsGeometry.fromWkt("POLYGON((30 30, 50 30, 50 40, 30 40, 30 30))"))
    lyr.dataProvider().addFeatures([f])
    QgsProject.instance().addMapLayer(lyr)
    yield lyr
    QgsProject.instance().removeMapLayer(lyr.id())


def test_dialog_builds_callout_parameters(dialog, outline_layer):
    dialog.callout_box.setChecked(True)
    dialog.outline.setLayer(outline_layer)
    dialog.callout_gap.setValue(3)
    dialog._run()
    assert len(dialog.runs) == 1
    params, st = dialog.runs[0]
    c = params["callout"]
    assert QgsGeometry.fromWkt(c["outline_wkt"]).area() == pytest.approx(200)
    assert c["gap_mm"] == 3 and c["units_per_mm"] > 0 and c["units_per_size"] == pytest.approx(c["units_per_mm"])
    assert st["leader_color"].startswith("#") and st["epicentre_size"] > 0
    # the task accepts what the dialog built
    task = FocalTask(params, None)
    assert task.run(), task.error


def test_dialog_without_callout(dialog):
    dialog.callout_box.setChecked(False)
    dialog._run()
    assert dialog.runs[0][0]["callout"] is None


def test_dialog_needs_an_outline_layer(dialog):
    dialog.callout_box.setChecked(True)
    dialog.outline.setLayer(None)
    warnings = []
    dialog._error = warnings.append
    dialog._run()
    assert dialog.runs == [] and "outline" in warnings[0]
