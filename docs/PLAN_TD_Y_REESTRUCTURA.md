# Plan cruzado: rescatar lo mejor de TradingDifferent + reestructurar la plataforma (2026-11-21)

Salió de dos planificaciones de solo lectura (una sobre qué rescatar de TD, otra sobre cómo ordenar el repo) y de la evaluación en
`investigacion/td/evaluacion-plataforma.md` (material de TD, fuera del repo). Las afirmaciones de los planificadores salen de leer el código;
**ninguna comprobó la VM** y marcan como "(manual)" lo que deducen. Ningún paso de este plan toca el bot, el motor, las sombras ni Telegram.

## Reglas que valen para todo
- Bot, motor y sombras congelados hasta los veredictos (Fase 9: 2027-01-15; H72: 2027-02-01; Fase 11b: 2027-05-12; carry ≈ 2027-05-16).
- El modelo del mapa idéntico byte a byte (`qa/modelo_identico.py`): sólo se cambia la VISTA o se agregan módulos AL LADO.
- Telegram sólo del bot: ningún mensaje nuevo (los archivos nuevos se muestran en el panel, no se avisan).
- Lo predictivo, preregistrado y con las tres puertas de `validacion.py`; las ayudas visuales se rotulan "ayuda visual".
- De TD sólo la FORMA relativa dentro de un símbolo (sus valores son puntuaciones sin unidad); nada de copiar código ni algoritmo.
- Despliegue: verificar el CONTENIDO (no el 200). Un commit por fase, `git mv`, reversible con `git revert`.

## Orden recomendado (lo urgente primero)
**Primero lo que se pierde cada día** (no depende de decisiones):
1. **Fase 0 de medición (solo lectura, VM):** tamaños reales del mapa del ciclo y del largo (crudo y gz), `snapshots_pools`, base de fills, `crontab -l`, disco.
2. **Archivo diario del mapa largo** (`archivar_mapa_largo.py`, cron ~04:30 con flock, `~/liq-archivo/mapa_largo/<SYM>/AAAA-MM-DD.json.gz` + exponente del día). Hoy se pisa cada madrugada (03:40); es lo que haría falta para un replay 1D exacto. Hay permiso permanente para crons de archivado (backup del crontab, diff y aviso).

**Luego orden y valor sin riesgo:**
3. Higiene: `.gitignore` (`investigacion/td/`, cachés de la raíz), `pytest.ini` (`testpaths = tests`; hoy un `pytest` desde la raíz colecta `*_test.py` de estudios), `verificar.sh` (reemplaza la falta de CI) y línea base de tests.
4. Relevamiento de la VM (reestructura Fase 0): `crontab -l`, unidades, `sha256` de `*.py`/`*.sh` sin secretos -> `deploy/estado_vm/`, y comparador contra el repo. **Hallazgo clave del planificador:** muchos procesos de producción (`collector.py`, `binance_cliente.py`, `liq_listener.py`, `niveles_del_dia.py`, colectores on-chain, sombras de tendencia y carry) NO los sube `deploy.sh`; se copiaron a mano y nadie verifica que sigan iguales.
5. Calculadora de riesgo ligada al Journal (solo front; con n < 30 dice "todavía no se sabe"; rótulo "aritmética, no predicción").
6. Documentación: README único; archivar `QUICK_START.md`, `REACT_INTEGRATION.md`, `DEPLOY_TO_VM.md` y `cron_setup.sh` (**peligroso**: reinstala `collector.py` y `liq_heatmap.py` sin candado y en los minutos sincronizados que causaron el 418).
7. Archivar lo muerto en `archivo/` con README de motivos: `hyperliquid-monitor/`, `hyperliquid-paper-trader/`, `whales/`, `btc_cycle/index.html`, `informe/index.html` (confirmar antes con grep).

