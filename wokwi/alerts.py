"""
alerts.py — Evaluación de niveles de alerta (normal / precaucion / alerta).

Reglas (umbral y margen configurables en config.py y por comando remoto):

    temp >= umbral                       -> "alerta"
    temp >= umbral - margen              -> "precaucion"
    humedad fuera de [HUM_BAJA, HUM_ALTA] -> al menos "precaucion"
    en otro caso                         -> "normal"

Se aplica HISTÉRESIS: para BAJAR de nivel la temperatura debe quedar
``HISTERESIS_C`` grados por debajo del límite. Así el nivel no oscila
cuando la temperatura ronda el umbral.

El evaluador no toca actuadores: solo emite eventos ``nivel_cambio`` y
``umbral_superado``; otros módulos reaccionan a ellos.
"""

NORMAL = "normal"
PRECAUCION = "precaucion"
ALERTA = "alerta"
_ORDEN = {NORMAL: 0, PRECAUCION: 1, ALERTA: 2}


class EvaluadorAlertas:
    """Calcula el nivel a partir de cada lectura y emite eventos al cambiar."""

    def __init__(self, bus, umbral, margen, histeresis, hum_alta, hum_baja):
        self.bus = bus
        self.umbral = float(umbral)
        self.margen = float(margen)
        self.histeresis = float(histeresis)
        self.hum_alta = float(hum_alta)
        self.hum_baja = float(hum_baja)
        self.nivel = NORMAL
        self.ultima_temp = None
        self.ultima_hum = None
        bus.on("lectura", self._on_lectura)

    def set_umbral(self, umbral):
        """Cambia el umbral de alerta y reevalúa con la última lectura."""
        self.umbral = float(umbral)
        if self.ultima_temp is not None:
            self._evaluar(self.ultima_temp, self.ultima_hum)

    def _nivel_por_temp(self, temp):
        """Nivel según temperatura, teniendo en cuenta la histéresis."""
        lim_alerta = self.umbral
        lim_prec = self.umbral - self.margen
        h = self.histeresis
        # Si ya estamos en un nivel, exigir bajar 'h' grados para salir de él.
        if self.nivel == ALERTA and temp >= lim_alerta - h:
            return ALERTA
        if temp >= lim_alerta:
            return ALERTA
        if self.nivel in (ALERTA, PRECAUCION) and temp >= lim_prec - h:
            return PRECAUCION
        if temp >= lim_prec:
            return PRECAUCION
        return NORMAL

    def _evaluar(self, temp, hum):
        nivel = self._nivel_por_temp(temp)
        if hum is not None and (hum >= self.hum_alta or hum <= self.hum_baja):
            if _ORDEN[nivel] < _ORDEN[PRECAUCION]:
                nivel = PRECAUCION
        if nivel != self.nivel:
            anterior = self.nivel
            self.nivel = nivel
            self.bus.emit("nivel_cambio", {"anterior": anterior, "nivel": nivel,
                                           "temp": temp, "umbral": self.umbral})
            if nivel == ALERTA:
                self.bus.emit("umbral_superado", {"temp": temp, "umbral": self.umbral})

    def _on_lectura(self, datos):
        """Manejador del evento ``lectura``."""
        if not datos.get("dht_ok"):
            return  # sin dato válido no se cambia el nivel
        self.ultima_temp = datos["temp"]
        self.ultima_hum = datos["hum"]
        self._evaluar(datos["temp"], datos["hum"])
