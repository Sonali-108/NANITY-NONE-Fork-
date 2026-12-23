"""Closed-form engineering methods from the coverage plan. Code factors are inputs, never built in."""
import math

from ..core import need
from ._spec import A, L, P, Z, formula

G = 9.80665


def f(name, d, title, text, inputs, unit, source, aliases, fn, example, caveats=""):
    formula(name, d, title, text, inputs, unit, source, aliases, fn, example, caveats, aliases)


# ------------------------------------------------------------------ mechanical and hydraulic
f("head_from_pressure", "mechanical", "Fluid head from a pressure difference", "h = dp / (rho g)",
  [Z("pressure_pa", "Pa", "pressure difference"), P("rho", "kg/m3", "density", 1000.0), Z("static_m", "m", "static lift to add", 0.0)],
  "m", "Fluid statics", "head, pressure head, total head",
  lambda pressure_pa, rho, static_m: pressure_pa / (rho * G) + static_m,
  ("98066.5 Pa of water", {"pressure_pa": 98066.5}, 10.0, "98066.5/(1000 x 9.80665)"))
f("water_hammer", "mechanical", "Joukowsky surge pressure from sudden valve closure",
  "a = sqrt((K/rho)/(1 + K D/(E t))); dp = rho a dv",
  [P("velocity_change", "m/s", "velocity stopped"), P("d_m", "m", "inside diameter"), P("wall_m", "m", "wall thickness"),
   P("pipe_modulus_pa", "Pa", "pipe E"), P("bulk_modulus_pa", "Pa", "fluid bulk modulus", 2.2e9), P("rho", "kg/m3", "density", 1000.0)],
  "Pa", "Joukowsky", "water hammer, surge pressure, valve closure, pressure transient",
  lambda velocity_change, d_m, wall_m, pipe_modulus_pa, bulk_modulus_pa, rho: (
      rho * (a := math.sqrt(bulk_modulus_pa / rho / (1 + bulk_modulus_pa * d_m / (pipe_modulus_pa * wall_m)))) * velocity_change,
      {"wave_speed_m_s": a}),
  ("1 m/s in a nearly rigid pipe", {"velocity_change": 1, "d_m": 0.1, "wall_m": 0.01, "pipe_modulus_pa": 1e20}, 1483240.0, "1000 x sqrt(2.2e6)"),
  "instant closure (faster than 2L/a); slower closure gives less")
f("vibration_isolation", "mechanical", "Isolator transmissibility", "T = sqrt((1+(2 z r)^2)/((1-r^2)^2+(2 z r)^2)), r = f/fn",
  [P("forcing_hz", "Hz", "forcing frequency"), P("natural_hz", "Hz", "mounted natural frequency"), Z("damping", "-", "damping ratio", 0.0)],
  "- (transmissibility)", "Vibration theory", "isolator, isolation efficiency, transmissibility, mounting",
  lambda forcing_hz, natural_hz, damping: (
      t := math.sqrt((1 + (2 * damping * (r := forcing_hz / natural_hz)) ** 2) / ((1 - r * r) ** 2 + (2 * damping * r) ** 2)),
      {"isolation_percent": 100 * (1 - t)}),
  ("r = 3, undamped", {"forcing_hz": 30, "natural_hz": 10}, 0.125, "1/8"), "undamped resonance (r = 1) has no finite value")
f("critical_speed", "mechanical_design", "Shaft critical speed (Rayleigh)", "w = sqrt(g sum m d / sum m d^2)",
  [L("masses", "kg", "lumped masses"), L("deflections", "m", "static deflection under each mass")], "rpm", "Rayleigh's method",
  "whirling, critical speed, rayleigh, rotor, shaft whirl",
  lambda masses, deflections: (need(len(masses) == len(deflections) and len(masses) > 0, "one deflection per mass"),
      math.sqrt(G * sum(m * d for m, d in zip(masses, deflections)) / sum(m * d * d for m, d in zip(masses, deflections))) * 30 / math.pi)[1],
  ("one disc, 1 mm sag", {"masses": [10], "deflections": [0.001]}, 945.66, "sqrt(9806.65) x 30/pi"))
f("miner_damage", "mechanical_design", "Cumulative fatigue damage (Palmgren-Miner)", "D = sum n_i/N_i",
  [L("blocks", "-", "[[cycles applied, cycles to failure], ...]")], "- (damage)", "Miner's rule", "miner, fatigue damage, cumulative damage",
  lambda blocks: (d := sum(float(n) / float(N) for n, N in blocks), {"life_repeats": 1 / d if d else None}),
  ("two blocks", {"blocks": [[1000, 10000], [500, 1000]]}, 0.6, "0.1 + 0.5"))


def _rainflow(series):
    need(len(series) >= 3, "need three or more values")
    s = [float(series[0])]
    for x in map(float, series[1:]):
        if x == s[-1]:
            continue
        if len(s) > 1 and (x - s[-1]) * (s[-1] - s[-2]) > 0:
            s[-1] = x
        else:
            s.append(x)
    stack, cycles = [], []
    for p in s:
        stack.append(p)
        while len(stack) >= 3:
            x, y = abs(stack[-1] - stack[-2]), abs(stack[-2] - stack[-3])
            if x < y:
                break
            if len(stack) == 3:                 # Y holds the starting point: half cycle
                cycles.append((y, (stack[0] + stack[1]) / 2, 0.5))
                stack.pop(0)
            else:
                cycles.append((y, (stack[-2] + stack[-3]) / 2, 1.0))
                del stack[-3:-1]
    cycles += [(abs(b - a), (a + b) / 2, 0.5) for a, b in zip(stack, stack[1:])]
    return sum(c for _, _, c in cycles), {"cycles_range_mean_count": [list(c) for c in cycles]}


f("rainflow_count", "mechanical_design", "Rainflow cycle counting (ASTM E1049)", "three-point rainflow on turning points",
  [L("series", "-", "load or stress history")], "cycles", "ASTM E1049", "rainflow, cycle counting, load history",
  _rainflow, ("E1049 example", {"series": [-2, 1, -3, 5, -1, 3, -4, 4, -2]}, 4.0, "half cycles 3,4,8,9,8,6 and one full 4"))
