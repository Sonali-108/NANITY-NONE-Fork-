"""Maritime calculators (own implementations). Regulatory reference values and coefficients are inputs."""
import math

from ..core import need
from ._k import G, PI, k

M = "maritime"
NM = 3440.065      # earth radius in nautical miles
rad, deg = math.radians, math.degrees

k("admiralty_coefficient", M, "Admiralty coefficient speed-power scaling", "Ac = D^(2/3) V^3/P", "P displacement1_t t; P speed1_kn kn; P power1_kw kW; P displacement2_t t; P speed2_kn kn; P exponent - =3",
  "kW", "admiralty coefficient, speed power, fuel per day, propeller curve cube law",
  lambda displacement1_t, speed1_kn, power1_kw, displacement2_t, speed2_kn, exponent: (power1_kw * (displacement2_t / displacement1_t) ** (2 / 3) * (speed2_kn / speed1_kn) ** exponent,
      {"admiralty_coefficient": displacement1_t ** (2 / 3) * speed1_kn ** 3 / power1_kw}),
  {"displacement1_t": 1000, "speed1_kn": 10, "power1_kw": 100, "displacement2_t": 1000, "speed2_kn": 20}, 800.0, "cube of 2")
k("ship_form_coefficients", M, "Block and other hull form coefficients", "CB = V/(L B T); CM = Am/(B T); CP = CB/CM", "P volume_m3 m3; P length_m m; P beam_m m; P draught_m m; P midship_area_m2 m2; Z waterplane_area_m2 m2 =0",
  "- (CB)", "block coefficient, prismatic, midship, waterplane coefficient, tpc",
  lambda volume_m3, length_m, beam_m, draught_m, midship_area_m2, waterplane_area_m2: (lambda cb, cm: (cb, {"cm": cm, "cp": cb / cm,
      "cw": waterplane_area_m2 / (length_m * beam_m), "tpc_t_per_cm": waterplane_area_m2 * 1.025 / 100}))(volume_m3 / (length_m * beam_m * draught_m), midship_area_m2 / (beam_m * draught_m)),
  {"volume_m3": 500, "length_m": 20, "beam_m": 10, "draught_m": 5, "midship_area_m2": 40}, 0.5, "500/1000")
k("froude_and_hull_speed", M, "Froude number, hull speed and planing speed", "Fn = v/sqrt(gL); hull speed 1.34 sqrt(LWL ft); Crouch V = C/sqrt(lb/hp)", "P speed_kn kn; P lwl_m m; Z mass_kg kg =0; Z power_hp hp =0; P crouch_c - =150",
  "- (Froude)", "froude number, hull speed, planing speed, crouch",
  lambda speed_kn, lwl_m, mass_kg, power_hp, crouch_c: (speed_kn * 0.514444 / math.sqrt(G * lwl_m), {"hull_speed_kn": 1.34 * math.sqrt(lwl_m / 0.3048),
      "planing_speed_mph": crouch_c / math.sqrt(mass_kg * 2.204623 / power_hp) if mass_kg and power_hp else None}),
  {"speed_kn": 6.0873, "lwl_m": 10}, 0.3162, "v = 3.1316 m/s over 9.903")
k("propeller_slip", M, "Theoretical speed and propeller slip", "Vt = pitch x rpm/gear; slip = (Vt - V)/Vt", "P pitch_m m; P rpm rpm; P speed_kn kn; P gear_ratio - =1", "% (slip)", "propeller slip, pitch speed, prop",
  lambda pitch_m, rpm, speed_kn, gear_ratio: (lambda vt: (100 * (vt - speed_kn) / vt, {"theoretical_speed_kn": vt}))(pitch_m * rpm / gear_ratio * 60 / 1852),
  {"pitch_m": 1.852, "rpm": 200, "speed_kn": 9}, 25.0, "12 kn theoretical")
k("roll_period", M, "Roll period and GM estimate (IMO rolling test form)", "T = 2 k B/sqrt(GM), k = C/2 form: GM = (f B/T)^2", "P beam_m m; P gm_m m; P f_factor - =0.8", "s", "roll period, rolling test, stiff tender ship",
  lambda beam_m, gm_m, f_factor: f_factor * beam_m / math.sqrt(gm_m), {"beam_m": 10, "gm_m": 1}, 8.0, "0.8 x 10")
