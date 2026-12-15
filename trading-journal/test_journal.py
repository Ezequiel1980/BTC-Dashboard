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
import os
import sys
import tempfile
from pathlib import Path

# El servicio sólo atiende a un Host conocido (anti DNS rebinding); el cliente de pruebas llega como "testserver".
os.environ.setdefault("JOURNAL_ALLOWED_HOSTS", "testserver")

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


def test_borrar_cuenta() -> None:
    print("\nBORRAR CUENTA ENTERA")
    with tempfile.TemporaryDirectory() as tmp:
        db = Database(str(Path(tmp) / "t.db"))
        a = db.ensure_account("BITUNIX", "Bitunix")
        b = db.ensure_account("BITUNIX", "Otra")
        fa = normalize_position(POSICION_GANADORA, a)
        fb = dict(normalize_position(POSICION_GANADORA, b))
        fb["id"] = "BITUNIX:otra-1"
        fb["position_id"] = "otra-1"
        db.upsert_trades([fa, fb])
        db.save_note(fa["id"], {"notes": "x", "tags": ["t"]})
        db.agregar_credencial("BITUNIX", "Bitunix", "e1", "e2", "ab..cd")
        db.agregar_credencial("BITUNIX", "Otra", "e1", "e2", "ef..gh")

        r = db.borrar_cuenta(a)
        check("devuelve lo que se llevó",
              r == {"label": "Bitunix", "trades": 1, "credenciales": 1})
        check("la cuenta ya no está", [x["id"] for x in db.accounts()] == [b])
        check("sus operaciones se fueron, las de la otra no",
              [t["id"] for t in db.trades()] == [fb["id"]])
        check("la credencial de la otra sigue",
              [c["label"] for c in db.credenciales()] == ["Otra"])
        check("borrar una cuenta inexistente devuelve None",
              db.borrar_cuenta(9999) is None)
        check("una cuenta borrada se puede volver a crear vacía",
              db.accounts() and db.ensure_account("BITUNIX", "Bitunix") != a)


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

        with TestClient(app, headers={"Origin": "http://testserver"}) as client:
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


def test_varias_cuentas() -> None:
    """
    Varias cuentas de Bitunix por entorno, y lo que puede salir mal.

    Lo que de verdad importa acá no es que lean dos claves: es que dos
    cuentas NO terminen mezcladas. La clave de `journal_accounts` es
    (exchange, label), asi que dos cuentas con la misma etiqueta
    compartirian account_id y sus operaciones quedarian en la misma bolsa,
    sin forma de separarlas despues ni senal de que paso.
    """
    print("\nVARIAS CUENTAS")

    import os

    from app.config import Settings

    previos = {k: v for k, v in os.environ.items()
               if k.startswith("JOURNAL_BITUNIX_")}

    def limpiar() -> None:
        for k in list(os.environ):
            if k.startswith("JOURNAL_BITUNIX_"):
                del os.environ[k]

    try:
        # ── dos cuentas, la segunda con sufijo ─────────────────────────────
        limpiar()
        os.environ.update({
            "JOURNAL_BITUNIX_API_KEY": "k1",
            "JOURNAL_BITUNIX_SECRET_KEY": "s1",
            "JOURNAL_BITUNIX_API_KEY_2": "k2",
            "JOURNAL_BITUNIX_SECRET_KEY_2": "s2",
            "JOURNAL_BITUNIX_LABEL_2": "Scalping",
        })
        st = Settings()
        check("lee las dos cuentas", len(st.bitunix_cuentas) == 2,
              f"-> {len(st.bitunix_cuentas)}")
        check("la segunda usa su propia clave",
              st.bitunix_cuentas[1].api_key == "k2")
        check("etiqueta por defecto de la primera",
              st.bitunix_cuentas[0].label == "Bitunix")
        check("etiqueta explicita de la segunda",
              st.bitunix_cuentas[1].label == "Scalping")

        # ── el secret no sale a la UI ──────────────────────────────────────
        publicas = st.cuentas_publicas()
        serializado = repr(publicas)
        check("las cuentas publicas no llevan el secret",
              "s1" not in serializado and "s2" not in serializado
              and "k1" not in serializado and "k2" not in serializado,
              serializado)
        check("las cuentas publicas dicen que variable tocar",
              publicas[1]["variable"] == "JOURNAL_BITUNIX_API_KEY_2")

        # ── etiquetas repetidas ────────────────────────────────────────────
        limpiar()
        os.environ.update({
            "JOURNAL_BITUNIX_API_KEY": "k1",
            "JOURNAL_BITUNIX_SECRET_KEY": "s1",
            "JOURNAL_BITUNIX_LABEL": "Bitunix",
            "JOURNAL_BITUNIX_API_KEY_2": "k2",
            "JOURNAL_BITUNIX_SECRET_KEY_2": "s2",
            "JOURNAL_BITUNIX_LABEL_2": "Bitunix",
        })
        st = Settings()
        etiquetas = [c.label for c in st.bitunix_cuentas]
        check("dos cuentas con la misma etiqueta no colisionan",
              len(set(etiquetas)) == 2, f"-> {etiquetas}")

        # ── huecos en la numeracion ────────────────────────────────────────
        #
        # La _3 definida y la _2 no. Cortar en el primer hueco dejaria la _3
        # afuera en silencio, que es el error caro: el journal mostraria
        # menos operaciones de las que hay sin decir nada.
        limpiar()
        os.environ.update({
            "JOURNAL_BITUNIX_API_KEY": "k1",
            "JOURNAL_BITUNIX_SECRET_KEY": "s1",
            "JOURNAL_BITUNIX_API_KEY_3": "k3",
            "JOURNAL_BITUNIX_SECRET_KEY_3": "s3",
        })
        st = Settings()
        check("un hueco en la numeracion no esconde la siguiente",
              len(st.bitunix_cuentas) == 2
              and st.bitunix_cuentas[1].api_key == "k3",
              f"-> {[c.sufijo for c in st.bitunix_cuentas]}")

        # ── credenciales a medias ──────────────────────────────────────────
        limpiar()
        os.environ.update({
            "JOURNAL_BITUNIX_API_KEY": "k1",
            "JOURNAL_BITUNIX_SECRET_KEY": "s1",
            "JOURNAL_BITUNIX_API_KEY_2": "k2",   # sin el secret
        })
        st = Settings()
        check("una cuenta a medias no se sincroniza",
              len(st.bitunix_cuentas) == 1)
        check("una cuenta a medias se reporta",
              st.cuentas_incompletas == ("_2",),
              f"-> {st.cuentas_incompletas}")

        # ── sin ninguna ────────────────────────────────────────────────────
        limpiar()
        st = Settings()
        check("sin credenciales no hay cuentas",
              not st.bitunix_cuentas and not st.has_bitunix_credentials)

    finally:
        limpiar()
        os.environ.update(previos)