f("fracture_crack_growth", "mechanical_design", "Stress intensity and Paris-law crack growth life",
  "K = Y s sqrt(pi a); N = integral da / (C dK^m)",
  [P("stress_range_mpa", "MPa", "stress range"), P("a0_m", "m", "initial crack"), P("af_m", "m", "final crack"),
   P("paris_c", "-", "C, for da/dN in m/cycle and dK in MPa sqrt(m)"), P("paris_m", "-", "exponent m"), P("y", "-", "geometry factor", 1.0)],
  "cycles", "Paris law", "crack growth, paris law, fracture, stress intensity",
  lambda stress_range_mpa, a0_m, af_m, paris_c, paris_m, y: (need(af_m > a0_m, "af_m must exceed a0_m"),
      (lambda k, e: (math.log(af_m / a0_m) if abs(e) < 1e-12 else (af_m ** e - a0_m ** e) / e) / k)(
          paris_c * (y * stress_range_mpa * math.sqrt(math.pi)) ** paris_m, 1 - paris_m / 2))[1],
  ("m = 2", {"stress_range_mpa": 100, "a0_m": 0.001, "af_m": 0.01, "paris_c": 1e-11, "paris_m": 2}, 7329355.0, "ln 10/(1e-11 x 1e4 x pi)"),
  "constant Y and constant amplitude")
f("contact_stress_spheres", "mechanical_design", "Hertz contact between two spheres", "a = (3 F R/(4 E*))^(1/3); p0 = 3F/(2 pi a^2)",
  [P("force_n", "N", "normal force"), P("r1_m", "m", "radius 1"), P("r2_m", "m", "radius 2 (large for a flat)"),
   P("e1_pa", "Pa", "E1"), P("e2_pa", "Pa", "E2"), Z("nu1", "-", "Poisson 1", 0.3), Z("nu2", "-", "Poisson 2", 0.3)],
  "Pa", "Hertz theory", "hertz, contact stress, contact pressure",
  lambda force_n, r1_m, r2_m, e1_pa, e2_pa, nu1, nu2: (
      3 * force_n / (2 * math.pi * (a := (3 * force_n / (4 * r1_m ** -1 + 4 * r2_m ** -1) /
                                          (1 / ((1 - nu1 ** 2) / e1_pa + (1 - nu2 ** 2) / e2_pa))) ** (1 / 3)) ** 2),
      {"contact_radius_m": a}),
  ("steel balls, 100 N", {"force_n": 100, "r1_m": 0.01, "r2_m": 0.01, "e1_pa": 210e9, "e2_pa": 210e9}, 2.17613e9, "a = (0.375/115.385e9)^(1/3) = 1.4812e-4; 300/(2 pi a^2)"))
f("settling_velocity", "environmental", "Stokes settling velocity of a small sphere", "v = g d^2 (rp - rf)/(18 mu)",
  [P("d_m", "m", "particle diameter"), P("rho_p", "kg/m3", "particle density"), P("rho", "kg/m3", "fluid density", 1000.0),
   P("mu", "Pa s", "viscosity", 0.001)], "m/s", "Stokes law", "stokes, settling, sedimentation, terminal velocity",
  lambda d_m, rho_p, rho, mu: (v := G * d_m ** 2 * (rho_p - rho) / (18 * mu),
      (need(rho * abs(v) * d_m / mu < 1, "Reynolds number is 1 or more: Stokes law does not apply"), {"reynolds": rho * abs(v) * d_m / mu})[1]),
  ("50 um sand", {"d_m": 50e-6, "rho_p": 2650}, 0.0022474, "9.80665 x 2.5e-9 x 1650/0.018"))
f("activated_sludge", "environmental", "Aeration tank retention times and loading", "HRT = V/Q; SRT = V X/(Qw Xw + Qe Xe); F/M = Q S0/(V X)",
  [P("volume_m3", "m3", "tank volume"), P("flow_m3d", "m3/d", "influent flow"), P("mlss", "mg/L", "mixed liquor solids"),
   P("waste_m3d", "m3/d", "waste sludge flow"), P("waste_ss", "mg/L", "waste solids"), Z("effluent_ss", "mg/L", "effluent solids", 0.0),
   Z("bod_in", "mg/L", "influent BOD", 0.0)], "days (SRT)", "Wastewater process design", "srt, hrt, sludge age, mlss, food to microorganism",
  lambda volume_m3, flow_m3d, mlss, waste_m3d, waste_ss, effluent_ss, bod_in: (
      volume_m3 * mlss / (waste_m3d * waste_ss + (flow_m3d - waste_m3d) * effluent_ss),
      {"hrt_hours": 24 * volume_m3 / flow_m3d, "f_to_m": flow_m3d * bod_in / (volume_m3 * mlss)}),
  ("simple", {"volume_m3": 1000, "flow_m3d": 4000, "mlss": 3000, "waste_m3d": 50, "waste_ss": 6000}, 10.0, "3e6/3e5"))
f("gaussian_plume", "environmental", "Ground-reflected Gaussian plume concentration",
  "C = Q/(2 pi u sy sz) exp(-y^2/2sy^2) [exp(-(z-H)^2/2sz^2) + exp(-(z+H)^2/2sz^2)]",
  [P("q_g_s", "g/s", "emission rate"), P("u", "m/s", "wind speed"), P("sigma_y", "m", "from the chosen stability scheme"),
   P("sigma_z", "m", "from the chosen stability scheme"), Z("h_m", "m", "effective release height"), A("y_m", "m", "crosswind offset", 0.0),
   Z("z_m", "m", "receptor height", 0.0)], "g/m3", "Gaussian plume", "dispersion, gaussian, emission concentration, stack",
  lambda q_g_s, u, sigma_y, sigma_z, h_m, y_m, z_m: q_g_s / (2 * math.pi * u * sigma_y * sigma_z) * math.exp(-y_m ** 2 / (2 * sigma_y ** 2))
      * (math.exp(-(z_m - h_m) ** 2 / (2 * sigma_z ** 2)) + math.exp(-(z_m + h_m) ** 2 / (2 * sigma_z ** 2))),
  ("ground release", {"q_g_s": 100, "u": 5, "sigma_y": 10, "sigma_z": 10, "h_m": 0}, 0.063662, "100/(pi x 500)"))
