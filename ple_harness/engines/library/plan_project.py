"""Coverage-plan names: spatial layout, records, drainage and project tools."""
import heapq
import math
from collections import Counter

from ..core import need
from ._k import G, PI, k

CO, C, P, FL = "coordination", "civil", "cost", "field"


def _inside(p, box):
    return all(box[i] <= p[i] <= box[i + 3] for i in range(3))


def _route(start, end, obstacles, step, clearance, turn_penalty, margin):
    pts = [start, end] + [o[:3] for o in obstacles] + [o[3:] for o in obstacles]
    lo = [min(p[i] for p in pts) - margin for i in range(3)]
    n = [int(round((max(p[i] for p in pts) + margin - lo[i]) / step)) + 1 for i in range(3)]
    need(math.prod(n) <= 400000, "grid too fine: increase step")
    cell = lambda p: tuple(round((p[i] - lo[i]) / step) for i in range(3))
    world = lambda c: [lo[i] + c[i] * step for i in range(3)]
    boxes = [[o[i] - clearance for i in range(3)] + [o[i] + clearance for i in range(3, 6)] for o in obstacles]
    s, g = cell(start), cell(end)
    for c in (s, g):
        need(not any(_inside(world(c), b) for b in boxes), "start or end is inside an obstacle or its clearance")
    dirs = [(1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)]
    q, best, came = [(0.0, 0.0, s, -1)], {(s, -1): 0.0}, {}
    while q:
        _, cost, c, d = heapq.heappop(q)
        if c == g:
            path, key = [world(c)], (c, d)
            while key in came:
                key = came[key]
                path.append(world(key[0]))
            path.reverse()
            keep = [path[0]] + [b for a, b, e in zip(path, path[1:], path[2:]) if any((b[i] - a[i]) != (e[i] - b[i]) and abs((b[i] - a[i]) - (e[i] - b[i])) > 1e-9 for i in range(3))] + [path[-1]]
            return (len(path) - 1) * step, {"points": keep, "bends": len(keep) - 2}
        if cost > best.get((c, d), math.inf):
            continue
        for nd, dv in enumerate(dirs):
            nc = tuple(c[i] + dv[i] for i in range(3))
            if not all(0 <= nc[i] < n[i] for i in range(3)) or any(_inside(world(nc), b) for b in boxes):
                continue
            ncost = cost + step + (turn_penalty if d >= 0 and nd != d else 0)
            if ncost < best.get((nc, nd), math.inf):
                best[(nc, nd)], came[(nc, nd)] = ncost, (c, d)
                heapq.heappush(q, (ncost + step * sum(abs(nc[i] - g[i]) for i in range(3)), ncost, nc, nd))
    raise ValueError("no route found: check obstacles or enlarge margin")


k("route_3d", CO, "Orthogonal route around 3D boxes", "A* on a grid with a bend penalty; obstacles [x1,y1,z1,x2,y2,z2]",
  "L start m; L end m; L obstacles m =[]; P step_m m =0.25; Z clearance_m m =0; Z turn_penalty_m m =1; Z margin_m m =1", "m (length)",
  "3d routing, pipe routing, duct route, cable tray route, avoid obstacles",
  lambda start, end, obstacles, step_m, clearance_m, turn_penalty_m, margin_m: _route(start, end, obstacles, step_m, clearance_m, turn_penalty_m, margin_m),
  {"start": [0, 0, 0], "end": [2, 1, 0], "step_m": 0.5}, 3.0, "Manhattan 2 + 1", "points snap to the grid")


def _coverage(nodes_required, links, sources):
    adj = {}
    for a, b in links:
        adj.setdefault(a, set()).add(b)
        adj.setdefault(b, set()).add(a)
    seen, todo = set(sources), list(sources)
    while todo:
        for x in adj.get(todo.pop(), ()):
            if x not in seen:
                seen.add(x)
                todo.append(x)
    need(nodes_required, "no required items")
    served = [r for r in nodes_required if r in seen]
    return 100 * len(served) / len(nodes_required), {"unserved": [r for r in nodes_required if r not in seen]}


