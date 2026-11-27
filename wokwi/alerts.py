"""
alerts.py — Clasificación de la temperatura en 5 niveles.

    Nivel          Condición (valores por defecto de config.py)   LED        Alarma
    frio_extremo   T < TEMP_FRIO_EXTREMO_C (5)                    azul       sí
    frio           5 <= T < TEMP_NORMAL_MIN_C (15)                celeste    no
    normal         15 <= T < umbral - MARGEN (30)                 verde      no
    precaucion     30 <= T <= umbral (40)                         amarillo   no
    alerta         T > umbral (40)                                rojo       sí

La alerta usa ">" (estrictamente mayor): 40,0 °C es precaución y 40,1 °C
ya es alerta, tal como pide la tabla ("mayor de 40 °C").

Las condiciones se evalúan de arriba (alerta) hacia abajo, así que si el
umbral se cambia a distancia a un valor bajo, los niveles de calor tienen
prioridad sobre "normal" y "frio".

HISTÉRESIS: subir de gravedad es inmediato (al cruzar el límite exacto de
la tabla). Para BAJAR de gravedad (por ejemplo, de alerta a precaución, o de
frío extremo a frío) la temperatura debe pasar el límite por HISTERESIS_C
grados. Así el LED y la alarma no "parpadean" si la temperatura ronda un
límite. Gravedad: alerta y frio_extremo = 2, precaucion = 1, normal y frio = 0.

El evaluador no toca actuadores: solo emite eventos
    nivel_cambio     {"anterior", "nivel", "temp", "umbral"}
    umbral_superado  {"temp", "umbral"}        (al entrar en "alerta")
    frio_extremo     {"temp", "limite"}        (al entrar en "frio_extremo")
"""

FRIO_EXTREMO = "frio_extremo"
FRIO = "frio"
NORMAL = "normal"
PRECAUCION = "precaucion"
ALERTA = "alerta"

NIVELES = (FRIO_EXTREMO, FRIO, NORMAL, PRECAUCION, ALERTA)
NIVELES_ALARMA = (FRIO_EXTREMO, ALERTA)       # hacen sonar el buzzer
NIVELES_AVISO = (FRIO_EXTREMO, PRECAUCION, ALERTA)  # el LED los muestra siempre
GRAVEDAD = {FRIO_EXTREMO: 2, FRIO: 0, NORMAL: 0, PRECAUCION: 1, ALERTA: 2}


class EvaluadorAlertas:
    """Calcula el nivel a partir de cada lectura y emite eventos al cambiar."""

    def __init__(self, bus, umbral, margen, normal_min, frio_extremo, histeresis):
        """
        :param umbral: T > umbral -> alerta (modificable con ``set_umbral``).
        :param margen: precaución desde ``umbral - margen``.
        :param normal_min: T >= normal_min -> normal (por debajo, frío).
        :param frio_extremo: T < frio_extremo -> frío extremo.
        :param histeresis: grados extra para bajar de gravedad.
        """
        self.bus = bus
        self.umbral = float(umbral)
        self.margen = float(margen)
        self.normal_min = float(normal_min)
        self.frio_extremo = float(frio_extremo)
        self.histeresis = float(histeresis)
        self.nivel = None            # desconocido hasta la primera lectura válida
        self.ultima_temp = None
        bus.on("lectura", self._on_lectura)

    def set_umbral(self, umbral):
        """Cambia el umbral de alerta por calor y reevalúa con la última lectura."""
        self.umbral = float(umbral)
        if self.ultima_temp is not None:
            self._evaluar(self.ultima_temp)

    def nivel_actual(self):
        """Nivel vigente ("normal" mientras no haya lecturas válidas)."""
        return self.nivel or NORMAL

    def clasificar(self, temp):
        """Nivel que corresponde a ``temp`` según la tabla, sin histéresis."""
        if temp > self.umbral:
            return ALERTA
        if temp >= self.umbral - self.margen:
            return PRECAUCION
        if temp >= self.normal_min:
            return NORMAL
        if temp >= self.frio_extremo:
            return FRIO
        return FRIO_EXTREMO

    def _con_histeresis(self, temp):
        """Aplica la histéresis solo cuando el cambio reduce la gravedad."""
        nuevo = self.clasificar(temp)
        actual = self.nivel
        if actual is None or nuevo == actual:
            return nuevo
        if GRAVEDAD[nuevo] < GRAVEDAD[actual]:
            h = self.histeresis
            # Si a +-h grados seguiríamos en el nivel actual, aún no se sale.
            if actual in (self.clasificar(temp - h), self.clasificar(temp + h)):
                return actual
        return nuevo

    def _evaluar(self, temp):
        nivel = self._con_histeresis(temp)
        if nivel == self.nivel:
            return
        anterior = self.nivel or "inicio"   # primera clasificación tras arrancar
        self.nivel = nivel
        self.bus.emit("nivel_cambio", {"anterior": anterior, "nivel": nivel,
                                       "temp": temp, "umbral": self.umbral})
        if nivel == ALERTA:
            self.bus.emit("umbral_superado", {"temp": temp, "umbral": self.umbral})
        elif nivel == FRIO_EXTREMO:
            self.bus.emit("frio_extremo", {"temp": temp, "limite": self.frio_extremo})

    def _on_lectura(self, datos):
        """Manejador del evento ``lectura``."""
        if not datos.get("dht_ok"):
            return  # sin dato válido no se cambia el nivel
        self.ultima_temp = datos["temp"]
        self._evaluar(datos["temp"])
