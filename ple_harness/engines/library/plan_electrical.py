"""Coverage-plan names: electrical. Table values and standard constants are inputs."""
import cmath
import math

from ..core import need
from ._k import PI, k, solve

E = "electrical"


def _ampacity(n_cables, conductor_r, t_max, t_amb, wd, lambda1, r1, r2, r3, r4, mutual):
    dt = t_max - t_amb - wd * (0.5 * r1 + r2 + r3 + r4)
    rise = conductor_r * (r1 + (1 + lambda1) * (r2 + r3 + r4 + (n_cables - 1) * mutual))
    need(dt > 0, "losses alone exceed the allowable temperature rise")
    return math.sqrt(dt / rise), {"rise_available_k": dt}


k("cable_ampacity_thermal", E, "Buried cable ampacity with mutual heating (IEC 60287 form)",
  "I = sqrt((dT - Wd(T1/2+T2+T3+T4)) / (R (T1 + (1+l1)(T2+T3+T4+(n-1)Tm))))",
  "P n_cables -; P r_ac_ohm_m ohm/m; A t_max C; A t_ambient C; Z wd_w_m W/m =0; Z lambda1 -; P t1 K m/W; Z t2 K m/W; Z t3 K m/W; P t4 K m/W; Z t_mutual K m/W =0",
  "A", "thermal ampacity, neher mcgrath, duct bank, iec 60287, underground cable rating",
  lambda n_cables, r_ac_ohm_m, t_max, t_ambient, wd_w_m, lambda1, t1, t2, t3, t4, t_mutual:
      _ampacity(n_cables, r_ac_ohm_m, t_max, t_ambient, wd_w_m, lambda1, t1, t2, t3, t4, t_mutual),
  {"n_cables": 1, "r_ac_ohm_m": 1e-4, "t_max": 90, "t_ambient": 25, "lambda1": 0, "t1": 0.5, "t2": 0, "t3": 0.1, "t4": 1.0}, 637.38, "sqrt(65/(1e-4 x 1.6))",
  "equally loaded identical cables; thermal resistances from the standard or the soil study")


def _gen(steps, s_gen, xd_t, limit):
    out, running = [], 0.0
    for name, kva_start, kw_run in steps:
        dip = 100 * xd_t * kva_start / (s_gen + xd_t * kva_start)
        running += kw_run
        out.append({"step": name, "dip_percent": dip, "running_kw": running, "pass": dip <= limit})
    return max(o["dip_percent"] for o in out), {"steps": out, "all_pass": all(o["pass"] for o in out)}


k("generator_step_load", E, "Voltage dip for each generator load step", "dip = X'd S_start/(S_gen + X'd S_start)",
  "L steps -; P gen_kva kVA; P xd_transient -; P dip_limit % =20", "% (worst dip)", "step load, block load, generator motor starting, load sequence",
  lambda steps, gen_kva, xd_transient, dip_limit: _gen(steps, gen_kva, xd_transient, dip_limit),
  {"steps": [["pump", 250, 40]], "gen_kva": 1000, "xd_transient": 0.25}, 5.882, "62.5/1062.5",
  "voltage dip only; engine frequency recovery needs the maker's sizing software or data")
k("interconnection_screen", E, "Aggregate generation against feeder screening limits", "penetration = (existing + queued + new)/peak; check fault contribution",
  "Z existing_kw kW; Z queued_kw kW =0; P new_kw kW; P peak_load_kw kW; P limit_percent % =15; Z min_load_kw kW =0", "% (of peak load)",
  "interconnection, fast track screen, penetration, hosting capacity, backfeed, distributed generation",
  lambda existing_kw, queued_kw, new_kw, peak_load_kw, limit_percent, min_load_kw: (lambda g: (100 * g / peak_load_kw, {
      "aggregate_kw": g, "pass": 100 * g / peak_load_kw <= limit_percent, "percent_of_min_load": 100 * g / min_load_kw if min_load_kw else None}))(
      existing_kw + queued_kw + new_kw),
  {"existing_kw": 100, "new_kw": 50, "peak_load_kw": 2000}, 7.5, "150/2000", "screen limits come from the utility tariff")

