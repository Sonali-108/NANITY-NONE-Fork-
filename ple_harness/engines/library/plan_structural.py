"""Coverage-plan names: structural, civil and geotechnical. Code factors and table values are inputs."""
import math

from ..core import need
from ._k import G, PI, k, root, solve

S, C = "structural", "civil"


def _frame(nodes, members, supports, loads):
    n = len(nodes)
    need(n >= 2 and members, "need nodes and members")
    K = [[0.0] * (3 * n) for _ in range(3 * n)]
    F = [0.0] * (3 * n)
    geo = []
    for i, j, ea, ei, w in ((m[0], m[1], float(m[2]), float(m[3]), float(m[4]) if len(m) > 4 else 0.0) for m in members):
        dx, dy = nodes[j][0] - nodes[i][0], nodes[j][1] - nodes[i][1]
        ln = math.hypot(dx, dy)
        need(ln > 0 and ea > 0 and ei > 0, "member length, EA and EI must be positive")
        c, s = dx / ln, dy / ln
        a, b, d = ea / ln, 12 * ei / ln ** 3, 6 * ei / ln ** 2
        kl = [[a, 0, 0, -a, 0, 0], [0, b, d, 0, -b, d], [0, d, 4 * ei / ln, 0, -d, 2 * ei / ln],
              [-a, 0, 0, a, 0, 0], [0, -b, -d, 0, b, -d], [0, d, 2 * ei / ln, 0, -d, 4 * ei / ln]]
        T = [[0.0] * 6 for _ in range(6)]
        for o in (0, 3):
            T[o][o], T[o][o + 1], T[o + 1][o], T[o + 1][o + 1], T[o + 2][o + 2] = c, s, -s, c, 1
        kg = [[sum(T[p][r] * kl[p][q] * T[q][t] for p in range(6) for q in range(6)) for t in range(6)] for r in range(6)]
        # uniform load w, acting along local -y: equivalent nodal loads
        fe = [0, -w * ln / 2, -w * ln ** 2 / 12, 0, -w * ln / 2, w * ln ** 2 / 12]
        dof = [3 * i, 3 * i + 1, 3 * i + 2, 3 * j, 3 * j + 1, 3 * j + 2]
        for p in range(6):
            F[dof[p]] += sum(T[q][p] * fe[q] for q in range(6))
            for q in range(6):
                K[dof[p]][dof[q]] += kg[p][q]
        geo.append((dof, T, kl, fe))
    for node, fx, fy, m in loads:
        F[3 * node] += fx
        F[3 * node + 1] += fy
        F[3 * node + 2] += m
    fixed = {3 * s[0] + d for s in supports for d in range(3) if s[1 + d]}
    free = [d for d in range(3 * n) if d not in fixed]
    u = [0.0] * (3 * n)
    for d, v in zip(free, solve([[K[r][c] for c in free] for r in free], [F[r] for r in free], "the frame is a mechanism")):
        u[d] = v
    ends = []
    for dof, T, kl, fe in geo:
        ul = [sum(T[p][q] * u[dof[q]] for q in range(6)) for p in range(6)]
        ends.append([sum(kl[p][q] * ul[q] for q in range(6)) - fe[p] for p in range(6)])
    reac = {str(d): sum(K[d][c] * u[c] for c in range(3 * n)) - F[d] for d in sorted(fixed)}
    return max(max(abs(e[2]), abs(e[5])) for e in ends), {"displacements": u, "member_end_forces": ends, "reactions_by_dof": reac}


k("frame_fe_2d", S, "Plane frame analysis", "direct stiffness, 3 dof per node; members [i, j, EA, EI, w]",
  "L nodes length; L members -; L supports -; L loads -", "force x length (max end moment)", "frame analysis, portal frame, stiffness method, 2d fem",
  _frame, {"nodes": [[0, 0], [2, 0]], "members": [[0, 1, 1000, 1000]], "supports": [[0, 1, 1, 1]], "loads": [[1, 0, -5, 0]]}, 10.0, "PL = 5 x 2")


