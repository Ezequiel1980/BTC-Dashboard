"""exportar_niveles_tp.py: CSV ancho de niveles del mapa para TakeProfit; idempotente, sin mapa viejo, con historia desde el archivo."""
import csv
import json
import lzma
from datetime import datetime, timezone

import pytest

import exportar_niveles_tp as E

AHORA = datetime(2026, 11, 25, 21, 20, tzinfo=timezone.utc)


def _mapa(gen="2026-11-25T21:13:43Z", precio=100.0, largos=None, cortos=None, tf="1h"):
    largos = largos if largos is not None else [(98.0, 5e6), (97.9, 3e6), (90.0, 9e6)]
    cortos = cortos if cortos is not None else [(102.0, 4e6), (110.0, 8e6)]
    f = lambda xs: [{"precio": p, "notional": m, "acumulado": 0.0} for p, m in xs]
    return {"symbol": "BTCUSDT", "generado_at": gen, "precio": precio, "timeframes": {tf: {"acumulados": {"long": f(largos), "short": f(cortos)}}}}


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    datos, salida, arch = tmp_path / "datos", tmp_path / "salida", tmp_path / "arch"
    datos.mkdir()
    monkeypatch.setattr(E, "DATA_DIR", datos)
    monkeypatch.setattr(E, "SALIDA_DIR", salida)
    monkeypatch.setattr(E, "ARCHIVO_DIR", arch)
    return datos, salida, arch


def _escribir(datos, mapa, simbolo="BTCUSDT"):
    (datos / f"liq_eventos_mapa_{simbolo}.json").write_text(json.dumps(mapa), encoding="utf-8")


def test_encabezado_cabe_en_el_limite_de_indie():
    cols = E.encabezado(15)
    assert cols[:2] == ["time", "precio"]
    assert len(cols) - 1 <= 64                        # Indie: hasta 64 campos por fila, sin contar el tiempo
    assert len(set(cols)) == len(cols)


def test_niveles_agrupa_ordena_del_mas_cercano_y_separa():
    largos, cortos = E.niveles_de(_mapa(), n=5, bin_pct=0.25, sep_pct=0.6, rango_pct=20)
    # 98.0 y 97.9 caen pegados: se elige el de más monto y el otro se descarta o se junta; el 90 (a -10 %) sigue
    assert [round(p) for p, _ in largos][-1] == 90
    assert largos[0][0] > largos[-1][0]               # largos: del más cercano (más alto) al más lejano
    assert cortos[0][0] < cortos[-1][0]               # cortos: del más cercano (más bajo) al más lejano
    assert all(abs(a[0] - b[0]) / 100.0 * 100 >= 0.6 for i, a in enumerate(largos) for b in largos[i + 1:])


def test_rango_y_montos_no_positivos_se_descartan():
    m = _mapa(largos=[(70.0, 9e6), (99.0, 0.0), (98.0, 1e6)], cortos=[(140.0, 9e6)])
    largos, cortos = E.niveles_de(m, n=5, rango_pct=20)
    assert [round(p) for p, _ in largos] == [98]
    assert cortos == []


def test_fila_tiene_el_ancho_del_encabezado_y_celdas_vacias_al_final(dirs):
    fila = E.fila_de(_mapa(), n=15)
    assert len(fila) == len(E.encabezado(15))
    assert fila[0] == "2026-11-25T21:13:43Z" and fila[1] == "100"
    assert fila[-1] == "" and fila[-2] == ""          # pocos niveles: las sobrantes quedan vacías (Optional en Indie)


def test_agrega_una_fila_y_es_idempotente(dirs):
    datos, salida, _ = dirs
    _escribir(datos, _mapa())
    assert E.agregar_actual("BTCUSDT", AHORA) == "ok"
    assert E.agregar_actual("BTCUSDT", AHORA) == "ya"
    filas = list(csv.reader((salida / "BTCUSDT.csv").open(encoding="utf-8")))
    assert len(filas) == 2 and filas[0][0] == "time"
    assert not list(salida.glob("*.tmp"))


def test_tiempos_estrictamente_crecientes(dirs):
    datos, salida, _ = dirs
    _escribir(datos, _mapa(gen="2026-11-25T20:13:43Z"))
    E.agregar_actual("BTCUSDT", datetime(2026, 11, 25, 20, 20, tzinfo=timezone.utc))
    _escribir(datos, _mapa(gen="2026-11-25T21:13:43Z"))
    E.agregar_actual("BTCUSDT", AHORA)
    _escribir(datos, _mapa(gen="2026-11-25T19:00:00Z"))          # un mapa más viejo que la última fila no se agrega
    assert E.agregar_actual("BTCUSDT", datetime(2026, 11, 25, 19, 5, tzinfo=timezone.utc)) == "ya"
    horas = [r[0] for r in csv.reader((salida / "BTCUSDT.csv").open(encoding="utf-8"))][1:]
    assert horas == sorted(horas) and len(set(horas)) == len(horas) == 2


