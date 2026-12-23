"""Coverage-plan names: controls, robotics, electronics and process."""
import cmath
import math

from ..core import need
from ._k import G, PI, k, root, solve

C, EL, PR = "controls", "electronics", "process"
mul = lambda a, b: [[sum(x * y for x, y in zip(r, c)) for c in zip(*b)] for r in a]
T = lambda a: [list(c) for c in zip(*a)]
add = lambda a, b, s=1: [[x + s * y for x, y in zip(p, q)] for p, q in zip(a, b)]
inv = lambda a: T([solve(a, [float(i == j) for i in range(len(a))]) for j in range(len(a))])


def _bode(num, den, w_min, w_max):
    poly = lambda p, s: sum(c * s ** (len(p) - 1 - i) for i, c in enumerate(p))
    h = lambda w: poly(num, 1j * w) / poly(den, 1j * w)
    n = 4000
    pts, last = [], None
    for i in range(n + 1):
        w = w_min * (w_max / w_min) ** (i / n)
        v = h(w)
        ph = math.degrees(cmath.phase(v))
        if last is not None:
            ph -= 360 * round((ph - last) / 360)
        elif ph > 1e-6:
            ph -= 360
        last = ph
        pts.append((w, 20 * math.log10(abs(v)), ph))
    pm = wgc = gm = wpc = None
    for (w1, m1, p1), (w2, m2, p2) in zip(pts, pts[1:]):
        if pm is None and (m1 >= 0 > m2):
            t = m1 / (m1 - m2)
            wgc, pm = w1 + t * (w2 - w1), 180 + p1 + t * (p2 - p1)
        if gm is None and (p1 > -180 >= p2):
            t = (p1 + 180) / (p1 - p2)
            wpc, gm = w1 + t * (w2 - w1), -(m1 + t * (m2 - m1))
    need(pm is not None, "the gain never crosses 0 dB in this frequency range")
    return pm, {"gain_crossover_rad_s": wgc, "gain_margin_db": gm, "phase_crossover_rad_s": wpc}


k("bode_margins", C, "Phase and gain margins of an open-loop transfer function", "numerator and denominator coefficients, highest power first",
  "L numerator -; L denominator -; P w_min rad/s =0.001; P w_max rad/s =10000", "deg (phase margin)", "phase margin, gain margin, bode, loop stability, crossover",
  lambda numerator, denominator, w_min, w_max: _bode(numerator, denominator, w_min, w_max),
  {"numerator": [1], "denominator": [1, 0]}, 90.0, "integrator 1/s", "margins do not show right-half-plane open-loop poles")


def _lqr(A, B, Q, R):
    # continuous Riccati by the matrix sign function of the Hamiltonian
    n = len(A)
    S = mul(mul(B, inv(R)), T(B))
    Z = [A[i] + [-v for v in S[i]] for i in range(n)] + [[-v for v in Q[i]] + [-v for v in T(A)[i]] for i in range(n)]
    for _ in range(100):
        Zi = inv(Z)
        new = [[(a + b) / 2 for a, b in zip(p, q)] for p, q in zip(Z, Zi)]
        done = max(abs(a - b) for p, q in zip(new, Z) for a, b in zip(p, q)) < 1e-11
        Z = new
        if done:
            break
    lhs = [r[n:] for r in Z[:n]] + [[Z[n + i][n + j] + (i == j) for j in range(n)] for i in range(n)]
    rhs = [[-(Z[i][j] + (i == j)) for j in range(n)] for i in range(n)] + [[-Z[n + i][j] for j in range(n)] for i in range(n)]
    N = mul(T(lhs), lhs)
    P = T([solve(N, col, "no stabilising solution: check controllability") for col in T(mul(T(lhs), rhs))])
    res = add(add(add(mul(T(A), P), mul(P, A)), mul(mul(P, S), P), -1), Q)
    need(max(abs(v) for r in res for v in r) < 1e-6 * (1 + max(abs(v) for r in P for v in r)), "no stabilising solution")
    K = mul(mul(inv(R), T(B)), P)
    return max(abs(v) for r in K for v in r), {"K": K, "P": P}


k("state_space_lqr", C, "Continuous LQR gain", "A'P + PA - P B R^-1 B' P + Q = 0; K = R^-1 B' P",
  "L a -; L b -; L q -; L r -", "- (largest gain)", "lqr, riccati, optimal control, state feedback",
  lambda a, b, q, r: _lqr(a, b, q, r), {"a": [[0]], "b": [[1]], "q": [[1]], "r": [[1]]}, 1.0, "P = 1")