f("water_scaling_index", "mechanical", "Langelier and Ryznar indices", "pHs from TDS, temperature, Ca hardness, alkalinity; LSI = pH - pHs; RSI = 2 pHs - pH",
  [P("ph", "-", "measured pH"), P("temp_c", "C", "temperature"), P("tds", "mg/L", "dissolved solids"),
   P("ca_hardness", "mg/L CaCO3", "calcium hardness"), P("alkalinity", "mg/L CaCO3", "total alkalinity")], "- (LSI)", "Langelier / Ryznar",
  "langelier, ryznar, lsi, scaling, corrosion index, cycles of concentration",
  lambda ph, temp_c, tds, ca_hardness, alkalinity: (
      ph - (phs := 9.3 + (math.log10(tds) - 1) / 10 + (-13.12 * math.log10(temp_c + 273) + 34.55)
            - (math.log10(ca_hardness) - 0.4) - math.log10(alkalinity)), {"ph_s": phs, "rsi": 2 * phs - ph}),
  ("reference water", {"ph": 7.5, "temp_c": 25, "tds": 320, "ca_hardness": 150, "alkalinity": 34}, -0.7313, "9.3 + .1505 + 2.0884 - 1.7761 - 1.5315 = 8.2313"),
  "approximation for fresh water; example rtol is wide")
f("flush_and_dose", "mechanical", "Pipe flush flow, rinse time and dose mass", "Q = v A; t = n V/Q; mass = concentration x V",
  [P("d_m", "m", "largest inside diameter in the loop"), P("velocity", "m/s", "required flush velocity"), P("volume_m3", "m3", "system volume"),
   Z("displacements", "-", "rinse volume changes", 3.0), Z("dose_mg_l", "mg/L", "product concentration", 0.0)], "m3/s", "Continuity",
  "flush, flushing velocity, rinse, chemical dose, cleaning",
  lambda d_m, velocity, volume_m3, displacements, dose_mg_l: (q := velocity * math.pi * d_m ** 2 / 4,
      {"rinse_seconds": displacements * volume_m3 / q, "product_kg": dose_mg_l * volume_m3 / 1000}),
  ("DN100 at 1.5 m/s", {"d_m": 0.1, "velocity": 1.5, "volume_m3": 2}, 0.011781, "1.5 x 0.007854"))

# ------------------------------------------------------------------ electrical and electronics
f("ac_resistance_temperature", "electrical", "Conductor resistance at temperature", "R = R20 (1 + a (T - 20)) (1 + ys + yp)",
  [P("r20", "ohm/km", "dc resistance at 20 C"), A("temp_c", "C", "conductor temperature"), P("alpha", "1/K", "coefficient", 0.00393),
   Z("skin", "-", "skin factor ys", 0.0), Z("proximity", "-", "proximity factor yp", 0.0)], "ohm/km", "IEC 60287 form",
  "ac resistance, temperature correction of resistance",
  lambda r20, temp_c, alpha, skin, proximity: r20 * (1 + alpha * (temp_c - 20)) * (1 + skin + proximity),
  ("copper at 90 C", {"r20": 0.1, "temp_c": 90}, 0.12751, "0.1 x 1.2751"))
f("conductor_sag_tension", "electrical", "Parabolic sag of a level span", "D = w S^2/(8 H); length = S + 8 D^2/(3 S)",
  [P("span_m", "m", "span"), P("weight_n_m", "N/m", "resultant load per length"), P("tension_n", "N", "horizontal tension")], "m",
  "Parabolic approximation", "sag, conductor sag, overhead line, catenary",
  lambda span_m, weight_n_m, tension_n: (s := weight_n_m * span_m ** 2 / (8 * tension_n), {"length_m": span_m + 8 * s * s / (3 * span_m)}),
  ("100 m span", {"span_m": 100, "weight_n_m": 8, "tension_n": 10000}, 1.0, "8e4/8e4"), "level supports, sag under about 10 % of span")
f("cable_pull_tension", "electrical", "Pulling tension and sidewall pressure through straights and bends",
  "straight: T += w mu L; bend: T = T e^(mu theta); SWP = T/R",
  [Z("start_n", "N", "tension entering"), P("weight_n_m", "N/m", "cable weight"), P("mu", "-", "friction coefficient"),
   L("route", "-", "[['straight', length_m], ['bend', angle_deg, radius_m], ...] in pulling order")], "N", "Pulling formulas",
  "cable pulling, pulling tension, sidewall pressure, swbp",
  lambda start_n, weight_n_m, mu, route: _pull(start_n, weight_n_m, mu, route),
  ("10 m straight", {"start_n": 0, "weight_n_m": 100, "mu": 0.5, "route": [["straight", 10]]}, 500.0, "100 x 0.5 x 10"),
  "level route, single cable; add weight-correction factor for several in a duct")


def _pull(t, w, mu, route):
    swp = 0.0
    for seg in route:
        need(seg[0] in ("straight", "bend"), "segment is straight or bend")
        if seg[0] == "straight":
            t += w * mu * float(seg[1])
        else:
            t *= math.exp(mu * math.radians(float(seg[1])))
            need(float(seg[2]) > 0, "bend radius must be positive")
            swp = max(swp, t / float(seg[2]))
    return t, {"max_sidewall_n_per_m": swp}


def _chain(nodes, v_nominal):
    drop, path = {}, {}
    pending = list(nodes)
    while pending:
        ready = [n for n in pending if n[1] == "" or n[1] in drop]
        need(ready, "a parent is missing or the tree has a cycle")
        for name, parent, v in ready:
            need(name not in drop, f"duplicate node {name}")
            drop[name] = float(v) + drop.get(parent, 0.0)
        pending = [n for n in pending if n not in ready]
    worst = max(drop, key=drop.get)
    return 100 * drop[worst] / v_nominal, {"worst_node": worst, "cumulative_volts": drop}