def test_sync_por_cuenta() -> None:
    """
    `sync_todas` recorre las cuentas y una que falla no corta a las demas.

    Es la razon por la que el sync se partio en dos funciones. Con una sola
    cuenta, que el sync tirara daba igual: no habia nada mas que
    sincronizar. Con varias, una clave vencida en una cuenta no puede dejar
    sin actualizar a las otras.
    """
    print("\nSYNC CON VARIAS CUENTAS")

    import os

    from app import sync as sync_mod
    from app.config import CuentaBitunix

    class ClienteOK:
        def history_positions(self, start_ms: int) -> list:
            return [POSICION_GANADORA]

    class ClienteRoto:
        def history_positions(self, start_ms: int) -> list:
            raise RuntimeError("401 clave vencida")

    with tempfile.TemporaryDirectory() as d:
        db = Database(str(Path(d) / "t.db"))

        buena = CuentaBitunix("k1", "s1", "Buena", "")
        rota = CuentaBitunix("k2", "s2", "Rota", "_2")

        r1 = sync_mod.sync_bitunix(db, client=ClienteOK(), cuenta=buena)
        r2 = sync_mod.sync_bitunix(db, client=ClienteRoto(), cuenta=rota)

        check("la cuenta sana sincroniza", r1.get("ok") is True)
        check("la cuenta rota devuelve el error sin tirar",
              r2.get("ok") is False and "401" in str(r2.get("error")))

        cuentas = {a["label"]: a for a in db.accounts()}
        check("las dos cuentas existen en la base",
              set(cuentas) == {"Buena", "Rota"}, f"-> {set(cuentas)}")
        check("las operaciones quedan en la cuenta que las trajo",
              cuentas["Buena"]["trades"] == 1 and cuentas["Rota"]["trades"] == 0)
        check("el error queda asociado a SU cuenta",
              bool(cuentas["Rota"]["last_error"])
              and not cuentas["Buena"]["last_error"])

        # El agregado no puede decir que salio bien si una fallo.
        previos = {k: v for k, v in os.environ.items()
                   if k.startswith("JOURNAL_BITUNIX_")}
        try:
            for k in list(os.environ):
                if k.startswith("JOURNAL_BITUNIX_"):
                    del os.environ[k]
            agregado = sync_mod.sync_todas(db)
            check("sin cuentas configuradas, sync_todas avisa",
                  agregado.get("ok") is False
                  and "credenciales" in str(agregado.get("error")).lower())
        finally:
            os.environ.update(previos)


def test_secretos() -> None:
    """El cifrado de las credenciales que se cargan desde la UI."""
    print("\nSECRETOS")

    import hashlib

    from app.secretos import cifrar, descifrar, enmascarar

    clave = hashlib.sha256(b"una").digest()
    otra = hashlib.sha256(b"otra").digest()
    secreto = "6d56c7e8d34c19ca475b390b347860cc"

    blob = cifrar(secreto, clave)
    check("ida y vuelta", descifrar(blob, clave) == secreto)
    check("el blob no contiene el secreto", secreto not in blob, blob)
    check("dos cifrados del mismo texto no son iguales",
          cifrar(secreto, clave) != cifrar(secreto, clave))
    check("con otra clave no se puede leer", descifrar(blob, otra) is None)

    # Un bit cambiado tiene que dar None y no un texto distinto. Sin tag, el
    # sync fallaria con un 401 de Bitunix y el error apuntaria al exchange
    # en vez de a la base.
    partes = blob.split(":")
    roto = ":".join(partes[:2] + ["AAAA" + partes[2][4:]] + partes[3:])
    check("un blob manipulado se detecta", descifrar(roto, clave) is None)
    check("basura no rompe", descifrar("cualquier cosa", clave) is None)
    check("vacio no rompe", descifrar("", clave) is None)

    m = enmascarar("476b1eb859765f178e773184571dbe6a")
    check("la mascara deja las puntas", m.startswith("476b") and m.endswith("be6a"))
    check("la mascara esconde el medio", "1eb859765f178e77318457" not in m, m)
    check("una clave corta se enmascara entera",
          "ab" not in enmascarar("abcd"))


