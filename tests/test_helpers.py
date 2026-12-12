"""ple_helpers: the builders that cannot be misused and the readers that measure real files (B9, B13, P1)."""
import struct
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ple_harness"))
import ple_helpers as h                                                    # noqa: E402

IFC = """ISO-10303-21;
DATA;
#1=IFCCARTESIANPOINT((0.,0.,0.));
#2=IFCDIRECTION((0.,0.,1.));
#3=IFCDIRECTION((1.,0.,0.));
#4=IFCAXIS2PLACEMENT3D(#1,#2,#3);
#5=IFCLOCALPLACEMENT($,#4);
#6=IFCCARTESIANPOINT((100.,50.,0.));
#7=IFCAXIS2PLACEMENT3D(#6,$,$);
#8=IFCLOCALPLACEMENT(#5,#7);
#9=IFCCARTESIANPOINT((10.,0.,0.));
#10=IFCDIRECTION((0.,1.,0.));
#11=IFCAXIS2PLACEMENT3D(#9,#2,#10);
#12=IFCLOCALPLACEMENT(#8,#11);
#13=IFCCARTESIANPOINT((0.,0.));
#14=IFCCARTESIANPOINT((20.,0.));
#15=IFCPOLYLINE((#13,#14));
#16=IFCSHAPEREPRESENTATION($,'Axis','Curve2D',(#15));
#17=IFCPRODUCTDEFINITIONSHAPE($,$,(#16));
#18=IFCWALLSTANDARDCASE('g1',$,'Wall A',$,$,#12,#17,$);
#19=IFCCARTESIANPOINT((0.,0.,0.));
#20=IFCAXIS2PLACEMENT3D(#19,$,$);
#21=IFCLOCALPLACEMENT(#8,#20);
#22=IFCCARTESIANPOINT((40.,0.));
#23=IFCPOLYLINE((#13,#22));
#24=IFCSHAPEREPRESENTATION($,'Axis','Curve2D',(#23));
#25=IFCPRODUCTDEFINITIONSHAPE($,$,(#24));
#26=IFCWALL('g2',$,'Wall B',$,$,#21,#25,$,.STANDARD.);
#27=IFCWALL('g3',$,'Wall C no axis',$,$,#21,$,$,.STANDARD.);
#28=IFCDOOR('g4',$,'Door 1',$,$,#21,$,$,2.1,0.9);
#29=IFCBUILDINGSTOREY('g5',$,'Level 1',$,$,#21,$,$,.ELEMENT.,12.5);
#30=IFCSIUNIT(*,.LENGTHUNIT.,.MILLI.,.METRE.);
#99=IFCCARTESIANPOINT((9999.,9999.,0.));
ENDSEC;
END-ISO-10303-21;
"""


def test_ifc_walls_are_placed_in_world_coordinates_not_read_from_raw_points(tmp_path):
    f = tmp_path / "m.ifc"
    f.write_text(IFC)
    s = h.ifc_summary(str(f))
    assert s["wall_count"] == 3 and s["walls_without_axis"] == 1 and s["length_unit"] == "millimetre"
    a = next(w for w in s["walls"] if w["name"] == "Wall A")
    assert a["axis"] == [(110.0, 50.0, 0.0), (110.0, 70.0, 0.0)] and a["length"] == 20.0        # rotated 90 degrees, building at (100, 50)
    b = next(w for w in s["walls"] if w["name"] == "Wall B")
    assert b["axis"] == [(100.0, 50.0, 0.0), (140.0, 50.0, 0.0)] and b["length"] == 40.0
    e = s["extents"]
    assert (e["xmin"], e["xmax"], e["ymin"], e["ymax"]) == (100.0, 140.0, 50.0, 70.0)           # the stray point #99 plays no part
    assert s["storeys"] == [{"id": 29, "name": "Level 1", "elevation": 12.5}] and [d["name"] for d in s["doors"]] == ["Door 1"]


def test_ifc_that_is_not_step_is_refused(tmp_path):
    f = tmp_path / "x.ifc"
    f.write_text("hello")
    with pytest.raises(ValueError, match="no STEP entities"):
        h.ifc_summary(str(f))


def ply(path, pts, fmt):
    header = f"ply\nformat {fmt} 1.0\nelement vertex {len(pts)}\nproperty float x\nproperty float y\nproperty float z\nend_header\n"
    if fmt == "ascii":
        path.write_text(header + "\n".join(" ".join(map(str, p)) for p in pts) + "\n")
    else:
        path.write_bytes(header.encode() + b"".join(struct.pack("<fff", *p) for p in pts))


