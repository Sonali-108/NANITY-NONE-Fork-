"""Civil, building materials, thermal, HVAC, process and vehicle gaps (own implementations)."""
import math

from ..core import need
from ._k import G, PI, k

C, T, H, PR, V, S = "civil", "thermal", "mechanical", "process", "vehicle", "structural"

k("masonry_count", C, "Bricks or blocks and mortar for a wall", "count = area/((l+j)(h+j)) x (1+waste)", "P wall_area_m2 m2; P unit_l_mm mm; P unit_h_mm mm; Z joint_mm mm =10; P wythes - =1; Z waste_percent % =5",
  "units", "brick count, block count, concrete block, mortar",
  lambda wall_area_m2, unit_l_mm, unit_h_mm, joint_mm, wythes, waste_percent: math.ceil(wall_area_m2 * 1e6 / ((unit_l_mm + joint_mm) * (unit_h_mm + joint_mm)) * wythes * (1 + waste_percent / 100) - 1e-9),
  {"wall_area_m2": 10, "unit_l_mm": 190, "unit_h_mm": 90, "joint_mm": 10, "waste_percent": 0}, 500.0, "10/0.02")
k("bulk_material", C, "Volume and mass of asphalt, gravel or concrete, with bags", "V = area x depth x compaction; bags = V/yield", "P area_m2 m2; P depth_mm mm; P density_t_m3 t/m3; Z waste_percent % =0; Z bag_yield_m3 m3 =0",
  "t", "asphalt tonnage, gravel, aggregate, concrete bags, paving quantity",
  lambda area_m2, depth_mm, density_t_m3, waste_percent, bag_yield_m3: (lambda v: (v * density_t_m3, {"volume_m3": v, "bags": math.ceil(v / bag_yield_m3 - 1e-9) if bag_yield_m3 else None}))(
      area_m2 * depth_mm / 1000 * (1 + waste_percent / 100)),
  {"area_m2": 100, "depth_mm": 50, "density_t_m3": 2.4}, 12.0, "5 m3 x 2.4")
k("trench_volume", C, "Trench excavation, bedding and backfill", "V = (b + z d) d L; backfill = V - bedding - pipe", "P bottom_width_m m; P depth_m m; P length_m m; Z side_slope - =0; Z bedding_m m =0; Z pipe_d_m m =0; Z swell_percent % =0",
  "m3 (excavation)", "trench, excavation volume, backfill, pipe bedding",
  lambda bottom_width_m, depth_m, length_m, side_slope, bedding_m, pipe_d_m, swell_percent: (lambda v, bed, pipe: (v, {"bedding_m3": bed, "pipe_m3": pipe, "backfill_m3": v - bed - pipe, "loose_spoil_m3": v * (1 + swell_percent / 100)}))(
      (bottom_width_m + side_slope * depth_m) * depth_m * length_m, (bottom_width_m + side_slope * bedding_m) * bedding_m * length_m, PI * pipe_d_m ** 2 / 4 * length_m),
  {"bottom_width_m": 1, "depth_m": 2, "length_m": 10}, 20.0, "1 x 2 x 10")
k("stair_stringer", C, "Stair rise, going and stringer length", "risers = ceil(height/max rise); length = sqrt(run^2 + rise^2)", "P total_rise_mm mm; P max_riser_mm mm =178; P going_mm mm =279",
  "risers", "stair, stringer, riser tread, step calculation",
  lambda total_rise_mm, max_riser_mm, going_mm: (lambda n: (n, {"riser_mm": total_rise_mm / n, "treads": n - 1, "run_mm": going_mm * (n - 1), "stringer_mm": math.hypot(going_mm * (n - 1), total_rise_mm), "two_r_plus_g_mm": 2 * total_rise_mm / n + going_mm}))(
      math.ceil(total_rise_mm / max_riser_mm - 1e-9)),
  {"total_rise_mm": 1700, "max_riser_mm": 170, "going_mm": 280}, 10.0, "1700/170")