k("network_coverage", CO, "Share of required items connected to a source", "graph search over undirected links",
  "L required -; L links -; L sources -", "% served", "connectivity, coverage, rows served, unconnected, continuity",
  lambda required, links, sources: _coverage(required, links, sources), {"required": ["r1", "r2"], "links": [["p", "r1"]], "sources": ["p"]}, 50.0, "1 of 2")


def _place(site, items, obstacles, step, setback, noise_points):
    need(step > 0 and (site[0] / step) * (site[1] / step) <= 40000, "grid too fine: increase step")
    placed, rects = [], [list(o) for o in obstacles]
    for name, w, h, level_db, gap in sorted(items, key=lambda i: -i[1] * i[2]):
        found = None
        y = setback
        while found is None and y + h <= site[1] - setback + 1e-9:
            x = setback
            while x + w <= site[0] - setback + 1e-9:
                clear = all(x + w + gap <= r[0] or x >= r[2] + gap or y + h + gap <= r[1] or y >= r[3] + gap for r in rects)
                quiet = not level_db or all(level_db - 20 * math.log10(max(1.0, math.hypot(x + w / 2 - px, y + h / 2 - py))) <= lim for px, py, lim in noise_points)
                if clear and quiet:
                    found = (x, y)
                    break
                x += step
            y += step
        need(found, f"no position for {name}")
        rects.append([found[0], found[1], found[0] + w, found[1] + h])
        placed.append({"name": name, "x": found[0], "y": found[1]})
    return len(placed), {"positions": placed}


k("placement_search", CO, "Place rectangles on a site under setbacks, gaps and noise limits", "greedy, largest first; items [name, w, h, Lw at 1 m or 0, gap]",
  "L site m; L items -; L obstacles m =[]; P step_m m =1; Z setback_m m =0; L noise_points - =[]", "items placed", "site layout, footprint placement, setback, equipment yard",
  lambda site, items, obstacles, step_m, setback_m, noise_points: _place(site, items, obstacles, step_m, setback_m, noise_points),
  {"site": [10, 10], "items": [["a", 4, 4, 0, 1], ["b", 4, 4, 0, 1]]}, 2.0, "both fit side by side",
  "first feasible position, not optimal; noise is free-field, one source at a time")


def _census(symbols, areas):
    by_type, by_area = Counter(), Counter()
    for kind, x, y in symbols:
        by_type[kind] += 1
        area = next((n for n, x1, y1, x2, y2 in areas if x1 <= x <= x2 and y1 <= y <= y2), "unassigned")
        by_area[f"{area} | {kind}"] += 1
    return len(symbols), {"by_type": dict(by_type), "by_area_and_type": dict(by_area)}


k("symbol_census", CO, "Count symbols by type and area", "symbols [type, x, y]; areas [name, x1, y1, x2, y2]",
  "L symbols -; L areas - =[]", "symbols", "takeoff count, device count, count by room, symbol count",
  lambda symbols, areas: _census(symbols, areas), {"symbols": [["rec", 1, 1], ["rec", 9, 9]], "areas": [["room", 0, 0, 5, 5]]}, 2.0, "two symbols")


def _photo(luminaires, points, llf, limit_min):
    values = []
    for px, py in points:
        e = 0.0
        for x, y, h, table in luminaires:
            r = math.hypot(px - x, py - y)
            th = math.degrees(math.atan2(r, h))
            t = sorted(table)
            if th > t[-1][0]:
                continue
            i = next((j for j in range(1, len(t)) if th <= t[j][0]), len(t) - 1)
            (a0, i0), (a1, i1) = t[i - 1], t[i]
            intensity = i0 + (i1 - i0) * (th - a0) / (a1 - a0)
            e += intensity * math.cos(math.radians(th)) ** 3 / h ** 2
        values.append(e * llf)
    avg = math.fsum(values) / len(values)
    return avg, {"min": min(values), "max": max(values), "min_over_avg": min(values) / avg if avg else 0, "max_over_min": max(values) / min(values) if min(values) else None,
                 "points_below_limit": sum(v < limit_min for v in values)}


