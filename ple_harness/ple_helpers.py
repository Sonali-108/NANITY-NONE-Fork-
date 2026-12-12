"""Helpers the harness copies into the task container as /tmp/ple_helpers.py, for the model to import.

    import sys; sys.path.insert(0, "/tmp"); import ple_helpers as h

Two kinds, both task-agnostic and formula-free:
  BUILDERS  write_xlsx, write_dxf, write_pdf, pack_zip      files that cannot be written with the wrong API call
            write_docx, docx_fill, docx_fill_table, docx_append, docx_set_paragraph, write_ifc   Word and IFC as plain text
  READERS   ifc_summary, ply_summary, dxf_summary           measure the real input files instead of guessing from text
            docx_text, ifc_inspect                          what a template holds / what a reader will extract from an IFC file
            compare_extents                                 the same footprint seen by several sources, flagged when they disagree

Needs only the standard library, plus openpyxl / ezdxf / reportlab / numpy for the functions that name them (the
task text says which are installed). Every function raises ValueError with a plain message when its input is wrong.
"""
from __future__ import annotations

import math
import re
import struct
import zipfile
from collections import Counter
from pathlib import Path


# ====================================================================================================== builders
def _sheet_columns_rows(name: str, spec) -> tuple[list, list]:
    """A sheet is either {"columns": [...], "rows": [[...], ...]} or a plain list of rows whose first row is the header."""
    if isinstance(spec, dict):
        return list(spec.get("columns") or []), list(spec.get("rows") or [])
    if isinstance(spec, (list, tuple)):
        if not spec:
            raise ValueError(f"write_xlsx: sheet {name!r} is an empty list; give a header row and the data rows")
        return list(spec[0]), [list(r) for r in spec[1:]]
    raise ValueError(f"write_xlsx: sheet {name!r} must be a list of rows or a dict with 'columns' and 'rows', got {type(spec).__name__}")


def write_xlsx(path: str, sheets: dict) -> str:
    """sheets = {"Sheet name": {"columns": ["A", "B"], "rows": [[1, 2], ...]}} or {"Sheet name": [["A", "B"], [1, 2], ...]}
    (a plain list of rows, the first row being the header). Sheet names and column headers are written exactly as given
    (a task that names a worksheet or a header means it literally); the file is reopened to confirm."""
    import openpyxl
    if not sheets:
        raise ValueError("write_xlsx: no sheets")
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    headers: dict = {}
    for name, spec in sheets.items():
        if len(name) > 31 or re.search(r"[\[\]:*?/\\]", name):
            raise ValueError(f"write_xlsx: {name!r} is not a valid sheet name (31 characters, none of []:*?/\\)")
        cols, rows = _sheet_columns_rows(name, spec)
        if not cols:
            raise ValueError(f"write_xlsx: sheet {name!r} has no columns")
        ws = wb.create_sheet(name)
        ws.append(cols)
        for r in rows:
            if len(r) != len(cols):
                raise ValueError(f"write_xlsx: a row of sheet {name!r} has {len(r)} cells for {len(cols)} columns: {list(r)[:4]}")
            ws.append(list(r))
        headers[name] = cols
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    back = openpyxl.load_workbook(path)
    for name, cols in headers.items():
        got = [c.value for c in back[name][1]]
        if got != cols:
            raise ValueError(f"write_xlsx: sheet {name!r} headers did not survive: {got}")
    return path


def write_dxf(path: str, layers: dict, entities: list, units: str = "ft") -> str:
    """layers = {"NAME": aci_colour}; entities = dicts, each with "layer" and a "type":
         line      start, end                 polyline  points, closed (default False)
         circle    center, radius             text      text, pos, height (default 2.5)
    Entities on a layer that is not declared are refused. units: ft, in, mm, cm, m. The file is reopened and counted."""
    import ezdxf
    from ezdxf import units as U
    unit_code = {"ft": U.FT, "in": U.IN, "mm": U.MM, "cm": U.CM, "m": U.M}.get(units)
    if unit_code is None:
        raise ValueError(f"write_dxf: units must be one of ft, in, mm, cm, m (got {units!r})")
    doc = ezdxf.new("R2010", setup=True)
    doc.units = unit_code
    for name, colour in layers.items():
        if name not in doc.layers:
            doc.layers.add(name, color=int(colour))
    msp = doc.modelspace()
    for e in entities:
        layer, kind = e.get("layer"), e.get("type")
        if layer not in layers:
            raise ValueError(f"write_dxf: entity {e} is on layer {layer!r}, which is not in layers {sorted(layers)}")
        attr = {"layer": layer}
        if kind == "line":
            msp.add_line(tuple(e["start"]), tuple(e["end"]), dxfattribs=attr)
        elif kind == "polyline":
            msp.add_lwpolyline([tuple(p)[:2] for p in e["points"]], close=bool(e.get("closed")), dxfattribs=attr)
        elif kind == "circle":
            msp.add_circle(tuple(e["center"]), float(e["radius"]), dxfattribs=attr)
        elif kind == "text":
            t = msp.add_text(str(e["text"]), height=float(e.get("height", 2.5)), dxfattribs=attr)
            t.set_placement(tuple(e["pos"])[:2])
        else:
            raise ValueError(f"write_dxf: unknown entity type {kind!r} (line, polyline, circle, text)")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    doc.saveas(path)
    n = len(ezdxf.readfile(path).modelspace())
    if n != len(entities):
        raise ValueError(f"write_dxf: wrote {len(entities)} entities but the reopened file holds {n}")
    return path


