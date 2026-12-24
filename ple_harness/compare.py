"""Compare the engine division's tables with the RAW division's: inputs first, then results.

Code does this, not a model. It reports differences and never picks a winner.

Pairing rows (who judges "similar"?): code first, in three passes, cheapest and most consistent first.
  1. the same normalised quantity name
  2. the same source file and location (inputs only: two names for the same cell of the same file)
  3. the best unique word overlap (Jaccard) at or above NAME_SIMILARITY
Rows still unpaired are listed as `unmatched`; only those are left for RAW to judge in the repair step.

Names are compared without their parenthetical notes ("(ASCE 7-22 26.8)"), and a name that is a part of exactly one
other name ("Kzt" / "topographic factor Kzt") is paired with it, last, when the units are compatible.

Values: a number written inside text ("28.74 psf") is read as a number with a unit. Counts (whole numbers with no unit,
or a counting unit) must match exactly: a tolerance would hide 166 against 167. RAW's value is converted into the engine's unit (pint, with the engines' fallback table) and the two
agree when they differ by at most `rtol` relative. Tolerances are stated in the report.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any

from .engines import REGISTRY
from .engines import call as engine_call
from .tables import Row, load_kind, norm_name

NAME_SIMILARITY = 0.6
RTOL_INPUTS = float(os.environ.get("PLE_RTOL_INPUTS", "0.001"))     # inputs are read from files: they should be equal
RTOL_RESULTS = float(os.environ.get("PLE_RTOL_RESULTS", "0.02"))    # results may differ by method and rounding
ATOL = 1e-12
NO_UNIT = {"", "-", "none", "dimensionless", "ratio", "1"}


def engine_backed(basis: str) -> bool:
    """True when a result's basis names one of the engine calculators: a value with nothing behind it is unverified."""
    return any(tok in REGISTRY for tok in re.findall(r"[A-Za-z0-9_]+", str(basis or "")))


BASIS_KINDS = ("calc", "lookup", "count", "python", "judgement")
_KIND_PATTERNS = (     # first match wins; used only when the basis carries no "kind:" prefix
    ("python", r"\b(hand|python|bash|computed|formula)\b|[=*/^]"),
    ("count", r"\b(count|counted|tally|number of)\b"),
    ("lookup", r"\b(read|table|schedule|sheet|drawing|page|spec|per|from|stated|given|section|clause)\b|\.(pdf|docx|xlsx|dxf|ifc|csv)\b"),
    ("judgement", r"\b(judg\w*|disposition|pass|fail|date|review|decision|assumed|assumption|verdict)\b"),
)


def basis_kind(basis: str) -> str:
    """How a value was obtained: calc, lookup, count, python, judgement, or unknown."""
    text = str(basis or "").strip().lower()
    if engine_backed(basis):
        return "calc"
    m = re.match(r"(lookup|count|python|judgement|judgment|hand)\s*:", text)
    if m:
        return {"judgment": "judgement", "hand": "python"}.get(m.group(1), m.group(1))
    for kind, pattern in _KIND_PATTERNS:
        if re.search(pattern, text):
            return kind
    return "unknown"        # includes "calc:" naming no real calculator, and a basis naming only a card


def basis_report(results: list[Row]) -> dict:
    """Counts by kind, and the values that are a real library gap: computations no calculator stands behind."""
    kinds = {k: 0 for k in BASIS_KINDS + ("unknown",)}
    gaps = []
    for r in results:
        k = basis_kind(r.basis)
        kinds[k] += 1
        if k in ("python", "unknown"):
            gaps.append(r.quantity)
    return {"kinds": kinds, "unbacked_computations": gaps}


UNVERIFIED_NOTE = ("[engine-side UNVERIFIED: no calculator behind the engine value. Do not change your files toward it; "
                   "flag it as unverified]")


@dataclass
class Diff:
    table: str            # "input" | "result"
    kind: str             # value | units | type
    quantity: str
    engine: Any
    raw: Any
    detail: str = ""
    engine_unverified: bool = False     # a result whose engine value has no calculator behind it

    def line(self) -> str:
        tail = " " + UNVERIFIED_NOTE if self.engine_unverified else ""
        return f"[{self.table}] {self.quantity}: engine {self.engine} vs RAW {self.raw}. {self.detail}".strip() + tail


