"""Coverage-plan names: mechanical, HVAC, fire and machine design."""
import math

from ..core import need
from ._k import G, PI, k, root

M, F, D = "mechanical", "fire", "mechanical_design"


def _load_sum(items):
    out = {str(n): float(v) for n, v in items}
    return math.fsum(out.values()), {"components": out}


k("cooling_load", M, "Sensible and latent cooling load from components", "Qs = sum UA dT + solar + internal + 1.2 V dT; Ql = 3010 V dw",
  "L envelope -; Z solar_w W; Z internal_sensible_w W; Z internal_latent_w W =0; Z airflow_m3s m3/s; A dt_k K; Z dw_kg_kg kg/kg =0", "W",
  "cooling load, hvac load, heat gain, room load, btu",
  lambda envelope, solar_w, internal_sensible_w, internal_latent_w, airflow_m3s, dt_k, dw_kg_kg: (lambda s, l: (s + l, {"sensible_w": s, "latent_w": l, "shr": s / (s + l) if s + l else None}))(
      sum(u * a * d for u, a, d in envelope) + solar_w + internal_sensible_w + 1.2 * 1006 * airflow_m3s * dt_k,
      internal_latent_w + 1.2 * 2501000 * airflow_m3s * dw_kg_kg),
  {"envelope": [[0.5, 100, 10]], "solar_w": 200, "internal_sensible_w": 300, "airflow_m3s": 0, "dt_k": 10}, 1000.0, "500 + 200 + 300",
  "envelope rows are [U W/m2K, area m2, temperature difference K]; steady method")
k("heating_load", M, "Design heating load", "Q = (sum UA + 0.33 n V) dT", "L envelope -; Z air_changes_h 1/h; Z volume_m3 m3; P dt_k K", "W",
  "heating load, heat loss of building, design heat loss",
  lambda envelope, air_changes_h, volume_m3, dt_k: (lambda ua, v: ((ua + v) * dt_k, {"transmission_w": ua * dt_k, "ventilation_w": v * dt_k}))(
      sum(u * a for u, a in envelope), 0.33 * air_changes_h * volume_m3),
  {"envelope": [[0.5, 100]], "air_changes_h": 1, "volume_m3": 100, "dt_k": 20}, 1660.0, "(50 + 33) x 20", "envelope rows are [U, area]")


def _duct(sections, rho, f):
    total, paths, out = 0.0, {}, []
    for name, parent, q, d, length, sum_k in sections:
        need(parent == "" or parent in paths, "list each parent before its children")
        v = q / (PI * d * d / 4)
        dp = (f * length / d + sum_k) * rho * v * v / 2
        paths[name] = dp + paths.get(parent, 0.0)
        out.append({"section": name, "velocity": v, "dp_pa": dp})
    worst = max(paths, key=paths.get)
    return paths[worst], {"index_run_end": worst, "path_pa": paths, "sections": out}


k("duct_network", M, "Duct system index-run pressure drop", "dp = (f L/D + sum K) rho v^2/2, summed along each branch",
  "L sections -; P rho kg/m3 =1.2; P friction_factor - =0.02", "Pa", "duct sizing network, index run, fan static pressure, ductwork",
  lambda sections, rho, friction_factor: _duct(sections, rho, friction_factor),
  {"sections": [["a", "", 0.785398, 1.0, 50, 0]]}, 0.6, "v = 1: 0.02 x 50 x 0.6", "rows [name, parent, flow m3/s, diameter m, length m, sum K]")
k("fan_operating_point", M, "Fan and system curve intersection", "fan dp = a + b Q + c Q^2; system dp = dp0 + R Q^2",
  "L fan_coefficients -; P system_r Pa s2/m6; Z static_pa Pa =0; P q_max_m3s m3/s", "m3/s", "operating point, fan curve, system curve, duty point",
  lambda fan_coefficients, system_r, static_pa, q_max_m3s: (lambda a, b, c: (lambda q: (q, {"pressure_pa": static_pa + system_r * q * q}))(
      root(lambda q: a + b * q + c * q * q - static_pa - system_r * q * q, 0, q_max_m3s, "curves do not cross below q_max")))(*map(float, fan_coefficients)),
  {"fan_coefficients": [500, 0, -10], "system_r": 10, "q_max_m3s": 10}, 5.0, "500 = 20 Q^2")
