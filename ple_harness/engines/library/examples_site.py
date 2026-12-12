"""Worked examples for the simulation, geotechnical and site calculators. Expected values are hand-worked."""
from __future__ import annotations

from ..examples import Example, _add

_add(
    Example("grid_convergence_index", "Three meshes with refinement ratio 2 give 1.00 (fine), 1.04 and 1.20 (coarse).",
            {"f_fine": 1.00, "f_medium": 1.04, "f_coarse": 1.20, "r": 2.0}, 1.666667, "%",
            outputs={"observed_order": 2.0, "f_extrapolated": 0.986667},
            hand="p = ln(0.16/0.04)/ln 2 = 2; f_ext = 1.00 + (1.00 - 1.04)/3 = 0.98667; GCI = 1.25 x 0.04 / 3",
            watch="Fine, medium, coarse must be one constant refinement ratio apart. A non-monotone set has no observed order."),
    Example("frost_depth_stefan", "Design freezing index 1000 F-days, frozen conductivity 1.5 W/mK, dry density 1700 kg/m3, 15 % moisture.",
            {"freezing_index": 1000, "units": "F", "k_w_mk": 1.5, "gamma_d": 1700, "w_pct": 15}, 1.300283, "m",
            outputs={"depth_in": 51.19225},
            hand="I = 555.56 C-days; L = 334000 x 1700 x 0.15 = 8.517e7 J/m3; X = sqrt(2 x 1.5 x 555.56 x 86400 / 8.517e7)",
            watch="Degree-days are converted from F by 5/9. The footing bearing elevation is the frost depth plus any cover the "
                  "task requires; the task's own frost procedure governs over this closed form."),
    Example("aggregate_pier_composite", "0.6 m piers at 1.8 m square spacing, stress concentration ratio 5, 200 kPa applied, soil modulus 10 000 kPa.",
            {"d_pier_m": 0.6, "spacing_m": 1.8, "n_ratio": 5, "sigma_kpa": 200, "e_soil_kpa": 10000}, 0.08726646, "-",
            outputs={"stress_soil_kpa": 148.2507, "stress_pier_kpa": 741.2537, "composite_modulus_kpa": 13490.66},
            hand="Ar = 0.28274/3.24 = 0.087266; 1 + Ar x 4 = 1.34907; soil 200/1.34907 = 148.25; pier 5 x 148.25 = 741.25",
            watch="Replacement ratio uses the TRIBUTARY area of the pattern (triangular is 0.866 s2). Check Ar, n, the top-of-pier "
                  "stress and the modulus against the bounds and the definition in the task's manual."),
    Example("compaction_test_summary", "Three slab-fill tests against MDD 1.95 g/cm3, optimum 10 %, minimum 95 %, moisture within 2 points.",
            {"tests": [["T1", 1.85, 11.0], ["T2", 1.93, 10.0], ["T3", 1.90, 13.5]], "mdd": 1.95, "w_opt": 10.0}, 2.0, "failing tests",
            outputs={"min_rc": 94.8718},
            hand="T1 1.85/1.95 = 94.87 % (low); T2 98.97 % pass; T3 97.44 % but 3.5 points wet (fails the window)",
            watch="The reference MDD must come from the Proctor of the fill actually tested (record which sample), in the same "
                  "units as the field density. A passing number from a wrong or unrecorded reference is not acceptance."),
    Example("noise_point_sources", "One 100 dB source at 2 m height, receiver 100 m away at 1.5 m.",
            {"sources": [[0, 0, 2, 100]], "receiver": [100, 0, 1.5]}, 48.99989, "dB",
            hand="d = 100.00125 m; 100 - 20 log10(100.00125) - 11",
            watch="Lw is a sound POWER level. Sources are summed on an energy basis (two equal sources add 3.01 dB)."),
    Example("noise_point_sources", "The same source behind a 5 m berm that blocks the line of sight.",
            {"sources": [[0, 0, 2, 100]], "receiver": [100, 0, 1.5],
             "blockers": [{"id": "B", "polygon": [[40, -5], [50, -5], [50, 5], [40, 5]], "height": 5}]}, 38.99989, "dB",
            hand="the ray is at about 1.8 m where it crosses the berm (< 5 m): blocked, 48.99989 - 10",
            watch="Blocking is a 3D test: a ray that passes above the berm height is not blocked. A source inside a building footprint "
                  "must name that building as its own_blocker_id."),
    Example("shortest_path_obstacles", "A road from (0,0) to (10,0) must go around a 2 x 2 wetland centred on (5,0).",
            {"start": [0, 0], "goal": [10, 0], "obstacles": [[[4, -1], [6, -1], [6, 1], [4, 1]]]}, 10.246211, "m",
            hand="(0,0) -> (4,1) -> (6,1) -> (10,0): 2 sqrt(17) + 2",
            watch="Buffers must be added to the polygons first (inflate the wetland by the required buffer). Cables that may cross "
                  "a wetland are not routed with this: they are straight lines."),
    Example("euclidean_mst", "Four facilities at (0,0), (3,0), (3,4) and (10,4).", {"points": [[0, 0], [3, 0], [3, 4], [10, 4]]}, 14.0, "m",
            hand="3 + 4 + 7", watch="This is a spanning tree between the points; a Steiner tree with extra junctions can be shorter."),
)
