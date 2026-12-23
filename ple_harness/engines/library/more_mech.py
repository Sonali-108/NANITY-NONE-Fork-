"""Mechanical and manufacturing calculators filling gaps found against a public calculator index (own implementations)."""
import math

from ..core import need
from ._k import G, PI, k

M, D, MF = "mechanical", "mechanical_design", "manufacturing"
_belt = lambda d1, d2, c: 2 * c + PI * (d1 + d2) / 2 + (d2 - d1) ** 2 / (4 * c)

k("belt_length", D, "Open belt length and speed ratio", "L = 2C + pi(D+d)/2 + (D-d)^2/4C", "P d1_mm mm; P d2_mm mm; P centre_mm mm; Z rpm1 rpm =0", "mm",
  "v belt, pulley, belt drive, wrap angle, sheave",
  lambda d1_mm, d2_mm, centre_mm, rpm1: (_belt(d1_mm, d2_mm, centre_mm), {"rpm2": rpm1 * d1_mm / d2_mm, "belt_speed_m_s": PI * d1_mm * rpm1 / 60000,
      "wrap_small_deg": 180 - 2 * math.degrees(math.asin(abs(d2_mm - d1_mm) / (2 * centre_mm)))}),
  {"d1_mm": 100, "d2_mm": 100, "centre_mm": 500}, 1314.16, "1000 + 100 pi")
k("chain_sprocket", D, "Roller chain length in pitches and chain speed", "Lp = 2C/p + (z1+z2)/2 + p(z2-z1)^2/(4 pi^2 C)",
  "P z1 teeth; P z2 teeth; P pitch_mm mm; P centre_mm mm; Z rpm1 rpm =0", "pitches", "sprocket, roller chain, chain drive, chain length",
  lambda z1, z2, pitch_mm, centre_mm, rpm1: (2 * centre_mm / pitch_mm + (z1 + z2) / 2 + pitch_mm * (z2 - z1) ** 2 / (4 * PI ** 2 * centre_mm),
      {"speed_m_s": z1 * pitch_mm * rpm1 / 60000, "rpm2": rpm1 * z1 / z2}),
  {"z1": 20, "z2": 20, "pitch_mm": 10, "centre_mm": 500}, 120.0, "100 + 20")
k("gear_train", D, "Compound gear train ratio, speed and torque", "ratio = product driven/driver", "L stages -; Z rpm_in rpm =0; Z torque_in_nm N m =0; P efficiency_per_stage - =1",
  "- (ratio)", "gear ratio, reduction, gearbox, output speed",
  lambda stages, rpm_in, torque_in_nm, efficiency_per_stage: (lambda r: (r, {"rpm_out": rpm_in / r, "torque_out_nm": torque_in_nm * r * efficiency_per_stage ** len(stages)}))(
      math.prod(b / a for a, b in stages)),
  {"stages": [[20, 60], [15, 45]]}, 9.0, "3 x 3", "rows [driver teeth, driven teeth]")
k("hydraulic_cylinder", M, "Cylinder force and speed, extend and retract", "F = p A; v = Q/A", "P bore_mm mm; Z rod_mm mm; P pressure_bar bar; Z flow_lpm L/min =0",
  "N (extend)", "hydraulic cylinder, ram, piston force, actuator",
  lambda bore_mm, rod_mm, pressure_bar, flow_lpm: (need(rod_mm < bore_mm, "rod must be smaller than bore"), (lambda a, b: (pressure_bar * 0.1 * a, {
      "retract_n": pressure_bar * 0.1 * b, "extend_m_s": flow_lpm / 60000 / (a / 1e6), "retract_m_s": flow_lpm / 60000 / (b / 1e6)}))(PI * bore_mm ** 2 / 4, PI * (bore_mm ** 2 - rod_mm ** 2) / 4))[1],
  {"bore_mm": 100, "rod_mm": 0, "pressure_bar": 100}, 78539.8, "10 MPa x 7854 mm2")
k("flywheel_energy", D, "Flywheel kinetic energy between two speeds", "E = I (w1^2 - w2^2)/2; disc I = m r^2/2", "P mass_kg kg; P radius_m m; P rpm_max rpm; Z rpm_min rpm =0; P shape - =0.5",
  "J", "flywheel, stored energy, speed fluctuation",
  lambda mass_kg, radius_m, rpm_max, rpm_min, shape: (shape * mass_kg * radius_m ** 2 * ((rpm_max * PI / 30) ** 2 - (rpm_min * PI / 30) ** 2) / 2,
      {"inertia_kg_m2": shape * mass_kg * radius_m ** 2}),
  {"mass_kg": 8, "radius_m": 0.5, "rpm_max": 95.493}, 50.0, "I = 1, w = 10", "shape 0.5 solid disc, 1 thin rim")
