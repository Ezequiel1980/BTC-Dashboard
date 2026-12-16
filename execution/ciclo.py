"""
El ciclo del bot: una pasada completa, cada 15 minutos.

EL ORDEN NO ES ARBITRARIO
------------------------
    1. Kill switch   ¿está frenado? → se corta acá, no se evalúa nada.
    2. Salud         ¿IP, auth, latencia, feed? → si no, se pausa.
    3. Reconciliar   ¿el exchange y el bot creen lo mismo?
    4. Pausas        ¿pérdida diaria, semanal o drawdown por encima del tope?
    5. Degradación   ¿algún setup en LIVE perdió el edge?
    6. Seguimiento   cerrar lo que terminó y liberar lugares.
    7. Motor         generar señales, con las posiciones abiertas de verdad.
    8. Colocar       ejecutar las válidas según el modo de su setup.

Las cinco primeras son verificaciones y van ANTES de generar señales. Es la
diferencia entre "el bot no operó porque el feed estaba caído" y "el bot operó
con datos viejos y después nos enteramos". Generar una señal con un feed
atrasado cuesta nada; ejecutarla, una posición.

El paso 5 recibe las posiciones reales y no una lista vacía: los límites de
exposición y correlación no sirven de nada si el motor cree que no hay nada
abierto. Ése era el agujero de la Fase 3 — `posiciones: List[Dict] = []` con
un comentario diciendo que lo iba a llenar la Fase 4.
"""

from __future__ import annotations

import logging
import os
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

BYBIT_ENV = os.environ.get("BYBIT_ENV", "demo").lower()


def _posiciones_para_el_motor() -> List[Dict]:
    """
    Lo que hay abierto, en el formato que esperan las reglas de exposición.

    Sale de `ordenes.abiertos()` (lo que el bot registró) y no del exchange,
    porque incluye las de PAPER: una posición simulada ocupa un lugar en los
    límites igual que una real. Si no, el paper tomaría cinco trades a la vez
    y mediría una estrategia distinta de la que se piensa operar.

    LAS VIRTUAL NO OCUPAN LUGAR. Son señales que la variante activa rechazó
    y que se registran sólo para medir qué habría hecho otra variante. Una
    operación que el bot decidió NO tomar no puede impedirle tomar las que
    sí quiere: eso convierte la medición en un freno. Con el tope en 2,
    alcanzan dos virtuales para que el bot no vuelva a operar nunca.
    """
    from . import ordenes

    out = []
    for t in ordenes.abiertos():
        if t.get("modo") == "VIRTUAL" or t.get("virtual"):
            continue
        out.append({
            "symbol": t.get("symbol"),
            "side": t.get("side"),
            "margen_usd": t.get("margen_usd") or 0,
            "modo": t.get("modo"),
        })
    return out


def _estado_del_feed() -> Dict:
    """
    Dos preguntas distintas sobre el feed de liquidaciones, no una.

        ¿El listener está vivo?      la edad de su heartbeat
        ¿Están llegando datos?       qué fuentes entregan

    Mezclarlas da un chequeo que miente en los dos sentidos. El primer intento
    de esto medía la antigüedad de `liq_state.json`, que lo escribe el
    collector cada 15 minutos: con un tope de 5, el kill switch se disparaba
    en dos de cada tres ciclos sin que nada estuviera mal. Y al revés, un
    archivo de eventos recién escrito no prueba que el listener esté sano — y
    un listener sano no escribe nada si no hubo liquidaciones.

    El heartbeat (`liq_listener_status.json`) se reescribe cada pocos segundos
    pase lo que pase, así que su edad sí mide si el proceso está vivo. Qué
    fuentes entregan es información aparte, que se reporta pero no frena: un
    mercado tranquilo no produce liquidaciones y eso no es una falla.
    """
    from pathlib import Path
    import json

    data_dir = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR",
                                                      "~/liq-collector")))
    ruta = data_dir / "liq_listener_status.json"
    if not ruta.exists():
        return {"edad_seg": None, "motivo": "no existe liq_listener_status.json"}

    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return {"edad_seg": time.time() - ruta.stat().st_mtime,
                "motivo": f"heartbeat ilegible: {e}"}

    ts = d.get("actualizado")
    t = None
    if ts:
        try:
            t = datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc)
        except Exception:  # noqa: BLE001
            t = None
    edad = ((datetime.now(timezone.utc) - t).total_seconds() if t
            else time.time() - ruta.stat().st_mtime)

    return {
        "edad_seg": edad,
        "conectado": d.get("conectado"),
        "entregando": d.get("entregando") or [],
        "eventos_total": d.get("eventos_total"),
        "eventos_ultima_ventana": d.get("eventos_ultima_ventana"),
    }