def _kalman(z, F, H, Q, R, x0, P0):
    n = len(x0)
    x, P = [[float(v)] for v in x0], P0
    states = []
    for meas in z:
        x, P = mul(F, x), add(mul(mul(F, P), T(F)), Q)
        S = add(mul(mul(H, P), T(H)), R)
        K = mul(mul(P, T(H)), inv(S))
        x = add(x, mul(K, add([[float(v)] for v in (meas if isinstance(meas, list) else [meas])], mul(H, x), -1)))
        P = mul(add([[float(i == j) for j in range(n)] for i in range(n)], mul(K, H), -1), P)
        states.append([r[0] for r in x])
    return states[-1][0], {"states": states, "covariance": P}


k("kalman_filter", C, "Linear Kalman filter over a measurement series", "predict x = Fx; update with gain K = P H'(H P H' + R)^-1",
  "L measurements -; L f -; L h -; L q -; L r -; L x0 -; L p0 -", "- (final first state)", "kalman, state estimation, sensor fusion, filtering",
  lambda measurements, f, h, q, r, x0, p0: _kalman(measurements, f, h, q, r, x0, p0),
  {"measurements": [10], "f": [[1]], "h": [[1]], "q": [[0]], "r": [[1]], "x0": [0], "p0": [[1]]}, 5.0, "gain 0.5")


def _biquad(kind, f0, fs, q):
    need(0 < f0 < fs / 2, "cutoff must be below half the sample rate")
    w = 2 * PI * f0 / fs
    a, c = math.sin(w) / (2 * q), math.cos(w)
    b = {0: [(1 - c) / 2, 1 - c, (1 - c) / 2], 1: [(1 + c) / 2, -(1 + c), (1 + c) / 2], 2: [a, 0, -a], 3: [1, -2 * c, 1]}
    need(kind in b, "type code: 0 low, 1 high, 2 band, 3 notch")
    a0 = 1 + a
    return b[kind][0] / a0, {"b": [v / a0 for v in b[kind]], "a": [1.0, -2 * c / a0, (1 - a) / a0]}


k("digital_filter_design", C, "Second-order IIR (biquad) filter coefficients", "RBJ cookbook; type 0 low-pass, 1 high-pass, 2 band-pass, 3 notch",
  "Z type_code -; P cutoff_hz Hz; P sample_hz Hz; P q - =0.7071068", "- (b0)", "biquad, iir filter, low pass digital, notch filter, coefficients",
  lambda type_code, cutoff_hz, sample_hz, q: _biquad(int(type_code), cutoff_hz, sample_hz, q),
  {"type_code": 0, "cutoff_hz": 250, "sample_hz": 1000, "q": 0.7071068}, 0.29289, "0.5/(1 + 0.7071)")


def _fk(L, th):
    x = y = a = 0.0
    for l, t in zip(L, th):
        a += t
        x += l * math.cos(a)
        y += l * math.sin(a)
    return x, y


def _jac(L, th):
    cum = [sum(th[:i + 1]) for i in range(len(th))]
    return [[-sum(L[j] * math.sin(cum[j]) for j in range(i, len(L))) for i in range(len(L))],
            [sum(L[j] * math.cos(cum[j]) for j in range(i, len(L))) for i in range(len(L))]]


def _jacobian(lengths, angles_deg):
    need(len(lengths) == len(angles_deg) >= 2, "one angle per link, two or more links")
    J = _jac(lengths, [math.radians(a) for a in angles_deg])
    JJ = mul(J, T(J))
    w = math.sqrt(max(0.0, JJ[0][0] * JJ[1][1] - JJ[0][1] * JJ[1][0]))
    return w, {"jacobian": J}


k("jacobian", C, "Planar arm Jacobian and manipulability", "J = d(x,y)/d(theta); w = sqrt(det J J')",
  "L lengths m; L angles_deg deg", "m2 (manipulability)", "jacobian matrix, manipulability, singularity, robot arm velocity",
  _jacobian, {"lengths": [1, 1], "angles_deg": [0, 90]}, 1.0, "L1 L2 sin 90")


