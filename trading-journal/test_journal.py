"""
Tests del journal, sin red y sin credenciales.

Los fixtures tienen la forma EXACTA de la respuesta de
`/api/v1/futures/position/get_history_positions` según la documentación de
Bitunix (números como string, ctime/mtime en epoch ms, side en mayúsculas).
Mientras no haya una cuenta conectada, esto es lo único que puede demostrar
que el adaptador normaliza bien y que las métricas dan lo que dicen dar.

Uso:  python test_journal.py
"""

from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from app import metrics  # noqa: E402
from app.bitunix import (  # noqa: E402
    inferir_desglose,
    net_pnl,
    normalize_position,
    normalize_side,
    sign_request,
)
from app.db import Database  # noqa: E402

fallos: list[str] = []


def check(nombre: str, condicion: bool, detalle: str = "") -> None:
    if condicion:
        print(f"  OK   {nombre}")
    else:
        print(f"  FALLA {nombre} {detalle}")
        fallos.append(nombre)


# Posición cerrada ganadora, con la forma que devuelve Bitunix.
POSICION_GANADORA = {
    "positionId": "1234567890",
    "symbol": "BTCUSDT",
    "maxQty": "9.1592",
    "entryPrice": "85282.2819929688182374",
    "closePrice": "85960.5450563367979736",
    "liqQty": "0",
    "liqPrice": "0",
    "side": "LONG",
    "marginMode": "ISOLATION",
    "positionMode": "ONE_WAY",
    "leverage": 20,
    "fee": "12.5",
    "funding": "-3.25",
    "realizedPNL": "5712.8611823292466126",
    # Epochs reales: 2025-10-02 16:25 y 2025-10-05 16:14 UTC. La diferencia
    # son 2 días y ~23 h, la duración que tiene que calcular el adaptador.
    "ctime": 1759422300000,
    "mtime": 1759680840000,
}


def test_firma() -> None:
    print("\nFIRMA")
    nonce, ts, key, secret = "abc123", "1659076670000", "mi-api-key", "mi-secret"

    # Esperado calculado acá mismo siguiendo la doc, paso a paso.
    query = "limit100skip0"  # pares ordenados por clave, concatenados sin separadores
    digest = hashlib.sha256(f"{nonce}{ts}{key}{query}".encode()).hexdigest()
    esperado = hashlib.sha256(f"{digest}{secret}".encode()).hexdigest()

    firma = sign_request(key, secret, nonce, ts, {"skip": 0, "limit": 100})
    check("doble SHA256 en el orden de la doc", firma == esperado)
    check("la firma es hex de 64", len(firma) == 64 and int(firma, 16) >= 0)

    # El orden de los parámetros en el dict NO puede cambiar la firma: se
    # ordenan por clave antes de concatenar.
    otra = sign_request(key, secret, nonce, ts, {"limit": 100, "skip": 0})
    check("el orden del dict no altera la firma", firma == otra)

    # Un secret distinto tiene que dar una firma distinta (si el secret no
    # entrara en el cálculo, esto pasaría igual y nadie se enteraría).
    distinta = sign_request(key, "otro-secret", nonce, ts, {"skip": 0, "limit": 100})
    check("el secret participa del resultado", firma != distinta)


