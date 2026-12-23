"""Place beachballs outside an outline polygon, each joined to its epicentre by a leader line.

The balls sit on a ring around the outline at a fixed distance from it. Each ball starts at the point of the
ring nearest its epicentre. Balls are then pushed apart along the ring until none overlap, with as little
movement as possible. Neighbours whose leader lines cross swap places. All lengths are in map units of the
CRS the geometries are given in.
"""
import math

from qgis.core import QgsGeometry, QgsPointXY

MAX_GROW_STEPS = 30
MAX_UNTANGLE_PASSES = 30
MAX_LOCAL_STEPS = 300


def size_at(mag, opts):
    """Symbol size of an event in the style's size units: the Python twin of style.size_expression."""
    if opts["size_mode"] == "fixed":
        return opts["size"]
    lo, hi = opts["mag_lo"], opts["mag_hi"]
    t = min(1.0, max(0.0, (mag - lo) / (hi - lo))) if hi > lo else 0.0
    return opts["size_lo"] + t * (opts["size_hi"] - opts["size_lo"])


def _isotonic(values, weights=None):
    """Least-squares non-decreasing fit of values (pool adjacent violators)."""
    weights = weights or [1.0] * len(values)
    blocks = []     # [mean, weight, count]
    for v, w in zip(values, weights):
        blocks.append([v, w, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, w2, c2 = blocks.pop()
            m1, w1, c1 = blocks.pop()
            blocks.append([(m1 * w1 + m2 * w2) / (w1 + w2), w1 + w2, c1 + c2])
    out = []
    for m, _, c in blocks:
        out.extend([m] * c)
    return out


def spread_on_ring(pref, half, length, pad):
    """Positions along a closed ring of the given length, one per item, in the given order.

    pref: preferred position of each item along the ring, in ring order; half: half the extent of each item
    along the ring; pad: free space between neighbours. Neighbours end up at least half_i + half_j + pad
    apart (also across the ring's start). Returns None if the items do not fit.
    """
    n = len(pref)
    if n == 0:
        return []
    gaps = [half[i] + half[(i + 1) % n] + pad for i in range(n)]    # gaps[i]: between item i and i+1
    if n == 1:
        return [pref[0] % length]
    if sum(gaps) > length + 1e-9:
        return None
    # unwrap the preferred positions along the ring; a step back of less than half the ring stays a step
    # back (two neighbours that were swapped), so the caller should start the order after the widest gap
    p = [pref[0]]
    for v in pref[1:]:
        d = (v - p[-1]) % length
        p.append(p[-1] + (d - length if d > length / 2 else d))
    # minimise sum (x_k - p_k)^2 with x_{k+1} - x_k >= gaps[k]: with c_k = sum of the gaps before k,
    # y_k = x_k - c_k must be non-decreasing, which is an isotonic regression of p_k - c_k
    c = [0.0]
    for g in gaps[:-1]:
        c.append(c[-1] + g)
    y = _isotonic([pk - ck for pk, ck in zip(p, c)])
    x = [yk + ck for yk, ck in zip(y, c)]
    if x[-1] - x[0] > length - gaps[-1] + 1e-9:
        # the chain wraps into itself: space evenly (minimum gaps plus an equal share of the slack), turned
        # to the rotation that moves the items least
        slack = (length - sum(gaps)) / n
        base = [ck + k * slack for k, ck in enumerate(c)]
        shift = sum(pk - bk for pk, bk in zip(p, base)) / n
        x = [bk + shift for bk in base]
    return [v % length for v in x]


def _segments_cross(a, b, c, d):
    def orient(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    return o1 * o2 < 0 and o3 * o4 < 0


def outline_ring(outline, distance, closing):
    """Closed line at `distance` outside the outline. Narrow bays narrower than 2 * closing are filled, so
    balls do not face each other across them; parts that stay separate are joined by their convex hull."""
    g = outline.buffer(distance, 16)
    if closing > 0:
        g = g.buffer(closing, 8).buffer(-closing, 8)
    if g.isMultipart():
        g = g.convexHull()
    poly = g.asPolygon()
    if not poly:
        raise ValueError("Could not build a ring around the outline polygon.")
    return QgsGeometry.fromPolylineXY(poly[0])


def place(outline, points, radii, gap, pad):
    """Ball centres outside the outline.

    outline: QgsGeometry polygon; points: epicentres as (x, y); radii: ball radius of each event; gap: free
    space between the outline and the largest ball; pad: free space between neighbouring balls. Returns
    (centres as (x, y) in the order of points, distance of the ring from the outline).
    """
    n = len(points)
    if n == 0:
        return [], 0.0
    if outline is None or outline.isEmpty():
        raise ValueError("The outline polygon is empty.")
    rmax = max(radii)
    distance = gap + rmax
    need = 2 * sum(radii) + n * pad
    for _ in range(MAX_GROW_STEPS):
        ring = outline_ring(outline, distance, 2 * rmax + pad)
        length = ring.length()
        if length >= need * 1.02:
            break
        # a ring further out is longer by about 2 pi per unit of distance
        distance += max((need * 1.05 - length) / (2 * math.pi), rmax)
    else:
        raise ValueError("%d beachballs do not fit around the outline; use smaller balls or fewer events." % n)

    s0 = [ring.lineLocatePoint(QgsGeometry.fromPointXY(QgsPointXY(*pt))) for pt in points]
    order = sorted(range(n), key=lambda i: s0[i])
    # start the order after the widest gap between preferred positions, where the ring is cut open
    widest = max(range(n), key=lambda k: (s0[order[(k + 1) % n]] - s0[order[k]]) % length or length)
    order = order[widest + 1:] + order[:widest + 1]

    def solve(order):
        s = spread_on_ring([s0[i] for i in order], [radii[i] for i in order], length, pad)
        if s is None:
            raise ValueError("%d beachballs do not fit around the outline." % n)
        xy = {}
        for i, si in zip(order, s):
            q = ring.interpolate(si).asPoint()
            xy[i] = (q.x(), q.y())
        return xy

    xy = solve(order)
    # untangle: two events whose leader lines cross trade places (this shortens both lines), then the spacing
    # is solved again for the new order; keep the arrangement with the fewest crossings, then the shortest lines
    def score(xy):
        return (crossings(points, [xy[i] for i in range(n)]),
                sum(math.dist(points[i], xy[i]) for i in range(n)))
    best, best_score, best_order = dict(xy), score(xy), list(order)
    for _ in range(MAX_UNTANGLE_PASSES):
        if best_score[0] == 0:
            break
        swapped = False
        for a in range(n):
            for b in range(a + 1, n):
                i, j = order[a], order[b]
                if _segments_cross(points[i], xy[i], points[j], xy[j]):
                    order[a], order[b] = j, i
                    xy[i], xy[j] = xy[j], xy[i]
                    swapped = True
        if not swapped:
            break
        xy = solve(order)
        sc = score(xy)
        if sc < best_score:
            best, best_score, best_order = dict(xy), sc, list(order)
    # local search on what is left: for a crossing pair, try trading the two places or reversing the run
    # between them; keep a move only if it lowers the score
    order = best_order
    rejected = set()
    for _ in range(MAX_LOCAL_STEPS):
        if best_score[0] == 0:
            break
        pos = {i: k for k, i in enumerate(order)}
        pair = next(((i, j) for i in range(n) for j in range(i + 1, n)
                     if (i, j) not in rejected and _segments_cross(points[i], best[i], points[j], best[j])), None)
        if pair is None:
            break
        a, b = sorted((pos[pair[0]], pos[pair[1]]))
        swap = list(order)
        swap[a], swap[b] = swap[b], swap[a]
        rev = order[:a] + order[a:b + 1][::-1] + order[b + 1:]
        moved = False
        for cand in (swap, rev):
            xy = solve(cand)
            sc = score(xy)
            if sc < best_score:
                best, best_score, order = dict(xy), sc, cand
                moved = True
        if moved:
            rejected.clear()
        else:
            rejected.add(pair)
    return [best[i] for i in range(n)], distance


def crossings(points, centres):
    """Number of pairs of leader lines that cross."""
    n = len(points)
    return sum(_segments_cross(points[i], centres[i], points[j], centres[j])
               for i in range(n) for j in range(i + 1, n))
