/**
 * El reparto del margen derecho del gráfico, en un solo lugar.
 *
 * DOS CONTRATOS, PORQUE HAY DOS PERFILES
 * --------------------------------------
 * El carril de la derecha lo usan dos perfiles distintos, y no dibujan
 * igual:
 *
 *   EVENTOS   `perfilEventos.js`. Barras con alfa 0,45 ENCIMA del mapa. El
 *             mapa llega hasta el eje de precios y se ve detrás de las
 *             barras. Es lo que hace Trading Different.
 *
 *   COHORTES  `profilePrimitive.js`. Barras OPACAS. Si el mapa llegara
 *             hasta el eje, el perfil lo taparía y el carril volvería a ser
 *             un rectángulo ciego.
 *
 * Por eso hay dos límites y no uno. Tener uno solo obligaría a elegir entre
 * dejar el 15% derecho del modelo por eventos sin mapa —justo el tramo
 * pegado al precio de ahora, el que uno mira— o tapar el mapa de cohortes
 * con su propio perfil. Son dos capas con dos reglas, y una función por
 * regla dice eso mejor que un parámetro booleano en la llamada.
 *
 *   `limiteDibujo()`          la x máxima de una capa que NO puede invadir
 *                             el carril. La usa el mapa de cohortes.
 *
 *   `limiteDibujoCompartido()` el ancho completo. La usan el mapa por
 *                             eventos y sus burbujas, porque encima suyo
 *                             el perfil es translúcido.
 *
 * EL REPARTO
 * ----------
 *     cohortes  [ velas ][ ext ][ sep ][  carril exclusivo  ]
 *     eventos   [ velas ][ ext ][        hasta el eje       ]
 *                              [  carril del perfil, encima  ]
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
 * La x hasta donde puede dibujar una capa que NO puede invadir el carril.
 *
 * Es el contrato del modelo de COHORTES, cuyo perfil es opaco. Ver el
 * comentario de cabecera.
 */
export function limiteDibujo(width) {
  return carrilPerfil(width).inicio;
}

/**
 * La x hasta donde puede dibujar una capa sobre la que el perfil se dibuja
 * con alfa: el ancho completo, hasta el eje de precios.
 *
 * Es el contrato del modelo por EVENTOS. Es una función y no la constante
 * `width` para que el lugar donde vive la decisión siga siendo este
 * archivo: si mañana el perfil por eventos necesita un margen propio, se
 * cambia acá y no en dos primitivas.
 */
export function limiteDibujoCompartido(width) {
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
  // `limiteDibujoCompartido` para el modelo por eventos, que llega hasta el
  // eje; el default es el carril exclusivo de cohortes.
  limiteFn = limiteDibujo,
  // `true` ignora `columnas` y proyecta hasta el límite.
  //
  // Es lo que hace el modelo por eventos. Seis columnas son una proyección
  // CORTA —24 px en 5m— y con el carril ya no reservado dejaban un hueco de
  // fondo entre el fin de la extensión y el eje de precios: el mapa seguía
  // sin llegar, sólo que ahora el hueco estaba vacío en vez de ocupado por
  // el perfil. Un pool vivo sigue vivo hasta el borde del panel, así que
  // proyectarlo hasta ahí no inventa nada.
  hastaElLimite = false,
} = {}) {
  const limite = limiteFn(width);
  const paso = Number.isFinite(barSpacing) && barSpacing > 0 ? barSpacing : 6;

  const desde = xUltimaVela;
  const deseado = hastaElLimite ? Infinity : desde + columnas * paso;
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
