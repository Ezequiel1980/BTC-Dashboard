# Radar RHC — Fase 0: Discovery

Fecha: 2026-09-08. Todo lo marcado **✅ verificado en vivo** salió de una llamada
real (RPC directo o API oficial) hecha durante esta sesión, no de memoria ni de
un resumen de búsqueda sin contrastar. Lo marcado **⚠️ de fuente secundaria**
salió de documentación de terceros (Bitquery, artículos) y se cruzó cuando fue
posible, pero no tiene una llamada propia que lo confirme. Lo marcado
**❌ no encontrado** es exactamente lo que el prompt pide reportar como
faltante en vez de inventar.

---

## 1. Chain ID y RPC

✅ **Verificado en vivo**, dos llamadas JSON-RPC reales contra el endpoint
público:

```
POST https://rpc.mainnet.chain.robinhood.com
eth_chainId      -> 0x1237  (4663 decimal — coincide con lo documentado)
eth_blockNumber  -> 0x3721292 (~57.8M, consistente con mainnet desde el
                     2026-07-01 a ~100ms/bloque)
```

**Latencia observada**: 5 llamadas secuenciales, 288–495 ms cada una, sin
patrón de degradación. **Rate limit**: no se encontró un techo en 5 llamadas
seguidas — no se insistió más para no golpear la infra pública de un tercero
sin necesidad. Las cadencias que pide el spec (polling cada 5-15 min) están
muy por debajo de cualquier límite plausible; si en producción aparecen 429,
hace falta backoff exponencial de todos modos (ya está en el requisito de
Fase 1).

**Testnet**: chain ID 46630, RPC no probado (no hace falta para producción).

**Nota de arquitectura, no de la chain en sí**: Robinhood Chain es un rollup
Arbitrum Orbit que liquida en Ethereum, ETH como gas, bloques de ~100ms. Eso
significa MUCHOS bloques por ventana de polling — a 5 min de cadencia son
~3000 bloques por ciclo de descubrimiento. `eth_getLogs` acepta rangos de
bloques, no de tiempo, así que hay que trackear el último bloque procesado en
bloques, no en timestamps (ya contemplado en el requisito de persistencia de
Fase 1).

## 2. Explorer / API de indexado

✅ **Blockscout** en `https://robinhoodchain.blockscout.com` — confirmado
como el explorer del proyecto (título de la página lo confirma). Blockscout
expone típicamente una API REST compatible con Etherscan
(`/api?module=logs&action=getLogs...`) además de una API v2 propia
(`/api/v2/...`); no se confirmó el detalle exacto de límites del tier
gratuito en esta pasada — recomendación: usar RPC directo (`eth_getLogs`) como
pide el spec y tratar a Blockscout sólo como herramienta de verificación
manual, no como dependencia del pipeline.

⚠️ También existe **Robinscan** (`robinscan.io`), mencionado como explorer
alternativo de Robinhood Chain. No se investigó en profundidad — Blockscout
alcanza para verificación manual.

⚠️ **Bitquery** ofrece una API GraphQL con datos YA decodificados para varios
launchpads de esta chain (`docs.bitquery.io/docs/blockchain/robinhood/`),
incluyendo Pons y Flap.sh con sus factories y eventos ya identificados — es
justamente de ahí que salieron las direcciones que después verifiqué en vivo
más abajo. **Pero Bitquery requiere token pago fuera de su IDE** ("planes
desde $49/mes"), así que no puede ser una dependencia del pipeline (el spec
pide cero dependencias pagas en esta iteración). Se usó sólo como **fuente de
lectura para encontrar candidatos a verificar**, nunca como fuente de verdad
en sí misma — cada dirección que vino de ahí se confirmó por separado contra
el RPC real (ver secciones 3-4).

## 3. Factory contracts de los launchpads