def write_pdf(path: str, title: str, sections: list) -> str:
    """sections = [("Heading", [item, ...]), ...]; an item is a paragraph (str) or a table: {"table": [[header...], [row...]]}.
    Real content only: an empty section is refused (a heading with nothing under it reads as a stub)."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    st = getSampleStyleSheet()
    flow = [Paragraph(title, st["Title"]), Spacer(1, 10)]
    for heading, items in sections:
        if not items:
            raise ValueError(f"write_pdf: section {heading!r} is empty")
        flow.append(Paragraph(heading, st["Heading2"]))
        for it in items:
            if isinstance(it, dict) and "table" in it:
                t = Table([[str(c) for c in row] for row in it["table"]], repeatRows=1)
                t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.whitesmoke),
                                       ("FONTSIZE", (0, 0), (-1, -1), 8)]))
                flow += [t, Spacer(1, 8)]
            else:
                flow += [Paragraph(str(it).replace("&", "&amp;").replace("<", "&lt;"), st["BodyText"]), Spacer(1, 4)]
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    SimpleDocTemplate(path, pagesize=letter, title=title).build(flow)
    return path


def pack_zip(path: str, files: list, exact: list | None = None) -> str:
    """Zip `files` flat (base names at the archive root). With `exact` (the names the task requires), the archive must hold
    exactly those names: a missing or extra file is an error, and nothing is written."""
    names = [Path(f).name for f in files]
    if len(set(names)) != len(names):
        raise ValueError(f"pack_zip: two files share a base name: {names}")
    for f in files:
        if not Path(f).is_file():
            raise ValueError(f"pack_zip: {f} does not exist")
    if exact is not None and sorted(names) != sorted(exact):
        raise ValueError(f"pack_zip: archive would hold {sorted(names)} but the task requires exactly {sorted(exact)}; "
                         f"missing {sorted(set(exact) - set(names))}, extra {sorted(set(names) - set(exact))}")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for f, n in zip(files, names):
            z.write(f, n)
    with zipfile.ZipFile(path) as z:
        if sorted(z.namelist()) != sorted(names):
            raise ValueError("pack_zip: the reopened archive does not match the file list")
    return path


# ====================================================================================================== readers
def _step_entities(text: str) -> dict[int, tuple[str, str]]:
    """#id -> (TYPE, argument text) for every entity of a STEP (IFC) file. Text only, no IFC library."""
    out = {}
    for m in re.finditer(r"#(\d+)\s*=\s*([A-Za-z0-9_]+)\s*\((.*?)\)\s*;", text, re.S):
        out[int(m.group(1))] = (m.group(2).upper(), m.group(3))
    return out


def _split_args(s: str) -> list[str]:
    """Top-level arguments of a STEP argument string (commas inside parentheses and quotes do not split)."""
    args, depth, cur, quote = [], 0, [], False
    for ch in s:
        if ch == "'":
            quote = not quote
        if not quote and ch == "(":
            depth += 1
        elif not quote and ch == ")":
            depth -= 1
        if ch == "," and depth == 0 and not quote:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    args.append("".join(cur).strip())
    return args


def _refs(s: str) -> list[int]:
    return [int(x) for x in re.findall(r"#(\d+)", s)]


def _nums(s: str) -> list[float]:
    return [float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", s)]


def _norm(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return tuple(c / n for c in v)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _matmul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)) for i in range(4))


IDENT = tuple(tuple(1.0 if i == j else 0.0 for j in range(4)) for i in range(4))


def ifc_summary(path: str, max_list: int = 200) -> dict:
    """What an IFC (STEP text) file holds, without ifcopenshell.

    Returns counts by entity type, building storeys with elevations, every wall with its axis end points in WORLD
    coordinates (the wall's placement chain resolved: translation and rotation) and its length, door / window / opening
    names, the length unit, and the extents of the wall axes.

    Limits, stated plainly: positions come from placements and 'Axis' polylines only. A wall with no Axis representation has
    an origin but no length. Extents are of the wall axes (centre lines), not of the outer faces, and the scale is the file's
    own length unit (`length_unit`). Raw IfcCartesianPoint values are NOT world positions: do not take a footprint from them."""
    ent = _step_entities(Path(path).read_text(errors="replace"))
    if not ent:
        raise ValueError(f"ifc_summary: no STEP entities found in {path}")
    counts = Counter(t for t, _ in ent.values())

    def point(i):
        t, a = ent.get(i, ("", ""))
        return tuple((_nums(a) + [0.0, 0.0, 0.0])[:3]) if t == "IFCCARTESIANPOINT" else (0.0, 0.0, 0.0)

    def direction(i):
        t, a = ent.get(i, ("", ""))
        v = tuple((_nums(a) + [0.0, 0.0, 0.0])[:3]) if t == "IFCDIRECTION" else None
        return _norm(v) if v and any(v) else None

    cache: dict[int, tuple] = {}

    def world(pl_id):
        """4x4 matrix of an IfcLocalPlacement (row-major, column vectors), parents first."""
        if pl_id in cache:
            return cache[pl_id]
        t, a = ent.get(pl_id, ("", ""))
        if t != "IFCLOCALPLACEMENT":
            return IDENT
        parent_s, rel_s = _split_args(a)[:2]
        parent = world(_refs(parent_s)[0]) if _refs(parent_s) else IDENT
        local = IDENT
        rt, ra = ent.get(_refs(rel_s)[0], ("", "")) if _refs(rel_s) else ("", "")
        if rt == "IFCAXIS2PLACEMENT3D":
            parts = _split_args(ra)
            loc = point(_refs(parts[0])[0]) if _refs(parts[0]) else (0.0, 0.0, 0.0)
            z = direction(_refs(parts[1])[0]) if len(parts) > 1 and _refs(parts[1]) else None
            x = direction(_refs(parts[2])[0]) if len(parts) > 2 and _refs(parts[2]) else None
            z = z or (0.0, 0.0, 1.0)
            if x is None or abs(sum(p * q for p, q in zip(x, z))) > 0.999:
                x = (1.0, 0.0, 0.0) if abs(z[0]) < 0.9 else (0.0, 1.0, 0.0)
            x = _norm(tuple(xc - zc * sum(p * q for p, q in zip(x, z)) for xc, zc in zip(x, z)))
            y = _cross(z, x)
            local = ((x[0], y[0], z[0], loc[0]), (x[1], y[1], z[1], loc[1]), (x[2], y[2], z[2], loc[2]), (0.0, 0.0, 0.0, 1.0))
        elif rt == "IFCAXIS2PLACEMENT2D":
            parts = _split_args(ra)
            loc = point(_refs(parts[0])[0]) if _refs(parts[0]) else (0.0, 0.0, 0.0)
            x = direction(_refs(parts[1])[0]) if len(parts) > 1 and _refs(parts[1]) else (1.0, 0.0, 0.0)
            local = ((x[0], -x[1], 0.0, loc[0]), (x[1], x[0], 0.0, loc[1]), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
        cache[pl_id] = _matmul(parent, local)
        return cache[pl_id]

    def apply(m, p):
        return tuple(m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3))

    def axis_points(rep_id):
        """Local end points of the 'Axis' polyline of a product definition shape, or None."""
        t, a = ent.get(rep_id, ("", ""))
        if t != "IFCPRODUCTDEFINITIONSHAPE":
            return None
        for r in _refs(_split_args(a)[2] if len(_split_args(a)) > 2 else ""):
            rt, ra = ent.get(r, ("", ""))
            if rt == "IFCSHAPEREPRESENTATION" and "'AXIS'" in ra.upper():
                for it in _refs(_split_args(ra)[3] if len(_split_args(ra)) > 3 else ""):
                    pt, pa = ent.get(it, ("", ""))
                    if pt == "IFCPOLYLINE":
                        return [point(i) for i in _refs(pa)]
        return None

    walls, extents_pts = [], []
    for i, (t, a) in sorted(ent.items()):
        if t not in ("IFCWALL", "IFCWALLSTANDARDCASE"):
            continue
        args = _split_args(a)
        name = args[2].strip("'") if len(args) > 2 else ""
        pl = _refs(args[5])[0] if len(args) > 5 and _refs(args[5]) else None
        m = world(pl) if pl else IDENT
        rec = {"id": i, "name": name, "origin": tuple(round(v, 4) for v in apply(m, (0.0, 0.0, 0.0)))}
        loc = axis_points(_refs(args[6])[0]) if len(args) > 6 and _refs(args[6]) else None
        if loc and len(loc) >= 2:
            pts = [apply(m, p) for p in loc]
            rec["axis"] = [tuple(round(v, 4) for v in p) for p in pts]
            rec["length"] = round(sum(math.dist(pts[k][:2], pts[k + 1][:2]) for k in range(len(pts) - 1)), 4)
            extents_pts += [p[:2] for p in pts]
        walls.append(rec)

    storeys = []
    for i, (t, a) in sorted(ent.items()):
        if t == "IFCBUILDINGSTOREY":
            args = _split_args(a)
            elev = _nums(args[9]) if len(args) > 9 else []
            storeys.append({"id": i, "name": args[2].strip("'") if len(args) > 2 else "", "elevation": elev[0] if elev else None})

    def named(types):
        out = []
        for i, (t, a) in sorted(ent.items()):
            if t in types:
                args = _split_args(a)
                out.append({"id": i, "name": args[2].strip("'") if len(args) > 2 else ""})
        return out

    unit = "unknown"
    for t, a in ent.values():
        if t == "IFCSIUNIT" and "LENGTHUNIT" in a.upper():
            prefix = re.search(r"\.(MILLI|CENTI|KILO)\.", a.upper())
            unit = {"MILLI": "millimetre", "CENTI": "centimetre", "KILO": "kilometre"}.get(prefix.group(1) if prefix else "", "metre")
        elif t == "IFCCONVERSIONBASEDUNIT" and re.search(r"FOOT|FEET", a.upper()):
            unit = "foot"
    ext = None
    if extents_pts:
        xs, ys = [p[0] for p in extents_pts], [p[1] for p in extents_pts]
        ext = {"xmin": min(xs), "xmax": max(xs), "ymin": min(ys), "ymax": max(ys), "width": max(xs) - min(xs), "depth": max(ys) - min(ys),
               "basis": "wall axes (centre lines), world coordinates"}
    return {"length_unit": unit, "entity_counts": dict(counts.most_common(40)), "wall_count": len(walls),
            "walls": walls[:max_list], "walls_without_axis": sum(1 for w in walls if "axis" not in w), "storeys": storeys,
            "doors": named({"IFCDOOR"})[:max_list], "windows": named({"IFCWINDOW"})[:max_list],
            "openings": named({"IFCOPENINGELEMENT"})[:max_list], "extents": ext}