def _traverse(legs, start):
    x, y = start or [0.0, 0.0]
    x0, y0, total = x, y, 0.0
    pts = [[x, y]]
    for az, d in legs:
        x, y, total = x + d * math.sin(math.radians(az)), y + d * math.cos(math.radians(az)), total + d
        pts.append([x, y])
    ex, ey = x - x0, y - y0
    err = math.hypot(ex, ey)
    run, adj = 0.0, [pts[0]]
    for (az, d), p in zip(legs, pts[1:]):
        run += d
        adj.append([p[0] - ex * run / total, p[1] - ey * run / total])
    return err, {"precision_1_in": total / err if err else None, "adjusted_points": adj, "points": pts, "length": total}


k("traverse_adjustment", C, "Closed traverse misclosure and Bowditch adjustment", "legs [azimuth deg, distance]; correction in proportion to length", "L legs -; L start - =[]",
  "length units (misclosure)", "surveying, traverse, bowditch, compass rule, closure, bearing",
  lambda legs, start: _traverse(legs, start), {"legs": [[0, 100], [90, 100], [180, 100], [270, 99]]}, 1.0, "short by 1 m in easting")
k("latlon_to_utm", C, "Latitude and longitude to UTM coordinates (WGS84)", "Transverse Mercator series (Snyder)", "A lat_deg deg; A lon_deg deg", "m (easting)", "utm, coordinate conversion, easting northing, gps",
  lambda lat_deg, lon_deg: _utm(lat_deg, lon_deg), {"lat_deg": 0, "lon_deg": 3}, 500000.0, "central meridian of zone 31", "no Norway or Svalbard zone exceptions; -80 to 84 latitude")


