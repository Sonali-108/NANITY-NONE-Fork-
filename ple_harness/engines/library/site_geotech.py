"""Site and geotechnical calculators: frost depth, aggregate piers, broad-crested weir, compaction acceptance, noise, routing."""
import heapq
import math

from ..core import I, R, calc, need
from ._spec import P, Z, formula

# ------------------------------------------------------------------------------------------------ geotechnical, hydraulic
formula("broad_crested_weir", "civil", "Broad-crested or ogee weir discharge", "Q = C L H^n (n = 1.5)",
        [P("c", "-", "discharge coefficient of the task's weir type (SI about 1.7 broad-crested, 2.2 ogee)"),
         P("length", "m", "crest length"), P("head", "m", "total head on the crest"), P("n", "-", "head exponent", 1.5)], "m3/s",
        "Weir equation", "spillway, weir, overflow, ogee, broad crested",
        lambda c, length, head, n: c * length * head ** n, ("10 m crest, 0.5 m head, C = 1.7", {"c": 1.7, "length": 10, "head": 0.5},
        6.0104076, "1.7 x 10 x 0.35355"), "C and its units (SI or US) come from the task's manual; head must be measured above the crest")


@calc("frost_depth_stefan", "civil", "Frost penetration depth from a freezing index (Stefan form)",
      "Depth of freezing from the design freezing index, soil conductivity, density and moisture.",
      "X = lam sqrt(2 k I_f 86400 / L); L = 334000 gamma_d w/100 (J/m3)",
      [I("freezing_index", "num", "degree-days", "design freezing index (air or surface, as the task defines it)"),
       I("units", "str", "-", "'F' for degree-F days (converted by 5/9) or 'C'", "F"),
       I("k_w_mk", "num", "W/mK", "frozen soil thermal conductivity"), I("gamma_d", "num", "kg/m3", "dry density"),
       I("w_pct", "num", "%", "moisture content"), I("lam", "num", "-", "correction coefficient (Berggren lambda)", 1.0)],
      "m", "Stefan equation; modified Berggren adds the lambda coefficient",
      "frost depth, freezing index, footing bearing elevation",
      "use the task's own procedure (Modified Berggren chart or table) and design frost depth when it gives one; this is the closed form",
      ("frost", "freezing index", "afi", "footing depth"))
def frost_depth_stefan(freezing_index, units, k_w_mk, gamma_d, w_pct, lam):
    need(freezing_index >= 0 and k_w_mk > 0 and gamma_d > 0 and w_pct > 0 and lam > 0, "all inputs must be positive")
    u = units.strip().upper()
    need(u in ("F", "C"), "units must be 'F' or 'C'")
    i_c = freezing_index * 5 / 9 if u == "F" else freezing_index
    x = lam * math.sqrt(2 * k_w_mk * i_c * 86400 / (334000 * gamma_d * w_pct / 100))
    return R(x, "m", [f"I_f = {i_c:.6g} C-days; X = {x:.6g} m"], depth_in=x / 0.0254, depth_ft=x / 0.3048, index_c_days=i_c)


@calc("aggregate_pier_composite", "civil", "Rammed aggregate pier replacement ratio, stress split and composite modulus",
      "Area replacement ratio, stress in soil and pier, and the composite stiffness of the improved ground.",
      "Ar = pi d^2/4 / A_trib (square s^2, triangular 0.866 s^2); sigma_s = sigma / (1 + Ar (n-1)); sigma_p = n sigma_s; "
      "E_comp = E_s (1 + Ar (n-1))",
      [I("d_pier_m", "num", "m", "pier diameter"), I("spacing_m", "num", "m", "centre-to-centre spacing"),
       I("pattern", "str", "-", "'square' or 'triangular'", "square"), I("n_ratio", "num", "-", "stress concentration ratio (pier/soil)"),
       I("sigma_kpa", "num", "kPa", "average applied stress"), I("e_soil_kpa", "num", "kPa", "soil modulus", 0.0)],
      "- (replacement ratio)", "Priebe / Barksdale and Bachus area-replacement equilibrium",
      "aggregate pier, stone column, ground improvement, replacement ratio, stress concentration",
      "the task's manual fixes the ratio bounds, n and how the stiffness modulus is defined: use its definition when it differs",
      ("aggregate pier", "replacement ratio", "stress concentration", "ground improvement"))
def aggregate_pier_composite(d_pier_m, spacing_m, pattern, n_ratio, sigma_kpa, e_soil_kpa):
    need(d_pier_m > 0 and spacing_m > d_pier_m and n_ratio >= 1 and sigma_kpa > 0, "need spacing > diameter, n >= 1 and positive stress")
    pat = pattern.strip().lower()
    need(pat in ("square", "triangular"), "pattern must be 'square' or 'triangular'")
    a_trib = spacing_m ** 2 if pat == "square" else math.sqrt(3) / 2 * spacing_m ** 2
    ar = math.pi / 4 * d_pier_m ** 2 / a_trib
    denom = 1 + ar * (n_ratio - 1)
    return R(ar, "-", [f"Ar = {ar:.6g}; sigma_soil = {sigma_kpa / denom:.6g} kPa; sigma_pier = {n_ratio * sigma_kpa / denom:.6g} kPa"],
             stress_soil_kpa=sigma_kpa / denom, stress_pier_kpa=n_ratio * sigma_kpa / denom, composite_modulus_kpa=e_soil_kpa * denom,
             implied_pier_modulus_kpa=e_soil_kpa * n_ratio, tributary_area_m2=a_trib)