@dataclass
class Comparison:
    rtol_inputs: float = RTOL_INPUTS
    rtol_results: float = RTOL_RESULTS
    matched: int = 0
    pairs: list[tuple[str, Row, Row]] = field(default_factory=list)      # (table, engine row, RAW row), diffs or not
    diffs: list[Diff] = field(default_factory=list)                     # inputs first, then results
    only_engine: list[tuple[str, Row]] = field(default_factory=list)     # (table, row)
    only_raw: list[tuple[str, Row]] = field(default_factory=list)
    settled: list[str] = field(default_factory=list)                    # differences that code settled from the files themselves
    metadata: list[tuple[str, Row]] = field(default_factory=list)       # file counts and sizes: never sent to the judge

    @property
    def unmatched_results(self) -> int:
        return sum(t == "result" for t, _ in self.only_engine + self.only_raw)

    @property
    def agree(self) -> bool:
        """No disagreement found: every paired row agrees and no result is on one side only."""
        return not self.diffs and self.unmatched_results == 0

    def items(self) -> list[dict]:
        """Everything that needs a verdict, numbered from 1 in a fixed order: value differences, then rows on one side only.
        {id, quantity, text}. The repair must answer every id; `render(numbered=True)` prints the same ids."""
        out = [{"id": 0, "quantity": d.quantity, "text": d.line(), "engine_unverified": d.engine_unverified} for d in self.diffs]
        for side, rows in (("engine only", self.only_engine), ("RAW only", self.only_raw)):
            for table, r in rows:
                unv = side == "engine only" and table == "result" and not engine_backed(r.basis)
                out.append({"id": 0, "quantity": r.quantity, "engine_unverified": unv,
                            "text": f"[{table}] {side}: {r.quantity} = {r.value} {r.unit}".rstrip() + (" " + UNVERIFIED_NOTE if unv else "")})
        for n, it in enumerate(out, 1):
            it["id"] = n
        return out

    def render(self, numbered: bool = False) -> str:
        head = (f"Compared by code. Tolerance: inputs {self.rtol_inputs:g} relative, results "
                f"{self.rtol_results:g} relative, after unit conversion. {self.matched} rows paired.")
        lines = [head]
        if numbered:
            lines += [f"#{it['id']} {it['text']}" for it in self.items()]
        else:
            lines += [it["text"] for it in self.items()]
        if self.settled:
            lines.append("Settled by code from the files (no verdict needed): " + " | ".join(self.settled))
        if len(lines) == 1:
            lines.append("No differences found.")
        return "\n".join(lines)


# ------------------------------------------------------------------ values
COUNT_UNITS = {"count", "counts", "ea", "each", "no", "nos", "number", "qty", "pcs", "pc", "entities", "entity",
               "elements", "element", "nodes", "items", "rows", "sheets", "pages", "layers", "bars", "stories", "floors", "#"}
_COUNT_NAME = re.compile(r"\b(count|number of|no of|qty|quantity|entities|entity|elements|nodes|rows|sheets|pages|layers|stories|floors|bars)\b")
_UNIT_ALIASES = {    # spellings pint does not know, or reads as mass where a structural engineer means force
    "lb/ft^2": "psf", "lb/ft2": "psf", "lbf/ft^2": "psf", "lbf/ft2": "psf", "lb/sf": "psf", "lbs/sf": "psf", "lbf/sf": "psf",
    "lb/sq ft": "psf", "plf": "lbf/ft", "lb/ft": "lbf/ft", "lbs/ft": "lbf/ft", "lb/lf": "lbf/ft", "lbf/lf": "lbf/ft",
    "klf": "kip/ft", "kips/ft": "kip/ft", "k/ft": "kip/ft", "kips": "kip", "ksf": "kip/ft^2", "kips/ft^2": "kip/ft^2",
    "sf": "ft^2", "sq ft": "ft^2", "sqft": "ft^2", "sq. ft": "ft^2", "kip-ft": "kip*ft", "ft-kip": "kip*ft",
    "kip-in": "kip*in", "in-kip": "kip*in", "kn-m": "kN*m", "n-m": "N*m", "lbs": "lbf",
}


def _unit(u: str) -> str:
    s = str(u or "").strip().replace("²", "^2").replace("³", "^3").replace("·", "*")
    low = s.lower().rstrip(".")
    if low in NO_UNIT or low in COUNT_UNITS:
        return ""
    return _UNIT_ALIASES.get(low, s.rstrip("."))


def _is_count_unit(u: str) -> bool:
    return str(u or "").strip().lower().rstrip(".") in COUNT_UNITS


def _lbf(u: str) -> str:
    return re.sub(r"\blbs?\b", "lbf", u)


