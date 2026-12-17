"""Double-couple beachball geometry and SVG rendering.

Lower-hemisphere, equal-area (Schmidt) projection. Coordinates are
North-East-Down (Aki & Richards). Polygons are built with QgsGeometry so the
plugin needs no extra Python packages (no obspy / matplotlib).
"""
import math

from qgis.core import QgsGeometry, QgsPointXY

from .compat import GEOMETRY_POLYGON

_N_CIRCLE = 180   # vertices of the outer circle
_N_ARC = 90       # vertices of each nodal-plane arc


def _unit(v):
    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    return (v[0] / n, v[1] / n, v[2] / n)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def normal_and_slip(strike, dip, rake):
    """Fault normal n and slip vector d (NED) for a nodal plane, in degrees."""
    dip = min(max(dip, 0.05), 90.0)
    s, d, r = math.radians(strike), math.radians(dip), math.radians(rake)
    n = (-math.sin(d) * math.sin(s), math.sin(d) * math.cos(s), -math.cos(d))
    sl = (math.cos(r) * math.cos(s) + math.cos(d) * math.sin(r) * math.sin(s),
          math.cos(r) * math.sin(s) - math.cos(d) * math.sin(r) * math.cos(s),
          -math.sin(r) * math.sin(d))
    return _unit(n), _unit(sl)


def _project(v):
    """NED unit vector -> (x=east, y=north) in the unit disk (lower hemisphere)."""
    if v[2] < 0:
        v = (-v[0], -v[1], -v[2])
    plunge = math.asin(max(-1.0, min(1.0, v[2])))
    az = math.atan2(v[1], v[0])
    rr = math.sqrt(2.0) * math.sin((math.pi / 2 - plunge) / 2)
    return rr * math.sin(az), rr * math.cos(az)


def _disk():
    pts = [QgsPointXY(math.sin(2 * math.pi * i / _N_CIRCLE), math.cos(2 * math.pi * i / _N_CIRCLE))
           for i in range(_N_CIRCLE)]
    return QgsGeometry.fromPolygonXY([pts + [pts[0]]])


def _half(v, disk):
    """Part of the disk where dot(v, r) > 0 (r on the lower hemisphere).

    Built directly, with no inside/outside guess: the rim semicircle whose horizontal directions h have
    dot(v, h) > 0, then back along the nodal-plane great circle. The rim reuses the disk's own vertices so
    later overlay operations leave no slivers along the edge.
    """
    if math.hypot(v[0], v[1]) < 1e-9:           # horizontal plane
        return disk if v[2] > 0 else QgsGeometry()
    az_v = math.atan2(v[1], v[0])               # azimuth (from north, towards east) of v's horizontal part
    az0, az1 = az_v - math.pi / 2, az_v + math.pi / 2
    step = 2 * math.pi / _N_CIRCLE
    pts = [QgsPointXY(math.sin(az0), math.cos(az0))]
    k = math.floor(az0 / step) + 1
    while k * step < az1 - 1e-9:
        if k * step > az0 + 1e-9:
            az = k * step
            pts.append(QgsPointXY(math.sin(az), math.cos(az)))
        k += 1
    # great circle normal to v from e1 (rim at az1) through its lowest point to -e1 (rim at az0)
    e1 = (math.cos(az1), math.sin(az1), 0.0)
    b = _unit(_cross(v, e1))
    if b[2] < 0:
        b = (-b[0], -b[1], -b[2])
    for i in range(_N_ARC + 1):
        t = math.pi * i / _N_ARC
        c, si = math.cos(t), math.sin(t)
        x, y = _project((c * e1[0] + si * b[0], c * e1[1] + si * b[1], c * e1[2] + si * b[2]))
        pts.append(QgsPointXY(x, y))
    pts[-1] = pts[0]                            # the arc ends exactly where the rim started
    return QgsGeometry.fromPolygonXY([pts]).makeValid().intersection(disk)


def compressional_geometry(strike, dip, rake):
    """QgsGeometry (unit disk coordinates, y = north) of the compressional quadrants."""
    n, d = normal_and_slip(strike, dip, rake)
    disk = _disk()
    hn, hd = _half(n, disk), _half(d, disk)
    # a horizontal nodal plane gives an empty half: overlay ops with an empty geometry are unreliable
    if hn.isEmpty() or hd.isEmpty():
        other = hd if hn.isEmpty() else hn
        return disk.difference(other) if not other.isEmpty() else disk
    pos = hn.intersection(hd)
    neg = disk.difference(hn.combine(hd))
    return pos.combine(neg)


