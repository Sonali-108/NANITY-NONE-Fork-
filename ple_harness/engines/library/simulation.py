"""CFD and fire-simulation checks: plume length scale, mesh resolution, time step, wall clock, grid convergence."""
import math

from ..core import need
from ._spec import A, P, Z, formula

D = "mechanical"
_CAV = "use the task's own definition and band when it gives one"

formula("fire_characteristic_diameter", D, "Plume characteristic fire diameter D*", "D* = (Q / (rho cp T sqrt(g)))^(2/5)",
        [P("q_kw", "kW", "heat release rate"), P("rho", "kg/m3", "ambient air density", 1.204),
         P("cp", "kJ/kgK", "ambient air specific heat", 1.005), P("t_inf_k", "K", "ambient temperature", 293.15),
         P("g", "m/s2", "gravity", 9.81)], "m", "McCaffrey / FDS User Guide plume length scale", "fire, plume, les, mesh, d*, heat release",
        lambda q_kw, rho, cp, t_inf_k, g: (q_kw / (rho * cp * t_inf_k * math.sqrt(g))) ** 0.4,
        ("1 MW fire at 20 C, sea-level air", {"q_kw": 1000}, 0.9587673, "(1000 / (1.204 x 1.005 x 293.15 x 3.1321))^0.4 = 0.9^0.4"),
        "Q in kW with cp in kJ/kgK. The ambient values must describe the SITE (hot, high-elevation air is thinner: D* grows)")
formula("plume_resolution_index", D, "Plume resolution index D*/dx and the cell size it needs",
        "index = D* / dx; dx_required = D* / target",
        [P("q_kw", "kW", "heat release rate"), P("dx_m", "m", "cell size in the fire region"),
         P("rho", "kg/m3", "ambient density", 1.204), P("cp", "kJ/kgK", "ambient specific heat", 1.005),
         P("t_inf_k", "K", "ambient temperature", 293.15), P("target", "-", "index to reach", 10.0), P("g", "m/s2", "gravity", 9.81)],
        "- (D*/dx)", "FDS User Guide mesh-resolution guidance", "plume resolution, mesh, cells across the plume, les",
        lambda q_kw, dx_m, rho, cp, t_inf_k, target, g: (
            (q_kw / (rho * cp * t_inf_k * math.sqrt(g))) ** 0.4 / dx_m,
            {"d_star_m": (q_kw / (rho * cp * t_inf_k * math.sqrt(g))) ** 0.4,
             "dx_required_m": (q_kw / (rho * cp * t_inf_k * math.sqrt(g))) ** 0.4 / target}),
        ("1 MW fire on 0.1 m cells", {"q_kw": 1000, "dx_m": 0.1}, 9.587673, "0.95877 / 0.1"),
        "the band (for example 4 to 16, or 10 or more) comes from the task's standard. dx is the cell size WHERE the fire is, not the "
        "domain average")
formula("plume_puffing_frequency", D, "Buoyant plume puffing frequency and period", "f = 1.5 / sqrt(D); T = 1/f",
        [P("diameter_m", "m", "fire (pool) diameter"), P("coeff", "-", "correlation coefficient", 1.5)], "Hz",
        "Cetegen and Ahmed / Zukoski pool-fire puffing correlation", "puffing, plume oscillation, unsteady fire, transient",
        lambda diameter_m, coeff: (coeff / math.sqrt(diameter_m), {"period_s": math.sqrt(diameter_m) / coeff}),
        ("2 m diameter fire", {"diameter_m": 2.0}, 1.0606602, "1.5 / 1.41421; period 0.9428 s"),
        "a plume this size is intrinsically unsteady: a residual plateau at about this frequency is physics, not a failure to "
        "converge. Use the standard's own correlation if it gives one")
formula("percent_difference_ratio", D, "Percentage difference between a run and a reference", "100 (value - reference) / reference",
        [A("value", "any", "value from the run"), P("reference", "same", "reference value")], "%", "Definition",
        "compare frequency, percent error, close", lambda value, reference: 100 * (value - reference) / reference,
        ("0.95 Hz seen against 1.06 Hz expected", {"value": 0.95, "reference": 1.0607}, -10.4318, "(0.95 - 1.0607) / 1.0607 x 100"))