k("initial_stability", M, "GM, list from a weight shift, and righting lever", "GM = KB + BM - KG; tan(theta) = w d/(D GM); GZ = GM sin", "A kb_m m; Z bm_m m; A kg_m m; Z weight_t t =0; Z shift_m m =0; P displacement_t t =1; Z heel_deg deg =10",
  "m (GM)", "metacentric height, list angle, free surface, stability, gz",
  lambda kb_m, bm_m, kg_m, weight_t, shift_m, displacement_t, heel_deg: (lambda gm: (gm, {"list_deg": deg(math.atan(weight_t * shift_m / (displacement_t * gm))) if gm > 0 else None, "gz_m": gm * math.sin(rad(heel_deg))}))(kb_m + bm_m - kg_m),
  {"kb_m": 3, "bm_m": 4, "kg_m": 6}, 1.0, "3 + 4 - 6", "small angles; correct KG for free surface first")
k("inclining_experiment", M, "GM and KG from an inclining experiment", "GM = w d/(D tan theta); KG = KM - GM", "P weight_t t; P shift_m m; P displacement_t t; P pendulum_length_m m; P deflection_m m; A km_m m =0", "m (GM)",
  "inclining test, lightship kg, pendulum",
  lambda weight_t, shift_m, displacement_t, pendulum_length_m, deflection_m, km_m: (lambda gm: (gm, {"kg_m": km_m - gm if km_m else None}))(weight_t * shift_m * pendulum_length_m / (displacement_t * deflection_m)),
  {"weight_t": 10, "shift_m": 10, "displacement_t": 5000, "pendulum_length_m": 5, "deflection_m": 0.1}, 1.0, "100 x 5/(5000 x 0.1)")
k("loading_condition", M, "Displacement, KG and LCG from a weight list", "sum w, sum w z / sum w; trim = D (LCG - LCB)/(100 MCTC)", "L items -; Z mctc_t_m t m/cm =0; A lcb_m m =0", "t (displacement)", "loading condition, lcg kg, trim, weight and moment",
  lambda items, mctc_t_m, lcb_m: (lambda W: (lambda lcg: (W, {"kg_m": sum(w * z for _, w, x, z in items) / W, "lcg_m": lcg,
      "trim_cm": W * (lcg - lcb_m) / mctc_t_m if mctc_t_m else None}))(sum(w * x for _, w, x, z in items) / W))(sum(w for _, w, x, z in items)),
  {"items": [["a", 100, 10, 2], ["b", 100, 20, 4]]}, 200.0, "sum", "rows [name, t, LCG m, VCG m]; signs of x and LCB must agree")
k("draft_survey", M, "Quarter-mean draught and density correction", "d = (F + 6M + A)/8; D = D_table x rho/1.025; cargo = D - constants", "P draft_fwd_m m; P draft_mid_m m; P draft_aft_m m; P table_displacement_t t; P water_density_t_m3 t/m3; Z deductibles_t t =0",
  "t (net displacement)", "draught survey, cargo weight, quarter mean, dock water allowance",
  lambda draft_fwd_m, draft_mid_m, draft_aft_m, table_displacement_t, water_density_t_m3, deductibles_t: (table_displacement_t * water_density_t_m3 / 1.025 - deductibles_t,
      {"quarter_mean_m": (draft_fwd_m + 6 * draft_mid_m + draft_aft_m) / 8}),
  {"draft_fwd_m": 8, "draft_mid_m": 8, "draft_aft_m": 8, "table_displacement_t": 1025, "water_density_t_m3": 1.025}, 1025.0, "salt water",
  "enter table displacement at the quarter-mean draught; apply trim corrections first")
k("hydrostatics_simpson", M, "Area, centroid and second moment by Simpson's rule", "Simpson's first rule on half-breadths", "L half_breadths m; P spacing_m m", "m2 (waterplane area)", "simpson rule, waterplane area, offsets, tpc, bm",
  lambda half_breadths, spacing_m: (need(len(half_breadths) >= 3 and len(half_breadths) % 2 == 1, "need an odd number of stations"), (lambda m: (lambda s: (2 * s(half_breadths), {
      "lcf_from_first_m": s([y * i * spacing_m for i, y in enumerate(half_breadths)]) / s(half_breadths), "inertia_transverse_m4": 2 / 3 * s([y ** 3 for y in half_breadths])}))(
      lambda v: spacing_m / 3 * sum(mi * yi for mi, yi in zip(m, v))))([1] + [4 if i % 2 else 2 for i in range(1, len(half_breadths) - 1)] + [1]))[1],
  {"half_breadths": [5, 5, 5], "spacing_m": 10}, 200.0, "20 x 10 box")
