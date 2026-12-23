"""Synonyms, abbreviations and quantity names for calculators declared before aliases existed."""
from .core import REGISTRY

ALIASES = {
    "voltage_drop_resistive": "vd", "voltage_drop_impedance": "vd", "wind_velocity_pressure": "qz",
    "wind_kz": "kz exposure coefficient", "peak_hour_factor": "phf", "bearing_l10_life": "l10",
    "npsh_available": "npsha suction head", "unit_convert": "conversion", "critical_path": "cpm float",
    "life_cycle_cost": "lcc lcca", "seismic_cs": "base shear coefficient", "heskestad_flame_height": "flame",
}
for _name, _words in ALIASES.items():
    if _name in REGISTRY:
        REGISTRY[_name].aliases = tuple(REGISTRY[_name].aliases) + tuple(_words.split())