def _capital() -> Optional[float]:
    """
    El capital del bot: 50% del equity total de la cuenta UNIFIED.

    Reemplaza al esquema anterior, que lo calculaba como una constante de 200
    USD más el R acumulado. Ese esquema existía para que el piso de la etapa
    micro pudiera dispararse en demo, donde el equity de juguete es de 184.000
    USD; con el modelo nuevo el capital ES el equity y esa protección se
    traslada a las pausas por porcentaje, que funcionan igual con cualquier
    tamaño de cuenta.
    """
    from signals import capital
    return capital.capital_del_bot()


def _composicion() -> Optional[Dict]:
    """Qué hay en la billetera (USDT vs. monedas que se revalúan). None si no se pudo leer."""
    try:
        from signals import capital
        return capital.composicion()
    except Exception as e:  # noqa: BLE001 — una lectura que falla nunca tumba el ciclo
        logger.warning(f"no se pudo leer la composición de la billetera: {e}")
        return None


def _publicar_sin_romper(out: Dict) -> None:
    """Publica el estado del panel; un fallo acá no puede tapar el motivo por el que el ciclo cortó."""
    try:
        publicar_estado(out)
    except Exception as e:  # noqa: BLE001
        logger.error(f"no se pudo publicar el estado: {e!r}")


def _anotar_equity(comp, equity) -> None:
    """Una línea por hora con el saldo en USDT y el equity total (el panel dibuja la curva de la cuenta con esto)."""
    from . import pausas
    if comp and equity:
        pausas.anotar_historial({
            "equity_total": comp.get("equity_total"),
            "capital_bot": round(equity, 2), "usdt": comp["usdt_equity"],
            "expuesto_usd": comp["expuesto_a_precio_usd"], "btc_usd": comp["btc_usd"],
        })


def _ciclo_frenado(out: Dict, motivo: str) -> Dict:
    """
    Qué hace el bot mientras está frenado: NO genera ni coloca nada, pero sigue ocupándose de lo que ya existe.

      * seguimiento: registra lo que cerró (stop/objetivo) y los cambios de estado, para que el panel y el scorecard
        no queden congelados en el momento del freno;
      * cancela las entradas pendientes: un bot frenado no puede dejar riesgo nuevo esperando llenarse;
      * publica el estado: antes el ciclo cortaba acá sin publicar, y el panel mostraba "operando" y una orden viva
        durante dos días (13-15/11/2026) mientras Telegram decía FRENADO;
      * anota el saldo cada hora: el historial también se cortaba con el freno y la curva del panel quedaba congelada
        en el saldo previo a los stops que lo dispararon.
    """
    from . import avisos, seguimiento

    try:
        seg = seguimiento.actualizar()
        out["seguimiento"] = seg
        for c in seg.get("cambios") or []:
            if c.get("a") in ("cerrado", "cancelado"):
                avisos.trade_cerrado(c)
    except Exception as e:  # noqa: BLE001
        logger.error(f"seguimiento con el bot frenado: {e!r}")
    try:
        canceladas = seguimiento.cancelar_entradas_pendientes(motivo)
        if canceladas:
            out["entradas_canceladas"] = canceladas
            avisos.alarma("Kill switch: se cancelaron entradas pendientes",
                          "\n".join(f"• {c['symbol']} {c['side']} (setup {c['setup']})" for c in canceladas)
                          + "\n\nLas posiciones abiertas siguen con su stop y su objetivo en el exchange.")
    except Exception as e:  # noqa: BLE001
        logger.error(f"cancelar entradas con el bot frenado: {e!r}")
    try:
        _anotar_equity(_composicion(), _capital())
    except Exception as e:  # noqa: BLE001
        logger.error(f"historial de saldo con el bot frenado: {e!r}")
    _publicar_sin_romper(out)
    return out