_PLY_TYPES = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2", "ushort": "u2",
              "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4", "float": "f4", "float32": "f4",
              "double": "f8", "float64": "f8"}


def ply_summary(path: str) -> dict:
    """Extents of a PLY point cloud (ascii or binary), read with numpy. Gives the full min/max and robust 0.5 / 99.5 percentile
    bounds (a few stray points should not set a building's size), the point count and a coarse height histogram (the levels of
    flat tops show as peaks). Units are the file's own: PLY carries none, so say which you assumed."""
    import numpy as np
    raw = Path(path).read_bytes()
    end = raw.find(b"end_header")
    if end < 0 or not raw.startswith(b"ply"):
        raise ValueError(f"ply_summary: {path} is not a PLY file")
    body_at = raw.index(b"\n", end) + 1
    header = raw[:body_at].decode("ascii", "replace").splitlines()
    fmt, n, props, in_vertex = "", 0, [], False
    for line in header:
        w = line.split()
        if w[:1] == ["format"]:
            fmt = w[1]
        elif w[:2] == ["element", "vertex"]:
            n, in_vertex = int(w[2]), True
        elif w[:1] == ["element"]:
            in_vertex = False
        elif w[:1] == ["property"] and in_vertex:
            if w[1] == "list":
                raise ValueError("ply_summary: list properties on vertices are not supported")
            props.append((w[2], _PLY_TYPES[w[1]]))
    names = [p[0] for p in props]
    if not {"x", "y", "z"} <= set(names):
        raise ValueError(f"ply_summary: vertex properties are {names}; x, y and z are needed")
    if fmt == "ascii":
        rows = np.loadtxt(path, skiprows=len(header), max_rows=n, usecols=[names.index(c) for c in "xyz"], ndmin=2)
        pts = rows.astype(float)
    else:
        order = "<" if fmt == "binary_little_endian" else ">"
        dt = np.dtype([(nm, order + t) for nm, t in props])
        arr = np.frombuffer(raw, dtype=dt, count=n, offset=body_at)
        pts = np.stack([arr[c].astype(float) for c in "xyz"], axis=1)
    if len(pts) == 0:
        raise ValueError("ply_summary: no points")
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    rlo, rhi = np.percentile(pts, 0.5, axis=0), np.percentile(pts, 99.5, axis=0)
    hist, edges = np.histogram(pts[:, 2], bins=20)
    return {"points": int(len(pts)), "min": [float(v) for v in lo], "max": [float(v) for v in hi],
            "robust_min": [float(v) for v in rlo], "robust_max": [float(v) for v in rhi],
            "extents_xy": {"xmin": float(lo[0]), "xmax": float(hi[0]), "ymin": float(lo[1]), "ymax": float(hi[1]),
                           "width": float(hi[0] - lo[0]), "depth": float(hi[1] - lo[1])},
            "robust_extents_xy": {"xmin": float(rlo[0]), "xmax": float(rhi[0]), "ymin": float(rlo[1]), "ymax": float(rhi[1]),
                                  "width": float(rhi[0] - rlo[0]), "depth": float(rhi[1] - rlo[1])},
            "z_histogram": [{"z_from": float(edges[i]), "z_to": float(edges[i + 1]), "points": int(hist[i])} for i in range(len(hist))]}


