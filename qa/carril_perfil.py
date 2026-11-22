"""
Sonda del carril del perfil.

CAMBIO 2026-11-22: en el modelo por EVENTOS el perfil va ENCIMA del mapa (sin
fondo de carril, barras opacas) y el mapa llega hasta el eje, asi que ya no
se exige "cero celdas en el carril": el deploy corre esta sonda solo con
--min-barras (que se vea el perfil). `--max-celdas` sigue existiendo para el
mapa de cohortes, que conserva el carril exclusivo. Lo que sigue describe
ese diseño anterior.

En el carril del perfil NO puede haber mapa (diseño anterior / cohortes).

EL PROBLEMA QUE MIDE
--------------------
El carril del perfil es espacio exclusivo: el heatmap se corta en
`limiteDibujo()` y el perfil dibuja de ahi al borde con barras opacas.

SE PROBO LO CONTRARIO Y SE VOLVIO. Durante una iteracion el mapa llegaba
hasta el eje y el perfil iba encima con alfa 0,45, que es lo que hace
Trading Different. Se ven las dos capas, si, pero el violeta sobre una
celda amarilla da beige y sobre una roja da rosa sucio: no se sabe si una
barra es grande o si abajo hay una pared. Probado en vivo en cuatro
simbolos y revertido.

Esta sonda verifica las dos mitades sobre la captura:

  CELDAS   que en la franja del carril NO haya celdas del heatmap. Si
           alguna capa vuelve a invadir, este numero deja de ser cero.
           `web/test-carril.mjs` prueba la misma invariante sobre el
           dibujo de cohortes a seis anchos y seis zooms; aca se mide
           sobre el pixel, que es donde se ve la mezcla.

  BARRAS   que haya barras del perfil. Sin esto, "0 celdas en el carril"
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

# El ancho del carril, en px, Y SU CLAMP. Tienen que coincidir con
# `carrilPerfil` de layoutDerecha.js.
#
# El clamp no es un detalle: en el panel de 736 px de la captura del deploy
# el carril real mide min(190, 736*0,25) = 184, no 190. Midiendo 190 la
# sonda se comia 6 px de mapa legitimo pegados al carril y reportaba 1,99%
# de celdas adentro — un FALLA sobre una franja que el perfil nunca dijo
# que era suya.
PERFIL_PX = 190
PERFIL_MIN_PX = 48
PERFIL_MAX_RATIO = 0.25


def ancho_carril(ancho_panel: int) -> int:
    """El ancho del carril para un panel de este ancho. Ver `carrilPerfil`."""
    return int(max(PERFIL_MIN_PX,
                   min(PERFIL_PX, ancho_panel * PERFIL_MAX_RATIO)))

# El violeta del perfil por tier, tal como queda con ALFA_BARRA sobre un
# fondo cualquiera. No se puede predecir el color exacto —depende de la
# celda que tenga debajo— asi que se reconoce por TONO: mas azul que verde
# y mas rojo que verde, que es lo que separa al violeta de la rampa del
# heatmap (azul, teal, verde, amarillo, rojo) y de las velas.
def es_violeta(c):
    r, g, b = c
    return b > g + 18 and r > g + 10 and b > 40


def medir(ruta, ancho=None):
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

    ancho_real = ancho if ancho else ancho_carril(x1 - x0 + 1)
    carril_x0 = max(x0, x1 - ancho_real + 1)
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
    ap.add_argument('--ancho', type=int, default=None,
                    help='ancho del carril en px; por defecto se deduce del '
                         'ancho del panel, como hace layoutDerecha.js')
    ap.add_argument('--max-celdas', type=float, default=None,
                    help='%% maximo del carril que puede ser heatmap')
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
        # El peor caso es el MAYOR: basta con que una captura tenga mapa
        # en el carril para que la invariante este rota.
        peor_celdas = c if peor_celdas is None else max(peor_celdas, c)
        peor_barras = b if peor_barras is None else min(peor_barras, b)

    if args.max_celdas is None and args.min_barras is None:
        return 0
    if peor_celdas is None:
        print('SIN VERIFICAR: ninguna captura tenia panel')
        return 0

    fallas = []
    if args.max_celdas is not None and peor_celdas > args.max_celdas:
        fallas.append('hay mapa dentro del carril (%.2f%% > %.2f%% de celdas)'
                      % (peor_celdas, args.max_celdas))
    if args.min_barras is not None and peor_barras < args.min_barras:
        fallas.append('no se ve el perfil (%.2f%% < %.2f%% de barras)'
                      % (peor_barras, args.min_barras))
    if fallas:
        for f in fallas:
            print('FALLA: ' + f)
        return 1
    print('OK: el carril es solo del perfil '
          '(%.2f%% mapa, %.1f%% barras)' % (peor_celdas, peor_barras))
    return 0


if __name__ == '__main__':
    sys.exit(main())