def correr(*, saltear_horario: bool = False,
           symbols: Optional[List[str]] = None) -> Dict:
    """Una pasada. Devuelve qué hizo y por qué."""
    from signals import motor, salud
    from . import avisos, kill_switch, modos, ordenes, pausas, seguimiento
    from . import enfriamiento as enfriamiento_mod

    t0 = time.time()
    out: Dict = {
        "corrida_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "entorno": BYBIT_ENV,
    }

    # 1 — ¿frenado?
    if kill_switch.activo():
        e = kill_switch.leer()
        out.update({"ejecutado": False,
                    "motivo": f"kill switch activo: {e.get('motivo')}"})
        logger.warning(out["motivo"])
        return _ciclo_frenado(out, e.get("motivo") or "sin motivo")

    # 2 — salud
    #
    # Salud PAUSA, no frena. La diferencia es deliberada: una latencia alta o
    # un feed un minuto atrasado son problemas que se arreglan solos en el
    # ciclo siguiente, y disparar el kill switch por eso obligaría a una
    # reanudación manual cada vez que la red hace algo raro. Lo que sí frena
    # es el feed muy atrasado (>5 min), y eso lo mide el kill switch aparte.
    try:
        est_salud = salud.revisar()
        out["salud"] = {"puede_operar": est_salud.get("puede_operar"),
                        "problemas": est_salud.get("problemas"),
                        "latencia_ms": est_salud.get("latencia_ms")}
        if not est_salud.get("puede_operar"):
            out.update({"ejecutado": False,
                        "pausado": True,
                        "motivo": "salud: " + " | ".join(
                            est_salud.get("problemas") or ["sin detalle"])})
            logger.warning(out["motivo"])
            _publicar_sin_romper(out)
            return out
    except Exception as e:  # noqa: BLE001
        # No poder chequear la salud no es lo mismo que estar sano: se pausa.
        logger.error(f"chequeo de salud: {e!r}")
        out.update({"ejecutado": False, "pausado": True,
                    "motivo": f"no se pudo chequear la salud: {e!r}"})
        _publicar_sin_romper(out)
        return out

    # 2b — el registro de operaciones tiene que poder leerse.
    #
    # Si bot_trades.json existe pero está roto, el bot no sabe qué tiene abierto:
    # seguir lo haría abrir duplicadas y el próximo guardado pisaría el historial.
    # Se PAUSA (no latcha): cuando el archivo se repara, el ciclo siguiente sigue
    # solo. Queda una copia del roto en bot_trades.json.ilegible.
    try:
        ordenes._leer_trades()
    except Exception as e:  # noqa: BLE001
        logger.error(f"registro de operaciones ilegible: {e!r}")
        out.update({"ejecutado": False, "pausado": True,
                    "motivo": f"el registro de operaciones no se puede leer: {e}"})
        _publicar_sin_romper(out)
        return out

    # 3a — cerrar lo que terminó, ANTES de reconciliar. Un TP/SL nativo que cerró entre dos ciclos deja al bot con un
    # trade "abierto" que el exchange ya no tiene: reconciliando primero se lo marcaba "fantasma" (error y
    # puede_operar=False) por unos minutos, cuando en realidad sólo faltaba registrar el cierre.
    #
    # Va ANTES de generar señales, no después: los lugares que libera tienen que estar libres para la corrida de este
    # ciclo. Si se hiciera al final, el bot operaría siempre con la foto de exposición del ciclo anterior y perdería una
    # señal por cada trade que cerró.
    try:
        seg = seguimiento.actualizar()
    except Exception as e:  # noqa: BLE001
        # Si el seguimiento no corrió no se sabe qué cerró: se trata como "sin resolver" (pausa este ciclo), en vez de
        # cortar el ciclo y dejar sin cancelar las entradas pendientes.
        logger.error(f"seguimiento falló: {e!r}")
        seg = {"revisado": 0, "cambios": [], "sin_resolver": [{"symbol": "*", "side": None, "estado": None,
                                                              "motivo": f"el seguimiento falló: {e}"[:200]}]}

    out["seguimiento"] = seg
    for c in seg.get("cambios") or []:
        if c.get("a") in ("cerrado", "cancelado"):
            avisos.trade_cerrado(c)

    # 3 y 4 — reconciliación, feed, equity, degradación
    #
    # Si un dato no se pudo obtener, su condición del kill switch no se evalúa.
    # Eso queda anotado en `sin_verificar`: un chequeo apagado en silencio es
    # peor que uno que falla, porque el resumen diario diría "todo bien".
    feed, equity = _estado_del_feed(), _capital()
    edad = feed.get("edad_seg")
    sin_verificar = []
    if edad is None:
        sin_verificar.append(f"frescura del feed ({feed.get('motivo')})")
    if equity is None:
        sin_verificar.append("pausas por porcentaje (no se pudo leer el capital)")

    revision = kill_switch.revisar(
        reconciliar=True,
        feed_edad_seg=edad,
        equity_usd=equity,
    )
    revision["sin_verificar"] = sin_verificar
    revision["capital_bot"] = equity
    revision["feed"] = feed
    out["revision"] = revision

    # Ninguna fuente entregando no frena el bot — un mercado tranquilo no
    # produce liquidaciones. Pero sí se anota: si esto aparece todos los días,
    # el problema no es el mercado.
    if not feed.get("entregando"):
        logger.warning("ninguna fuente de liquidaciones está entregando datos")

    if sin_verificar:
        logger.warning("condiciones del kill switch sin verificar: "
                       + ", ".join(sin_verificar))
    if revision.get("disparado"):
        avisos.kill_switch_disparo(kill_switch.leer())
        out.update({"ejecutado": False, "motivo": "kill switch disparó en la revisión"})
        return _ciclo_frenado(out, kill_switch.leer().get("motivo") or "sin motivo")

    # 4a — saldo del ciclo. La REVISIÓN de las pausas ya no va acá sino en 4b2, después de registrar los cierres.
    comp = _composicion()
    equity_usdt = comp["usdt_equity"] if comp else None

    # La configuración se congela en cada ciclo. Es idempotente: sólo crea
    # una versión nueva si algún parámetro cambió, y entonces avisa.
    try:
        from . import config_version
        cv = config_version.avisar_cambio()
        if cv:
            out["config_version_nueva"] = {"hash": cv["hash"],
                                           "n": cv["n_version"]}
    except Exception as e:  # noqa: BLE001
        logger.warning(f"config_version: {e!r}")

    cambios = modos.revisar_degradacion()
    if cambios:
        avisos.degradacion(cambios)
        out["degradaciones"] = cambios

    # 4b — el seguimiento ya corrió arriba (3a), con su registro y sus avisos.

    # 4b2 — pausas por pérdida, DESPUÉS de registrar los cierres.
    #
    # Estaban antes del seguimiento (15/12/2026): un stop que cerró entre dos ciclos recién se anotaba en 4b, así que el
    # tope diario miraba el R del ciclo anterior. Ese día cuatro stops sumaban -4,1 R con el tope en -3 R, el chequeo
    # todavía veía -2,1 R, el bot copió dos órdenes más y las dos se cortaron por stop en segundos: -6,1 R y ~-191 USD.
    # Una pausa NO corta el ciclo: el seguimiento ya corrió y lo único que se impide es abrir algo nuevo.
    pausa = pausas.revisar(equity, equity_usdt)
    # Un cierre que el seguimiento no pudo resolver (el exchange no respondió) no está en el R que acaba de medir la
    # pausa: mientras haya alguno no se puede asegurar que el tope no se pasó, así que no se coloca nada. Dura sólo ese
    # ciclo: si la consulta funciona en el siguiente, se levanta sola. Sin aviso propio (no es una pérdida) y sin tocar
    # bot_pausas.json, que sigue diciendo lo que midió.
    sin_resolver = seg.get("sin_resolver") or []
    if sin_resolver and not pausa.get("pausado"):
        simbolos = ", ".join(sorted({str(x.get("symbol")) for x in sin_resolver}))
        pausa = {**pausa, "pausado": True, "sin_medir": True,
                 "motivos": list(pausa.get("motivos") or []) + [
                     f"no se pudo confirmar el estado de {len(sin_resolver)} operación(es) ({simbolos}): "
                     f"no se pueden medir las pérdidas"]}
        logger.warning("entradas PAUSADAS por no poder resolver: " + " · ".join(
            f"{x.get('symbol')} {x.get('motivo')}" for x in sin_resolver))
    out["pausa"] = pausa
    _anotar_equity(comp, equity)
    if pausa.get("pausado"):
        # Una pausa también deja sin efecto lo que ya estaba esperando llenarse: una orden límite colocada antes de la
        # pausa es riesgo nuevo igual que una colocada después. Las posiciones abiertas siguen con su stop y objetivo.
        # Sin mensaje propio: la pausa ya avisa, y esto queda en el log y en el estado del ciclo.
        try:
            canceladas = seguimiento.cancelar_entradas_pendientes(
                " · ".join(pausa.get("motivos") or []) or "pausa por pérdida", origen="la pausa por pérdida")
            if canceladas:
                out["entradas_canceladas"] = canceladas
        except Exception as e:  # noqa: BLE001
            logger.error(f"cancelar entradas con el bot pausado: {e!r}")
        # El aviso va DESPUÉS de cancelar y protegido: si falla (disco, JSON de avisos), no tiene que dejar las
        # entradas sin cancelar ni cortar el ciclo.
        if not pausa.get("sin_medir"):
            try:
                # UNA vez por episodio: el ciclo corre cada 15 min y la pausa dura horas; reenviarla cada vez eran ~96 mensajes iguales por día.
                avisos.pausa_por_perdida_una_vez(pausa)
            except Exception as e:  # noqa: BLE001
                logger.error(f"aviso de pausa falló: {e!r}")
    else:
        avisos.olvidar_aviso("pausa")             # se levantó: la próxima pausa vuelve a avisar

    # 4c — ¿quedó algo que nadie puede cerrar?
    #
    # Va después del seguimiento y antes del motor, porque lo que se avisa
    # acá es exactamente lo que va a bloquear la corrida de abajo. Un trade
    # trabado no frena el ciclo ni se cierra solo: ocupa su lugar y se avisa
    # una vez, que es lo que faltó cuando esto pasó de verdad.
    try:
        atascados = seguimiento.trabados()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"chequeo de trabados: {e!r}")
        atascados = []

    if atascados:
        out["trabados"] = atascados
        detalle = " · ".join(
            f"{t['symbol']} {t['side']} {t['modo']} {t['horas']} h"
            for t in atascados)
        logger.error(f"{len(atascados)} trade(s) trabado(s): {detalle}")
        sin_avisar = [t for t in atascados if not t.get("ya_avisado")]
        if sin_avisar:
            lineas = [
                f"Llevan más de {seguimiento.HORAS_TRABADO:.0f} h abiertos y "
                f"nada los cerró. Ocupan lugar en el tope de exposición, así "
                f"que el bot va a rechazar señales mientras sigan ahí.",
                "",
            ]
            lineas += [f"• {t['symbol']} {t['side']} ({t['modo']}, "
                       f"{t['horas']} h)" for t in sin_avisar]
            avisos.alarma(f"{len(sin_avisar)} trade(s) trabado(s)",
                          "\n".join(lineas))

    # 5 — señales, con las posiciones reales
    abiertas = _posiciones_para_el_motor()
    out["posiciones_abiertas"] = len(abiertas)

    resultado = motor.correr(saltear_horario=saltear_horario, symbols=symbols,
                             posiciones=abiertas)
    out["motor"] = resultado.get("resumen")

    # 7 — colocar
    #
    # Con las entradas pausadas, las señales se generan y se registran igual
    # pero no se colocan. Eso mantiene la medición viva durante la pausa: si
    # no se registraran, una semana de drawdown dejaría un hueco en los datos
    # justo en el período más informativo.
    colocadas = []
    if pausa.get("pausado"):
        out["colocadas"] = []
        out["no_colocadas_por_pausa"] = len(resultado.get("señales") or [])
        out["ejecutado"] = True
        out["pausado"] = True
        out["motivo"] = "entradas pausadas: " + " · ".join(pausa.get("motivos") or [])
        out["segundos"] = round(time.time() - t0, 1)
        logger.warning(f"{out['no_colocadas_por_pausa']} señales válidas NO "
                       f"colocadas · {out['motivo']}")
        publicar_estado(out)
        return out

    # Enfriamiento tras un stop (sólo si está configurado, o sea el real): se registran las señales pero no se colocan.
    try:
        enfriamiento = enfriamiento_mod.vigente()
    except Exception as e:  # noqa: BLE001
        logger.error(f"enfriamiento: no se pudo evaluar: {e!r}")
        enfriamiento = None
    if enfriamiento:
        out["enfriamiento"] = enfriamiento
        n = len(resultado.get("señales") or [])
        if n:
            logger.warning(f"{n} señales NO colocadas: enfriamiento tras el stop de "
                           f"{enfriamiento.get('symbol')} ({enfriamiento.get('ultimo_stop')}), hasta {enfriamiento.get('hasta')}")
        out["no_colocadas_por_enfriamiento"] = n
        resultado = {**resultado, "señales": []}

    for señal in resultado.get("señales") or []:
        # El freno se vuelve a mirar ANTES de cada orden: un tercer error de ejecución o un "frenar" manual a mitad de
        # este bucle tiene que detener lo que falta colocar, no sólo el ciclo siguiente. Si no se puede leer, no se coloca.
        try:
            frenado = kill_switch.activo()
        except Exception as e:  # noqa: BLE001
            logger.error(f"no se pudo leer el kill switch antes de colocar: {e!r}")
            frenado = True
        if frenado:
            logger.warning(f"kill switch activo: no se coloca {señal.get('symbol')} ni lo que falte")
            out["frenado_durante_la_colocacion"] = True
            break
        permiso = modos.puede_ejecutar(señal.get("setup", ""))
        if not permiso.get("ejecutar"):
            logger.info(f"{señal.get('symbol')}: {permiso.get('motivo')}")
            continue

        r = ordenes.colocar(señal, permiso)
        if r.get("ok"):
            avisos.señal_colocada(señal, r)
            colocadas.append({"symbol": señal.get("symbol"),
                              "setup": señal.get("setup"),
                              "side": señal.get("side"), **r})
        elif r.get("duplicada"):
            logger.info(f"{señal.get('symbol')}: {r.get('motivo')}")
        else:
            logger.error(f"{señal.get('symbol')}: no se colocó · {r.get('motivo')}")

    # Las rechazadas SÓLO por la variante activa se registran como
    # virtuales: pasaron todas las reglas duras, así que son operaciones que
    # el bot habría podido tomar y que otra variante habría tomado.
    #
    # Las que fallaron una regla dura (R:R, liquidez, horario, exposición) no
    # entran: esas no son una decisión de la variante y meterlas mediría la
    # variante contra señales que ninguna configuración habría operado.
    # El aviso de los 50 va acá, después de que el seguimiento cerró lo que
    # tenia que cerrar en este ciclo.
    try:
        from . import variantes as mod_variantes
        nuevos = mod_variantes.revisar_avisos()
        if nuevos:
            out["avisos_variantes"] = nuevos
    except Exception as e:  # noqa: BLE001
        logger.warning(f"aviso de variantes: {e!r}")

    virtuales = []
    for señal in resultado.get("rechazadas") or []:
        rechazos = señal.get("rechazos") or []
        solo_variante = rechazos and all(
            r.startswith(("V1:", "V2:", "V3:", "V4:")) for r in rechazos)
        if not solo_variante:
            continue
        r = ordenes.registrar_virtual(señal, motivo_rechazo="; ".join(rechazos))
        if r.get("ok"):
            virtuales.append({"symbol": señal.get("symbol"),
                              "setup": señal.get("setup"),
                              "side": señal.get("side"),
                              "variantes": r.get("variantes_que_entran")})
    out["virtuales"] = virtuales

    out["colocadas"] = colocadas
    out["ejecutado"] = True
    out["segundos"] = round(time.time() - t0, 1)

    logger.info(f"ciclo: {len(colocadas)} colocadas de "
                f"{len(resultado.get('señales') or [])} señales válidas "
                f"en {out['segundos']}s")

    publicar_estado(out)
    return out


