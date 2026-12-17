"""Beachball geometry: nodal planes, principal axes, classification and the SVG symbol."""
import csv
import math
import random
import xml.etree.ElementTree as ET

import pytest
from conftest import DATA_CSV
from qgis.core import QgsPointXY

from focal_mechanisms import beachball as bb

KNOWN = [(0, 45, 90), (0, 45, -90), (0, 90, 0), (0, 45, 45), (30, 60, 45), (200, 90, 90), (10, 90, -90),
         (123, 17, -150), (77, 0, 30), (300, 89.9, 179), (45, 30, 180), (0, 90, 180), (90, 0.05, -90)]
_rng = random.Random(1962)
RANDOM = [(_rng.uniform(0, 360), _rng.uniform(0, 90), _rng.uniform(-180, 180)) for _ in range(150)]
ALL = KNOWN + RANDOM


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def norm(v):
    return math.sqrt(dot(v, v))


def axis_angle(a, b):
    """Angle in degrees between two axes (lines, so the sign of the vectors does not matter)."""
    return math.degrees(math.acos(min(1.0, abs(dot(a, b)) / (norm(a) * norm(b)))))


def ned(trend, plunge):
    t, p = math.radians(trend), math.radians(plunge)
    return (math.cos(p) * math.cos(t), math.cos(p) * math.sin(t), math.sin(p))


@pytest.mark.parametrize("mech", ALL)
def test_normal_and_slip_are_orthonormal(mech):
    n, d = bb.normal_and_slip(*mech)
    assert norm(n) == pytest.approx(1)
    assert norm(d) == pytest.approx(1)
    assert dot(n, d) == pytest.approx(0, abs=1e-12)
    assert n[2] <= 1e-12          # the normal points up, out of the hanging wall


def test_slip_direction_follows_rake():
    assert bb.normal_and_slip(0, 45, 90)[1][2] < 0     # reverse: hanging wall moves up
    assert bb.normal_and_slip(0, 45, -90)[1][2] > 0    # normal: hanging wall moves down
    assert bb.normal_and_slip(0, 90, 0)[1] == pytest.approx((1, 0, 0))   # rake 0 slips along strike


@pytest.mark.parametrize("mech", ALL)
def test_principal_axes_are_orthonormal(mech):
    p, t, b = bb.principal_axes(*mech)
    for v in (p, t, b):
        assert norm(v) == pytest.approx(1)
    assert dot(p, t) == pytest.approx(0, abs=1e-9)
    assert dot(p, b) == pytest.approx(0, abs=1e-9)
    assert dot(t, b) == pytest.approx(0, abs=1e-9)


def test_axes_of_pure_mechanisms():
    p, t, _ = bb.principal_axes(0, 45, 90)                  # pure thrust on a N-S plane
    assert bb.trend_plunge(t)[1] == pytest.approx(90)
    assert bb.trend_plunge(p) == pytest.approx((270, 0))
    p, t, _ = bb.principal_axes(0, 45, -90)                 # pure normal fault
    assert bb.trend_plunge(p)[1] == pytest.approx(90)
    assert bb.trend_plunge(t) == pytest.approx((270, 0))
    p, t, b = bb.principal_axes(0, 90, 0)                   # vertical N-S strike-slip fault
    assert bb.trend_plunge(b)[1] == pytest.approx(90)
    assert bb.trend_plunge(p) == pytest.approx((315, 0))
    assert bb.trend_plunge(t) == pytest.approx((225, 0))


@pytest.mark.parametrize("mech, expected", [
    ((0, 45, 90), "Thrust"), ((120, 30, 100), "Thrust"),
    ((0, 45, -90), "Normal"), ((250, 60, -80), "Normal"),
    ((0, 90, 0), "Strike-slip"), ((40, 85, 175), "Strike-slip"),
    ((200, 90, 90), "Oblique"), ((0, 70, -135), "Oblique"),
])
def test_mechanism_type(mech, expected):
    assert bb.mechanism_type(*mech) == expected


@pytest.mark.parametrize("mech", ALL)
def test_mechanism_type_is_the_same_for_both_nodal_planes(mech):
    """The auxiliary plane gives the same axes, so the same class."""
    n, d = bb.normal_and_slip(*mech)
    aux = strike_dip_rake(d, n)
    assert bb.mechanism_type(*aux) == bb.mechanism_type(*mech)


def strike_dip_rake(normal, slip):
    """Nodal plane (strike, dip, rake) with the given normal and slip vector (NED), for the tests."""
    if normal[2] > 0:
        normal, slip = tuple(-x for x in normal), tuple(-x for x in slip)
    dip = math.degrees(math.acos(-normal[2]))
    strike = math.degrees(math.atan2(-normal[0], normal[1])) % 360
    s = math.radians(strike)
    along = (math.cos(s), math.sin(s), 0.0)
    rake = math.degrees(math.atan2(-slip[2] / max(math.sin(math.radians(dip)), 1e-12), dot(slip, along)))
    return strike, dip, rake