k("gz_area_criteria", M, "Areas under a GZ curve against stability criteria", "trapezoidal area in m rad; IMO 2008 IS Code general limits", "L curve -", "m rad (area 0-30)", "gz curve, intact stability criteria, area under righting lever",
  lambda curve: _gz(curve), {"curve": [[0, 0], [30, 0.3], [40, 0.4]]}, 0.07854, "0.15 m x 0.5236 rad", "weather criterion not included")


def _gz(curve):
    p = sorted((float(a), float(z)) for a, z in curve)
    need(p[0][0] == 0 and p[-1][0] >= 40, "curve must run from 0 to at least 40 deg")

    def area(a, b):
        xs = sorted({a, b} | {x for x, _ in p if a < x < b})
        at = lambda x: next(y0 + (y1 - y0) * (x - x0) / (x1 - x0) for (x0, y0), (x1, y1) in zip(p, p[1:]) if x0 <= x <= x1)
        return sum((at(u) + at(v)) / 2 * rad(v - u) for u, v in zip(xs, xs[1:]))

    a30, a40, a3040 = area(0, 30), area(0, 40), area(30, 40)
    peak = max(p, key=lambda t: t[1])
    checks = {"area_0_30>=0.055": a30 >= 0.055, "area_0_40>=0.090": a40 >= 0.09, "area_30_40>=0.030": a3040 >= 0.03,
              "gz_30plus>=0.20": max(z for x, z in p if x >= 30) >= 0.2, "angle_of_max>=25": peak[0] >= 25}
    return a30, {"area_0_40": a40, "area_30_40": a3040, "max_gz": peak[1], "angle_of_max": peak[0], "checks": checks, "all_pass": all(checks.values())}


k("ship_squat", M, "Squat in shallow water (Barrass)", "open water S = Cb V^2/100; confined S = Cb V^2/50", "P block_coefficient -; P speed_kn kn; Z confined - =0; Z depth_m m =0; Z draught_m m =0", "m", "squat, under keel clearance, ukc, shallow water",
  lambda block_coefficient, speed_kn, confined, depth_m, draught_m: (lambda s: (s, {"ukc_m": depth_m - draught_m - s if depth_m else None}))(block_coefficient * speed_kn ** 2 / (50 if confined else 100)),
  {"block_coefficient": 0.8, "speed_kn": 10}, 0.8, "0.8 x 100/100", "estimate for maximum squat")
k("ship_tonnage", M, "Gross and net tonnage (ITC 69)", "GT = (0.2 + 0.02 log10 V) V", "P enclosed_volume_m3 m3; Z cargo_volume_m3 m3 =0; P moulded_depth_m m =1; Z draught_m m =0", "- (GT)", "gross tonnage, net tonnage, tonnage measurement",
  lambda enclosed_volume_m3, cargo_volume_m3, moulded_depth_m, draught_m: (lambda gt: (gt, {"nt": max(0.30 * gt, max(0.25 * gt, (0.2 + 0.02 * math.log10(cargo_volume_m3)) * cargo_volume_m3 * (4 * draught_m / (3 * moulded_depth_m)) ** 2 if (4 * draught_m / (3 * moulded_depth_m)) ** 2 < 1 else (0.2 + 0.02 * math.log10(cargo_volume_m3)) * cargo_volume_m3)) if cargo_volume_m3 else None}))(
      (0.2 + 0.02 * math.log10(enclosed_volume_m3)) * enclosed_volume_m3),
  {"enclosed_volume_m3": 10000}, 2800.0, "(0.2 + 0.08) x 10000", "passenger term of net tonnage not included")
k("great_circle", M, "Great circle distance, initial course and midpoint", "haversine on a sphere", "A lat1 deg; A lon1 deg; A lat2 deg; A lon2 deg", "nm", "great circle, orthodrome, distance between coordinates, initial course",
  lambda lat1, lon1, lat2, lon2: _gc(lat1, lon1, lat2, lon2), {"lat1": 0, "lon1": 0, "lat2": 0, "lon2": 90}, 5403.6, "3440.065 x pi/2")


def _gc(a1, o1, a2, o2):
    p1, p2, dl = rad(a1), rad(a2), rad(o2 - o1)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    d = 2 * NM * math.asin(min(1.0, math.sqrt(h)))
    c = deg(math.atan2(math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl))) % 360
    return d, {"initial_course_deg": c}