formula("courant_number", D, "Courant number of a step", "C = u dt / dx", [P("u", "m/s", "largest velocity"), P("dt", "s", "time step"),
        P("dx", "m", "smallest cell size")], "-", "CFL condition", "courant, cfl, time step, stability",
        lambda u, dt, dx: u * dt / dx, ("3 m/s, 0.05 s, 0.1 m cells", {"u": 3, "dt": 0.05, "dx": 0.1}, 1.5, "3 x 0.05 / 0.1"),
        "use the velocity and the cell size where C is largest, not averages")
formula("courant_timestep", D, "Largest time step for a Courant limit", "dt = C_max dx / u",
        [P("u", "m/s", "largest velocity"), P("dx", "m", "smallest cell size"), P("c_max", "-", "Courant limit", 1.0)], "s",
        "CFL condition", "courant, time step, maximum dt, margin",
        lambda u, dx, c_max: (c_max * dx / u, {"steps_per_second": u / (c_max * dx)}),
        ("3 m/s, 0.1 m cells, limit 0.9", {"u": 3, "dx": 0.1, "c_max": 0.9}, 0.03, "0.9 x 0.1 / 3"))
formula("solver_wallclock", D, "Solver wall-clock projection", "steps = T/dt; wall = steps x cells x cost / (cores x efficiency)",
        [P("cells", "-", "cell count"), P("sim_time_s", "s", "simulated time"), P("dt_s", "s", "time step"),
         P("cost_core_s", "core-s per cell-step", "measured or quoted cost"), P("cores", "-", "cores", 1.0),
         P("efficiency", "-", "parallel efficiency, 0..1", 1.0)], "h", "Cost model: time = steps x cells x cost per cell-step",
        "wall clock, run time, solver time, projection, cost of a case",
        lambda cells, sim_time_s, dt_s, cost_core_s, cores, efficiency: (
            sim_time_s / dt_s * cells * cost_core_s / (cores * efficiency) / 3600,
            {"seconds": sim_time_s / dt_s * cells * cost_core_s / (cores * efficiency), "steps": sim_time_s / dt_s}),
        ("2 million cells, 60 s at 0.02 s, 2e-6 core-s, 32 cores at 0.8", {"cells": 2e6, "sim_time_s": 60, "dt_s": 0.02,
         "cost_core_s": 2e-6, "cores": 32, "efficiency": 0.8}, 0.1302083, "3000 steps x 2e6 x 2e-6 / 25.6 = 468.75 s = 0 h 7 min 49 s"),
        "a projection that assumes a time step the Courant limit does not allow is optimistic: recompute dt from courant_timestep")
formula("kolmogorov_scale", D, "Kolmogorov length scale", "eta = (nu^3 / epsilon)^(1/4)",
        [P("nu", "m2/s", "kinematic viscosity", 1.5e-5), P("epsilon", "m2/s3", "dissipation rate")], "m", "Turbulence scaling",
        "kolmogorov, les, dns, turbulence, mesh", lambda nu, epsilon: (nu ** 3 / epsilon) ** 0.25,
        ("air, epsilon 0.1", {"epsilon": 0.1}, 0.000428616, "(3.375e-15 / 0.1)^0.25"))
formula("les_resolved_fraction", D, "LES resolved fraction of turbulent kinetic energy (Pope M)", "M = k_res / (k_res + k_sgs)",
        [Z("k_res", "m2/s2", "resolved TKE"), Z("k_sgs", "m2/s2", "modelled (subgrid) TKE")], "-", "Pope (2000) LES quality criterion",
        "les, resolved energy, mesh quality, subgrid", lambda k_res, k_sgs: k_res / (k_res + k_sgs),
        ("0.8 resolved, 0.2 modelled", {"k_res": 0.8, "k_sgs": 0.2}, 0.8, "0.8 / 1.0"),
        "take both energies over the SAME region and time window the index or criterion describes (the plume, not the whole domain)")