CURVES = "IEC: k=0.14 a=0.02 (SI), 13.5/1 (VI), 80/2 (EI)"
k("protection_coordination", E, "Grading margin between two IEC inverse-time relays", "t = TMS k/((I/Is)^a - 1); margin = t_up - t_down",
  "P fault_a A; P pickup_down_a A; P tms_down -; P pickup_up_a A; P tms_up -; P k - =0.14; P alpha - =0.02; P required_s s =0.3", "s (margin)",
  "relay coordination, grading margin, time current curve, idmt, discrimination, selectivity",
  lambda fault_a, pickup_down_a, tms_down, pickup_up_a, tms_up, k, alpha, required_s: (need(fault_a > pickup_up_a and fault_a > pickup_down_a, "fault current below pickup"),
      (lambda td, tu: (tu - td, {"t_down_s": td, "t_up_s": tu, "coordinated": tu - td >= required_s}))(
          tms_down * k / ((fault_a / pickup_down_a) ** alpha - 1), tms_up * k / ((fault_a / pickup_up_a) ** alpha - 1)))[1],
  {"fault_a": 1000, "pickup_down_a": 100, "tms_down": 0.1, "pickup_up_a": 100, "tms_up": 0.4}, 0.8912, "0.14/(10^0.02 - 1) = 2.9706; x 0.3", CURVES)


def _battery(periods, kt_table, aging, temp, design):
    need(periods and all(len(p) == 2 for p in periods), "periods are [amps, minutes]")

    def kt(t):
        pts = sorted((float(a), float(b)) for a, b in kt_table)
        need(pts[0][0] <= t <= pts[-1][0], f"Kt table does not cover {t:g} min")
        for (a, x), (b, y) in zip(pts, pts[1:]):
            if t <= b:
                return x + (y - x) * (t - a) / (b - a)
        return pts[-1][1]

    sections = []
    for s in range(1, len(periods) + 1):
        total, prev = 0.0, 0.0
        for i in range(s):
            total += (periods[i][0] - prev) * kt(sum(p[1] for p in periods[i:s]))
            prev = periods[i][0]
        sections.append(total)
    return max(sections) * aging * temp * design, {"section_ah": sections, "uncorrected_ah": max(sections)}


k("battery_discharge_sizing", E, "Stationary battery size for a duty cycle (IEEE 485 method)", "max over sections of sum (A_p - A_p-1) Kt, times corrections",
  "L duty -; L kt_table -; P aging - =1.25; P temperature_factor - =1; P design_margin - =1", "Ah", "battery sizing duty cycle, ieee 485, dc system, ups autonomy, kt factor",
  lambda duty, kt_table, aging, temperature_factor, design_margin: _battery(duty, kt_table, aging, temperature_factor, design_margin),
  {"duty": [[100, 60]], "kt_table": [[1, 1.0], [60, 2.0]]}, 250.0, "100 x 2 x 1.25", "kt_table is [minutes, Kt] from the cell maker")


def _grid(rho, i_g, ts, rho_s, hs, length, area, spacing, depth, d, weight, rods):
    cs = 1 - 0.09 * (1 - rho / rho_s) / (2 * hs + 0.09)
    kw = 0.116 if weight == 50 else 0.157
    touch = (1000 + 1.5 * cs * rho_s) * kw / math.sqrt(ts)
    step = (1000 + 6 * cs * rho_s) * kw / math.sqrt(ts)
    n = max(2.0, math.sqrt(area) / spacing + 1)
    kii = 1.0 if rods else 1 / (2 * n) ** (2 / n)
    kh = math.sqrt(1 + depth)
    km = (1 / (2 * PI)) * (math.log(spacing ** 2 / (16 * depth * d) + (spacing + 2 * depth) ** 2 / (8 * spacing * d) - depth / (4 * d))
                           + kii / kh * math.log(8 / (PI * (2 * n - 1))))
    ki = 0.644 + 0.148 * n
    mesh = rho * i_g * km * ki / length
    ks = (1 / PI) * (1 / (2 * depth) + 1 / (spacing + depth) + (1 - 0.5 ** (n - 2)) / spacing)
    vs = rho * i_g * ks * ki / (0.75 * length)
    rg = rho * (1 / length + 1 / math.sqrt(20 * area) * (1 + 1 / (1 + depth * math.sqrt(20 / area))))
    return touch, {"tolerable_step_v": step, "mesh_voltage_v": mesh, "step_voltage_v": vs, "grid_resistance_ohm": rg,
                   "gpr_v": rg * i_g, "touch_ok": mesh <= touch, "step_ok": vs <= step, "cs": cs}