def _merc(a1, o1, a2, o2):
    mp = lambda lat: deg(math.asinh(math.tan(rad(lat)))) * 60
    dlat, dlon = (a2 - a1) * 60, ((o2 - o1 + 180) % 360 - 180) * 60
    dmp = mp(a2) - mp(a1)
    c = math.atan2(dlon, dmp)
    dist = abs(dlat / math.cos(c)) if abs(math.cos(c)) > 1e-9 else abs(dlon * math.cos(rad(a1)))
    return dist, {"course_deg": deg(c) % 360}


k("mercator_sailing", M, "Rhumb line course and distance", "tan C = DLon/DMP; D = dlat/cos C (spherical)", "A lat1 deg; A lon1 deg; A lat2 deg; A lon2 deg", "nm", "rhumb line, mercator, loxodrome, meridional parts",
  lambda lat1, lon1, lat2, lon2: _merc(lat1, lon1, lat2, lon2), {"lat1": 0, "lon1": 0, "lat2": 10, "lon2": 0}, 600.0, "10 deg of latitude")


def _vec(course, speed):
    return speed * math.sin(rad(course)), speed * math.cos(rad(course))


def _cts(track, speed, set_deg, drift):
    rel = rad(set_deg - track)
    cross = drift * math.sin(rel) / speed
    need(abs(cross) <= 1, "current is too strong to hold the track")
    corr = math.asin(cross)
    sog = speed * math.cos(corr) + drift * math.cos(rel)
    return (track - deg(corr)) % 360, {"sog_kn": sog}


k("course_to_steer", M, "Heading to hold a track across a current", "heading = track - asin(drift sin(set - track)/speed)", "A track_deg deg; P speed_kn kn; A set_deg deg; Z drift_kn kn", "deg", "set and drift, tidal stream, current triangle, heading",
  lambda track_deg, speed_kn, set_deg, drift_kn: _cts(track_deg, speed_kn, set_deg, drift_kn), {"track_deg": 0, "speed_kn": 10, "set_deg": 90, "drift_kn": 5}, 330.0, "asin 0.5 = 30")


def _cpa(rng, brg, oc, os_, tc, ts):
    px, py = _vec(brg, rng)
    vx, vy = (a - b for a, b in zip(_vec(tc, ts), _vec(oc, os_)))
    v2 = vx * vx + vy * vy
    t = -(px * vx + py * vy) / v2 if v2 else 0.0
    return math.hypot(px + vx * t, py + vy * t), {"tcpa_min": 60 * t, "relative_speed_kn": math.sqrt(v2)}


k("cpa_tcpa", M, "Closest point of approach and time to it", "relative motion", "P range_nm nm; A bearing_deg deg; A own_course deg; Z own_speed kn; A target_course deg; Z target_speed kn", "nm", "cpa, tcpa, collision, radar plotting",
  lambda range_nm, bearing_deg, own_course, own_speed, target_course, target_speed: _cpa(range_nm, bearing_deg, own_course, own_speed, target_course, target_speed),
  {"range_nm": 10, "bearing_deg": 0, "own_course": 0, "own_speed": 10, "target_course": 180, "target_speed": 10}, 0.0, "head on")


def _wind(course, speed, a_angle, a_speed):
    ax, ay = a_speed * math.sin(rad(a_angle)), a_speed * math.cos(rad(a_angle))
    tx, ty = ax, ay - speed
    rel = deg(math.atan2(tx, ty))
    return math.hypot(tx, ty), {"true_direction_deg": (course + rel) % 360, "true_angle_deg": rel}


k("true_wind", M, "True wind from apparent wind", "vector subtraction of ship velocity", "A course_deg deg; Z speed_kn kn; A apparent_angle_deg deg; Z apparent_speed_kn kn", "kn", "true wind, apparent wind, relative wind",
  lambda course_deg, speed_kn, apparent_angle_deg, apparent_speed_kn: _wind(course_deg, speed_kn, apparent_angle_deg, apparent_speed_kn),
  {"course_deg": 0, "speed_kn": 10, "apparent_angle_deg": 0, "apparent_speed_kn": 25}, 15.0, "head wind 25 - 10")
k("compass_error", M, "Compass, magnetic and true headings", "True = compass + deviation + variation (east positive)", "A compass_deg deg; A variation_deg deg; A deviation_deg deg", "deg (true)", "compass error, variation, deviation",
  lambda compass_deg, variation_deg, deviation_deg: (lambda t: (t, {"magnetic_deg": (compass_deg + deviation_deg) % 360, "error_deg": variation_deg + deviation_deg}))((compass_deg + variation_deg + deviation_deg) % 360),
  {"compass_deg": 100, "variation_deg": -5, "deviation_deg": 2}, 97.0, "100 - 3")