k("refrigeration_cycle", M, "Vapour-compression cycle from state enthalpies", "COP = (h1 - h4)/(h2 - h1), h4 = h3",
  "A h1_evap_out kJ/kg; A h2_comp_out kJ/kg; A h3_cond_out kJ/kg; Z capacity_kw kW =0", "- (COP cooling)", "refrigeration, cop, vapour compression, heat pump cycle, chiller",
  lambda h1_evap_out, h2_comp_out, h3_cond_out, capacity_kw: (need(h2_comp_out > h1_evap_out > h3_cond_out, "enthalpies are out of order"),
      (lambda q, w: (q / w, {"cop_heating": q / w + 1, "mass_flow_kg_s": capacity_kw / q, "power_kw": capacity_kw * w / q}))(
          h1_evap_out - h3_cond_out, h2_comp_out - h1_evap_out))[1],
  {"h1_evap_out": 400, "h2_comp_out": 440, "h3_cond_out": 240}, 4.0, "160/40", "enthalpies from the refrigerant's property table")

_N = (1167.0521452767, -724213.16703206, -17.073846940092, 12020.82470247, -3232555.0322333, 14.91510861353,
      -4823.2657361591, 405113.40542057, -0.23855557567849, 650.17534844798)


def _psat(t):
    th = t + _N[8] / (t - _N[9])
    a = th * th + _N[0] * th + _N[1]
    b = _N[2] * th * th + _N[3] * th + _N[4]
    c = _N[5] * th * th + _N[6] * th + _N[7]
    return (2 * c / (-b + math.sqrt(b * b - 4 * a * c))) ** 4


k("steam_properties", M, "Saturated steam pressure and latent heat", "IAPWS-IF97 region 4; hfg by Watson correlation from 2256.5 kJ/kg at 100 C",
  "A temp_c C", "MPa (saturation)", "steam table, saturation pressure, latent heat of steam, boiling point",
  lambda temp_c: (need(0 <= temp_c <= 373.9, "0 to 373.9 C"),
      (_psat(temp_c + 273.15), {"latent_kj_kg_approx": 2256.5 * max(0.0, (647.096 - temp_c - 273.15) / (647.096 - 373.15)) ** 0.38}))[1],
  {"temp_c": 26.85}, 0.00353659, "IF97 verification value at 300 K", "latent heat is approximate; use a full table for enthalpy")
k("relief_valve_sizing", M, "Relief valve orifice area (API 520, gas critical or liquid)",
  "gas A = W/(C Kd P1 Kb Kc) sqrt(TZ/M); liquid A = 11.78 Q/(Kd Kw Kc Kv) sqrt(G/dp)",
  "Z mass_kg_h kg/h =0; Z p1_kpa_abs kPa =0; Z temp_k K =0; P z - =1; Z mw - =0; P k_ratio - =1.4; Z liquid_l_min L/min =0; Z dp_kpa kPa =0; P sg - =1; P kd - =0.975",
  "mm2", "relief valve, psv sizing, api 520, orifice area, safety valve",
  lambda mass_kg_h, p1_kpa_abs, temp_k, z, mw, k_ratio, liquid_l_min, dp_kpa, sg, kd: _relief(mass_kg_h, p1_kpa_abs, temp_k, z, mw, k_ratio, liquid_l_min, dp_kpa, sg, kd),
  {"liquid_l_min": 1000, "dp_kpa": 1000, "sg": 1, "kd": 0.65}, 573.1, "11.78 x 1000/0.65 x sqrt(0.001)",
  "no backpressure or viscosity corrections; subcritical gas flow not covered")


def _relief(w, p1, t, z, mw, kr, q, dp, sg, kd):
    if q:
        need(dp > 0, "give dp_kpa for liquid relief")
        return 11.78 * q / kd * math.sqrt(sg / dp), {"case": "liquid"}
    need(w > 0 and p1 > 0 and t > 0 and mw > 0, "gas relief needs mass_kg_h, p1_kpa_abs, temp_k and mw")
    c = 0.03948 * math.sqrt(kr * (2 / (kr + 1)) ** ((kr + 1) / (kr - 1)))
    return w / (c * kd * p1) * math.sqrt(t * z / mw), {"case": "gas", "coefficient_c": c}


k("pipe_support_span", M, "Maximum pipe support span by stress and deflection", "stress L = sqrt(10 Z S/w); deflection L = (128 E I d/(w))^0.25 (semi-fixed)",
  "P w_n_m N/m; P z_m3 m3; P i_m4 m4; P e_pa Pa; P allow_stress_pa Pa; P allow_deflection_m m", "m", "pipe support spacing, hanger spacing, support span",
  lambda w_n_m, z_m3, i_m4, e_pa, allow_stress_pa, allow_deflection_m: (lambda a, b: (min(a, b), {"stress_span_m": a, "deflection_span_m": b}))(
      math.sqrt(10 * z_m3 * allow_stress_pa / w_n_m), (128 * e_pa * i_m4 * allow_deflection_m / w_n_m) ** 0.25),
  {"w_n_m": 100, "z_m3": 1e-5, "i_m4": 1e-6, "e_pa": 2e11, "allow_stress_pa": 1e7, "allow_deflection_m": 0.0025}, 3.1623,
  "stress sqrt(10) = 3.162 governs; deflection 640^0.25 = 5.03")
