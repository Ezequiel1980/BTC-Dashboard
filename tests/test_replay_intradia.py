"""qa/replay_intradia.py: el mapa intradía "como estaba en t" no puede usar nada posterior a t. Corre el modelo y el render REALES (datos sintéticos)."""
import copy
import gzip
import importlib.util
import json
import random
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
_RUTA = RAIZ / "qa" / "replay_intradia.py"
if not _RUTA.exists():
    pytest.skip("qa/replay_intradia.py no está en esta máquina (la VM no lo necesita)", allow_module_level=True)
if not (RAIZ / "liq_pools_eventos.py").exists():
    pytest.skip("hace falta el modelo del mapa", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("replay_intradia", _RUTA)
R = importlib.util.module_from_spec(_spec)
sys.modules["replay_intradia"] = R
_spec.loader.exec_module(R)

SIM = "BTCUSDT"
INICIO = 1_798_000_000_000 // 300_000 * 300_000
DIAS_DATOS, DIAS_MODELO = 2, 1


def sinteticos(dias=DIAS_DATOS, semilla=7):
    """Velas de 5m y 1m coherentes entre sí, interés abierto y ratio: lo mínimo que el modelo real acepta."""
    rnd = random.Random(semilla)
    p, v_oi, v_ls = 60000.0, 80000.0, 1.2
    k5, k1, oi, ls = [], [], [], []
    for i in range(dias * 288):
        t = INICIO + i * 300_000
        o, parc = p, []
        for j in range(5):
            o1 = p
            p = max(1000.0, p * (1 + rnd.gauss(0, 0.0008)))
            h1, l1 = max(o1, p) * (1 + abs(rnd.gauss(0, 0.0003))), min(o1, p) * (1 - abs(rnd.gauss(0, 0.0003)))
            vol = rnd.uniform(5, 50)
            parc.append((o1, h1, l1, p, vol))
            t1 = t + j * 60_000
            k1.append([t1, f"{o1:.2f}", f"{h1:.2f}", f"{l1:.2f}", f"{p:.2f}", f"{vol:.3f}", t1 + 59_999, f"{vol * p:.2f}", 100, f"{vol * .5:.3f}", f"{vol * .5 * p:.2f}", "0"])
        h, l, vol = max(x[1] for x in parc), min(x[2] for x in parc), sum(x[4] for x in parc)
        k5.append([t, f"{o:.2f}", f"{h:.2f}", f"{l:.2f}", f"{p:.2f}", f"{vol:.3f}", t + 299_999, f"{vol * p:.2f}", 500, f"{vol * .5:.3f}", f"{vol * .5 * p:.2f}", "0"])
        v_oi = max(1000.0, v_oi * (1 + rnd.gauss(0.0002, 0.0025)))
        v_ls = min(3.0, max(0.5, v_ls + rnd.gauss(0, 0.02)))
        oi.append({"timestamp": t + 300_000, "sumOpenInterest": f"{v_oi:.4f}", "sumOpenInterestValue": f"{v_oi * p:.2f}"})
        ls.append({"timestamp": t + 300_000, "longShortRatio": f"{v_ls:.4f}"})
    return {"klines": {f"{SIM}|5m": k5, f"{SIM}|1m": k1}, "series": {f"openInterestHist|{SIM}": oi, f"topLongShortPositionRatio|{SIM}": ls},
            "capturado_ms": INICIO + dias * 288 * 300_000}


@pytest.fixture(scope="module")
def datos():
    return sinteticos()


# t NO alineado a 5 minutos (+2 min): hay una vela de 5m y una de 1m EN CURSO, que es justo donde un replay filtraría el futuro.
T = INICIO + int(1.5 * 288) * 300_000 + 2 * 60_000


def _corromper_futuro(datos, t):
    """Deja intacto lo que el modelo puede ver en t y destroza todo lo demás (incluidas las velas en curso)."""
    d = copy.deepcopy(datos)
    rnd = random.Random(99)
    for clave, filas in d["klines"].items():
        paso = R.PASO_MS[clave.split("|")[1]]
        for f in filas:
            if int(f[0]) + paso > t:                       # cerró después de t: no se conocía
                for i in (1, 2, 3, 4, 5, 7, 9, 10):
                    f[i] = f"{float(f[i]) * rnd.uniform(0.3, 3):.4f}"
    for filas in d["series"].values():
        for f in filas:
            if int(f["timestamp"]) > t:
                for k in list(f):
                    if k != "timestamp":
                        f[k] = f"{float(f[k]) * rnd.uniform(0.3, 3):.4f}"
    return d


def test_mercado_solo_sirve_velas_cerradas(datos):
    m = R.MercadoAsOf(datos)
    m.ahora_ms = T
    for iv, paso in (("5m", 300_000), ("1m", 60_000)):
        filas = m.get("/fapi/v1/klines", {"symbol": SIM, "interval": iv, "startTime": 0, "limit": 100000})
        assert filas and all(int(f[0]) + paso <= T for f in filas)
        assert int(filas[-1][0]) + paso > T - paso               # y no se saltea ninguna cerrada
    # la vela de 5m que abrió en T-2min estaba EN CURSO: no se sirve (el arnés de identidad sí la serviría con sus valores finales)
    assert all(int(f[0]) != T - 2 * 60_000 for f in m.get("/fapi/v1/klines", {"symbol": SIM, "interval": "5m", "startTime": 0, "limit": 100000}))
    oi = m.get("/futures/data/openInterestHist", {"symbol": SIM, "period": "5m", "endTime": T + 10**9, "limit": 100000})
    assert oi and all(int(f["timestamp"]) <= T for f in oi)
    assert len(m.get("/futures/data/openInterestHist", {"symbol": SIM, "period": "5m", "endTime": T, "limit": 5})) == 5


def test_no_se_filtra_el_futuro_y_el_control_negativo_si_detecta(datos):
    base = R.reconstruir(datos, SIM, T, DIAS_MODELO)
    assert base and "1h" in base["timeframes"] and "4h" in base["timeframes"]
    # 1) determinista: dos corridas iguales dan los mismos bytes
    assert R.bytes_estables(R.reconstruir(datos, SIM, T, DIAS_MODELO)) == R.bytes_estables(base)
    # 2) alterar TODO lo posterior a t (y la vela en curso) no cambia nada
    futuro = R.reconstruir(_corromper_futuro(datos, T), SIM, T, DIAS_MODELO)
    assert R.bytes_estables(futuro) == R.bytes_estables(base), "el cuadro en t depende de datos posteriores a t"
    # 3) control negativo: alterar algo ANTERIOR a t sí lo cambia (si no, la prueba no detectaría nada)
    pasado = copy.deepcopy(datos)
    for f in pasado["series"][f"openInterestHist|{SIM}"]:
        if int(f["timestamp"]) <= T - 3600_000:
            f["sumOpenInterest"] = f"{float(f['sumOpenInterest']) * 1.5:.4f}"
    assert R.bytes_estables(R.reconstruir(pasado, SIM, T, DIAS_MODELO)) != R.bytes_estables(base)


def test_un_instante_posterior_si_ve_lo_nuevo(datos):
    """El mismo recorte en dos instantes distintos da cuadros distintos: el replay realmente avanza, no repite una foto."""
    a = R.reconstruir(datos, SIM, T, DIAS_MODELO)
    b = R.reconstruir(datos, SIM, T + 3 * 3600_000, DIAS_MODELO)
    assert a["t"] < b["t"] and R.bytes_estables(a) != R.bytes_estables(b)
    assert b["timeframes"]["1h"]["times"][-1] > a["timeframes"]["1h"]["times"][-1]


def test_la_etapa_del_modelo_es_la_misma_que_verifica_el_arnes_de_identidad(datos, tmp_path):
    """
    En el último instante (sin vela en curso) la salida del MODELO con el mercado de replay es idéntica, byte a byte, a la que da el `Mercado` del arnés
    de identidad. Así el replay hereda la garantía de `qa/modelo_identico.py` en vez de ser otra implementación.
    """
    final = INICIO + DIAS_DATOS * 288 * 300_000                 # alineado: la última vela cierra justo en `final`
    salidas = []
    for nombre, mercado in (("replay", R.MercadoAsOf(datos)), ("arnes", R.H.Mercado(datos, final))):
        carpeta = tmp_path / nombre
        carpeta.mkdir()
        reloj = R.H._Reloj()
        reloj.ms = mercado.ahora_ms = final
        modelo = R.H.cargar_modelo(RAIZ / "liq_pools_eventos.py", f"m_{nombre}", carpeta, reloj, mercado, {"LIQ_EVENTOS_DIAS_MAX": str(DIAS_MODELO)})
        R.H.correr(modelo, [SIM])
        salidas.append(R.H.salida(carpeta))
    assert salidas[0] and R.H.diferencias(salidas[0], salidas[1]) == []


def test_instantes_nombres_e_indice(tmp_path):
    t0 = R._parse_t("2026-11-15T01:10")
    ts = R.instantes(t0, R._parse_t("2026-11-15T13:00"), 240)
    assert [R.nombre_cuadro(t) for t in ts] == ["20261115T0400Z.json.gz", "20261115T0800Z.json.gz", "20261115T1200Z.json.gz"]
    assert all(t % (240 * 60_000) == 0 for t in ts) and R.instantes(1, 0, 60) == []
    assert R._parse_paso("4h") == 240 and R._parse_paso("15m") == 15
    with pytest.raises(Exception):
        R._parse_paso("4x")
    carpeta = tmp_path / SIM
    for t in ts:
        R._guardar_cuadro(carpeta, {"t": t, "symbol": SIM, "timeframes": {}})
    (carpeta / "ruido.json.gz").write_bytes(b"x")                              # un archivo que no es un cuadro no entra al índice
    ind = R.actualizar_indice(carpeta, SIM)
    assert ind["n"] == 3 and [c["t"] for c in ind["cuadros"]] == ts
    assert json.loads((carpeta / "indice.json").read_text(encoding="utf-8"))["cuadros"][0]["archivo"] == "20261115T0400Z.json.gz"
    assert not list(carpeta.glob("*.tmp"))
    assert json.loads(gzip.decompress((carpeta / "20261115T0400Z.json.gz").read_bytes()))["t"] == ts[0]


def test_generar_es_reanudable_y_un_fallo_no_tira_el_resto(tmp_path, monkeypatch):
    llamadas = []

    def falsa(datos, symbol, t, dias, tfs):
        llamadas.append(t)
        if t == 2:
            raise RuntimeError("boom")
        if t == 3:
            return None
        return {"t": t, "symbol": symbol, "timeframes": {"1h": {}}}
    monkeypatch.setattr(R, "reconstruir", falsa)
    monkeypatch.setattr(R, "nombre_cuadro", lambda t: f"{t:08d}.json.gz" if False else R.datetime.fromtimestamp(t * 3600, R.timezone.utc).strftime("%Y%m%dT%H%MZ") + ".json.gz")
    ts = [1, 2, 3, 4]
    r1 = R.generar(SIM, {"fuente_oi": {"x": 1}}, ts, tmp_path, 1, ("1h",), log=lambda *_: None)
    assert r1 == {"hechos": 2, "salteados": 0, "fallos": 2}
    llamadas.clear()
    r2 = R.generar(SIM, {"fuente_oi": {"x": 1}}, ts, tmp_path, 1, ("1h",), log=lambda *_: None)
    assert llamadas == [2, 3] and r2["salteados"] == 2 and r2["hechos"] == 0         # sólo reintenta lo que faltaba
    indice = json.loads((tmp_path / SIM / "indice.json").read_text(encoding="utf-8"))
    assert indice["n"] == 2
    cuadro = json.loads(gzip.decompress(next((tmp_path / SIM).glob("*.json.gz")).read_bytes()))
    assert cuadro["fuente_oi"] == {"x": 1}                                            # cada cuadro dice de dónde salieron sus datos


def test_filas_desde_vision_usa_la_estampa_de_la_api_y_descarta_ceros():
    filas = [
        {"create_time": "2026-10-01 00:00:00", "sum_open_interest": "100.5", "sum_toptrader_long_short_ratio": "1.25"},
        {"create_time": "2026-10-01 00:05:00", "sum_open_interest": "0", "sum_toptrader_long_short_ratio": "abc"},     # error del dato: no se lee como "se cerró todo"
        {"create_time": "mal", "sum_open_interest": "5", "sum_toptrader_long_short_ratio": "1"},
    ]
    oi, ls = R.filas_desde_vision(filas)
    base = R._parse_t("2026-10-01T00:00")
    assert oi == [{"timestamp": base + 300_000, "sumOpenInterest": "100.50000000"}]            # +5 min: la estampa de la API
    assert ls == [{"timestamp": base + 300_000, "longShortRatio": "1.25000000"}]
    assert R.filas_desde_vision(None) == ([], [])
