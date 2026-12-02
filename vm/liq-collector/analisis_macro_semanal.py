#!/usr/bin/env python3
"""
analisis_macro_semanal.py — complemento SEMANAL del análisis macro mensual: sin costo, con un modelo local (Ollama) que sólo redacta.

Qué lee:  macro_contexto.json (el mismo que el mensual) y arma el mismo digest (analisis_macro_mensual.armar_digest).
Qué hace: analisis_macro_plantilla.armar(): el CÓDIGO decide estados, cifras, tensiones, escenarios, qué vigilar y límites; el modelo local (qwen2.5:7b en la PC
          de Ezequiel, vía Ollama) sólo redacta frases cortas que se validan (cifras del digest, sin pronósticos ni valoraciones, sin contradecir el estado). Lo que
          no pasa la validación se reemplaza por una frase fija. Si Ollama no responde, el análisis sale igual, completo, con frases fijas.
Qué escribe (en LIQ_DATA_DIR): analisis_macro_semanal.json (nginx: /api/analisis-macro-semanal.json) y una copia por semana en
          ~/liq-archivo/analisis_macro_semanal/AAAA-Wss.json (con el digest y el informe de qué frases escribió el modelo y cuáles se rechazaron).

NO ES UNA PREDICCIÓN: describe el estado, señala tensiones y plantea escenarios condicionales. No usa la API de pago de Anthropic ni va a Telegram.
Complementa al mensual (Opus), no lo reemplaza: el mensual razona más a fondo; éste es la lectura rápida de cada semana.

Cuándo corre: el cron lo dispara sábado y domingo (la PC puede estar apagada uno de los días). Una vez por semana ISO: si ya hay uno de la semana, no repite, salvo que
haya salido sólo con frases fijas (Ollama caído) y ahora el modelo responda: en ese caso lo rehace con el modelo.

Dónde está Ollama: OLLAMA_URL (entorno) o, si no, la puerta de enlace de la VM, que es la PC anfitriona (la IP cambia cuando se reinicia, por eso no se fija).

    python analisis_macro_semanal.py              # sólo si falta el de esta semana (o salió sin modelo y ahora hay modelo)
    python analisis_macro_semanal.py --forzar     # lo rehace hoy
    python analisis_macro_semanal.py --sin-modelo # lo arma sólo con frases fijas (no llama a Ollama)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analisis_macro_mensual as M            # noqa: E402  (digest, lectura/escritura atómica, advertencias; no importa `anthropic` hasta que se lo necesita)
import analisis_macro_plantilla as P          # noqa: E402

DATA_DIR = M.DATA_DIR
ARCHIVO_DIR = Path(os.path.expanduser(os.environ.get("MACRO_SEMANAL_ARCHIVO_DIR", "~/liq-archivo/analisis_macro_semanal")))
SALIDA = "analisis_macro_semanal.json"
MODELO = os.environ.get("OLLAMA_MODELO", "qwen2.5:7b")
MAX_ANTERIORES = 26                                  # medio año de semanas
NUM_CTX = 4096

AVISO = ("Razonamiento sobre el contexto, no una predicción. El código decide los estados, las cifras, las tensiones y los escenarios con reglas escritas; un modelo local "
         "(sin costo) sólo redacta frases cortas que se validan contra los datos, y si no pasan se usa una frase fija. No es asesoramiento financiero.")


def semana_iso(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def gateway_por_defecto(tabla: Optional[str] = None) -> Optional[str]:
    """IP de la puerta de enlace por defecto (en la VM de Multipass es la PC anfitriona), de /proc/net/route. None si no se puede leer."""
    try:
        texto = tabla if tabla is not None else Path("/proc/net/route").read_text(encoding="utf-8")
    except OSError:
        return None
    for linea in texto.splitlines()[1:]:
        c = linea.split()
        if len(c) >= 3 and c[1] == "00000000" and c[2] != "00000000":
            try:
                b = bytes.fromhex(c[2])[::-1]
            except ValueError:
                continue
            if len(b) == 4:
                return ".".join(str(x) for x in b)
    return None


def url_ollama(entorno: Optional[Dict[str, str]] = None, gateway: Optional[str] = None) -> Optional[str]:
    env = os.environ if entorno is None else entorno
    if env.get("OLLAMA_URL"):
        return env["OLLAMA_URL"].rstrip("/")
    g = gateway if gateway is not None else gateway_por_defecto()
    return f"http://{g}:11434" if g else None


def ollama_listo(url: Optional[str], modelo: str, timeout: float = 6.0) -> bool:
    """True si Ollama responde y tiene el modelo descargado."""
    if not url:
        return False
    try:
        with urllib.request.urlopen(url + "/api/tags", timeout=timeout) as r:
            nombres = {m.get("name") for m in json.loads(r.read()).get("models", [])}
        return modelo in nombres
    except Exception:                                   # noqa: BLE001  - la PC apagada, Ollama cerrado o la IP vieja: todo es "no disponible"
        return False


def origen_global(informe: dict) -> str:
    """'modelo' si el modelo escribió alguna frase que pasó la validación; si no, 'plantilla'."""
    origenes = [v["origen"] for v in informe["temas"].values()] + [(informe.get("resumen") or {}).get("origen")]
    return "modelo" if "modelo" in origenes else "plantilla"


def combinar(previo: dict, nuevo: dict, semana: str) -> dict:
    """Pone `nuevo` como actual. El actual anterior pasa a `anteriores` salvo que sea de la misma semana (se reemplaza); quedan las últimas MAX_ANTERIORES."""
    ant = list((previo or {}).get("anteriores") or [])
    viejo = (previo or {}).get("actual")
    if viejo and viejo.get("semana") != semana and all(x.get("semana") != viejo.get("semana") for x in ant):
        ant.insert(0, {k: viejo.get(k) for k in ("semana", "generado_at", "modelo", "origen_prosa", "analisis", "advertencias")})
    ant = [x for x in ant if x.get("semana") != semana][:MAX_ANTERIORES]
    return {"aviso": AVISO, "estado": "ok", "actual": nuevo, "anteriores": ant, "ultimo_error": None}


def con_error(previo: dict, mensaje: str, ahora: str) -> dict:
    base = dict(previo or {})
    base.setdefault("anteriores", [])
    base.setdefault("actual", None)
    base["aviso"] = AVISO
    base["estado"] = "ok" if base["actual"] else "error"
    base["ultimo_error"] = {"cuando": ahora, "estado": "error", "mensaje": mensaje[:300]}
    return base


def hay_que_correr(previo: dict, semana: str, modelo_disponible) -> bool:
    """False sólo si ya hay análisis de esta semana y no se puede mejorar. `modelo_disponible` es una función (se consulta sólo si hace falta)."""
    act = (previo or {}).get("actual") or {}
    if act.get("semana") != semana:
        return True
    return act.get("origen_prosa") == "plantilla" and bool(modelo_disponible())


def main(argv: Optional[List[str]] = None, hoy: Optional[date] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--forzar", action="store_true", help="rehacerlo aunque ya haya uno de esta semana")
    ap.add_argument("--sin-modelo", action="store_true", help="armarlo sólo con frases fijas, sin llamar a Ollama")
    args = ap.parse_args(argv)
    ahora_dt = datetime.now(timezone.utc)
    hoy = hoy or ahora_dt.date()
    ahora = ahora_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    semana = semana_iso(hoy)
    ruta = DATA_DIR / SALIDA
    previo = M._leer_json(ruta)
    url = None if args.sin_modelo else url_ollama()

    if not args.forzar and not hay_que_correr(previo, semana, lambda: (not args.sin_modelo) and ollama_listo(url, MODELO)):
        return 0                                        # ya está hecho: silencio (el cron corre sábado y domingo)

    macro = M._leer_json(DATA_DIR / M.ENTRADA)
    edad = M._edad_horas(macro.get("generado_at"), ahora_dt)
    if not macro or edad is None or edad > M.MAX_EDAD_DATOS_H:
        msg = f"macro_contexto.json ausente o con más de {M.MAX_EDAD_DATOS_H} h ({'sin fecha' if edad is None else f'{edad:.0f} h'})"
        print(f"{ahora} analisis_macro_semanal: {msg}", flush=True)
        M._escribir_atomico(ruta, con_error(previo, msg, ahora))
        return 2

    try:
        digest = M.armar_digest(macro)
        usar_modelo = (not args.sin_modelo) and ollama_listo(url, MODELO)
        redactor = P.redactor_ollama(MODELO, url=url, num_ctx=NUM_CTX) if usar_modelo else None
        analisis, informe = P.armar(digest, redactor)
        ok, motivo = M.validar_analisis(analisis)
        if not ok:
            raise RuntimeError(f"análisis inválido: {motivo}")
    except Exception as e:                              # noqa: BLE001
        msg = f"{type(e).__name__}: {e}"
        print(f"{ahora} analisis_macro_semanal: falló: {msg[:300]}", flush=True)
        M._escribir_atomico(ruta, con_error(previo, msg, ahora))
        return 2

    origen = origen_global(informe)
    nuevo = {"semana": semana, "generado_at": ahora, "datos_hasta": macro.get("generado_at"),
             "modelo": f"{MODELO} (local, redacta; el código decide)" if origen == "modelo" else "reglas del código (sin modelo)",
             "origen_prosa": origen, "analisis": analisis, "advertencias": M.advertencias(analisis), "informe": informe}
    M._escribir_atomico(ruta, combinar(previo, nuevo, semana))
    M._escribir_atomico(ARCHIVO_DIR / f"{semana}.json", dict(nuevo, digest=digest))
    n_modelo = sum(1 for v in informe["temas"].values() if v["origen"] == "modelo")
    print(f"{ahora} analisis_macro_semanal: ok ({semana}, prosa {origen}: {n_modelo}/{len(informe['temas'])} temas del modelo"
          f"{', Ollama no disponible' if not usar_modelo and not args.sin_modelo else ''})"
          f"{' · con advertencias: ' + ', '.join(nuevo['advertencias']) if nuevo['advertencias'] else ''}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
