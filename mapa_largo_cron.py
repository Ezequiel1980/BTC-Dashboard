#!/usr/bin/env python3
"""
mapa_largo_cron.py — regenera el mapa de liquidaciones de largo plazo (365 días) de cada símbolo del mapa. Corre UNA vez al día.

Qué escribe, en el directorio del colector:
  liq_eventos_mapa_<SIMBOLO>LARGO.json   el mapa 1D de un año (lo sirve nginx como /api/liq-eventos-<SIMBOLO>LARGO.json)
  mapa_largo_estado.json                 por símbolo: cuándo salió, cuánto tardó, cuánto suma vs el OI real, o por qué falló

Decisiones de diseño:
  * Es un archivo APARTE del que reescribe el ciclo de 5 minutos: no compite con él ni toca su identidad byte a byte.
  * Un proceso por símbolo (mapa_largo_generar.py): el modelo parchea el módulo de producción dentro del proceso y la memoria vuelve
    entera al terminar cada uno. En serie, con `nice`: no pisa a los ciclos de 5 minutos.
  * Si un símbolo falla (red, Vision sin publicar, poca historia) se conserva su archivo anterior: el front lo sigue mostrando y, si
    nunca existió, cae solo al 1D de 28 días. Cada archivo se escribe de forma atómica.
  * Vision publica con ~1 día de atraso y la cola de hoy sale de la API, así que no importa la hora exacta; mejor de madrugada UTC.

    python mapa_largo_cron.py                      # los doce símbolos del mapa
    python mapa_largo_cron.py BTCUSDT ETHUSDT      # sólo esos
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("LIQ_COLLECTOR_DIR", AQUI))
TIMEOUT_S = 20 * 60                              # un símbolo normal tarda ~30 s; la primera vez, la descarga de Vision, unos minutos


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.path.insert(0, str(AQUI))
    from simbolos_mapa import simbolos_del_mapa

    simbolos = sys.argv[1:] or simbolos_del_mapa()
    estado_ruta = DATA_DIR / "mapa_largo_estado.json"
    try:
        estado = json.loads(estado_ruta.read_text(encoding="utf-8"))
    except Exception:                            # noqa: BLE001
        estado = {}
    ahora = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    inicio = time.time()
    ok = fallo = omitido = 0

    for s in simbolos:
        t0 = time.time()
        destino = DATA_DIR / f"liq_eventos_mapa_{s}LARGO.json"
        cmd = [sys.executable, str(AQUI / "mapa_largo_generar.py"), s, "--salida", str(destino)]
        reg = {"intento_at": ahora()}
        try:
            r = subprocess.run(cmd, cwd=AQUI, capture_output=True, text=True, timeout=TIMEOUT_S, env=os.environ.copy())
            salida = (r.stdout or "") + (r.stderr or "")
            if r.returncode == 0:
                m = re.search(r"vivo hoy ([\d,]+) M de ([\d,]+) M de OI", salida)
                vivo = int(m.group(1).replace(",", "")) if m else None
                oi = int(m.group(2).replace(",", "")) if m else None
                mf = re.search(r"exponente de cierres: ([\d.]+)", salida)
                reg.update(ok=True, generado_at=ahora(), segundos=round(time.time() - t0), vivo_musd=vivo, oi_musd=oi,
                           exponente=float(mf.group(1)) if mf else None,
                           vivo_sobre_oi=round(vivo / oi, 3) if vivo and oi else None, error=None)
                ok += 1
            elif r.returncode == 3:
                reg.update(ok=False, omitido=True, error=salida.strip().splitlines()[-1][:200] if salida.strip() else "poca historia")
                omitido += 1
            else:
                reg.update(ok=False, error="; ".join(salida.strip().splitlines()[-3:])[:400])
                fallo += 1
        except subprocess.TimeoutExpired:
            reg.update(ok=False, error=f"timeout de {TIMEOUT_S // 60} min")
            fallo += 1
        # se conserva el último resultado bueno: un fallo de hoy no borra que ayer salió
        previo = estado.get(s, {})
        if not reg.get("ok") and previo.get("generado_at"):
            reg["ultimo_ok_at"] = previo.get("ultimo_ok_at") or previo.get("generado_at")
        estado[s] = reg
        print(f"{s}: {'OK' if reg.get('ok') else ('omitido' if reg.get('omitido') else 'FALLO')} "
              f"{round(time.time() - t0)} s {reg.get('error') or ''}".rstrip(), flush=True)

    tmp = estado_ruta.with_name(estado_ruta.name + ".tmp")
    tmp.write_text(json.dumps(estado, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, estado_ruta)
    print(f"listo en {round(time.time() - inicio)} s: {ok} ok, {omitido} omitidos, {fallo} con fallo", flush=True)
    return 0 if ok or not fallo else 1


if __name__ == "__main__":
    sys.exit(main())