k("mass_moment_of_inertia", D, "Mass moment of inertia of common solids", "cylinder m r^2/2; hollow m (ro^2+ri^2)/2; rod m L^2/12; sphere 2 m r^2/5; block m (a^2+b^2)/12",
  "P mass_kg kg; P a_m m; Z b_m m =0; Z shape_code -; Z offset_m m =0", "kg m2", "polar inertia, rotating mass, parallel axis, rotor inertia",
  lambda mass_kg, a_m, b_m, shape_code, offset_m: (need(shape_code in (0, 1, 2, 3, 4), "0 cylinder(r), 1 hollow(ro, ri), 2 rod(L), 3 sphere(r), 4 block(a, b)"),
      mass_kg * {0: a_m ** 2 / 2, 1: (a_m ** 2 + b_m ** 2) / 2, 2: a_m ** 2 / 12, 3: 0.4 * a_m ** 2, 4: (a_m ** 2 + b_m ** 2) / 12}[int(shape_code)] + mass_kg * offset_m ** 2)[1],
  {"mass_kg": 2, "a_m": 1, "shape_code": 0}, 1.0, "2 x 1/2")
k("elastic_constants", D, "Elastic constants from E and Poisson ratio", "G = E/2(1+v); K = E/3(1-2v)", "P e_gpa GPa; A nu -", "GPa (shear modulus)",
  "shear modulus, bulk modulus, poisson ratio, lame",
  lambda e_gpa, nu: (need(-1 < nu < 0.5, "Poisson ratio out of range"), (e_gpa / (2 * (1 + nu)), {"bulk_gpa": e_gpa / (3 * (1 - 2 * nu)), "lame_gpa": e_gpa * nu / ((1 + nu) * (1 - 2 * nu))}))[1],
  {"e_gpa": 200, "nu": 0.25}, 80.0, "200/2.5")
k("stress_strain", D, "Engineering and true stress and strain", "s = F/A0; e = dL/L0; true = s(1+e), ln(1+e)", "P force_n N; P area_mm2 mm2; A extension_mm mm; P gauge_mm mm",
  "MPa (stress)", "stress strain, tensile test, youngs modulus, true stress",
  lambda force_n, area_mm2, extension_mm, gauge_mm: (lambda s, e: (s, {"strain": e, "modulus_mpa_if_elastic": s / e if e else None, "true_stress": s * (1 + e), "true_strain": math.log1p(e)}))(
      force_n / area_mm2, extension_mm / gauge_mm),
  {"force_n": 10000, "area_mm2": 100, "extension_mm": 0.05, "gauge_mm": 50}, 100.0, "10000/100")
k("mechanical_advantage", D, "Lever, pulley, incline, screw or wheel advantage", "ideal MA = input distance/output distance", "P input_distance m; P output_distance m; P load_n N; P efficiency - =1",
  "N (effort)", "lever, block and tackle, incline, screw jack, wheel and axle",
  lambda input_distance, output_distance, load_n, efficiency: (lambda ma: (load_n / (ma * efficiency), {"ideal_ma": ma}))(input_distance / output_distance),
  {"input_distance": 4, "output_distance": 1, "load_n": 400}, 100.0, "400/4", "screw: input 2 pi r, output lead")
k("lifting_sling", D, "Sling leg tension from angle to horizontal", "T = W DAF/(n sin angle)", "P load_kg kg; P legs - ; P angle_deg deg; P dynamic_factor - =1; Z sling_wll_kg kg =0",
  "kg per leg", "sling angle, rigging, lifting, sling tension, wire rope swl",
  lambda load_kg, legs, angle_deg, dynamic_factor, sling_wll_kg: (need(0 < angle_deg <= 90, "angle from horizontal, 0 to 90"),
      (lambda t: (t, {"ok": t <= sling_wll_kg if sling_wll_kg else None}))(load_kg * dynamic_factor / (min(legs, 2 if legs >= 3 else legs) * math.sin(math.radians(angle_deg)))))[1],
  {"load_kg": 1000, "legs": 2, "angle_deg": 30}, 1000.0, "1000/(2 x 0.5)", "with 3 or 4 legs only 2 are assumed to carry")