def dxf_summary(path: str) -> dict:
    """Units, layers (entity counts and extents per layer), overall extents and text strings of a DXF file, via ezdxf."""
    import ezdxf
    from ezdxf import bbox
    doc = ezdxf.readfile(path)
    msp = doc.modelspace()
    per: dict[str, list] = {}
    texts = []
    for e in msp:
        per.setdefault(e.dxf.layer, []).append(e)
        if e.dxftype() in ("TEXT", "MTEXT"):
            texts.append(e.dxf.text if e.dxftype() == "TEXT" else e.text)

    def box(entities):
        b = bbox.extents(entities)
        if not b.has_data:
            return None
        lo, hi = b.extmin, b.extmax
        return {"xmin": lo.x, "xmax": hi.x, "ymin": lo.y, "ymax": hi.y, "width": hi.x - lo.x, "depth": hi.y - lo.y}

    return {"units_code": doc.units, "entities": len(msp), "layers": {n: {"entities": len(v), "types": dict(Counter(x.dxftype() for x in v)),
            "extents": box(v)} for n, v in sorted(per.items())}, "extents": box(list(msp)), "texts": texts[:60]}


def compare_extents(tolerance: float = 0.02, **sources) -> dict:
    """compare_extents(ifc=ifc_summary(...)["extents"], dxf=dxf_summary(...)["extents"], scan=ply_summary(...)["robust_extents_xy"]).
    Each source needs 'width' and 'depth' in ONE common unit (convert first). Returns each source's size and the relative gap
    to the first source; `agree` is False when any gap exceeds `tolerance`, which is the cue to find out which file is
    out of date or in other units before using either number."""
    rows = {k: (float(v["width"]), float(v["depth"])) for k, v in sources.items() if v}
    if len(rows) < 2:
        raise ValueError("compare_extents: give at least two sources that have extents")
    (ref_name, (rw, rd)) = next(iter(rows.items()))
    out, agree = {}, True
    for k, (w, d) in rows.items():
        gw, gd = abs(w - rw) / max(abs(rw), 1e-12), abs(d - rd) / max(abs(rd), 1e-12)
        out[k] = {"width": w, "depth": d, "gap_width": round(gw, 4), "gap_depth": round(gd, 4)}
        agree = agree and gw <= tolerance and gd <= tolerance
    return {"reference": ref_name, "sources": out, "agree": agree, "tolerance": tolerance}


# ====================================================================================================== Word documents
# Plain zip and XML, no python-docx needed. Edits are made on the XML text so everything the template holds (styles,
# headers, numbering, images) is kept exactly as it was.
_W_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
         'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')


def _xesc(s) -> str:
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _docx_read(path: str) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n) for n in z.namelist()}


def _docx_write(path: str, parts: dict[str, bytes]) -> str:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        if "[Content_Types].xml" in parts:                       # the content-types part goes first, as Word writes it
            z.writestr("[Content_Types].xml", parts["[Content_Types].xml"])
        for n, b in parts.items():
            if n != "[Content_Types].xml":
                z.writestr(n, b)
    return path


_P_RE = re.compile(r"<w:p(?:\s[^>]*)?>.*?</w:p>|<w:p\s*/>", re.S)
_T_RE = re.compile(r"<w:t(?:\s[^>]*)?>(.*?)</w:t>|<w:t\s*/>", re.S)


def _unesc(s: str) -> str:
    return s.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")


def _para_text(p_xml: str) -> str:
    s = re.sub(r"<w:tab\s*/>", "\t", p_xml)
    s = re.sub(r"<w:br\s*/>", "\n", s)
    return "".join(_unesc(m.group(1) or "") for m in _T_RE.finditer(s))


def _para_style(p_xml: str) -> str:
    m = re.search(r'<w:pStyle\s+w:val="([^"]*)"', p_xml)
    return m.group(1) if m else ""


def _blocks(body: str) -> list[tuple[str, str]]:
    """Top-level ('p' | 'tbl', xml) blocks of a document body, tables kept whole."""
    out, i, n = [], 0, len(body)
    while i < n:
        t, p = body.find("<w:tbl>", i), _P_RE.search(body, i)
        if t == -1 and p is None:
            break
        if p is None or (t != -1 and t < p.start()):
            depth, j = 0, t
            for m in re.finditer(r"<w:tbl>|</w:tbl>", body[t:]):
                depth += 1 if m.group(0) == "<w:tbl>" else -1
                if depth == 0:
                    j = t + m.end()
                    break
            out.append(("tbl", body[t:j]))
            i = j
        else:
            out.append(("p", p.group(0)))
            i = p.end()
    return out


def _table_rows(tbl: str) -> list[list[str]]:
    rows = []
    for tr in re.findall(r"<w:tr[ >].*?</w:tr>", tbl, re.S):
        rows.append(["\n".join(_para_text(p) for p in _P_RE.findall(tc)) for tc in re.findall(r"<w:tc>.*?</w:tc>", tr, re.S)])
    return rows


def docx_text(path: str) -> list[dict]:
    """Every paragraph and table of a .docx in reading order: {'i', 'kind': 'p', 'style', 'text'} or {'i', 'kind': 'table', 'rows'}.
    Use it to see a template's structure, placeholders and tables before filling it."""
    xml = _docx_read(path)["word/document.xml"].decode("utf-8")
    body = xml[xml.find("<w:body>") + 8: xml.rfind("</w:body>")]
    out = []
    for i, (kind, x) in enumerate(_blocks(body)):
        out.append({"i": i, "kind": "table", "rows": _table_rows(x)} if kind == "tbl"
                   else {"i": i, "kind": "p", "style": _para_style(x), "text": _para_text(x)})
    return out


def _set_para_text(p_xml: str, text: str) -> str:
    """Put `text` in the first run of the paragraph (keeping its formatting) and empty the other runs."""
    first = [True]

    def swap(m):
        if first[0]:
            first[0] = False
            return f'<w:t xml:space="preserve">{_xesc(text)}</w:t>'
        return '<w:t xml:space="preserve"></w:t>'
    new = _T_RE.sub(swap, p_xml)
    if first[0]:                                                # no run at all: add one before the paragraph end
        new = re.sub(r"</w:p>$", f'<w:r><w:t xml:space="preserve">{_xesc(text)}</w:t></w:r></w:p>', p_xml) if p_xml.endswith("</w:p>") \
            else f'<w:p><w:r><w:t xml:space="preserve">{_xesc(text)}</w:t></w:r></w:p>'
    return new


