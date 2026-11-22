/**
 * El reparto del margen derecho del gráfico, en un solo lugar.
 *
 * EL CARRIL ES EXCLUSIVO DEL PERFIL
 * ---------------------------------
 * Ninguna capa del mapa dibuja dentro del carril. El perfil va opaco sobre
 * fondo oscuro.
 *
 * SE PROBÓ LO CONTRARIO Y SE VOLVIÓ. Durante una iteración el mapa por
 * eventos llegaba hasta el eje y el perfil se dibujaba encima con alfa
 * 0,45, que es lo que hace Trading Different. Se ven las dos capas, sí,
 * pero el violeta del perfil sobre una celda amarilla da beige y sobre una
 * roja da rosa sucio, y las dos lecturas se arruinan: no se sabe si una
 * barra es grande o si abajo hay una pared. Probado en vivo en cuatro
 * símbolos.
 *
 * El alfa funciona cuando la capa de abajo es tranquila. La rampa del
 * heatmap no lo es — tiene amarillo y rojo saturados por diseño, porque
 * son las zonas que hay que ver desde lejos.
 *
 * EL REPARTO
 * ----------
 *     [ velas ][ extensión ][ sep ][  carril del perfil  ]
 *                                        ^ pegado al eje de precios
 *
 * La extensión del mapa por eventos es más corta que la de cohortes: ver
 * COLUMNAS_EXTENSION_EVENTOS.
 *
 * El carril se mide en PÍXELES y la extensión en COLUMNAS. Esa asimetría es
 * deliberada:
 *
 *   - El perfil es una barra cuyo largo representa un volumen. Su escala
 *     tiene que ser estable mientras se hace zoom, o la misma cantidad de
 *     liquidez se vería más grande o más chica según el zoom.
 *
 *   - La extensión representa "hacia dónde sigue este pool en el tiempo".
 *     Es una magnitud temporal, así que se mide en celdas del timeframe
 *     activo: 6 columnas son 30 minutos en 5m y un día en 4h, y en los dos
 *     casos quieren decir "las próximas 6 velas".
 */

/** Columnas que se proyecta un pool después de la última vela. */
export const COLUMNAS_EXTENSION = 6;

/**
 * Lo mismo para el mapa por eventos: 3.
 *
 * Más corto que el de cohortes porque la proyección de un pool vivo no es
 * un dato, es una ayuda visual —"esto sigue acá"— y seis columnas de
 * bloque sólido pegadas al carril competían con el perfil, que es el que
 * contesta esa misma pregunta con más precisión.
 */
export const COLUMNAS_EXTENSION_EVENTOS = 3;

/** Separación entre el fin de la extensión y el carril del perfil. */
export const COLUMNAS_SEPARACION = 2;

/**
 * Ancho del carril del perfil, en PÍXELES.
 *
 * Fijo y no un porcentaje del ancho. El largo de una barra representa un
 * volumen: si el carril se encoge al achicar el panel, la misma cantidad de
 * liquidez se dibuja más corta y la lectura cambia sin que cambie el dato.
 *
 * 190 px son el ~15% de los 1.290 px que mide el panel del gráfico en una
 * pantalla de 1920, que es donde se calibró contra Trading Different.
 */
export const PERFIL_PX = 190;

/** Ancho mínimo del carril, en px, para que las barras sean legibles. */
const PERFIL_MIN_PX = 48;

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
  // En un panel muy angosto —mobile en vertical— 190 px fijos se comerían
  // medio gráfico. Ahí se cede: el carril nunca pasa de un cuarto del
  // ancho, con un piso de 48 px para que las barras se sigan leyendo.
  const ancho = Math.max(PERFIL_MIN_PX, Math.min(PERFIL_PX, width * 0.25));
  return { inicio: width - ancho, ancho };
}

/**
 * La x hasta donde puede dibujar cualquier capa que no sea el perfil.
 *
 * Es el contrato entre las capas. Una sola función, llamada desde las tres
 * primitivas, en vez de la misma resta repetida en tres archivos que
 * después se desincronizan.
 */
export function limiteDibujo(width) {
  return carrilPerfil(width).inicio;
}

/**
 * La x hasta donde llega el mapa POR EVENTOS: hasta el eje de precios.
 *
 * Desde 2026-11-22 el perfil de eventos es una capa superpuesta (ver
 * perfilEventos.js): sin fondo de carril, con barras opacas. El mapa pasa por
 * debajo y se ve entre barra y barra. Las demás capas (burbujas, estructura,
 * dibujos y el mapa de cohortes) siguen cortando en `limiteDibujo`.
 */
export function limiteMapa(width) {
  return width;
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
  limite: limiteFijo = null,
} = {}) {
  const limite = limiteFijo === null ? limiteDibujo(width) : limiteFijo;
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