k("padeye", "structural", "Pad eye tension, bearing and shear tear-out", "tension (w-d)t; bearing d_pin t; tear-out 2(e - d/2) t",
  "P load_n N; P width_mm mm; P hole_mm mm; P pin_mm mm; P thickness_mm mm; P edge_mm mm; P fy_mpa MPa; P safety_factor - =3", "- (utilisation)",
  "pad eye, lifting lug, lug check, shackle eye",
  lambda load_n, width_mm, hole_mm, pin_mm, thickness_mm, edge_mm, fy_mpa, safety_factor: (need(width_mm > hole_mm >= pin_mm and edge_mm > hole_mm / 2, "check the geometry"),
      (lambda t, b, s: (max(t / (fy_mpa / safety_factor), b / (0.9 * fy_mpa / safety_factor * 1.5), s / (0.577 * fy_mpa / safety_factor)), {"tension_mpa": t, "bearing_mpa": b, "tearout_mpa": s}))(
          load_n / ((width_mm - hole_mm) * thickness_mm), load_n / (pin_mm * thickness_mm), load_n / (2 * (edge_mm - hole_mm / 2) * thickness_mm)))[1],
  {"load_n": 60000, "width_mm": 100, "hole_mm": 40, "pin_mm": 38, "thickness_mm": 20, "edge_mm": 50, "fy_mpa": 300}, 0.86655,
  "tear-out 50 MPa / 57.7 = 0.8666 governs tension 0.5", "screening check; use the lug design standard for offshore or crane lifts")
k("minor_losses", M, "Head loss through fittings", "h = sum K v^2/2g", "P velocity m/s; L k_values -; P rho kg/m3 =1000", "m", "minor losses, fitting loss, k factor, valve loss",
  lambda velocity, k_values, rho: (lambda h: (h, {"pressure_pa": h * rho * G, "total_k": sum(k_values)}))(sum(k_values) * velocity ** 2 / (2 * G)),
  {"velocity": 4.42869, "k_values": [0.5, 0.5]}, 1.0, "v^2/2g = 1")
k("total_dynamic_head", M, "Pump total dynamic head", "TDH = static + dp/(rho g) + friction + velocity head", "A static_m m; Z friction_m m; A pressure_diff_pa Pa =0; Z velocity m/s =0; P rho kg/m3 =1000",
  "m", "tdh, pump head, system head, total head",
  lambda static_m, friction_m, pressure_diff_pa, velocity, rho: static_m + friction_m + pressure_diff_pa / (rho * G) + velocity ** 2 / (2 * G),
  {"static_m": 10, "friction_m": 2.5}, 12.5, "sum")
k("tank_volume", M, "Liquid volume in a tank at a level", "vertical cylinder, horizontal cylinder (segment), rectangle", "P diameter_or_width_m m; P length_or_height_m m; Z level_m m; Z shape_code -; P width2_m m =1",
  "m3", "tank capacity, horizontal tank, partial volume, ullage, dipstick",
  lambda diameter_or_width_m, length_or_height_m, level_m, shape_code, width2_m: _tank(diameter_or_width_m, length_or_height_m, level_m, shape_code, width2_m),
  {"diameter_or_width_m": 2, "length_or_height_m": 5, "level_m": 1, "shape_code": 1}, 7.854, "half of pi x 1 x 5", "shape 0 vertical cylinder, 1 horizontal cylinder, 2 rectangle; flat ends")


def _tank(d, l, h, code, w2):
    need(code in (0, 1, 2), "shape_code is 0, 1 or 2")
    r = d / 2
    if code == 1:
        need(h <= d, "level exceeds the diameter")
        return l * (r * r * math.acos((r - h) / r) - (r - h) * math.sqrt(max(0.0, 2 * r * h - h * h))), {"full_m3": PI * r * r * l}
    need(h <= l, "level exceeds the height")
    area = PI * r * r if code == 0 else d * w2
    return area * h, {"full_m3": area * l}


k("compressed_air_receiver", M, "Air receiver size and leak rate", "V = t Q Pa/(P1 - P2); leak = V (P1-P2)/(Pa t)", "P demand_m3_min m3/min FAD; P hold_min min; P p_high_bar bar g; P p_low_bar bar g",
  "m3", "compressed air, receiver volume, air tank, pressure band, leak test",
  lambda demand_m3_min, hold_min, p_high_bar, p_low_bar: (need(p_high_bar > p_low_bar, "p_high must exceed p_low"), demand_m3_min * hold_min * 1.01325 / (p_high_bar - p_low_bar))[1],
  {"demand_m3_min": 2, "hold_min": 1, "p_high_bar": 8, "p_low_bar": 6}, 1.01325, "2 x 1.01325/2")