k("photometric_grid", "electrical", "Point-by-point illuminance on a horizontal grid", "E = I(theta) cos^3 theta/h^2, direct light only",
  "L luminaires -; L points -; P llf - =1; Z limit_min lx =0", "lx (average)", "illuminance grid, photometrics, uniformity, lighting calculation, footcandles",
  lambda luminaires, points, llf, limit_min: _photo(luminaires, points, llf, limit_min),
  {"luminaires": [[0, 0, 2, [[0, 400], [90, 400]]]], "points": [[0, 0]]}, 100.0, "400/4",
  "axially symmetric intensity [angle deg, cd]; no reflections")


def _hgl(tail, reaches, rim_freeboard):
    hgl, out = tail, []
    for name, q, d, length, n, k_loss, rim in reaches:
        a, r = PI * d * d / 4, d / 4
        v = q / a
        sf = (n * v / r ** (2 / 3)) ** 2
        hgl += sf * length + k_loss * v * v / (2 * G)
        out.append({"node": name, "hgl_m": hgl, "freeboard_m": rim - hgl, "pass": rim - hgl >= rim_freeboard})
    return hgl, {"nodes": out, "all_pass": all(o["pass"] for o in out)}


k("storm_hgl", C, "Hydraulic grade line up a storm drain line", "HGL = downstream + Sf L + K V^2/2g (full pipe Manning)",
  "A tailwater_m m; L reaches -; Z freeboard_m m =0.3", "m (upstream HGL)", "hydraulic grade line, hgl, storm sewer, surcharge",
  lambda tailwater_m, reaches, freeboard_m: _hgl(tailwater_m, reaches, freeboard_m),
  {"tailwater_m": 10, "reaches": [["mh1", 0, 1, 50, 0.013, 1, 12]]}, 10.0, "no flow", "rows downstream to upstream: [node, Q, D, L, n, K, rim]; pipes assumed full")
k("riprap_apron", C, "Riprap stone size (Isbash) and apron dimensions", "d50 = V^2/(2 g C^2 (Ss - 1))",
  "P velocity m/s; P isbash_c - =0.86; P sg - =2.65; Z pipe_d_m m =0; Z length_factor - =0; Z thickness_factor - =2", "m (d50)", "riprap, rip rap, apron, scour protection, isbash, outlet protection",
  lambda velocity, isbash_c, sg, pipe_d_m, length_factor, thickness_factor: (lambda d: (d, {"thickness_m": thickness_factor * d, "apron_length_m": length_factor * pipe_d_m}))(
      velocity ** 2 / (2 * G * isbash_c ** 2 * (sg - 1))),
  {"velocity": 3, "isbash_c": 1, "sg": 2}, 0.4589, "9/19.6133", "apron length factor comes from the project's design chart")


def _schedule(tasks, limits):
    done, running, t, out = {}, [], 0, {}
    todo = {n: (int(d), p, r) for n, d, p, r in tasks}
    for n, (_, preds, res) in todo.items():
        need(all(p in todo for p in preds), f"{n}: unknown predecessor")
        need(all(v <= limits.get(kk, 0) for kk, v in res.items()), f"{n} needs more than the limit")
    succ_len = {}

    def tail(n, seen=()):
        need(n not in seen, "the logic has a cycle")
        if n not in succ_len:
            succ_len[n] = todo[n][0] + max([tail(m, seen + (n,)) for m in todo if n in todo[m][1]], default=0)
        return succ_len[n]

    order = sorted(todo, key=lambda n: (-tail(n), n))
    while len(done) < len(todo):
        for n in order:
            d, preds, res = todo[n]
            if n in out or not all(p in done and done[p] <= t for p in preds):
                continue
            if all(sum(todo[m][2].get(kk, 0) for m in running) + v <= limits[kk] for kk, v in res.items()):
                out[n] = [t, t + d]
                running.append(n)
        need(running, "nothing can start")
        t = min(out[n][1] for n in running)
        for n in list(running):
            if out[n][1] <= t:
                done[n] = out[n][1]
                running.remove(n)
    return max(done.values()), {"start_finish": out}


k("resource_schedule", P, "Schedule with resource limits", "serial scheduling, longest remaining path first; tasks [name, days, [preds], {resource: qty}]",
  "L tasks -; L limits -", "days", "resource levelling, crew constraint, crane constraint, resource constrained schedule",
  lambda tasks, limits: _schedule(tasks, dict(limits)), {"tasks": [["a", 2, [], {"crane": 1}], ["b", 3, [], {"crane": 1}]], "limits": [["crane", 1]]}, 5.0, "one crane: 2 + 3",
  "heuristic: may not be the shortest; limits as [name, qty]")