def _ik(lengths, tx, ty, start_deg):
    th = [math.radians(a) for a in (start_deg or [30.0] * len(lengths))]
    need(len(th) == len(lengths), "one start angle per link")
    need(math.hypot(tx, ty) <= sum(lengths) + 1e-9, "target is out of reach")
    lam = 0.01 * sum(lengths)
    for it in range(1, 501):
        x, y = _fk(lengths, th)
        ex, ey = tx - x, ty - y
        err = math.hypot(ex, ey)
        if err < 1e-8:
            break
        J = _jac(lengths, th)
        d = mul(T(J), mul(inv(add(mul(J, T(J)), [[lam * lam, 0], [0, lam * lam]])), [[ex], [ey]]))
        th = [a + max(-0.3, min(0.3, v[0])) for a, v in zip(th, d)]
    need(err < 1e-5, "did not converge: try other start angles")
    return (0.0 if err < 1e-6 else err), {"angles_deg": [math.degrees(math.remainder(a, 2 * PI)) for a in th], "iterations": it}


k("ik_numeric", C, "Planar inverse kinematics (damped least squares)", "d theta = J'(JJ' + l^2 I)^-1 e",
  "L lengths m; A target_x m; A target_y m; L start_deg deg =[]", "m (position error)", "inverse kinematics, ik solver, reach target, damped least squares",
  lambda lengths, target_x, target_y, start_deg: _ik(lengths, target_x, target_y, start_deg),
  {"lengths": [1, 1], "target_x": 1, "target_y": 1}, 0.0, "reachable target", "one of several solutions; no joint limits or orientation")
k("trajectory_spline", C, "Quintic point-to-point trajectory", "s = 10u^3 - 15u^4 + 6u^5",
  "A start -; A end -; P duration_s s; Z time_s s", "- (position)", "quintic, trajectory, motion profile, minimum jerk, spline",
  lambda start, end, duration_s, time_s: (lambda u, d: (start + d * (10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5), {
      "velocity": d * (30 * u ** 2 - 60 * u ** 3 + 30 * u ** 4) / duration_s, "peak_velocity": 1.875 * d / duration_s,
      "peak_acceleration": 5.7735 * d / duration_s ** 2}))(min(1.0, time_s / duration_s), end - start),
  {"start": 0, "end": 10, "duration_s": 2, "time_s": 1}, 5.0, "midpoint")

k("adc_error_budget", EL, "ADC chain error: RSS and worst case", "quantisation 0.5 LSB plus other errors in LSB",
  "P bits -; P vref V; L errors_lsb LSB =[]", "V (RSS error)", "adc error, quantization, resolution, lsb, enob",
  lambda bits, vref, errors_lsb: (lambda lsb, e: (lsb * math.sqrt(sum(x * x for x in e)), {"lsb_v": lsb, "worst_case_v": lsb * sum(map(abs, e))}))(
      vref / 2 ** bits, [0.5] + [float(x) for x in errors_lsb]),
  {"bits": 10, "vref": 1.024}, 0.0005, "half of 1 mV")


def _mass(inlets, outlets):
    total_in = math.fsum(f for f, _ in inlets)
    comp_in = math.fsum(f * x for f, x in inlets)
    known = math.fsum(f for f, _ in outlets)
    comp_out = math.fsum(f * x for f, x in outlets)
    m = total_in - known
    need(m >= -1e-9, "outlets exceed inlets")
    return m, {"unknown_fraction": (comp_in - comp_out) / m if m > 0 else None}


k("mass_balance", PR, "Steady mass balance with one unknown outlet", "streams [flow, component fraction]",
  "L inlets -; L outlets -", "same as input flow", "material balance, stream balance, unknown outlet, composition",
  _mass, {"inlets": [[100, 0.4]], "outlets": [[60, 0.6]]}, 40.0, "100 - 60")
k("energy_balance", PR, "Mixing temperature of streams with heat added", "T = (sum m cp T + Q)/sum m cp",
  "L streams -; A heat_kw kW =0", "C", "heat balance, mixing streams, outlet temperature",
  lambda streams, heat_kw: (sum(m * cp * t for m, cp, t in streams) + heat_kw) / sum(m * cp for m, cp, _ in streams),
  {"streams": [[1, 4.18, 20], [1, 4.18, 60]]}, 40.0, "equal streams", "rows [kg/s, kJ/kgK, C]; no phase change")


def _flash(z, K):
    need(len(z) == len(K) and abs(sum(z) - 1) < 1e-3, "z must sum to 1, one K per component")
    f = lambda v: sum(zi * (ki - 1) / (1 + v * (ki - 1)) for zi, ki in zip(z, K))
    need(f(0) > 0, "below the bubble point: all liquid")
    need(f(1) < 0, "above the dew point: all vapour")
    v = root(f, 0.0, 1.0)
    x = [zi / (1 + v * (ki - 1)) for zi, ki in zip(z, K)]
    return v, {"x": x, "y": [ki * xi for ki, xi in zip(K, x)]}