def docx_fill(template: str, out: str, mapping: dict, parts_too: bool = True) -> dict:
    """Replace text in a template, in the body (tables included) and in headers, footers: every key of `mapping` that occurs in a
    paragraph's text, even split across runs, is replaced by its value. Formatting of the first run is kept. Returns
    {'replaced': {key: count}, 'missing': [keys never found]} so a placeholder that did not match is not silent."""
    parts = _docx_read(template)
    counts = {k: 0 for k in mapping}
    names = [n for n in parts if n == "word/document.xml" or (parts_too and re.match(r"word/(header|footer)\d*\.xml", n))]
    for n in names:
        xml = parts[n].decode("utf-8")

        def fix(m):
            p = m.group(0)
            text = _para_text(p)
            new = text
            for k, v in mapping.items():
                if k in new:
                    counts[k] += new.count(k)
                    new = new.replace(k, str(v))
            return _set_para_text(p, new) if new != text else p
        parts[n] = _P_RE.sub(fix, xml).encode("utf-8")
    _docx_write(out, parts)
    return {"replaced": {k: c for k, c in counts.items() if c}, "missing": [k for k, c in counts.items() if not c]}


def docx_set_paragraph(template: str, out: str, index: int, text: str) -> str:
    """Replace the whole text of top-level paragraph `index` (as numbered by docx_text), keeping its style."""
    parts = _docx_read(template)
    xml = parts["word/document.xml"].decode("utf-8")
    start = xml.find("<w:body>") + 8
    body = xml[start: xml.rfind("</w:body>")]
    blocks = _blocks(body)
    if not (0 <= index < len(blocks)) or blocks[index][0] != "p":
        raise ValueError(f"docx_set_paragraph: block {index} is not a paragraph (docx_text shows the numbering)")
    old = blocks[index][1]
    pos = body.find(old)
    body = body[:pos] + _set_para_text(old, text) + body[pos + len(old):]
    parts["word/document.xml"] = (xml[:start] + body + xml[xml.rfind("</w:body>"):]).encode("utf-8")
    return _docx_write(out, parts)


def _cell_xml(text, width: int | None = None, bold: bool = False) -> str:
    tcw = f'<w:tcPr><w:tcW w:w="{width}" w:type="dxa"/></w:tcPr>' if width else ""
    runs = "".join(f'<w:p><w:pPr><w:spacing w:before="0" w:after="0"/></w:pPr><w:r>{"<w:rPr><w:b/></w:rPr>" if bold else ""}'
                   f'<w:t xml:space="preserve">{_xesc(line)}</w:t></w:r></w:p>' for line in str(text).split("\n"))
    return f"<w:tc>{tcw}{runs}</w:tc>"


def _table_xml(columns: list, rows: list, style_ids: set) -> str:
    n = max(len(columns), max((len(r) for r in rows), default=0))
    if n == 0:
        raise ValueError("a table needs columns")
    width = 9000 // n
    border = "" if "TableGrid" in style_ids else ('<w:tblBorders>' + "".join(
        f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="808080"/>' for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
        + '</w:tblBorders>')
    props = ('<w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="9000" w:type="dxa"/></w:tblPr>' if "TableGrid" in style_ids
             else f'<w:tblPr><w:tblW w:w="9000" w:type="dxa"/>{border}</w:tblPr>')
    grid = "<w:tblGrid>" + f'<w:gridCol w:w="{width}"/>' * n + "</w:tblGrid>"
    head = "<w:tr>" + "".join(_cell_xml(c, width, True) for c in list(columns) + [""] * (n - len(columns))) + "</w:tr>"
    body = "".join("<w:tr>" + "".join(_cell_xml(c, width) for c in list(r) + [""] * (n - len(r))) + "</w:tr>" for r in rows)
    return f"<w:tbl>{props}{grid}{head}{body}</w:tbl>"


def _para_xml(text: str, style: str | None = None, styles: set | None = None, bold: bool = False, size: int | None = None,
              indent: int = 0) -> str:
    ppr = ""
    if style and styles and style in styles:
        ppr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
    elif indent:
        ppr = f'<w:pPr><w:ind w:left="{indent}" w:hanging="260"/></w:pPr>'
    rpr = "<w:rPr>" + ("<w:b/>" if bold else "") + (f'<w:sz w:val="{size}"/>' if size else "") + "</w:rPr>" if bold or size else ""
    return f'<w:p>{ppr}<w:r>{rpr}<w:t xml:space="preserve">{_xesc(text)}</w:t></w:r></w:p>'


def _blocks_xml(blocks: list, style_ids: set) -> str:
    """Blocks: ('title'|'h1'|'h2'|'h3'|'p'|'b' (bold paragraph), text) | ('bullets', [text, ...]) | ('table', {'columns': [...], 'rows': [[...]]})
    or the same as dicts {'type': ..., 'text'/'items'/'columns'/'rows'}."""
    heads = {"title": ("Title", 40), "h1": ("Heading1", 32), "h2": ("Heading2", 28), "h3": ("Heading3", 24)}
    out = []
    for b in blocks:
        if isinstance(b, dict):
            kind = b.get("type")
            arg = b.get("text") if "text" in b else b.get("items") if "items" in b else {"columns": b.get("columns"), "rows": b.get("rows", [])}
        else:
            kind, arg = b
        if kind in heads:
            style, size = heads[kind]
            out.append(_para_xml(arg, style, style_ids, bold=True, size=size))
        elif kind == "p":
            out.append(_para_xml(arg))
        elif kind == "b":
            out.append(_para_xml(arg, bold=True))
        elif kind == "bullets":
            out += [_para_xml("\u2022 " + t, indent=360) for t in arg]
        elif kind == "table":
            out.append(_table_xml(arg["columns"], arg.get("rows", []), style_ids))
            out.append("<w:p/>")
        else:
            raise ValueError(f"docx block type {kind!r} is not one of title, h1, h2, h3, p, b, bullets, table")
    return "".join(out)


def _style_ids(parts: dict) -> set:
    return set(re.findall(r'<w:style\b[^>]*w:styleId="([^"]+)"', parts.get("word/styles.xml", b"").decode("utf-8", "ignore")))


def docx_append(template: str | None, out: str, blocks: list, after: int | None = None) -> str:
    """Add content to a .docx (or start a blank one when template is None). `after` = block number from docx_text to insert after;
    default is the end of the body, before the section properties. Heading styles are used when the template defines them."""
    parts = _docx_read(template) if template else _blank_docx()
    xml = parts["word/document.xml"].decode("utf-8")
    new = _blocks_xml(blocks, _style_ids(parts))
    if after is None:
        at = xml.rfind("<w:sectPr")
        at = at if at != -1 else xml.rfind("</w:body>")
    else:
        start = xml.find("<w:body>") + 8
        bl = _blocks(xml[start: xml.rfind("</w:body>")])
        if not (0 <= after < len(bl)):
            raise ValueError(f"docx_append: no block {after} (the document has {len(bl)})")
        pos, cur = start, 0
        for k, (_, x) in enumerate(bl):
            pos = xml.find(x, pos) + len(x)
            if k == after:
                break
        at = pos
    parts["word/document.xml"] = (xml[:at] + new + xml[at:]).encode("utf-8")
    return _docx_write(out, parts)


def _blank_docx() -> dict[str, bytes]:
    def style(sid, name, size, bold=False, based="Normal"):
        return (f'<w:style w:type="paragraph" w:styleId="{sid}"><w:name w:val="{name}"/><w:basedOn w:val="{based}"/><w:qFormat/>'
                f'<w:pPr><w:spacing w:before="240" w:after="120"/></w:pPr><w:rPr>{"<w:b/>" if bold else ""}<w:sz w:val="{size}"/></w:rPr></w:style>')
    styles = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {_W_NS}>'
              '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault>'
              '<w:pPrDefault><w:pPr><w:spacing w:after="120"/></w:pPr></w:pPrDefault></w:docDefaults>'
              '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
              + style("Title", "Title", 40, True) + style("Heading1", "heading 1", 32, True) + style("Heading2", "heading 2", 28, True)
              + style("Heading3", "heading 3", 24, True)
              + '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
              + "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="808080"/>'
                        for s in ("top", "left", "bottom", "right", "insideH", "insideV")) + '</w:tblBorders></w:tblPr></w:style></w:styles>')
    doc = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {_W_NS}><w:body>'
           '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" '
           'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>')
    ct = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
          '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
          '<Default Extension="xml" ContentType="application/xml"/>'
          '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
          '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/></Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>')
    drels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
             '</Relationships>')
    return {"[Content_Types].xml": ct.encode(), "_rels/.rels": rels.encode(), "word/document.xml": doc.encode(),
            "word/styles.xml": styles.encode(), "word/_rels/document.xml.rels": drels.encode()}


