"""
El contrato de una señal.

Una sola estructura para todos los setups, presentes y futuros. La razón es
práctica: el motor de ejecución, el scorecard y el panel no deberían saber de
qué setup vino una señal para poder tratarla. Si cada setup define su propia
forma, cada consumidor termina con un `if setup == "A"` adentro.

TODO lo que hace falta para ejecutar y para auditar después está acá. En
particular `rechazos`, que es la lista de reglas que la señal NO pasó: una
señal rechazada se guarda igual, con el motivo. Sin eso no hay forma de
contestar "¿por qué no entró en esta vela?", que es la pregunta que uno se
hace justo cuando el precio se fue sin uno.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Dict, List, Optional

# Tipos de entrada que el plan permite. Las dos son colocables de antemano:
# ninguna necesita estar mirando la pantalla para ejecutarse.
#
#   limit  entrada MEJOR que el precio actual (comprar más abajo, vender más
#          arriba). Es la del Setup A: se espera a que el precio venga.
#   stop   entrada PEOR que el precio actual, se activa al romper. Es la del
#          Setup B: se entra cuando el movimiento confirma.
TIPOS_ENTRADA = ("limit", "stop")


@dataclass
class Signal:
    """Una señal, lista para ejecutar o para archivar con su motivo de rechazo."""

    symbol: str
    setup: str
    side: str                      # 'long' | 'short'
    entry: float
    entry_type: str                # 'limit' | 'stop'
    stop: float
    targets: List[float]           # al menos uno; el primero es el T1 del R:R
    rr: float                      # R:R al T1
    model_version: Optional[str] = None
    ts: str = field(default_factory=lambda: datetime.now(timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%SZ"))

    # Qué respalda la señal más allá del setup: pared del book, consenso de
    # ballenas, divergence score alineado. No son condiciones duras — suman
    # confianza y se guardan para poder preguntar después si sirvieron.
    confluences: List[str] = field(default_factory=list)

    # Todo lo demás: régimen, basis, niveles de origen, precios de los dos
    # exchanges. Va suelto a propósito; el contrato fija lo que se necesita
    # para EJECUTAR, y el contexto crece sin romper a nadie.
    context: Dict = field(default_factory=dict)

    # Reglas que no pasó. Vacío = la señal es válida.
    rechazos: List[str] = field(default_factory=list)

    @property
    def valida(self) -> bool:
        return not self.rechazos

    @property
    def riesgo(self) -> float:
        """Distancia al stop, en precio. Es 1R."""
        return abs(self.entry - self.stop)

    @property
    def riesgo_pct(self) -> float:
        return abs(self.entry - self.stop) / self.entry if self.entry else 0.0

    def rechazar(self, motivo: str) -> "Signal":
        """Marca la señal como rechazada SIN descartarla.

        Se devuelve a sí misma para poder encadenar, y la señal sigue
        existiendo con su motivo: el log de decisiones necesita las que no
        entraron tanto como las que sí.
        """
        if motivo not in self.rechazos:
            self.rechazos.append(motivo)
        return self

    def to_dict(self) -> Dict:
        d = asdict(self)
        d["valida"] = self.valida
        d["riesgo_pct"] = round(self.riesgo_pct, 5)
        return d

    def resumen(self) -> str:
        """Una línea legible, para el log y para Telegram."""
        estado = "OK" if self.valida else f"RECHAZADA ({'; '.join(self.rechazos)})"
        return (
            f"{self.symbol} {self.setup} {self.side} "
            f"entrada {self.entry} ({self.entry_type}) "
            f"stop {self.stop} T1 {self.targets[0] if self.targets else '-'} "
            f"R:R {self.rr:.2f} — {estado}"
        )


def calcular_rr(entry: float, stop: float, target: float) -> Optional[float]:
    """
    R:R de una operación. None si los datos no forman una operación válida.

    Devuelve None —y no un número feo— cuando el stop y el target quedan del
    mismo lado de la entrada: eso no es un R:R malo, es una señal mal armada,
    y tratarla como "R:R 0,3" la haría pasar por una señal floja en vez de por
    un error.
    """
    if not entry or stop is None or target is None:
        return None

    riesgo = abs(entry - stop)
    premio = abs(target - entry)
    if riesgo <= 0 or premio <= 0:
        return None
    if (stop < entry) != (target > entry):
        return None

    # Redondeado en el origen, no en cada lugar que lo muestra. Dos decimales
    # son más precisión de la que el R:R merece: sale de precios con tick
    # propio y de un stop que el ATR puede mover, así que la diferencia entre
    # 3,06 y 3,0625 no es información.
    return round(premio / riesgo, 2)
