"""Embedment of flexible retaining walls (sheet pile, soldier pile) in granular soil. Standard library only."""
from __future__ import annotations

import math

from ..core import I, R, calc, g6, need, nonneg, positive
from ..examples import Example, _add

_CAV = ("one uniform dry granular soil on both sides, level ground, no water pressure, cohesion or wall friction "
        "(unless ka and kp are supplied); apply EITHER a passive safety factor OR a depth increase unless the task asks for both")


def _inputs(*extra: I) -> list[I]:
    return [I("h", "num", "m", "retained height above the dredge (excavation) line"),
            I("phi_deg", "num", "degrees", "friction angle"), I("gamma", "num", "kN/m3", "unit weight"), *extra,
            I("surcharge", "num", "kPa", "uniform surcharge on the retained side", 0.0),
            I("fs_passive", "num", "-", "safety factor that divides Kp", 1.0),
            I("depth_factor", "num", "-", "increase applied to the theoretical embedment (1.2 to 1.4 is usual)", 1.2),
            I("ka", "num", "-", "active coefficient from the task (0 = Rankine)", 0.0),
            I("kp", "num", "-", "passive coefficient from the task (0 = Rankine)", 0.0)]


def _coefficients(h, phi_deg, gamma, surcharge, fs_passive, depth_factor, ka, kp):
    positive(h=h, gamma=gamma)
    nonneg(surcharge=surcharge, ka=ka, kp=kp)
    need(0 < phi_deg < 90, "phi_deg must be between 0 and 90")
    need(fs_passive >= 1 and depth_factor >= 1, "fs_passive and depth_factor must be >= 1")
    ka = ka or math.tan(math.radians(45 - phi_deg / 2)) ** 2
    kp = kp or math.tan(math.radians(45 + phi_deg / 2)) ** 2
    kpd = kp / fs_passive
    need(kpd > ka, "the factored passive coefficient does not exceed the active one: no embedment can balance")
    return ka, kpd


def _root(f, lo: float, hi: float) -> float:
    """Bisection for the sign change of f between lo and hi."""
    start = f(lo) > 0
    for _ in range(200):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if (f(mid) > 0) == start else (lo, mid)
    return (lo + hi) / 2


def _depth(f, h: float) -> float:
    """First embedment at which f (resisting minus driving) turns positive."""
    hi = h
    while f(hi) <= 0:
        hi *= 2
        need(hi < 1000 * h, "no practical embedment balances these pressures")
    return _root(f, 0.0, hi)


def _warn(fs_passive: float, depth_factor: float) -> list[str]:
    return (["both a passive safety factor and a depth increase are applied: confirm the task wants both"]
            if fs_passive > 1 and depth_factor > 1 else [])


@calc("cantilever_wall_embedment", "civil", "Cantilever sheet pile embedment in sand",
      "Required embedment and maximum moment of an unanchored (cantilever) wall by the simplified method.",
      "moments about the rotation point: Ka (g (H+D)^3/6 + q (H+D)^2/2) = (Kp/FS) g D^3/6; D_design = depth_factor x D",
      _inputs(), "m (design embedment)", "Simplified (Blum) method; USS Steel Sheet Piling Design Manual",
      "sheet pile or shoring wall with no anchor or strut", _CAV,
      ("sheet pile", "cantilever wall", "embedment", "shoring", "retaining wall", "excavation"))
def cantilever_wall_embedment(h, phi_deg, gamma, surcharge, fs_passive, depth_factor, ka, kp) -> dict:
    ka, kpd = _coefficients(h, phi_deg, gamma, surcharge, fs_passive, depth_factor, ka, kp)

    def moment(z):      # about the depth z below the dredge line, driving positive
        t = h + z
        return ka * (gamma * t ** 3 / 6 + surcharge * t ** 2 / 2) - kpd * gamma * z ** 3 / 6

    def shear(z):
        t = h + z
        return ka * (gamma * t ** 2 / 2 + surcharge * t) - kpd * gamma * z ** 2 / 2

    d0 = _depth(lambda z: -moment(z), h)
    zv = _root(shear, 0.0, d0)          # zero shear lies above the rotation point
    m_max = moment(zv)
    design = depth_factor * d0
    tr = [f"Ka = {g6(ka)}, factored Kp = {g6(kpd)}", f"theoretical D = {g6(d0)} m; design D = {g6(design)} m",
          f"zero shear {g6(zv)} m below the dredge line; M_max = {g6(m_max)} kN m/m"]
    return R(design, "m (design embedment)", tr, _warn(fs_passive, depth_factor), d_theoretical=d0, total_length=h + design,
             max_moment=m_max, zero_shear_depth=zv)