k("light_range", M, "Geographic range of a light and horizon distance", "d = 2.08 (sqrt(h_eye) + sqrt(h_light)) nm", "Z eye_height_m m; Z light_height_m m; Z luminous_range_nm nm =0", "nm", "dipping distance, horizon, visibility of lights",
  lambda eye_height_m, light_height_m, luminous_range_nm: (lambda g: (min(g, luminous_range_nm) if luminous_range_nm else g, {"geographic_nm": g}))(2.08 * (math.sqrt(eye_height_m) + math.sqrt(light_height_m))),
  {"eye_height_m": 9, "light_height_m": 49}, 20.8, "2.08 x 10")
k("tidal_height", M, "Height of tide between high and low water", "cosine interpolation", "A low_m m; A high_m m; P duration_h h; Z hours_after_low h", "m", "tide, tidal height, rule of twelfths",
  lambda low_m, high_m, duration_h, hours_after_low: (need(hours_after_low <= duration_h, "time is past high water"), low_m + (high_m - low_m) * (1 - math.cos(PI * hours_after_low / duration_h)) / 2)[1],
  {"low_m": 1, "high_m": 5, "duration_h": 6, "hours_after_low": 3}, 3.0, "half way")
k("sight_reduction", M, "Computed altitude and azimuth of a celestial body", "sin Hc = sin L sin d + cos L cos d cos LHA", "A lat_deg deg; A dec_deg deg; A lha_deg deg; A observed_alt_deg deg =0", "deg (Hc)", "celestial navigation, intercept, azimuth, sextant",
  lambda lat_deg, dec_deg, lha_deg, observed_alt_deg: _sight(lat_deg, dec_deg, lha_deg, observed_alt_deg), {"lat_deg": 0, "dec_deg": 0, "lha_deg": 30}, 60.0, "90 - 30")


def _sight(lat, dec, lha, ho):
    L, d, t = rad(lat), rad(dec), rad(lha)
    h = math.asin(math.sin(L) * math.sin(d) + math.cos(L) * math.cos(d) * math.cos(t))
    z = deg(math.atan2(-math.cos(d) * math.sin(t), math.sin(d) * math.cos(L) - math.cos(d) * math.cos(t) * math.sin(L))) % 360
    return deg(h), {"azimuth_deg": z, "intercept_nm": (ho - deg(h)) * 60 if ho else None}


k("sea_state", M, "Beaufort wind speed and Rayleigh wave statistics", "v = 0.836 B^1.5 m/s; Hmax/Hs = sqrt(ln N/2)", "Z beaufort -; Z hs_m m =0; P waves - =1000", "m/s (wind)", "beaufort, sea state, significant wave height, maximum wave",
  lambda beaufort, hs_m, waves: (0.836 * beaufort ** 1.5, {"h_max_m": hs_m * math.sqrt(math.log(waves) / 2) if hs_m and waves > 1 else None, "h_mean_m": 0.626 * hs_m, "h_tenth_m": 1.27 * hs_m}),
  {"beaufort": 4}, 6.688, "0.836 x 8")
k("shallow_water_speed_loss", M, "Speed loss in shallow water (Lackenby)", "dV/V = 0.1242 (Am/h^2 - 0.05) + 1 - sqrt(tanh(g h/V^2))", "P midship_area_m2 m2; P depth_m m; P speed_kn kn", "% (speed loss)", "lackenby, shallow water effect, speed reduction",
  lambda midship_area_m2, depth_m, speed_kn: (lambda v: 100 * max(0.0, 0.1242 * max(0.0, midship_area_m2 / depth_m ** 2 - 0.05) + 1 - math.sqrt(math.tanh(G * depth_m / v ** 2))))(speed_kn * 0.514444),
  {"midship_area_m2": 50, "depth_m": 1000, "speed_kn": 10}, 0.0, "deep water")
k("stawave1_added_resistance", M, "Added resistance in head waves (STAwave-1)", "R = (1/16) rho g Hs^2 B sqrt(B/L_bwl)", "Z hs_m m; P beam_m m; P bow_length_m m; P rho kg/m3 =1025", "kN", "added wave resistance, stawave, sea trial correction",
  lambda hs_m, beam_m, bow_length_m, rho: rho * G * hs_m ** 2 * beam_m * math.sqrt(beam_m / bow_length_m) / 16 / 1000,
  {"hs_m": 2, "beam_m": 16, "bow_length_m": 16}, 40.21, "1025 x 9.80665 x 4 x 16/16", "head seas within the ISO 15016 limits")