@pytest.mark.parametrize("fmt", ["ascii", "binary_little_endian"])
def test_ply_extents_and_robust_extents_ignore_a_stray_point(tmp_path, fmt):
    pts = [(x * 1.0, y * 1.0, 10.0 + (x % 2)) for x in range(0, 101) for y in range(0, 61)] + [(5000.0, 5000.0, 5000.0)]
    f = tmp_path / "s.ply"
    ply(f, pts, fmt)
    s = h.ply_summary(str(f))
    assert s["points"] == len(pts) and s["extents_xy"]["width"] == 5000.0               # the raw extent is wrecked by one point
    assert s["robust_extents_xy"]["width"] == pytest.approx(100, abs=2) and s["robust_extents_xy"]["depth"] == pytest.approx(60, abs=2)
    assert sum(b["points"] for b in s["z_histogram"]) == len(pts)


def test_ply_without_xyz_or_header_is_refused(tmp_path):
    (tmp_path / "a.ply").write_text("not a ply")
    with pytest.raises(ValueError, match="not a PLY"):
        h.ply_summary(str(tmp_path / "a.ply"))


def test_compare_extents_flags_the_source_that_disagrees():
    ok = h.compare_extents(ifc={"width": 240, "depth": 140}, scan={"width": 241, "depth": 139})
    assert ok["agree"] is True
    bad = h.compare_extents(ifc={"width": 240, "depth": 140}, dxf={"width": 220, "depth": 140})
    assert bad["agree"] is False and bad["sources"]["dxf"]["gap_width"] == pytest.approx(0.0833, abs=1e-3)
    with pytest.raises(ValueError):
        h.compare_extents(ifc={"width": 1, "depth": 1})


def test_dxf_writer_and_reader_round_trip_with_layers_and_the_right_text_api(tmp_path):
    pytest.importorskip("ezdxf")
    f = tmp_path / "a.dxf"
    h.write_dxf(str(f), {"WALLS": 1, "ANNOT": 3}, [
        {"type": "polyline", "layer": "WALLS", "points": [(0, 0), (240, 0), (240, 140), (0, 140)], "closed": True},
        {"type": "text", "layer": "ANNOT", "text": "240 ft", "pos": (100, -5), "height": 4}], units="ft")
    s = h.dxf_summary(str(f))
    assert s["layers"]["WALLS"]["extents"]["width"] == 240 and s["layers"]["WALLS"]["extents"]["depth"] == 140
    assert s["layers"]["ANNOT"]["entities"] == 1 and "240 ft" in s["texts"] and s["units_code"] == 2
    with pytest.raises(ValueError, match="not in layers"):
        h.write_dxf(str(f), {"WALLS": 1}, [{"type": "line", "layer": "OTHER", "start": (0, 0), "end": (1, 1)}])
    with pytest.raises(ValueError, match="unknown entity"):
        h.write_dxf(str(f), {"WALLS": 1}, [{"type": "arc", "layer": "WALLS"}])


def test_xlsx_writer_keeps_names_and_refuses_ragged_rows(tmp_path):
    pytest.importorskip("openpyxl")
    import openpyxl
    f = tmp_path / "r.xlsx"
    h.write_xlsx(str(f), {"Register": {"columns": ["Document", "Clause", "Value"], "rows": [["ASCE 7", "26.5", 115]]}})
    ws = openpyxl.load_workbook(f)["Register"]
    assert [c.value for c in ws[1]] == ["Document", "Clause", "Value"] and ws["C2"].value == 115
    with pytest.raises(ValueError, match="cells for 3 columns"):
        h.write_xlsx(str(f), {"Register": {"columns": ["a", "b", "c"], "rows": [[1, 2]]}})
    with pytest.raises(ValueError, match="not a valid sheet name"):
        h.write_xlsx(str(f), {"a/b": {"columns": ["x"], "rows": []}})


def test_pdf_writer_makes_a_readable_file_and_refuses_an_empty_section(tmp_path):
    pytest.importorskip("reportlab")
    f = tmp_path / "c.pdf"
    h.write_pdf(str(f), "Calculations", [("Wind", ["q = 0.00256 Kz V^2", {"table": [["x", "y"], [1, 2]]}])])
    assert f.read_bytes().startswith(b"%PDF") and f.stat().st_size > 1000
    with pytest.raises(ValueError, match="is empty"):
        h.write_pdf(str(f), "T", [("Empty", [])])


