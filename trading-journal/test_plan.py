"""
Tests de la evaluación del plan (Fase 1).

El caso central es real: la operación del 8/10 que motivó todo esto.
SOLUSDT LONG, -2.251,00 USDT con 1R = 200, aguantada 35,9 horas. Tiene que
salir marcada como STOP NO RESPETADO y AGUANTÓ DE MÁS.

Uso:  python test_plan.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from app import estadistica, metrics, plan  # noqa: E402

fallos: list[str] = []


def check(nombre: str, condicion: bool, detalle: str = "") -> None:
    if condicion:
        print(f"  OK   {nombre}")
    else:
        print(f"  FALLA {nombre} {detalle}")
        fallos.append(nombre)


@dataclass(frozen=True)
class PlanTest:
    """Los mismos valores que trae config.Settings por defecto."""
    r_value: float = 200.0
    max_loss_r: float = 1.2
    min_rr: float = 3.0
    max_duration_hours: float = 2.0
    tz: str = "America/Argentina/Buenos_Aires"


S = PlanTest()

# La operación real del 8/10 (datos del exchange, sin plan cargado).
OCHO_DE_OCTUBRE = {
    "id": "BITUNIX:8oct",
    "symbol": "SOLUSDT",
    "side": "LONG",
    "net_pnl": -2251.00,
    "entry_price": 150.0,
    "duration_sec": 2152 * 60,   # 35,9 horas
    "closed_at": "2026-10-08 14:38:00",
    "opened_at": "2026-10-07 02:46:00",
}


def test_r() -> None:
    print("\nCONVERSIÓN A R")
    check("R real de la del 8/10", abs(plan.r_real(-2251.0, 200.0) - (-11.255)) < 0.001,
          f"-> {plan.r_real(-2251.0, 200.0)}")
    check("una ganancia de 600 son 3R", plan.r_real(600.0, 200.0) == 3.0)
    check("sin P&L no hay R", plan.r_real(None, 200.0) is None)
    check("con R en cero no se divide por cero", plan.r_real(100.0, 0) is None)


def test_rr() -> None:
    print("\nR:R PLANEADO")
    # Long: entrada 100, stop 99 (riesgo 1), target 104 (recompensa 4) -> 4:1
    check("long normal", plan.rr_planeado(100, 99, 104) == 4.0)
    # Short: entrada 100, stop 101, target 94 -> 6:1
    check("short normal", plan.rr_planeado(100, 101, 94) == 6.0)
    check("sin target no hay R:R", plan.rr_planeado(100, 99, None) is None)
    check("stop igual a la entrada no da infinito",
          plan.rr_planeado(100, 100, 104) is None)
    # Stop y target del mismo lado: dato mal cargado, no un R:R malo.
    check("stop y target del mismo lado dan None",
          plan.rr_planeado(100, 99, 95) is None)


def test_alertas() -> None:
    print("\nALERTAS DE DISCIPLINA")

    ev = plan.evaluar(dict(OCHO_DE_OCTUBRE), S)
    check("el 8/10 dispara STOP NO RESPETADO",
          plan.STOP_NO_RESPETADO in ev["alertas"], f"-> {ev['alertas']}")
    check("el 8/10 dispara AGUANTÓ DE MÁS",
          plan.AGUANTO_DE_MAS in ev["alertas"], f"-> {ev['alertas']}")
    check("el 8/10 son -11,26R", abs(ev["r_real"] - (-11.255)) < 0.01,
          f"-> {ev['r_real']}")
    check("sin plan cargado, cumple_plan queda indefinido",
          ev["cumple_plan"] is None, f"-> {ev['cumple_plan']}")

    # Una pérdida dentro del stop NO dispara la alerta.
    dentro = plan.evaluar({"net_pnl": -200.0, "duration_sec": 600}, S)
    check("una pérdida de 1R no dispara nada", dentro["alertas"] == [],
          f"-> {dentro['alertas']}")

    # El umbral es 1,2R: -240 justo no, -241 sí.
    justo = plan.evaluar({"net_pnl": -240.0, "duration_sec": 60}, S)
    pasado = plan.evaluar({"net_pnl": -241.0, "duration_sec": 60}, S)
    check("-1,20R no dispara (es el límite)", justo["alertas"] == [])
    check("-1,205R sí dispara", plan.STOP_NO_RESPETADO in pasado["alertas"])

    # Duración: 2h justo no, 2h y un minuto sí.
    dos_h = plan.evaluar({"net_pnl": 100.0, "duration_sec": 7200}, S)
    mas = plan.evaluar({"net_pnl": 100.0, "duration_sec": 7260}, S)
    check("2 horas exactas no disparan", dos_h["alertas"] == [])
    check("2 horas y un minuto disparan", plan.AGUANTO_DE_MAS in mas["alertas"])

    # R:R por debajo del mínimo.
    flojo = plan.evaluar({
        "net_pnl": 100.0, "duration_sec": 600,
        "entry_price": 100, "stop_planeado": 99, "target_planeado": 101,
    }, S)
    check("R:R 1 dispara FUERA DE PLAN", plan.FUERA_DE_PLAN in flojo["alertas"])
    check("y entonces no cumple el plan", flojo["cumple_plan"] is False)

    bueno = plan.evaluar({
        "net_pnl": 600.0, "duration_sec": 600,
        "entry_price": 100, "stop_planeado": 99, "target_planeado": 104,
        "checklist_btc": 1,
    }, S)
    check("R:R 4 con todo en orden cumple el plan",
          bueno["cumple_plan"] is True and bueno["alertas"] == [],
          f"-> {bueno}")

    # checklist_btc: sólo cuenta cuando está marcado explícitamente como no.
    sin_marcar = plan.evaluar({"net_pnl": 100.0, "duration_sec": 60}, S)
    marcado_no = plan.evaluar({"net_pnl": 100.0, "duration_sec": 60, "checklist_btc": 0}, S)
    check("checklist sin marcar no acusa", plan.SIN_CHECKLIST_BTC not in sin_marcar["alertas"])
    check("checklist en 'no' sí acusa", plan.SIN_CHECKLIST_BTC in marcado_no["alertas"])


def test_resumen() -> None:
    print("\nRESUMEN DE DISCIPLINA")

    trades = [
        dict(OCHO_DE_OCTUBRE),
        {"id": "a", "symbol": "BTCUSDT", "net_pnl": 600.0, "duration_sec": 600,
         "entry_price": 100, "stop_planeado": 99, "target_planeado": 104,
         "checklist_btc": 1, "closed_at": "2026-10-09 10:00:00",
         "opened_at": "2026-10-09 09:50:00"},
        {"id": "b", "symbol": "BTCUSDT", "net_pnl": -150.0, "duration_sec": 900,
         "entry_price": 100, "stop_planeado": 99, "target_planeado": 101,
         "closed_at": "2026-10-09 12:00:00", "opened_at": "2026-10-09 11:45:00"},
    ]
    plan.aplicar(trades, S)
    s = metrics.summarize(trades, tz="UTC", settings=S)

    check("R total del conjunto", abs(s["r_total"] - (-11.26 + 3.0 - 0.75)) < 0.02,
          f"-> {s['r_total']}")
    check("cuenta la alerta de stop",
          s["alertas"][plan.STOP_NO_RESPETADO]["trades"] == 1, f"-> {s['alertas']}")
    check("la alerta de stop lleva su P&L",
          abs(s["alertas"][plan.STOP_NO_RESPETADO]["pnl"] - (-2251.0)) < 0.01)
    check("una cumple el plan", s["cumplimiento"]["cumple"]["trades"] == 1)
    check("una no lo cumple", s["cumplimiento"]["no_cumple"]["trades"] == 1)
    check("una queda sin plan cargado", s["cumplimiento"]["sin_plan"]["trades"] == 1)
    check("el P&L de las que cumplen es el bueno",
          s["cumplimiento"]["cumple"]["pnl"] == 600.0,
          f"-> {s['cumplimiento']['cumple']}")


def test_zona_horaria() -> None:
    print("\nZONA HORARIA (Argentina)")
    # 2026-10-08 01:00 UTC son las 22:00 del 7/10 en Buenos Aires.
    t = [{"net_pnl": 100.0, "closed_at": "2026-10-08 01:00:00",
          "opened_at": "2026-10-08 01:00:00", "duration_sec": 60, "symbol": "BTCUSDT"}]

    utc = metrics.summarize(t, tz="UTC")
    ar = metrics.summarize(t, tz="America/Argentina/Buenos_Aires")

    check("en UTC cae el 8", utc["calendar"][0]["date"] == "2026-10-08")
    check("en Argentina cae el 7", ar["calendar"][0]["date"] == "2026-10-07",
          f"-> {ar['calendar'][0]['date']}")
    check("la hora es la de Argentina",
          ar["by_hour"][0]["label"] == "22:00", f"-> {ar['by_hour'][0]['label']}")


def test_estadistica() -> None:
    print("")
    print("ESTADÍSTICA")

    # Una muestra claramente ganadora y grande: el intervalo no cruza el cero.
    buena = [1.0, 2.0, 1.5, 3.0, 1.0, 2.5] * 10
    e = estadistica.expectativa_r(buena)
    check("expectativa de una muestra ganadora", e["media"] > 0)
    check("y es afirmable", e["significativo"] is True, f"-> {e['ic95']}")
    check("con 60 operaciones hay muestra", e["suficiente_muestra"] is True)

    # Mezcla simétrica: no se puede afirmar nada.
    nula = [1.0, -1.0] * 25
    n = estadistica.expectativa_r(nula)
    check("una muestra simétrica no es afirmable", n["significativo"] is False,
          f"-> {n['ic95']}")

    # Pocas operaciones: se avisa que la muestra no alcanza.
    pocas = estadistica.expectativa_r([1.0, 2.0, 3.0])
    check("con 3 operaciones se marca muestra insuficiente",
          pocas["suficiente_muestra"] is False)
    check("una sola operación no rompe",
          estadistica.expectativa_r([1.0])["ic95"] is None)
    check("sin operaciones tampoco", estadistica.expectativa_r([])["n"] == 0)

    # Equity y drawdown: +2, -1, +1 -> pico 2, final 2, drawdown 1.
    eq = estadistica.curva_equity([
        {"r_real": 2.0, "closed_at": "2026-01-01 10:00:00", "symbol": "BTCUSDT"},
        {"r_real": -1.0, "closed_at": "2026-01-01 11:00:00", "symbol": "BTCUSDT"},
        {"r_real": 1.0, "closed_at": "2026-01-01 12:00:00", "symbol": "BTCUSDT"},
    ])
    check("equity final", eq["r_final"] == 2.0, f"-> {eq['r_final']}")
    check("drawdown máximo", eq["drawdown_max_r"] == 1.0, f"-> {eq['drawdown_max_r']}")
    check("la curva tiene un punto por operación", len(eq["puntos"]) == 3)

    # Histograma: la cola izquierda es lo que importa mirar.
    h = estadistica.histograma_r([-11.26, -1.0, -1.0, 0.5, 3.0])
    check("el histograma cubre desde la peor pérdida",
          h["cubetas"][0]["desde"] <= -11.26, f"-> {h['cubetas'][0]}")
    check("y cuenta todas las operaciones",
          sum(c["n"] for c in h["cubetas"]) == 5)

    # Comparación de grupos solapados: no se puede afirmar la diferencia.
    comp = estadistica.comparar([1.0, -1.0] * 10, [0.9, -0.9] * 10)
    check("grupos parecidos no son distinguibles",
          comp["diferencia_afirmable"] is False, f"-> {comp['intervalos_se_solapan']}")


if __name__ == "__main__":
    test_r()
    test_rr()
    test_alertas()
    test_resumen()
    test_estadistica()
    test_zona_horaria()

    print()
    if fallos:
        print(f"HAY {len(fallos)} FALLAS: {', '.join(fallos)}")
        sys.exit(1)
    print("Todo OK")