k("scaffold_check", FL, "Scaffold leg load, height-to-base ratio, tie loads and bearing", "leg load = (dead + live + self)/legs",
  "P bay_length_m m; P bay_width_m m; Z live_kpa kPa; Z decks_loaded -; Z self_kn kN; P leg_capacity_kn kN; P height_m m; P max_ratio - =4; Z wind_kn_per_tie kN =0; P tie_capacity_kn kN =6.1; P sole_area_m2 m2; P soil_kpa kPa",
  "- (worst utilisation)", "scaffold, scaffolding, ties, sole plate, leg load",
  lambda bay_length_m, bay_width_m, live_kpa, decks_loaded, self_kn, leg_capacity_kn, height_m, max_ratio, wind_kn_per_tie, tie_capacity_kn, sole_area_m2, soil_kpa: (
      lambda leg: (max(leg / leg_capacity_kn, wind_kn_per_tie / tie_capacity_kn, leg / sole_area_m2 / soil_kpa), {
          "leg_kn": leg, "bearing_kpa": leg / sole_area_m2, "height_base_ratio": height_m / bay_width_m, "ties_required_by_ratio": height_m / bay_width_m > max_ratio}))(
      (live_kpa * bay_length_m * bay_width_m * decks_loaded + self_kn) / 4),
  {"bay_length_m": 2, "bay_width_m": 1, "live_kpa": 2, "decks_loaded": 1, "self_kn": 4, "leg_capacity_kn": 20, "height_m": 6, "sole_area_m2": 0.1, "soil_kpa": 100},
  0.2, "leg 2 kN: bearing 20 kPa/100", "one isolated bay, legs share equally; follow the maker's tables where they exist")
k("crane_lift_check", FL, "Lift utilisation against the chart capacity", "gross = load + rigging + hook block; utilisation = gross/(chart x derate)",
  "P load_kg kg; Z rigging_kg kg; Z block_kg kg; P chart_capacity_kg kg; P derate - =1; P limit - =0.85", "- (utilisation)", "crane lift, lifting plan, crane capacity, load chart",
  lambda load_kg, rigging_kg, block_kg, chart_capacity_kg, derate, limit: (lambda u: (u, {"gross_kg": load_kg + rigging_kg + block_kg, "within_limit": u <= limit}))(
      (load_kg + rigging_kg + block_kg) / (chart_capacity_kg * derate)),
  {"load_kg": 4000, "rigging_kg": 200, "block_kg": 300, "chart_capacity_kg": 9000}, 0.5, "4500/9000", "read the chart at the actual radius, boom and configuration")
k("schedule_risk", P, "PERT duration and probability of meeting a date", "mean (a+4m+b)/6, sd (b-a)/6, normal sum along one path",
  "L activities -; Z target_days days =0", "days (expected)", "pert, schedule risk, three point estimate, probability of completion",
  lambda activities, target_days: (lambda mu, sd: (mu, {"sd": sd, "p_meet": 0.5 * (1 + math.erf((target_days - mu) / (sd * math.sqrt(2)))) if target_days and sd else None,
      "p80": mu + 0.8416 * sd}))(sum((a + 4 * m + b) / 6 for a, m, b in activities), math.sqrt(sum(((b - a) / 6) ** 2 for a, m, b in activities))),
  {"activities": [[2, 5, 8], [1, 2, 3]]}, 7.0, "5 + 2", "single path; ignores merge bias")
k("carbon_footprint", "environmental", "Emissions from activity data and factors", "sum activity x factor",
  "L items -", "kgCO2e", "carbon footprint, embodied carbon, ghg emissions, emission factor",
  lambda items: (math.fsum(q * f for _, q, f in items), {"by_item": {n: q * f for n, q, f in items}}),
  {"items": [["concrete", 10, 300], ["steel", 2, 1500]]}, 6000.0, "3000 + 3000", "rows [name, quantity, factor]; units must match")