def _version_config() -> Dict:
    try:
        from . import config_version
        return config_version.estado()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"config_version: {e!r}")
        return {"error": str(e)}


def _reporte_completo() -> Dict:
    try:
        from . import reporte
        return reporte.completo()
    except Exception as e:  # noqa: BLE001
        logger.error(f"reporte completo: {e!r}")
        return {"reporte_error": str(e)}


def _tabla_variantes() -> Dict:
    try:
        from . import variantes
        return variantes.tabla()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"tabla de variantes: {e!r}")
        return {"error": str(e)}


def _resumen_sesgo() -> Dict:
    try:
        from signals import sesgo
        return sesgo.resumen_estado()
    except Exception as e:  # noqa: BLE001
        logger.warning(f"resumen de sesgo: {e!r}")
        return {"error": str(e)}


def _panel_whitelist() -> Dict:
    """
    El estado de los doce símbolos. Consulta el libro de cada uno, así que
    sale una vez por ciclo —no por señal— y con el nocional del ciclo.
    """
    try:
        from signals import universo
        cap = capital_completo()
        return universo.panel(cap.get("nocional_por_trade") if cap.get("ok")
                              else None)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"panel de whitelist: {e!r}")
        return {"error": str(e)}


def capital_completo() -> Dict:
    """
    Los tres números del sizing juntos: equity, capital del bot y margen.

    Van juntos porque sólo juntos se entienden: un capital de 92.000 no dice
    nada sin saber que es el 50% de 184.000, y un margen de 4.600 no dice
    nada sin saber que es el 5% de 92.000.
    """
    from signals import capital
    r = capital.resumen()
    if not r.get("ok"):
        return {"ok": False, "motivo": r.get("motivo")}
    return r


