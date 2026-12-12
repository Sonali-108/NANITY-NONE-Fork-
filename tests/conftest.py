"""Shared fixtures: the drawing and mesh files that the file-based worked examples name."""
import pytest

def _dxf(entities):
    return "0\nSECTION\n2\nENTITIES\n" + "".join(entities) + "0\nENDSEC\n0\nEOF\n"

def _line(x1, y1, x2, y2, layer="WALL"):
    return f"0\nLINE\n8\n{layer}\n10\n{x1}\n20\n{y1}\n11\n{x2}\n21\n{y2}\n"

def _circle(x, y, r, layer="HOLE"):
    return f"0\nCIRCLE\n8\n{layer}\n10\n{x}\n20\n{y}\n40\n{r}\n"

def _box_stl(x0, y0, z0, dx, dy, dz):
    p = lambda i, j, k: (x0 + i * dx, y0 + j * dy, z0 + k * dz)
    quads = [[p(0,0,0), p(0,1,0), p(1,1,0), p(1,0,0)], [p(0,0,1), p(1,0,1), p(1,1,1), p(0,1,1)],
             [p(0,0,0), p(1,0,0), p(1,0,1), p(0,0,1)], [p(0,1,0), p(0,1,1), p(1,1,1), p(1,1,0)],
             [p(0,0,0), p(0,0,1), p(0,1,1), p(0,1,0)], [p(1,0,0), p(1,1,0), p(1,1,1), p(1,0,1)]]
    out = "solid box\n"
    for a, b, c, d in quads:
        for tri in ((a, b, c), (a, c, d)):
            out += "facet normal 0 0 0\nouter loop\n" + "".join("vertex %g %g %g\n" % v for v in tri) + "endloop\nendfacet\n"
    return out + "endsolid box\n"

FILES = {
    "plan_rev_a.dxf": _dxf([_line(0, 0, 4000, 0), _circle(100, 100, 11)]),
    "plan_rev_b.dxf": _dxf([_line(0, 0, 4500, 0), _circle(100, 100, 11)]),
    "block_a.stl": _box_stl(0, 0, 0, 2, 3, 4),
    "block_b.stl": _box_stl(5, 0, 0, 1, 1, 1),
}


@pytest.fixture
def sample_files(tmp_path, monkeypatch):
    for name, text in FILES.items():
        (tmp_path / name).write_text(text)
    monkeypatch.chdir(tmp_path)
