"""
Las acciones manuales del bot.

    python -m execution.cli estado
    python -m execution.cli saldo
    python -m execution.cli reanudar
    python -m execution.cli reanudar-seguro [quien]   # con chequeos en vivo: lo que usa el botón del panel
    python -m execution.cli frenar "motivo"
    python -m execution.cli modo A PAPER
    python -m execution.cli resumen
    python -m execution.cli ciclo [--saltear-horario]
    python -m execution.cli vencidas                  # cancela entradas límite de más de 4 h; corre solo, cada 5 min
    python -m execution.cli vivo                      # refresca bot_vivo.json (posiciones y pendientes del panel); solo lectura, cada 1 min

Hay un comando para reanudar y ninguno para "reanudar y seguir donde iba":
después de un kill switch, el ciclo siguiente arranca de cero con todas las
verificaciones. Si la condición que lo disparó sigue presente, vuelve a
frenar — que es lo que tiene que pasar.

`modo A LIVE` en mainnet falla si el scorecard no da EDGE PROBABLE. No hay
flag para forzarlo: si hiciera falta uno, el portón no serviría de nada.
"""

from __future__ import annotations

import json
import logging
import os
import sys

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")


def _p(d) -> None:
    print(json.dumps(d, ensure_ascii=False, indent=2, default=str))


def main(argv=None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    if not argv:
        print(__doc__)
        return 1

    cmd, resto = argv[0], argv[1:]

    from . import kill_switch, modos, ordenes, resumen

    if cmd == "estado":
        _p({
            "entorno": os.environ.get("BYBIT_ENV", "demo"),
            "kill_switch": kill_switch.estado_legible(),
            "modos": modos.resumen(),
            "abiertos": ordenes.abiertos(),
        })
        return 0

    if cmd == "saldo":
        from signals.exchange import bybit_auth
        s = bybit_auth.saldo()
        # Nunca se imprime la credencial, sólo el resultado de usarla.
        _p({k: v for k, v in s.items() if "key" not in k.lower()})
        return 0 if s.get("ok") else 1

    if cmd == "reanudar":
        if not kill_switch.activo():
            print("el bot no está frenado")
            return 0
        anterior = kill_switch.leer().get("motivo")
        print(f"había frenado por: {anterior}")
        _p(kill_switch.reanudar(quien=resto[0] if resto else "cli"))
        return 0

    if cmd == "reanudar-seguro":
        # Verifica la cuenta en vivo antes de levantar el freno (ver execution/control.py).
        # Stdout es SÓLO el JSON: lo parsea el servidor del panel. Los logs van a stderr.
        from . import control
        r = control.reanudar_con_chequeos(quien=resto[0] if resto else "cli")
        _p(r)
        return 0 if r.get("ok") else 1

    if cmd == "frenar":
        motivo = resto[0] if resto else "frenado a mano desde el CLI"
        _p(kill_switch.disparar(motivo))
        return 0

    if cmd == "modo":
        if len(resto) < 2:
            print("uso: modo <setup> <OFF|PAPER|LIVE>")
            return 1
        r = modos.fijar_modo(resto[0], resto[1],
                             motivo=resto[2] if len(resto) > 2 else "cli")
        _p(r)
        return 0 if r.get("ok") else 1

    if cmd == "gating":
        # Para ver qué diría el portón sin cambiar nada.
        _p({s: modos.puede_ir_live(s) for s in modos.SETUPS})
        return 0

    if cmd == "resumen":
        d = resumen.construir()
        print(resumen.formatear(d)
              .replace("<b>", "").replace("</b>", "")
              .replace("<i>", "").replace("</i>", ""))
        if "--enviar" in resto:
            # Se reporta lo que pasó de verdad: un "enviado" impreso sin mirar
            # el resultado es cómo se descubre tres días después que Telegram
            # nunca estuvo configurado.
            enviado = resumen.enviar().get("enviado")
            print("\n(enviado a Telegram)" if enviado
                  else "\n(NO se pudo enviar — ver el log)")
        return 0

    if cmd == "estado-publico":
        from . import ciclo
        _p(ciclo.publicar_estado())
        return 0

    if cmd == "vivo":
        # Capa de panel, SÓLO LECTURA: no toma el candado del ciclo ni escribe nada del bot (ver execution/vivo.py).
        from . import vivo
        _p(vivo.publicar())
        return 0

    if cmd == "vigia":
        from . import vigia
        _p(vigia.revisar())
        return 0

    if cmd == "ciclo":
        from . import bloqueo, ciclo
        try:
            with bloqueo.exclusivo(esperar_seg=120):
                _p(ciclo.correr(saltear_horario="--saltear-horario" in resto))
            from . import latido
            latido.ping()           # sólo si el ciclo terminó: si falla o no corre, el servicio externo avisa
        except bloqueo.SinCandado as e:
            logging.getLogger(__name__).error(f"ciclo salteado: {e}")
            return 1
        return 0

    if cmd == "vencidas":
        from . import avisos, bloqueo, seguimiento
        try:
            with bloqueo.exclusivo(esperar_seg=120):
                canceladas = seguimiento.cancelar_entradas_vencidas()
        except bloqueo.SinCandado as e:
            logging.getLogger(__name__).warning(f"vencidas: {e}; se reintenta en el próximo turno")
            return 0
        _p({"canceladas": canceladas})
        if canceladas:
            try:        # que esto actúe significa que el ciclo no venció la orden: hay que saberlo
                avisos.alarma("Entrada vencida cancelada fuera del ciclo",
                              "\n".join(f"{c['symbol']} {c['side']}: {c['horas']} h sin llenarse" for c in canceladas)
                              + "\n\nLa cancelación la hizo la tarea independiente: el ciclo principal no llegó a hacerlo.")
            except Exception as e:  # noqa: BLE001
                logging.getLogger(__name__).error(f"aviso de vencidas: {type(e).__name__}")
        return 0

    print(f"comando desconocido: {cmd}")
    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
