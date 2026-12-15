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


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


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


def _unproject(x, y):
    rr = min(math.hypot(x, y), 1.0)
    plunge = math.pi / 2 - 2 * math.asin(rr / math.sqrt(2.0))
    az = math.atan2(x, y)
    return (math.cos(plunge) * math.cos(az), math.cos(plunge) * math.sin(az), math.sin(plunge))


def _disk():
    pts = [QgsPointXY(math.sin(2 * math.pi * i / _N_CIRCLE), math.cos(2 * math.pi * i / _N_CIRCLE))
           for i in range(_N_CIRCLE)]
    return QgsGeometry.fromPolygonXY([pts + [pts[0]]])


def _half(v, disk):
    """Part of the disk where dot(v, r) > 0 (r on the lower hemisphere)."""
    a = _cross(v, (0.0, 0.0, 1.0))
    if math.hypot(a[0], a[1]) < 1e-9:           # horizontal plane
        return disk if v[2] > 0 else QgsGeometry()
    a = _unit(a)
    b = _cross(v, a)
    if b[2] < 0:
        b = (-b[0], -b[1], -b[2])
    pts = []
    for i in range(_N_ARC + 1):
        t = math.pi * i / _N_ARC
        c, s = math.cos(t), math.sin(t)
        x, y = _project((c * a[0] + s * b[0], c * a[1] + s * b[1], c * a[2] + s * b[2]))
        pts.append(QgsPointXY(x, y))
    # close along the outer circle from the arc end (-a) back to the start (a)
    az0 = math.atan2(-a[1], -a[0])
    for i in range(1, _N_CIRCLE // 2):
        az = az0 + math.pi * i / (_N_CIRCLE // 2)
        pts.append(QgsPointXY(math.sin(az), math.cos(az)))
    pts.append(pts[0])
    poly = QgsGeometry.fromPolygonXY([pts]).makeValid()
    p = poly.pointOnSurface().asPoint()
    if _dot(v, _unproject(p.x(), p.y())) < 0:
        poly = disk.difference(poly)
    return poly.intersection(disk)


def compressional_geometry(strike, dip, rake):
    """QgsGeometry (unit disk coordinates, y = north) of the compressional quadrants."""
    n, d = normal_and_slip(strike, dip, rake)
    disk = _disk()
    hn, hd = _half(n, disk), _half(d, disk)
    pos = hn.intersection(hd)
    neg = disk.difference(hn.combine(hd))
    return pos.combine(neg)


def mechanism_type(strike, dip, rake):
    """Classify by P/T/B axis plunges (Frohlich-style)."""
    n, d = normal_and_slip(strike, dip, rake)
    t = _unit((n[0] + d[0], n[1] + d[1], n[2] + d[2]))
    p = _unit((n[0] - d[0], n[1] - d[1], n[2] - d[2]))
    b = _cross(n, d)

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


def beachball_svg(strike, dip, rake, color="#000000", outline="#000000"):
    """SVG text. Uses QGIS SVG parameters so fill/outline colours stay editable in QGIS."""
    cx = cy = 50.0
    rad = 48.0
    geom = compressional_geometry(strike, dip, rake)
    path = _path(geom, cx, cy, rad) if not geom.isEmpty() else ""
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100" viewBox="0 0 100 100">\n'
        f'<circle cx="{cx}" cy="{cy}" r="{rad}" fill="#ffffff" stroke="none"/>\n'
        + (f'<path d="{path}" fill="param(fill) {color}" fill-rule="evenodd" stroke="none"/>\n' if path else "")
        + f'<circle cx="{cx}" cy="{cy}" r="{rad}" fill="none" stroke="param(outline) {outline}" stroke-width="1.6"/>\n'
        '</svg>\n'
    )
