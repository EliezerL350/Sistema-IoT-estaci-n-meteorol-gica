"""
sensors.py — Lectura de sensores y del botón físico.

Clases
------
SensorDHT22      temperatura (°C) y humedad (%) — GP15
SensorLuz        fotorresistencia en ADC0 (GP26) -> raw, lux, % y nivel
Boton            pulsador GP16 a GND con PULL_UP, IRQ + antirrebote
LectorSensores   agrupa los sensores y emite el evento "lectura"

CÓMO SE MAPEA LA FOTORRESISTENCIA (ADC -> lux -> nivel)
-------------------------------------------------------
Según la documentación del componente ``wokwi-photoresistor-sensor``, el
módulo es una LDR en serie con una resistencia de 10 kΩ, y AO está entre
ambas. Con la tabla oficial (VCC = 5 V: 0,1 lux -> 4,96 V; 100 lux -> 2,50 V;
100 000 lux -> 0,04 V) se comprueba que:

    V_AO / VCC = R_ldr / (R_ldr + 10 kΩ)      (más luz -> MENOS voltaje)

1) ADC: ``read_u16()`` devuelve 0..65535  ->  r = raw / 65535  (= V_AO/VCC)
2) Resistencia: R_ldr = 10 000 · r / (1 - r)
3) Lux (fórmula de la documentación de Wokwi, rl10 = 50 kΩ, gamma = 0.7):
       lux = (RL10 · 1000 · 10^gamma / R_ldr) ^ (1 / gamma)
4) Porcentaje en escala logarítmica: 0,1 lux -> 0 %, 100 000 lux -> 100 %
       pct = (log10(lux) + 1) / 6 · 100
5) Nivel: < 10 lux "oscuro", < 400 "tenue", < 10 000 "dia", resto "sol"

Valores ESPERADOS de raw con el módulo alimentado a 3V3 (son el cálculo
teórico de la fórmula anterior; compruébalos poniendo DEBUG_LUZ = True y
moviendo el control "lux" del componente durante la simulación):

    lux:   0.1     1      10     100    500    1000   10000  100000
    raw: ~65020 ~63010 ~54610 ~32750 ~16010 ~10880  ~2500   ~510

Como es una razón (r = V_AO/VCC), el resultado no depende de que VCC sea
3,3 V o 5 V, siempre que el módulo se alimente desde el mismo 3V3 que usa
de referencia el ADC del Pico.
"""

import math
import time
from machine import ADC, Pin

try:
    import dht
except ImportError:  # el firmware rp2 lo incluye; esto solo protege
    dht = None


class SensorDHT22:
    """Sensor DHT22. Conserva el último valor válido si una lectura falla."""

    def __init__(self, pin):
        self._dht = dht.DHT22(Pin(pin)) if dht else None
        self.temp = None
        self.hum = None
        self.fallos_seguidos = 0

    def leer(self):
        """Realiza una medición. Devuelve True si fue válida.

        El DHT22 necesita >= 2 s entre mediciones; quien llama respeta ese
        intervalo (config.LECTURA_MS).
        """
        if self._dht is None:
            self.fallos_seguidos += 1
            return False
        try:
            self._dht.measure()
            t = self._dht.temperature()
            h = self._dht.humidity()
            if t is None or h is None:
                raise OSError("valor vacio")
            self.temp = round(float(t), 1)
            self.hum = round(float(h), 1)
            self.fallos_seguidos = 0
            return True
        except Exception as e:
            self.fallos_seguidos += 1
            print("[DHT] lectura fallida ({}): {}".format(self.fallos_seguidos, e))
            return False