def _utm(lat, lon):
    need(-80 <= lat <= 84 and -180 <= lon < 180, "outside UTM coverage")
    a, f, k0 = 6378137.0, 1 / 298.257223563, 0.9996
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    zone = int((lon + 180) // 6) + 1
    p, A0 = math.radians(lat), math.radians(lon - (zone * 6 - 183))
    N = a / math.sqrt(1 - e2 * math.sin(p) ** 2)
    t, c, A = math.tan(p) ** 2, ep2 * math.cos(p) ** 2, A0 * math.cos(p)
    m = a * ((1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256) * p - (3 * e2 / 8 + 3 * e2 ** 2 / 32 + 45 * e2 ** 3 / 1024) * math.sin(2 * p)
             + (15 * e2 ** 2 / 256 + 45 * e2 ** 3 / 1024) * math.sin(4 * p) - 35 * e2 ** 3 / 3072 * math.sin(6 * p))
    E = k0 * N * (A + (1 - t + c) * A ** 3 / 6 + (5 - 18 * t + t * t + 72 * c - 58 * ep2) * A ** 5 / 120) + 500000
    nn = k0 * (m + N * math.tan(p) * (A * A / 2 + (5 - t + 9 * c + 4 * c * c) * A ** 4 / 24 + (61 - 58 * t + t * t + 600 * c - 330 * ep2) * A ** 6 / 720))
    return E, {"northing_m": nn + (1e7 if lat < 0 else 0), "zone": zone, "hemisphere": "S" if lat < 0 else "N"}


k("outrigger_pad", C, "Outrigger or crane mat bearing pressure", "p = load/area + mat weight", "P outrigger_load_kn kN; P pad_length_m m; P pad_width_m m; Z pad_weight_kn kN =0; P allowable_kpa kPa",
  "kPa", "outrigger, crane mat, ground bearing, pad size",
  lambda outrigger_load_kn, pad_length_m, pad_width_m, pad_weight_kn, allowable_kpa: (lambda p: (p, {"required_area_m2": (outrigger_load_kn + pad_weight_kn) / allowable_kpa, "ok": p <= allowable_kpa}))(
      (outrigger_load_kn + pad_weight_kn) / (pad_length_m * pad_width_m)),
  {"outrigger_load_kn": 200, "pad_length_m": 1, "pad_width_m": 1, "allowable_kpa": 250}, 200.0, "200/1", "assumes the pad spreads load over its full area: check pad stiffness")
k("metal_weight", S, "Mass of plate, bar or tube stock", "m = area x length x density", "P length_m m; P a_mm mm; Z b_mm mm =0; Z shape_code -; P density_kg_m3 kg/m3 =7850",
  "kg", "steel weight, plate weight, pipe weight, bar mass, stock weight",
  lambda length_m, a_mm, b_mm, shape_code, density_kg_m3: (need(shape_code in (0, 1, 2), "0 flat a x b, 1 round dia a, 2 tube OD a wall b"),
      density_kg_m3 * length_m * {0: a_mm * b_mm, 1: PI * a_mm ** 2 / 4, 2: PI * b_mm * (a_mm - b_mm)}[int(shape_code)] / 1e6)[1],
  {"length_m": 1, "a_mm": 100, "b_mm": 10, "shape_code": 0}, 7.85, "1000 mm2 x 1 m")
k("stiffened_plate", S, "Section modulus of a plate with a flat-bar stiffener", "composite centroid and parallel axis theorem", "P plate_w_mm mm; P plate_t_mm mm; P web_h_mm mm; P web_t_mm mm; Z flange_w_mm mm =0; Z flange_t_mm mm =0",
  "mm3 (minimum Z)", "stiffener section, stiffened panel, section modulus with attached plating",
  lambda plate_w_mm, plate_t_mm, web_h_mm, web_t_mm, flange_w_mm, flange_t_mm: (lambda parts: (lambda A: (lambda y: (lambda I, top: (I / max(y, top - y), {"inertia_mm4": I, "neutral_axis_mm": y, "area_mm2": A}))(
      sum(w * h ** 3 / 12 + w * h * (yc - y) ** 2 for w, h, yc in parts), plate_t_mm + web_h_mm + flange_t_mm))(sum(w * h * yc for w, h, yc in parts) / A))(sum(w * h for w, h, _ in parts)))(
      [(plate_w_mm, plate_t_mm, plate_t_mm / 2), (web_t_mm, web_h_mm, plate_t_mm + web_h_mm / 2), (flange_w_mm, flange_t_mm, plate_t_mm + web_h_mm + flange_t_mm / 2)]),
  {"plate_w_mm": 10, "plate_t_mm": 50, "web_h_mm": 50, "web_t_mm": 10}, 16666.7, "one 10 x 100 bar: b h^2/6")

k("air_properties", H, "Air density, density altitude and dew point", "rho = pd/(Rd T) + pv/(Rv T); Magnus dew point", "A temp_c C; P pressure_pa Pa =101325; Z rh_percent % =0",
  "kg/m3", "air density, density altitude, dew point, humidity",
  lambda temp_c, pressure_pa, rh_percent: (lambda pv, T: (need(rh_percent <= 100, "rh is 0 to 100"), (lambda rho: (rho, {
      "dew_point_c": (lambda g: 243.12 * g / (17.62 - g))(math.log(rh_percent / 100) + 17.62 * temp_c / (243.12 + temp_c)) if rh_percent else None,
      "density_altitude_m": 44330.8 * (1 - (rho / 1.225) ** 0.234969)}))((pressure_pa - pv) / (287.058 * T) + pv / (461.495 * T)))[1])(
      rh_percent / 100 * 611.2 * math.exp(17.62 * temp_c / (243.12 + temp_c)), temp_c + 273.15),
  {"temp_c": 15, "pressure_pa": 101325}, 1.2250, "101325/(287.058 x 288.15)")
k("duct_size", H, "Round and rectangular-equivalent duct size", "D = sqrt(4Q/(pi v)); De = 1.30 (ab)^0.625/(a+b)^0.25", "P flow_m3s m3/s; P velocity_m_s m/s; Z side_a_m m =0; Z side_b_m m =0",
  "m (diameter)", "duct size, equivalent diameter, rectangular duct",
  lambda flow_m3s, velocity_m_s, side_a_m, side_b_m: (math.sqrt(4 * flow_m3s / (PI * velocity_m_s)), {"equivalent_d_of_sides_m": 1.30 * (side_a_m * side_b_m) ** 0.625 / (side_a_m + side_b_m) ** 0.25 if side_a_m and side_b_m else None}),
  {"flow_m3s": 0.785398, "velocity_m_s": 1}, 1.0, "area 0.7854")
k("latent_heat_load", H, "Latent and sensible heat from mass flow", "Qs = m cp dT; Ql = m hfg", "Z mass_flow_kg_s kg/s; A dt_k K =0; P cp_j_kgk J/kgK =4186; Z phase_change_kg_s kg/s =0; P hfg_j_kg J/kg =2256500",
  "W", "latent heat, sensible heat, boiling, condensing load, mixed air",
  lambda mass_flow_kg_s, dt_k, cp_j_kgk, phase_change_kg_s, hfg_j_kg: mass_flow_kg_s * cp_j_kgk * dt_k + phase_change_kg_s * hfg_j_kg,
  {"mass_flow_kg_s": 1, "dt_k": 10}, 41860.0, "1 x 4186 x 10")
k("mixed_stream_temperature", H, "Mixed air or water temperature", "T = sum Q T/sum Q", "L streams -", "C", "mixed air temperature, mixing box, return and outside air, blending temperature",
  lambda streams: sum(q * t for q, t in streams) / sum(q for q, _ in streams), {"streams": [[3, 20], [1, 0]]}, 15.0, "60/4", "rows [flow, temperature]; same fluid")
k("wall_heat_loss", T, "Heat loss through layered walls and insulated pipes", "R = 1/h + sum t/k; pipe R = ln(r2/r1)/(2 pi k)", "L layers -; A dt_k K; P h_inside W/m2K =8; P h_outside W/m2K =25; P area_m2 m2 =1; Z pipe_d_mm mm =0; P pipe_length_m m =1",
  "W", "heat transfer, u value, pipe insulation, wall conduction, convection",
  lambda layers, dt_k, h_inside, h_outside, area_m2, pipe_d_mm, pipe_length_m: _wall(layers, dt_k, h_inside, h_outside, area_m2, pipe_d_mm, pipe_length_m),
  {"layers": [[100, 0.1]], "dt_k": 11.65, "h_inside": 10, "h_outside": 1e9, "area_m2": 1}, 10.59, "R = 0.1 + 1.0 = 1.1", "layers [thickness mm, conductivity W/mK], inside first")


def _wall(layers, dt, hi, ho, area, d, length):
    if d:
        r = d / 2000
        R = 1 / (hi * 2 * PI * r * length)
        for t, kk in layers:
            R += math.log((r + t / 1000) / r) / (2 * PI * kk * length)
            r += t / 1000
        R += 1 / (ho * 2 * PI * r * length)
    else:
        R = (1 / hi + sum(t / 1000 / kk for t, kk in layers) + 1 / ho) / area
    return dt / R, {"r_total_k_w": R}


k("bernoulli", T, "Bernoulli: downstream pressure", "p2 = p1 + rho (v1^2 - v2^2)/2 + rho g (z1 - z2) - rho g hL", "A p1_pa Pa; Z v1 m/s; Z v2 m/s; A z1_m m =0; A z2_m m =0; Z loss_m m =0; P rho kg/m3 =1000",
  "Pa", "bernoulli equation, velocity pressure, pitot", lambda p1_pa, v1, v2, z1_m, z2_m, loss_m, rho: p1_pa + rho * (v1 * v1 - v2 * v2) / 2 + rho * G * (z1_m - z2_m - loss_m),
  {"p1_pa": 100000, "v1": 0, "v2": 10}, 50000.0, "1000 x 100/2")
k("flow_velocity", T, "Flow, velocity and pipe volume", "Q = v pi d^2/4", "P d_mm mm; P flow_m3h m3/h; Z length_m m =0", "m/s", "velocity in pipe, flow rate, pipe volume, line fill, mass flow",
  lambda d_mm, flow_m3h, length_m: (flow_m3h / 3600 / (PI * (d_mm / 1000) ** 2 / 4), {"volume_m3": PI * (d_mm / 1000) ** 2 / 4 * length_m, "fill_seconds": PI * (d_mm / 1000) ** 2 / 4 * length_m / (flow_m3h / 3600)}),
  {"d_mm": 100, "flow_m3h": 28.2743}, 1.0, "0.007854 m3/s / 0.007854")
k("boiler_efficiency", T, "Boiler direct efficiency and Carnot limit", "eff = m (h_out - h_in)/(fuel x LHV)", "P steam_kg_h kg/h; A h_steam kJ/kg; A h_feed kJ/kg; P fuel_kg_h kg/h; P lhv kJ/kg", "%",
  "boiler efficiency, fuel to steam, evaporation ratio", lambda steam_kg_h, h_steam, h_feed, fuel_kg_h, lhv: (100 * steam_kg_h * (h_steam - h_feed) / (fuel_kg_h * lhv), {"evaporation_ratio": steam_kg_h / fuel_kg_h}),
  {"steam_kg_h": 1000, "h_steam": 2800, "h_feed": 400, "fuel_kg_h": 75, "lhv": 40000}, 80.0, "2.4e6/3e6")
k("carnot_cop", T, "Carnot efficiency and COP limits", "eff = 1 - Tc/Th; COP = Tc/(Th - Tc)", "A t_hot_c C; A t_cold_c C", "% (engine efficiency)", "carnot, ideal cop, maximum efficiency",
  lambda t_hot_c, t_cold_c: (need(t_hot_c > t_cold_c > -273.15, "hot must exceed cold"), (100 * (t_hot_c - t_cold_c) / (t_hot_c + 273.15), {"cop_cooling": (t_cold_c + 273.15) / (t_hot_c - t_cold_c), "cop_heating": (t_hot_c + 273.15) / (t_hot_c - t_cold_c)}))[1],
  {"t_hot_c": 326.85, "t_cold_c": 26.85}, 50.0, "1 - 300/600")
k("control_valve_cv", T, "Liquid control valve Kv and Cv", "Kv = Q sqrt(SG/dp bar); Cv = 1.156 Kv", "P flow_m3h m3/h; P dp_bar bar; P sg - =1", "- (Kv)", "control valve, cv, kv, valve sizing",
  lambda flow_m3h, dp_bar, sg: (lambda kv: (kv, {"cv": 1.156 * kv}))(flow_m3h * math.sqrt(sg / dp_bar)), {"flow_m3h": 10, "dp_bar": 4}, 5.0, "10/2", "non-choked, turbulent liquid")
k("fluid_statics", T, "Hydrostatic pressure and ideal gas state", "p = rho g h; pV = nRT", "Z depth_m m; P rho kg/m3 =1000; Z surface_pa Pa =0", "Pa", "hydrostatic pressure, head to pressure, depth pressure",
  lambda depth_m, rho, surface_pa: surface_pa + rho * G * depth_m, {"depth_m": 10}, 98066.5, "1000 x 9.80665 x 10")
k("ideal_gas", T, "Ideal gas law", "pV = n R T, give three", "Z p_pa Pa =0; Z v_m3 m3 =0; Z n_mol mol =0; Z t_k K =0", "Pa", "ideal gas law, gas pressure volume moles temperature",
  lambda p_pa, v_m3, n_mol, t_k: _gas(p_pa, v_m3, n_mol, t_k), {"v_m3": 8.314462618, "n_mol": 100, "t_k": 300}, 30000.0, "n R T/V with V = R: 100 x 300")


def _gas(p, v, n, t):
    need(sum(x > 0 for x in (p, v, n, t)) == 3, "give exactly three of p, v, n, t")
    R = 8.314462618
    p = p or n * R * t / v
    v = v or n * R * t / p
    n = n or p * v / (R * t)
    t = t or p * v / (n * R)
    return p, {"v_m3": v, "n_mol": n, "t_k": t}


k("cooling_heating_time", T, "Newton cooling and water heating time", "T(t) = Ta + (T0 - Ta) e^(-t/tau); t = m c dT/P", "A start_c C; A ambient_c C; P tau_s s; Z time_s s", "C",
  "newton cooling, time constant, water heating time, tank heating",
  lambda start_c, ambient_c, tau_s, time_s: ambient_c + (start_c - ambient_c) * math.exp(-time_s / tau_s), {"start_c": 100, "ambient_c": 0, "tau_s": 10, "time_s": 10}, 36.788, "100/e")
k("heating_time", T, "Time to heat a tank or charge", "t = m c dT/(P eff)", "P mass_kg kg; A dt_k K; P power_kw kW; P cp_kj_kgk kJ/kgK =4.186; P efficiency - =1", "s",
  "heating time, immersion heater, heating energy", lambda mass_kg, dt_k, power_kw, cp_kj_kgk, efficiency: mass_kg * cp_kj_kgk * dt_k / (power_kw * efficiency),
  {"mass_kg": 100, "dt_k": 10, "power_kw": 4.186}, 1000.0, "4186/4.186")
k("dilution_blend", PR, "Dilution, blending and concentration", "C1 V1 = C2 V2; blend = sum q x/sum q", "L streams -", "same as input concentration", "dilution, blending ratio, mixture concentration, ppm",
  lambda streams: (lambda v: (sum(q * c for q, c in streams) / v, {"total_quantity": v}))(sum(q for q, _ in streams)), {"streams": [[1, 100], [9, 0]]}, 10.0, "100/10", "rows [quantity, concentration]; volumes assumed additive")
k("solution_concentration", PR, "Molarity, mg/L and specific gravity", "M = mass/(MW V)", "P mass_g g; P molar_mass g/mol; P volume_l L", "mol/L", "molarity, ppm concentration, mg per litre, density",
  lambda mass_g, molar_mass, volume_l: (mass_g / molar_mass / volume_l, {"mg_per_l": 1000 * mass_g / volume_l}), {"mass_g": 58.44, "molar_mass": 58.44, "volume_l": 1}, 1.0, "1 mol/L")
k("vapour_pressure", PR, "Vapour pressure by Antoine equation", "log10 P = A - B/(C + T)", "A a -; A b -; A c -; A temp_c C", "same unit as the constants", "antoine, vapor pressure, boiling",
  lambda a, b, c, temp_c: 10 ** (a - b / (c + temp_c)), {"a": 8.07131, "b": 1730.63, "c": 233.426, "temp_c": 100}, 760.0, "water boils at 760 mmHg")
k("gas_compressibility", PR, "Gas compressibility factor (Peng-Robinson)", "largest real root of the PR cubic", "P p_pa Pa; P t_k K; P tc_k K; P pc_pa Pa; A omega -", "- (Z)", "compressibility factor, z factor, real gas, peng robinson",
  lambda p_pa, t_k, tc_k, pc_pa, omega: _pr(p_pa, t_k, tc_k, pc_pa, omega), {"p_pa": 1000, "t_k": 300, "tc_k": 126.2, "pc_pa": 3.39e6, "omega": 0.037}, 1.0, "near ideal at 1 kPa")


def _pr(p, t, tc, pc, w):
    kappa = 0.37464 + 1.54226 * w - 0.26992 * w * w
    alpha = (1 + kappa * (1 - math.sqrt(t / tc))) ** 2
    A = 0.45724 * alpha * (p / pc) / (t / tc) ** 2
    B = 0.0778 * (p / pc) / (t / tc)
    f = lambda z: z ** 3 - (1 - B) * z ** 2 + (A - 3 * B * B - 2 * B) * z - (A * B - B * B - B ** 3)
    z = 1.0 + B + A
    for _ in range(200):
        d = 3 * z * z - 2 * (1 - B) * z + (A - 3 * B * B - 2 * B)
        step = f(z) / d
        z -= step
        if abs(step) < 1e-12:
            break
    return z, {"a": A, "b": B}


k("tire_gearing", V, "Tyre size and road speed in gear", "D = rim + 2 width x aspect; v = rpm pi D/(gear x final)", "P width_mm mm; P aspect_percent %; P rim_in in; Z rpm rpm =0; P gear_ratio - =1; P final_drive - =1",
  "mm (tyre diameter)", "tire size, gear speed, speedometer, rolling circumference",
  lambda width_mm, aspect_percent, rim_in, rpm, gear_ratio, final_drive: (lambda D: (D, {"circumference_mm": PI * D, "speed_kmh": rpm * PI * D * 60 / (gear_ratio * final_drive) / 1e6}))(rim_in * 25.4 + 2 * width_mm * aspect_percent / 100),
  {"width_mm": 200, "aspect_percent": 50, "rim_in": 16}, 606.4, "406.4 + 200")
k("drag_lift", V, "Aerodynamic drag or lift and thrust-to-weight", "F = 0.5 rho v^2 C A", "P velocity m/s; Z coefficient -; P area_m2 m2; P rho kg/m3 =1.225; Z thrust_n N =0; Z mass_kg kg =0", "N",
  "drag force, lift force, thrust to weight, aerodynamic",
  lambda velocity, coefficient, area_m2, rho, thrust_n, mass_kg: (0.5 * rho * velocity ** 2 * coefficient * area_m2, {"thrust_to_weight": thrust_n / (mass_kg * G) if mass_kg else None}),
  {"velocity": 10, "coefficient": 1, "area_m2": 2, "rho": 1}, 100.0, "0.5 x 100 x 2")
k("mach_airspeed", V, "Mach number and true airspeed (ISA)", "a = sqrt(1.4 R T); TAS = CAS sqrt(rho0/rho) (low speed)", "A altitude_m m; Z speed_m_s m/s; Z isa_deviation_c K =0", "- (Mach)",
  "mach number, true airspeed, speed of sound, standard atmosphere",
  lambda altitude_m, speed_m_s, isa_deviation_c: (need(-500 <= altitude_m <= 11000, "troposphere only"), (lambda T, p: (lambda a: (speed_m_s / a, {"speed_of_sound": a, "eas_to_tas_factor": math.sqrt(1.225 / (p / (287.053 * (T + isa_deviation_c))))}))(math.sqrt(1.4 * 287.053 * (T + isa_deviation_c))))(
      288.15 - 0.0065 * altitude_m, 101325 * (1 - 0.0065 * altitude_m / 288.15) ** 5.25588))[1],
  {"altitude_m": 0, "speed_m_s": 340.294}, 1.0, "sea level speed of sound")
k("vehicle_performance", V, "Quarter-mile estimate and stopping distance", "ET = 5.825 (lb/hp)^(1/3); stop = v tr + v^2/(2 mu g)", "P mass_kg kg; P power_kw kW; Z speed_kmh km/h =0; P friction - =0.7; Z reaction_s s =1.5",
  "s (quarter mile)", "quarter mile, stopping distance, braking distance, power to weight",
  lambda mass_kg, power_kw, speed_kmh, friction, reaction_s: (5.825 * (mass_kg * 2.204623 / (power_kw * 1.341022)) ** (1 / 3), {"stopping_m": speed_kmh / 3.6 * reaction_s + (speed_kmh / 3.6) ** 2 / (2 * friction * G)}),
  {"mass_kg": 608.27, "power_kw": 1000}, 5.825, "1 lb per hp", "empirical estimate")
k("rocket_delta_v", V, "Tsiolkovsky rocket equation", "dv = Isp g0 ln(m0/mf)", "P isp_s s; P wet_mass_kg kg; P dry_mass_kg kg", "m/s", "rocket equation, delta v, specific impulse",
  lambda isp_s, wet_mass_kg, dry_mass_kg: (need(wet_mass_kg > dry_mass_kg, "wet mass must exceed dry"), isp_s * G * math.log(wet_mass_kg / dry_mass_kg))[1],
  {"isp_s": 100, "wet_mass_kg": 2.718281828, "dry_mass_kg": 1}, 980.665, "ln e = 1")
k("fuel_injector_size", V, "Fuel injector flow from power", "flow = P BSFC/(n duty)", "P power_kw kW; P bsfc_g_kwh g/kWh; P injectors -; P max_duty - =0.8; P fuel_density kg/L =0.745", "cm3/min",
  "injector size, fuel flow per injector", lambda power_kw, bsfc_g_kwh, injectors, max_duty, fuel_density: power_kw * bsfc_g_kwh / (injectors * max_duty) / fuel_density / 60,
  {"power_kw": 100, "bsfc_g_kwh": 298, "injectors": 4, "max_duty": 1, "fuel_density": 0.745}, 166.667, "29800 g/h /4/0.745/60")
k("reliability", "general", "System reliability: series, parallel and MTBF", "R = e^(-t/MTBF); series product; parallel 1 - product(1-R)", "L reliabilities -; Z parallel - =0", "- (reliability)",
  "reliability, availability, redundancy, mtbf, failure rate",
  lambda reliabilities, parallel: (need(all(0 <= r <= 1 for r in reliabilities) and reliabilities, "values between 0 and 1"), 1 - math.prod(1 - r for r in reliabilities) if parallel else math.prod(reliabilities))[1],
  {"reliabilities": [0.9, 0.9], "parallel": 1}, 0.99, "1 - 0.01")