| Launchpad | Factory/router | Verificación |
|---|---|---|
| **Pons** | Factory `0x7ed598bcef8bd9edd8c97a195c6d13f40801ec7e`, router `0xe33e9e479df8802cb0866d5d05258bec4cf62948` | ✅ **Verificado en vivo, doble**: bytecode real en el RPC (`eth_getCode`, no vacío) Y `eth_getLogs` sobre el factory con el topic del evento (sección 4) devolvió lanzamientos reales — uno de ellos pareado contra NVDA, y la dirección de NVDA en el log coincide EXACTO con la que devuelve la API oficial de Robinhood (sección 5). Esto cruza factory + evento + stock token los tres a la vez. |
| **Flap.sh** | Router proxy `0x26605f322f7ff986f381bb9a6e3f5dab0beaeb09`; implementaciones `0x78eb178d94739b8adf199543924e47e9547c4924` y `0x549574ddf0d72928f2041c17daab2097dd46d815` | ✅ Bytecode real verificado en las tres (`eth_getCode`). ⚠️ El evento `TokenCreated` está documentado por Bitquery pero **no se verificó su firma exacta con una llamada propia** (sí se hizo para Pons) — hacerlo es lo primero de Fase 1. |
| **pools.trade** (Uniswap Launchpad, no estaba en la lista original) | `0x000000e200088d55c39a11f609e5f667729ad49b` | ✅ Bytecode verificado. Se menciona como candidato extra: usa pools Uniswap v4 sin curva de bonding desde el bloque 1, arquitectura distinta a Pons/Flap. |
| **Long.xyz (LongX)** | — | ❌ **No encontrado.** Es real y opera en esta chain (confirmado por múltiples fuentes: MEXC, Gate, TheMerkle, un post de X con detalle técnico de RobinHub), y su sitio de creación (`app.longxyz.com/create`) sólo devuelve una SPA vacía server-side (nada de contrato visible sin ejecutar el JS del cliente). Ni Bitquery ni una búsqueda dirigida dieron una dirección de factory verificable. **Esto bloquea la ingesta de Long.xyz hasta encontrarla** — opciones para la próxima pasada: inspeccionar el bundle JS de la SPA en un browser real, o pedirle la dirección directo a alguien del equipo/Discord de Long.xyz. |
| **Bankr** | — | ⚠️ **Arquitectura distinta a lo asumido en el spec.** La documentación oficial (`docs.bankr.bot/token-launching/overview/`) dice que los lanzamientos van directo a pools de **Uniswap V4**, no a través de un factory propio de Bankr. Esto significa que "escuchar al factory de Bankr" como concepto puede no aplicar — lo que hay que escuchar es el `PoolManager` de Uniswap v4 en esta chain, filtrando pools donde uno de los dos tokens sea un Stock Token conocido. Encontré una dirección `0x6C5fFE2482bc1055428c2a5C2c84dB2de6949bA3` etiquetada como "RobinHood Bank contract" desplegada por la cuenta de Bankr, pero no confirmé que sea el punto de entrada correcto para detectar lanzamientos — falta verificar contra un lanzamiento real de Bankr, igual que se hizo con Pons. |