def principal_axes(strike, dip, rake):
    """P, T and B axes as NED unit vectors (P = n - d, T = n + d, B = n x d)."""
    n, d = normal_and_slip(strike, dip, rake)
    p = _unit((n[0] - d[0], n[1] - d[1], n[2] - d[2]))
    t = _unit((n[0] + d[0], n[1] + d[1], n[2] + d[2]))
    return p, t, _unit(_cross(n, d))


def trend_plunge(v):
    """(trend, plunge) in degrees of an axis, pointing into the lower hemisphere."""
    if v[2] < 0:
        v = (-v[0], -v[1], -v[2])
    plunge = math.degrees(math.asin(min(1.0, v[2])))
    trend = math.degrees(math.atan2(v[1], v[0])) % 360.0
    return round(trend, 1) % 360.0, round(plunge, 1)


def mechanism_type(strike, dip, rake):
    """Classify by P/T/B axis plunges (Frohlich-style)."""
    p, t, b = principal_axes(strike, dip, rake)

    def pl(v):
        return math.degrees(math.asin(min(1.0, abs(v[2]))))

    if pl(t) >= 50:
        return "Thrust"
    if pl(p) >= 60:
        return "Normal"
    if pl(b) >= 60:
        return "Strike-slip"
    return "Oblique"


def _path(geom, cx, cy, rad):
    parts, polys = [], []
    for g in geom.asGeometryCollection():      # drops stray points/lines from overlay ops
        if g.type() == GEOMETRY_POLYGON:
            polys.extend(g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()])
    for poly in polys:
        for ring in poly:
            if len(ring) < 3:
                continue
            coords = " L".join("%.2f %.2f" % (cx + rad * p.x(), cy - rad * p.y()) for p in ring[:-1])
            parts.append("M" + coords + " Z")
    return " ".join(parts)


AXES_OPTIONS = ("", "pt", "ptb")    # none, P and T, P T and B
# axis letters as strokes centred on (0, 0): no fonts, so they look the same on every platform
_GLYPHS = {"P": "M-2.8 5 V-5 H0.6 A2.7 2.6 0 0 1 0.6 0.2 H-2.8",
           "T": "M-3.4 -5 H3.4 M0 -5 V5",
           "B": "M-2.8 5 V-5 H0.2 A2.4 2.4 0 0 1 0.2 -0.2 M-2.8 -0.2 H0.6 A2.6 2.6 0 0 1 0.6 5 H-2.8"}


def _axes_svg(strike, dip, rake, axes, cx, cy, rad, outline):
    """Markers for the principal axes: a small white disk with the axis letter, readable on any fill colour."""
    p, t, b = principal_axes(strike, dip, rake)
    marks = [("P", p), ("T", t)] + ([("B", b)] if "b" in axes else [])
    mr = 7.5                      # marker radius in the 100 x 100 viewBox
    out = []
    for letter, v in marks:
        x, y = _project(v)
        r = math.hypot(x, y)
        lim = (rad - mr) / rad    # keep horizontal axes inside the ball
        if r > lim:
            x, y = x * lim / r, y * lim / r
        px, py = cx + rad * x, cy - rad * y
        out.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="{mr}" fill="#ffffff" '
                   f'stroke="param(outline) {outline}" stroke-width="1.2"/>\n'
                   f'<path transform="translate({px:.2f} {py:.2f})" d="{_GLYPHS[letter]}" fill="none" '
                   f'stroke="param(outline) {outline}" stroke-width="1.9" stroke-linejoin="round"/>\n')
    return "".join(out)


def beachball_svg(strike, dip, rake, color="#000000", outline="#000000", axes=""):
    """SVG text. Uses QGIS SVG parameters so fill/outline colours stay editable in QGIS.
    axes: "" (none), "pt" (P and T axes) or "ptb" (P, T and B axes)."""
    cx = cy = 50.0
    rad = 48.0
    geom = compressional_geometry(strike, dip, rake)
    path = _path(geom, cx, cy, rad) if not geom.isEmpty() else ""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">\n'
        f'<circle cx="{cx}" cy="{cy}" r="{rad}" fill="#ffffff" stroke="none"/>\n'
        + (f'<path d="{path}" fill="param(fill) {color}" fill-rule="evenodd" stroke="none"/>\n' if path else "")
        + f'<circle cx="{cx}" cy="{cy}" r="{rad}" fill="none" stroke="param(outline) {outline}" stroke-width="1.6"/>\n'
        + (_axes_svg(strike, dip, rake, axes, cx, cy, rad, outline) if axes else "")
        + '</svg>\n'
    )