def test_no_exporta_un_mapa_viejo_ni_ilegible_ni_ausente(dirs):
    datos, salida, _ = dirs
    assert E.agregar_actual("BTCUSDT", AHORA) == "sin_archivo"
    _escribir(datos, _mapa(gen="2026-11-25T10:00:00Z"))
    assert E.agregar_actual("BTCUSDT", AHORA) == "viejo"
    (datos / "liq_eventos_mapa_BTCUSDT.json").write_text("{no es json", encoding="utf-8")
    assert E.agregar_actual("BTCUSDT", AHORA) == "ilegible"
    assert not (salida / "BTCUSDT.csv").exists()


def test_reconstruye_desde_el_archivo_en_orden_y_salta_fotos_rotas(dirs):
    _, salida, arch = dirs
    carpeta = arch / "BTCUSDT"
    carpeta.mkdir(parents=True)
    for gen in ("2026-11-25T02:00:00Z", "2026-11-25T01:00:00Z", "2026-11-25T03:00:00Z"):    # fuera de orden a propósito
        nombre = datetime.strptime(gen, "%Y-%m-%dT%H:%M:%SZ").strftime("%Y%m%dT%H%MZ") + ".json.xz"
        (carpeta / nombre).write_bytes(lzma.compress(json.dumps(_mapa(gen=gen)).encode()))
    (carpeta / "20261125T0400Z.json.xz").write_bytes(b"roto")
    assert E.reconstruir_desde_archivo("BTCUSDT") == 3
    horas = [r[0] for r in csv.reader((salida / "BTCUSDT.csv").open(encoding="utf-8"))][1:]
    assert horas == ["2026-11-25T01:00:00Z", "2026-11-25T02:00:00Z", "2026-11-25T03:00:00Z"]


def test_paso_redondo_elige_numeros_redondos():
    assert E.paso_redondo(300.0) == 250.0
    assert E.paso_redondo(6.75) == 5.0
    assert E.paso_redondo(0.0123) == 0.01


def test_fila_mapa_cabe_en_indie_y_las_bandas_alinean_entre_fotos():
    cols = E.encabezado_mapa()
    assert len(cols) - 1 <= 64 and len(set(cols)) == len(cols)           # sin contar el tiempo
    a = E.fila_mapa(_mapa(precio=60000.0))
    b = E.fila_mapa(_mapa(precio=60100.0))
    assert len(a) == len(cols)
    base_a, step_a, base_b, step_b = float(a[2]), float(a[3]), float(b[2]), float(b[3])
    assert step_a == step_b == 250.0
    assert (base_a / step_a) == int(base_a / step_a) and (base_b - base_a) % step_a == 0          # la grilla es absoluta: múltiplos del paso


def test_fila_mapa_suma_el_monto_en_su_banda_y_descarta_lo_que_cae_fuera():
    m = _mapa(precio=60000.0, largos=[(57000.0, 2e6), (57010.0, 3e6), (10.0, 9e6)], cortos=[(63000.0, 4e6)])
    f = E.fila_mapa(m)
    base, step = float(f[2]), float(f[3])
    i_largos = int((57000.0 - base) // step)
    assert float(f[4 + i_largos]) == pytest.approx(5.0)                # dos niveles de la misma banda se suman (en millones)
    assert float(f[4 + int((63000.0 - base) // step)]) == pytest.approx(4.0)
    assert sum(float(x) for x in f[4:]) == pytest.approx(9.0)          # el nivel a 10 USD queda fuera de las 60 bandas


def test_agregar_actual_escribe_el_csv_del_mapa_con_su_sufijo(dirs):
    datos, salida, _ = dirs
    _escribir(datos, _mapa())
    assert E.agregar_actual("BTCUSDT", AHORA, tipo="mapa") == "ok"
    assert E.agregar_actual("BTCUSDT", AHORA, tipo="mapa") == "ya"
    filas = list(csv.reader((salida / "BTCUSDT_mapa.csv").open(encoding="utf-8")))
    assert filas[0] == E.encabezado_mapa() and len(filas) == 2 and len(filas[1]) == len(filas[0])
    assert not (salida / "BTCUSDT.csv").exists()                         # el de niveles es independiente