def test_normalizacion() -> None:
    print("\nNORMALIZACIÓN")
    t = normalize_position(POSICION_GANADORA, account_id=1)

    check("id con prefijo de exchange", t["id"] == "BITUNIX:1234567890")
    check("símbolo y lado", t["symbol"] == "BTCUSDT" and t["side"] == "LONG")

    # La doc promete LONG/SHORT; la API real manda BUY/SELL (verificado en vivo
    # el 2026-10-14). Se aceptan las dos formas: si Bitunix alguna vez cumple
    # su propia doc, esto tiene que seguir andando igual.
    def lado(valor):
        return normalize_position({**POSICION_GANADORA, "side": valor}, 1)["side"]

    check("BUY se normaliza a LONG", lado("BUY") == "LONG")
    check("SELL se normaliza a SHORT", lado("SELL") == "SHORT")
    check("LONG/SHORT siguen funcionando",
          lado("LONG") == "LONG" and lado("SHORT") == "SHORT")
    check("un lado desconocido no inventa dirección", lado("loquesea") == "")
    check("strings numéricos a float", isinstance(t["entry_price"], float)
          and abs(t["entry_price"] - 85282.28199) < 0.001)
    check("apalancamiento como int", t["leverage"] == 20)
    check("timestamps en formato de la base",
          t["opened_at"] == "2025-10-02 16:25:00" and t["closed_at"] == "2025-10-05 16:14:00",
          f"-> {t['opened_at']} / {t['closed_at']}")
    check("duración en segundos", t["duration_sec"] == 258540,
          f"-> {t['duration_sec']}")

    # El neto ES realizedPNL: ya trae las comisiones adentro. La doc de Bitunix
    # dice que las excluye y es FALSA — verificado contra la pantalla de detalle
    # de una posición real (ver bitunix.net_pnl). Restarlas de nuevo es el bug
    # que mostraba -45.50 donde el exchange decía -27.46.
    check("el neto es realizedPNL tal cual",
          abs(t["net_pnl"] - 5712.8611823292466126) < 1e-9,
          f"-> {t['net_pnl']}")
    check("el bruto reconstruido suma las comisiones",
          abs(t["gross_pnl"] - (5712.8611823292466126 + 12.5 - (-3.25))) < 0.001,
          f"-> {t['gross_pnl']}")

    # El caso real que destapó el error, con sus números exactos.
    real = normalize_position({
        "positionId": "1556447936081263179", "symbol": "BTCUSDT", "side": "BUY",
        "leverage": 20, "maxQty": "0.3344", "entryPrice": "81721.7",
        "closePrice": "81693.5", "realizedPNL": "-27.46487726",
        "fee": "18.03479726", "funding": "0",
        "ctime": 1760457268000, "mtime": 1760457685000,
    }, account_id=1)
    check("coincide con el exchange (-27.46487726)",
          abs(real["net_pnl"] - (-27.46487726)) < 1e-9, f"-> {real['net_pnl']}")
    check("el bruto da la línea 'P&L de posiciones cerradas' (-9.43008)",
          abs(real["gross_pnl"] - (-9.43008)) < 1e-6, f"-> {real['gross_pnl']}")

    # Una posición con campos ausentes no puede romper el sync entero.
    roto = normalize_position({"positionId": "9", "ctime": 1759422300000,
                               "mtime": 1759422300000}, account_id=1)
    check("campos faltantes no explotan", roto["net_pnl"] == 0.0 and roto["symbol"] == "")
    check("el neto no vuelve a tocar las comisiones",
          net_pnl(100.0, 10.0, 0.0) == 100.0)


def test_desglose_fees() -> None:
    print("")
    print("DESGLOSE MAKER/TAKER")
    # Caso verificado contra la pantalla de detalle del exchange: esa posición
    # desglosaba 13,66386824 de apertura (taker) y 4,37092902 de cierre (maker).
    r = inferir_desglose(0.3344, 81721.7, 81693.5, 18.03479726)
    check("deduce la comisión taker de apertura",
          abs(r["fee_taker"] - 13.66386824) < 0.001, f"-> {r['fee_taker']}")
    check("deduce la comisión maker de cierre",
          abs(r["fee_maker"] - 4.37092902) < 0.001, f"-> {r['fee_maker']}")
    check("el desglose suma la comisión real",
          abs(r["fee_maker"] + r["fee_taker"] - 18.03479726) < 1e-6)

    # Una comisión que no encaja en ninguna combinación no se inventa.
    absurdo = inferir_desglose(0.3344, 81721.7, 81693.5, 500)
    check("una comisión imposible queda sin desglosar",
          absurdo["fee_maker"] is None and absurdo["fee_taker"] is None)
    check("sin cantidad no hay desglose",
          inferir_desglose(0, 100, 100, 5)["fee_maker"] is None)