def test_alta_de_cuenta() -> None:
    """
    El alta desde la UI: valida, cifra, y nunca devuelve el secret.
    """
    print("\nALTA DE CUENTA")

    import os

    from fastapi.testclient import TestClient

    with tempfile.TemporaryDirectory() as d:
        previos = dict(os.environ)
        os.environ["JOURNAL_DB_PATH"] = str(Path(d) / "j.db")
        os.environ["JOURNAL_SECRET_KEY"] = "clave-de-prueba"
        for k in list(os.environ):
            if k.startswith("JOURNAL_BITUNIX_"):
                del os.environ[k]

        # Los modulos leen el entorno al importarse, asi que se recargan.
        for mod in ("app.config", "app.db", "app.secretos", "app.cuentas",
                    "app.sync", "app.main"):
            sys.modules.pop(mod, None)

        try:
            from app.main import app  # noqa: PLC0415
            from app import main as main_mod  # noqa: PLC0415

            cliente = TestClient(app, headers={"Origin": "http://testserver"})

            # Una clave que Bitunix rechaza no se guarda.
            class Rechaza:
                def __init__(self, *a, **k):
                    pass

                def history_positions(self, *a, **k):
                    raise main_mod.BitunixError("Invalid API key")

            original = main_mod.BitunixClient
            main_mod.BitunixClient = Rechaza
            r = cliente.post("/api/cuentas", json={
                "label": "Mala", "api_key": "k" * 10, "secret_key": "s" * 10})
            check("una clave rechazada no se guarda",
                  r.status_code == 400 and "Invalid API key" in r.text)
            check("y no queda en la base",
                  not main_mod.db.credenciales())

            # Una que anda, si.
            class Anda:
                def __init__(self, *a, **k):
                    pass

                def history_positions(self, *a, **k):
                    return [POSICION_GANADORA]

            # Tambien en app.sync: el sync que corre despues del alta
            # construye SU cliente desde ahi, no desde main. Sin parchear
            # los dos, el alta valida contra el doble y el sync sale a la
            # red de verdad — y el test de "borrar la clave no borra las
            # operaciones" se quedaba sin operaciones que conservar.
            from app import sync as sync_mod  # noqa: PLC0415
            sync_original = sync_mod.BitunixClient
            sync_mod.BitunixClient = Anda

            main_mod.BitunixClient = Anda
            r = cliente.post("/api/cuentas", json={
                "label": "Buena", "api_key": "476b1eb8" + "x" * 8,
                "secret_key": "6d56c7e8" + "y" * 8})
            check("una clave valida se guarda", r.status_code == 200, r.text)

            filas = main_mod.db.credenciales()
            check("queda una credencial", len(filas) == 1)
            guardado = str(filas[0])
            check("el secret NO queda legible en la base",
                  "6d56c7e8yyyyyyyy" not in guardado)
            check("la api key tampoco",
                  "476b1eb8xxxxxxxx" not in guardado)

            # Lo que sale del servidor.
            salida = cliente.get("/api/accounts").text
            check("el secret no sale por la API", "6d56c7e8yyyyyyyy" not in salida)
            check("la api key no sale por la API",
                  "476b1eb8xxxxxxxx" not in salida)
            check("sale la mascara", "476b" in salida and "xxxx" in salida,
                  salida[:200])

            # Etiqueta repetida.
            r = cliente.post("/api/cuentas", json={
                "label": "Buena", "api_key": "a" * 10, "secret_key": "b" * 10})
            check("no se puede repetir la etiqueta", r.status_code == 409)

            # Y se puede borrar sin perder las operaciones.
            antes = len(main_mod.db.trades())
            cred_id = filas[0]["id"]
            r = cliente.delete(f"/api/cuentas/{cred_id}")
            check("se borra la credencial", r.status_code == 200)
            check("no quedan credenciales", not main_mod.db.credenciales())
            check("pero las operaciones siguen",
                  len(main_mod.db.trades()) == antes and antes > 0,
                  f"antes {antes}, ahora {len(main_mod.db.trades())}")
            check("borrar algo inexistente da 404",
                  cliente.delete("/api/cuentas/9999").status_code == 404)

            main_mod.BitunixClient = original
            sync_mod.BitunixClient = sync_original
        finally:
            os.environ.clear()
            os.environ.update(previos)
            for mod in ("app.config", "app.db", "app.secretos", "app.cuentas",
                        "app.sync", "app.main"):
                sys.modules.pop(mod, None)