**Después, lo que da funciones de TD:**
8. Replay 1D en página nueva `/repeticion/` (primero `columnaCorte` en `eventosMapa.js` y `perfilEventos.js`, con valor por defecto idéntico y prueba de "no se filtra el futuro").
9. Perfil de Hyperliquid con posiciones reales (solo front, rotulado "muestra de N wallets"; los libros de carry separados).
10. Controles persistentes del mapa (guardar disposición, agrupamiento, aviso de "demasiados datos", liquidez mínima en USD), Mapa Simple con navegador de rango y exportar. **Necesitan OK (P1)**.
11. Contexto macro (liquidez neta de la Fed y COT por categoría, series históricas) en módulo aparte `contexto_macro.py`, sin tocar `classify_regime`; rotular "contexto sin validación predictiva".
12. Deploy modular (manifiesto + `subir()` con sha256 + `--plan` + crontab declarativo) y mover a la estructura objetivo, por fases (ver abajo).
13. Reconstrucción intradía "como estaba en t" (arnés del modelo, reloj congelado también en el render; costo 10-17 s y hasta 1,9 GB por símbolo e instante, con `MemoryMax`) y repetición 4h/1h. Mapa histórico de varios años por fecha.

## Hallazgos del código que mandan (TD)
- **El replay NO se puede hacer cortando el JSON actual del mapa del ciclo** (5m/15m/1h/4h): cada pool se pinta con su valor FINAL (incluye cierres de OI posteriores) y los pools cerrados se descartan. Sería una "vista retrospectiva, no usar para evaluar".
- **En 1D sí es viable**: el valor del día c usa solo los cierres hasta c. Salvedad: el exponente `f` se calibra una vez con el OI de hoy (por eso se archiva `f` por día).
- Las entradas del modelo (OI y long/short 5 min) no se pierden (Binance Vision desde 2020 + `oi_archivo.py`); por eso la reconstrucción intradía es posible.
- `snapshot_pools.py` está atado al preregistro H1: **no cambiar su cadencia**.
- `/api/hlwhale/positions` ya devuelve `liquidation_px`, `leverage` y `position_value_usd`: el perfil real de Hyperliquid no necesita backend nuevo.
- La liquidez neta de la Fed y el COT ya se calculan en `informe/collector.py`, pero solo el último dato.

## Estructura objetivo (recomendada: B, aplicada por etapas)
La raíz tiene 111 archivos trackeados: ~45 corren en la VM, ~40 son estudios cerrados, el resto herramientas, documentos viejos o datos.
- **B (recomendada):** el repo copia la estructura de la VM en `vm/<directorio>/` (plano, idéntico). En la VM no se mueve nada; el criterio de aceptación de toda fase que toque producción es **sha256 idéntico en la VM**.
- C (raíz plana limpia) equivale a las fases 0-5 de B: la elección entre B y C puede esperar hasta la fase 6. A (paquete Python propio) descartada por ahora: choca con el congelamiento.

```
liquidation-pools/
├── README.md  pytest.ini  verificar.sh  requirements/ (vm.txt pineado con pip freeze de la VM, investigacion.txt, qa.txt)
├── vm/ liq-collector/ (+ signals/ execution/ qa/), home/, informe-collector/, btc-cycle-collector/
├── servicios/ hyperliquid-whale-tracker/  trading-journal/        (docker, despliegue manual)
├── web/ (nuevas funciones del mapa en web/src/features/mapa/)
├── deploy/ (manifiesto, crontab.vm declarativo, nginx, logrotate, estado_vm/)
├── qa/  tests/ (+ tests/investigacion/)  docs/  archivo/
└── investigacion/ estudios/faseNN_*/ (código + resultado + VEREDICTO.md), herramientas/, td/ (IGNORADO)
```
Archivadores nuevos de TD: `vm/liq-collector/*_archivo.py` con su línea en `deploy/crontab.vm`; macro/CME en `vm/informe-collector/` o `vm/macro-collector/`.

## Fases de la reestructura (de menor a mayor riesgo)
0. Relevamiento de la VM (solo lectura). 1. Higiene (`.gitignore`, `pytest.ini`, `verificar.sh`). 2. Documentación. 3. Archivo de lo muerto.
4. Deploy guiado por manifiesto (4a mismo conjunto que hoy; 4b sumar lo "manual" en modo `--plan` hasta diff vacío; 4c crontab declarativo, solo si la salida es idéntica a `crontab -l`).
5. Archivar estudios cerrados que producción no importa (no se mueven `tendencia_estudio`, `transversal_estudio`, `starter_somosbulls_test`, `gestion_salidas_test`, `mae_estudio`: los usan las sombras).
6. Producción no congelada a `vm/` (6a colectores y `binance_cliente.py` junto a `signals/` y `execution/`; 6b modelo del mapa, aceptado solo si `qa/modelo_identico.py comparar` da idéntico con control negativo).
7. Bot y sombras: **quietos hasta los veredictos** (mover no cambia reglas, pero `deploy.sh` corre su pytest en la VM, varios escriben en `Path(__file__).parent/"investigacion"` y los candados de cron se nombran por el script).