def test_metricas() -> None:
    print("\nMÉTRICAS")

    def op(pnl, closed, opened=None, dur=60, symbol="BTCUSDT", gross=None, fee=0.0, funding=0.0):
        return {"net_pnl": pnl, "closed_at": closed, "opened_at": opened or closed,
                "duration_sec": dur, "symbol": symbol, "realized_pnl": pnl,
                "gross_pnl": pnl if gross is None else gross,
                "fee": fee, "funding": funding}

    trades = [
        op(100, "2026-01-05 10:00:00"),
        op(-50, "2026-01-05 12:00:00"),
        op(200, "2026-01-06 10:00:00"),
        op(0, "2026-01-06 11:00:00"),      # break-even
        op(-25, "2026-01-07 09:00:00"),
    ]
    s = metrics.summarize(trades, tz="UTC")

    check("P&L total", s["pnl_total"] == 225.0, f"-> {s['pnl_total']}")
    check("cuenta las 5 operaciones", s["trades"] == 5)
    check("el break-even no entra al win rate", s["win_rate"] == 0.5,
          f"-> {s['win_rate']} (2 ganadas de 4 decididas)")
    check("break-even contado aparte", s["breakeven"] == 1)
    check("profit factor = bruto ganado / bruto perdido",
          s["profit_factor"] == round(300 / 75, 2), f"-> {s['profit_factor']}")
    check("ganadora media", s["avg_win"] == 150.0)
    check("perdedora media", s["avg_loss"] == -37.5)
    check("payoff", s["payoff"] == 4.0, f"-> {s['payoff']}")

    # Rachas: +1, -1, +1, break-even (corta), -1 -> la actual es perdedora de 1
    st = s["streaks"]
    check("racha actual", st["current"] == -1 and st["current_kind"] == "loss",
          f"-> {st}")
    check("mayor racha ganadora", st["best_win"] == 1)

    # Con break-even en el medio, una racha de 3 ganadas NO se cuenta como 3.
    cortadas = metrics.summarize([
        op(10, "2026-01-01 10:00:00"), op(10, "2026-01-01 11:00:00"),
        op(0, "2026-01-01 12:00:00"),
        op(10, "2026-01-01 13:00:00"),
    ], tz="UTC")
    check("el break-even corta la racha", cortadas["streaks"]["best_win"] == 2,
          f"-> {cortadas['streaks']}")

    check("calendario por día de cierre", len(s["calendar"]) == 3,
          f"-> {[c['date'] for c in s['calendar']]}")
    check("tramos de duración", s["by_duration"][0]["label"] == "< 2 min")

    # Sin pérdidas, el profit factor no es infinito ni cero: no existe.
    solo_ganancias = metrics.summarize([op(10, "2026-01-01 10:00:00")], tz="UTC")
    check("profit factor sin pérdidas es None", solo_ganancias["profit_factor"] is None)

    vacio = metrics.summarize([], tz="UTC")
    check("resumen vacío no rompe", vacio["empty"] is True and vacio["trades"] == 0)

    # El caso que confundió contra la pantalla del exchange (2026-10-14): una
    # operación que GANA en bruto y PIERDE después de comisiones. Bitunix
    # muestra +9.63; lo que quedó en la cuenta es -15.79.
    print("")
    print("  costos (bruto vs neto)")
    # Una operación que ganaba ANTES de comisiones y terminó perdiendo: el
    # exchange muestra -15.79 (neto) y el bruto era +9.63.
    costos = metrics.summarize([
        op(-15.79, "2026-01-01 10:00:00", gross=9.63, fee=25.42),
        op(196.26, "2026-01-01 11:00:00", gross=205.71, fee=9.45),
        op(-27.46, "2026-01-01 12:00:00", gross=-9.43, fee=18.03),
    ], tz="UTC")

    check("gross_pnl es el P&L antes de comisiones",
          costos["gross_pnl"] == round(9.63 + 205.71 - 9.43, 2), f"-> {costos['gross_pnl']}")
    check("pnl_total coincide con el exchange",
          costos["pnl_total"] == round(-15.79 + 196.26 - 27.46, 2), f"-> {costos['pnl_total']}")
    check("comisiones acumuladas", costos["fees_total"] == round(25.42 + 9.45 + 18.03, 2))
    check("cuenta las que las fees dieron vuelta", costos["flipped_by_fees"] == 1,
          f"-> {costos['flipped_by_fees']}")
    check("ganadoras en bruto vs netas",
          costos["wins_gross"] == 2 and costos["wins"] == 1,
          f"-> bruto {costos['wins_gross']} / neto {costos['wins']}")


