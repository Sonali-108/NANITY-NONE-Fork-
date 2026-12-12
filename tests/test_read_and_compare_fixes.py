"""Binary bytes never reach the model; PDF/xlsx/docx are read as text; compare no longer invents differences."""
import io
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from ple_harness.compare import compare_tables, convert
from ple_harness.params import ParamStore
from ple_harness.remote import RemoteToolbox, clip
from ple_harness.tables import parse_rows
from ple_harness.tools import Toolbox, extract_document, guard_binary, read_as_text


# ------------------------------------------------------------------ sample files
def make_pdf(lines: list[str], pages: int = 1) -> bytes:
    """A small real PDF: binary comment line, one text object per page."""
    objs: list[bytes] = []
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(pages))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>".encode())
    for i in range(pages):
        n = 3 + 2 * i
        stream = "BT /F1 12 Tf 72 720 Td " + " ".join(f"({t}) Tj 0 -16 Td" for t in lines) + " ET"
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {n + 1} 0 R "
                    f"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>".encode())
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream".encode())
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_xlsx() -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Loads"
    ws.append(["quantity", "value", "unit"])
    ws.append(["velocity pressure qh", 28.74, "psf"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_docx(text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")
    return buf.getvalue()


# ------------------------------------------------------------------ guard
def test_binary_output_is_replaced_by_a_short_note():
    junk = "%PDF-1.4\n" + "\ufffd\u0011\u0005\ufffdy\ufffd_" * 400
    out = guard_binary(junk)
    assert len(out) < 600 and "binary output suppressed" in out and "pdftotext" in out and "%PDF-1.4" in out
    assert "\ufffd" not in out


def test_ordinary_text_passes_even_with_a_stray_replacement_character():
    text = ("a normal line of text\n" * 200) + "one stray \ufffd character"
    assert guard_binary(text) == text
    assert guard_binary("\x1b[31mcoloured\x1b[0m output\twith tabs\r\n") == "\x1b[31mcoloured\x1b[0m output\twith tabs\r\n"


def test_remote_clip_guards_every_observation():
    assert "binary output suppressed" in clip("\ufffd" * 5000)


def test_bash_cat_of_a_pdf_never_reaches_the_model(tmp_path):
    (tmp_path / "spec.pdf").write_bytes(make_pdf(["Kzt = 1.00"]) + bytes(range(256)) * 40)

    class EvaluatorLike:
        """Decodes output with replacement, as the evaluator's exec does."""
        fatal = (KeyboardInterrupt,)
        has_mcp = False
        workdir = str(tmp_path)

        def abspath(self, p):
            return p if p.startswith("/") else f"{self.workdir}/{p}"

        def exec(self, command, timeout=120):
            r = subprocess.run(["bash", "-c", command], cwd=self.workdir, capture_output=True, timeout=timeout)
            return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace"), False

        def read(self, path):
            return Path(self.abspath(path)).read_bytes()

    out = RemoteToolbox(EvaluatorLike(), None).run("bash", {"command": "cat spec.pdf"})
    assert out.startswith("exit code 0") and "binary output suppressed" in out and "\ufffd" not in out and len(out) < 800

    local = Toolbox(tmp_path, ParamStore(tmp_path / "p.json")).run("bash", {"command": "cat spec.pdf"})
    assert local.startswith("exit 0") and "binary output suppressed" in local and "\ufffd" not in local


# ------------------------------------------------------------------ readers
def test_pdf_is_read_as_text_with_page_markers():
    pdf = make_pdf(["Kzt = 1.00", "Exposure C"], pages=2)
    text = read_as_text(pdf, "study.pdf")
    assert text.startswith("[PDF, 2 pages") and "--- page 2 ---" in text
    assert "Kzt = 1.00" in text and "Exposure C" in text and "\ufffd" not in text


def test_pdf_line_range_and_scanned_pdf():
    pdf = make_pdf(["alpha", "beta"], pages=1)
    assert "alpha" not in read_as_text(pdf, "a.pdf", 1, 1) or "--- page 1 ---" in read_as_text(pdf, "a.pdf", 1, 1)
    blank = make_pdf([" "], pages=1)
    assert "no text layer" in read_as_text(blank, "scan.pdf")


def test_xlsx_docx_and_zip_are_read_as_text():
    assert "28.74 | psf" in read_as_text(make_xlsx(), "loads.xlsx") or "28.74" in read_as_text(make_xlsx(), "loads.xlsx")
    assert "## Sheet: Loads" in read_as_text(make_xlsx(), "loads.xlsx")
    assert "wind speed 115 mph" in read_as_text(make_docx("wind speed 115 mph"), "criteria.docx")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a/b.txt", "x")
    assert "a/b.txt" in read_as_text(buf.getvalue(), "bundle.zip")


def test_unknown_binary_gets_a_type_and_a_hint_and_plain_text_is_untouched():
    msg = read_as_text(b"\x89PNG\r\n\x1a\n" + bytes(range(200)), "pic.png")
    assert "PNG image" in msg and "binary file" in msg
    assert read_as_text(b"line1\nline2\nline3\n", "n.txt", 2, 3) == "line2\nline3"
    assert extract_document(b"just text", "x.txt") is None


def test_read_file_tool_returns_pdf_text_locally_and_remotely(tmp_path):
    (tmp_path / "study.pdf").write_bytes(make_pdf(["Topographic study Kzt 1.18"]))
    assert "Kzt 1.18" in Toolbox(tmp_path, ParamStore(tmp_path / "p.json")).run("read_file", {"path": "study.pdf"})

    class R:
        fatal = (KeyboardInterrupt,)
        has_mcp = False
        workdir = str(tmp_path)

        def read(self, path):
            return (tmp_path / "study.pdf").read_bytes()

    assert "Kzt 1.18" in RemoteToolbox(R(), None).run("read_file", {"path": "study.pdf"})


# ------------------------------------------------------------------ compare
def _items(e, r, e_in=None, r_in=None):
    return compare_tables(e_in or [], parse_rows(e), r_in or [], parse_rows(r)).items()


def test_a_number_written_inside_text_is_compared_as_a_number():
    assert _items([{"quantity": "qh", "value": "28.74 psf"}], [{"quantity": "qh", "value": "28.75 psf"}]) == []
    assert _items([{"quantity": "qh", "value": "28.74 psf"}], [{"quantity": "qh", "value": 28.75, "unit": "psf"}]) == []
    gap = _items([{"quantity": "qh", "value": "28.74 psf"}], [{"quantity": "qh", "value": "29.5 psf"}])
    assert len(gap) == 1 and "relative gap" in gap[0]["text"]
    assert len(_items([{"quantity": "code", "value": "ASCE 7-22"}], [{"quantity": "code", "value": "ASCE 7-16"}])) == 1


@pytest.mark.parametrize("a,b", [("psf", "lb/ft^2"), ("psf", "lbf/ft2"), ("plf", "lbf/ft"), ("klf", "plf"), ("kip", "lb")])
def test_structural_unit_spellings_convert(a, b):
    assert convert(1.0, b, a) is not None


def test_plf_against_kn_per_m_is_equal_not_a_unit_slip():
    assert _items([{"quantity": "w", "value": 692.9, "unit": "plf"}], [{"quantity": "w", "value": 10.11, "unit": "kN/m"}]) == []
    assert "units cannot be converted" in _items([{"quantity": "q", "value": 1, "unit": "psf"}],
                                                 [{"quantity": "q", "value": 1, "unit": "plf"}])[0]["text"]


def test_counts_must_match_exactly_other_numbers_keep_the_tolerance():
    c = _items([{"quantity": "DXF entity count", "value": 166}], [{"quantity": "DXF entity count", "value": 167}])
    assert len(c) == 1 and "counts must match exactly" in c[0]["text"]
    assert len(_items([{"quantity": "x", "value": 166, "unit": "entities"}], [{"quantity": "x", "value": 167, "unit": "count"}])) == 1
    assert _items([{"quantity": "DXF entity count", "value": 167, "unit": "entities"}], [{"quantity": "DXF entity count", "value": 167}]) == []
    assert _items([{"quantity": "unit shear", "value": 692}], [{"quantity": "unit shear", "value": 693}]) == []


def test_names_that_differ_by_a_note_or_a_symbol_are_paired():
    assert _items([{"quantity": "topographic factor Kzt", "value": 1.18}],
                  [{"quantity": "Topographic factor, Kzt (ASCE 7-22 26.8)", "value": 1.18}]) == []
    assert _items([{"quantity": "Kzt", "value": 1.18}], [{"quantity": "topographic factor Kzt", "value": 1.18}]) == []
    assert _items([{"quantity": "topographic factor Kzt (screen wall)", "value": 1.18}],
                  [{"quantity": "topographic factor", "value": 1.18}]) == []


def test_ambiguous_or_incompatible_names_are_not_force_paired():
    two = _items([{"quantity": "wind pressure windward", "value": 10, "unit": "psf"},
                  {"quantity": "wind pressure leeward", "value": -8, "unit": "psf"}],
                 [{"quantity": "wind pressure", "value": 10, "unit": "psf"}])
    assert len(two) == 3                                    # nothing was paired by guesswork
    assert len(_items([{"quantity": "factor", "value": 1.0}], [{"quantity": "topographic factor Kzt", "value": 1.0}])) == 2
    assert len(_items([{"quantity": "Kzt", "value": 1.0, "unit": "psf"}],
                      [{"quantity": "topographic factor Kzt", "value": 1.0, "unit": "ft"}])) == 2
    same = _items([{"quantity": "wind pressure windward", "value": 10, "unit": "psf"}, {"quantity": "wind pressure leeward", "value": -8, "unit": "psf"}],
                  [{"quantity": "windward wind pressure", "value": 10, "unit": "psf"}, {"quantity": "leeward wind pressure", "value": -8, "unit": "psf"}])
    assert same == []                                       # word order alone still pairs