def test_solo_mismo_origen() -> None:
    print("\nEscrituras de otro origen")
    import os
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["JOURNAL_DB_PATH"] = str(Path(tmp) / "origen.db")
        for mod in [m for m in list(sys.modules) if m.startswith("app.")]:
            del sys.modules[mod]
        try:
            from fastapi.testclient import TestClient  # noqa: PLC0415
            from app.main import app  # noqa: PLC0415
        except ImportError as e:
            print(f"  (saltado: falta una dependencia del servicio — {e.name})")
            return
        with TestClient(app) as c:
            for metodo, ruta in (("post", "/api/sync"), ("post", "/api/marcar-sin-stop"),
                                 ("post", "/api/test-alerta"), ("delete", "/api/cuentas/1"),
                                 ("patch", "/api/trades/x")):
                r = getattr(c, metodo)(ruta)
                check(f"{metodo.upper()} {ruta} sin Origin: 403", r.status_code == 403)
                r = getattr(c, metodo)(ruta, headers={"Origin": "http://otra-pagina.example"})
                check(f"{metodo.upper()} {ruta} con Origin ajeno: 403", r.status_code == 403)
            r = c.post("/api/sync", headers={"Origin": "null"})
            check("Origin 'null' (iframe sandbox): 403", r.status_code == 403)
            r = c.post("/api/sync", headers={"Origin": "http://testserver"})
            check("con Origin propio pasa el filtro", r.status_code != 403)
            r = c.get("/api/health")
            check("GET sin Origin sigue andando", r.status_code == 200)