def test_zip_packer_enforces_the_exact_file_list(tmp_path):
    for n in ("a.md", "b.md", "extra.txt"):
        (tmp_path / n).write_text(n)
    z = tmp_path / "submission.zip"
    h.pack_zip(str(z), [str(tmp_path / "a.md"), str(tmp_path / "b.md")], exact=["a.md", "b.md"])
    assert sorted(zipfile.ZipFile(z).namelist()) == ["a.md", "b.md"]
    z2 = tmp_path / "bad.zip"
    with pytest.raises(ValueError, match="extra \\['extra.txt'\\]"):
        h.pack_zip(str(z2), [str(tmp_path / n) for n in ("a.md", "b.md", "extra.txt")], exact=["a.md", "b.md"])
    assert not z2.exists()                                                                   # nothing was written


# ------------------------------------------------------------------ cheap hardening: sheets, write_xlsx formats, check_submission
def test_write_xlsx_accepts_a_plain_list_of_rows_and_the_dict_form(tmp_path):
    import openpyxl
    f = tmp_path / "both.xlsx"
    h.write_xlsx(str(f), {"As list": [["a", "b"], [1, 2], [3, 4]],
                          "As dict": {"columns": ["a", "b"], "rows": [[5, 6]]}})
    wb = openpyxl.load_workbook(f)
    assert [[c.value for c in r] for r in wb["As list"].iter_rows()] == [["a", "b"], [1, 2], [3, 4]]
    assert [[c.value for c in r] for r in wb["As dict"].iter_rows()] == [["a", "b"], [5, 6]]


def test_write_xlsx_rejects_bad_list_forms(tmp_path):
    with pytest.raises(ValueError, match="empty list"):
        h.write_xlsx(str(tmp_path / "x.xlsx"), {"S": []})
    with pytest.raises(ValueError, match="cells for"):
        h.write_xlsx(str(tmp_path / "x.xlsx"), {"S": [["a", "b"], [1]]})
    with pytest.raises(ValueError, match="list of rows or a dict"):
        h.write_xlsx(str(tmp_path / "x.xlsx"), {"S": "nope"})


def _workbook(path, sheets):
    import openpyxl
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)


def test_thin_sheets_are_a_minor_warning_not_a_stub_failure(tmp_path):
    from ple_harness.stubs import scan_path, xlsx_sheet_problems
    f = tmp_path / "book.xlsx"
    _workbook(f, {"Good": [["a"], [1]], "HeaderOnly": [["a", "b"]], "Blank": [[None, None], [" ", ""]]})
    found = xlsx_sheet_problems(f, "book.xlsx")
    assert any("'HeaderOnly'" in x for x in found) and any("'Blank'" in x for x in found)
    assert not any("'Good'" in x for x in found)
    assert scan_path(f, "book.xlsx") == []            # not a blocking stub finding
    ok = tmp_path / "ok.xlsx"
    _workbook(ok, {"Good": [["a"], [1]]})
    assert xlsx_sheet_problems(ok, "ok.xlsx") == []


def test_check_submission_script_reads_zips_and_folders(tmp_path):
    import subprocess, sys, zipfile
    root = Path(__file__).resolve().parent.parent
    _workbook(tmp_path / "full.xlsx", {"S": [["a"], [1]]})
    _workbook(tmp_path / "thin.xlsx", {"S": [["a"]]})
    good, bad = tmp_path / "good.zip", tmp_path / "bad.zip"
    with zipfile.ZipFile(good, "w") as z:
        z.write(tmp_path / "full.xlsx", "out/full.xlsx")
    with zipfile.ZipFile(bad, "w") as z:
        z.write(tmp_path / "full.xlsx", "out/full.xlsx"); z.write(tmp_path / "thin.xlsx", "out/thin.xlsx")
        z.writestr("out/empty.txt", "")
    run = lambda p: subprocess.run([sys.executable, str(root / "check_submission.py"), str(p)], capture_output=True, text=True)
    r_good, r_bad = run(good), run(bad)
    assert r_good.returncode == 0 and "ok" in r_good.stdout
    assert r_bad.returncode == 1 and "thin.xlsx: sheet 'S' has 1" in r_bad.stdout and "empty.txt: zip member is empty" in r_bad.stdout
    assert run(tmp_path / "missing.zip").returncode == 2