f("voltage_drop_chain", "electrical", "Cumulative voltage drop along a feeder tree", "drop(node) = drop(parent) + own drop",
  [L("segments", "-", "[[node, parent or '', own drop V], ...]"), P("v_nominal", "V", "nominal voltage")], "%", "Circuit theory",
  "cumulative voltage drop, feeder and branch, drop chain",
  lambda segments, v_nominal: _chain(segments, v_nominal),
  ("feeder and branch", {"segments": [["P", "", 4], ["L", "P", 6]], "v_nominal": 400}, 2.5, "10/400"))
f("arc_flash_lee", "electrical", "Arc-flash incident energy, Lee method", "E = 2.142e6 V Ibf t / D^2 (J/cm2), shown in cal/cm2; boundary at 5.0 J/cm2",
  [P("v_kv", "kV", "system voltage"), P("bolted_ka", "kA", "bolted fault current"), P("time_s", "s", "clearing time"),
   P("distance_mm", "mm", "working distance")], "cal/cm2", "R. Lee 1982; IEEE 1584-2002 form",
  "arc flash, incident energy, arc flash boundary",
  lambda v_kv, bolted_ka, time_s, distance_mm: (2.142e6 * v_kv * bolted_ka * time_s / distance_mm ** 2 / 4.184,
      {"boundary_mm": math.sqrt(2.142e6 * v_kv * bolted_ka * time_s / 5.0)}),
  ("15 kV", {"v_kv": 15, "bolted_ka": 10, "time_s": 0.1, "distance_mm": 1000}, 7.67925, "2.142e6 x 15 x 10 x 0.1 / 1000^2 = 32.13 J/cm2; /4.184"),
  "conservative open-air estimate only; IEEE 1584-2018 replaces it in its range: check which the project requires")
f("heatsink_thermal", "electronics", "Junction temperature through a thermal resistance stack", "Tj = Ta + P (Rjc + Rcs + Rsa)",
  [Z("power_w", "W", "dissipation"), A("ambient_c", "C", "ambient"), Z("r_jc", "K/W", "junction to case"), Z("r_cs", "K/W", "case to sink"),
   Z("r_sa", "K/W", "sink to ambient")], "C", "Thermal resistance network", "heat sink, junction temperature, thermal resistance",
  lambda power_w, ambient_c, r_jc, r_cs, r_sa: ambient_c + power_w * (r_jc + r_cs + r_sa),
  ("10 W", {"power_w": 10, "ambient_c": 25, "r_jc": 1, "r_cs": 0.5, "r_sa": 3.5}, 75.0, "25+50"))
f("buck_boost_converter", "electronics", "Ideal buck and boost duty cycle and inductor ripple", "buck D = Vo/Vi; boost D = 1 - Vi/Vo; dI = Vl D/(L f)",
  [P("v_in", "V", "input"), P("v_out", "V", "output"), P("inductance_h", "H", "inductor"), P("freq_hz", "Hz", "switching frequency")],
  "- (duty)", "Ideal CCM converter", "buck, boost, dc dc converter, duty cycle, ripple current",
  lambda v_in, v_out, inductance_h, freq_hz: (need(v_in != v_out, "no conversion needed"),
      (d := v_out / v_in if v_out < v_in else 1 - v_in / v_out,
       {"ripple_a": ((v_in - v_out) if v_out < v_in else v_in) * d / (inductance_h * freq_hz), "mode": "buck" if v_out < v_in else "boost"}))[1],
  ("12 to 3 V", {"v_in": 12, "v_out": 3, "inductance_h": 1e-5, "freq_hz": 500000}, 0.25, "3/12"), "lossless, continuous conduction")
f("opamp_stage", "electronics", "Ideal op-amp gain and bandwidth", "inverting -Rf/Ri; non-inverting 1 + Rf/Ri; bw = GBW/noise gain",
  [P("rf", "ohm", "feedback"), P("ri", "ohm", "input"), Z("inverting", "-", "1 inverting, 0 non-inverting", 0.0), Z("gbw_hz", "Hz", "gain-bandwidth", 0.0)],
  "- (gain)", "Ideal op-amp", "op amp, amplifier gain, bandwidth",
  lambda rf, ri, inverting, gbw_hz: (-rf / ri if inverting else 1 + rf / ri, {"bandwidth_hz": gbw_hz / (1 + rf / ri) if gbw_hz else None}),
  ("9k over 1k", {"rf": 9000, "ri": 1000}, 10.0, "1+9"))
f("voltage_divider_tolerance", "electronics", "Divider output with worst-case resistor tolerance", "Vo = Vi R2/(R1+R2)",
  [P("v_in", "V", "input"), P("r1", "ohm", "top"), P("r2", "ohm", "bottom"), Z("tolerance_percent", "%", "resistor tolerance", 1.0)],
  "V", "Circuit theory", "voltage divider, potential divider, resistor tolerance",
  lambda v_in, r1, r2, tolerance_percent: (v_in * r2 / (r1 + r2), (lambda t: {
      "v_min": v_in * r2 * (1 - t) / (r1 * (1 + t) + r2 * (1 - t)), "v_max": v_in * r2 * (1 + t) / (r1 * (1 - t) + r2 * (1 + t))})(tolerance_percent / 100)),
  ("equal pair", {"v_in": 10, "r1": 1000, "r2": 1000}, 5.0, "half"))