Acoplamientos peligrosos señalados: `gestion_salidas_test.py` es biblioteca de producción pese al nombre; `otros_bots.py` carga cinco sombras dentro de funciones (falla en el cron, no al importar); `cron_flock.nombre()` arma el candado desde el nombre del script; hay tres `collector.py`, dos paquetes `app` y dos `test_db.py` (los subproyectos se prueban en procesos separados).

## NO hacer
TrenDiff y su "70% de efectividad" (sin datos; nuestras señales parecidas no superaron al azar); gráfico de 1 segundo y "indicador de bots" (`@aggTrade` mudo, IP compartida con Binance); costo de minado; la API de TD y cualquier extracción de sus datos; copiar su gráfico o su algoritmo; comparar magnitudes contra TD; replay intradía cortando el JSON actual; cambiar la cadencia de `snapshot_pools.py`; etiquetas de "régimen" al estilo TD sin `validacion.py`; avisos nuevos por Telegram; tocar el bot, el motor, las sombras, `liq_pools_eventos.py` o `mapa_largo_generar.py`.

## Decisiones pendientes de Ezequiel
**TD:** P1 ¿cambios de vista en `LiquidationChart.jsx` y `MapaSimple.jsx` (con lo de hoy por defecto) o todo en páginas aparte? · P2 ¿replay en `/repeticion/` (recomendado) o dentro del mapa? · P3 ¿ampliar el muestreo de posiciones de Hyperliquid (solo posiciones, sin alertas ni ranking)? ¿cuántas wallets y cada cuánto? · P4 ¿archivar liquidaciones reales si OKX o Bybit las entregan desde la VM (proceso nuevo de larga duración)? · P5 ¿archivo horario del mapa del ciclo (BTC y ETH, 60 días) como set de validación? · P6 ¿retención de `rhwt_fills` (2,25 GB)? Antes verificar qué historia usa `ranking.py`.
**Reestructura:** 1 ¿estructura B, C o A? · 2 ¿mover bot y sombras en el repo antes de los veredictos (la VM idéntica por sha) o esperar a ≈ 2027-05-16? · 3 sin trackear: `mapa_largo_validar.py`, `investigacion/mapa_largo_validar_*.json`, `investigacion/liq_eventos_mapa_BTCUSDTLARGO.json`, `web/dev-data/{velas-BTCUSDT-1d,liq-eventos-BTCUSDTLARGO}.json`: ¿se commitean o se ignoran? · 4 ¿dejar de trackear lo grande regenerable (`docs/snapshots`, `qa/capturas`) sin reescribir historia? · 5 ¿`qa/capturas/td-*.png` son de TD? (no verificado) · 6 ¿renombrar los `*_test.py` de estudios a `*_estudio.py` al archivarlos, o mantener nombres por las citas? · 7 ¿pinear dependencias con el `pip freeze` de la VM? · 8 ¿el deploy pasa a manejar TODOS los crons que no son del bot? · 9 `alertas_niveles.py` (Telegram apagado): ¿archivar o dejar dormido?

## Riesgo global
Principal: que la VM no coincida con el repo y un deploy con manifiesto pise un arreglo que solo existe en la VM. Lo evitan la Fase 0 y `--plan`. Otros: pytest que colecta menos tests sin avisar (comparar el conteo antes y después de cada fase), rutas relativas al propio archivo que empiezan a escribir resultados en otro lado (`git status` tras los tests), cargas dentro de funciones que fallan recién en el cron (healthcheck y antigüedad de los JSON), nombres de candado que cambian (diff de `crontab -l`), CRLF (`.gitattributes` y `subir()`), y el modelo del mapa (`qa/modelo_identico.py`).