def test_writer_prompts_carry_the_one_sheet_at_a_time_rule():
    from ple_harness import instructions as ins
    for text in (ins.WRITER_SYSTEM, ins.RAW_STEP_SYSTEM):
        assert "ONE sheet at a time" in text and "Never overwrite a deliverable that already holds data" in text


# ------------------------------------------------------------------ Word documents and IFC text files
def _well_formed(path):
    import xml.dom.minidom
    with zipfile.ZipFile(path) as z:
        for n in z.namelist():
            if n.endswith((".xml", ".rels")):
                xml.dom.minidom.parseString(z.read(n))


def _template(path):
    body = ('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Materials Acceptance Record</w:t></w:r></w:p>'
            '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Project: </w:t></w:r><w:r><w:t>{{PRO</w:t></w:r><w:r><w:t>JECT}}</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Date: [DATE]</w:t></w:r></w:p>'
            '<w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="4000"/><w:gridCol w:w="4000"/></w:tblGrid>'
            '<w:tr><w:tc><w:p><w:r><w:t>Test</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>Result</w:t></w:r></w:p></w:tc></w:tr>'
            '<w:tr><w:tc><w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>y</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
            '<w:p><w:r><w:t>Reviewer block</w:t></w:r></w:p>')
    doc = (f'<?xml version="1.0" encoding="UTF-8"?><w:document {h._W_NS}><w:body>{body}'
           '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:body></w:document>')
    styles = f'<?xml version="1.0"?><w:styles {h._W_NS}><w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/></w:style></w:styles>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", "<Types xmlns='http://schemas.openxmlformats.org/package/2006/content-types'/>")
        z.writestr("word/document.xml", doc)
        z.writestr("word/styles.xml", styles)
        z.writestr("word/header1.xml", f'<w:hdr {h._W_NS}><w:p><w:r><w:t>Record [DATE]</w:t></w:r></w:p></w:hdr>')


def test_write_docx_reads_back_and_is_well_formed(tmp_path):
    f = tmp_path / "new.docx"
    h.write_docx(str(f), [("title", "Determination"), ("h1", "Basis"), ("p", "Fill & slab <A>"), ("bullets", ["one", "two"]),
                          ("table", {"columns": ["Test", "RC %"], "rows": [["T1", 94.9], ["T2", 99.0]]}),
                          {"type": "b", "text": "Not accepted"}])
    _well_formed(f)
    blocks = h.docx_text(str(f))
    texts = [b.get("text") for b in blocks if b["kind"] == "p"]
    assert "Fill & slab <A>" in texts and "\u2022 one" in texts and "Not accepted" in texts
    assert [b for b in blocks if b["kind"] == "table"][0]["rows"] == [["Test", "RC %"], ["T1", "94.9"], ["T2", "99.0"]]
    assert next(b for b in blocks if b.get("text") == "Basis")["style"] == "Heading1"


def test_docx_fill_replaces_split_placeholders_in_body_and_header_and_reports_misses(tmp_path):
    t, o = tmp_path / "t.docx", tmp_path / "o.docx"
    _template(t)
    r = h.docx_fill(str(t), str(o), {"{{PROJECT}}": "Birchwood Village", "[DATE]": "2026-07-10", "{{NOPE}}": "x"})
    assert r["missing"] == ["{{NOPE}}"] and r["replaced"] == {"{{PROJECT}}": 1, "[DATE]": 2}
    _well_formed(o)
    texts = [b.get("text") for b in h.docx_text(str(o)) if b["kind"] == "p"]
    assert "Project: Birchwood Village" in texts and "Date: 2026-07-10" in texts
    assert "Record 2026-07-10" in h._para_text(zipfile.ZipFile(o).read("word/header1.xml").decode())
    bold = zipfile.ZipFile(o).read("word/document.xml").decode()
    assert "<w:b/></w:rPr><w:t xml:space=\"preserve\">Project: Birchwood Village" in bold      # first run's formatting kept


