import { COLORES, EASING, MOVIMIENTO, TIPO } from './tema.js';
import { debeAnimar } from './movimiento.js';

/**
 * Opciones base de ECharts con los tokens de la plataforma: tooltip, ejes, grilla tenue y movimiento.
 *
 * Para que una actualización TRANSICIONE en vez de redibujarse hay que ponerle `id` a cada serie y usar
 * `setOption(op, { replaceMerge: ['series'] })`; sin id, ECharts no puede emparejar la serie vieja con la nueva.
 */
export function movimientoEcharts(n = 0) {
  if (!debeAnimar(n)) return { animation: false };
  return {
    animation: true,
    animationThreshold: MOVIMIENTO.maxElementosEcharts,
    animationDuration: MOVIMIENTO.entrada,
    animationEasing: EASING.echarts,
    animationDurationUpdate: MOVIMIENTO.actualizacion,
    animationEasingUpdate: EASING.echarts,
  };
}

const texto = { color: COLORES.eje, fontSize: TIPO.eje, fontFamily: TIPO.mono };

export const tooltipTema = {
  backgroundColor: COLORES.fondoTip,
  borderColor: COLORES.bordeTip,
  borderWidth: 1,
  padding: [6, 10],
  transitionDuration: MOVIMIENTO.hover / 1000,          // ECharts lo mide en segundos
  textStyle: { color: COLORES.texto, fontSize: TIPO.eje, fontFamily: TIPO.mono },
  axisPointer: { lineStyle: { color: COLORES.cruz, opacity: 0.45 } },
};

export const ejeCategoria = (data) => ({
  type: 'category', data, axisLabel: texto, axisLine: { lineStyle: { color: COLORES.bordeTip } }, axisTick: { show: false },
});

export const ejeValor = (extra = {}) => ({
  type: 'value', axisLabel: texto, axisLine: { show: false }, axisTick: { show: false },
  splitLine: { lineStyle: { color: COLORES.grilla, type: 'dashed' } }, nameTextStyle: { ...texto, color: COLORES.eje }, ...extra,
});

/** `n`: cantidad aproximada de elementos a dibujar; con demasiados no se anima. */
export function opcionesBase({ n = 0 } = {}) {
  return { backgroundColor: 'transparent', textStyle: texto, ...movimientoEcharts(n), tooltip: { trigger: 'axis', ...tooltipTema } };
}