def _ltb(fy_mpa, e_mpa, lb_mm, ry_mm, rts_mm, sx_mm3, zx_mm3, j_mm4, ho_mm, cb, c):
    mp = fy_mpa * zx_mm3 / 1e6
    lp = 1.76 * ry_mm * math.sqrt(e_mpa / fy_mpa)
    q = j_mm4 * c / (sx_mm3 * ho_mm)
    lr = 1.95 * rts_mm * e_mpa / (0.7 * fy_mpa) * math.sqrt(q + math.sqrt(q * q + 6.76 * (0.7 * fy_mpa / e_mpa) ** 2))
    if lb_mm <= lp:
        mn = mp
    elif lb_mm <= lr:
        mn = min(mp, cb * (mp - (mp - 0.7 * fy_mpa * sx_mm3 / 1e6) * (lb_mm - lp) / (lr - lp)))
    else:
        r = (lb_mm / rts_mm) ** 2
        mn = min(mp, cb * PI ** 2 * e_mpa / r * math.sqrt(1 + 0.078 * q * r) * sx_mm3 / 1e6)
    return mn, {"lp_mm": lp, "lr_mm": lr, "mp_knm": mp}


k("steel_ltb", S, "Lateral-torsional buckling strength of a compact I-beam", "AISC 360 F2: Mn for Lb against Lp and Lr",
  "P fy_mpa MPa; P e_mpa MPa; Z lb_mm mm; P ry_mm mm; P rts_mm mm; P sx_mm3 mm3; P zx_mm3 mm3; P j_mm4 mm4; P ho_mm mm; P cb - =1; P c - =1",
  "kN m (Mn)", "lateral torsional buckling, ltb, unbraced length, aisc beam", _ltb,
  {"fy_mpa": 345, "e_mpa": 200000, "lb_mm": 1000, "ry_mm": 40, "rts_mm": 48, "sx_mm3": 1e6, "zx_mm3": 1.1e6, "j_mm4": 4e5, "ho_mm": 400}, 379.5,
  "Lb < Lp = 1695, so Mp = 345 x 1.1", "compact sections; apply phi or omega yourself")


def _slab(mu, b, d, fc, fy, phi):
    a_term = 1 - 2 * mu * 1e6 / (phi * 0.85 * fc * b * d * d)
    need(a_term > 0, "section is too shallow for this moment")
    a = d * (1 - math.sqrt(a_term))
    As = 0.85 * fc * a * b / fy
    return As, {"a_mm": a}


k("rc_slab", S, "Required flexural steel in a slab strip", "Mu = phi As fy (d - a/2), a = As fy/(0.85 fc b)",
  "P mu_knm kN m; P b_mm mm; P d_mm mm; P fc_mpa MPa; P fy_mpa MPa; P phi - =0.9", "mm2", "slab reinforcement, one way slab, required steel area",
  lambda mu_knm, b_mm, d_mm, fc_mpa, fy_mpa, phi: _slab(mu_knm, b_mm, d_mm, fc_mpa, fy_mpa, phi),
  {"mu_knm": 36.0, "b_mm": 1000, "d_mm": 200, "fc_mpa": 30, "fy_mpa": 400, "phi": 1}, 458.23, "a = 200(1 - sqrt(0.929412)) = 7.188; As = 25500 a/400",
  "check minimum steel, spacing and tension-controlled strain separately")
k("rebar_development", S, "Tension development length (ACI 318-19 25.4.2.3 form)", "ld = fy psi_t psi_e/(c lambda sqrt(fc)) db, c = 2.1 or 1.7",
  "P db_mm mm; P fy_mpa MPa; P fc_mpa MPa; P divisor - =2.1; P psi_t - =1; P psi_e - =1; P psi_g - =1; P lam - =1", "mm",
  "development length, anchorage, lap splice, bond",
  lambda db_mm, fy_mpa, fc_mpa, divisor, psi_t, psi_e, psi_g, lam: max(300.0, fy_mpa * psi_t * psi_e * psi_g / (divisor * lam * math.sqrt(fc_mpa)) * db_mm),
  {"db_mm": 16, "fy_mpa": 420, "fc_mpa": 25}, 640.0, "420/(2.1 x 5) x 16", "divisor 2.1 for bars up to 19 mm, 1.7 above, with adequate spacing and cover")


