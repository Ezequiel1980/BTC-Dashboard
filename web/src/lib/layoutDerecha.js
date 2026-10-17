/**
 * El reparto del margen derecho del gráfico, en un solo lugar.
 *
 * EL PROBLEMA QUE RESUELVE
 * ------------------------
 * Había dos capas dibujando sobre el mismo espacio sin saberlo. El heatmap
 * proyectaba la liquidez viva desde la última vela hasta `mediaSize.width`
 * —el borde derecho— y el perfil dibujaba sus barras desde ese mismo borde
 * hacia adentro. El resultado: las extensiones de los pools tapaban el
 * perfil, que es justo el dato que uno va a mirar ahí.
 *
 * No era un bug de ninguna de las dos: cada una usaba todo el ancho porque
 * nadie le había dicho cuál era su parte. Esto se lo dice.
 *
 * EL REPARTO
 * ----------
 *     [ velas ][ extensión: N cols ][ sep ][  carril del perfil  ]
 *                                                  ^ pegado al eje de precios
 *
 * El carril se mide en PORCENTAJE del ancho y la extensión en COLUMNAS. Esa
 * asimetría es deliberada:
 *
 *   - El perfil es una barra cuyo largo representa un volumen. Su escala
 *     tiene que ser estable mientras se hace zoom, o la misma cantidad de
 *     liquidez se vería más grande o más chica según el zoom. Un porcentaje
 *     del ancho hace eso.
 *
 *   - La extensión representa "hacia dónde sigue este pool en el tiempo".
 *     Es una magnitud temporal, así que se mide en celdas del timeframe
 *     activo: 6 columnas son 30 minutos en 5m y un día en 4h, y en los dos
 *     casos quieren decir "las próximas 6 velas".
 *
 * NADIE DIBUJA EN EL CARRIL DEL OTRO
 * ----------------------------------
 * `limiteDibujo()` devuelve la x máxima para cualquier capa que no sea el
 * perfil. Las dos primitivas la respetan, así que la invariante se cumple en
 * cualquier zoom y a cualquier ancho — incluso si el usuario hace zoom hasta
 * que seis columnas serían más anchas que el espacio disponible, en cuyo caso
 * la extensión se recorta y el carril queda intacto.
 */

/** Columnas que se proyecta un pool después de la última vela. */
export const COLUMNAS_EXTENSION = 6;

/** Separación entre el fin de la extensión y el carril del perfil. */
export const COLUMNAS_SEPARACION = 2;

/**
 * Parte del ancho que ocupa el carril del perfil.
 *
 * 15%: la barra más larga se lee sin esfuerzo y todavía queda la mayor
 * parte del panel para el mapa. Estuvo en 13%, pero con el perfil por
 * eventos —barras apiladas por tier MÁS las dos curvas acumuladas sobre el
 * mismo carril— quedaba apretado.
 */
export const PERFIL_RATIO = 0.15;

/** Ancho mínimo del carril, en px, para que las barras sean legibles. */
const PERFIL_MIN_PX = 48;

/**
 * Ancho máximo del carril. En un monitor ancho, 13% son 250px de barras: más
 * de lo que hace falta y menos mapa del que se podría ver.
 */
const PERFIL_MAX_PX = 180;

/** Largo del degradado con el que termina la extensión. */
export const FADE_PX = 10;


/**
 * El carril del perfil: dónde empieza y cuánto mide.
 *
 * Siempre pegado al borde derecho, que es donde está el eje de precios: el
 * perfil se lee contra la escala, así que separarlo del eje obligaría a
 * seguir una línea imaginaria con la vista.
 */
export function carrilPerfil(width) {
  const ancho = Math.max(
    PERFIL_MIN_PX,
    Math.min(PERFIL_MAX_PX, width * PERFIL_RATIO),
  );
  // En un panel muy angosto —mobile en vertical— el mínimo de 48px podría
  // comerse medio gráfico. Ahí se cede: el carril nunca pasa de un cuarto.
  const anchoFinal = Math.min(ancho, width * 0.25);
  return { inicio: width - anchoFinal, ancho: anchoFinal };
}

/**
 * La x hasta donde puede dibujar cualquier capa que NO sea el perfil.
 *
 * Es el contrato entre las capas. Una sola función, llamada desde las dos
 * primitivas, en vez de la misma resta repetida en dos archivos que después
 * se desincronizan.
 */
export function limiteDibujo(width) {
  return carrilPerfil(width).inicio;
}

/**
 * La zona de extensión de los pools: desde la última vela, N columnas.
 *
 * Se recorta contra el carril del perfil menos la separación. Devuelve
 * `ancho: 0` cuando no queda espacio, y quien llama no dibuja nada — que es
 * mejor que dibujar una extensión de 2px que parece un artefacto.
 */
export function zonaExtension(width, xUltimaVela, barSpacing, {
  columnas = COLUMNAS_EXTENSION,
  separacion = COLUMNAS_SEPARACION,
} = {}) {
  const limite = limiteDibujo(width);
  const paso = Number.isFinite(barSpacing) && barSpacing > 0 ? barSpacing : 6;

  const desde = xUltimaVela;
  const deseado = desde + columnas * paso;
  const maximo = limite - separacion * paso;
  const hasta = Math.min(deseado, maximo);
  const ancho = hasta - desde;

  return {
    desde,
    hasta,
    ancho: ancho > 2 ? ancho : 0,
    // True si la extensión se cortó por falta de espacio y no porque se
    // terminaron las columnas. Sirve para decidir si el fade va o no: una
    // extensión completa termina con fade, una recortada ya está lejos del
    // carril y no hace falta.
    recortada: deseado > maximo,
    limite,
  };
}

/**
 * Cuántas columnas de margen derecho pedirle al gráfico.
 *
 * Con esto el carril queda justo después de la extensión más la separación,
 * sin un hueco vacío en el medio. Se aplica al cargar datos y al cambiar de
 * timeframe; durante el zoom no se recalcula a propósito —cambiar el offset
 * mueve el rango visible y eso volvería a disparar el zoom, en un lazo— y no
 * hace falta, porque el carril se respeta igual: lo único que cambia es el
 * tamaño del hueco.
 */
export function offsetDerechoSugerido(width, barSpacing) {
  const paso = Number.isFinite(barSpacing) && barSpacing > 0 ? barSpacing : 6;
  const { ancho } = carrilPerfil(width);
  return Math.ceil(
    COLUMNAS_EXTENSION + COLUMNAS_SEPARACION + ancho / paso,
  );
}