def test_docx_append_set_paragraph_and_fill_table_keep_the_template(tmp_path):
    t, a, b, c = tmp_path / "t.docx", tmp_path / "a.docx", tmp_path / "b.docx", tmp_path / "c.docx"
    _template(t)
    h.docx_append(str(t), str(a), [("h1", "Determination"), ("p", "Not accepted.")])
    texts = [x.get("text") for x in h.docx_text(str(a)) if x["kind"] == "p"]
    assert texts[-2:] == ["Determination", "Not accepted."] and texts[0] == "Materials Acceptance Record"
    assert "<w:sectPr>" in zipfile.ZipFile(a).read("word/document.xml").decode().rsplit("Not accepted.", 1)[1]
    h.docx_append(str(t), str(b), [("p", "inserted")], after=0)
    assert [x.get("text") for x in h.docx_text(str(b)) if x["kind"] == "p"][1] == "inserted"
    h.docx_set_paragraph(str(t), str(c), 3 if False else 4, "Reviewer: J. Smith, P.E.")
    assert h.docx_text(str(c))[4]["text"] == "Reviewer: J. Smith, P.E."
    d = tmp_path / "d.docx"
    h.docx_fill_table(str(t), str(d), 0, [["T1", "94.9 %"], ["T2", "99.0 %"], ["T3", "97.4 %"]])
    _well_formed(d)
    rows = [x for x in h.docx_text(str(d)) if x["kind"] == "table"][0]["rows"]
    assert rows == [["Test", "Result"], ["T1", "94.9 %"], ["T2", "99.0 %"], ["T3", "97.4 %"]]
    with pytest.raises(ValueError, match="not a paragraph"):
        h.docx_set_paragraph(str(t), str(c), 3, "x")


def test_write_ifc_round_trips_geometry_property_sets_and_payload(tmp_path):
    f = tmp_path / "model.ifc"
    payload = {"roads": [[[0, 0], [10, 0]]], "note": "a ); b 'quoted'"}
    h.write_ifc(str(f), "Campus", {"name": "Parcel", "footprint": [[0, 0], [100, 0], [100, 80], [0, 80]],
                                   "psets": {"DCD_Networks": {"payload": payload, "version": 2}}},
                [{"name": "Hall 1", "footprint": [[10, 10], [50, 10], [50, 40], [10, 40]], "height": 12.0,
                  "psets": {"DCD_Identity": {"role": "DATA_HALL", "phase": 1, "mw": 4.5, "redundant": True}}},
                 {"name": "Hall 2", "footprint": [[60, 10], [90, 10], [90, 40], [60, 40]], "height": 9, "elevation": 1.5}],
                elements=[{"name": "Berm", "footprint": [[0, 70], [100, 70], [100, 75], [0, 75]], "height": 4.0}])
    info = h.ifc_inspect(str(f))
    assert info["schema"] == "IFC4" and info["dangling_refs"] == [] and info["project"] == "Campus"
    assert [b["name"] for b in info["buildings"]] == ["Hall 1", "Hall 2"]
    b1 = info["buildings"][0]
    assert b1["solid"]["height"] == 12.0 and b1["solid"]["footprint"][:4] == [[10, 10], [50, 10], [50, 40], [10, 40]]
    assert b1["psets"]["DCD_Identity"] == {"role": "DATA_HALL", "phase": 1, "mw": 4.5, "redundant": True}
    assert info["buildings"][1]["solid"]["z0"] == 1.5
    import json
    assert json.loads(info["site"]["psets"]["DCD_Networks"]["payload"]) == payload
    assert info["elements"][0]["name"] == "Berm" and info["elements"][0]["solid"]["height"] == 4.0
    text = f.read_text()
    assert text.startswith("ISO-10303-21;") and "FILE_SCHEMA(('IFC4'));" in text and text.rstrip().endswith("END-ISO-10303-21;")


def test_write_ifc_guids_and_strings_are_valid_step(tmp_path):
    g = h._ifc_guid("x")
    assert len(g) == 22 and g == h._ifc_guid("x") and g[0] in "0123"
    assert h._step_str("it's \u00e9") == "'it''s \\X2\\00E9\\X0\\'"
    f = tmp_path / "m.ifc"
    h.write_ifc(str(f), "P", {"name": "S"}, [{"name": "B \u00fc", "footprint": [[0, 0], [1, 0], [1, 1]], "height": 1}])
    assert h.ifc_inspect(str(f))["buildings"][0]["name"] == "B \u00fc"
    with pytest.raises(ValueError, match="at least 3"):
        h.write_ifc(str(f), "P", {"name": "S"}, [{"name": "B", "footprint": [[0, 0], [1, 0]], "height": 1}])
    f.write_text("not ifc")
    with pytest.raises(ValueError, match="not a STEP file"):
        h.ifc_inspect(str(f))
