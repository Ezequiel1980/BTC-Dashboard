"""
En el carril del perfil tiene que verse el mapa.

EL PROBLEMA QUE MIDE
--------------------
El carril del perfil era espacio EXCLUSIVO: el heatmap se cortaba en
`limiteDibujo()` y el perfil dibujaba de ahi al borde con barras opacas.
Eso dejaba sin mapa el 15% derecho del grafico, que es el tramo pegado al
eje de precios — el que uno mira para saber que hay al lado del precio de
ahora.

Ahora el mapa llega hasta el eje y las barras van encima con alfa 0,45.
Esta sonda verifica las dos mitades sobre la captura:

  CELDAS   que en la franja del carril haya celdas del heatmap. Si el
           perfil volviera a ser opaco, o si el heatmap volviera a cortarse
           antes, este numero se va a cero.

  BARRAS   que tambien haya barras del perfil. Sin esto, "0 celdas tapadas"
           se podria conseguir borrando el perfil, que no es el arreglo.

DE DONDE SALE LA GEOMETRIA DEL PANEL
------------------------------------
Del DOM, no de la imagen. `qa/captura.py` deja un `.geom.json` al lado de
cada PNG con la caja del canvas del pane.

Las dos formas de sacarla de la imagen fallan, y las dos se probaron:

  POR COLOR   la caja de los pixeles que matchean la paleta. La pagina
              tiene verdes, rojos y amarillos fuera del grafico —las
              tarjetas, los badges de senales, el precio en vivo— y la caja
              salia de x=15 a x=1348, o sea la ventana entera, con el
              "carril" cayendo sobre la barra lateral derecha. Media 0,57%
              de celdas y parecia que el perfil tapaba el mapa.

  POR DENSIDAD  la tira mas larga de columnas con muchas celdas. Se corta
              en la franja de las velas, donde el halo vacia el mapa a
              proposito: daba una tira de 23 px.

Y aunque alguna funcionara, buscar el borde derecho del MAPA para despues
preguntar si el mapa llega hasta ahi es circular. La caja tiene que venir
de afuera del dibujo.

    python3 qa/carril_perfil.py qa/deploy-BTCUSDT-5m.png --min-celdas 5
"""
import argparse
import json
import os
import sys
from collections import Counter

from png import CELDAS, FONDO, GRILLA, cerca, leer_png

# El ancho del carril, en px. Tiene que coincidir con PERFIL_PX de
# layoutDerecha.js; si alguien lo cambia alla y no aca, la sonda mide una
# franja corrida y el numero deja de querer decir lo que dice.
PERFIL_PX = 190

# El violeta del perfil por tier, tal como queda con ALFA_BARRA sobre un
# fondo cualquiera. No se puede predecir el color exacto —depende de la
# celda que tenga debajo— asi que se reconoce por TONO: mas azul que verde
# y mas rojo que verde, que es lo que separa al violeta de la rampa del
# heatmap (azul, teal, verde, amarillo, rojo) y de las velas.
def es_violeta(c):
    r, g, b = c
    return b > g + 18 and r > g + 10 and b > 40


def medir(ruta, ancho_carril=PERFIL_PX):
    W, H, ch, px = leer_png(ruta)

    def color(x, y):
        o = (y * W + x) * ch
        return (px[o], px[o + 1], px[o + 2])

    # La caja del panel, del DOM.
    geom = os.path.splitext(ruta)[0] + '.geom.json'
    if not os.path.exists(geom):
        print('%s: falta %s — correr qa/captura.py de nuevo'
              % (ruta, os.path.basename(geom)))
        return None
    pane = json.load(open(geom))['pane']
    x0 = max(0, int(round(pane['x'])))
    y0 = max(0, int(round(pane['y'])))
    x1 = min(W - 1, int(round(pane['x'] + pane['w'])) - 1)
    y1 = min(H - 1, int(round(pane['y'] + pane['h'])) - 1)
    if x1 <= x0 or y1 <= y0:
        print('%s: la caja del pane no tiene sentido: %r' % (ruta, pane))
        return None

    es_celda = bytearray(W * H)
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            c = color(x, y)
            if cerca(c, FONDO, 6) or cerca(c, GRILLA, 8):
                continue
            if any(cerca(c, d, 10) for _, d in CELDAS):
                es_celda[y * W + x] = 1

    carril_x0 = max(x0, x1 - ancho_carril + 1)
    celdas = 0
    barras = 0
    fondo = 0
    otros = Counter()
    for y in range(y0, y1 + 1):
        for x in range(carril_x0, x1 + 1):
            c = color(x, y)
            if es_celda[y * W + x]:
                celdas += 1
            elif cerca(c, FONDO, 6) or cerca(c, GRILLA, 8):
                fondo += 1
            elif es_violeta(c):
                barras += 1
            else:
                otros[c] += 1

    tot = (y1 - y0 + 1) * (x1 - carril_x0 + 1)
    pct_celdas = 100.0 * celdas / tot
    pct_barras = 100.0 * barras / tot
    print('%s  panel en x %d-%d, y %d-%d' % (ruta, x0, x1, y0, y1))
    print('    carril x %d-%d (%d px) = %d px' % (carril_x0, x1,
                                                  x1 - carril_x0 + 1, tot))
    print('    celdas del heatmap %7d  %5.2f%%' % (celdas, pct_celdas))
    print('    barras del perfil  %7d  %5.2f%%' % (barras, pct_barras))
    print('    fondo/grilla       %7d  %5.2f%%' % (fondo, 100.0 * fondo / tot))
    for c, n in otros.most_common(3):
        print('       otro rgb%s x%d' % (c, n))
    return pct_celdas, pct_barras


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('pngs', nargs='+')
    ap.add_argument('--ancho', type=int, default=PERFIL_PX)
    ap.add_argument('--min-celdas', type=float, default=None,
                    help='%% minimo del carril que tiene que ser heatmap')
    ap.add_argument('--min-barras', type=float, default=None,
                    help='%% minimo del carril que tiene que ser perfil')
    args = ap.parse_args()

    peor_celdas = None
    peor_barras = None
    for r in args.pngs:
        m = medir(r, args.ancho)
        if m is None:
            continue
        c, b = m
        peor_celdas = c if peor_celdas is None else min(peor_celdas, c)
        peor_barras = b if peor_barras is None else min(peor_barras, b)

    if args.min_celdas is None and args.min_barras is None:
        return 0
    if peor_celdas is None:
        print('SIN VERIFICAR: ninguna captura tenia mapa')
        return 0

    fallas = []
    if args.min_celdas is not None and peor_celdas < args.min_celdas:
        fallas.append('el perfil tapa el mapa (%.2f%% < %.2f%% de celdas)'
                      % (peor_celdas, args.min_celdas))
    if args.min_barras is not None and peor_barras < args.min_barras:
        fallas.append('no se ve el perfil (%.2f%% < %.2f%% de barras)'
                      % (peor_barras, args.min_barras))
    if fallas:
        for f in fallas:
            print('FALLA: ' + f)
        return 1
    print('OK: en el carril se ven las dos capas '
          '(%.1f%% mapa, %.1f%% perfil)' % (peor_celdas, peor_barras))
    return 0


if __name__ == '__main__':
    sys.exit(main())