def write_docx(path: str, blocks: list) -> str:
    """A new Word document from blocks (see docx_append). Reopened to confirm it reads back."""
    docx_append(None, path, blocks)
    if not docx_text(path):
        raise ValueError("write_docx: the document came back empty")
    return path


def docx_fill_table(template: str, out: str, table_index: int, rows: list, first_data_row: int = 1) -> str:
    """Fill the data rows of table number `table_index` (counting tables only, as docx_text lists them) from `rows`. The template row
    at `first_data_row` is cloned for each row, so cell formatting is kept; rows beyond the template's are added."""
    parts = _docx_read(template)
    xml = parts["word/document.xml"].decode("utf-8")
    tbls = list(re.finditer(r"<w:tbl>.*?</w:tbl>", xml, re.S))
    if not (0 <= table_index < len(tbls)):
        raise ValueError(f"docx_fill_table: the document has {len(tbls)} tables")
    t = tbls[table_index].group(0)
    trs = re.findall(r"<w:tr[ >].*?</w:tr>", t, re.S)
    if first_data_row >= len(trs):
        raise ValueError(f"docx_fill_table: the table has {len(trs)} rows; no template row at {first_data_row}")
    proto = trs[first_data_row]

    def fill_row(tr, values):
        cells = list(re.finditer(r"<w:tc>.*?</w:tc>", tr, re.S))
        for k in range(len(cells) - 1, -1, -1):
            tc = cells[k].group(0)
            ps = list(_P_RE.finditer(tc))
            v = str(values[k]) if k < len(values) else ""
            new_tc = tc[:ps[0].start()] + _set_para_text(ps[0].group(0), v) + "".join(
                "" for _ in ps[1:]) + tc[ps[-1].end():] if ps else tc
            tr = tr[:cells[k].start()] + new_tc + tr[cells[k].end():]
        return tr
    head = "".join(trs[:first_data_row])
    new_t = t[:t.find(trs[0])] + head + "".join(fill_row(proto, r) for r in rows) + "</w:tbl>"
    parts["word/document.xml"] = (xml[:tbls[table_index].start()] + new_t + xml[tbls[table_index].end():]).encode("utf-8")
    return _docx_write(out, parts)


# ====================================================================================================== IFC (STEP) writer
_IFC_B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def _ifc_guid(seed: str | None = None) -> str:
    """A 22-character IFC GlobalId. Deterministic when a seed is given (same model, same ids), random otherwise."""
    import hashlib
    import uuid
    n = int.from_bytes(hashlib.md5(seed.encode()).digest(), "big") if seed else uuid.uuid4().int
    out = [_IFC_B64[(n >> 126) & 3]]
    for shift in range(120, -1, -6):
        out.append(_IFC_B64[(n >> shift) & 63])
    return "".join(out)


def _step_str(s) -> str:
    out = []
    for ch in str(s).replace("\\", "\\\\").replace("'", "''"):
        out.append(ch if 32 <= ord(ch) < 127 else ("\\X2\\%04X\\X0\\" % ord(ch) if ord(ch) < 0x10000 else "?"))
    return "'" + "".join(out) + "'"


def _step_real(x: float) -> str:
    r = repr(float(x))
    if "e" in r or "E" in r:
        m, e = r.lower().split("e")
        return (m if "." in m else m + ".") + "E" + e
    return r if "." in r else r + "."


