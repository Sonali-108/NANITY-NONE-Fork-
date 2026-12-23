# Coverage plan: what is in the code

Written with the change that added `tests/test_coverage_plan.py`. Library: 382 calculators (was 237).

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
- All 131 calculator names in sections 4 and 5 are present. Nine sit under a more specific name: `rc_crack_width_gergely_lutz`,
  `culvert_headwater_inlet`, `arc_flash_lee`, `contact_stress_spheres`, `planar_fk`, `gaussian_plume`,
  `first_order_reaction`, `activated_sludge` (for wastewater_reactor), `optical_loss_budget` (for link_budget).
- Gaps against engineeringbible's index, written independently (no code copied).

## Narrower than the name suggests

- `steam_properties`: saturation pressure (IF97) and approximate latent heat only; no enthalpy or entropy tables.
- `cooling_load`: steady component sum, not a radiant time series method.
- `pile_lateral`: long pile, uniform soil. `liquefaction_triggering`: Youd 2001 only.
- `interconnection_screen`: penetration screen only. `frame_fe_2d`: no shear panels or springs.
- `footing_structural_design`: demands only. `generator_step_load`: voltage dip only, not frequency.
- `resource_schedule` and `placement_search`: heuristics, not optimal. `route_3d`: grid-based, one route at a time.
- `rc_crack_width_gergely_lutz`, `arc_flash_lee`: older methods; check which the project requires.

## Not done

- engineeringbible items that need published tables or coefficient sets: hardness conversion, material properties,
  Holtrop-Mennen, B-series propeller, mooring line (MEG4), cargo securing.
- Other engineeringbible items without a dedicated calculator: CO2 fire system, drydock critical instant, alternative
  fuel tanks, fuel changeover, fuel LCV, SFOC correction, engine room ventilation, rotor sail, hull cleaning interval,
  optimal charter speed, passage plan, water temperature correction.
- Section 12 benchmark gaps beyond what overlaps the names above, and the section 9.2 outside libraries.
- Section 8 before/after task run.

## Before trusting a new calculator

Each has a worked example that runs as a test; that checks arithmetic against the formula as written. Separately, about
twenty were compared with engineeringbible on identical inputs and agreed where the method is the same (differences:
spherical against WGS84 rhumb line, earth radius, stepped against Gilliland distillation stages). The rest have not been
checked against an outside source, so spot-check any you rely on against the cited standard.
