"""qa/png.py copia la paleta del mapa por eventos para que la sonda de aire reconozca sus celdas: tiene que seguir igual a eventosPrimitive.js."""
import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "qa"))
import png  # noqa: E402

JS = (RAIZ / "web" / "src" / "lib" / "eventosPrimitive.js").read_text(encoding="utf-8")


def _rgb(txt):
    return tuple(int(v) for v in txt.split(","))


def test_paleta_de_seis_escalones_igual_al_front():
    bloque = JS[JS.index("const PALETA = ["):]
    bloque = bloque[:bloque.index("];")]
    js = [(_rgb(c), float(a)) for c, a in re.findall(r"color: '([\d,]+)', alfa: ([\d.]+)", bloque)]
    assert js == [(c, a) for _, c, a in png.PALETA]


def test_degrade_continuo_igual_al_front():
    bloque = JS[JS.index("const STOPS_CONTINUA = ["):]
    bloque = bloque[:bloque.index("];")]
    js = [(float(at), tuple(int(v) for v in c.split(",")), float(a))
          for at, c, a in re.findall(r"at: ([\d.]+), c: \[([\d, ]+)\], a: ([\d.]+)", bloque)]
    assert js == [(at, c, a) for at, c, a in png.STOPS_CONTINUA]
    assert "const N_LIMPIO = 128;" in JS and png.N_LUT == 128


def test_el_fondo_es_negro_y_las_celdas_se_calculan_sobre_el():
    assert png.FONDO == (0, 0, 0)
    assert png.sobre((12, 20, 108), 0.95) == (11, 19, 103)
    assert len(png.lut_continua()) == png.N_LUT and png.lut_continua()[0] == png.sobre((12, 20, 108), 0.95)