f("pcb_trace_width", "electronics", "PCB trace width for a temperature rise (IPC-2221 form)", "A_mil2 = (I/(k dT^b))^(1/c); width = A/thickness",
  [P("current_a", "A", "current"), P("rise_c", "C", "temperature rise"), P("thickness_mil", "mil", "copper thickness (1 oz = 1.37)"),
   P("k", "-", "from the standard: external or internal"), P("b", "-", "from the standard", 0.44), P("c", "-", "from the standard", 0.725)],
  "mil", "IPC-2221 curve fit", "trace width, pcb track, ipc 2221",
  lambda current_a, rise_c, thickness_mil, k, b, c: (current_a / (k * rise_c ** b)) ** (1 / c) / thickness_mil,
  ("1 A, 10 C external", {"current_a": 1, "rise_c": 10, "thickness_mil": 1.37, "k": 0.048}, 11.8949, "A = (1/0.13220)^(1/0.725) = 16.296; /1.37"))
f("optical_loss_budget", "electronics", "Fibre link loss and margin", "loss = L a + n_c l_c + n_s l_s; margin = budget - loss",
  [P("length_km", "km", "length"), Z("db_per_km", "dB/km", "attenuation"), Z("connectors", "-", "count"), Z("db_per_connector", "dB", "each"),
   Z("splices", "-", "count"), Z("db_per_splice", "dB", "each"), P("budget_db", "dB", "Tx power - Rx sensitivity")], "dB (loss)",
  "Link budget", "fibre loss, fiber loss, optical budget, link budget",
  lambda length_km, db_per_km, connectors, db_per_connector, splices, db_per_splice, budget_db: (
      x := length_km * db_per_km + connectors * db_per_connector + splices * db_per_splice, {"margin_db": budget_db - x}),
  ("2 km", {"length_km": 2, "db_per_km": 0.4, "connectors": 2, "db_per_connector": 0.5, "splices": 3, "db_per_splice": 0.1, "budget_db": 10}, 2.1, ".8+1+.3"))

# ------------------------------------------------------------------ structural, civil, coastal
f("rigid_diaphragm_distribution", "structural", "Wall forces from a rigid diaphragm with torsion",
  "F_i = V k_i/sum k + T k_i d_i/sum k d^2 (walls resisting the load direction and orthogonal)",
  [L("walls", "-", "[[name, 'x'|'y' direction, stiffness, x, y], ...]"), L("force", "-", "[Vx, Vy]"),
   L("load_point", "-", "[x, y] centre of mass (include accidental eccentricity)")], "force (largest wall)", "Rigid diaphragm analysis",
  "torsion, centre of rigidity, rigid diaphragm, wall forces, eccentricity",
  lambda walls, force, load_point: _rigid(walls, force, load_point),
  ("symmetric pair", {"walls": [["a", "y", 1, 0, 0], ["b", "y", 1, 10, 0]], "force": [0, 100], "load_point": [5, 0]}, 50.0, "half each"),
  "in-plane stiffness only; apply code eccentricity and direction cases yourself")


def _rigid(walls, force, point):
    need(walls and all(w[1] in ("x", "y") and float(w[2]) > 0 for w in walls), "walls need direction x/y and positive stiffness")
    kx = sum(float(w[2]) for w in walls if w[1] == "x")
    ky = sum(float(w[2]) for w in walls if w[1] == "y")
    vx, vy = map(float, force)
    need((kx > 0 or vx == 0) and (ky > 0 or vy == 0), "no wall resists one of the force components")
    cx = sum(float(w[2]) * float(w[3]) for w in walls if w[1] == "y") / ky if ky else float(point[0])
    cy = sum(float(w[2]) * float(w[4]) for w in walls if w[1] == "x") / kx if kx else float(point[1])
    t = vy * (float(point[0]) - cx) - vx * (float(point[1]) - cy)      # anticlockwise positive
    arm = {w[0]: (float(w[3]) - cx) if w[1] == "y" else -(float(w[4]) - cy) for w in walls}
    j = sum(float(w[2]) * arm[w[0]] ** 2 for w in walls)
    need(j > 0 or abs(t) < 1e-9, "torsion cannot be resisted by these walls")
    out = {}
    for w in walls:
        k = float(w[2])
        direct = vy * k / ky if w[1] == "y" and ky else (vx * k / kx if w[1] == "x" and kx else 0.0)
        out[w[0]] = direct + (t * k * arm[w[0]] / j if j else 0.0)
    return max(abs(v) for v in out.values()), {"wall_forces": out, "centre_of_rigidity": [cx, cy], "torsion": t}


f("wall_pier_stiffness", "structural", "Lateral stiffness of a wall pier (flexure plus shear)",
  "d = h^3/(c E I) + 1.2 h/(G A), c = 3 cantilever, 12 fixed-fixed; k = 1/d",
  [P("height", "m", "pier height"), P("length", "m", "pier length in plane"), P("thickness", "m", "thickness"), P("e", "Pa", "elastic modulus"),
   P("g", "Pa", "shear modulus"), Z("fixed_top", "-", "1 fixed both ends, 0 cantilever", 0.0)], "N/m", "Elastic beam theory",
  "pier rigidity, shear wall stiffness, wall deflection",
  lambda height, length, thickness, e, g, fixed_top: 1 / (height ** 3 / ((12 if fixed_top else 3) * e * thickness * length ** 3 / 12)
                                                           + 1.2 * height / (g * thickness * length)),
  ("square cantilever", {"height": 3, "length": 3, "thickness": 0.2, "e": 25e9, "g": 10e9}, 7.1429e8, "1/(8e-10 + 6e-10)"))
f("rc_crack_width_gergely_lutz", "structural", "Flexural crack width, Gergely-Lutz", "w = 0.076 beta fs (dc A)^(1/3) x 1e-3 in (fs in ksi)",
  [P("fs_ksi", "ksi", "steel stress at service"), P("dc_in", "in", "cover to bar centre"), P("a_in2", "in2", "tension area per bar"),
   P("beta", "-", "strain gradient factor", 1.2)], "in", "Gergely and Lutz 1968", "crack width, cracking, serviceability",
  lambda fs_ksi, dc_in, a_in2, beta: 0.076 * beta * fs_ksi * (dc_in * a_in2) ** (1 / 3) / 1000,
  ("36 ksi", {"fs_ksi": 36, "dc_in": 2, "a_in2": 32, "beta": 1.2}, 0.0131328, "0.076x1.2x36x4/1000"))