class _Ifc:
    def __init__(self):
        self.lines: list[str] = []

    def add(self, text: str) -> int:
        self.lines.append(text)
        return len(self.lines)

    def ref(self, n: int) -> str:
        return f"#{n}"

    def point(self, *c) -> int:
        return self.add("IFCCARTESIANPOINT((" + ",".join(_step_real(v) for v in c) + "))")

    def place(self, x=0.0, y=0.0, z=0.0, parent: int | None = None) -> int:
        a = self.add(f"IFCAXIS2PLACEMENT3D(#{self.point(x, y, z)},$,$)")
        return self.add(f"IFCLOCALPLACEMENT({'#%d' % parent if parent else '$'},#{a})")

    def prop_value(self, v) -> str:
        if isinstance(v, bool):
            return f"IFCBOOLEAN({'.T.' if v else '.F.'})"
        if isinstance(v, int):
            return f"IFCINTEGER({v})"
        if isinstance(v, float):
            return f"IFCREAL({_step_real(v)})"
        if isinstance(v, (list, tuple, dict)):
            import json
            return f"IFCTEXT({_step_str(json.dumps(v, separators=(',', ':')))})"
        s = str(v)
        return f"IFCTEXT({_step_str(s)})" if len(s) > 250 else f"IFCLABEL({_step_str(s)})"

    def psets(self, owner: int, psets: dict, seed: str) -> None:
        for pname, props in (psets or {}).items():
            ids = [self.add(f"IFCPROPERTYSINGLEVALUE({_step_str(k)},$,{self.prop_value(v)},$)") for k, v in props.items()]
            ps = self.add(f"IFCPROPERTYSET('{_ifc_guid(seed + pname)}',$,{_step_str(pname)},$,({','.join('#%d' % i for i in ids)}))")
            self.add(f"IFCRELDEFINESBYPROPERTIES('{_ifc_guid(seed + pname + 'rel')}',$,$,$,(#{owner}),#{ps})")


def _ifc_body(w: _Ifc, ctx: int, footprint: list, height: float, z0: float = 0.0) -> int:
    pts = [tuple(map(float, p[:2])) for p in footprint]
    if len(pts) < 3:
        raise ValueError("write_ifc: a footprint needs at least 3 points")
    if pts[0] != pts[-1]:
        pts.append(pts[0])
    poly = w.add("IFCPOLYLINE((" + ",".join(f"#{w.point(x, y)}" for x, y in pts) + "))")
    prof = w.add(f"IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,#{poly})")
    pos = w.add(f"IFCAXIS2PLACEMENT3D(#{w.point(0.0, 0.0, z0)},$,$)")
    dr = w.add(f"IFCDIRECTION((0.,0.,1.))")
    solid = w.add(f"IFCEXTRUDEDAREASOLID(#{prof},#{pos},#{dr},{_step_real(height)})")
    rep = w.add(f"IFCSHAPEREPRESENTATION(#{ctx},'Body','SweptSolid',(#{solid}))")
    return w.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,(#{rep}))")


def write_ifc(path: str, project: str, site: dict, buildings: list, elements: list | None = None) -> str:
    """Write an IFC4 file as plain STEP text (no IFC library).

    site      {'name', 'psets': {pset: {prop: value}}, 'footprint': [[x, y], ...] optional boundary curve}
    buildings [{'name', 'footprint': [[x, y], ...] in site coordinates (metres), 'height', 'elevation' (default 0),
                'psets': {pset: {prop: value}}, 'description'}]   -> one IfcBuilding each, with an extruded-solid footprint
    elements  same keys plus 'ifc_class' (default IfcBuildingElementProxy): extra solids placed in the site (berm, basin, yard)
    Property values: str -> IfcLabel (IfcText when long), bool, int, float; a list or dict is stored as compact JSON text.
    Footprints are absolute site coordinates; every object sits at the site origin, so what you write is what a reader extracts."""
    w = _Ifc()
    org = w.add("IFCCARTESIANPOINT((0.,0.,0.))")
    axis = w.add(f"IFCAXIS2PLACEMENT3D(#{org},$,$)")
    ctx = w.add(f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,#{axis},$)")
    units = [w.add("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)"), w.add("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)"),
             w.add("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)"), w.add("IFCSIUNIT(*,.PLANEANGLEUNIT.,$,.RADIAN.)")]
    ua = w.add("IFCUNITASSIGNMENT((" + ",".join(f"#{u}" for u in units) + "))")
    proj = w.add(f"IFCPROJECT('{_ifc_guid('project')}',$,{_step_str(project)},$,$,$,$,(#{ctx}),#{ua})")
    sp = w.place()
    site_rep = "$"
    if site.get("footprint"):
        pts = [tuple(map(float, p[:2])) for p in site["footprint"]]
        pts.append(pts[0]) if pts[0] != pts[-1] else None
        curve = w.add("IFCPOLYLINE((" + ",".join(f"#{w.point(x, y)}" for x, y in pts) + "))")
        cs = w.add(f"IFCGEOMETRICCURVESET((#{curve}))")
        rep = w.add(f"IFCSHAPEREPRESENTATION(#{ctx},'FootPrint','GeometricCurveSet',(#{cs}))")
        site_rep = f"#{w.add(f'IFCPRODUCTDEFINITIONSHAPE($,$,(#{rep}))')}"
    sid = w.add(f"IFCSITE('{_ifc_guid('site')}',$,{_step_str(site.get('name', 'Site'))},$,$,#{sp},{site_rep},$,.ELEMENT.,$,$,$,$,$)")
    w.psets(sid, site.get("psets", {}), "site")
    w.add(f"IFCRELAGGREGATES('{_ifc_guid('agg-project')}',$,$,$,#{proj},(#{sid}))")
    bids = []
    for i, b in enumerate(buildings):
        body = _ifc_body(w, ctx, b["footprint"], float(b["height"]), float(b.get("elevation", 0.0)))
        pl = w.place(parent=sp)
        desc = _step_str(b["description"]) if b.get("description") else "$"
        bid = w.add(f"IFCBUILDING('{_ifc_guid('b%d' % i + str(b['name']))}',$,{_step_str(b['name'])},{desc},$,#{pl},#{body},$,.ELEMENT.,$,$,$)")
        w.psets(bid, b.get("psets", {}), f"b{i}{b['name']}")
        bids.append(bid)
    if bids:
        w.add(f"IFCRELAGGREGATES('{_ifc_guid('agg-site')}',$,$,$,#{sid},(" + ",".join(f"#{x}" for x in bids) + "))")
    eids = []
    for i, e in enumerate(elements or []):
        body = _ifc_body(w, ctx, e["footprint"], float(e["height"]), float(e.get("elevation", 0.0)))
        pl = w.place(parent=sp)
        cls = e.get("ifc_class", "IfcBuildingElementProxy").upper()
        eid = w.add(f"{cls}('{_ifc_guid('e%d' % i + str(e['name']))}',$,{_step_str(e['name'])},$,$,#{pl},#{body},$,$)")
        w.psets(eid, e.get("psets", {}), f"e{i}{e['name']}")
        eids.append(eid)
    if eids:
        w.add(f"IFCRELCONTAINEDINSPATIALSTRUCTURE('{_ifc_guid('contain')}',$,$,$,(" + ",".join(f"#{x}" for x in eids) + f"),#{sid})")
    import datetime
    head = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('ViewDefinition [ReferenceView_V1.2]'),'2;1');\n"
            f"FILE_NAME({_step_str(Path(path).name)},'{datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')}',(''),(''),"
            "'ple_helpers','ple_helpers','');\nFILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n")
    text = head + "".join(f"#{i}={line};\n" for i, line in enumerate(w.lines, 1)) + "ENDSEC;\nEND-ISO-10303-21;\n"
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="ascii")
    ifc_inspect(path)                                    # read it back: a file that does not parse is an error now, not at grading
    return path