k("engine_parameters", D, "Displacement, compression ratio, BMEP and piston speed", "Vd = pi b^2 s n/4; BMEP = 4 pi T/Vd (4-stroke)",
  "P bore_mm mm; P stroke_mm mm; P cylinders -; Z clearance_cc cm3 =0; Z torque_nm N m =0; Z rpm rpm =0; P strokes - =4", "L (displacement)",
  "engine displacement, compression ratio, bmep, piston speed, swept volume",
  lambda bore_mm, stroke_mm, cylinders, clearance_cc, torque_nm, rpm, strokes: (lambda v1: (v1 * cylinders / 1000, {
      "compression_ratio": (v1 + clearance_cc / 1) / clearance_cc if clearance_cc else None, "bmep_bar": strokes * PI * torque_nm / (v1 * cylinders * 1e-6) / 1e5,
      "mean_piston_speed_m_s": 2 * stroke_mm * rpm / 60000}))(PI * bore_mm ** 2 * stroke_mm / 4000),
  {"bore_mm": 100, "stroke_mm": 127.324, "cylinders": 2}, 2.0, "1 L each", "clearance volume per cylinder")
k("thread_tap_drill", MF, "Tapping drill diameter for metric threads", "d = D - p x engagement/76.98", "P major_mm mm; P pitch_mm mm; P engagement_percent % =77",
  "mm", "tap drill, tapping, thread engagement", lambda major_mm, pitch_mm, engagement_percent: major_mm - pitch_mm * engagement_percent / 76.98,
  {"major_mm": 10, "pitch_mm": 1.5, "engagement_percent": 76.98}, 8.5, "10 - 1.5")
k("cutting_speeds_feeds", MF, "Spindle speed, feed rate and removal rate", "n = 1000 V/(pi D); vf = fz z n", "P cutting_speed_m_min m/min; P tool_d_mm mm; Z feed_per_tooth_mm mm; P teeth - =1; Z depth_mm mm =0; Z width_mm mm =0",
  "rpm", "speeds and feeds, chip load, spindle speed, milling, turning, metal removal rate",
  lambda cutting_speed_m_min, tool_d_mm, feed_per_tooth_mm, teeth, depth_mm, width_mm: (lambda n: (n, {"feed_mm_min": feed_per_tooth_mm * teeth * n,
      "mrr_cm3_min": depth_mm * width_mm * feed_per_tooth_mm * teeth * n / 1000}))(1000 * cutting_speed_m_min / (PI * tool_d_mm)),
  {"cutting_speed_m_min": 31.4159, "tool_d_mm": 10, "feed_per_tooth_mm": 0.1}, 1000.0, "31416/31.416")
k("machining_time", MF, "Cutting time and drill point allowance", "t = (L + approach) passes/feed rate; point = D/(2 tan(angle/2))",
  "P length_mm mm; P feed_mm_min mm/min; P passes - =1; Z drill_d_mm mm =0; P point_angle_deg deg =118", "min", "machining time, drilling time, drill point length, cycle time",
  lambda length_mm, feed_mm_min, passes, drill_d_mm, point_angle_deg: (lambda a: ((length_mm + a) * passes / feed_mm_min, {"point_length_mm": a}))(
      drill_d_mm / (2 * math.tan(math.radians(point_angle_deg / 2)))),
  {"length_mm": 100, "feed_mm_min": 50}, 2.0, "100/50")
k("surface_roughness", MF, "Theoretical turned surface roughness", "Ra = f^2/(32 r)", "P feed_mm_rev mm; P nose_radius_mm mm", "um (Ra)",
  "surface finish, ra, turning finish, nose radius", lambda feed_mm_rev, nose_radius_mm: (1000 * feed_mm_rev ** 2 / (32 * nose_radius_mm), {"rz_um": 1000 * feed_mm_rev ** 2 / (8 * nose_radius_mm)}),
  {"feed_mm_rev": 0.16, "nose_radius_mm": 0.8}, 1.0, "25.6/25.6")
k("bend_allowance", MF, "Sheet metal bend allowance and deduction", "BA = angle (R + K t); BD = 2 (R+t) tan(angle/2) - BA", "P angle_deg deg; Z inner_radius_mm mm; P thickness_mm mm; P k_factor - =0.44",
  "mm", "bend allowance, flat pattern, k factor, press brake, sheet metal",
  lambda angle_deg, inner_radius_mm, thickness_mm, k_factor: (need(angle_deg < 180, "bend angle below 180"), (lambda ba: (ba, {"bend_deduction_mm": 2 * (inner_radius_mm + thickness_mm) * math.tan(math.radians(angle_deg / 2)) - ba}))(
      math.radians(angle_deg) * (inner_radius_mm + k_factor * thickness_mm)))[1],
  {"angle_deg": 90, "inner_radius_mm": 1, "thickness_mm": 2, "k_factor": 0.5}, 3.14159, "pi/2 x 2")