def test_trend_plunge_points_into_the_lower_hemisphere():
    assert bb.trend_plunge((0, 0, -1)) == (0.0, 90.0)
    assert bb.trend_plunge((-1, 0, 0)) == (180.0, 0.0)
    assert bb.trend_plunge((0, -math.sqrt(0.5), -math.sqrt(0.5))) == (90.0, 45.0)
    for mech in RANDOM:
        for v in bb.principal_axes(*mech):
            trend, plunge = bb.trend_plunge(v)
            assert 0 <= trend < 360
            assert 0 <= plunge <= 90


@pytest.mark.parametrize("mech", ALL)
def test_compressional_quadrants_cover_half_the_ball(mech):
    """The projection is equal-area, so the compressional quadrants are always half of the disk."""
    geom = bb.compressional_geometry(*mech)
    assert geom.isGeosValid()
    assert geom.area() == pytest.approx(bb._disk().area() / 2, rel=1e-3)


@pytest.mark.parametrize("mech", ALL)
def test_t_axis_is_compressional_and_p_axis_dilatational(mech):
    geom = bb.compressional_geometry(*mech)
    p, t, _ = bb.principal_axes(*mech)
    for v, inside in ((t, True), (p, False)):
        if bb.trend_plunge(v)[1] < 3:       # on the rim of the ball: no clear inside/outside
            continue
        x, y = bb.axis_ball_xy(v)
        assert geom.contains(QgsPointXY(x, y)) is inside


@pytest.mark.parametrize("mech", ALL)
def test_both_nodal_planes_draw_the_same_beachball(mech):
    n, d = bb.normal_and_slip(*mech)
    aux = strike_dip_rake(d, n)
    if min(mech[1], aux[1]) < 1:        # a horizontal plane has no defined strike
        pytest.skip("horizontal nodal plane")
    a = bb.compressional_geometry(*mech)
    b = bb.compressional_geometry(*aux)
    assert a.symDifference(b).area() < 0.002 * bb._disk().area()


def test_axis_ball_xy_is_on_the_unit_disk():
    assert bb.axis_ball_xy((0, 0, 1)) == pytest.approx((0, 0))            # vertical axis: centre
    assert bb.axis_ball_xy((1, 0, 0)) == pytest.approx((0, 1))            # horizontal north: top of rim
    assert bb.axis_ball_xy((0, 1, 0)) == pytest.approx((1, 0))            # horizontal east: right of rim
    assert bb.axis_ball_xy((0, -1, 0)) == pytest.approx((-1, 0))
    x, y = bb.axis_ball_xy(ned(90, 45))
    assert x == pytest.approx(math.sqrt(2) * math.sin(math.radians(22.5)))  # equal-area radius
    assert y == pytest.approx(0, abs=1e-12)


@pytest.mark.parametrize("mech", [(0, 45, 90), (0, 90, 0), (200, 90, 90), (77, 0, 30)])
def test_svg_is_valid_and_uses_qgis_colour_parameters(mech):
    svg = bb.beachball_svg(*mech, color="#123456", outline="#654321")
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert "param(fill) #123456" in svg
    assert "param(outline) #654321" in svg
    paths = [e for e in root.iter() if e.tag.endswith("path")]
    assert len(paths) == 1 and paths[0].get("d").startswith("M")


def test_svg_path_stays_inside_the_ball():
    svg = bb.beachball_svg(123, 17, -150)
    path = [e for e in ET.fromstring(svg).iter() if e.tag.endswith("path")][0].get("d")
    nums = [float(x) for x in path.replace("M", " ").replace("L", " ").replace("Z", " ").split()]
    for x, y in zip(nums[::2], nums[1::2]):
        assert math.hypot(x - 50, y - 50) <= 100 * bb.BALL_RADIUS + 0.01


def test_axes_agree_with_the_gcmt_catalogue():
    """P and T axes from the best double couple match the catalogue's moment-tensor axes."""
    devs = []
    with open(DATA_CSV, newline="", encoding="latin-1") as f:
        r = csv.reader(f)
        hdr = next(r)
        c = {}
        for i, h in enumerate(hdr):
            c.setdefault(h, i)
        for row in r:
            p, t, _ = bb.principal_axes(*(float(row[c[k]]) for k in ("Strike1", "Dip1", "Rake1")))
            for v, k in ((p, "P"), (t, "T")):
                devs.append(axis_angle(v, ned(float(row[c[k + "_azimuth"]]), float(row[c[k + "_plunge"]]))))
    devs.sort()
    assert len(devs) > 100000
    assert devs[len(devs) // 2] < 1.0                 # median
    assert devs[int(0.99 * len(devs))] < 2.0          # 99th percentile
