# Coverage plan: what is in the code

Written with the change that added `tests/test_coverage_plan.py`. Library: 307 calculators (was 237).

## Done

- Basis kinds (section 2): `basis_kind` / `basis_report` in `compare.py`, logged by `entry.py`.
- Engine log (section 2): searches, calls, trials and chains; set `PLE_ENGINE_LOG=<file>` for JSON lines.
- Search (section 3): conservative typo correction, coverage threshold, unmatched words, aliases, `discipline: query`,
  `unit:X`, `a; b` batch. Ranking is still field-weighted word rarity with a length penalty on long text, not BM25.
  `python scripts/search_eval.py` runs the test set. It was tuned against that set, so its score is not a measure of
  accuracy on unseen queries.
- `engine_chain` (section 10): only the 14 calculators declared in `engines/chain.py`. Results are not passed
  between steps by reference.
- `engine_try` (section 11).
- Of section 5 and section 4 names, 56 of 131 are present. These are narrower than the plan's name:
  - `rc_crack_width` as `rc_crack_width_gergely_lutz`
  - `culvert_headwater` as `culvert_headwater_inlet`
  - `arc_flash` as `arc_flash_lee`
  - `contact_stress` as `contact_stress_spheres`
  - `fk_chain` as `planar_fk`
  - `gaussian_dispersion` as `gaussian_plume`
  - `reaction_kinetics` as `first_order_reaction`
  - `wastewater_reactor` as `activated_sludge`
  - `link_budget` as `optical_loss_budget`

## Not done

- `frame_fe_2d`
- `cable_ampacity_thermal`
- `generator_step_load`
- `interconnection_screen`
- `storm_hgl`
- `riprap_apron`
- `resource_schedule`
- `scaffold_check`
- `route_3d`
- `network_coverage`
- `placement_search`
- `symbol_census`
- `photometric_grid`
- `steel_ltb`
- `rc_slab`
- `rebar_development`
- `weld_group`
- `column_base_plate`
- `masonry_wall`
- `timber_member`
- `modal_mdof`
- `plate_bending`
- `footing_structural_design`
- `retaining_wall_design`
- `pavement_flexible`
- `pavement_rigid`
- `gradually_varied_flow`
- `pipe_network_looped`
- `spt_cpt_correlation`
- `liquefaction_triggering`
- `pile_lateral`
- `slope_stability_slices`
- `traffic_capacity`
- `inlet_spacing`
- `protection_coordination`
- `battery_discharge_sizing`
- `grounding_grid_step_touch`
- `load_flow`
- `lightning_risk`
- `capacitor_bank`
- `ct_sizing`
- `cable_sheath_voltage`
- `cooling_load`
- `heating_load`
- `duct_network`
- `fan_operating_point`
- `refrigeration_cycle`
- `steam_properties`
- `relief_valve_sizing`
- `pipe_support_span`
- `pipe_thermal_stress`
- `compressible_flow`
- `sprinkler_hydraulics`
- `egress_time`
- `smoke_layer_filling`
- `fire_water_supply`
- `gear_rating`
- `bolted_joint_stiffness`
- `bode_margins`
- `state_space_lqr`
- `kalman_filter`
- `digital_filter_design`
- `ik_numeric`
- `jacobian`
- `trajectory_spline`
- `adc_error_budget`
- `mass_balance`
- `energy_balance`
- `flash_calculation`
- `distillation_stages`
- `gas_mixture_properties`
- `dosing_neutralisation`
- `carbon_footprint`
- `crane_lift_check`
- `schedule_risk`

Also not started: the section 9 ports from engineeringbible, the section 9.2 libraries, the section 12 benchmark gaps
(only a few, such as `upv_star`, coastal waves and acoustics, are in), and the section 8 before/after task run.
No third-party code was copied.

## Before trusting a new calculator

Each new one has a worked example that was computed by hand and runs as a test. That checks the arithmetic against the
formula as written, not the choice of formula or constants against the cited standard. Spot-check any you rely on.
