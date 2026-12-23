"""Symbology for the focal-mechanism layer."""
from qgis.core import (Qgis, QgsCategorizedSymbolRenderer, QgsFeatureRequest, QgsGeometryGeneratorSymbolLayer,
                       QgsLineSymbol, QgsMarkerSymbol, QgsPalLayerSettings, QgsSimpleLineSymbolLayer,
                       QgsProperty, QgsRendererCategory, QgsSimpleMarkerSymbolLayer, QgsSingleSymbolRenderer,
                       QgsSvgMarkerSymbolLayer,
                       QgsSymbolLayer, QgsTextBufferSettings, QgsTextFormat,
                       QgsVectorLayerSimpleLabeling)
from qgis.PyQt.QtGui import QColor, QFont

from .beachball import BALL_RADIUS
from .compat import LABEL_AROUND_POINT, MARKER_FOUR_POINTED_STAR

MECH_COLORS = {"Thrust": "#c0392b", "Normal": "#1f5fbf", "Strike-slip": "#2e8b57", "Oblique": "#7d3c98"}

# label -> (Qgis.RenderUnit name, legacy QgsUnitTypes name)
UNITS = [("Millimeters", "Millimeters", "RenderMillimeters"),
         ("Points", "Points", "RenderPoints"),
         ("Pixels", "Pixels", "RenderPixels"),
         ("Map units", "MapUnits", "RenderMapUnits"),
         ("Meters at scale", "MetersInMapUnits", "RenderMetersInMapUnits")]


def _unit(label):
    for lab, new, old in UNITS:
        if lab == label:
            if hasattr(Qgis, "RenderUnit"):
                return getattr(Qgis.RenderUnit, new)
            from qgis.core import QgsUnitTypes   # QGIS < 3.30
            return getattr(QgsUnitTypes, old)
    raise ValueError(label)


def _prop(name):
    if hasattr(QgsSymbolLayer, "Property"):
        return getattr(QgsSymbolLayer.Property, name)
    return getattr(QgsSymbolLayer, "Property" + name)


def size_expression(opts):
    if opts["size_mode"] == "fixed":
        return None
    return "scale_linear(\"mag\", %g, %g, %g, %g)" % (opts["mag_lo"], opts["mag_hi"], opts["size_lo"],
                                                       opts["size_hi"])


# with leader lines: rendering passes, so every line is drawn below every epicentre star and every ball
PASS_LEADER, PASS_EPICENTRE, PASS_BALL = 0, 1, 2
EPICENTRE_SIZE = 2.5     # mm, the black four-pointed star at the epicentre
LEADER_EXPRESSION = 'make_line(make_point("epi_x", "epi_y"), $geometry)'
EPICENTRE_EXPRESSION = 'make_point("epi_x", "epi_y")'


def leader_color_expression(color):
    """Leader line colour, transparent in legend and symbol previews (they have no feature), which would
    otherwise draw a line through the beachball's legend icon."""
    c = QColor(color)
    return "if(map_exist(attributes(), 'epi_x'), '%d,%d,%d,%d', '0,0,0,0')" % (c.red(), c.green(), c.blue(),
                                                                               c.alpha())


def _leader_layers(opts):
    """Geometry-generator layers drawing the leader line and the epicentre marker (a black four-pointed
    star) of a displaced beachball."""
    line = QgsSimpleLineSymbolLayer(QColor(opts.get("leader_color", "#404040")), opts.get("leader_width", 0.25))
    line.setWidthUnit(_unit("Millimeters"))
    color_expr = leader_color_expression(opts.get("leader_color", "#404040"))
    line.setDataDefinedProperty(_prop("StrokeColor"), QgsProperty.fromExpression(color_expr))
    leader = QgsGeometryGeneratorSymbolLayer.create({"geometryModifier": LEADER_EXPRESSION, "SymbolType": "Line"})
    lsym = QgsLineSymbol()
    lsym.changeSymbolLayer(0, line)
    leader.setSubSymbol(lsym)
    leader.setRenderingPass(PASS_LEADER)
    layers = [leader]
    if opts.get("epicentre_size", EPICENTRE_SIZE) > 0:
        star = QgsSimpleMarkerSymbolLayer(MARKER_FOUR_POINTED_STAR)
        star.setColor(QColor("#000000"))
        star.setStrokeColor(QColor("#000000"))
        star.setStrokeWidth(0.1)
        star.setStrokeWidthUnit(_unit("Millimeters"))
        star.setSize(opts.get("epicentre_size", EPICENTRE_SIZE))
        star.setSizeUnit(_unit("Millimeters"))
        ssym = QgsMarkerSymbol()
        ssym.changeSymbolLayer(0, star)
        epi = QgsGeometryGeneratorSymbolLayer.create({"geometryModifier": EPICENTRE_EXPRESSION,
                                                      "SymbolType": "Marker"})
        epi.setSubSymbol(ssym)
        epi.setRenderingPass(PASS_EPICENTRE)
        layers.append(epi)
    return layers