k("pipe_thermal_stress", M, "Restrained pipe thermal stress and guided-cantilever leg", "s = E a dT; expansion = a L dT; leg = sqrt(3 E D d/Sa)",
  "P e_pa Pa; P alpha 1/K; A dt_k K; P length_m m; P od_m m; P allow_pa Pa", "Pa (fully restrained)", "thermal stress, pipe expansion, expansion loop, flexibility",
  lambda e_pa, alpha, dt_k, length_m, od_m, allow_pa: (e_pa * alpha * dt_k, {"expansion_m": alpha * length_m * dt_k,
      "leg_required_m": math.sqrt(3 * e_pa * od_m * abs(alpha * length_m * dt_k) / allow_pa)}),
  {"e_pa": 2e11, "alpha": 1.2e-5, "dt_k": 100, "length_m": 10, "od_m": 0.1, "allow_pa": 1e8}, 2.4e8, "2e11 x 1.2e-3")
k("compressible_flow", M, "Isentropic ratios and choked mass flow", "T0/T = 1 + (g-1)/2 M^2; p0/p = (T0/T)^(g/(g-1))",
  "Z mach -; P gamma - =1.4; Z p0_pa Pa =0; P t0_k K =293.15; P r_gas J/kgK =287; Z throat_m2 m2 =0", "- (p0/p)", "isentropic flow, mach number, choked flow, nozzle, stagnation",
  lambda mach, gamma, p0_pa, t0_k, r_gas, throat_m2: (lambda tr: (tr ** (gamma / (gamma - 1)), {"t0_over_t": tr,
      "area_ratio": (2 / (gamma + 1) * tr) ** ((gamma + 1) / (2 * (gamma - 1))) / mach if mach else None,
      "choked_mass_flow_kg_s": p0_pa * throat_m2 * math.sqrt(gamma / (r_gas * t0_k)) * (2 / (gamma + 1)) ** ((gamma + 1) / (2 * (gamma - 1)))}))(
      1 + (gamma - 1) / 2 * mach ** 2),
  {"mach": 1}, 1.8929, "1.2^3.5")


def _sprinkler(heads, k_factor, p_min, c):
    p = p_min
    q_total, out = 0.0, []
    for length, d_mm, extra_dz in heads:
        q = k_factor * math.sqrt(p)
        q_total += q
        hf = 6.05e5 * length * q_total ** 1.85 / (c ** 1.85 * d_mm ** 4.87)
        out.append({"head_pressure_bar": p, "head_flow_lpm": q, "pipe_flow_lpm": q_total, "loss_bar": hf})
        p += hf + extra_dz * 0.0981
    return p, {"total_flow_lpm": q_total, "heads": out}


k("sprinkler_hydraulics", F, "Sprinkler branch line: source pressure and flow", "q = K sqrt(p); p_loss = 6.05e5 L Q^1.85/(C^1.85 d^4.87) bar",
  "L segments -; P k_factor L/min/bar^0.5; P min_pressure_bar bar; P c - =120", "bar (at source)", "sprinkler calculation, hydraulic calculation, k factor, branch line, nfpa 13",
  lambda segments, k_factor, min_pressure_bar, c: _sprinkler(segments, k_factor, min_pressure_bar, c),
  {"segments": [[0, 25, 0]], "k_factor": 80, "min_pressure_bar": 1}, 1.0, "one head, no pipe",
  "segments from the remote head toward the source: [pipe length m incl. fittings, inside d mm, rise m]; single line")
k("egress_time", F, "Evacuation movement time (SFPE hydraulic model)", "speed S = k(1 - 0.266 D); flow = S D We; t = travel/S + N/flow",
  "P persons -; P travel_m m; P effective_width_m m; P density p/m2 =1.9; P k m/s =1.4; Z premovement_s s =0", "s",
  "evacuation time, rset, egress, occupant movement",
  lambda persons, travel_m, effective_width_m, density, k, premovement_s: (need(density < 3.76, "density above 3.76 means no movement"),
      (lambda s: (premovement_s + travel_m / s + persons / (min(s * density, 1.32) * effective_width_m), {"speed_m_s": s, "specific_flow": min(s * density, 1.32)}))(
          min(1.19, k * (1 - 0.266 * density))))[1],
  {"persons": 100, "travel_m": 0.6923, "effective_width_m": 1, "density": 1.9}, 77.01, "S = 0.69244; 100 persons / 1.31564 = 76.01, plus 1.0 s travel", "queue at one controlling exit; stairs need their own k")