def pausas_estado() -> Dict:
    from . import pausas
    return pausas.estado_legible()


def publicar_estado(ultima: Optional[Dict] = None) -> Dict:
    """
    Deja el estado del bot en un JSON que sirve nginx.

    Lo que NO va acá, y es la parte importante: credenciales, el saldo real del
    exchange, los ids de orden y los precios de entrada de posiciones vivas.
    El archivo es público para cualquiera que llegue al dashboard, y "público"
    incluye a alguien que encontró la IP de casualidad. Lo que sí va es lo que
    hace falta para mirar el bot sin poder tocarlo: en qué modo está, si está
    frenado, cuánto lleva en R y qué dice la evidencia.
    """
    from pathlib import Path
    import json
    from . import kill_switch, modos, ordenes, resumen as mod_resumen

    data_dir = Path(os.path.expanduser(os.environ.get("LIQ_DATA_DIR",
                                                      "~/liq-collector")))
    ks = kill_switch.estado_legible()

    abiertos = [
        {
            "symbol": t.get("symbol"),
            "setup": t.get("setup"),
            "side": t.get("side"),
            "modo": t.get("modo"),
            "estado": t.get("estado"),
            "abierto_at": t.get("abierto_at"),
            # El R planeado sí: es la forma del trade, no su posición.
            "rr_planeado": t.get("rr_planeado"),
        }
        for t in ordenes.abiertos()
    ]

    d = mod_resumen.construir()
    estado = {
        "generado_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "entorno": BYBIT_ENV,
        "frenado": ks["frenado"],
        "motivo_freno": ks["motivo"],
        "desde": ks["desde"],
        # Los dos juegos de topes. El de R mide el desempeño del setup; el de
        # porcentaje mide el daño a la cuenta. Publicar sólo uno —y encima el
        # piso de 30 USD, que con el sizing por porcentaje es casi
        # decorativo— daba la impresión de que el bot tiene menos red de la
        # que tiene.
        "topes": {
            "freno_r": {"piso_micro_usd": ks["topes"]["piso_micro_usd"],
                        "feed_seg": ks["topes"]["feed_seg"],
                        "errores": ks["topes"]["errores"]},
            "pausa_pct": pausas_estado().get("topes") or {},
        },
        "modos": modos.resumen()["modos"],
        "gating_activo": modos.gating_aplica(),
        "gating_anulado": modos.GATING_ANULADO,
        "r_hoy": d.get("r_hoy"),
        "r_semana": d.get("r_semana"),
        # Los tres números del sizing, no uno. "Capital contabilizado: —"
        # era el quinto caso en este proyecto de un nombre de clave que no
        # coincide: esto escribía `capital_bot` y la página leía
        # `capital_contabilizado`. El .get() devolvió undefined y la página
        # mostró un guión, que es indistinguible de "no se pudo leer".
        "capital": capital_completo(),
        "pausa": pausas_estado(),
        "abiertos": abiertos,
        "rechazos_24h": [{"motivo": m, "n": n} for m, n in (d.get("rechazos") or [])],
        "scorecard": d.get("scorecard"),
        "scorecard_bot": d.get("scorecard_bot"),
        "variantes": _tabla_variantes(),
        "sesgo": _resumen_sesgo(),
        "whitelist": _panel_whitelist(),
        "config_version": _version_config(),
        # El reporte completo: resumen, posiciones vivas, pendientes,
        # historial, series y calidad de ejecución. Va en el mismo archivo
        # para que /bot/ se arme con una sola petición y siga funcionando
        # aunque el bot esté frenado.
        **(_reporte_completo() or {}),
        "sesgo_direccional": d.get("sesgo"),
        "ultima_corrida": {
            "at": (ultima or {}).get("corrida_at"),
            "ejecutado": (ultima or {}).get("ejecutado"),
            "pausado": (ultima or {}).get("pausado"),
            "motivo": (ultima or {}).get("motivo"),
            "evaluadas": ((ultima or {}).get("motor") or {}).get("evaluadas"),
            "validas": ((ultima or {}).get("motor") or {}).get("validas"),
            "colocadas": len((ultima or {}).get("colocadas") or []),
            "feed": ((ultima or {}).get("revision") or {}).get("feed"),
        } if ultima else None,
    }

    try:
        ruta = data_dir / "bot_status.json"
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(estado, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        os.replace(tmp, ruta)
        # nginx corre como www-data y necesita poder leerlo.
        os.chmod(ruta, 0o644)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"no se pudo publicar el estado: {e}")

    return estado


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    import json as _json
    print(_json.dumps(correr(), ensure_ascii=False, indent=2, default=str))