def _symbol(default_svg, color, opts):
    sl = QgsSvgMarkerSymbolLayer(default_svg)
    sl.setFillColor(QColor(color))
    sl.setStrokeColor(QColor("#000000"))
    sl.setDataDefinedProperty(_prop("Name"), QgsProperty.fromField("svg_path"))
    sym = QgsMarkerSymbol()
    sym.changeSymbolLayer(0, sl)
    sym.setSizeUnit(_unit(opts["unit"]))
    sym.setSize(opts["size"] if opts["size_mode"] == "fixed" else opts["size_lo"])
    sexpr = size_expression(opts)
    if sexpr:
        sym.setDataDefinedSize(QgsProperty.fromExpression(sexpr))
    if opts.get("callout"):
        sl.setRenderingPass(PASS_BALL)
        for k, extra in enumerate(_leader_layers(opts)):    # below the ball in the symbol, too
            sym.insertSymbolLayer(k, extra)
    return sym


DEFAULT_LEGEND_TEMPLATE = "{idx}   {date}   {mag_type} {mag:.1f}"
TEMPLATE_FIELDS = "{idx} {date} {time} {mag} {mag_type} {depth} {lat} {lon} {region} {event_id} {mech}"


def legend_label(feature, template=DEFAULT_LEGEND_TEMPLATE):
    """Legend text of one event from a str.format template, e.g. "{idx}  {date}  Mw {mag:.1f}"."""
    t = feature["time_utc"]
    values = dict(idx=feature["idx"], date=feature["date"], mag=feature["mag"],
                  mag_type=feature["mag_type"] or "Mw", depth=feature["depth_km"], lat=feature["lat"],
                  lon=feature["lon"], region=feature["region"] or "", event_id=feature["event_id"],
                  mech=feature["mech_type"],
                  time=t.toString("HH:mm:ss") if hasattr(t, "toString") else "")
    try:
        return template.format(**values)
    except (KeyError, ValueError, IndexError, TypeError):
        return DEFAULT_LEGEND_TEMPLATE.format(**values)


def check_template(template):
    """Error message for an unusable template, or None."""
    vals = dict(idx=1, date="2000-01-01", time="00:00:00", mag=6.0, mag_type="Mw", depth=10.0, lat=0.0,
                lon=0.0, region="X", event_id="X", mech="Thrust")
    try:
        template.format(**vals)
    except KeyError as ex:
        return "Unknown field %s in legend text. Available: %s" % (ex, TEMPLATE_FIELDS)
    except (ValueError, IndexError, TypeError) as ex:
        return "Invalid legend text: %s" % ex
    return None


def _event_color(feature, opts):
    if opts["color_mode"] == "mechanism":
        return MECH_COLORS.get(feature["mech_type"], opts["color"])
    return opts["color"]


def apply_labels(layer, font_size=8.0):
    """Index number next to each beachball (white halo, placed around the symbol)."""
    fmt = QgsTextFormat()
    font = QFont()
    font.setBold(True)
    fmt.setFont(font)
    fmt.setSize(font_size)
    fmt.setColor(QColor("#000000"))
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(0.8)
    buf.setColor(QColor("#ffffff"))
    fmt.setBuffer(buf)
    pal = QgsPalLayerSettings()
    pal.fieldName = "idx"
    pal.setFormat(fmt)
    pal.placement = LABEL_AROUND_POINT
    pal.dist = 0.3
    pal.displayAll = True                # every index must be visible for the legend to be usable
    layer.setLabeling(QgsVectorLayerSimpleLabeling(pal))
    layer.setLabelsEnabled(True)