k("smoke_layer_filling", F, "Smoke layer descent in an enclosure (NFPA 92 steady fire)", "z/H = 1.11 - 0.28 ln(t Q^(1/3)/(H^(4/3) A/H^2))",
  "P time_s s; P q_kw kW; P height_m m; P floor_area_m2 m2", "m (layer height)", "smoke filling, smoke layer, asset, atrium, nfpa 92",
  lambda time_s, q_kw, height_m, floor_area_m2: (need(0.9 <= floor_area_m2 / height_m ** 2 <= 23, "A/H^2 outside 0.9 to 23"),
      height_m * min(1.0, max(0.0, 1.11 - 0.28 * math.log(time_s * q_kw ** (1 / 3) / height_m ** (4 / 3) / (floor_area_m2 / height_m ** 2)))))[1],
  {"time_s": 215.44, "q_kw": 1000, "height_m": 10, "floor_area_m2": 1000}, 4.653, "argument 2154.4/21.544/10 = 10; (1.11 - 0.28 ln 10) x 10")
k("fire_water_supply", F, "Available fire flow from a hydrant flow test", "Q2 = Q1 ((S - P2)/(S - R))^0.54",
  "P static_bar bar; P residual_bar bar; P test_flow_lpm L/min; Z target_bar bar =1.4; Z demand_lpm L/min =0", "L/min", "hydrant flow test, fire flow, water supply curve",
  lambda static_bar, residual_bar, test_flow_lpm, target_bar, demand_lpm: (need(static_bar > residual_bar and static_bar > target_bar, "static must exceed residual and target"),
      (lambda q: (q, {"adequate": q >= demand_lpm, "pressure_at_demand_bar": static_bar - (static_bar - residual_bar) * (demand_lpm / test_flow_lpm) ** 1.85}))(
          test_flow_lpm * ((static_bar - target_bar) / (static_bar - residual_bar)) ** 0.54))[1],
  {"static_bar": 5, "residual_bar": 3, "test_flow_lpm": 1000, "target_bar": 3}, 1000.0, "same drop, same flow")
k("gear_rating", D, "Spur gear tooth bending and contact stress (AGMA form)", "sb = Ft K/(b m J); sc = Cp sqrt(Ft K/(b d I))",
  "P ft_n N; P face_mm mm; P module_mm mm; P j -; P pinion_d_mm mm; P i -; P cp sqrtMPa =191; P k_overall - =1", "MPa (bending)",
  "gear stress, agma, lewis, tooth bending, pitting",
  lambda ft_n, face_mm, module_mm, j, pinion_d_mm, i, cp, k_overall: (ft_n * k_overall / (face_mm * module_mm * j),
      {"contact_mpa": cp * math.sqrt(ft_n * k_overall / (face_mm * pinion_d_mm * i))}),
  {"ft_n": 3000, "face_mm": 30, "module_mm": 3, "j": 0.333333, "pinion_d_mm": 60, "i": 0.1}, 100.0, "3000/(90/3)",
  "J, I and the K factors come from the rating standard")
k("bolted_joint_stiffness", D, "Bolted joint stiffness and load share (Wileman)", "km = E d A e^(B d/l); C = kb/(kb+km)",
  "P d_m m; P grip_m m; P e_member_pa Pa; P bolt_area_m2 m2; P e_bolt_pa Pa; Z load_n N =0; Z preload_n N =0; P a - =0.78715; P b - =0.62873",
  "- (joint constant C)", "joint stiffness, bolt load sharing, preload separation, gasket",
  lambda d_m, grip_m, e_member_pa, bolt_area_m2, e_bolt_pa, load_n, preload_n, a, b: (lambda kb, km: (kb / (kb + km), {"bolt_stiffness": kb, "member_stiffness": km,
      "bolt_force_n": preload_n + kb / (kb + km) * load_n, "separation_load_n": preload_n / (1 - kb / (kb + km))}))(
      bolt_area_m2 * e_bolt_pa / grip_m, e_member_pa * d_m * a * math.exp(b * d_m / grip_m)),
  {"d_m": 0.01, "grip_m": 0.02, "e_member_pa": 200e9, "bolt_area_m2": 7.854e-5, "e_bolt_pa": 200e9}, 0.2670,
  "kb = 7.854e8; km = 2e9 x 0.78715 x e^0.31437 = 2.1557e9", "steel-type members, same material")