k("wind_resistance", M, "Wind resistance on a ship", "R = 0.5 rho CX A V^2", "A cx -; P area_m2 m2; Z relative_speed_m_s m/s; P rho kg/m3 =1.225", "kN", "air resistance, windage, wind load on ship",
  lambda cx, area_m2, relative_speed_m_s, rho: 0.5 * rho * cx * area_m2 * relative_speed_m_s ** 2 / 1000, {"cx": 1, "area_m2": 100, "relative_speed_m_s": 10, "rho": 1.2}, 6.0, "0.6 x 100 x 100 N")
k("hull_roughness_penalty", M, "Power penalty from hull roughness (Townsin)", "dCf = 0.044 ((k2/L)^(1/3) - (k1/L)^(1/3))", "P k_new_um um; P k_old_um um; P length_m m; P total_resistance_coefficient -", "% (power)", "hull roughness, fouling, townsin",
  lambda k_new_um, k_old_um, length_m, total_resistance_coefficient: (lambda d: (100 * d / total_resistance_coefficient, {"delta_cf": d}))(0.044 * ((k_old_um * 1e-6 / length_m) ** (1 / 3) - (k_new_um * 1e-6 / length_m) ** (1 / 3))),
  {"k_new_um": 100, "k_old_um": 800, "length_m": 100, "total_resistance_coefficient": 0.0044}, 10.0, "0.044 x (0.02 - 0.01)")
k("anchor_catenary", M, "Chain length and load for a catenary mooring", "s = sqrt(d (2H/w + d)); T = H + w d", "P depth_m m; P horizontal_force_kn kN; P weight_kn_m kN/m", "m (suspended length)", "anchor chain, catenary, scope, mooring line length",
  lambda depth_m, horizontal_force_kn, weight_kn_m: (lambda s: (s, {"top_tension_kn": horizontal_force_kn + weight_kn_m * depth_m, "horizontal_projection_m": horizontal_force_kn / weight_kn_m * math.acosh(1 + weight_kn_m * depth_m / horizontal_force_kn)}))(
      math.sqrt(depth_m * (2 * horizontal_force_kn / weight_kn_m + depth_m))),
  {"depth_m": 10, "horizontal_force_kn": 40, "weight_kn_m": 1}, 30.0, "sqrt(10 x 90)", "chain submerged weight; no stretch or lifting at the anchor")
k("anchor_holding", M, "Anchor and chain holding power against load", "H = anchor mass x factor + chain weight on bed x friction", "P anchor_mass_kg kg; P holding_factor -; Z chain_on_bed_m m; Z chain_weight_kg_m kg/m; P friction - =1; Z load_kn kN =0", "kN", "holding power, anchoring",
  lambda anchor_mass_kg, holding_factor, chain_on_bed_m, chain_weight_kg_m, friction, load_kn: (lambda h: (h, {"safety_factor": h / load_kn if load_kn else None}))(G * (anchor_mass_kg * holding_factor + chain_on_bed_m * chain_weight_kg_m * friction) / 1000),
  {"anchor_mass_kg": 1000, "holding_factor": 5, "chain_on_bed_m": 0, "chain_weight_kg_m": 0}, 49.033, "5000 kgf", "holding factor depends on anchor type and seabed")
k("bollard_pull", M, "Bollard pull estimate from power", "BP = power x rate per 100 bhp", "P power_kw kW; P t_per_100_bhp t =1.3", "t", "bollard pull, tug",
  lambda power_kw, t_per_100_bhp: power_kw * 1.341022 / 100 * t_per_100_bhp, {"power_kw": 745.7, "t_per_100_bhp": 1.3}, 13.0, "1000 bhp", "rule of thumb: confirm by trial")
k("buoyancy_and_air_draft", M, "Buoyant force, fresh water allowance and air draught", "F = rho g V; clearance = bridge - (mast height - draught) - tide", "Z volume_m3 m3; P rho kg/m3 =1025; Z keel_to_top_m m =0; Z draught_m m =0; Z bridge_clearance_m m =0; A tide_above_datum_m m =0", "kN", "buoyancy, air draft, bridge clearance",
  lambda volume_m3, rho, keel_to_top_m, draught_m, bridge_clearance_m, tide_above_datum_m: (rho * G * volume_m3 / 1000, {"air_draught_m": keel_to_top_m - draught_m, "clearance_m": bridge_clearance_m - tide_above_datum_m - (keel_to_top_m - draught_m) if bridge_clearance_m else None}),
  {"volume_m3": 100, "rho": 1000}, 980.665, "1000 x 9.80665 x 100", "bridge clearance is at the tide datum")