@calc("compaction_test_summary", "civil", "Fill compaction acceptance over a set of field density tests",
      "Percent compaction and moisture window of each test against the maximum dry density, with the pass/fail list.",
      "RC = gamma_d / MDD x 100; moisture deviation = w - w_opt; pass if RC >= minimum and the deviation is inside the window",
      [I("tests", "list", "-", "list of [test_id, dry_density, moisture_pct] (same density unit as mdd)"),
       I("mdd", "num", "same", "maximum dry density of the governing Proctor"), I("w_opt", "num", "%", "optimum moisture"),
       I("min_rc_pct", "num", "%", "minimum percent compaction", 95.0), I("w_low", "num", "%", "lowest allowed w - w_opt", -2.0),
       I("w_high", "num", "%", "highest allowed w - w_opt", 2.0)],
      "number of failing tests", "Earthwork specification; ASTM D698 / D1557 reference densities",
      "compaction, field density, proctor, fill acceptance",
      "the specification fixes the Proctor method, the percent and the moisture window; the test method, calibration and frequency "
      "are checked separately and are as much a part of acceptance as the numbers", ("compaction", "field density", "proctor", "fill"))
def compaction_test_summary(tests, mdd, w_opt, min_rc_pct, w_low, w_high):
    need(mdd > 0 and tests, "need a maximum dry density and at least one test")
    rows, fails = [], []
    for t in tests:
        need(len(t) == 3, "each test is [id, dry_density, moisture_pct]")
        rc, dw = float(t[1]) / mdd * 100, float(t[2]) - w_opt
        ok = rc >= min_rc_pct and w_low <= dw <= w_high
        rows.append({"id": str(t[0]), "rc_pct": round(rc, 3), "w_dev": round(dw, 3), "pass": ok})
        if not ok:
            fails.append(str(t[0]))
    rcs = [r["rc_pct"] for r in rows]
    return R(len(fails), "failing tests", [f"{len(rows)} tests, {len(fails)} fail"], tests=rows, failing=fails, min_rc=min(rcs),
             mean_rc=sum(rcs) / len(rcs))


# ------------------------------------------------------------------------------------------------ site: noise and routing
def _inside(pt, poly):
    x, y, ins = pt[0], pt[1], False
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            ins = not ins
    return ins


def _seg_t_hits(a, b, poly):
    """Parameters t in (0,1) where the segment a->b crosses the polygon boundary."""
    ts = []
    dx, dy = b[0] - a[0], b[1] - a[1]
    for (x1, y1), (x2, y2) in zip(poly, poly[1:] + poly[:1]):
        ex, ey = x2 - x1, y2 - y1
        den = dx * ey - dy * ex
        if abs(den) < 1e-12:
            continue
        t = ((x1 - a[0]) * ey - (y1 - a[1]) * ex) / den
        u = ((x1 - a[0]) * dy - (y1 - a[1]) * dx) / den
        if 0 < t < 1 and 0 <= u <= 1:
            ts.append(t)
    return sorted(ts)


def blocked_3d(src, rcv, poly, height):
    """Does the straight line from src (x, y, z) to rcv pass through the prism poly x [0, height]? Source or receiver on the prism: no."""
    a, b = (src[0], src[1]), (rcv[0], rcv[1])
    cuts = [0.0] + _seg_t_hits(a, b, poly) + [1.0]
    for t0, t1 in zip(cuts, cuts[1:]):
        if t1 - t0 < 1e-9:
            continue
        tm = (t0 + t1) / 2
        if _inside((a[0] + tm * (b[0] - a[0]), a[1] + tm * (b[1] - a[1])), poly):
            z0, z1 = src[2] + t0 * (rcv[2] - src[2]), src[2] + t1 * (rcv[2] - src[2])
            if min(z0, z1) < height:
                return True
    return False


@calc("noise_point_sources", "civil", "Sound level at a receiver from point sources with spherical spreading and barrier loss",
      "Energetic sum of point sources, each Lw - 20 log10(d) - 11, with a fixed insertion loss when a structure blocks the 3D line.",
      "Lp_i = Lw_i - 20 log10(d_i) - 11 - IL_i; Lp = 10 log10(sum 10^(Lp_i/10))",
      [I("sources", "list", "-", "list of [x, y, z, Lw_dB] or [x, y, z, Lw_dB, own_blocker_id]"),
       I("receiver", "list", "m", "[x, y, z]"),
       I("blockers", "list", "-", "list of {id, polygon: [[x, y], ...], height} structures or berms", []),
       I("insertion_loss_db", "num", "dB", "loss when a blocker intervenes", 10.0)],
      "dB", "Spherical spreading to a point receiver (free field)", "noise, sound level, setback, receiver, berm, equipment",
      "free field only: no ground, air or reflection effects; sources inside a blocker's own footprint should name it as own_blocker_id "
      "so it does not shield itself", ("noise", "sound", "dba", "berm", "receiver"))