def _weld_group(segments, px, py, x, y):
    L = Sx = Sy = 0.0
    for x1, y1, x2, y2 in segments:
        l = math.hypot(x2 - x1, y2 - y1)
        L, Sx, Sy = L + l, Sx + l * (x1 + x2) / 2, Sy + l * (y1 + y2) / 2
    need(L > 0, "welds have no length")
    cx, cy = Sx / L, Sy / L
    J = sum(math.hypot(x2 - x1, y2 - y1) * ((((x1 + x2) / 2 - cx) ** 2 + ((y1 + y2) / 2 - cy) ** 2) + ((x2 - x1) ** 2 + (y2 - y1) ** 2) / 12)
            for x1, y1, x2, y2 in segments)
    M = (x - cx) * py - (y - cy) * px
    q = max(math.hypot(px / L - M * (py_ - cy) / J, py / L + M * (px_ - cx) / J)
            for x1, y1, x2, y2 in segments for px_, py_ in ((x1, y1), (x2, y2)))
    return q, {"centroid": [cx, cy], "length": L, "polar_inertia": J, "moment": M}


k("weld_group", S, "Eccentrically loaded weld group (elastic vector method)", "q = P/L +/- M r/J; segments [x1,y1,x2,y2]",
  "L segments -; A px force; A py force; A x length; A y length", "force/length (peak)", "weld group, eccentric weld, weld line",
  _weld_group, {"segments": [[0, 0, 0, 10]], "px": 0, "py": 100, "x": 0, "y": 5}, 10.0, "no eccentricity: 100/10")


def _plate(pu, b, n, d, bf, fc, fy, phi_b, phi_c, a2_a1):
    fp = phi_c * 0.85 * fc * min(2.0, math.sqrt(a2_a1))
    need(pu * 1000 <= fp * b * n, "bearing stress exceeds the concrete capacity: enlarge the plate")
    m, nn = (n - 0.95 * d) / 2, (b - 0.8 * bf) / 2
    X = 4 * d * bf / (d + bf) ** 2 * pu * 1000 / (fp * b * n)
    lam = min(1.0, 2 * math.sqrt(X) / (1 + math.sqrt(1 - min(X, 1.0))))
    l = max(m, nn, lam * math.sqrt(d * bf) / 4)
    return l * math.sqrt(2 * pu * 1000 / (phi_b * fy * b * n)), {"m_mm": m, "n_mm": nn, "cantilever_mm": l, "bearing_mpa": pu * 1000 / (b * n)}


k("column_base_plate", S, "Base plate thickness for concentric compression (AISC DG1)", "t = l sqrt(2 Pu/(phi Fy B N))",
  "P pu_kn kN; P b_mm mm; P n_mm mm; P d_mm mm; P bf_mm mm; P fc_mpa MPa; P fy_mpa MPa; P phi_b - =0.9; P phi_c - =0.65; P a2_a1 - =1", "mm",
  "base plate, baseplate, column base, bearing plate",
  lambda pu_kn, b_mm, n_mm, d_mm, bf_mm, fc_mpa, fy_mpa, phi_b, phi_c, a2_a1: _plate(pu_kn, b_mm, n_mm, d_mm, bf_mm, fc_mpa, fy_mpa, phi_b, phi_c, a2_a1),
  {"pu_kn": 1000, "b_mm": 400, "n_mm": 500, "d_mm": 300, "bf_mm": 250, "fc_mpa": 30, "fy_mpa": 250}, 22.663, "m = 107.5 governs: 107.5 x sqrt(2e6/4.5e7)")