k("bilged_compartment", M, "Sinkage after bilging an amidships compartment (lost buoyancy)", "sinkage = mu v/(Aw - mu a)", "P lost_volume_m3 m3; P waterplane_m2 m2; Z compartment_area_m2 m2; P permeability - =1", "m (sinkage)", "bilging, flooded compartment, damage stability",
  lambda lost_volume_m3, waterplane_m2, compartment_area_m2, permeability: (need(waterplane_m2 > permeability * compartment_area_m2, "no waterplane left"), permeability * lost_volume_m3 / (waterplane_m2 - permeability * compartment_area_m2))[1],
  {"lost_volume_m3": 100, "waterplane_m2": 250, "compartment_area_m2": 50}, 0.5, "100/200", "wall-sided, amidships; no trim or list")
k("trim_change", M, "Trim and draughts after moving or loading weight", "trim = w d/MCTC; sinkage = w/TPC", "A weight_t t; A lever_m m; P mctc t m/cm; P tpc t/cm; A draft_fwd_m m; A draft_aft_m m; Z moved_only - =0; P lcf_from_aft_ratio - =0.5", "cm (trim change)", "trim, mctc, tpc, draught change",
  lambda weight_t, lever_m, mctc, tpc, draft_fwd_m, draft_aft_m, moved_only, lcf_from_aft_ratio: (lambda t, s: (t, {"draft_aft_m": draft_aft_m + s - t * lcf_from_aft_ratio / 100, "draft_fwd_m": draft_fwd_m + s + t * (1 - lcf_from_aft_ratio) / 100}))(
      weight_t * lever_m / mctc, 0.0 if moved_only else weight_t / tpc / 100),
  {"weight_t": 100, "lever_m": 20, "mctc": 100, "tpc": 20, "draft_fwd_m": 8, "draft_aft_m": 8}, 20.0, "2000/100", "lever positive forward of LCF (trim by the head)")
k("tank_sounding", M, "Tank quantity from a sounding with trim and temperature corrections", "V15 = V_obs x VCF; mass = V15 x (density - 0.0011)", "P volume_m3 m3; Z vcf -; P density_15_t_m3 t/m3; A trim_correction_m3 m3 =0", "t", "sounding, ullage, bunker quantity, weight in air",
  lambda volume_m3, vcf, density_15_t_m3, trim_correction_m3: (lambda v: (v * (density_15_t_m3 - 0.0011), {"v15_m3": v}))((volume_m3 + trim_correction_m3) * vcf),
  {"volume_m3": 100, "vcf": 1, "density_15_t_m3": 0.9911}, 99.0, "100 x 0.99", "VCF from ASTM table 54B")
k("voyage_fuel", M, "Voyage fuel, cost, CO2 and EU ETS exposure", "fuel = days x consumption; CO2 = fuel x CF", "P distance_nm nm; P speed_kn kn; P consumption_t_day t/day; Z price currency/t; P cf tCO2/t =3.114; Z ets_share - =0; Z eua_price currency/t =0", "t (fuel)", "voyage fuel cost, bunker, eu ets, emissions, eta",
  lambda distance_nm, speed_kn, consumption_t_day, price, cf, ets_share, eua_price: (lambda days: (lambda f: (f, {"days": days, "fuel_cost": f * price, "co2_t": f * cf, "ets_cost": f * cf * ets_share * eua_price}))(days * consumption_t_day))(distance_nm / speed_kn / 24),
  {"distance_nm": 2400, "speed_kn": 10, "consumption_t_day": 20, "price": 500}, 200.0, "10 days")
k("cii_rating", M, "Attained and required CII with rating", "CII = CO2 g/(capacity x distance); rating by dd vectors", "P co2_t t; P capacity t; P distance_nm nm; P reference_a -; Z reference_c -; Z reduction_percent %; L dd -", "- (attained/required)", "cii, carbon intensity indicator, imo rating",
  lambda co2_t, capacity, distance_nm, reference_a, reference_c, reduction_percent, dd: (lambda att, req: (att / req, {"attained": att, "required": req, "rating": "ABCDE"[sum(att / req > d for d in dd)]}))(
      co2_t * 1e6 / (capacity * distance_nm), reference_a * capacity ** -reference_c * (1 - reduction_percent / 100)),
  {"co2_t": 10, "capacity": 1000, "distance_nm": 1000, "reference_a": 10, "reference_c": 0, "reduction_percent": 0, "dd": [0.86, 0.94, 1.06, 1.18]}, 1.0, "10 g over 10", "a, c and dd from the IMO guidelines for the ship type")