def noise_point_sources(sources, receiver, blockers, insertion_loss_db):
    need(len(receiver) == 3 and sources, "need a [x, y, z] receiver and at least one source")
    per, total = [], 0.0
    for s in sources:
        need(len(s) in (4, 5), "each source is [x, y, z, Lw] or [x, y, z, Lw, own_blocker_id]")
        x, y, z, lw = (float(v) for v in s[:4])
        own = str(s[4]) if len(s) == 5 else None
        d = math.dist((x, y, z), tuple(receiver))
        need(d > 0, "a source sits on the receiver")
        hit = [b["id"] for b in blockers if str(b.get("id")) != own and blocked_3d((x, y, z), receiver, b["polygon"], float(b["height"]))]
        lp = lw - 20 * math.log10(d) - 11 - (insertion_loss_db if hit else 0.0)
        per.append({"distance_m": round(d, 4), "lp_db": round(lp, 4), "blocked_by": hit})
        total += 10 ** (lp / 10)
    level = 10 * math.log10(total)
    return R(level, "dB", [f"{len(per)} sources -> {level:.4f} dB"], per_source=per)


def _seg_clear(a, b, polys):
    """True when the segment a-b does not pass through the interior of any polygon (touching the boundary is allowed)."""
    for poly in polys:
        cuts = [0.0] + _seg_t_hits(a, b, poly) + [1.0]
        for t0, t1 in zip(cuts, cuts[1:]):
            if t1 - t0 > 1e-9:
                tm = (t0 + t1) / 2
                if _inside((a[0] + tm * (b[0] - a[0]), a[1] + tm * (b[1] - a[1])), poly):
                    return False
    return True


@calc("shortest_path_obstacles", "cad", "Shortest straight-segment path around polygonal obstacles",
      "Visibility-graph shortest path between two points that may not enter the interior of any obstacle.",
      "nodes = start, goal, obstacle vertices; edge if the segment avoids every obstacle interior; Dijkstra",
      [I("start", "list", "m", "[x, y]"), I("goal", "list", "m", "[x, y]"),
       I("obstacles", "list", "-", "list of polygons [[x, y], ...] (inflate them first for a buffer)")],
      "m", "Visibility graph (Lozano-Perez and Wesley)", "road, route, access, around wetland, buffer, path length",
      "paths may graze obstacle corners and edges; add the buffer to the polygons before calling; roads that may cross are simply "
      "not obstacles", ("route", "path", "obstacle", "wetland", "road"))
def shortest_path_obstacles(start, goal, obstacles):
    polys = [[(float(x), float(y)) for x, y in p] for p in obstacles]
    s, g = (float(start[0]), float(start[1])), (float(goal[0]), float(goal[1]))
    for name, pt in (("start", s), ("goal", g)):
        need(not any(_inside(pt, p) for p in polys), f"{name} lies inside an obstacle")
    nodes = [s, g] + [v for p in polys for v in p]
    dist, prev, heap = {0: 0.0}, {}, [(0.0, 0)]
    while heap:
        d, i = heapq.heappop(heap)
        if d > dist.get(i, math.inf):
            continue
        if i == 1:
            break
        for j, q in enumerate(nodes):
            if j != i and _seg_clear(nodes[i], q, polys):
                nd = d + math.dist(nodes[i], q)
                if nd < dist.get(j, math.inf) - 1e-12:
                    dist[j], prev[j] = nd, i
                    heapq.heappush(heap, (nd, j))
    need(1 in dist, "no path exists")
    path, k = [], 1
    while k != 0:
        path.append(list(nodes[k]))
        k = prev[k]
    path.append(list(s))
    path.reverse()
    return R(dist[1], "m", [f"{len(path)} points, {dist[1]:.6g} m"], path=path, straight_line=math.dist(s, g))


@calc("euclidean_mst", "cad", "Minimum spanning tree length between points (cable or pipe network)",
      "Shortest set of straight links that connects every point.", "Prim's algorithm on straight-line distances",
      [I("points", "list", "m", "list of [x, y] (or [x, y, z])")], "m", "Graph theory", "network, cable, tree, mv, utilities",
      "an upper bound on a Steiner tree: extra junction points can shorten it", ("network", "cable length", "spanning tree"))
def euclidean_mst(points):
    pts = [tuple(float(v) for v in p) for p in points]
    need(len(pts) >= 2, "need at least two points")
    inside, best, edges, total = {0}, {i: (math.dist(pts[0], pts[i]), 0) for i in range(1, len(pts))}, [], 0.0
    while best:
        j = min(best, key=lambda k: best[k][0])
        d, frm = best.pop(j)
        inside.add(j)
        edges.append([frm, j, d])
        total += d
        for k in best:
            nd = math.dist(pts[j], pts[k])
            if nd < best[k][0]:
                best[k] = (nd, j)
    return R(total, "m", [f"{len(edges)} links, {total:.6g} m"], edges=edges)