class SensorLuz:
    """Fotorresistencia en un pin ADC. Ver el docstring del módulo."""

    LUX_MIN = 0.1
    LUX_MAX = 100000.0

    def __init__(self, pin_adc, rl10_kohm, gamma, r_fija, muestras, niveles,
                 nivel_max, debug=False):
        self._adc = ADC(Pin(pin_adc))
        self.rl10 = rl10_kohm * 1000.0
        self.gamma = gamma
        self.r_fija = r_fija
        self.muestras = max(1, muestras)
        self.niveles = niveles
        self.nivel_max = nivel_max
        self.debug = debug

    def leer_raw(self):
        """Promedio de ``muestras`` lecturas ``read_u16()`` (0..65535)."""
        total = 0
        for _ in range(self.muestras):
            total += self._adc.read_u16()
        return total // self.muestras

    def raw_a_lux(self, raw):
        """Convierte el valor ADC a lux (limitado a 0,1 .. 100 000)."""
        if raw >= 65535:
            return self.LUX_MIN
        if raw <= 0:
            return self.LUX_MAX
        r = raw / 65535
        r_ldr = self.r_fija * r / (1 - r)
        lux = (self.rl10 * (10 ** self.gamma) / r_ldr) ** (1 / self.gamma)
        return min(max(lux, self.LUX_MIN), self.LUX_MAX)

    @staticmethod
    def lux_a_pct(lux):
        """Escala logarítmica 0,1 lux -> 0 % ... 100 000 lux -> 100 %."""
        pct = (math.log10(lux) + 1) / 6 * 100
        return int(min(max(pct, 0), 100))

    def lux_a_nivel(self, lux):
        """Nombre del nivel de luz según la tabla ``niveles``."""
        for limite, nombre in self.niveles:
            if lux < limite:
                return nombre
        return self.nivel_max

    def leer(self):
        """Devuelve dict con luz_raw, lux, luz_pct y luz_nivel."""
        raw = self.leer_raw()
        lux = self.raw_a_lux(raw)
        datos = {
            "luz_raw": raw,
            "lux": round(lux, 1),
            "luz_pct": self.lux_a_pct(lux),
            "luz_nivel": self.lux_a_nivel(lux),
        }
        if self.debug:
            print("[LUZ] raw={} lux={} pct={} nivel={}".format(
                raw, datos["lux"], datos["luz_pct"], datos["luz_nivel"]))
        return datos


class Boton:
    """Pulsador entre el GPIO y GND, con resistencia PULL_UP interna.

    En reposo el pin lee 1; al pulsar, 0 (flanco de bajada). La rutina de
    interrupción SOLO marca una bandera tras el antirrebote por tiempo; el
    bucle principal la consume con ``consumir()`` y emite el evento.
    """

    def __init__(self, pin, antirrebote_ms):
        self.pin = Pin(pin, Pin.IN, Pin.PULL_UP)
        self.antirrebote_ms = antirrebote_ms
        self._ultimo = time.ticks_add(time.ticks_ms(), -antirrebote_ms)
        self._pendiente = False
        self.pin.irq(trigger=Pin.IRQ_FALLING, handler=self._irq)

    def _irq(self, _pin):
        """Rutina de interrupción: sin print, sin red, sin asignar memoria."""
        ahora = time.ticks_ms()
        if time.ticks_diff(ahora, self._ultimo) >= self.antirrebote_ms:
            self._ultimo = ahora
            self._pendiente = True

    def consumir(self):
        """True (una sola vez) si hubo una pulsación válida desde la última llamada."""
        if self._pendiente:
            self._pendiente = False
            return True
        return False

    def valor(self):
        """Nivel actual del pin (1 = suelto, 0 = pulsado)."""
        return self.pin.value()


class LectorSensores:
    """Lee todos los sensores y emite el evento ``lectura``."""

    def __init__(self, bus, dht22, luz, fallos_para_evento):
        self.bus = bus
        self.dht22 = dht22
        self.luz = luz
        self.fallos_para_evento = fallos_para_evento
        self.ultima = None

    def leer(self):
        """Lee DHT22 + luz, emite ``lectura`` y, si procede, ``sensor_error``."""
        dht_ok = self.dht22.leer()
        if (not dht_ok) and self.dht22.fallos_seguidos == self.fallos_para_evento:
            self.bus.emit("sensor_error", {"sensor": "dht22",
                                           "detalle": "{} lecturas fallidas seguidas".format(
                                               self.fallos_seguidos_dht())})
        try:
            luz = self.luz.leer()
        except Exception as e:
            print("[LUZ] error:", e)
            luz = {"luz_raw": None, "lux": None, "luz_pct": None, "luz_nivel": None}
        datos = {
            "temp": self.dht22.temp,
            "hum": self.dht22.hum,
            "dht_ok": dht_ok and self.dht22.temp is not None,
        }
        datos.update(luz)
        self.ultima = datos
        self.bus.emit("lectura", datos)
        return datos

    def fallos_seguidos_dht(self):
        """Número de lecturas fallidas consecutivas del DHT22."""
        return self.dht22.fallos_seguidos
