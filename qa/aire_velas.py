"""
Cuanto MAPA queda pegado a las VELAS.

Dos trampas que esta version evita, las dos encontradas midiendo:

  1. Contar como "rampa" todo lo que no sea fondo. Se llevaba puesta la UI
     del grafico -la linea de precio 5b8def, el texto de los ejes, la
     etiqueta del ultimo precio- y daba 15% de falso positivo. Aca se
     clasifica contra la paleta EXACTA del heatmap renderizada sobre el
     fondo con su alfa, mas su version oscurecida por la raya de columna.

  2. Marcar las velas por color. burbujasPrimitive dibuja las liquidaciones
     ejecutadas con 239,83,80 y 38,166,154, que son los MISMOS RGB que las
     velas, y el perfil lateral tambien. Un anillo alrededor de una burbuja
     esta lleno de celdas, y con razon: la burbuja va encima del mapa. Aca
     se separan por estructura: la vela tiene una mecha vertical continua
     del color puro, la burbuja es un anillo de 1px con el interior
     translucido (alfa 0,35), asi que su columna central esta pura solo
     arriba y abajo.

COMO SE LEE
-----------
"CELDA" es el porcentaje del anillo de `radio` pixeles alrededor de las
velas que es una celda del heatmap. Tiene que ser casi cero: es la medicion
de "alrededor de ninguna vela deberia haber un pool con color". El resto del
anillo es fondo, la raya de columna sobre el fondo, y UI del grafico -la
linea de precio, el texto de los ejes-, que no son mapa.

    python3 qa/aire_velas.py qa/deploy-BTCUSDT-5m.png --tope 0.1
"""
import argparse
import sys
from collections import Counter, deque

from png import (CELDAS, FONDO, GRILLA, TOL_VELA, VELA, cerca, leer_png)


def componentes(mascara, W, H):
    visto = bytearray(W * H)
    salida = []
    for i0 in range(W * H):
        if not mascara[i0] or visto[i0]:
            continue
        cola = deque([i0])
        visto[i0] = 1
        comp = []
        while cola:
            i = cola.popleft()
            comp.append(i)
            x, y = i % W, i // W
            for dy in (-1, 0, 1):
                yy = y + dy
                if yy < 0 or yy >= H:
                    continue
                for dx in (-1, 0, 1):
                    xx = x + dx
                    if xx < 0 or xx >= W:
                        continue
                    j = yy * W + xx
                    if mascara[j] and not visto[j]:
                        visto[j] = 1
                        cola.append(j)
        salida.append(comp)
    return salida


# Con pocas velas el anillo medido es diminuto (5 velas = ~700 px) y UN píxel de celda ya pasa el tope: la sonda del 15/11/2026
# dio 17,66% sobre 7 velas y 0,00% sobre 88 del mismo gráfico. Una captura con menos de esto es "sin medir", no un resultado.
MIN_VELAS = 20


def medir(ruta, radio=3, tol=10):
    W, H, ch, px = leer_png(ruta)

    def color(x, y):
        o = (y * W + x) * ch
        return (px[o], px[o + 1], px[o + 2])

    puro = bytearray(W * H)
    for y in range(H):
        for x in range(W):
            if any(cerca(color(x, y), v, TOL_VELA) for v in VELA):
                puro[y * W + x] = 1

    vela = bytearray(W * H)
    n_burbujas = 0
    n_velas = 0
    for comp in componentes(puro, W, H):
        ys = [i // W for i in comp]
        xs = [i % W for i in comp]
        alto = max(ys) - min(ys) + 1
        xc = (min(xs) + max(xs)) // 2
        enCol = sum(1 for yy in range(min(ys), max(ys) + 1) if puro[yy * W + xc])
        mecha = enCol / alto
        if alto >= 6 and mecha >= 0.8:
            n_velas += 1
            for i in comp:
                vela[i] = 1
        else:
            n_burbujas += 1

    n_px = sum(vela)
    if not n_px:
        print(ruta + ': no encontre velas')
        return None
    if n_velas < MIN_VELAS:
        print('%s: SIN MEDIR, solo %d velas (< %d): el anillo es demasiado chico para que el porcentaje signifique algo'
              % (ruta, n_velas, MIN_VELAS))
        return None

    anillo = []
    for y in range(H):
        for x in range(W):
            if vela[y * W + x]:
                continue
            hay = False
            for dy in range(-radio, radio + 1):
                yy = y + dy
                if yy < 0 or yy >= H:
                    continue
                for dx in range(-radio, radio + 1):
                    xx = x + dx
                    if 0 <= xx < W and vela[yy * W + xx]:
                        hay = True
                        break
                if hay:
                    break
            if hay:
                anillo.append((x, y))

    cuenta = Counter()
    detalle = Counter()
    otros = Counter()
    for x, y in anillo:
        c = color(x, y)
        if cerca(c, FONDO, 6) or cerca(c, GRILLA, 8):
            cuenta['fondo/grilla'] += 1
            continue
        if puro[y * W + x]:
            cuenta['burbuja/perfil'] += 1
            continue
        hit = None
        for nombre, d in CELDAS:
            if cerca(c, d, tol):
                hit = nombre
                break
        if hit:
            cuenta['CELDA'] += 1
            detalle[hit] += 1
        else:
            cuenta['otro (UI)'] += 1
            otros[c] += 1

    tot = len(anillo) or 1
    print('%s  %dx%d' % (ruta, W, H))
    print('    %d velas (%dpx), %d burbujas/otros descartados - anillo(r=%d)=%dpx'
          % (n_velas, n_px, n_burbujas, radio, tot))
    for k in ('fondo/grilla', 'CELDA', 'burbuja/perfil', 'otro (UI)'):
        v = cuenta.get(k, 0)
        marca = '  <-- EL NUMERO' if k == 'CELDA' else ''
        print('    %-14s %7d  %5.2f%%%s' % (k, v, 100.0 * v / tot, marca))
    for k, n in detalle.most_common(6):
        print('       celda %-14s x%d' % (k, n))
    for c, n in otros.most_common(3):
        print('       otro  rgb%s x%d' % (c, n))
    return 100.0 * cuenta.get('CELDA', 0) / tot


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('pngs', nargs='+')
    ap.add_argument('--radio', type=int, default=3,
                    help='ancho del anillo alrededor de la vela, en pixeles')
    ap.add_argument('--tope', type=float, default=None,
                    help='si se pasa, falla con codigo 1 cuando alguna '
                         'captura supera ese %% de celdas en el anillo')
    args = ap.parse_args()

    peor = 0.0
    medidas = 0
    for r in args.pngs:
        pct = medir(r, radio=args.radio)
        if pct is None:
            continue
        medidas += 1
        peor = max(peor, pct)

    if args.tope is None:
        return 0
    if not medidas:
        print('SIN VERIFICAR: ninguna captura tenia velas')
        return 0
    if peor > args.tope:
        print('FALLA: hay mapa pegado a las velas (%.2f%% > %.2f%%)'
              % (peor, args.tope))
        return 1
    print('OK: alrededor de las velas no hay mapa (%.2f%% <= %.2f%%)'
          % (peor, args.tope))
    return 0


if __name__ == '__main__':
    sys.exit(main())