def test_host_conocido() -> None:
    print("\nHost conocido (anti DNS rebinding)")
    import os
    previo = os.environ.pop("JOURNAL_ALLOWED_HOSTS", None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["JOURNAL_DB_PATH"] = str(Path(tmp) / "hosts.db")
            for mod in [m for m in list(sys.modules) if m.startswith("app.")]:
                del sys.modules[mod]
            try:
                from fastapi.testclient import TestClient  # noqa: PLC0415
                from app.main import app, host_permitido  # noqa: PLC0415
            except ImportError as e:
                print(f"  (saltado: falta una dependencia del servicio — {e.name})")
                return

            for h in ("172.26.176.8", "172.26.176.8:80", "127.0.0.1:8091", "localhost", "localhost:8091", "OpenClaw-VM2",
                      "openclaw-vm2:80", "[::1]:8091", "[fe80::1]", "::1", "192.168.1.50"):
                check(f"permitido: {h}", host_permitido(h))
            for h in ("", "evil.example", "evil.example:80", "172.26.176.8.evil.example", "localhost.evil.example",
                      "openclaw-vm2.evil.example", "testserver", "[::1", "1.2.3.4.5"):
                check(f"rechazado: {h!r}", not host_permitido(h))

            os.environ["JOURNAL_ALLOWED_HOSTS"] = " mi-pc , OTRO.lan "
            check("JOURNAL_ALLOWED_HOSTS agrega nombres (sin importar mayúsculas ni espacios)",
                  host_permitido("mi-pc:80") and host_permitido("otro.lan") and not host_permitido("evil.example"))
            os.environ.pop("JOURNAL_ALLOWED_HOSTS")

            with TestClient(app) as c:
                # el caso del ataque: el Origin COINCIDE con el Host porque ambos son el dominio del atacante
                r = c.post("/api/sync", headers={"Host": "evil.example", "Origin": "http://evil.example"})
                check("rebinding: escritura con Origin=Host de otro dominio: 403", r.status_code == 403)
                check("   y el motivo es el host, no el origen", "host" in r.json()["detail"])
                r = c.get("/api/health", headers={"Host": "evil.example"})
                check("rebinding: la LECTURA tampoco pasa", r.status_code == 403)
                r = c.get("/api/trades", headers={"Host": "evil.example"})
                check("rebinding: /api/trades tampoco", r.status_code == 403)
                r = c.get("/api/health", headers={"Host": "172.26.176.8"})
                check("por IP, funciona", r.status_code == 200)
                r = c.get("/api/health", headers={"Host": "localhost:8091"})
                check("localhost:8091 (el healthcheck del contenedor), funciona", r.status_code == 200)
                r = c.post("/api/sync", headers={"Host": "172.26.176.8", "Origin": "http://172.26.176.8"})
                check("escritura legítima por IP con su Origin pasa el filtro", r.status_code != 403)
    finally:
        if previo is not None:
            os.environ["JOURNAL_ALLOWED_HOSTS"] = previo
        for mod in [m for m in list(sys.modules) if m.startswith("app.")]:
            sys.modules.pop(mod, None)


def _trade_bot(**kw) -> dict:
    t = {"estado": "cerrado", "modo": "LIVE", "order_link_id": "liqAAA", "symbol": "ETHUSDT", "side": "short",
         "setup": "A", "entry": 2385.71, "stop": 2395.72, "targets": [2353.0], "qty": 5.74, "qty_cerrada": 5.74,
         "salida": 2353.32, "pnl_usd": 176.41, "r_multiple": 3.07, "riesgo_usd": 57.46,
         "motivo_cierre": "objetivo (TP)", "abierto_at": "2026-10-24T02:16:10Z", "llenado_at": "2026-10-24T03:00:00Z",
         "cerrado_at": "2026-10-24T14:15:29Z", "margen_usd": 3000.0, "notional_usd": 13700.0,
         "config_version": "cfg1", "variante_activa": "V1", "entorno": "demo"}
    t.update(kw)
    return t


def test_trades_del_bot() -> None:
    print("\nTrades del LIQ-Bot en el Journal")
    import json
    import os
    from datetime import datetime, timezone
    with tempfile.TemporaryDirectory() as tmp:
        feed = Path(tmp) / "feed.json"
        os.environ["JOURNAL_DB_PATH"] = str(Path(tmp) / "bot.db")
        os.environ["JOURNAL_BOT_FEED"] = str(feed)
        for mod in [m for m in list(sys.modules) if m.startswith("app.")]:
            del sys.modules[mod]
        try:
            from fastapi.testclient import TestClient  # noqa: PLC0415
            from app import alertas, bot_import, metrics, plan  # noqa: PLC0415
            from app.main import app, db  # noqa: PLC0415
            from app.config import settings  # noqa: PLC0415
        except ImportError as e:
            print(f"  (saltado: falta una dependencia del servicio — {e.name})")
            return

        GENERADO = "2026-11-21T12:00:00Z"
        AHORA = datetime.strptime(GENERADO, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() + 120

        def escribir(trades, generado=GENERADO, formato=1):
            feed.write_text(json.dumps({"formato": formato, "generado_at": generado, "trades": trades}), encoding="utf-8")

        # ── normalizar ──────────────────────────────────────────────────────
        n = bot_import.normalizar(_trade_bot(), 7)
        check("LIVE: id propio, exchange LIQBOT y lado en mayúsculas",
              n["id"] == "LIQBOT:liqAAA" and n["exchange"] == "LIQBOT" and n["side"] == "SHORT")
        check("LIVE: el PnL es el del exchange, tal cual", n["net_pnl"] == 176.41 and n["realized_pnl"] == 176.41)
        check("no se inventan comisiones ni bruto", n["fee"] is None and n["gross_pnl"] is None and n["funding"] is None)
        check("entra por la hora de llenado, no la de la orden", n["opened_at"] == "2026-10-24 03:00:00")
        check("duración en segundos", n["duration_sec"] == (11 * 3600 + 15 * 60 + 29))
        check("apalancamiento = nocional / margen", n["leverage"] == 5)
        check("trae el plan del bot (stop, objetivo, setup) y su R", n["plan_stop"] == 2395.72 and
              n["plan_target"] == 2353.0 and n["bot_setup"] == "A" and n["r_neto"] == 3.07 and n["risk_usd"] == 57.46)
        sim = bot_import.normalizar(_trade_bot(modo="VIRTUAL", order_link_id="liqSIM", pnl_usd=None,
                                               r_multiple=-1.2029, riesgo_usd=59.22), 8)
        check("simulado sin pnl_usd: R neto x riesgo", sim["net_pnl"] == round(-1.2029 * 59.22, 4))
        check("sin llenado cae a la hora de la orden",
              bot_import.normalizar(_trade_bot(llenado_at=None), 7)["opened_at"] == "2026-10-24 02:16:10")
        for nombre, malo in (("cancelado", _trade_bot(estado="cancelado")),
                             ("sin order_link_id", _trade_bot(order_link_id=None)),
                             ("LIVE sin pnl_usd (no se inventa)", _trade_bot(pnl_usd=None)),
                             ("fecha de cierre ilegible", _trade_bot(cerrado_at="ayer")),
                             ("lado desconocido", _trade_bot(side="raro"))):
            check(f"se omite: {nombre}", bot_import.normalizar(malo, 7) is None)

        # ── feed ausente, corrupto, de otro formato, vencido ───────────────
        r = bot_import.importar(db, str(feed), ahora=AHORA)
        check("sin feed: no hace nada y no es un error", r["ok"] and r.get("skipped") and not db.accounts())
        feed.write_text("{esto no es json", encoding="utf-8")
        r = bot_import.importar(db, str(feed), ahora=AHORA)
        check("feed corrupto: error claro, sin tirar ni crear cuentas", r["ok"] is False and "ilegible" in r["error"] and not db.accounts())
        escribir([], formato=99)
        check("formato desconocido: error claro", bot_import.importar(db, str(feed), ahora=AHORA)["ok"] is False)

        # ── dos cuentas separadas ───────────────────────────────────────────
        escribir([_trade_bot(),
                  _trade_bot(order_link_id="liqBBB", symbol="BTCUSDT", side="long", pnl_usd=-70.4431,
                             r_multiple=-1.283, riesgo_usd=54.9, setup="B", targets=[], stop=60000.0),
                  _trade_bot(modo="VIRTUAL", order_link_id="liqSIM", pnl_usd=None, r_multiple=-1.2029, riesgo_usd=59.22),
                  _trade_bot(order_link_id="liqCAN", estado="cancelado"),
                  _trade_bot(order_link_id="liqRARO", pnl_usd=None)])
        r = bot_import.importar(db, str(feed), ahora=AHORA)
        cuentas = {a["label"]: a for a in db.accounts()}
        check("quedan exactamente dos cuentas del bot", set(cuentas) == {"LIQ-Bot (Bybit demo)", "LIQ-Bot (simulado)"})
        check("los reales van a la cuenta demo y el simulado aparte",
              cuentas["LIQ-Bot (Bybit demo)"]["trades"] == 2 and cuentas["LIQ-Bot (simulado)"]["trades"] == 1)
        check("importa 3, omite 1 que no se puede representar y no cuenta el cancelado",
              r["nuevos"] == 3 and r["omitidos"] == 1 and r["ok"])
        check("ambas cuentas son del exchange LIQBOT", all(a["exchange"] == "LIQBOT" for a in cuentas.values()))
        check("la sincronización queda limpia", all(a["last_error"] is None and a["last_sync_at"] for a in cuentas.values()))
        r = bot_import.importar(db, str(feed), ahora=AHORA)
        check("importar de nuevo no duplica nada (idempotente)", r["nuevos"] == 0 and
              sum(a["trades"] for a in db.accounts()) == 3)
        escribir([_trade_bot(r_multiple=2.5, pnl_usd=150.0)])
        bot_import.importar(db, str(feed), ahora=AHORA)
        fila = [t for t in db.trades(account_id=cuentas["LIQ-Bot (Bybit demo)"]["id"]) if t["position_id"] == "liqAAA"][0]
        check("un cambio en el bot actualiza el trade existente", fila["r_neto"] == 2.5 and fila["net_pnl"] == 150.0)

        # ── el feed vencido avisa en la pantalla de Cuentas ─────────────────
        r = bot_import.importar(db, str(feed), ahora=AHORA + 3 * 3600)
        cta = [a for a in db.accounts() if a["label"] == "LIQ-Bot (Bybit demo)"][0]
        check("feed vencido: ok False y el error queda en la cuenta",
              r["ok"] is False and "desactualizado" in (cta["last_error"] or ""))

        # ── aislamiento de las estadísticas manuales ───────────────────────
        escribir([_trade_bot(), _trade_bot(order_link_id="liqBBB", symbol="BTCUSDT", side="long", pnl_usd=-70.4431,
                                           r_multiple=-1.283, riesgo_usd=54.9, setup="B")])
        bot_import.importar(db, str(feed), ahora=AHORA)
        cuentas = {a["label"]: a for a in db.accounts()}
        id_bot = cuentas["LIQ-Bot (Bybit demo)"]["id"]
        manual = db.ensure_account("BITUNIX", "Bitunix")
        db.upsert_trades([normalize_position(POSICION_GANADORA, manual)])
        sin_cuenta = db.trades()
        check("sin elegir cuenta NO aparecen trades del bot", sin_cuenta and all(t["exchange"] == "BITUNIX" for t in sin_cuenta))
        check("eligiendo la cuenta del bot, sí", {t["exchange"] for t in db.trades(account_id=id_bot)} == {"LIQBOT"})
        resumen_manual = metrics.summarize(plan.aplicar(db.trades(), settings), settings.tz, settings)
        check("las estadísticas manuales cuentan sólo las manuales", resumen_manual["trades"] == len(sin_cuenta))

        # ── disciplina y Telegram ─────────────────────────────────────────
        filas_bot = plan.aplicar(db.trades(account_id=id_bot), settings)
        perdedor = [t for t in filas_bot if t["position_id"] == "liqBBB"][0]
        check("un -1,28R normal del bot NO es 'stop no respetado'",
              perdedor["alertas"] == [] and perdedor["cumple_plan"] is None and perdedor["r_real"] == -1.283)
        check("el R del bot es el suyo, no net/200", filas_bot[0]["r_real"] == filas_bot[0]["r_neto"])
        enviados = []

        class _Cfg:                                    # Telegram "configurado": prueba el camino que sí mandaría
            has_telegram = True
            max_loss_r = settings.max_loss_r
        original = (alertas.settings, alertas.enviar)
        alertas.settings, alertas.enviar = _Cfg(), lambda texto: enviados.append(texto) or True
        try:
            check("avisar_perdidas no manda NADA por trades del bot", alertas.avisar_perdidas(db, filas_bot) == 0 and not enviados)
            control = [{"id": "BITUNIX:control", "symbol": "BTCUSDT", "side": "LONG", "net_pnl": -500.0,
                        "alertas": [plan.STOP_NO_RESPETADO], "r_real": -2.5}]
            check("(control) el mismo canal SÍ avisa un stop manual roto", alertas.avisar_perdidas(db, control) == 1)
        finally:
            alertas.settings, alertas.enviar = original
        with db.connect() as c:
            avisados = c.execute("SELECT COUNT(*) FROM journal_avisos WHERE trade_id LIKE 'LIQBOT:%'").fetchone()[0]
        check("cada trade del bot, de las dos cuentas, quedó registrado como ya avisado", avisados == 3)

        # ── lo que no debe tocar ────────────────────────────────────────────
        db.marcar_sin_stop()
        with db.connect() as c:
            notas_bot = c.execute("SELECT COUNT(*) FROM journal_notes WHERE trade_id LIKE 'LIQBOT:%'").fetchone()[0]
        check("'marcar sin stop' no toca a los trades del bot", notas_bot == 0)
        check("los trades del bot siguen 'pendientes de revisar'", all(not t["reviewed"] for t in db.trades(account_id=id_bot)))
        check("el filtro por setup encuentra el del bot", [t["position_id"] for t in db.trades(account_id=id_bot, setup="B")] == ["liqBBB"])
        check("los selectores ofrecen los setups del bot", {"A", "B"} <= set(db.distinct_values()["setups"]))

        # ── API ─────────────────────────────────────────────────────────────
        with TestClient(app, headers={"Origin": "http://testserver"}) as c:
            r = c.get(f"/api/trades?account_id={id_bot}").json()
            check("API: los trades del bot traen su plan y no tienen alertas",
                  r["count"] == 2 and all(t["alertas"] == [] and t["es_bot"] for t in r["trades"]) and
                  {t["stop_planeado"] for t in r["trades"]} == {2395.72})
            check("API: sin cuenta, sólo manuales", c.get("/api/trades").json()["count"] == len(sin_cuenta))
            s = c.get(f"/api/summary?account_id={id_bot}").json()
            check("API: el resumen del bot no usa el R fijo del plan manual", s["r_value"] is None and s["trades"] == 2)
            nota = c.patch(f"/api/trades/LIQBOT:liqAAA", json={"notes": "entrada limpia", "confidence": 4})
            check("se puede anotar un trade del bot y conserva su plan",
                  nota.status_code == 200 and nota.json()["notes"] == "entrada limpia" and nota.json()["stop_planeado"] == 2395.72)
            check("tras anotarlo deja de estar pendiente", [t["reviewed"] for t in db.trades(account_id=id_bot)
                                                            if t["position_id"] == "liqAAA"] == [True])
            r = c.post("/api/sync")
            check("el sync manual también trae lo del bot", "bot" in r.json())


def test_migrar_clave() -> None:
    print("\nMigración de la clave maestra")
    import hashlib
    import os
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["JOURNAL_DB_PATH"] = str(Path(tmp) / "mig.db")
        os.environ.pop("JOURNAL_SECRET_KEY", None)
        for mod in [m for m in list(sys.modules) if m.startswith("app.")]:
            del sys.modules[mod]
        try:
            from app import migrar_clave, secretos  # noqa: PLC0415
            from app.db import Database  # noqa: PLC0415
        except ImportError as e:
            print(f"  (saltado: falta una dependencia del servicio — {e.name})")
            return

        K = lambda txt: hashlib.sha256(txt.encode()).digest()   # noqa: E731
        vieja, nueva, otra = K("clave-vieja"), K("clave-nueva"), K("otra-cualquiera")

        def base(nombre, filas):
            d = Database(str(Path(tmp) / nombre))
            for label, ak, sk, clave in filas:
                d.agregar_credencial("BITUNIX", label, secretos.cifrar(ak, clave), secretos.cifrar(sk, clave),
                                     secretos.enmascarar(ak))
            return d

        def leer(d, clave):
            return [(f["label"], secretos.descifrar(f["api_key_enc"], clave), secretos.descifrar(f["secret_enc"], clave))
                    for f in d.credenciales()]

        # ── el caso real: una credencial bajo la clave vieja ───────────────
        d = base("a.db", [("Whalesmaker", "AK-ORIGINAL-1234", "SK-ORIGINAL-5678", vieja)])
        antes = d.credenciales()[0]
        r = migrar_clave.migrar(d, vieja, nueva, simular=True)
        check("simular no escribe nada", d.credenciales()[0] == antes and r["simulado"] and r["a_migrar"] == ["Whalesmaker"])
        r = migrar_clave.migrar(d, vieja, nueva)
        check("migra la credencial", r["a_migrar"] == ["Whalesmaker"] and r["ya_migradas"] == [])
        check("con la clave nueva se lee EXACTAMENTE el texto original",
              leer(d, nueva) == [("Whalesmaker", "AK-ORIGINAL-1234", "SK-ORIGINAL-5678")])
        check("con la clave vieja ya NO se lee", leer(d, vieja) == [("Whalesmaker", None, None)])
        check("la máscara pública no cambia", d.credenciales()[0]["api_key_mask"] == secretos.enmascarar("AK-ORIGINAL-1234"))
        check("el blob cambió (no quedó el cifrado viejo)", d.credenciales()[0]["api_key_enc"] != antes["api_key_enc"])
        r = migrar_clave.migrar(d, vieja, nueva)
        check("correrla de nuevo es inofensiva (idempotente)", r["a_migrar"] == [] and r["ya_migradas"] == ["Whalesmaker"] and
              leer(d, nueva) == [("Whalesmaker", "AK-ORIGINAL-1234", "SK-ORIGINAL-5678")])

        # ── varias, mezcladas ───────────────────────────────────────────────
        d = base("b.db", [("Vieja1", "AK1-xxxxxxxx", "SK1-xxxxxxxx", vieja), ("YaNueva", "AK2-xxxxxxxx", "SK2-xxxxxxxx", nueva),
                          ("Vieja3", "AK3-xxxxxxxx", "SK3-xxxxxxxx", vieja)])
        r = migrar_clave.migrar(d, vieja, nueva)
        check("mezcla: migra las viejas y deja la que ya estaba migrada",
              r["a_migrar"] == ["Vieja1", "Vieja3"] and r["ya_migradas"] == ["YaNueva"])
        check("mezcla: las tres se leen con la nueva y con el texto correcto",
              leer(d, nueva) == [("Vieja1", "AK1-xxxxxxxx", "SK1-xxxxxxxx"), ("YaNueva", "AK2-xxxxxxxx", "SK2-xxxxxxxx"),
                                 ("Vieja3", "AK3-xxxxxxxx", "SK3-xxxxxxxx")])

        # ── todo o nada ─────────────────────────────────────────────────────
        d = base("c.db", [("Buena", "AKb-xxxxxxxx", "SKb-xxxxxxxx", vieja), ("Ajena", "AKx-xxxxxxxx", "SKx-xxxxxxxx", otra)])
        antes = d.credenciales()
        try:
            migrar_clave.migrar(d, vieja, nueva)
            fallo = False
        except migrar_clave.MigracionError as e:
            fallo = "Ajena" in str(e) and "no se escribió nada" in str(e)
        check("si UNA credencial no se lee con ninguna clave, aborta y lo dice", fallo)
        check("y no escribió NADA (ni siquiera la que sí podía)", d.credenciales() == antes)

        d = base("d.db", [("X", "AKx-xxxxxxxx", "SKx-xxxxxxxx", vieja)])
        for clave_mala in (otra, None):
            antes = d.credenciales()
            try:
                migrar_clave.migrar(d, clave_mala, nueva)
                fallo = False
            except migrar_clave.MigracionError:
                fallo = True
            check(f"clave vieja equivocada ({'ninguna' if clave_mala is None else 'otra'}): aborta sin tocar nada",
                  fallo and d.credenciales() == antes)
        try:
            migrar_clave.migrar(d, vieja, vieja)
            fallo = False
        except migrar_clave.MigracionError:
            fallo = True
        check("clave vieja = nueva: se rechaza", fallo)

        # ── la verificación deshace si lo escrito no coincide ───────────────
        d = base("e.db", [("V", "AKv-xxxxxxxx", "SKv-xxxxxxxx", vieja)])
        antes = d.credenciales()
        original = migrar_clave.cifrar
        migrar_clave.cifrar = lambda texto, clave: secretos.cifrar(texto + "CORRUPTO", clave)   # cifrado defectuoso
        try:
            migrar_clave.migrar(d, vieja, nueva)
            fallo = False
        except migrar_clave.MigracionError as e:
            fallo = "verificación" in str(e)
        finally:
            migrar_clave.cifrar = original
        check("si la verificación detecta una diferencia, deshace todo", fallo and d.credenciales() == antes)
        check("tras deshacer, la credencial sigue legible con la clave vieja", leer(d, vieja) == [("V", "AKv-xxxxxxxx", "SKv-xxxxxxxx")])

        # ── sin credenciales y claves del entorno / archivo ─────────────────
        check("sin credenciales no hay nada que migrar", migrar_clave.migrar(Database(str(Path(tmp) / "f.db")), vieja, nueva)["total"] == 0)
        os.environ["JOURNAL_SECRET_KEY"] = "mi-clave-de-entorno"
        check("la clave nueva sale del entorno (sha256 del texto)", migrar_clave.clave_del_entorno() == K("mi-clave-de-entorno"))
        del os.environ["JOURNAL_SECRET_KEY"]
        check("sin variable no hay clave nueva", migrar_clave.clave_del_entorno() is None)
        ruta_key = Path(tmp) / "journal.key"
        check("sin journal.key no hay clave vieja y NO se crea una", migrar_clave.clave_del_archivo(str(Path(tmp) / "x.db")) is None
              and not ruta_key.exists())
        ruta_key.write_bytes(b"\x01\x02bytes-crudos")
        check("la clave vieja es la del archivo (sha256 de sus bytes)",
              migrar_clave.clave_del_archivo(str(Path(tmp) / "x.db")) == hashlib.sha256(b"\x01\x02bytes-crudos").digest())

        # ── de punta a punta con secretos.clave_maestra, como en producción ─
        os.environ.pop("JOURNAL_SECRET_KEY", None)
        db_path = str(Path(tmp) / "g.db")
        d = Database(db_path)
        clave_archivo = secretos.clave_maestra(db_path)           # crea journal.key como en la primera carga
        d.agregar_credencial("BITUNIX", "Real", secretos.cifrar("AKreal-1234", clave_archivo),
                             secretos.cifrar("SKreal-5678", clave_archivo), secretos.enmascarar("AKreal-1234"))
        os.environ["JOURNAL_SECRET_KEY"] = "clave-del-entorno-larga-y-segura"
        migrar_clave.migrar(d, migrar_clave.clave_del_archivo(db_path), migrar_clave.clave_del_entorno())
        clave_ahora = secretos.clave_maestra(db_path)             # con el entorno definido, manda el entorno
        f = d.credenciales()[0]
        check("de punta a punta: el servicio, con el entorno puesto, lee la credencial migrada",
              secretos.descifrar(f["api_key_enc"], clave_ahora) == "AKreal-1234" and
              secretos.descifrar(f["secret_enc"], clave_ahora) == "SKreal-5678")
        del os.environ["JOURNAL_SECRET_KEY"]
        check("y journal.key sigue ahí (respaldo, no se borra)", Path(db_path).parent.joinpath("journal.key").exists())


if __name__ == "__main__":
    test_firma()
    test_normalizacion()
    test_desglose_fees()
    test_metricas()
    test_zona_horaria()
    test_db()
    test_borrar_cuenta()
    test_varias_cuentas()
    test_sync_por_cuenta()
    test_secretos()
    test_api()
    # Al final: recarga los modulos con otro entorno y deja los de arriba
    # importados con el suyo.
    test_alta_de_cuenta()
    test_solo_mismo_origen()
    test_host_conocido()
    test_trades_del_bot()
    test_migrar_clave()

    print()
    if fallos:
        print(f"HAY {len(fallos)} FALLAS: {', '.join(fallos)}")
        sys.exit(1)
    print("Todo OK")