**Launchpads reales adicionales, no pedidos en el spec, que aparecieron en la
research** (mencionarlos por si conviene ampliar el alcance más adelante, no
se tocan ahora): **PAIR** (`pair.fund`, permite parear contra una canasta de
hasta 5 Stock Tokens en un solo pool — arquitectura distinta a "un quote
asset por token"), `trench.today`, `Bags.fm`, `hood.fun`, `Virtuals`,
`Clanker`, `NOXA Fun`.

## 4. ABI / firma del evento de creación

✅ **Pons — verificado en vivo, con logs reales**:

```solidity
event TokenLaunched(
    address indexed token,
    address indexed curve,
    address indexed deployer,
    address pairToken,
    uint256 launchConfigId,
    uint256 graduationThreshold
);
```

topic0: `0x8d4aad4953d0ca700d468f3753aa14432d1b35b43ec6409f051fb6aa43a89607`

Confirmado corriendo `eth_getLogs` sobre el factory de Pons con ese topic0 en
un rango de ~100k bloques recientes: devolvió lanzamientos reales, y el campo
`pairToken` de uno de ellos decodifica exactamente a
`0xd0601CE157Db5bdC3162BbaC2a2C8aF5320D9EEC`, que es la dirección oficial de
NVDA (ver sección 5) — o sea que el evento, el orden de sus parámetros, y el
hecho de que Pons efectivamente parea contra Stock Tokens reales quedaron
confirmados de una sola vez, no por separado.

Después de graduar, Pons migra a Uniswap v4 con un hook propio ("Pons meme
hook", `0xe5e702641ea86f4ae6cc3cdaed2b886f976be044` según Bitquery — no
verificado en vivo todavía) con liquidez permanentemente bloqueada y fee base
cero.

✅ **Flap.sh — verificado en vivo, mismo método que Pons**. La documentación
oficial (`docs.flap.sh/dev/launch-a-token`) da la firma completa:

```solidity
event TokenCreated(
    uint256 ts,
    address creator,
    uint256 nonce,
    address token,
    string name,
    string symbol,
    string meta
);
```

Se calculó el topic0 (`keccak256` de la firma canónica) de forma
independiente y se confirmó contra logs reales:

topic0: `0x504e7f360b2e5fe33cbaaae4c593bc55305328341bf79009e43e0e3b7f699603`

`eth_getLogs` con ese topic0 devolvió resultados reales en el **proxy**
(`0x26605f322f7ff986f381bb9a6e3f5dab0beaeb09`) y vacío en las dos
"implementaciones" — consistente con el patrón proxy/delegatecall (los
`emit` de la implementación quedan atribuidos a la dirección del proxy que
hizo la llamada). Ningún parámetro va indexado (un solo topic, todo en
`data`), así que no se pueden filtrar logs por `creator`/`token` en el nodo —
hay que traer el rango completo y filtrar en el collector.

**Rate limit, primer dato real**: en la ráfaga de verificación (3 llamadas
`eth_getLogs` seguidas, sin espera) la tercera devolvió `429 Too Many
Requests`. No es una cadencia realista para producción (acá se dispararon
sin ningún delay a propósito, para estresar), pero confirma que el backoff
exponencial que pide el spec para Fase 1 no es opcional — hace falta desde
el primer despliegue, no como manejo de un caso raro.

❌ **Long.xyz**: sin factory conocido, no hay evento que verificar todavía.

❌ **Bankr**: si el punto de entrada real es Uniswap v4 `PoolManager`, el
evento relevante sería `Initialize` del pool (`PoolManager.Initialize`,
estándar de Uniswap v4), no un evento propio de Bankr — pendiente de
confirmar contra un lanzamiento real de Bankr.

## 5. Stock Tokens (quote assets)

✅ **Verificado en vivo contra la API oficial y gratuita de Robinhood**
(sin API key, sin autenticación):

```
GET https://api.robinhood.com/rhj/assets
```

Devuelve 194 activos con símbolo, nombre, dirección de contrato **por
chain** (`deployments[].chainId`, `deployments[].contractAddress`),
decimales, e `ISIN`. Todos los que pedía el spec, confirmados:

| Symbol | Address (chain 4663) | Decimales |
|---|---|---|
| NVDA | `0xd0601CE157Db5bdC3162BbaC2a2C8aF5320D9EEC` | 18 |
| TSLA | `0x322F0929c4625eD5bAd873c95208D54E1c003b2d` | 18 |
| AAPL | `0xaF3D76f1834A1d425780943C99Ea8A608f8a93f9` | 18 |
| MU | `0xfF080c8ce2E5feadaCa0Da81314Ae59D232d4afD` | 18 |
| GOOGL | `0x2e0847E8910a9732eB3fb1bb4b70a580ADAD4FE3` | 18 |
| SPCX | `0x4a0E65A3EcceC6dBe60AE065F2e7bb85Fae35eEa` | 18 |
| SPY | `0x117cc2133c37B721F49dE2A7a74833232B3B4C0C` | 18 |
| PLTR | `0x894E1EC2D74FFE5AEF8Dc8A9e84686acCB964F2A` | 18 |

NVDA y AAPL además con bytecode confirmado directo por `eth_getCode`.

**Hallazgo importante para Fase 4 (scoring/valuación en USD), no pedido
explícitamente en el spec pero afecta el cálculo de `liquidity_quote`**: los
Stock Tokens implementan **ERC-8056 ("Scaled UI Amount Extension")** y traen
un campo `currentMultiplier` / `pendingMultiplier` en la respuesta de la API
(hoy en `1.0` para todos los que miré, pero existe para splits corporativos).
Si algún día un split cambia el multiplicador, el balance crudo del token
**no** es 1:1 con "cuántas acciones sintéticas representa" sin aplicar ese
multiplicador. Recomendación para Fase 1: guardar el multiplicador vigente
junto con cada snapshot, no asumir 1.0 para siempre. El precio en USD de cada
Stock Token se lee, según la documentación oficial, de un feed Chainlink
estándar (`AggregatorV3Interface`) — falta identificar la dirección concreta
de cada feed (pendiente, no bloqueante para Fase 1 porque el tracking
on-chain no necesita el precio en USD todavía, sólo las reservas nativas).

Esta misma API (`/rhj/assets`) sirve además como forma barata de **mantener
actualizada la lista de quote assets válidos** sin tener que hardcodear las
194 direcciones a mano — se puede pollear con baja frecuencia (ej. 1 vez por
día) y cachear.

## 6. DEX / router

✅ **Uniswap v3, verificado en vivo** (bytecode real vía `eth_getCode`):

| Contrato | Dirección |
|---|---|
| UniswapV3Factory | `0x1f7d7550b1b028f7571e69a784071f0205fd2efa` |
| SwapRouter02 | `0xcaf681a66d020601342297493863e78c959e5cb2` |
| NonfungiblePositionManager | `0x73991a25c818bf1f1128deaab1492d45638de0d3` (reportado por Uniswap docs, no verificado en vivo esta pasada) |
| QuoterV2 | `0x33e885ed0ec9bf04ecfb19341582aadcb4c8a9e7` (ídem) |

⚠️ **Importante**: Uniswap está en esta chain desde el día 1 como "partner
oficial", pero **varios launchpads (Pons, Bankr) gradúan a Uniswap v4, no v3**
— v4 usa un `PoolManager` singleton con hooks, arquitectura distinta a v3
(no hay un pool-por-par desplegado individualmente; hay que decodificar el
`poolId` y leer `slot0`/liquidity vía el `PoolManager` o un `StateView`
auxiliar). **No se confirmó la dirección del `PoolManager` v4 en esta chain
todavía** — es un bloqueante real para leer reservas de cualquier token que
haya graduado desde Pons o se haya lanzado directo en Bankr, y hay que
resolverlo antes de que la Fase 1 pueda leer liquidez de esos tokens
específicamente (los que se quedan en v3 o en la bonding curve nativa del
launchpad sí están cubiertos con lo ya verificado).

## 7. Heurística "1e18" de Long.xyz

⚠️ **Reportada de forma consistente por múltiples fuentes de terceros**
(MEXC, Gate, un post técnico de X/RobinHub), pero **no verificada en vivo**
porque no se encontró el factory de Long.xyz para cruzarla contra un
lanzamiento real (ver sección 3). Cita textual encontrada: *"genuine launches
[...] use token addresses ending in '1e18'"*. No se encontró un equivalente
documentado para Bankr, Pons ni Flap — para estos, la heurística de
legitimidad tiene que ser "¿la creó el factory verificado?" (que sí se puede
chequear on-chain: mirar quién desplegó el contrato / quién emitió el
evento), no un patrón de dirección.

---

## Resumen: qué está listo para Fase 1 y qué no

**Listo, verificado en vivo, se puede codear ya:**
- RPC + chain ID + estrategia de polling por rango de bloques (con el 429
  real observado, el backoff no es opcional desde el día 1)
- Pons: factory + evento + parámetros completos, cruzado contra un stock
  token real
- Flap: proxy + evento + parámetros completos, topic0 calculado y
  confirmado contra logs reales
- Stock Tokens: API oficial gratuita, sin key, con las 8 direcciones pedidas
  y las 194 en total
- Uniswap v3: factory/router para pools que se quedan ahí
- ERC-20 `Transfer` estándar (universal, no depende de ningún launchpad) para
  holders/tx/compradores únicos de CUALQUIER token, incluidos los de Pons y
  Flap, sin necesitar el ABI de la curva ni del pool

**Falta antes de poder cerrar Fase 0 al 100%** (no bloquea arrancar Fase 1,
según lo acordado):
1. Factory de Long.xyz — no encontrado, bloquea ese launchpad específico
2. Mecanismo real de detección de Bankr (¿de verdad es sólo Uniswap v4
   `PoolManager`, o tiene algo propio antes de eso?)
3. Dirección del `PoolManager` de Uniswap v4 en esta chain, y el ABI de la
   curva de bonding de Pons antes de graduar — bloquea leer `liquidity_quote`
   con precisión para tokens de Pons/Bankr. Holders/tx sí se pueden leer
   igual (ver Transfer arriba); lo que queda pendiente es específicamente la
   liquidez del pool.

**Decisión para el usuario, no técnica:** ¿arrancamos Fase 1 sólo con lo que
ya está 100% verificado (Pons + Stock Tokens + Uniswap v3), dejando Flap
como "verificar su evento primero" y Long.xyz/Bankr explícitamente
`is_verified_launch=false` / fuera de tracking hasta resolver los puntos 2-4,
o preferís que siga cazando esos cuatro puntos antes de escribir una sola
línea de `radar_rhc/`?