formula("yplus_cell_height", D, "First-cell height for a target y+", "y = y+ nu / u_tau; u_tau = U sqrt(cf/2); cf = 0.058 Re^-0.2",
        [P("u_ms", "m/s", "free-stream velocity"), P("length_m", "m", "reference length"), P("y_plus", "-", "target y+"),
         P("nu", "m2/s", "kinematic viscosity", 1.5e-5)], "m", "Flat-plate / pipe skin-friction estimate", "y+, boundary layer, wall, mesh",
        lambda u_ms, length_m, y_plus, nu: y_plus * nu / (u_ms * math.sqrt(0.058 * (u_ms * length_m / nu) ** -0.2 / 2)),
        ("10 m/s over 1 m, y+ = 1", {"u_ms": 10, "length_m": 1.0, "y_plus": 1}, 3.36731e-5, "Re = 6.667e5, cf = 0.00397, u_tau = 0.4455 m/s, y = 1.5e-5 / 0.4455"),
        "an estimate: check against the solver's own y+ output")

formula("richardson_extrapolation", D, "Richardson extrapolation from two meshes",
        "f_ext = f_fine + (f_fine - f_coarse) / (r^p - 1); GCI = Fs |(f_coarse - f_fine) / f_fine| / (r^p - 1)",
        [A("f_fine", "any", "result on the finer mesh or step"), A("f_coarse", "any", "result on the coarser one"),
         P("r", "-", "refinement ratio, > 1", 2.0), P("order", "-", "ASSUMED order of accuracy", 2.0),
         P("safety", "-", "safety factor Fs (3.0 for two meshes)", 3.0)], "any", "Richardson (1911); Roache (1998)",
        "richardson, extrapolation, two grids, two meshes, assumed order, discretisation error, step halving",
        lambda f_fine, f_coarse, r, order, safety: _richardson(f_fine, f_coarse, r, order, safety),
        ("Trapezoid-rule integral of x^2 over 0..1: 0.34375 with h = 1/4, 0.375 with h = 1/2",
         {"f_fine": 0.34375, "f_coarse": 0.375}, 0.3333333, "0.34375 - 0.03125 / 3 = 1/3"),
        "the order is assumed, not observed: with three meshes use grid_convergence_index")


def _richardson(f_fine, f_coarse, r, order, safety):
    need(r > 1, "r must exceed 1")
    rp1 = r ** order - 1
    value = f_fine + (f_fine - f_coarse) / rp1
    gci = None if f_fine == 0 else safety * abs((f_coarse - f_fine) / f_fine) / rp1 * 100
    return value, {"error_estimate_fine": f_fine - value, "gci_fine_pct": gci}


from ..core import I, R, calc   # noqa: E402


@calc("grid_convergence_index", D, "Grid convergence index and Richardson extrapolation",
      "Observed order, extrapolated value and GCI from three systematically refined meshes.",
      "p = ln((f3-f2)/(f2-f1))/ln(r); f_ext = f1 + (f1-f2)/(r^p-1); GCI = Fs |(f2-f1)/f1| / (r^p-1)",
      [I("f_fine", "num", "-", "result on the finest mesh"), I("f_medium", "num", "-", "result on the medium mesh"),
       I("f_coarse", "num", "-", "result on the coarsest mesh"), I("r", "num", "-", "constant refinement ratio", 2.0),
       I("safety", "num", "-", "safety factor Fs (1.25 for three meshes)", 1.25)],
      "% (GCI fine)", "Roache (1998); ASME V&V 20", "mesh convergence, grid independence, richardson, gci",
      "needs monotone convergence; oscillating results give an error, not a number", ("mesh", "grid", "convergence", "gci", "richardson"))
def grid_convergence_index(f_fine, f_medium, f_coarse, r, safety):
    need(r > 1, "r must exceed 1")
    d21, d32 = f_medium - f_fine, f_coarse - f_medium
    need(d21 != 0 and d32 != 0 and d32 / d21 > 0, "the three results are not monotonically converging: no observed order exists")
    p = math.log(d32 / d21) / math.log(r)
    need(p > 0, "observed order is not positive: the results are diverging")
    rp = r ** p
    gci = safety * abs(d21 / f_fine) / (rp - 1) * 100
    return R(gci, "%", [f"p = {p:.4g}; f_extrapolated = {f_fine + (f_fine - f_medium) / (rp - 1):.6g}; GCI = {gci:.4g} %"],
             observed_order=p, f_extrapolated=f_fine + (f_fine - f_medium) / (rp - 1), r_to_p=rp)