f("strength_maturity", "structural", "Concrete maturity (Nurse-Saul) and strength estimate",
  "M = sum (T - T0) dt; S = Su k (M - M0)/(1 + k (M - M0))",
  [L("history", "-", "[[hours in the interval, mean concrete temperature C], ...]"), A("datum_c", "C", "datum temperature", 0.0),
   Z("su", "MPa", "limiting strength (from calibration)", 0.0), Z("k", "1/(C h)", "rate constant", 0.0), Z("m0", "C h", "offset maturity", 0.0)],
  "C h", "ASTM C1074 form", "maturity, striking time, formwork removal, early age strength",
  lambda history, datum_c, su, k, m0: (m := sum(float(h) * max(0.0, float(T) - datum_c) for h, T in history),
      {"strength_mpa": su * k * max(0.0, m - m0) / (1 + k * max(0.0, m - m0)) if su and k else None}),
  ("one day at 20 C", {"history": [[24, 20]]}, 480.0, "24 x 20"))
f("carbon_equivalent", "structural", "Weld carbon equivalent (IIW)", "CE = C + Mn/6 + (Cr+Mo+V)/5 + (Ni+Cu)/15",
  [Z("c", "%", "carbon"), Z("mn", "%", "manganese"), Z("cr", "%", "chromium", 0.0), Z("mo", "%", "molybdenum", 0.0),
   Z("v", "%", "vanadium", 0.0), Z("ni", "%", "nickel", 0.0), Z("cu", "%", "copper", 0.0)], "%", "IIW formula",
  "carbon equivalent, weldability, preheat",
  lambda c, mn, cr, mo, v, ni, cu: c + mn / 6 + (cr + mo + v) / 5 + (ni + cu) / 15,
  ("mild steel", {"c": 0.2, "mn": 1.2}, 0.4, ".2+.2"))
f("concrete_mix_target", "structural", "Target mean strength for mix design", "f_target = f_ck + k s",
  [P("fck", "MPa", "specified strength"), Z("std_dev", "MPa", "standard deviation"), Z("k", "-", "from the code", 1.65)], "MPa",
  "Mix design", "target strength, mix design, characteristic strength", lambda fck, std_dev, k: fck + k * std_dev,
  ("C30", {"fck": 30, "std_dev": 4}, 36.6, "30+6.6"))
f("culvert_headwater_inlet", "civil", "Culvert headwater under inlet control, submerged orifice", "HW = D/2 + (Q/(Cd A))^2/(2 g)",
  [P("flow_m3s", "m3/s", "flow"), P("d_m", "m", "diameter"), P("cd", "-", "orifice coefficient", 0.6)], "m", "Orifice equation",
  "culvert, headwater, inlet control",
  lambda flow_m3s, d_m, cd: (hw := d_m / 2 + (flow_m3s / (cd * math.pi * d_m ** 2 / 4)) ** 2 / (2 * G),
      (need(hw >= 1.2 * d_m, "inlet is not submerged (HW < 1.2 D): use weir-type or nomograph method"), {})[1]),
  ("1 m pipe, 2 m3/s", {"flow_m3s": 2, "d_m": 1}, 1.41953, "0.5 + 4.2441^2/19.613"),
  "submerged inlet only; also check outlet control")
f("hydraulic_jump", "civil", "Sequent depth of a hydraulic jump in a rectangular channel", "y2 = y1/2 (sqrt(1+8 Fr^2) - 1); dE = (y2-y1)^3/(4 y1 y2)",
  [P("y1_m", "m", "upstream depth"), P("velocity", "m/s", "upstream velocity")], "m", "Belanger equation",
  "hydraulic jump, sequent depth, conjugate depth, stilling",
  lambda y1_m, velocity: (need((fr := velocity / math.sqrt(G * y1_m)) > 1, "flow is not supercritical: no jump"),
      (y2 := y1_m / 2 * (math.sqrt(1 + 8 * fr * fr) - 1), {"froude": fr, "head_loss_m": (y2 - y1_m) ** 3 / (4 * y1_m * y2)}))[1],
  ("Fr 3", {"y1_m": 0.5, "velocity": 6.64339}, 1.886, "0.25 x (sqrt 73 - 1)"))
f("level_pool_routing", "civil", "Route a hydrograph through a basin (level pool)", "2S2/dt + O2 = I1 + I2 + 2S1/dt - O1",
  [L("inflow", "m3/s", "ordinates at equal steps"), P("dt_s", "s", "time step"), L("storage_outflow", "-", "[[S m3, O m3/s], ...] from empty up")],
  "m3/s (peak outflow)", "Modified Puls", "flood routing, reservoir routing, detention basin, puls",
  lambda inflow, dt_s, storage_outflow: _route(inflow, dt_s, storage_outflow),
  ("linear reservoir", {"inflow": [0, 10, 0], "dt_s": 100, "storage_outflow": [[0, 0], [10000, 100]]}, 4.444444, "O = S/100: O1 = 10/3, 3 O2 = 10 + O1"),
  "starts empty")


def _route(inflow, dt, table):
    s = [float(a) for a, _ in table]
    o = [float(b) for _, b in table]
    ind = [2 * a / dt + b for a, b in zip(s, o)]
    need(len(table) >= 2 and all(b > a for a, b in zip(ind, ind[1:])), "storage and outflow must increase")
    out, stor, S, O = [o[0]], [s[0]], s[0], o[0]
    for i1, i2 in zip(inflow, inflow[1:]):
        rhs = float(i1) + float(i2) + 2 * S / dt - O
        need(rhs <= ind[-1] * (1 + 1e-9), "storage table is exceeded: extend it")
        k = 0
        while k < len(ind) - 2 and rhs > ind[k + 1]:
            k += 1
        t = max(0.0, (rhs - ind[k]) / (ind[k + 1] - ind[k]))
        S, O = s[k] + t * (s[k + 1] - s[k]), o[k] + t * (o[k + 1] - o[k])
        out.append(O)
        stor.append(S)
    return max(out), {"outflow": out, "storage": stor, "peak_storage": max(stor)}


