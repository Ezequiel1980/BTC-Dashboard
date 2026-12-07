"""
Lo comun de las sondas de pixeles: leer un PNG sin dependencias y saber de
que color es cada cosa del grafico.

Vive aparte porque hay dos sondas —`aire_velas.py` y `carril_perfil.py`— y
el decodificador de PNG con sus cinco filtros es la clase de codigo que no
conviene tener copiado: si una copia se arregla y la otra no, las dos
sondas miden cosas distintas y no hay forma de notarlo.

No usa Pillow a proposito: no esta instalado en el venv de la VM y agregarlo
por un conteo de pixeles no vale la dependencia.
"""
import struct
import sys
import zlib
from collections import Counter, deque


def leer_png(ruta):
    d = open(ruta, 'rb').read()
    assert d[:8] == b'\x89PNG\r\n\x1a\n'
    i, idat, W, H, bits, color = 8, b'', 0, 0, 0, 0
    while i < len(d):
        ln = struct.unpack('>I', d[i:i + 4])[0]
        tipo = d[i + 4:i + 8]
        cuerpo = d[i + 8:i + 8 + ln]
        if tipo == b'IHDR':
            W, H, bits, color = struct.unpack('>IIBB', cuerpo[:10])
        elif tipo == b'IDAT':
            idat += cuerpo
        elif tipo == b'IEND':
            break
        i += 12 + ln
    assert bits == 8, bits
    canales = {0: 1, 2: 3, 4: 2, 6: 4}[color]
    cruda = zlib.decompress(idat)
    paso = W * canales
    px = bytearray(H * paso)
    prev = bytearray(paso)
    p = 0
    for y in range(H):
        f = cruda[p]
        p += 1
        fila = bytearray(cruda[p:p + paso])
        p += paso
        if f == 1:
            for x in range(canales, paso):
                fila[x] = (fila[x] + fila[x - canales]) & 255
        elif f == 2:
            for x in range(paso):
                fila[x] = (fila[x] + prev[x]) & 255
        elif f == 3:
            for x in range(paso):
                izq = fila[x - canales] if x >= canales else 0
                fila[x] = (fila[x] + ((izq + prev[x]) >> 1)) & 255
        elif f == 4:
            for x in range(paso):
                a = fila[x - canales] if x >= canales else 0
                b = prev[x]
                c = prev[x - canales] if x >= canales else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                fila[x] = (fila[x] + pr) & 255
        px[y * paso:(y + 1) * paso] = fila
        prev = fila
    return W, H, canales, px


# Fondo del mapa por eventos: NEGRO (desde 6e4cf00). Antes de 7/12/2026 esto decía #12141c y la paleta era la de 6 escalones anterior a los colores medidos de TD;
# la sonda marcaba como "celda" los mezclados oscuros del borde del halo y daba 0,32-0,40 % contra un tope de 0,15 %.
FONDO = (0, 0, 0)
GRILLA = (0x1e, 0x22, 0x2d)
VELA = [(0x26, 0xa6, 0x9a), (0xef, 0x53, 0x50)]
TOL_VELA = 10

# COPIA de web/src/lib/eventosPrimitive.js (PALETA y STOPS_CONTINUA, opacidad 100 %); tests/test_qa_paleta.py verifica que sigan iguales.
PALETA = [
    ('marino', (12, 20, 108), 0.95),
    ('azul', (30, 84, 178), 0.92),
    ('cian', (0, 145, 145), 1.00),
    ('verde', (0, 190, 20), 1.00),
    ('amarillo', (230, 228, 63), 1.00),
    ('rojo', (225, 64, 69), 1.00),
]
# Degradé continuo de los pools integrados: entre un color y el siguiente se interpola (128 pasos, como la tabla del front).
STOPS_CONTINUA = [
    (0.0, (12, 20, 108), 0.95), (0.60, (12, 20, 108), 0.95), (0.72, (30, 84, 178), 0.93), (0.83, (0, 145, 145), 1.0),
    (0.92, (0, 190, 20), 1.0), (0.975, (230, 228, 63), 1.0), (1.0, (225, 64, 69), 1.0),
]
N_LUT = 128
RAYA = 0.45


def sobre(c, a, base=FONDO):
    return tuple(round(a * c[i] + (1 - a) * base[i]) for i in range(3))


def lut_continua():
    """[(color RGB sobre el fondo, ...)] de la tabla del degradé continuo: mismas cuentas que LUT_CONTINUA del front."""
    out = []
    for n in range(N_LUT):
        q = n / (N_LUT - 1)
        k = 0
        while k < len(STOPS_CONTINUA) - 2 and q > STOPS_CONTINUA[k + 1][0]:
            k += 1
        (a0, c0, al0), (a1, c1, al1) = STOPS_CONTINUA[k], STOPS_CONTINUA[k + 1]
        u = max(0.0, min(1.0, (q - a0) / (a1 - a0)))
        rgb = tuple(round(c0[i] + (c1[i] - c0[i]) * u) for i in range(3))
        out.append(sobre(rgb, al0 + (al1 - al0) * u))
    return out


CELDAS = []
for _nombre, _rgb, _alfa in PALETA:
    _plano = sobre(_rgb, _alfa)
    CELDAS.append((_nombre, _plano))
    CELDAS.append((_nombre + '/raya', tuple(round(v * RAYA) for v in _plano)))
for _n, _plano in enumerate(lut_continua()):
    CELDAS.append(('degrade%d' % _n, _plano))
    CELDAS.append(('degrade%d/raya' % _n, tuple(round(v * RAYA) for v in _plano)))


def cerca(c, d, tol):
    return all(abs(c[i] - d[i]) <= tol for i in range(3))