def test_zona_horaria() -> None:
    print("\nZONA HORARIA")
    # 23:30 UTC del día 5 es 01:30 del día 6 en Madrid: el calendario y la
    # hora de apertura tienen que moverse con la zona, no quedarse en UTC.
    t = [{"net_pnl": 10, "closed_at": "2026-06-05 23:30:00",
          "opened_at": "2026-06-05 23:30:00", "duration_sec": 60, "symbol": "BTCUSDT"}]

    utc = metrics.summarize(t, tz="UTC")
    madrid = metrics.summarize(t, tz="Europe/Madrid")

    check("en UTC cae el día 5", utc["calendar"][0]["date"] == "2026-06-05")
    check("en Madrid cae el día 6", madrid["calendar"][0]["date"] == "2026-06-06",
          f"-> {madrid['calendar'][0]['date']}")
    check("la hora de apertura es local",
          utc["by_hour"][0]["label"] == "23:00" and madrid["by_hour"][0]["label"] == "01:00",
          f"-> UTC {utc['by_hour'][0]['label']} / Madrid {madrid['by_hour'][0]['label']}")

    # Una zona inválida no puede tumbar el resumen.
    invalida = metrics.summarize(t, tz="No/Existe")
    check("zona inválida cae a UTC sin romper", invalida["trades"] == 1)


def test_db() -> None:
    print("\nBASE DE DATOS")
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(str(Path(tmp) / "test.db"))
        account_id = db.ensure_account("BITUNIX", "Bitunix")
        check("la cuenta se crea una sola vez",
              account_id == db.ensure_account("BITUNIX", "Bitunix"))

        fila = normalize_position(POSICION_GANADORA, account_id)
        check("primer upsert inserta", db.upsert_trades([fila]) == 1)
        check("el segundo upsert no duplica", db.upsert_trades([fila]) == 0)

        trades = db.trades()
        check("se lee lo guardado", len(trades) == 1)
        check("arranca pendiente de revisar", trades[0]["reviewed"] is False)

        # Guardar una anotación la marca revisada y conserva los datos del
        # exchange intactos.
        actualizado = db.save_note(fila["id"], {
            "notes": "Entré tarde pero la tesis era correcta.",
            "confidence": 4,
            "mindset": "Paciente",
            "strategy": "Continuación",
            "tags": ["liquidez", "4h"],
        })
        check("queda revisada", actualizado["reviewed"] is True)
        check("guarda confianza y etiquetas",
              actualizado["confidence"] == 4 and sorted(actualizado["tags"]) == ["4h", "liquidez"])
        check("el P&L del exchange no se tocó",
              abs(actualizado["net_pnl"] - fila["net_pnl"]) < 1e-9)

        # Un resync NO puede pisar las notas.
        db.upsert_trades([fila])
        check("el resync conserva la anotación", db.trades()[0]["reviewed"] is True)

        check("filtro por estado pendiente", len(db.trades(status="pending")) == 0)
        check("filtro por estado revisada", len(db.trades(status="reviewed")) == 1)
        check("filtro por resultado ganador", len(db.trades(outcome="win")) == 1)
        check("filtro por resultado perdedor", len(db.trades(outcome="loss")) == 0)
        check("filtro por etiqueta", len(db.trades(tags=["liquidez"])) == 1)
        check("las etiquetas se exigen todas",
              len(db.trades(tags=["liquidez", "inexistente"])) == 0)
        check("filtro por símbolo", len(db.trades(symbol="BTC")) == 1)
        check("filtro por lado", len(db.trades(side="SHORT")) == 0)

        valores = db.distinct_values()
        check("los selectores se pueblan con lo usado",
              valores["strategies"] == ["Continuación"] and "liquidez" in valores["tags"])

        # Vaciar todos los campos devuelve la operación a pendiente.
        vaciado = db.save_note(fila["id"], {"notes": "  ", "confidence": None,
                                            "mindset": "", "strategy": None, "tags": []})
        check("vaciar la anotación vuelve a pendiente", vaciado["reviewed"] is False)
        check("y la operación sigue existiendo", len(db.trades()) == 1)

        check("anotar algo inexistente devuelve None",
              db.save_note("BITUNIX:no-existe", {"notes": "x"}) is None)