@calc("anchored_wall_embedment", "civil", "Anchored sheet pile embedment and anchor force in sand",
      "Embedment, anchor force and maximum moment of a singly anchored wall by the free earth support method.",
      "moments about the anchor: M_active = M_passive(Kp/FS); T = Pa - Pp; D_design = depth_factor x D",
      _inputs(I("anchor_depth", "num", "m", "anchor or tie depth below the top of the wall")),
      "m (design embedment)", "Free earth support method", "anchored bulkheads and singly tied or strutted walls",
      _CAV + "; no moment reduction (Rowe) is applied",
      ("sheet pile", "anchored wall", "anchor force", "tie rod", "free earth support", "embedment"))
def anchored_wall_embedment(h, phi_deg, gamma, anchor_depth, surcharge, fs_passive, depth_factor, ka, kp) -> dict:
    ka, kpd = _coefficients(h, phi_deg, gamma, surcharge, fs_passive, depth_factor, ka, kp)
    a = anchor_depth
    need(0 <= a < h, "anchor_depth must be between 0 and h")

    def balance(z):     # passive minus active moment about the anchor
        t = h + z
        active = ka * (gamma * t ** 2 / 2 * (2 * t / 3 - a) + surcharge * t * (t / 2 - a))
        return kpd * gamma * z ** 2 / 2 * (h + 2 * z / 3 - a) - active

    d0 = _depth(balance, h)
    t0 = h + d0
    force = ka * (gamma * t0 ** 2 / 2 + surcharge * t0) - kpd * gamma * d0 ** 2 / 2

    def pressure_sum(x):    # earth force above depth x, without the anchor
        return ka * (gamma * x ** 2 / 2 + surcharge * x) - kpd * gamma * max(x - h, 0.0) ** 2 / 2

    def moment(x):
        y = max(x - h, 0.0)
        return ka * (gamma * x ** 3 / 6 + surcharge * x ** 2 / 2) - kpd * gamma * y ** 3 / 6 - force * max(x - a, 0.0)

    z_net = ka * (gamma * h + surcharge) / (gamma * (kpd - ka))     # net pressure changes sign: earth force peaks
    need(pressure_sum(a) < force, "the anchor is too low: the force balance gives no span moment, check anchor_depth")
    xv = _root(lambda x: pressure_sum(x) - force, a, h + z_net)
    m_max = max(abs(moment(xv)), abs(moment(a)))
    design = depth_factor * d0
    tr = [f"Ka = {g6(ka)}, factored Kp = {g6(kpd)}", f"theoretical D = {g6(d0)} m; design D = {g6(design)} m",
          f"anchor force = {g6(force)} kN per m of wall (multiply by the anchor spacing)",
          f"zero shear {g6(xv)} m below the top; M_max = {g6(m_max)} kN m/m"]
    return R(design, "m (design embedment)", tr, _warn(fs_passive, depth_factor), d_theoretical=d0, anchor_force=force,
             total_length=h + design, max_moment=m_max, zero_shear_depth=xv)


_add(
    Example("cantilever_wall_embedment", "A cantilever sheet pile retains 3 m of dry sand, phi 30, unit weight 18.",
            {"h": 3, "phi_deg": 30, "gamma": 18}, 3.333075, "m (design embedment)",
            hand="Ka = 1/3, Kp = 3: (3 + D)^3 = 9 D^3, D = 3 / (9^(1/3) - 1) = 2.7776; x 1.2. Zero shear at 1.5 m, M = 60.75",
            watch="h is the height ABOVE the dredge line. The value is the increased design embedment, not the theoretical D.",
            outputs={"d_theoretical": 2.777563, "max_moment": 60.75}),
    Example("anchored_wall_embedment", "A 6 m wall in the same sand, tied 1 m below the top.",
            {"h": 6, "phi_deg": 30, "gamma": 18, "anchor_depth": 1}, 2.768259, "m (design embedment)",
            hand="solve (6+D)^2 (3 + 2D/3) = 9 D^2 (5 + 2D/3); T = 3 (6+D)^2 - 27 D^2",
            watch="anchor_force is per metre of wall: multiply by the tie spacing.",
            outputs={"anchor_force": 63.32682}),
)