f("superelevation_cant", "civil", "Superelevation for a horizontal curve", "e + f = v^2/(g R)",
  [P("speed_kmh", "km/h", "design speed"), P("radius_m", "m", "radius"), Z("friction", "-", "side friction", 0.0)], "%", "Point-mass equation",
  "superelevation, cant, banking", lambda speed_kmh, radius_m, friction: 100 * ((speed_kmh / 3.6) ** 2 / (G * radius_m) - friction),
  ("72 km/h, 500 m", {"speed_kmh": 72, "radius_m": 500}, 8.1577, "400/4903"))
f("wave_linear_theory", "civil", "Wavelength and celerity (linear wave theory)", "L = g T^2/(2 pi) tanh(2 pi d / L)",
  [P("period_s", "s", "wave period"), P("depth_m", "m", "water depth")], "m", "Airy wave theory", "wave length, coastal, dispersion relation, celerity",
  lambda period_s, depth_m: (lambda deep: (lambda Lw: (Lw, {"celerity": Lw / period_s, "deep_water_length": deep}))(_wavelength(deep, depth_m)))(
      G * period_s ** 2 / (2 * math.pi)),
  ("deep water, 8 s", {"period_s": 8, "depth_m": 500}, 99.889, "1.5608 x 64"))


def _wavelength(deep, d):
    lo, hi = 0.0, deep
    for _ in range(100):
        mid = (lo + hi) / 2
        if mid and mid < deep * math.tanh(2 * math.pi * d / mid):
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


f("armour_stone_hudson", "civil", "Armour stone mass (Hudson)", "M = rho_r H^3/(KD (rho_r/rho_w - 1)^3 cot a)",
  [P("h_m", "m", "design wave height"), P("kd", "-", "stability coefficient"), P("cot_alpha", "-", "slope"),
   P("rho_rock", "kg/m3", "rock density"), P("rho_water", "kg/m3", "water density", 1025.0)], "kg", "Hudson formula",
  "armour, armor, breakwater, revetment, rock mass",
  lambda h_m, kd, cot_alpha, rho_rock, rho_water: rho_rock * h_m ** 3 / (kd * (rho_rock / rho_water - 1) ** 3 * cot_alpha),
  ("2 m wave", {"h_m": 2, "kd": 4, "cot_alpha": 2, "rho_rock": 2050}, 2050.0, "2050 x 8/(4 x 1 x 2)"))

# ------------------------------------------------------------------ fire and acoustics
f("occupant_load", "fire", "Occupant load and egress width", "load = sum area/factor; width = load x per-person",
  [L("spaces", "-", "[[name, area, area per person], ...]"), Z("width_per_person", "mm", "from the code", 0.0)], "persons",
  "Building code method", "occupancy, egress width, exit capacity",
  lambda spaces, width_per_person: (n := sum(math.ceil(float(a) / float(f_) - 1e-9) for _, a, f_ in spaces), {"egress_width_mm": n * width_per_person}),
  ("office", {"spaces": [["office", 100, 9.3]]}, 11.0, "ceil 10.75"), "rounding rule and factors come from the governing code")
f("sabine_rt60", "acoustics", "Reverberation time (Sabine)", "T = 0.161 V / sum(S a)",
  [P("volume_m3", "m3", "room volume"), L("surfaces", "-", "[[area m2, absorption coefficient], ...]")], "s", "Sabine",
  "reverberation, rt60, room acoustics", lambda volume_m3, surfaces: 0.161 * volume_m3 / sum(float(s) * float(a) for s, a in surfaces),
  ("100 m3", {"volume_m3": 100, "surfaces": [[100, 0.161]]}, 1.0, "16.1/16.1"))
f("distance_attenuation", "acoustics", "Sound level at distance", "L2 = L1 - k log10(r2/r1), k = 20 point, 10 line",
  [A("level_db", "dB", "level at r1"), P("r1", "m", "reference distance"), P("r2", "m", "distance"), P("k", "-", "20 point, 10 line", 20.0)],
  "dB", "Inverse square law", "noise at distance, inverse square, attenuation", lambda level_db, r1, r2, k: level_db - k * math.log10(r2 / r1),
  ("10 x farther", {"level_db": 90, "r1": 1, "r2": 10}, 70.0, "90-20"))
f("a_weighting", "acoustics", "A-weighted overall level from octave bands", "LA = 10 log10 sum 10^((Li + Ai)/10)",
  [L("bands", "-", "[[level dB, A-correction dB], ...]; corrections from the standard")], "dBA", "IEC 61672 method",
  "dba, a weighted, octave bands, noise spectrum", lambda bands: 10 * math.log10(sum(10 ** ((float(l) + float(a)) / 10) for l, a in bands)),
  ("two equal bands", {"bands": [[60, 0], [60, 0]]}, 63.0103, "60+3.01"))

# ------------------------------------------------------------------ project, cost, field
f("earned_value", "cost", "Earned value indices and forecast", "CPI = EV/AC; SPI = EV/PV; EAC = BAC/CPI",
  [P("pv", "currency", "planned value"), P("ev", "currency", "earned value"), P("ac", "currency", "actual cost"), P("bac", "currency", "budget")],
  "- (CPI)", "PMBOK method", "earned value, cpi, spi, estimate at completion, eac",
  lambda pv, ev, ac, bac: (ev / ac, {"spi": ev / pv, "eac": bac * ac / ev, "cost_variance": ev - ac, "schedule_variance": ev - pv}),
  ("overrun", {"pv": 100, "ev": 90, "ac": 100, "bac": 1000}, 0.9, "90/100"))


def _npv_irr(cashflows, rate):
    need(len(cashflows) >= 2, "need two or more cash flows")
    cf = [float(x) for x in cashflows]
    npv = lambda r: sum(c / (1 + r) ** t for t, c in enumerate(cf))
    signs = [c > 0 for c in cf if c]
    irr = None
    if sum(a != b for a, b in zip(signs, signs[1:])) == 1:      # one sign change: exactly one IRR
        lo, hi = -0.99, 10.0
        if npv(lo) * npv(hi) < 0:
            for _ in range(200):
                mid = (lo + hi) / 2
                lo, hi = (mid, hi) if npv(mid) * npv(lo) > 0 else (lo, mid)
            irr = lo
    return npv(rate), {"irr": irr}


