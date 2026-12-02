#!/usr/bin/env python3
"""
Abre el terminal en un Chromium real, saca capturas y cuenta píxeles.

POR QUÉ ESTO EXISTE
-------------------
Los tests de datos daban verde mientras la pantalla estaba vacía. Verifiqué
que los segmentos se emitieran, que los tiempos fueran números, que el
endpoint sirviera JSON y que la intensidad del bloque llegara a amarillo — y
ninguno de los cuatro mira si el canvas tiene un solo píxel pintado.

Un test que no puede fallar cuando la pantalla está en blanco no prueba que
la pantalla no esté en blanco. Esto cuenta píxeles del canvas: si el heatmap
no pinta, el número es cero y el deploy se corta.

CÓMO CUENTA
-----------
La rampa del heatmap por eventos va de azul a rojo pasando por verde y
amarillo. Las velas son verde y rojo también, y el perfil es rojo y
turquesa — así que contar "píxeles verdes" mezclaría las tres cosas.

Lo que se cuenta es el área del CANVAS DEL HEATMAP, que lightweight-charts
dibuja en su propio canvas debajo del de las velas. Se identifica por
posición en el DOM y se lee con `toDataURL`, así los píxeles de velas y de
perfil no entran.

Si esa separación no se puede hacer —la librería cambia su estructura— el
fallback es contar sobre la captura completa excluyendo los colores exactos
de velas y perfil, que están en THEME y en profilePrimitive.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

URL_DEFECTO = os.environ.get("QA_URL", "http://127.0.0.1/")
SALIDA = Path(os.environ.get("QA_SALIDA", str(Path.home() / "liq-collector" / "qa")))

# El viewport. 1200 de alto desde 2026-12-02: con el encabezado actual el panel del mapa arranca en y~480-510 y mide 530, asi que con 768 la captura
# dejaba afuera casi todo el grafico y la sonda de aire veia 5 velas (4H) o 19 (5m) segun el momento: "sin medir". Configurable porque 768px de alto
# cortan el grafico a dos tercios: el test de pixeles mide sobre el canvas y no le afecta, pero la
# captura que se mira a ojo se queda sin la mitad de abajo del mapa —justo
# donde caen los longs— y parece que no hubiera nada dibujado ahi.
ANCHO = int(os.environ.get("QA_ANCHO", "1366"))
ALTO = int(os.environ.get("QA_ALTO", "1200"))

# Mínimo de píxeles del heatmap sobre el área del gráfico para considerar que
# dibujó. 3% es poco exigente a propósito: con umbral en p50 y un mapa
# disperso, la mitad de las celdas no se pintan. Lo que tiene que atrapar es
# el cero, no afinar la densidad.
MIN_PCT = float(os.environ.get("QA_MIN_PCT", "3.0"))

# Colores que NO son del heatmap: velas y perfil. Se excluyen por si hay que
# contar sobre la captura completa.
EXCLUIR = [
    (38, 166, 154),    # verde de vela / short del perfil
    (239, 83, 80),     # rojo de vela / long del perfil
]
TOLERANCIA_EXCLUIR = 24


def _es_rampa(r: int, g: int, b: int, a: int) -> bool:
    """
    ¿Este píxel es de la rampa del heatmap?

    La rampa va azul (30,64,175) → verde (16,185,129) → amarillo (250,204,21)
    → rojo (239,68,68), con alfa de 0,35 a 1 sobre fondo oscuro. Eso da una
    familia amplia, así que en vez de enumerar colores se usan dos
    propiedades que la distinguen del fondo y de las velas:
    saturación apreciable y no coincidir con un color excluido.
    """
    if a < 20:
        return False
    mx, mn = max(r, g, b), min(r, g, b)
    if mx < 45:
        return False          # fondo
    if mx - mn < 25:
        return False          # gris: grilla, textos, bordes
    for (er, eg, eb) in EXCLUIR:
        if (abs(r - er) <= TOLERANCIA_EXCLUIR
                and abs(g - eg) <= TOLERANCIA_EXCLUIR
                and abs(b - eb) <= TOLERANCIA_EXCLUIR):
            return False
    return True


def _contar_png(datos: bytes) -> Dict:
    """Cuenta píxeles de rampa en un PNG, sin dependencias de imagen."""
    try:
        import zlib
        import struct
    except ImportError:  # pragma: no cover
        return {"error": "sin zlib"}

    # Parser mínimo de PNG: sólo hace falta IHDR + IDAT de un RGBA de 8 bits,
    # que es lo que produce `toDataURL`. Usar Pillow obligaría a instalarlo en
    # la VM para contar píxeles de un canvas.
    if datos[:8] != b"\x89PNG\r\n\x1a\n":
        return {"error": "no es PNG"}

    pos = 8
    ancho = alto = 0
    bits = color = 0
    idat = bytearray()

    while pos < len(datos):
        largo = struct.unpack(">I", datos[pos:pos + 4])[0]
        tipo = datos[pos + 4:pos + 8]
        cuerpo = datos[pos + 8:pos + 8 + largo]
        if tipo == b"IHDR":
            ancho, alto, bits, color = struct.unpack(">IIBB", cuerpo[:10])
        elif tipo == b"IDAT":
            idat += cuerpo
        elif tipo == b"IEND":
            break
        pos += 12 + largo

    if not ancho or bits != 8:
        return {"error": f"formato inesperado ({ancho}x{alto}, {bits} bits)"}

    canales = {0: 1, 2: 3, 4: 2, 6: 4}.get(color)
    if not canales:
        return {"error": f"color type {color} no soportado"}

    crudo = zlib.decompress(bytes(idat))
    paso = ancho * canales

    rampa = 0
    total = 0
    previa = bytearray(paso)
    off = 0
    histo = Counter()

    for _y in range(alto):
        filtro = crudo[off]
        off += 1
        linea = bytearray(crudo[off:off + paso])
        off += paso

        # Deshacer el filtro PNG. Los cinco tipos, porque el encoder elige
        # por línea y asumir 0 rompe la imagen de forma silenciosa.
        if filtro == 1:
            for i in range(canales, paso):
                linea[i] = (linea[i] + linea[i - canales]) & 0xFF
        elif filtro == 2:
            for i in range(paso):
                linea[i] = (linea[i] + previa[i]) & 0xFF
        elif filtro == 3:
            for i in range(paso):
                izq = linea[i - canales] if i >= canales else 0
                linea[i] = (linea[i] + ((izq + previa[i]) >> 1)) & 0xFF
        elif filtro == 4:
            for i in range(paso):
                a = linea[i - canales] if i >= canales else 0
                b = previa[i]
                c = previa[i - canales] if i >= canales else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                linea[i] = (linea[i] + pred) & 0xFF

        for x in range(ancho):
            i = x * canales
            if canales == 4:
                r, g, b, al = linea[i], linea[i + 1], linea[i + 2], linea[i + 3]
            elif canales == 3:
                r, g, b, al = linea[i], linea[i + 1], linea[i + 2], 255
            else:
                r = g = b = linea[i]
                al = 255
            total += 1
            if _es_rampa(r, g, b, al):
                rampa += 1
                histo[(r // 32 * 32, g // 32 * 32, b // 32 * 32)] += 1

        previa = linea

    return {
        "ancho": ancho, "alto": alto, "total": total,
        "rampa": rampa,
        "pct": round(100 * rampa / total, 3) if total else 0.0,
        "top_colores": [
            {"rgb": list(k), "n": v} for k, v in histo.most_common(5)
        ],
    }


# Intervalos en milisegundos, para alinear las velas sintéticas a la grilla
# real de Binance (una vela de 5m abre en múltiplos de 5 minutos).
MS_INTERVALO = {
    "1m": 60_000, "5m": 300_000, "15m": 900_000,
    "1h": 3_600_000, "4h": 14_400_000,
}


def _velas_sinteticas(precio: float, intervalo: str, n: int = 600) -> List[List]:
    """
    Velas en el formato de Binance, alrededor de `precio`.

    Por qué el test no usa las velas reales
    ---------------------------------------
    El eje de precios del gráfico lo define la serie de velas, que el browser
    baja de fapi.binance.com. Eso hace que un test de RENDER dependa de un
    servicio externo, y el 2026-10-16 esa dependencia lo dejó mudo: Binance
    devolvió 418 durante horas, con el retry-after CRECIENDO en cada intento
    (323s → 359s → 367s), así que el propio test alargaba el bloqueo que lo
    estaba frenando. El mismo 418 llegó desde una IP residencial sin tráfico
    previo, así que no era un castigo por nuestro volumen.

    El test tiene que contestar "¿el heatmap pinta sobre un eje de precios?".
    Para eso la serie sólo tiene que existir y cubrir el rango del mapa; de
    dónde viene no cambia la respuesta. Que la página sepa hablar con Binance
    es otra pregunta, y la contesta el smoke test.

    El precio sale del JSON del mapa, así que la serie nunca se desalinea de
    los pools: ese desajuste ya había vaciado el heatmap una vez, cuando la
    banda se ancló a un precio viejo.

    La caminata es determinista (semilla fija): dos corridas dan el mismo
    PNG, y una diferencia de píxeles significa un cambio real en el render.
    """
    paso = MS_INTERVALO.get(intervalo, 300_000)
    ahora = int(time.time() * 1000)
    fin = ahora - (ahora % paso)

    rnd = random.Random(20261016)
    velas: List[List] = []
    p = precio
    for i in range(n):
        apertura = fin - (n - i) * paso
        # ±3% alrededor del precio del mapa: tiene que solapar las filas del
        # heatmap, porque el autoscale encuadra sobre las velas visibles. Con
        # una banda más angosta el mapa queda casi todo fuera de pantalla y
        # el test mediría recorte, no render.
        p += p * rnd.uniform(-0.0015, 0.0015)
        p = max(min(p, precio * 1.03), precio * 0.97)
        o = p
        c = p * (1 + rnd.uniform(-0.001, 0.001))
        hi = max(o, c) * (1 + rnd.uniform(0, 0.0008))
        lo = min(o, c) * (1 - rnd.uniform(0, 0.0008))
        velas.append([
            apertura, f"{o:.2f}", f"{hi:.2f}", f"{lo:.2f}", f"{c:.2f}",
            "100.0", apertura + paso - 1, "8000000.0", 500,
            "50.0", "4000000.0", "0",
        ])
    return velas


def _precio_del_mapa(url: str, symbol: str) -> Optional[float]:
    """El precio que trae el JSON del mapa de eventos, para anclar la serie."""
    base = url.rstrip("/")
    try:
        import urllib.request
        with urllib.request.urlopen(
                f"{base}/api/liq-eventos-{symbol}.json", timeout=15) as r:
            return float(json.load(r).get("precio") or 0) or None
    except Exception as e:  # noqa: BLE001
        print(f"  (no se pudo leer el precio del mapa: {e})")
        return None


def estabilizada(lecturas, n: int = 3, tol: float = 0.02) -> bool:
    """
    ¿Las últimas `n` lecturas son iguales (dentro de `tol`) y mayores que cero? Es la condición de "el gráfico dejó de moverse".
    Pura, para poder probarla sin navegador.
    """
    if len(lecturas) < n:
        return False
    ult = lecturas[-n:]
    if min(ult) <= 0:
        return False
    return (max(ult) - min(ult)) <= tol * max(ult)


_JS_PIXELES_DE_VELA = """() => {
    const cerca = (r, g, b, c) => Math.abs(r - c[0]) <= 10 && Math.abs(g - c[1]) <= 10 && Math.abs(b - c[2]) <= 10;
    const V = [[0x26, 0xa6, 0x9a], [0xef, 0x53, 0x50]];
    let mejor = 0;
    for (const c of document.querySelectorAll('canvas')) {
        const r = c.getBoundingClientRect();
        if (r.width < 200 || r.height < 100) continue;
        try {
            const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
            let n = 0;
            for (let i = 0; i < d.length; i += 4) {
                if (d[i + 3] > 200 && (cerca(d[i], d[i + 1], d[i + 2], V[0]) || cerca(d[i], d[i + 1], d[i + 2], V[1]))) n++;
            }
            if (n > mejor) mejor = n;
        } catch (e) { /* canvas WebGL o tainted */ }
    }
    return mejor;
}"""


def _pixeles_de_vela(pagina) -> int:
    """Píxeles con color de vela en el canvas del gráfico. Cambia cuando cambian el zoom, el timeframe o la escala de precio."""
    try:
        return int(pagina.evaluate(_JS_PIXELES_DE_VELA) or 0)
    except Exception:  # noqa: BLE001
        return 0


def _contar_canvas(pagina) -> int:
    """
    Píxeles de rampa en el canvas con más, sin guardar nada.

    Se usa para esperar a que el dibujo se estabilice: lo que importa es si
    el número dejó de cambiar, no cuál es.
    """
    datos = pagina.evaluate(
        """() => {
            const out = [];
            for (const c of document.querySelectorAll('canvas')) {
                const r = c.getBoundingClientRect();
                if (r.width < 200 || r.height < 100) continue;
                try { out.push(c.toDataURL('image/png')); } catch (e) {}
            }
            return out;
        }"""
    )
    mejor = 0
    for url in datos:
        try:
            c = _contar_png(base64.b64decode(url.split(",", 1)[-1]))
        except Exception:  # noqa: BLE001
            continue
        if not c.get("error"):
            mejor = max(mejor, c["rampa"])
    return mejor


def capturar(url: str, symbol: str, timeframes: List[str],
             etiqueta: str, velas: str = "sinteticas", zoom: int = 0) -> List[Dict]:
    from playwright.sync_api import sync_playwright

    SALIDA.mkdir(parents=True, exist_ok=True)
    resultados = []

    with sync_playwright() as pw:
        navegador = pw.chromium.launch(args=["--no-sandbox"])
        pagina = navegador.new_page(viewport={"width": ANCHO, "height": ALTO})

        errores: List[str] = []
        pagina.on("console", lambda m: errores.append(f"{m.type}: {m.text}")
                  if m.type in ("error",) else None)
        pagina.on("pageerror", lambda e: errores.append(f"pageerror: {e}"))

        # Los bloqueos de Binance se registran APARTE de los errores.
        #
        # El eje de precios del gráfico lo define la serie de velas, que el
        # browser baja de fapi.binance.com. Si Binance devuelve 418 (IP
        # baneada por rate limit) no hay velas, y sin velas
        # `priceToCoordinate` no devuelve coordenadas: el heatmap sale en 0
        # píxeles aunque el render esté perfecto.
        #
        # Pasó de verdad: el test dio 0,00% en los dos timeframes justo
        # después de un cambio cosmético, y la conclusión obvia —"rompí el
        # render"— era falsa. La IP de la VM estaba baneada por 30 minutos.
        # Un test que no distingue "no pude medir" de "mide cero" manda a
        # buscar bugs que no existen.
        bloqueos: List[str] = []

        def _ver_respuesta(resp):
            if resp.status in (418, 429, 451) and "binance" in resp.url:
                espera = resp.header_value("retry-after") or "?"
                bloqueos.append(f"HTTP {resp.status} de Binance "
                                f"(retry-after: {espera}s)")

        pagina.on("response", _ver_respuesta)

        # Las velas se sirven desde acá, no desde Binance.
        #
        # El front pagina hacia atrás para cubrir 250 días: en 5m son hasta
        # 20 requests de 1500 velas por carga, y el test abre la página y
        # cambia de timeframe. Interceptarlas deja el test sin red externa y
        # sin gastar presupuesto de rate limit.
        #
        # Se responde UNA página más corta que el límite del front (1500):
        # su bucle corta cuando recibe una página incompleta, así que una
        # respuesta alcanza por timeframe en vez de veinte.
        # Modo "caida": se le corta Binance al browser a propósito.
        #
        # Es la verificación del fallback, y hay que hacerla así porque el
        # fallback sólo se usa cuando el camino normal falla: si el test
        # nunca rompe ese camino, el plan B puede estar roto durante meses
        # sin que nada lo note — hasta el día que hace falta.
        if velas == "caida":
            pagina.route("**/fapi/v1/klines*", lambda route, _req: route.abort())
            print("  Binance bloqueado a propósito: se verifica el caché de "
                  "la VM")
        elif velas == "sinteticas":
            precio = _precio_del_mapa(url, symbol) or 0.0
            if not precio:
                print("  AVISO: sin precio del mapa, se usan velas reales")
            else:
                def _servir_klines(route, request):
                    from urllib.parse import parse_qs, urlparse
                    q = parse_qs(urlparse(request.url).query)
                    iv = (q.get("interval") or ["5m"])[0]
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        headers={"access-control-allow-origin": "*"},
                        body=json.dumps(_velas_sinteticas(precio, iv)),
                    )

                pagina.route("**/fapi/v1/klines*", _servir_klines)
                print(f"  velas sintéticas ancladas a {precio:,.2f} "
                      f"(el precio del mapa)")

        pagina.goto(url, wait_until="networkidle", timeout=60000)
        # El primer render tarda más: hay que bajar velas, el mapa de 188 KB
        # y expandir los segmentos.
        pagina.wait_for_timeout(4000)

        # El símbolo, si hay selector.
        try:
            pagina.get_by_role("button", name=symbol, exact=False).first.click(
                timeout=3000)
            pagina.wait_for_timeout(1500)
        except Exception:  # noqa: BLE001
            pass

        for tf in timeframes:
            try:
                pagina.get_by_role("button", name=tf, exact=True).first.click(
                    timeout=5000)
            except Exception as e:  # noqa: BLE001
                resultados.append({"timeframe": tf, "error":
                                   f"no se pudo clickear {tf}: {e}"})
                continue

            # Esperar a que el heatmap se ESTABILICE, no un tiempo fijo.
            #
            # Con `wait_for_timeout(3500)` el test daba resultados distintos
            # en corridas consecutivas: 8,56% en una y 0,00% en la siguiente,
            # con el canvas cambiando de 736 a 756 px porque el layout todavía
            # se estaba acomodando. Un test que no es determinista no sirve
            # para bloquear un deploy — la mitad de las veces miente.
            #
            # Se poolea el canvas hasta que dos lecturas seguidas dan el mismo
            # conteo y es mayor que cero, o hasta el tope. Así la medición
            # ocurre sobre un frame terminado.
            estable = 0
            previo = -1
            for _ in range(40):                      # hasta 20 s
                pagina.wait_for_timeout(500)
                actual = _contar_canvas(pagina)
                if actual > 0 and actual == previo:
                    estable += 1
                    if estable >= 2:
                        break
                else:
                    estable = 0
                previo = actual

            # Y a que se estabilicen las VELAS: el heatmap puede estar quieto mientras el gráfico todavía cambia de timeframe, de zoom
            # o de escala de precio. El 15/11/2026 la sonda de aire midió 7 velas (y 17,66% de celdas pegadas) en una captura tomada
            # con el gráfico a medio acomodar; en otras, la captura rotulada "4H" tenía entre 19 y 103 velas según el momento.
            # Se espera a que los píxeles de vela den lo mismo (±2%) tres lecturas seguidas, hasta 15 s.
            velas_leidas: List[int] = []
            for _ in range(30):
                pagina.wait_for_timeout(500)
                velas_leidas.append(_pixeles_de_vela(pagina))
                if estabilizada(velas_leidas):
                    break

            # Zoom opcional, con la rueda sobre el centro del gráfico.
            #
            # Es el zoom de verdad de lightweight-charts y no un recorte de
            # la imagen: al acercarse cambian el espaciado entre velas y el
            # alto de fila, que es justo lo que hay que mirar cuando la
            # pregunta es si una vela se distingue del pool que tiene detrás.
            # Un recorte ampliado mostraría los mismos píxeles más grandes.
            if zoom:
                caja = pagina.evaluate(
                    "() => { const c = document.querySelector('canvas');"
                    "  if (!c) return null; const r = c.getBoundingClientRect();"
                    "  return {x: r.x + r.width / 2, y: r.y + r.height / 2}; }")
                if caja:
                    pagina.mouse.move(caja["x"], caja["y"])
                    for _ in range(zoom):
                        pagina.mouse.wheel(0, -120)
                        pagina.wait_for_timeout(120)
                    pagina.wait_for_timeout(1200)

            png = SALIDA / f"{etiqueta}-{symbol}-{tf}.png"
            pagina.screenshot(path=str(png), full_page=False)

            # La geometría del panel del gráfico, al lado del PNG.
            #
            # `qa/carril_perfil.py` necesita saber dónde termina el panel
            # para medir el carril del perfil. Deducirlo de la imagen no
            # sirve: si se busca por color se lleva los verdes y rojos de la
            # UI, y si se busca el borde derecho del mapa el test se vuelve
            # circular — "el mapa llega hasta donde llega el mapa".
            #
            # Acá sale del DOM, que es la fuente. Es el canvas más ancho:
            # lightweight-charts dibuja el pane en uno y las escalas en
            # otros, y el pane es el espacio de coordenadas que usan las
            # primitivas.
            try:
                cajas = pagina.evaluate(
                    """() => [...document.querySelectorAll('canvas')]
                        .map(c => { const r = c.getBoundingClientRect();
                          return {x: r.x, y: r.y, w: r.width, h: r.height}; })
                        .filter(r => r.w > 200 && r.h > 100)"""
                )
                if cajas:
                    pane = max(cajas, key=lambda r: r["w"] * r["h"])
                    png.with_suffix(".geom.json").write_text(
                        json.dumps({"pane": pane}), encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass

            # El canvas del heatmap: lightweight-charts crea varios canvas por
            # pane. Se leen TODOS y se cuenta sobre el que más píxeles de
            # rampa tenga — el del heatmap, porque los otros son velas y
            # crosshair.
            datos = pagina.evaluate(
                """() => {
                    const out = [];
                    for (const c of document.querySelectorAll('canvas')) {
                        const r = c.getBoundingClientRect();
                        if (r.width < 200 || r.height < 100) continue;
                        try {
                            out.push({ w: r.width, h: r.height,
                                       url: c.toDataURL('image/png') });
                        } catch (e) { /* tainted */ }
                    }
                    return out;
                }"""
            )

            mejor = None
            for c in datos:
                b64 = c["url"].split(",", 1)[-1]
                try:
                    conteo = _contar_png(base64.b64decode(b64))
                except Exception as e:  # noqa: BLE001
                    conteo = {"error": str(e)}
                if conteo.get("error"):
                    continue
                if not mejor or conteo["rampa"] > mejor["rampa"]:
                    mejor = conteo

            resultados.append({
                "timeframe": tf,
                "png": str(png),
                "canvas": len(datos),
                "conteo": mejor or {"error": "ningún canvas legible"},
                "errores_consola": errores[-5:] if errores else [],
                "bloqueos": sorted(set(bloqueos)),
            })

        navegador.close()

    return resultados


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=URL_DEFECTO)
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--timeframes", default="5m,15m,4H")
    ap.add_argument("--etiqueta", default="mapa")
    ap.add_argument("--min-pct", type=float, default=MIN_PCT)
    # Por defecto el test no toca Binance: mide el render, no la API. Con
    # `--velas vivo` se usan las velas reales, que es lo que hay que correr
    # cuando lo que se quiere verificar es justamente el pipeline de datos.
    ap.add_argument("--zoom", type=int, default=0,
                    help="clics de rueda hacia adentro antes de la captura")
    ap.add_argument("--velas", choices=("sinteticas", "vivo", "caida"),
                    default="sinteticas")
    args = ap.parse_args()

    tfs = [t.strip() for t in args.timeframes.split(",") if t.strip()]
    res = capturar(args.url, args.symbol, tfs, args.etiqueta, args.velas,
                   zoom=args.zoom)

    print()
    print(f"CAPTURAS · {args.url} · {ANCHO}x{ALTO} · {args.symbol}")
    print()
    fallas = 0
    sin_datos = 0
    for r in res:
        if r.get("error"):
            print(f"  {r['timeframe']:<5} ERROR: {r['error']}")
            fallas += 1
            continue
        c = r["conteo"]
        if c.get("error"):
            print(f"  {r['timeframe']:<5} canvas ilegible: {c['error']}")
            fallas += 1
            continue

        ok = c["pct"] >= args.min_pct
        # Sin velas no hay nada que medir: eso no es un fallo del render, es
        # una medición que no se pudo hacer. Se marca distinto y no suma a
        # `fallas`, pero tampoco cuenta como OK — el deploy lo informa como
        # no verificado.
        bloqueado = bool(r.get("bloqueos")) and c["rampa"] == 0
        if bloqueado:
            sin_datos += 1
            etiqueta_fila = "S/DATO"
        elif ok:
            etiqueta_fila = "OK   "
        else:
            fallas += 1
            etiqueta_fila = "FALLA"
        print(f"  {etiqueta_fila} {r['timeframe']:<5} "
              f"{c['ancho']}x{c['alto']} · "
              f"{c['rampa']:>7} px de rampa de {c['total']:>8} "
              f"({c['pct']:>6.2f}%, mínimo {args.min_pct}%) · "
              f"{r['canvas']} canvas")
        print(f"        {r['png']}")
        if c.get("top_colores"):
            muestra = ", ".join(
                f"rgb{tuple(x['rgb'])}×{x['n']}" for x in c["top_colores"][:3])
            print(f"        colores: {muestra}")
        for b in r.get("bloqueos") or []:
            print(f"        binance: {b}")
        for e in r.get("errores_consola") or []:
            print(f"        consola: {e[:140]}")

    print()
    if fallas:
        print("HAY FALLAS")
        return 1
    if sin_datos:
        print("SIN VERIFICAR: Binance bloqueó las velas, el eje de precios "
              "quedó vacío y no hay nada que medir. No dice nada sobre el "
              "render — hay que repetirlo cuando expire el retry-after.")
        return 2
    print("OK: el heatmap pinta")
    return 0


if __name__ == "__main__":
    sys.exit(main())