k("grounding_grid_step_touch", E, "Substation grid step and touch voltages (IEEE 80, square grid)", "tolerable (1000 + 1.5 Cs rho_s) k/sqrt(ts); mesh = rho Ig Km Ki/L",
  "P rho ohm m; P grid_current_a A; P fault_s s; P surface_rho ohm m; P surface_depth_m m; P conductor_length_m m; P area_m2 m2; P spacing_m m; P depth_m m; P conductor_d_m m; P body_kg kg =50; Z rods - =0",
  "V (tolerable touch)", "ground grid, earthing, step voltage, touch voltage, ieee 80, substation grounding",
  lambda rho, grid_current_a, fault_s, surface_rho, surface_depth_m, conductor_length_m, area_m2, spacing_m, depth_m, conductor_d_m, body_kg, rods:
      _grid(rho, grid_current_a, fault_s, surface_rho, surface_depth_m, conductor_length_m, area_m2, spacing_m, depth_m, conductor_d_m, body_kg, rods),
  {"rho": 100, "grid_current_a": 1000, "fault_s": 0.5, "surface_rho": 100, "surface_depth_m": 0.1, "conductor_length_m": 500, "area_m2": 2500,
   "spacing_m": 5, "depth_m": 0.5, "conductor_d_m": 0.01}, 188.65, "Cs = 1: 1150 x 0.116/sqrt(0.5)", "simplified method: square grid, uniform soil")


def _loadflow(buses, lines, base):
    n = len(buses)
    Y = [[0j] * n for _ in range(n)]
    for i, j, r, x in lines:
        y = 1 / complex(r, x)
        Y[i][i] += y
        Y[j][j] += y
        Y[i][j] -= y
        Y[j][i] -= y
    need(buses[0][0] == "slack", "bus 0 must be the slack bus")
    V = [complex(b[1] if b[0] != "pq" else 1.0, 0) for b in buses]
    for it in range(1, 3001):
        worst = 0.0
        for i in range(1, n):
            kind = buses[i][0]
            P = buses[i][2] / base
            s_sum = sum(Y[i][j] * V[j] for j in range(n))
            Q = -(V[i].conjugate() * s_sum).imag if kind == "pv" else buses[i][3] / base
            new = ((P - 1j * Q) / V[i].conjugate() - (s_sum - Y[i][i] * V[i])) / Y[i][i]
            if kind == "pv":
                new = buses[i][1] * new / abs(new)
            worst = max(worst, abs(new - V[i]))
            V[i] = new
        if worst < 1e-10:
            break
    else:
        raise ValueError("did not converge: check loading and impedances")
    losses = sum((abs(V[i] - V[j]) ** 2 / complex(r, x).conjugate()).real for i, j, r, x in lines) * base
    return min(abs(v) for v in V), {"v_pu": [abs(v) for v in V], "angle_deg": [math.degrees(cmath.phase(v)) for v in V], "losses_mw": losses, "iterations": it}


k("load_flow", E, "Balanced load flow (Gauss-Seidel)", "buses [type slack|pv|pq, V, P injected MW, Q injected Mvar]; lines [i, j, r, x] pu",
  "L buses -; L lines -; P base_mva MVA =100", "pu (lowest voltage)", "power flow, load flow study, bus voltage, gauss seidel",
  lambda buses, lines, base_mva: _loadflow(buses, lines, base_mva),
  {"buses": [["slack", 1.0, 0, 0], ["pq", 1.0, 0, 0]], "lines": [[0, 1, 0.01, 0.1]]}, 1.0, "no load: no drop")