def apply_style(layer, opts):
    """opts: size_mode ('fixed'|'magnitude'), size, mag_lo, mag_hi, size_lo, size_hi, unit (label),
    color_mode ('single'|'mechanism'), color (hex), numbered (bool), label_size (pt),
    legend_template (str.format text), show_labels (bool), callout (bool: the layer's points are displaced
    beachballs with epi_x / epi_y fields), leader_color (hex), leader_width (mm), epicentre_size (mm, 0 for
    no star)."""
    first = next(layer.getFeatures(), None)
    default_svg = first["svg_path"] if first is not None else ""
    numbered = opts.get("numbered") and layer.fields().indexOf("idx") >= 0
    if numbered:
        # one category per event: the legend lists every beachball as "index  date  Mw"
        req = QgsFeatureRequest().addOrderBy('"idx"')
        cats = [QgsRendererCategory(f["idx"], _symbol(f["svg_path"], _event_color(f, opts), opts),
                                    legend_label(f, opts.get("legend_template") or DEFAULT_LEGEND_TEMPLATE))
                for f in layer.getFeatures(req)]
        renderer = QgsCategorizedSymbolRenderer("idx", cats)
    elif opts["color_mode"] == "mechanism":
        cats = [QgsRendererCategory(name, _symbol(default_svg, col, opts), name)
                for name, col in MECH_COLORS.items()]
        renderer = QgsCategorizedSymbolRenderer("mech_type", cats)
    else:
        renderer = QgsSingleSymbolRenderer(_symbol(default_svg, opts["color"], opts))
    # draw big events first so small ones stay visible on top
    renderer.setOrderBy(QgsFeatureRequest.OrderBy([QgsFeatureRequest.OrderByClause('"mag"', False)]))
    renderer.setOrderByEnabled(True)
    if opts.get("callout"):
        renderer.setUsingSymbolLevels(True)
    layer.setRenderer(renderer)
    if numbered and opts.get("show_labels", True):
        apply_labels(layer, opts.get("label_size", 8.0))
    else:
        layer.setLabelsEnabled(False)
    layer.triggerRepaint()


AXIS_NAMES = {"P": "P axis", "T": "T axis", "B": "B axis"}
DEFAULT_AXIS_COLORS = {"P": "#1f78b4", "T": "#e31a1c", "B": "#33a02c"}


def axis_offset_expression(opts):
    """Offset of an axis point from the event, in the beachball's units: the point lands on the ball at its
    lower-hemisphere projection (ball_x east, ball_y north on the unit disk; screen y points down)."""
    size = size_expression(opts) or "%g" % opts["size"]
    r = "(%g * (%s))" % (BALL_RADIUS, size)
    return 'array(%s * "ball_x", -%s * "ball_y")' % (r, r)


def apply_axes_style(layer, opts):
    """One category per principal axis: a dot of the chosen colour, listed in the legend as "P axis" etc.
    opts as for apply_style, plus axes ("PTB" subset), axes_colors {axis: hex}, axes_size (mm)."""
    colors = opts.get("axes_colors") or DEFAULT_AXIS_COLORS
    offset = QgsProperty.fromExpression(axis_offset_expression(opts))
    cats = []
    for k in "PTB":
        if k not in opts.get("axes", "PTB"):
            continue
        sl = QgsSimpleMarkerSymbolLayer()
        sl.setColor(QColor(colors.get(k, DEFAULT_AXIS_COLORS[k])))
        sl.setStrokeColor(QColor("#000000"))
        sl.setStrokeWidth(0.15)
        sl.setStrokeWidthUnit(_unit("Millimeters"))
        sl.setSize(opts.get("axes_size", 1.5))
        sl.setSizeUnit(_unit("Millimeters"))
        sl.setOffsetUnit(_unit(opts["unit"]))
        sl.setDataDefinedProperty(_prop("Offset"), offset)
        sym = QgsMarkerSymbol()
        sym.changeSymbolLayer(0, sl)
        cats.append(QgsRendererCategory(k, sym, AXIS_NAMES[k]))
    layer.setRenderer(QgsCategorizedSymbolRenderer("axis", cats))
    layer.setLabelsEnabled(False)
    layer.triggerRepaint()
