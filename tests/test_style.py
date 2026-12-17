"""Symbology: legend text, size expressions, renderers and the principal-axes style."""
import datetime as dt

import pytest
from conftest import SAMPLE_EVENTS
from qgis.core import (QgsCategorizedSymbolRenderer, QgsExpression, QgsExpressionContext, QgsSingleSymbolRenderer,
                       QgsVectorLayer)

from focal_mechanisms import style
from focal_mechanisms.task import AXES_LAYER, SOURCE_LOCAL, FocalTask

STYLE = dict(size_mode="magnitude", size=5.0, mag_lo=5.0, mag_hi=8.0, size_lo=3.0, size_hi=12.0,
             unit="Millimeters", color_mode="single", color="#000000", numbered=True,
             legend_template=style.DEFAULT_LEGEND_TEMPLATE, show_labels=True, label_size=8.0,
             axes_colors=dict(style.DEFAULT_AXIS_COLORS), axes_size=1.5)


@pytest.fixture
def layers(catalogue, tmp_path):
    params = dict(csv_path=catalogue, source=SOURCE_LOCAL, start=dt.date(2000, 1, 1), end=dt.date(2002, 12, 31),
                  extent=None, polygon_wkt=None, mag_min=0, mag_max=10, depth_min=0, depth_max=1000,
                  out_dir=str(tmp_path), layer_name="styled", index_order="time", axes="PTB")
    task = FocalTask(params, None)
    assert task.run(), task.error
    beachballs = QgsVectorLayer(task.gpkg_path + "|layername=focal_mechanisms", "b", "ogr")
    axes = QgsVectorLayer(task.gpkg_path + "|layername=" + AXES_LAYER, "a", "ogr")
    assert beachballs.isValid() and axes.isValid()
    return beachballs, axes


def test_check_template():
    assert style.check_template(style.DEFAULT_LEGEND_TEMPLATE) is None
    assert style.check_template("{idx}. {date} {time} M{mag:.1f} {depth:.0f} km {region} {mech}") is None
    assert "Unknown field" in style.check_template("{idx} {nope}")
    assert "Invalid legend text" in style.check_template("{mag:.1q}")
    assert "Invalid legend text" in style.check_template("{idx")


def test_legend_label(layers):
    f = next(f for f in layers[0].getFeatures() if f["idx"] == 1)
    assert style.legend_label(f) == "1   2000-01-01   Mw 6.6"
    assert style.legend_label(f, "{idx}. {time} {region} {mech} {depth:.0f} km") == \
        "1. 00:00:00 HONSHU, JAPAN Thrust 30 km"
    assert style.legend_label(f, "{bad}") == "1   2000-01-01   Mw 6.6"     # falls back to the default


def test_size_expression():
    assert style.size_expression(dict(STYLE, size_mode="fixed")) is None
    expr = style.size_expression(STYLE)
    assert expr == 'scale_linear("mag", 5, 8, 3, 12)'
    assert not QgsExpression(expr).hasParserError()


def evaluate(expr, **fields):
    e = QgsExpression(expr)
    for k, v in fields.items():
        e = QgsExpression(e.expression().replace('"%s"' % k, repr(v)))
    return e.evaluate(QgsExpressionContext())


def test_axis_offset_expression():
    fixed = dict(STYLE, size_mode="fixed", size=10.0)
    assert evaluate(style.axis_offset_expression(fixed), ball_x=1.0, ball_y=0.5) == pytest.approx([4.8, -2.4])
    # magnitude scaling: Mw 8 gives 12 mm, so the rim is 0.48 * 12 = 5.76 mm away
    assert evaluate(style.axis_offset_expression(STYLE), mag=8.0, ball_x=0.0, ball_y=1.0) == \
        pytest.approx([0.0, -5.76])


def test_numbered_style_has_one_entry_per_event(layers):
    layer = layers[0]
    style.apply_style(layer, STYLE)
    r = layer.renderer()
    assert isinstance(r, QgsCategorizedSymbolRenderer) and r.classAttribute() == "idx"
    cats = r.categories()
    assert [c.value() for c in cats] == list(range(1, len(SAMPLE_EVENTS) + 1))
    assert cats[0].label() == "1   2000-01-01   Mw 6.6"
    assert r.orderByEnabled()
    assert layer.labelsEnabled()


def test_numbered_style_without_map_labels(layers):
    layer = layers[0]
    style.apply_style(layer, dict(STYLE, show_labels=False))
    assert not layer.labelsEnabled()


def test_numbered_style_coloured_by_mechanism(layers):
    layer = layers[0]
    style.apply_style(layer, dict(STYLE, color_mode="mechanism"))
    cats = layer.renderer().categories()
    thrust = next(c for c in cats if c.value() == 1)     # the Japan event is a thrust
    assert thrust.symbol().symbolLayer(0).fillColor().name() == style.MECH_COLORS["Thrust"]


def test_style_by_mechanism_without_numbers(layers):
    layer = layers[0]
    style.apply_style(layer, dict(STYLE, numbered=False, color_mode="mechanism"))
    r = layer.renderer()
    assert isinstance(r, QgsCategorizedSymbolRenderer) and r.classAttribute() == "mech_type"
    assert [c.label() for c in r.categories()] == list(style.MECH_COLORS)
    assert not layer.labelsEnabled()


def test_single_symbol_style(layers):
    layer = layers[0]
    style.apply_style(layer, dict(STYLE, numbered=False, size_mode="fixed", color="#ff0000"))
    r = layer.renderer()
    assert isinstance(r, QgsSingleSymbolRenderer)
    sym = r.symbol()
    assert sym.size() == 5.0
    assert sym.symbolLayer(0).fillColor().name() == "#ff0000"


@pytest.mark.parametrize("unit", [u[0] for u in style.UNITS])
def test_every_size_unit_is_supported(layers, unit):
    style.apply_style(layers[0], dict(STYLE, unit=unit))


def test_axes_style(layers):
    axes = layers[1]
    style.apply_axes_style(axes, dict(STYLE, axes="PT", axes_colors={"P": "#0000ff", "T": "#ff0000",
                                                                      "B": "#00ff00"}))
    r = axes.renderer()
    assert r.classAttribute() == "axis"
    assert [(c.value(), c.label()) for c in r.categories()] == [("P", "P axis"), ("T", "T axis")]
    assert r.categories()[1].symbol().color().name() == "#ff0000"