def _step_statements(text: str):
    """(#id, TYPE, argument text) of every entity, splitting on ';' only outside quoted strings."""
    i, n, start, quote = 0, len(text), 0, False
    data_at = text.find("DATA;")
    i = start = data_at + 5 if data_at != -1 else 0
    while i < n:
        c = text[i]
        if c == "'":
            quote = not quote
        elif c == ";" and not quote:
            stmt = text[start:i].strip()
            m = re.match(r"#(\d+)\s*=\s*([A-Za-z0-9_]+)\s*\((.*)\)\s*$", stmt, re.S)
            if m:
                yield int(m.group(1)), m.group(2).upper(), m.group(3)
            start = i + 1
        i += 1


def _step_split(s: str) -> list[str]:
    args, depth, cur, quote, i = [], 0, [], False, 0
    while i < len(s):
        ch = s[i]
        if ch == "'":
            quote = not quote
        if not quote and ch == "(":
            depth += 1
        elif not quote and ch == ")":
            depth -= 1
        if ch == "," and depth == 0 and not quote:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    args.append("".join(cur).strip())
    return args


def _step_text(a: str) -> str:
    m = re.match(r"^(?:[A-Z0-9_]+\()?'(.*)'\)?$", a.strip(), re.S)
    if not m:
        return a.strip()
    s = m.group(1).replace("''", "'")
    s = re.sub(r"\\X2\\([0-9A-F]+)\\X0\\", lambda k: "".join(chr(int(k.group(1)[j:j + 4], 16)) for j in range(0, len(k.group(1)), 4)), s)
    return s.replace("\\\\", "\\")


def _step_value(a: str):
    """A typed IFC property value as a Python value: IFCINTEGER -> int, IFCREAL -> float, IFCBOOLEAN -> bool, otherwise text."""
    m = re.match(r"^\s*(IFC[A-Z]+)\((.*)\)\s*$", a, re.S)
    if m:
        typ, inner = m.group(1), m.group(2).strip()
        try:
            if typ == "IFCINTEGER":
                return int(inner)
            if typ in ("IFCREAL", "IFCPOSITIVELENGTHMEASURE", "IFCLENGTHMEASURE", "IFCNUMERICMEASURE"):
                return float(inner)
            if typ == "IFCBOOLEAN":
                return inner.upper() == ".T."
        except ValueError:
            pass
    return _step_text(a)


def ifc_inspect(path: str) -> dict:
    """What a reader sees in an IFC file written as STEP text: schema, project, site (name, property sets), every IfcBuilding / element with its
    extruded footprint, height and property sets, and any '#n' reference that points nowhere. Raises ValueError when the file is not
    well-formed STEP, so it doubles as the parse gate."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    if not text.lstrip().startswith("ISO-10303-21") or "END-ISO-10303-21" not in text:
        raise ValueError("ifc_inspect: not a STEP file (needs ISO-10303-21; ... END-ISO-10303-21;)")
    ents = {i: (t, a) for i, t, a in _step_statements(text)}
    if not ents:
        raise ValueError("ifc_inspect: no entities found")
    dangling = sorted({r for t, a in ents.values() for r in re.findall(r"#(\d+)", re.sub(r"'(?:[^']|'')*'", "''", a)) if int(r) not in ents})
    schema = re.search(r"FILE_SCHEMA\(\('([^']+)'\)\)", text)

    def pts(poly_id):
        _, a = ents[poly_id]
        return [[float(v) for v in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", ents[int(r)][1])[:2]]
                for r in re.findall(r"#(\d+)", a)]

    psets_of: dict[int, dict] = {}
    for i, (t, a) in ents.items():
        if t == "IFCRELDEFINESBYPROPERTIES":
            args = _step_split(a)
            ps = ents.get(int(args[5].lstrip("#")))
            if ps and ps[0] == "IFCPROPERTYSET":
                pa = _step_split(ps[1])
                props = {}
                for r in re.findall(r"#(\d+)", pa[4]):
                    t2, a2 = ents[int(r)]
                    if t2 == "IFCPROPERTYSINGLEVALUE":
                        sa = _step_split(a2)
                        props[_step_text(sa[0])] = _step_value(sa[2])
                for o in re.findall(r"#(\d+)", args[4]):
                    psets_of.setdefault(int(o), {})[_step_text(pa[2])] = props

    def solid_of(shape_id):
        _, a = ents[shape_id]
        for r in re.findall(r"#(\d+)", a):
            if ents[int(r)][0] == "IFCSHAPEREPRESENTATION":
                for q in re.findall(r"#(\d+)", _step_split(ents[int(r)][1])[3]):
                    if ents[int(q)][0] == "IFCEXTRUDEDAREASOLID":
                        sa = _step_split(ents[int(q)][1])
                        prof = _step_split(ents[int(sa[0].lstrip("#"))][1])
                        z0 = [float(v) for v in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", ents[int(re.findall(r"#(\d+)", ents[int(sa[1].lstrip('#'))][1])[0])][1])]
                        return {"footprint": pts(int(prof[2].lstrip("#"))), "height": float(sa[3]), "z0": z0[2] if len(z0) > 2 else 0.0}
        return None

    out = {"schema": schema.group(1) if schema else None, "entities": len(ents), "dangling_refs": [int(d) for d in dangling],
           "project": None, "site": None, "buildings": [], "elements": []}
    for i, (t, a) in ents.items():
        args = _step_split(a)
        if t == "IFCPROJECT":
            out["project"] = _step_text(args[2])
        elif t == "IFCSITE":
            out["site"] = {"name": _step_text(args[2]), "psets": psets_of.get(i, {})}
        elif t in ("IFCBUILDING", "IFCBUILDINGELEMENTPROXY") or t.startswith("IFC") and t.endswith("ELEMENT") and len(args) >= 7:
            rep = args[6]
            item = {"class": t, "name": _step_text(args[2]), "psets": psets_of.get(i, {}), "solid": solid_of(int(rep.lstrip("#"))) if rep.startswith("#") else None}
            out["buildings" if t == "IFCBUILDING" else "elements"].append(item)
    return out