def convert(value: float, from_unit: str, to_unit: str) -> float | None:
    """value in from_unit expressed in to_unit; None when the engines cannot convert between them.
    pint reads lb as mass; when that fails, lb is tried as pound-force (structural usage: lb/ft, lb/ft^2)."""
    f, t = _unit(from_unit), _unit(to_unit)
    if f == t:
        return value
    if not f or not t:
        return None
    for ff, tt in dict.fromkeys([(f, t), (_lbf(f), t), (f, _lbf(t)), (_lbf(f), _lbf(t))]):
        res = engine_call("unit_convert", {"value": value, "from_unit": ff, "to_unit": tt})
        v = res.get("value")
        if "error" not in res and isinstance(v, (int, float)):
            return float(v)
    return None


_PHYSICAL: dict[str, bool] = {}


def _physical(u: str) -> bool:
    """Is this a real unit (one the unit engine can parse)? "files", "count", "dimensionless", "ft NAVD88" are labels, not units."""
    u = _unit(u)
    if not u:
        return False
    if u not in _PHYSICAL:
        _PHYSICAL[u] = "error" not in engine_call("unit_convert", {"value": 1.0, "from_unit": u, "to_unit": u})
    return _PHYSICAL[u]


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def close(a: float, b: float, rtol: float) -> bool:
    return abs(a - b) <= max(ATOL, rtol * max(abs(a), abs(b)))


_NUM_UNIT = re.compile(r"\s*([-+]?(?:\d[\d,]*\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([A-Za-z°%µ][A-Za-z°%µ0-9/^*.\- ]*)?\s*")


def _num_unit(row: Row) -> tuple[float | None, str]:
    """(number, unit) of a row. A number written inside text ("28.74 psf") counts as a number with that unit."""
    v = row.value
    if _number(v):
        return float(v), row.unit
    if isinstance(v, str):
        m = _NUM_UNIT.fullmatch(v)
        if m:
            unit = (m.group(2) or "").strip()
            if not unit or not row.unit or _unit(unit) == _unit(row.unit):
                try:
                    return float(m.group(1).replace(",", "")), unit or row.unit
                except ValueError:
                    pass
    return None, row.unit


def _is_count(e: Row, eu: str, ru: str, ev: float, conv: float) -> bool:
    """Whole numbers that count things: no unit, and a counting unit or a counting name."""
    if _unit(eu) or _unit(ru) or not (float(ev).is_integer() and float(conv).is_integer()):
        return False
    return _is_count_unit(eu) or _is_count_unit(ru) or bool(_COUNT_NAME.search(norm_name(e.quantity)))


_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4}


def _same_category(name: str, text: str, number: float) -> bool:
    """A code category written as its label on one side and as its ordinal on the other ("III" and 3, "D" and 4).
    Only for the named categories: elsewhere a letter against a number stays a difference."""
    n, t = norm_name(name), text.strip().lower()
    if "risk category" in n:
        return _ROMAN.get(t) == number
    if "site class" in n or "design category" in n or "sdc" in n.split():
        return len(t) == 1 and t in "abcdef" and ord(t) - ord("a") + 1 == number
    return False


def compare_values(table: str, e: Row, r: Row, rtol: float) -> Diff | None:
    (ev, eu), (rv, ru) = _num_unit(e), _num_unit(r)
    if ev is not None and rv is not None:
        conv = convert(rv, ru, eu)
        if conv is None and not (_physical(eu) and _physical(ru)):
            conv = rv                  # one side's "unit" is a label (a datum, a counting noun): the numbers are what to compare
        if conv is None:
            return Diff(table, "units", e.quantity, f"{ev} {eu}".strip(), f"{rv} {ru}".strip(),
                        "units cannot be converted into each other: someone has a unit slip or a different quantity")
        if _is_count(e, eu, ru, ev, conv):
            if ev == conv:
                return None
            return Diff(table, "value", e.quantity, f"{ev:.6g}", f"{rv:.6g}",
                        f"counts must match exactly; they differ by {abs(ev - conv):.6g}")
        if close(float(ev), conv, rtol):
            return None
        rel = abs(float(ev) - conv) / max(abs(float(ev)), abs(conv), ATOL)
        return Diff(table, "value", e.quantity, f"{ev:.6g} {eu}".strip(),
                    f"{rv:.6g} {ru}".strip(), f"after conversion RAW = {conv:.6g} {eu}; relative gap {rel:.3g}".strip())
    ev, rv = e.value, r.value
    if _number(ev) != _number(rv):
        text, num = (rv, ev) if _number(ev) else (ev, rv)
        if _same_category(e.quantity, str(text), float(num)):
            return None
        return Diff(table, "type", e.quantity, ev, rv, "one side is a number and the other is text")
    if norm_name(ev) != norm_name(rv):
        return Diff(table, "value", e.quantity, ev, rv, "text values differ")
    return None