k("lightning_risk", E, "Annual strike frequency against tolerable frequency (IEC 62305 / NFPA 780 form)", "Ad = LW + 6H(L+W) + 9 pi H^2; Nd = Ng Ad Cd 1e-6",
  "P length_m m; P width_m m; P height_m m; P ng flashes/km2/yr; P cd - =1; P nc 1/yr =0.001", "1/yr (strikes)", "lightning protection, collection area, strike risk",
  lambda length_m, width_m, height_m, ng, cd, nc: (lambda a: (ng * a * cd * 1e-6, {"collection_area_m2": a, "protection_needed": ng * a * cd * 1e-6 > nc,
      "efficiency_required": max(0.0, 1 - nc / (ng * a * cd * 1e-6))}))(length_m * width_m + 6 * height_m * (length_m + width_m) + 9 * PI * height_m ** 2),
  {"length_m": 20, "width_m": 10, "height_m": 10, "ng": 2}, 0.0096549, "(200 + 1800 + 2827.4) x 2e-6",
  "simple building; environment factor cd and tolerable nc from the standard")
k("capacitor_bank", E, "Capacitor bank size, capacitance, current and resonance order", "Q = P(tan p1 - tan p2); C = Q/(3 w V^2) per delta phase; h = sqrt(Ssc/Q)",
  "P p_kw kW; P pf_now -; P pf_target -; P v_ll V; P freq_hz Hz =50; Z sc_mva MVA =0", "kvar", "capacitor bank, kvar, power factor correction bank, harmonic resonance",
  lambda p_kw, pf_now, pf_target, v_ll, freq_hz, sc_mva: (lambda q: (q, {"c_delta_uf_per_phase": q * 1000 / (3 * 2 * PI * freq_hz * v_ll ** 2) * 1e6,
      "current_a": q * 1000 / (math.sqrt(3) * v_ll), "resonant_harmonic": math.sqrt(sc_mva * 1000 / q) if sc_mva and q > 0 else None}))(
      p_kw * (math.tan(math.acos(pf_now)) - math.tan(math.acos(pf_target)))),
  {"p_kw": 100, "pf_now": 0.7071068, "pf_target": 1.0, "v_ll": 400}, 100.0, "tan 45 = 1")
k("ct_sizing", E, "Current transformer knee-point check", "Vreq = If/ratio x (Rct + Rb) x (1 + X/R)",
  "P fault_a A; P ct_primary_a A; P ct_secondary_a A; Z r_ct ohm; Z r_leads ohm; Z r_relay ohm =0; Z x_over_r - =0; P knee_v V =1000000", "V (required)",
  "current transformer, ct saturation, knee point, burden",
  lambda fault_a, ct_primary_a, ct_secondary_a, r_ct, r_leads, r_relay, x_over_r, knee_v: (lambda v: (v, {"adequate": knee_v >= v, "secondary_fault_a": fault_a * ct_secondary_a / ct_primary_a}))(
      fault_a * ct_secondary_a / ct_primary_a * (r_ct + r_leads + r_relay) * (1 + x_over_r)),
  {"fault_a": 10000, "ct_primary_a": 500, "ct_secondary_a": 5, "r_ct": 0.5, "r_leads": 0.4, "r_relay": 0.1}, 100.0, "100 A x 1 ohm")
k("cable_sheath_voltage", E, "Induced sheath voltage of single-point-bonded cables (trefoil)", "E = w I 2e-7 ln(2S/d) per metre",
  "P current_a A; P spacing_m m; P sheath_d_m m; P length_m m; P freq_hz Hz =50", "V", "sheath voltage, induced voltage, single point bonding, screen",
  lambda current_a, spacing_m, sheath_d_m, length_m, freq_hz: (need(2 * spacing_m > sheath_d_m, "spacing must exceed half the sheath diameter"),
      current_a * 2 * PI * freq_hz * 2e-7 * math.log(2 * spacing_m / sheath_d_m) * length_m)[1],
  {"current_a": 500, "spacing_m": 0.1, "sheath_d_m": 0.05, "length_m": 1000}, 43.55, "500 x 314.16 x 2e-7 x ln 4 x 1000")