k("nox_tier_limit", M, "MARPOL NOx limit for a marine diesel", "Tier I 45 n^-0.2, II 44 n^-0.23, III 9 n^-0.2", "P rated_rpm rpm; P tier -", "g/kWh", "nox limit, marpol annex vi, tier iii",
  lambda rated_rpm, tier: (need(tier in (1, 2, 3), "tier is 1, 2 or 3"), {1: 17.0, 2: 14.4, 3: 3.4}[int(tier)] if rated_rpm < 130 else ({1: 9.8, 2: 7.7, 3: 2.0}[int(tier)] if rated_rpm >= 2000 else
      {1: 45 * rated_rpm ** -0.2, 2: 44 * rated_rpm ** -0.23, 3: 9 * rated_rpm ** -0.2}[int(tier)]))[1],
  {"rated_rpm": 100, "tier": 2}, 14.4, "below 130 rpm")
k("charter_performance_claim", M, "Charter party speed and consumption claim", "time lost = D/V_actual - D/(V_warranted - allowance)", "P distance_nm nm; P good_weather_speed_kn kn; P warranted_speed_kn kn; Z allowance_kn kn =0.5; Z hire_per_day currency", "h (time lost)", "charter party, speed claim, off hire, performance claim",
  lambda distance_nm, good_weather_speed_kn, warranted_speed_kn, allowance_kn, hire_per_day: (lambda t: (t, {"hire_claim": t / 24 * hire_per_day}))(max(0.0, distance_nm / good_weather_speed_kn - distance_nm / (warranted_speed_kn - allowance_kn))),
  {"distance_nm": 1200, "good_weather_speed_kn": 10, "warranted_speed_kn": 12.5, "allowance_kn": 0.5, "hire_per_day": 2400}, 20.0, "120 - 100", "clause wording governs the method")
k("paint_and_ballast_quantities", M, "Hull paint quantity and ballast exchange time", "litres = area x DFT/(10 VS x (1-loss)); flow-through = 3 x volume", "Z area_m2 m2; Z dft_um um; P volume_solids_percent % =60; Z loss_percent % =30; Z ballast_m3 m3 =0; P pump_m3h m3/h =1", "L (paint)", "paint coverage, antifouling, ballast exchange, flow through",
  lambda area_m2, dft_um, volume_solids_percent, loss_percent, ballast_m3, pump_m3h: (area_m2 * dft_um / (10 * volume_solids_percent * (1 - loss_percent / 100)), {"ballast_exchange_hours": 3 * ballast_m3 / pump_m3h}),
  {"area_m2": 600, "dft_um": 100, "volume_solids_percent": 60, "loss_percent": 0}, 100.0, "60000/600")
k("starting_air_capacity", M, "Starting air receiver capacity", "V = v_per_start x starts x Pa/(p1 - p2)", "P free_air_per_start_m3 m3; P starts - =12; P p_max_bar bar; P p_min_bar bar", "m3", "starting air, air bottle, engine starts",
  lambda free_air_per_start_m3, starts, p_max_bar, p_min_bar: (need(p_max_bar > p_min_bar, "p_max must exceed p_min"), free_air_per_start_m3 * starts * 1.013 / (p_max_bar - p_min_bar))[1],
  {"free_air_per_start_m3": 2, "starts": 12, "p_max_bar": 30, "p_min_bar": 10.987}, 1.278, "24.31/19.01", "class rules set the number of starts")
k("cathodic_protection", "civil", "Sacrificial anode mass and current demand", "I = A i fc; M = I_mean t 8760/(u capacity)", "P area_m2 m2; P current_density_a_m2 A/m2; P coating_factor -; P life_years years; P capacity_ah_kg Ah/kg; P utilisation - =0.85", "kg", "cathodic protection, sacrificial anode, corrosion",
  lambda area_m2, current_density_a_m2, coating_factor, life_years, capacity_ah_kg, utilisation: (lambda i: (i * life_years * 8760 / (utilisation * capacity_ah_kg), {"current_a": i}))(area_m2 * current_density_a_m2 * coating_factor),
  {"area_m2": 100, "current_density_a_m2": 0.1, "coating_factor": 1, "life_years": 1, "capacity_ah_kg": 876, "utilisation": 1}, 100.0, "10 A x 8760/876")