k("flash_calculation", PR, "Isothermal flash (Rachford-Rice)", "sum z (K-1)/(1 + V(K-1)) = 0",
  "L z -; L k_values -", "- (vapour fraction)", "flash, rachford rice, vapour liquid equilibrium, vapor fraction",
  lambda z, k_values: _flash(z, k_values), {"z": [0.5, 0.5], "k_values": [2.0, 0.5]}, 0.5, "0.5/(1+V) = 0.25/(1-0.5V)")


def _mccabe(alpha, xd, xb, zf, r_factor, q):
    need(alpha > 1 and 0 < xb < zf < xd < 1, "need alpha > 1 and xb < zf < xd")
    yeq = lambda x: alpha * x / (1 + (alpha - 1) * x)
    if abs(q - 1) < 1e-9:
        xp = zf
    else:
        xp = root(lambda x: yeq(x) - (q / (q - 1) * x - zf / (q - 1)), 1e-12, 1 - 1e-12, "no feed pinch: check q")
    yp = yeq(xp)
    r_min = (xd - yp) / (yp - xp)
    R = r_factor * r_min
    m1, c1 = R / (R + 1), xd / (R + 1)
    xf = zf if abs(q - 1) < 1e-9 else (c1 + zf / (q - 1)) / (q / (q - 1) - m1)
    yf = m1 * xf + c1
    m2 = (yf - xb) / (xf - xb)
    y, n, feed = xd, 0, None
    while n < 500:
        x = y / (alpha - (alpha - 1) * y)
        n += 1
        if x <= xb:
            break
        if feed is None and x < xf:
            feed = n
        y = m1 * x + c1 if x >= xf else xb + m2 * (x - xb)
    nmin = math.log(xd / (1 - xd) * (1 - xb) / xb) / math.log(alpha)
    return n, {"feed_stage": feed, "r_min": r_min, "reflux": R, "n_min": nmin}


k("distillation_stages", PR, "Binary distillation stages (McCabe-Thiele, constant volatility)", "step between equilibrium curve and operating lines",
  "P alpha -; P x_distillate -; P x_bottoms -; P z_feed -; P reflux_over_min - =1.3; A q - =1", "stages incl. reboiler", "mccabe thiele, theoretical plates, reflux ratio, distillation column",
  lambda alpha, x_distillate, x_bottoms, z_feed, reflux_over_min, q: _mccabe(alpha, x_distillate, x_bottoms, z_feed, reflux_over_min, q),
  {"alpha": 2.5, "x_distillate": 0.95, "x_bottoms": 0.05, "z_feed": 0.5, "reflux_over_min": 100000}, 7.0, "near total reflux: Fenske 6.43, rounded up")
k("gas_mixture_properties", PR, "Ideal gas mixture molar mass, density and fractions", "M = sum y M; rho = pM/(RT)",
  "L components -; P pressure_pa Pa =101325; P temp_k K =288.15", "g/mol", "gas mixture, molecular weight, mole fraction, gas density",
  lambda components, pressure_pa, temp_k: (lambda M: (need(abs(sum(y for y, _ in components) - 1) < 1e-3, "mole fractions must sum to 1"),
      (M, {"density_kg_m3": pressure_pa * M / 1000 / (8.314462618 * temp_k), "mass_fractions": [y * m / M for y, m in components]}))[1])(sum(y * m for y, m in components)),
  {"components": [[0.5, 16], [0.5, 44]]}, 30.0, "(16+44)/2", "rows [mole fraction, molar mass]")
k("dosing_neutralisation", PR, "Reagent to neutralise a strong acid or base stream", "eq/h = |10^-pH - 10^(pH-14)| change x flow",
  "A ph_in -; A ph_target -; P flow_m3h m3/h; P equivalent_g g/eq; P purity_percent % =100", "kg/h", "neutralisation, neutralization, ph adjustment, acid dosing, caustic",
  lambda ph_in, ph_target, flow_m3h, equivalent_g, purity_percent: (lambda c: abs(c(ph_in) - c(ph_target)) * flow_m3h * 1000 * equivalent_g / 1000 / (purity_percent / 100))(
      lambda ph: 10 ** -ph - 10 ** (ph - 14)),
  {"ph_in": 2, "ph_target": 7, "flow_m3h": 10, "equivalent_g": 40}, 4.0, "0.01 eq/L x 10000 L x 40 g", "unbuffered strong acid/base only; buffered water needs a titration curve")