def test_api() -> None:
    print("\nAPI")
    import os
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["JOURNAL_DB_PATH"] = str(Path(tmp) / "api.db")
        for mod in [m for m in list(sys.modules) if m.startswith("app.")]:
            del sys.modules[mod]

        # Las dependencias del servicio viven en el contenedor; en un entorno
        # suelto pueden faltar. Eso salta el bloque, no lo rompe: los tests de
        # arriba no necesitan ninguna.
        try:
            from fastapi.testclient import TestClient  # noqa: PLC0415
            from app.main import app, db as apidb  # noqa: PLC0415
        except ImportError as e:
            print(f"  (saltado: falta una dependencia del servicio — {e.name})")
            return

        account_id = apidb.ensure_account("BITUNIX", "Bitunix")
        apidb.upsert_trades([normalize_position(POSICION_GANADORA, account_id)])

        with TestClient(app) as client:
            r = client.get("/api/health")
            check("health responde", r.status_code == 200 and r.json()["ok"] is True)
            check("health avisa que no hay credenciales",
                  r.json()["credentials"] is False)

            r = client.get("/api/trades")
            check("lista operaciones", r.status_code == 200 and r.json()["count"] == 1)
            check("cuenta las pendientes", r.json()["pending_review"] == 1)

            r = client.get("/api/summary")
            check("resumen responde", r.status_code == 200 and r.json()["trades"] == 1)

            r = client.patch("/api/trades/BITUNIX:1234567890",
                             json={"notes": "Buena ejecución", "confidence": 5})
            check("guarda la anotación", r.status_code == 200 and r.json()["reviewed"] is True)

            r = client.patch("/api/trades/BITUNIX:no-existe", json={"notes": "x"})
            check("404 si la operación no existe", r.status_code == 404)

            r = client.patch("/api/trades/BITUNIX:1234567890", json={"confidence": 9})
            check("rechaza confianza fuera de 1..5", r.status_code == 422)

            r = client.post("/api/sync")
            check("sync sin credenciales avisa en vez de romper",
                  r.status_code == 200 and r.json()["ok"] is False
                  and "credenciales" in r.json()["error"].lower())


if __name__ == "__main__":
    test_firma()
    test_normalizacion()
    test_desglose_fees()
    test_metricas()
    test_zona_horaria()
    test_db()
    test_api()

    print()
    if fallos:
        print(f"HAY {len(fallos)} FALLAS: {', '.join(fallos)}")
        sys.exit(1)
    print("Todo OK")
