"""treasury_drain.py: signo y unidades de la emisión neta, parte de letras pagada con RRP y conservar lo bueno si una fuente falla."""
import json

import treasury_drain as T


def _f(fecha, tipo, titulo, monto):
    return {"record_date": fecha, "transaction_type": tipo, "security_type": titulo, "transaction_today_amt": str(monto)}


def test_netos_unidades_y_signo():
    filas = [_f("2026-12-03", "Issues", "Bills", 284130), _f("2026-12-03", "Redemptions", "Bills", 296118),
             _f("2026-12-03", "Issues", "Notes", 50000), _f("2026-12-03", "Issues", "Bonds", 10000),
             _f("2026-12-03", "Redemptions", "Notes", 20000), _f("2026-12-03", "Issues", "Savings", 999)]
    n = T.netos_por_dia(filas)["2026-12-03"]
    assert n["letras"] == -11.988            # millones -> miles de millones, Issues - Redemptions
    assert n["bonos"] == 40.0                # Notes + Bonds, Savings se ignora


def test_letras_con_rrp_solo_si_baja_el_rrp_y_hay_emision_neta():
    rrp = [("2026-12-01", 10.0), ("2026-12-02", 6.0), ("2026-12-03", 8.0), ("2026-12-04", 7.5)]
    r = T.letras_con_rrp({"2026-12-02": 30.0, "2026-12-03": 20.0, "2026-12-04": -5.0}, rrp)
    assert r == {"2026-12-02": 4.0}          # 12-03 el RRP subió; 12-04 hubo devolución neta


def test_main_conserva_previo_si_falla(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "DATA_DIR", tmp_path)
    previo = {"dias": [["2026-12-01", 1, 2, 0]] * 600, "comparacion": {"btc": [["2026-12-01", 1.0]] * 300}}
    (tmp_path / T.SALIDA).write_text(json.dumps(previo), encoding="utf-8")

    def sin_red(*a, **k):
        raise RuntimeError("sin red")
    monkeypatch.setattr(T, "fred_csv", sin_red)
    monkeypatch.setattr(T, "yahoo_diario", sin_red)
    monkeypatch.setattr(T, "dts_filas", sin_red)
    assert T.main() == 2
    s = json.loads((tmp_path / T.SALIDA).read_text(encoding="utf-8"))
    assert s["desactualizado"] is True and len(s["dias"]) == 600 and s["comparacion"]["btc"]
