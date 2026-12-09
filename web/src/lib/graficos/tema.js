/**
 * Tema compartido de los gráficos (todo menos el mapa).
 *
 * Es el ESPEJO en JS de los tokens de src/lt/lt.css, porque canvas y ECharts no leen variables CSS.
 * tema.test.mjs parsea lt.css y falla si alguno de estos valores se separa de su token.
 */
export const COLORES = {
  /** Series, en orden de uso (--ch-1..8). Las 4 primeras ya existían; 5..8 son nuevas (Okabe-Ito sobre fondo oscuro). */
  serie: ['#6EA8FE', '#B39DFA', '#5EC8D8', '#D6C29A', '#E8A05C', '#7FD1A0', '#E58FB3', '#9AA7BD'],
  pos: '#2EBD85',
  neg: '#F26B76',
  warn: '#F5B84D',
  grilla: '#1C2230',
  eje: '#8590A3',
  cruz: '#A9B2C1',
  texto: '#E7EAF0',
  fondoTip: '#181D27',
  bordeTip: '#2A3140',
};

/** Duraciones en ms. Espejo de --motion-* en lt.css. */
export const MOVIMIENTO = {
  entrada: 480,
  actualizacion: 280,
  hover: 120,
  /** Con más puntos que esto no se anima: el suavizado no se ve y cuesta cuadros. */
  maxPuntosAnimados: 1500,
  /** Tope de elementos para el `animationThreshold` de ECharts. */
  maxElementosEcharts: 2000,
};

export const TIPO = {
  mono: '"JetBrains Mono", ui-monospace, "SFMono-Regular", Menlo, monospace',
  sans: '"Inter", system-ui, -apple-system, "Segoe UI", sans-serif',
  /** tamaño de ejes y etiquetas de gráfico, en px (--fs-2xs) */
  eje: 11,
};

/** Curva de salida suave (--ease-out) en la forma que entiende cada motor. */
export const EASING = { css: 'cubic-bezier(.22,1,.36,1)', echarts: 'cubicOut' };