# ------------------------------------------------------------------ pairing
def _similarity(a: str, b: str) -> float:
    x, y = set(norm_name(a).split()), set(norm_name(b).split())
    return len(x & y) / len(x | y) if x | y else 0.0


def _core(q: str) -> str:
    """The name without parenthetical or bracketed notes: 'Kzt (ASCE 7-22 26.8)' -> 'kzt'."""
    return norm_name(re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", str(q)))


def _part_of(a: set[str], b: set[str]) -> bool:
    """One name's words are all inside the other's, and the shorter is specific: two words, or one short symbol."""
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    if not small or not small <= big:
        return False
    return len(small) >= 2 or all(len(w) <= 4 or any(c.isdigit() for c in w) for w in small)


def _pair_parts(left: list[Row], right: list[Row]) -> tuple[list[tuple[Row, Row]], list[Row], list[Row]]:
    """Last pass: pair a row with another whose name contains it, only when each has exactly one such partner
    and the units are compatible (or one side has none)."""
    tl, tr = [set(_core(e.quantity).split()) for e in left], [set(_core(r.quantity).split()) for r in right]

    def ok(i: int, j: int) -> bool:
        if not _part_of(tl[i], tr[j]):
            return False
        a, b = _unit(left[i].unit), _unit(right[j].unit)
        return not a or not b or convert(1.0, b, a) is not None

    cl = {i: [j for j in range(len(right)) if ok(i, j)] for i in range(len(left))}
    cr = {j: [i for i in range(len(left)) if ok(i, j)] for j in range(len(right))}
    pairs, used_l, used_r = [], set(), set()
    for i, js in cl.items():
        if len(js) == 1 and len(cr[js[0]]) == 1:
            pairs.append((left[i], right[js[0]]))
            used_l.add(i)
            used_r.add(js[0])
    return (pairs, [e for i, e in enumerate(left) if i not in used_l],
            [r for j, r in enumerate(right) if j not in used_r])


def _where(r: Row) -> tuple[str, str]:
    return (os.path.basename(r.source_file).lower(), norm_name(r.location))


def _kinds_clash(a: Row, b: Row) -> bool:
    x, y = load_kind(a.unit), load_kind(b.unit)
    return bool(x and y and x != y)


def _same_number(a: Row, b: Row, rtol: float) -> bool:
    """Evidence that two differently named rows are one quantity: the same non-trivial number, in convertible units, and
    either a shared word, or a short symbol for one name ("V") with a real unit."""
    (av, au), (bv, bu) = _num_unit(a), _num_unit(b)
    if av is None or bv is None or av == 0 or (av.is_integer() and abs(av) < 10):
        return False
    conv = convert(bv, bu, au)
    if conv is None or not close(av, conv, rtol):
        return False
    x, y = _core(a.quantity).split(), _core(b.quantity).split()
    shared = set(x) & set(y)
    symbol = any(len(w) == 1 and len(w[0]) <= 3 for w in (x, y))
    return bool(shared) or (symbol and _physical(au) and _physical(bu))


def _pair_values(left: list[Row], right: list[Row]) -> tuple[list[tuple[Row, Row]], list[Row], list[Row]]:
    """Rows matching under another name: paired only when each has exactly one such partner."""
    cl = {i: [j for j, r in enumerate(right) if _same_number(e, r, RTOL_INPUTS)] for i, e in enumerate(left)}
    cr = {j: [i for i in cl if j in cl[i]] for j in range(len(right))}
    # a name that several rows on the other side contain ("wind pressure") is ambiguous: an equal number does not settle it
    tl, tr = [set(_core(e.quantity).split()) for e in left], [set(_core(r.quantity).split()) for r in right]
    vague_l = {i for i, a in enumerate(tl) if sum(_part_of(a, b) for b in tr) > 1}
    vague_r = {j for j, b in enumerate(tr) if sum(_part_of(a, b) for a in tl) > 1}
    found = {i: js[0] for i, js in cl.items()
             if len(js) == 1 and len(cr[js[0]]) == 1 and i not in vague_l and js[0] not in vague_r}
    return ([(left[i], right[j]) for i, j in found.items()], [e for i, e in enumerate(left) if i not in found],
            [r for j, r in enumerate(right) if j not in found.values()])


_METADATA_UNITS = {"byte", "bytes", "kb", "mb", "gb", "kib", "mib", "file", "files"}
_METADATA_NAME = re.compile(
    r"\b(?:file|files) (?:size|count)\b|\bsize of (?:the )?(?:\w+ )?file\b|"
    r"\b(?:number|count|no) of (?:files|worksheets|pages|tabs|entities|sheets(?! pil))\b|"
    r"\b(?:file|sheet(?! pile)|worksheet|page|tab|entity|entities) count\b|\b(?:dxf|ifc|pdf|xlsx|csv|zip) (?:size|entities|entity)\b")


def is_file_metadata(r: Row) -> bool:
    return str(r.unit).strip().lower() in _METADATA_UNITS or bool(_METADATA_NAME.search(norm_name(r.quantity)))


def drop_file_metadata(cmp: Comparison | None) -> None:
    """Take file counts and sizes out of everything the judge is asked about."""
    if cmp is None:
        return
    gone = [(t, e) for t, e, r in cmp.pairs if is_file_metadata(e) or is_file_metadata(r)]
    gone += [(t, r) for t, r in cmp.only_engine + cmp.only_raw if is_file_metadata(r)]
    names = {(t, r.quantity) for t, r in gone}
    cmp.metadata += gone
    cmp.pairs = [p for p in cmp.pairs if (p[0], p[1].quantity) not in names]
    cmp.diffs = [d for d in cmp.diffs if (d.table, d.quantity) not in names]
    cmp.only_engine = [(t, r) for t, r in cmp.only_engine if not is_file_metadata(r)]
    cmp.only_raw = [(t, r) for t, r in cmp.only_raw if not is_file_metadata(r)]


def pair_rows(engine: list[Row], raw: list[Row], by_location: bool) -> tuple[list[tuple[Row, Row]], list[Row], list[Row]]:
    left, right = list(engine), list(raw)
    pairs: list[tuple[Row, Row]] = []

    def take(match) -> None:
        for e in list(left):
            for r in right:
                if not _kinds_clash(e, r) and match(e, r):
                    pairs.append((e, r))
                    left.remove(e)
                    right.remove(r)
                    break

    take(lambda e, r: bool(e.qid) and e.qid == r.qid)                  # the plan's stable ids first: no wording involved
    take(lambda e, r: norm_name(e.quantity) == norm_name(r.quantity))
    take(lambda e, r: bool(_core(e.quantity)) and _core(e.quantity) == _core(r.quantity))
    if by_location:
        take(lambda e, r: all(_where(e)) and _where(e) == _where(r))
    scored = sorted(((_similarity(e.quantity, r.quantity), i, j) for i, e in enumerate(left) for j, r in enumerate(right)),
                    key=lambda t: -t[0])
    used_l, used_r = set(), set()
    ties: dict[tuple[str, int, float], int] = {}       # how many candidates share a score: a tie is a guess, not a pairing
    for s, i, j in scored:
        if s >= NAME_SIMILARITY:
            ties[("l", i, s)] = ties.get(("l", i, s), 0) + 1
            ties[("r", j, s)] = ties.get(("r", j, s), 0) + 1
    for s, i, j in scored:
        if s < NAME_SIMILARITY:
            break
        if i in used_l or j in used_r or _kinds_clash(left[i], right[j]):
            continue
        if ties[("l", i, s)] > 1 or ties[("r", j, s)] > 1:
            continue
        used_l.add(i)
        used_r.add(j)
        pairs.append((left[i], right[j]))
    rest_l, rest_r = [e for i, e in enumerate(left) if i not in used_l], [r for j, r in enumerate(right) if j not in used_r]
    more, rest_l, rest_r = _pair_parts(rest_l, rest_r)
    renamed, rest_l, rest_r = _pair_values(rest_l, rest_r)
    return pairs + more + renamed, rest_l, rest_r


def compare_tables(engine_inputs: list[Row], engine_results: list[Row], raw_inputs: list[Row],
                   raw_results: list[Row], rtol_inputs: float = RTOL_INPUTS,
                   rtol_results: float = RTOL_RESULTS) -> Comparison:
    cmp = Comparison(rtol_inputs=rtol_inputs, rtol_results=rtol_results)
    for table, e_rows, r_rows, rtol in (("input", engine_inputs, raw_inputs, rtol_inputs),
                                         ("result", engine_results, raw_results, rtol_results)):
        pairs, only_e, only_r = pair_rows(e_rows, r_rows, by_location=(table == "input"))
        cmp.matched += len(pairs)
        cmp.pairs += [(table, e, r) for e, r in pairs]
        for e, r in pairs:
            d = compare_values(table, e, r, rtol)
            if d:
                d.engine_unverified = table == "result" and not engine_backed(e.basis)
                cmp.diffs.append(d)
        cmp.only_engine += [(table, e) for e in only_e]
        cmp.only_raw += [(table, r) for r in only_r]
    return cmp