k("press_tonnage", MF, "Punching and air-bending press force", "punch F = L t tau; air bend F = 1.33 L t^2 UTS/V", "P length_mm mm; P thickness_mm mm; P strength_mpa MPa; Z die_opening_mm mm =0",
  "kN", "punching force, press brake tonnage, blanking, shear force",
  lambda length_mm, thickness_mm, strength_mpa, die_opening_mm: (1.33 * length_mm * thickness_mm ** 2 * strength_mpa / die_opening_mm if die_opening_mm else length_mm * thickness_mm * strength_mpa) / 1000,
  {"length_mm": 100, "thickness_mm": 2, "strength_mpa": 300}, 60.0, "100 x 2 x 300 N", "die_opening 0 = punching (use shear strength); else air bending (tensile strength)")
k("injection_clamp", MF, "Injection moulding clamp force", "F = projected area x cavity pressure x cavities x safety", "P area_cm2 cm2; P cavity_pressure_mpa MPa; P cavities - =1; P safety - =1.1",
  "kN", "clamp tonnage, injection molding, mould", lambda area_cm2, cavity_pressure_mpa, cavities, safety: area_cm2 * cavity_pressure_mpa * cavities * safety / 10,
  {"area_cm2": 100, "cavity_pressure_mpa": 40, "safety": 1}, 400.0, "0.01 m2 x 40 MPa")
k("conveyor_belt", MF, "Bulk conveyor capacity and drive power", "Q = 3600 A v rho; P = (mu g L (mb + mm) + mm g H) v/eff", "P load_area_m2 m2; P speed_m_s m/s; P density_kg_m3 kg/m3; P length_m m; A lift_m m; Z belt_mass_kg_m kg/m; P mu - =0.03; P efficiency - =0.85",
  "t/h", "conveyor, belt capacity, conveyor power, bulk handling",
  lambda load_area_m2, speed_m_s, density_kg_m3, length_m, lift_m, belt_mass_kg_m, mu, efficiency: (lambda m: (3.6 * m * speed_m_s, {
      "power_kw": (mu * G * length_m * (belt_mass_kg_m + m) + m * G * lift_m) * speed_m_s / efficiency / 1000}))(load_area_m2 * density_kg_m3),
  {"load_area_m2": 0.05, "speed_m_s": 1, "density_kg_m3": 1000, "length_m": 10, "lift_m": 0, "belt_mass_kg_m": 10}, 180.0, "50 kg/m x 1 m/s x 3.6", "simplified resistance method")
k("weld_deposition", MF, "Weld metal mass, filler and arc time", "mass = A L rho; filler = mass/efficiency; time = mass/rate", "P area_mm2 mm2; P length_m m; P density_kg_m3 kg/m3 =7850; P efficiency - =0.9; P rate_kg_h kg/h",
  "kg (deposited)", "welding consumables, filler wire, deposition rate, arc time",
  lambda area_mm2, length_m, density_kg_m3, efficiency, rate_kg_h: (lambda m: (m, {"filler_kg": m / efficiency, "arc_hours": m / rate_kg_h}))(area_mm2 * 1e-6 * length_m * density_kg_m3),
  {"area_mm2": 100, "length_m": 10, "rate_kg_h": 2}, 7.85, "0.001 m3 x 7850")
k("oee_takt", MF, "Overall equipment effectiveness and takt time", "OEE = A P Q; takt = available/demand", "P planned_min min; Z downtime_min min; P ideal_cycle_s s; Z total_count -; Z good_count -; P demand - =1",
  "% (OEE)", "oee, takt time, availability, performance quality",
  lambda planned_min, downtime_min, ideal_cycle_s, total_count, good_count, demand: (lambda run: (need(run > 0 and good_count <= total_count, "check downtime and counts"), (lambda a, p, q: (100 * a * p * q, {"availability": a, "performance": p, "quality": q, "takt_s": planned_min * 60 / demand}))(
      run / planned_min, ideal_cycle_s * total_count / (run * 60), good_count / total_count if total_count else 0))[1])(planned_min - downtime_min),
  {"planned_min": 100, "downtime_min": 20, "ideal_cycle_s": 60, "total_count": 60, "good_count": 54}, 54.0, "0.8 x 0.75 x 0.9")
