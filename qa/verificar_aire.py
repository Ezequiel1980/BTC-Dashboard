#!/usr/bin/env python3
"""
La sonda de aire (¿queda mapa pegado a las velas?) con UN reintento y sin perder las capturas que fallan.

    python3 qa/verificar_aire.py [--simbolo BTCUSDT] [--tope 0.15]

Mide las capturas `deploy-<símbolo>-5m/15m/4H.png` que dejó `captura.py`. Si falla:
  1. guarda esas capturas en `qa/fallidas/` con fecha y número de intento (NUNCA sobrescribe: si el nombre existe, agrega un sufijo);
  2. vuelve a capturar (esperando a que el gráfico se estabilice, ver captura.py) y mide de nuevo;
  3. si vuelve a fallar, guarda también esas y sale con 1.
Una falla real se repite; una falla de captura con el gráfico a medio acomodar (la del 15/11/2026: 7 velas detectadas, 17,66%) no.
"""
import argparse
import datetime as dt
import shutil
import subprocess
import sys
from pathlib import Path

QA = Path(__file__).resolve().parent
FALLIDAS = QA / "fallidas"


def guardar_fallidas(pngs, intento, ahora=None, destino=FALLIDAS):
    """Copia los PNG con `AAAAmmdd-HHMMSS-intentoN-<nombre>`; si ya existe, agrega -2, -3... Devuelve las rutas nuevas."""
    destino.mkdir(parents=True, exist_ok=True)
    marca = (ahora or dt.datetime.now(dt.timezone.utc)).strftime("%Y%m%d-%H%M%S")
    nuevas = []
    for p in pngs:
        p = Path(p)
        if not p.exists():
            continue
        base = f"{marca}-intento{intento}-{p.name}"
        d = destino / base
        k = 2
        while d.exists():
            d = destino / f"{marca}-intento{intento}-{k}-{p.name}"
            k += 1
        shutil.copy2(p, d)
        geom = p.with_suffix(".geom.json")
        if geom.exists():
            shutil.copy2(geom, d.with_suffix(".geom.json"))
        nuevas.append(d)
    return nuevas


def verificar(pngs, tope, medir, recapturar, guardar=guardar_fallidas, intentos=2):
    """
    `medir(png) -> % de celdas pegadas o None`, `recapturar()` repite la captura. Devuelve (ok, peor_de_cada_intento).
    Es la lógica entera; las funciones se inyectan para poder probarla sin navegador.
    """
    historial = []
    for intento in range(1, intentos + 1):
        medidas = [m for m in (medir(p) for p in pngs) if m is not None]
        if not medidas:
            print("SIN VERIFICAR: ninguna captura tenia velas")
            return True, historial
        peor = max(medidas)
        historial.append(peor)
        if peor <= tope:
            print(f"OK: alrededor de las velas no hay mapa ({peor:.2f}% <= {tope:.2f}%)"
                  + (f" [pasó en el intento {intento}]" if intento > 1 else ""))
            return True, historial
        guardadas = guardar(pngs, intento)
        print(f"intento {intento}: {peor:.2f}% > {tope:.2f}% — capturas guardadas en {FALLIDAS}: "
              + ", ".join(Path(g).name for g in guardadas))
        if intento < intentos:
            print("reintentando con una captura nueva (el gráfico tiene que estabilizarse)...")
            recapturar()
    print(f"FALLA: hay mapa pegado a las velas ({historial[-1]:.2f}% > {tope:.2f}%, dos intentos seguidos: {historial})")
    return False, historial


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--simbolo", default="BTCUSDT")
    ap.add_argument("--tope", type=float, default=0.15)
    ap.add_argument("--etiqueta", default="deploy")
    args = ap.parse_args(argv)

    sys.path.insert(0, str(QA))
    import aire_velas

    pngs = [QA / f"{args.etiqueta}-{args.simbolo}-{tf}.png" for tf in ("5m", "15m", "4H")]

    def recapturar():
        subprocess.run([sys.executable, str(QA / "captura.py"), "--etiqueta", args.etiqueta, "--symbol", args.simbolo],
                       capture_output=True, text=True, timeout=600)

    ok, _ = verificar(pngs, args.tope, lambda p: aire_velas.medir(str(p)), recapturar)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