k("masonry_wall", S, "Allowable axial load on reinforced masonry (ASD)", "Pa = (0.25 f'm An + 0.65 Ast Fs) R, R by h/r",
  "P fm_mpa MPa; P an_mm2 mm2; P h_mm mm; P r_mm mm; Z ast_mm2 mm2 =0; Z fs_mpa MPa =0", "kN", "masonry, block wall, cmu, allowable axial",
  lambda fm_mpa, an_mm2, h_mm, r_mm, ast_mm2, fs_mpa: (0.25 * fm_mpa * an_mm2 + 0.65 * ast_mm2 * fs_mpa)
      * (1 - (h_mm / (140 * r_mm)) ** 2 if h_mm / r_mm <= 99 else (70 * r_mm / h_mm) ** 2) / 1000,
  {"fm_mpa": 10, "an_mm2": 100000, "h_mm": 2800, "r_mm": 40}, 187.5, "250 kN x (1 - 0.25)", "TMS 402 ASD form")
k("timber_member", S, "Timber column stability factor and capacity (NDS)", "Cp = (1+r)/2c - sqrt(((1+r)/2c)^2 - r/c), r = FcE/Fc*",
  "P fc_star_mpa MPa; P emin_mpa MPa; P le_mm mm; P d_mm mm; P area_mm2 mm2; P c - =0.8", "kN", "timber column, wood member, column stability factor, lumber",
  lambda fc_star_mpa, emin_mpa, le_mm, d_mm, area_mm2, c: (lambda r: (lambda cp: (cp * fc_star_mpa * area_mm2 / 1000, {"cp": cp, "slenderness": le_mm / d_mm}))(
      (1 + r) / (2 * c) - math.sqrt(((1 + r) / (2 * c)) ** 2 - r / c)))(0.822 * emin_mpa / (le_mm / d_mm) ** 2 / fc_star_mpa),
  {"fc_star_mpa": 8.22, "emin_mpa": 4000, "le_mm": 2000, "d_mm": 100, "area_mm2": 10000}, 56.80, "r = 1: Cp = 1.25 - sqrt(0.3125) = 0.691; x 82.2 kN")


def _jacobi(a):
    n = len(a)
    a = [r[:] for r in a]
    v = [[float(i == j) for j in range(n)] for i in range(n)]
    for _ in range(100 * n * n):
        p, q = max(((i, j) for i in range(n) for j in range(i + 1, n)), key=lambda t: abs(a[t[0]][t[1]]), default=(0, 0))
        if p == q or abs(a[p][q]) < 1e-12 * max(abs(a[i][i]) for i in range(n)):
            break
        th = 0.5 * math.atan2(2 * a[p][q], a[q][q] - a[p][p])
        c, s = math.cos(th), math.sin(th)
        for m in (a, v):
            for r in m:
                r[p], r[q] = c * r[p] - s * r[q], s * r[p] + c * r[q]
        a[p], a[q] = [c * x - s * y for x, y in zip(a[p], a[q])], [s * x + c * y for x, y in zip(a[p], a[q])]
    return [a[i][i] for i in range(n)], [list(c) for c in zip(*v)]


def _modal(masses, stiffness):
    n = len(masses)
    need(n > 0 and len(stiffness) == n and min(masses) > 0, "one positive mass per degree of freedom")
    vals, vecs = _jacobi([[stiffness[i][j] / math.sqrt(masses[i] * masses[j]) for j in range(n)] for i in range(n)])
    modes = sorted(zip(vals, vecs))
    need(modes[0][0] > 0, "stiffness matrix is not positive definite")
    shapes, part = [], []
    for _, vec in modes:
        phi = [x / math.sqrt(m) for x, m in zip(vec, masses)]
        L = sum(m * p for m, p in zip(masses, phi))
        part.append(L * L / sum(masses))
        big = max(phi, key=abs)
        shapes.append([p / big for p in phi])
    freqs = [math.sqrt(l) / (2 * PI) for l, _ in modes]
    return freqs[0], {"frequencies_hz": freqs, "mode_shapes": shapes, "mass_participation": part}


k("modal_mdof", S, "Natural modes of a multi-degree-of-freedom system", "K phi = w^2 M phi",
  "L masses kg; L stiffness N/m", "Hz (first mode)", "modal analysis, mode shapes, eigenvalue, mdof, mass participation",
  _modal, {"masses": [1, 1], "stiffness": [[2, -1], [-1, 2]]}, 0.159155, "w^2 = 1 and 3")


