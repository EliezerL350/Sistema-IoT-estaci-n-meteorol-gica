"""
events.py — Despachador de eventos simple (patrón publicador/suscriptor).

Todo el firmware se comunica a través de este bus:
- Los PRODUCTORES llaman ``bus.emit(nombre, datos)`` (lectura de sensores,
  mensaje MQTT, botón, cambio de nivel de alerta, cambio de red...).
- Los CONSUMIDORES se registran con ``bus.on(nombre, callback)``.
- El bucle principal llama ``bus.process()`` y ahí se ejecutan los callbacks.

Los eventos se encolan y se procesan en el bucle principal, NUNCA dentro de
una interrupción: así un callback puede usar red, I2C o memoria dinámica
sin riesgo.

Catálogo de eventos usados en el proyecto
-----------------------------------------
lectura          dict con temp, hum, luz_raw, lux, luz_pct, luz_nivel, dht_ok
nivel_cambio     {"anterior": str, "nivel": str, "temp": float}
umbral_superado  {"temp": float, "umbral": float}
boton            {} (pulsación válida tras el antirrebote)
comando          dict JSON recibido por MQTT {id, cmd, valor}
comando_invalido {"detalle": str, "crudo": str}
wifi             {"conectado": bool, "ip": str | None}
mqtt             {"conectado": bool}
sensor_error     {"sensor": str, "detalle": str}
"""


class EventBus:
    """Cola de eventos con suscriptores por nombre."""

    def __init__(self, max_cola=32):
        """
        :param max_cola: tamaño máximo de la cola; si se llena se descarta el
            evento más antiguo (y se cuenta en ``descartados``).
        """
        self._subs = {}
        self._cola = []
        self._max = max_cola
        self.descartados = 0

    def on(self, nombre, callback):
        """Registra ``callback(datos)`` para el evento ``nombre``."""
        self._subs.setdefault(nombre, []).append(callback)

    def emit(self, nombre, datos=None):
        """Encola un evento para procesarlo en la siguiente llamada a ``process``."""
        if len(self._cola) >= self._max:
            self._cola.pop(0)
            self.descartados += 1
        self._cola.append((nombre, datos))

    def process(self, max_eventos=16):
        """Despacha hasta ``max_eventos`` eventos de la cola.

        Un error en un callback se imprime y NO detiene el resto (el
        programa nunca debe caerse por un manejador defectuoso).
        """
        n = 0
        while self._cola and n < max_eventos:
            nombre, datos = self._cola.pop(0)
            n += 1
            for cb in self._subs.get(nombre, ()):
                try:
                    cb(datos)
                except Exception as e:
                    print("[EVT] error en manejador de '{}': {}".format(nombre, e))
        return n
