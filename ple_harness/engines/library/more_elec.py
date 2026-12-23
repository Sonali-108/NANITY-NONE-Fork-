"""Electrical and electronics gaps (own implementations)."""
import math

from ..core import need
from ._k import PI, k

E, EL = "electrical", "electronics"

k("ohms_law", EL, "Ohm's law and power from any two", "V = I R, P = V I", "Z voltage_v V =0; Z current_a A =0; Z resistance_ohm ohm =0; Z power_w W =0", "V",
  "ohms law, voltage current resistance power", lambda voltage_v, current_a, resistance_ohm, power_w: _ohm(voltage_v, current_a, resistance_ohm, power_w),
  {"current_a": 2, "resistance_ohm": 5}, 10.0, "2 x 5")


def _ohm(v, i, r, p):
    need(sum(x > 0 for x in (v, i, r, p)) == 2, "give exactly two of voltage, current, resistance, power")
    if i and r:
        v = i * r
    elif p and r:
        v = math.sqrt(p * r)
    elif p and i:
        v = p / i
    i = i or (v / r if r else p / v)
    return v, {"current_a": i, "resistance_ohm": v / i, "power_w": v * i}


k("series_parallel", EL, "Series and parallel equivalent of R, L or C", "R, L add in series; C adds in parallel; otherwise reciprocals", "L values -; Z parallel - =0; Z is_capacitor - =0",
  "same as input", "resistors in parallel, capacitors in series, equivalent resistance, equivalent capacitance",
  lambda values, parallel, is_capacitor: (need(values and min(values) > 0, "values must be positive"), sum(values) if bool(parallel) == bool(is_capacitor) else 1 / sum(1 / v for v in values))[1],
  {"values": [100, 100], "parallel": 1}, 50.0, "two equal in parallel", "parallel 1 or 0; is_capacitor 1 or 0")
k("resistor_color_code", EL, "Resistance from colour band digits", "R = digits x 10^multiplier", "L digits -; A multiplier_exponent -; P tolerance_percent % =5", "ohm",
  "resistor colour code, color bands", lambda digits, multiplier_exponent, tolerance_percent: (lambda r: (r, {"min_ohm": r * (1 - tolerance_percent / 100), "max_ohm": r * (1 + tolerance_percent / 100)}))(
      int("".join(str(int(d)) for d in digits)) * 10.0 ** multiplier_exponent),
  {"digits": [4, 7], "multiplier_exponent": 2}, 4700.0, "47 x 100", "black 0 brown 1 red 2 orange 3 yellow 4 green 5 blue 6 violet 7 grey 8 white 9; gold -1 silver -2")
k("led_resistor", EL, "LED series resistor", "R = (Vs - n Vf)/I", "P supply_v V; P forward_v V; P current_ma mA; P leds - =1", "ohm", "led, current limiting resistor",
  lambda supply_v, forward_v, current_ma, leds: (lambda d: (need(d > 0, "supply is too low for the LEDs"), (d / current_ma * 1000, {"resistor_w": d * current_ma / 1000}))[1])(supply_v - leds * forward_v),
  {"supply_v": 12, "forward_v": 2, "current_ma": 20, "leds": 3}, 300.0, "6/0.02")
k("timer_555", EL, "555 astable and monostable timing", "f = 1.44/((R1 + 2 R2) C); mono t = 1.1 R C", "P r1_ohm ohm; Z r2_ohm ohm; P c_f F", "Hz", "555 timer, astable, monostable, oscillator",
  lambda r1_ohm, r2_ohm, c_f: (1 / (math.log(2) * (r1_ohm + 2 * r2_ohm) * c_f), {"duty_percent": 100 * (r1_ohm + r2_ohm) / (r1_ohm + 2 * r2_ohm), "monostable_s": math.log(3) * r1_ohm * c_f}),
  {"r1_ohm": 1000, "r2_ohm": 1000, "c_f": 1e-6}, 480.9, "1/(0.6931 x 0.003)")