def _plate_bending(q, a, b, t, e, nu):
    D = e * t ** 3 / (12 * (1 - nu * nu))
    w = mx = 0.0
    for m in range(1, 60, 2):
        for n in range(1, 60, 2):
            sign = (-1) ** ((m - 1) // 2 + (n - 1) // 2)
            c = 16 * q / (PI ** 6 * D * m * n * ((m / a) ** 2 + (n / b) ** 2) ** 2) * sign
            w += c
            mx += c * D * PI ** 2 * ((m / a) ** 2 + nu * (n / b) ** 2)
    return w, {"mx_centre": mx}


k("plate_bending", S, "Simply supported rectangular plate under uniform load", "Navier double series",
  "P q Pa; P a m; P b m; P t m; P e Pa; Z nu - =0.3", "m (centre deflection)", "plate deflection, navier, thin plate",
  _plate_bending, {"q": 1000, "a": 1, "b": 1, "t": 0.01, "e": 2.1e11, "nu": 0.3}, 2.1126e-4, "0.004062 q a^4/D, D = 19231")
k("footing_structural_design", S, "Footing shear and flexure demands (concentric column)", "qu = P/(BL); one-way at d, punching at d/2, M at column face",
  "P pu_kn kN; P b_m m; P l_m m; P col_m m; P d_m m", "kN m (flexure demand)", "footing design, punching demand, one way shear, footing reinforcement",
  lambda pu_kn, b_m, l_m, col_m, d_m: (lambda q, c: (q * b_m * c * c / 2, {"qu_kpa": q, "one_way_kn": q * b_m * max(0.0, c - d_m),
      "punching_kn": pu_kn - q * (col_m + d_m) ** 2, "punching_perimeter_m": 4 * (col_m + d_m)}))(pu_kn / (b_m * l_m), (l_m - col_m) / 2),
  {"pu_kn": 900, "b_m": 3, "l_m": 3, "col_m": 0.4, "d_m": 0.5}, 253.5, "q = 100, arm 1.3: 100 x 3 x 1.69/2", "factored loads; compare with capacities from rc_shear and rc_punching_shear")
k("retaining_wall_design", S, "Cantilever wall stability (Rankine, level backfill)", "FS overturning and sliding, base pressure and eccentricity",
  "P h_m m; P base_m m; Z toe_m m; P stem_m m; P slab_m m; P gamma kN/m3; P phi_deg deg; Z q_kpa kPa =0; P gamma_c kN/m3 =24; P mu - =0.5",
  "- (FS overturning)", "retaining wall, cantilever wall, overturning, sliding, stem heel toe",
  lambda h_m, base_m, toe_m, stem_m, slab_m, gamma, phi_deg, q_kpa, gamma_c, mu: _wall(h_m, base_m, toe_m, stem_m, slab_m, gamma, phi_deg, q_kpa, gamma_c, mu),
  {"h_m": 4, "base_m": 3, "toe_m": 0.5, "stem_m": 0.4, "slab_m": 0.4, "gamma": 18, "phi_deg": 30}, 5.199,
  "Mr = 24.19 + 43.2 + 265.36 = 332.75; Mo = 64", "no passive resistance or water; bearing check against soil capacity is separate")


def _wall(h, B, toe, stem, slab, g, phi, q, gc, mu):
    heel = B - toe - stem
    need(heel >= 0 and h > slab, "check the dimensions")
    ka = math.tan(math.radians(45 - phi / 2)) ** 2
    pa_s, pa_q = ka * g * h * h / 2, ka * q * h
    Mo = pa_s * h / 3 + pa_q * h / 2
    loads = [(gc * stem * (h - slab), toe + stem / 2), (gc * B * slab, B / 2), (g * heel * (h - slab), B - heel / 2), (q * heel, B - heel / 2)]
    W = sum(w for w, _ in loads)
    Mr = sum(w * x for w, x in loads)
    x = (Mr - Mo) / W
    e = B / 2 - x
    need(0 < x < B, "resultant falls outside the base: the wall overturns")
    qmax = W / B * (1 + 6 * abs(e) / B) if abs(e) <= B / 6 else 2 * W / (3 * min(x, B - x))
    return Mr / Mo, {"fs_sliding": mu * W / (pa_s + pa_q), "eccentricity_m": e, "q_max_kpa": qmax}


def _aashto(w18, zr, so, dpsi, mr_psi):
    f = lambda sn: (zr * so + 9.36 * math.log10(sn + 1) - 0.2 + math.log10(dpsi / 2.7) / (0.4 + 1094 / (sn + 1) ** 5.19)
                    + 2.32 * math.log10(mr_psi) - 8.07 - math.log10(w18))
    return root(f, 0.1, 20.0)


def _rigid_pave(w18, zr, so, dpsi, sc, cd, j, ec, kk, pt):
    def f(d):
        inner = d ** 0.75 - 18.42 / (ec / kk) ** 0.25
        return (zr * so + 7.35 * math.log10(d + 1) - 0.06 + math.log10(dpsi / 3.0) / (1 + 1.624e7 / (d + 1) ** 8.46)
                + (4.22 - 0.32 * pt) * math.log10(sc * cd * (d ** 0.75 - 1.132) / (215.63 * j * inner)) - math.log10(w18))
    return root(f, 5.0, 30.0)


k("pavement_flexible", C, "Flexible pavement structural number (AASHTO 1993)", "solve the AASHTO 93 design equation for SN",
  "P w18 ESAL; A zr -; P so -; P dpsi -; P mr_psi psi", "- (SN)", "pavement design, structural number, asphalt pavement, aashto, esal",
  _aashto, {"w18": 5e6, "zr": -1.645, "so": 0.45, "dpsi": 1.9, "mr_psi": 5000}, 5.2425, "substituting SN 5.2425 into the AASHTO equation gives log W18 = 6.699")
k("pavement_rigid", C, "Rigid pavement slab thickness (AASHTO 1993)", "solve the AASHTO 93 rigid design equation for D",
  "P w18 ESAL; A zr -; P so -; P dpsi -; P sc psi; P cd -; P j -; P ec psi; P kk pci; P pt - =2.5", "in", "concrete pavement, rigid pavement, slab thickness",
  _rigid_pave, {"w18": 5.1e6, "zr": -1.645, "so": 0.29, "dpsi": 1.7, "sc": 650, "cd": 1.0, "j": 3.2, "ec": 5e6, "kk": 72, "pt": 2.8}, 9.7105,
  "substituting D 9.7105 into the AASHTO equation gives log W18 = 6.7076")


def _gvf(y1, y2, q, b, z, n, s0, steps):
    def state(y):
        a, p = y * (b + z * y), b + 2 * y * math.sqrt(1 + z * z)
        v = q / a
        return y + v * v / (2 * G), (n * v / (a / p) ** (2 / 3)) ** 2
    x, prof = 0.0, [[0.0, y1]]
    for i in range(1, int(steps) + 1):
        ya, yb = y1 + (y2 - y1) * (i - 1) / int(steps), y1 + (y2 - y1) * i / int(steps)
        (e1, s1), (e2, s2) = state(ya), state(yb)
        net = s0 - (s1 + s2) / 2
        need(abs(net) > 1e-12, "depth is at normal depth: distance is unbounded")
        x += (e2 - e1) / net
        prof.append([x, yb])
    return abs(x), {"signed_distance_m": x, "profile": prof}


k("gradually_varied_flow", C, "Water surface profile by the direct step method", "dx = (E2 - E1)/(S0 - Sf), metric Manning",
  "P y1_m m; P y2_m m; P q_m3s m3/s; P b_m m; Z z - =0; P n -; A s0 -; P steps - =100", "m (distance)", "backwater, drawdown, gvf, direct step, water surface profile",
  lambda y1_m, y2_m, q_m3s, b_m, z, n, s0, steps: _gvf(y1_m, y2_m, q_m3s, b_m, z, n, s0, steps),
  {"y1_m": 2.0, "y2_m": 2.1, "q_m3s": 0.001, "b_m": 10, "n": 0.013, "s0": 0.001}, 100.0, "still water: 0.1 m rise over 0.001 slope")


def _cross(pipes, loops, exponent):
    Q = [float(p[1]) for p in pipes]
    r = [float(p[0]) for p in pipes]
    for _ in range(500):
        worst = 0.0
        for loop in loops:
            h = sum((1 if i > 0 else -1) * r[abs(i) - 1] * Q[abs(i) - 1] * abs(Q[abs(i) - 1]) ** (exponent - 1) for i in loop)
            d = sum(exponent * r[abs(i) - 1] * abs(Q[abs(i) - 1]) ** (exponent - 1) for i in loop)
            need(d > 0, "a loop has no flow to start from")
            dq = -h / d
            for i in loop:
                Q[abs(i) - 1] += dq if i > 0 else -dq
            worst = max(worst, abs(dq))
        if worst < 1e-10:
            return max(map(abs, Q)), {"flows": Q}
    raise ValueError("did not converge")


k("pipe_network_looped", C, "Looped pipe network flows (Hardy Cross)", "pipes [r, initial Q]; loops of signed 1-based pipe numbers; h = r Q^n",
  "L pipes -; L loops -; P exponent - =2", "same as input flow (largest)", "hardy cross, ring main, looped network, water distribution",
  _cross, {"pipes": [[1, 8], [1, 2]], "loops": [[1, -2]]}, 5.0, "equal pipes split 10 evenly")
k("spt_cpt_correlation", C, "SPT correction and common correlations", "N60 = N Ce Cb Cr Cs; (N1)60 = N60 sqrt(pa/sv'); phi by Hatanaka-Uchida",
  "Z n_field blows; P energy_ratio % =60; P cb - =1; P cr - =1; P cs - =1; P sigma_v_eff kPa", "blows ((N1)60)", "spt, n value, n60, overburden correction, cpt",
  lambda n_field, energy_ratio, cb, cr, cs, sigma_v_eff: (lambda n60: (lambda n1: (n1, {"n60": n60, "phi_deg": math.sqrt(20 * n1) + 20}))(
      min(1.7, math.sqrt(100 / sigma_v_eff)) * n60))(n_field * energy_ratio / 60 * cb * cr * cs),
  {"n_field": 20, "sigma_v_eff": 100}, 20.0, "all factors 1")


def _liq(n160cs, amax_g, sv, sve, depth, msf, ks):
    need(n160cs < 30, "(N1)60cs of 30 or more is treated as non-liquefiable")
    crr = 1 / (34 - n160cs) + n160cs / 135 + 50 / (10 * n160cs + 45) ** 2 - 1 / 200
    rd = 1 - 0.00765 * depth if depth <= 9.15 else 1.174 - 0.0267 * depth
    csr = 0.65 * amax_g * sv / sve * rd
    return crr * msf * ks / csr, {"crr75": crr, "csr": csr, "rd": rd}


k("liquefaction_triggering", C, "Liquefaction triggering factor of safety (Youd et al. 2001)", "FS = CRR7.5 MSF Ks / CSR",
  "Z n160cs blows; P amax_g g; P sigma_v kPa; P sigma_v_eff kPa; P depth_m m; P msf - =1; P ks - =1", "- (FS)", "liquefaction, cyclic stress ratio, seismic sand",
  lambda n160cs, amax_g, sigma_v, sigma_v_eff, depth_m, msf, ks: _liq(n160cs, amax_g, sigma_v, sigma_v_eff, depth_m, msf, ks),
  {"n160cs": 14, "amax_g": 0.2, "sigma_v": 100, "sigma_v_eff": 100, "depth_m": 0.001}, 1.1551, "CRR = 0.05 + 0.10370 + 0.00146 - 0.005 = 0.15017; CSR = 0.13",
  "depth under 23 m")
k("pile_lateral", C, "Long pile under lateral head load (beam on elastic foundation)", "beta = (k/4EI)^0.25; y0 = 2H beta/k; Mmax = 0.3224 H/beta",
  "P h_n N; P k_n_m2 N/m2; P ei_n_m2 N m2; P length_m m", "m (head deflection)", "lateral pile, laterally loaded, subgrade reaction, hetenyi",
  lambda h_n, k_n_m2, ei_n_m2, length_m: (lambda b: (need(b * length_m >= 2.5, "pile is not long (beta L < 2.5): use a rigid or numerical method"),
      (2 * h_n * b / k_n_m2, {"beta_per_m": b, "max_moment_nm": 0.3224 * h_n / b}))[1])((k_n_m2 / (4 * ei_n_m2)) ** 0.25),
  {"h_n": 1000, "k_n_m2": 4e6, "ei_n_m2": 1e6, "length_m": 10}, 5e-4, "beta = 1: 2000/4e6", "free head, uniform soil stiffness")


def _bishop(slices, c, phi):
    t = math.tan(math.radians(phi))
    drive = sum(w * math.sin(math.radians(a)) for w, a, _, _ in slices)
    need(drive > 0, "no driving moment: check the sign of the base angles")
    fs = 1.0
    for _ in range(200):
        res = 0.0
        for w, a, b, u in slices:
            al = math.radians(a)
            m = math.cos(al) + math.sin(al) * t / fs
            need(m > 0.2, "slice base angle is too steep for Bishop's method")
            res += (c * b + (w - u * b) * t) / m
        new = res / drive
        if abs(new - fs) < 1e-8:
            return new, {"driving": drive}
        fs = new
    raise ValueError("did not converge")


k("slope_stability_slices", C, "Slope factor of safety by Bishop's simplified method", "slices [weight, base angle deg, width, pore pressure]",
  "L slices -; Z c kPa; Z phi_deg deg", "- (FS)", "bishop, method of slices, slip circle, slope stability",
  lambda slices, c, phi_deg: _bishop(slices, c, phi_deg), {"slices": [[100, 30, 2, 0]], "c": 25, "phi_deg": 0}, 1.1547, "25 x 2/cos30 = 57.735; /50",
  "one trial surface only: search surfaces separately")
k("traffic_capacity", C, "Signalised lane group capacity and delay (Webster)", "c = s g/C; d = C(1-g/C)^2/(2(1-x g/C)) + x^2/(2q(1-x)) - 0.65 (C/q^2)^(1/3) x^(2+5g/C)",
  "P demand_vph veh/h; P saturation_vph veh/h; P green_s s; P cycle_s s", "s/veh (delay)", "signal delay, webster, intersection capacity, level of service",
  lambda demand_vph, saturation_vph, green_s, cycle_s: (lambda lam, q: (lambda cap: (lambda x: (need(x < 1, "demand is at or over capacity"),
      (cycle_s * (1 - lam) ** 2 / (2 * (1 - lam * x)) + x * x / (2 * q * (1 - x)) - 0.65 * (cycle_s / q ** 2) ** (1 / 3) * x ** (2 + 5 * lam), {"capacity_vph": cap, "vc_ratio": x}))[1])(
      demand_vph / cap))(saturation_vph * lam))(green_s / cycle_s, demand_vph / 3600),
  {"demand_vph": 450, "saturation_vph": 1800, "green_s": 30, "cycle_s": 60}, 11.550, "10 + 2.0 - 0.45")
k("inlet_spacing", C, "Gutter spread and inlet spacing (HEC-22)", "Qa = 0.376/n Sx^(5/3) S^0.5 T^(8/3); spacing = E Qa/(C i W)",
  "P n -; P sx -; P s_long -; P spread_m m; P c -; P i_mm_h mm/h; P drain_width_m m; P efficiency - =1", "m", "gutter spread, inlet spacing, road drainage, kerb inlet",
  lambda n, sx, s_long, spread_m, c, i_mm_h, drain_width_m, efficiency: (lambda q: (efficiency * q / (c * i_mm_h / 3.6e6 * drain_width_m), {"gutter_flow_m3s": q}))(
      0.376 / n * sx ** (5 / 3) * s_long ** 0.5 * spread_m ** (8 / 3)),
  {"n": 0.016, "sx": 0.02, "s_long": 0.01, "spread_m": 2, "c": 0.9, "i_mm_h": 100, "drain_width_m": 10}, 87.97, "Q = 23.5 x 0.001474 x 0.1 x 6.3496 = 0.021993; /0.00025",
  "uniform spacing on grade after the first inlet; efficiency = intercepted share")