f("npv_irr", "cost", "Net present value and internal rate of return", "NPV = sum CF_t/(1+r)^t",
  [L("cashflows", "-", "year 0 first"), A("rate", "-", "discount rate as a fraction")], "currency", "Discounted cash flow",
  "npv, irr, discounted cash flow, rate of return", _npv_irr, ("one year", {"cashflows": [-100, 110], "rate": 0.1}, 0.0, "-100+100"))
f("upv_star", "cost", "Present value of a price-indexed annual amount", "PV = A0 sum idx_t/(1+d)^t",
  [A("annual", "currency", "base-year annual amount"), L("indices", "-", "price index for years 1..N (base = 1)"), A("discount", "-", "real discount rate")],
  "currency", "NIST Handbook 135 method", "upv, present value energy, price escalation, uniform present value",
  lambda annual, indices, discount: (annual * (u := sum(float(x) / (1 + discount) ** t for t, x in enumerate(indices, 1))), {"upv_star": u}),
  ("flat, no discount", {"annual": 100, "indices": [1, 1, 1], "discount": 0}, 300.0, "3 x 100"))
f("labour_productivity", "cost", "Labour hours, rate and duration", "hours = quantity x unit hours; days = hours/(crew x hours per day)",
  [Z("quantity", "-", "installed quantity"), P("hours_per_unit", "h", "unit rate"), P("crew", "-", "workers"), P("hours_per_day", "h", "shift", 8.0)],
  "labour hours", "Estimating method", "labor hours, man hours, crew, productivity, duration",
  lambda quantity, hours_per_unit, crew, hours_per_day: (h := quantity * hours_per_unit, {"days": h / (crew * hours_per_day)}),
  ("100 units", {"quantity": 100, "hours_per_unit": 0.5, "crew": 2}, 50.0, "100 x .5"))
f("payment_application", "cost", "Progress payment with retainage", "due = (completed + stored)(1 - retainage) - previous",
  [Z("completed", "currency", "work to date"), Z("stored", "currency", "stored materials", 0.0), Z("retainage_percent", "%", "retainage"),
   Z("previous", "currency", "previously certified", 0.0)], "currency", "Contract arithmetic", "retainage, pay application, progress payment",
  lambda completed, stored, retainage_percent, previous: (lambda e: (e - previous, {"retained": completed + stored - e, "earned_less_retainage": e}))(
      (completed + stored) * (1 - retainage_percent / 100)),
  ("10 % held", {"completed": 1000, "retainage_percent": 10, "previous": 500}, 400.0, "900-500"))
f("incident_rates", "field", "Recordable and lost-time incident rates", "rate = cases x base / hours worked",
  [Z("recordable", "-", "recordable cases"), Z("lost_time", "-", "lost-time cases"), P("hours", "h", "hours worked"),
   P("base_hours", "h", "200000 (OSHA) or 1e6", 200000.0)], "- (TRIR)", "OSHA definitions", "trir, ltifr, incident rate, safety rate",
  lambda recordable, lost_time, hours, base_hours: (recordable * base_hours / hours, {"lost_time_rate": lost_time * base_hours / hours}),
  ("two cases", {"recordable": 2, "lost_time": 1, "hours": 400000}, 1.0, "4e5/4e5"))
f("fall_clearance", "field", "Required clearance below a fall-arrest anchor", "free fall + deceleration + harness stretch + worker + margin",
  [Z("free_fall_m", "m", "free fall"), Z("deceleration_m", "m", "absorber elongation"), Z("stretch_m", "m", "harness stretch"),
   Z("worker_m", "m", "D-ring to feet"), Z("margin_m", "m", "safety margin")], "m", "Manufacturer's method", "fall arrest, clearance below anchor, lanyard",
  lambda free_fall_m, deceleration_m, stretch_m, worker_m, margin_m: free_fall_m + deceleration_m + stretch_m + worker_m + margin_m,
  ("typical", {"free_fall_m": 1.8, "deceleration_m": 1.1, "stretch_m": 0.3, "worker_m": 1.5, "margin_m": 0.6}, 5.3, "sum"),
  "take each length from the equipment data sheet; swing fall is extra")
f("first_order_reaction", "process", "First-order reaction conversion (batch or plug flow and CSTR)", "batch X = 1 - e^(-kt); CSTR X = k t/(1 + k t)",
  [Z("k", "1/s", "rate constant"), Z("time_s", "s", "residence time")], "- (batch conversion)", "Reaction engineering",
  "kinetics, conversion, reactor, cstr, plug flow",
  lambda k, time_s: (1 - math.exp(-k * time_s), {"cstr_conversion": k * time_s / (1 + k * time_s)}),
  ("kt = 1", {"k": 0.1, "time_s": 10}, 0.632121, "1-1/e"))
f("planar_fk", "robotics", "Planar serial-chain forward kinematics", "angle_i = sum joints; p = sum L_i (cos, sin)",
  [L("lengths", "m", "link lengths"), L("angles_deg", "deg", "relative joint angles")], "m (reach from base)", "Kinematics",
  "forward kinematics, fk chain, end effector position",
  lambda lengths, angles_deg: _fk(lengths, angles_deg),
  ("elbow", {"lengths": [1, 1], "angles_deg": [0, 90]}, 1.41421356, "sqrt 2"))


def _fk(lengths, angles):
    need(len(lengths) == len(angles) and lengths, "one angle per link")
    x = y = th = 0.0
    for l, a in zip(lengths, angles):
        th += math.radians(float(a))
        x += float(l) * math.cos(th)
        y += float(l) * math.sin(th)
    return math.hypot(x, y), {"x_m": x, "y_m": y, "heading_deg": math.degrees(th)}