k("lc_resonance", EL, "LC resonant frequency and reactances", "f = 1/(2 pi sqrt(LC)); Z0 = sqrt(L/C)", "P l_h H; P c_f F", "Hz", "lc circuit, resonance, tank circuit, characteristic impedance",
  lambda l_h, c_f: (1 / (2 * PI * math.sqrt(l_h * c_f)), {"z0_ohm": math.sqrt(l_h / c_f)}), {"l_h": 1e-3, "c_f": 1e-6}, 5032.9, "1/(2 pi x 3.1623e-5)")
k("coil_inductance", EL, "Single-layer air-core coil inductance (Wheeler)", "L(uH) = r^2 N^2/(9r + 10 l), inches", "P turns -; P diameter_mm mm; P length_mm mm", "uH",
  "inductor, wheeler formula, air coil, solenoid inductance", lambda turns, diameter_mm, length_mm: (diameter_mm / 50.8) ** 2 * turns ** 2 / (9 * diameter_mm / 50.8 + 10 * length_mm / 25.4),
  {"turns": 10, "diameter_mm": 50.8, "length_mm": 25.4}, 5.263, "100/19", "accurate to about 1 % when length exceeds 0.8 radius")
k("filter_cutoff", EL, "First-order RC or RL cutoff frequency", "RC f = 1/(2 pi R C); RL f = R/(2 pi L)", "P r_ohm ohm; Z c_f F =0; Z l_h H =0", "Hz", "cutoff frequency, rc filter, rl filter, corner frequency",
  lambda r_ohm, c_f, l_h: (need(bool(c_f) != bool(l_h), "give c_f or l_h, not both"), 1 / (2 * PI * r_ohm * c_f) if c_f else r_ohm / (2 * PI * l_h))[1],
  {"r_ohm": 1000, "c_f": 1e-6}, 159.155, "1/(2 pi x 0.001)")
k("awg_wire", E, "AWG diameter, area and resistance", "d = 0.127 x 92^((36-n)/39) mm", "A gauge -; Z length_m m =0; P resistivity ohm m =1.724e-8", "mm2", "awg, wire gauge, american wire gauge, copper resistance",
  lambda gauge, length_m, resistivity: (lambda d: (PI * d * d / 4, {"diameter_mm": d, "resistance_ohm": resistivity * length_m / (PI * d * d / 4 * 1e-6)}))(0.127 * 92 ** ((36 - gauge) / 39)),
  {"gauge": 36}, 0.012668, "d = 0.127")
k("battery_runtime", E, "Battery runtime and charge time with Peukert", "t = H (C/(I H))^k x DoD; charge = C DoD/(I eff)", "P capacity_ah Ah; P load_a A; P rated_hours h =20; P peukert - =1; P depth_of_discharge - =1; Z charge_a A =0; P charge_efficiency - =0.85",
  "h", "battery life, runtime, charge time, peukert, mah wh",
  lambda capacity_ah, load_a, rated_hours, peukert, depth_of_discharge, charge_a, charge_efficiency: (rated_hours * (capacity_ah / (load_a * rated_hours)) ** peukert * depth_of_discharge,
      {"charge_hours": capacity_ah * depth_of_discharge / (charge_a * charge_efficiency) if charge_a else None}),
  {"capacity_ah": 100, "load_a": 5}, 20.0, "100/5")
k("solar_battery_bank", E, "Battery bank and array for an off-grid load", "Ah = E days/(V DoD eff); array = E/(sun hours x derate)", "P daily_kwh kWh; P autonomy_days days; P system_v V; P depth_of_discharge - =0.5; P efficiency - =0.9; P sun_hours h; P derate - =0.75",
  "Ah", "off grid, solar battery, inverter size, pv array sizing, autonomy",
  lambda daily_kwh, autonomy_days, system_v, depth_of_discharge, efficiency, sun_hours, derate: (daily_kwh * 1000 * autonomy_days / (system_v * depth_of_discharge * efficiency),
      {"array_kw": daily_kwh / (sun_hours * derate)}),
  {"daily_kwh": 4.32, "autonomy_days": 1, "system_v": 48, "sun_hours": 4, "derate": 1}, 200.0, "4320/(48 x 0.45)")
