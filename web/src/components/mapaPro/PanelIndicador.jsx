import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, LineChart } from 'echarts/charts';
import { GridComponent, MarkLineComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import { fmtCompacto } from '../../lib/perfilEventos.js';

echarts.use([BarChart, LineChart, GridComponent, MarkLineComponent, CanvasRenderer]);

const TEXTO = '#8b90a3';
const fmt = (v) => (v == null || !Number.isFinite(v) ? '—' : Math.abs(v) >= 1000 ? fmtCompacto(v) : v.toFixed(Math.abs(v) < 10 ? 3 : 2));

/**
 * Un panel de indicador debajo del gráfico (RSI, MACD…): un ECharts aparte que SIGUE el rango horizontal del gráfico principal (mismos casilleros, mismo margen
 * derecho de 70 px para el eje), así las velas y el indicador quedan alineados al arrastrar o hacer zoom.
 * @param {{ current: { chart: Function }|null }} grafico  la ref del gráfico principal (MapaProChart)
 * @param {object} panel  de panelesDe(): { titulo, rango, guias, lineas, barras }
 * @param {number} margenDer  el margen derecho del gráfico principal
 */
export default function PanelIndicador({ grafico, panel, tiempos, margenDer = 70, alto = 140, alQuitar }) {
  const el = useRef(null);
  const inst = useRef(null);
  const cabecera = useRef(null);
  const aplicar = useRef(() => {});
  // copia el rango horizontal del gráfico principal (casilleros) a este panel
  aplicar.current = () => {
    const main = grafico?.current?.chart?.();
    const ch = inst.current;
    if (!main || !ch) return;
    try {
      const dz = main.getOption()?.dataZoom?.[0];
      if (dz && dz.startValue != null && dz.endValue != null) ch.dispatchAction({ type: 'dataZoom', startValue: dz.startValue, endValue: dz.endValue });
    } catch { /* el principal todavía no tiene opciones */ }
  };

  useEffect(() => {
    const ch = echarts.init(el.current, null, { renderer: 'canvas' });
    inst.current = ch;
    const ro = new ResizeObserver(() => ch.resize());
    ro.observe(el.current);
    return () => { ro.disconnect(); ch.dispose(); inst.current = null; };
  }, []);

  useEffect(() => {
    const ch = inst.current;
    if (!ch || !tiempos?.length) return;
    const n = panel.lineas[0]?.datos.length ?? 0;
    const relleno = (d) => (d.length < tiempos.length ? [...d, ...new Array(tiempos.length - d.length).fill(null)] : d);
    const series = [];
    if (panel.barras) {
      series.push({
        type: 'bar', silent: true, barMaxWidth: 10, z: 1,
        data: relleno(panel.barras.datos).map((v) => (v == null ? null : { value: v, itemStyle: { color: v >= 0 ? panel.barras.positivo : panel.barras.negativo } })),
      });
    }
    panel.lineas.forEach((l, i) => series.push({
      type: 'line', silent: true, symbol: 'none', z: 3, lineStyle: { color: l.color, width: 1.2 }, connectNulls: false,
      data: relleno(l.datos.map((v) => (Number.isFinite(v) ? v : null))),
      ...(i === 0 && panel.guias?.length ? { markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: '#3a4054', type: 'dashed', width: 1 }, data: panel.guias.map((g) => ({ yAxis: g })) } } : {}),
    }));
    ch.setOption({
      animation: false, backgroundColor: 'transparent',
      grid: { left: 0, right: margenDer, top: 4, bottom: 4, containLabel: false },
      xAxis: { type: 'category', data: tiempos.map(String), boundaryGap: true, axisLabel: { show: false }, axisTick: { show: false }, axisLine: { show: false }, splitLine: { show: false } },
      yAxis: {
        type: 'value', position: 'right', scale: true, ...(panel.rango ? { min: panel.rango[0], max: panel.rango[1] } : {}),
        axisLabel: { color: TEXTO, fontSize: 10, showMinLabel: false, showMaxLabel: false, formatter: (v) => fmt(v) },
        splitLine: { show: true, lineStyle: { color: '#1b1f2a' } }, axisLine: { show: false }, axisTick: { show: false }, splitNumber: 3,
      },
      dataZoom: [{ type: 'inside', xAxisIndex: 0, filterMode: 'none', disabled: true }],   // sólo para poder fijar el rango; el usuario no lo mueve acá
      series,
    }, true);
    aplicar.current();

    // el último valor de cada línea, en la cabecera
    if (cabecera.current) {
      cabecera.current.innerHTML = '';
      for (const l of panel.lineas) {
        const u = [...l.datos].reverse().find((v) => v != null && Number.isFinite(v));
        const s = document.createElement('span');
        s.style.color = l.color;
        s.textContent = fmt(u);
        cabecera.current.appendChild(s);
      }
    }
    void n;
  }, [panel, tiempos, margenDer]);

  // seguir el zoom/arrastre horizontal del gráfico principal
  useEffect(() => {
    let off = () => {};
    let ytm;
    const conectar = () => {
      const main = grafico?.current?.chart?.();
      const ch = inst.current;
      if (!main || !ch) { ytm = setTimeout(conectar, 250); return; }
      void ch;
      const sync = () => aplicar.current();
      main.on('datazoom', sync);
      main.on('finished', sync);
      sync();
      off = () => { try { main.off('datazoom', sync); main.off('finished', sync); } catch { /* ya liberado */ } };
    };
    conectar();
    return () => { clearTimeout(ytm); off(); };
  }, [grafico, panel.id, tiempos]);

  return (
    <div className="relative mt-1 overflow-hidden rounded border border-[#272b38] bg-[#0b0d11]" style={{ height: alto }} data-testid={`mapa-pro-panel-${panel.tipo}`}>
      <div className="pointer-events-none absolute left-2 top-1 z-[2] flex items-baseline gap-2 text-[11px] text-slate-400">
        <span>{panel.titulo}</span><span ref={cabecera} className="flex gap-2" />
      </div>
      {alQuitar && <button type="button" onClick={alQuitar} className="absolute right-[78px] top-1 z-[3] text-[11px] text-slate-600 hover:text-red-400" title="quitar este indicador" aria-label="quitar indicador">✕</button>}
      <div ref={el} className="h-full w-full" />
    </div>
  );
}