k("electricity_cost", E, "Running cost and electric-vehicle charging", "E = P h; cost = E x tariff; charge time = E/(P eff)", "P power_kw kW; Z hours_per_day h; P days - =30; Z tariff currency/kWh; Z battery_kwh kWh =0; P charge_efficiency - =0.9",
  "currency", "electricity bill, energy cost, ev charging time, heat pump running cost",
  lambda power_kw, hours_per_day, days, tariff, battery_kwh, charge_efficiency: (power_kw * hours_per_day * days * tariff,
      {"kwh": power_kw * hours_per_day * days, "charge_hours": battery_kwh / (power_kw * charge_efficiency) if battery_kwh else None}),
  {"power_kw": 2, "hours_per_day": 5, "tariff": 0.1}, 30.0, "300 kWh x 0.1")
k("generator_droop", E, "Load sharing of droop-governed generators", "f = f_nl - droop f_rated P/P_rated; same f for all", "L units -; P load_kw kW; P rated_hz Hz =50", "Hz (system frequency)",
  "droop, parallel generators, load sharing, governor",
  lambda units, load_kw, rated_hz: (lambda g: (lambda f: (f, {"share_kw": [gi * (fnl - f) for gi, (_, _, fnl) in zip(g, units)]}))((sum(gi * u[2] for gi, u in zip(g, units)) - load_kw) / sum(g)))(
      [r / (d / 100 * rated_hz) for r, d, _ in units]),
  {"units": [[100, 4, 52], [100, 4, 52]], "load_kw": 100}, 51.0, "each 50 kW: 52 - 0.02 x 50", "rows [rated kW, droop %, no-load Hz]")
k("motor_starting_current", E, "Motor full-load and starting current", "I = P/(sqrt3 V pf eff); start = multiple x I, star-delta one third", "P power_kw kW; P voltage_v V; P power_factor - =0.85; P efficiency - =0.9; P start_multiple - =6; Z star_delta - =0",
  "A (starting)", "motor starting, locked rotor current, star delta, inrush",
  lambda power_kw, voltage_v, power_factor, efficiency, start_multiple, star_delta: (lambda i: (i * start_multiple / (3 if star_delta else 1), {"full_load_a": i}))(
      power_kw * 1000 / (math.sqrt(3) * voltage_v * power_factor * efficiency)),
  {"power_kw": 6.928, "voltage_v": 400, "power_factor": 1, "efficiency": 1}, 60.0, "full load 10 A")
k("cable_short_circuit_withstand", E, "Adiabatic short-circuit withstand of a conductor", "S = I sqrt(t)/k", "P fault_a A; P time_s s; P k_factor -", "mm2 (minimum)",
  "adiabatic, short circuit withstand, earth conductor size, thermal rating",
  lambda fault_a, time_s, k_factor: fault_a * math.sqrt(time_s) / k_factor, {"fault_a": 14300, "time_s": 1, "k_factor": 143}, 100.0, "14300/143", "k from the standard for the conductor and insulation")
k("micro_hydro", E, "Hydro turbine electrical power", "P = rho g Q H eff", "P flow_m3s m3/s; P gross_head_m m; Z head_loss_m m =0; P efficiency - =0.6", "kW", "micro hydro, small hydropower, turbine output",
  lambda flow_m3s, gross_head_m, head_loss_m, efficiency: (need(gross_head_m > head_loss_m, "losses exceed the head"), 9.80665 * flow_m3s * (gross_head_m - head_loss_m) * efficiency)[1],
  {"flow_m3s": 0.1, "gross_head_m": 10, "efficiency": 1}, 9.80665, "1000 x 9.80665 x 0.1 x 10 W")
k("wind_turbine_power", E, "Wind turbine power from rotor size", "P = 0.5 rho A v^3 Cp eff", "P rotor_d_m m; P wind_m_s m/s; P cp - =0.4; P efficiency - =0.9; P rho kg/m3 =1.225", "kW",
  "wind turbine, betz, rotor power", lambda rotor_d_m, wind_m_s, cp, efficiency, rho: (need(cp <= 16 / 27, "cp exceeds the Betz limit"), 0.5 * rho * PI * rotor_d_m ** 2 / 4 * wind_m_s ** 3 * cp * efficiency / 1000)[1],
  {"rotor_d_m": 10, "wind_m_s": 10, "cp": 0.4, "efficiency": 1}, 19.242, "0.5 x 1.225 x 78.54 x 1000 x 0.4")
