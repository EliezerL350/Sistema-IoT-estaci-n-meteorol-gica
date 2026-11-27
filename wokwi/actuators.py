"""
actuators.py — Control de actuadores: LED RGB y buzzer (ambos por PWM).

LedRGB
    Color según el nivel de temperatura (ver alerts.py):

        frio_extremo -> azul       frio -> celeste      normal -> verde
        precaucion   -> amarillo   alerta -> rojo

    Modos (comando set_led / "led:..."):
      "auto"   el LED sigue siempre el nivel (modo recomendado).
      "off" o un color fijo ("verde", "amarillo", "rojo", "azul", "celeste",
               "blanco"): se usa SOLO mientras la temperatura está en "frio"
               o "normal". En frio_extremo, precaucion y alerta el LED muestra
               SIEMPRE el color del nivel: un aviso nunca queda oculto por un
               color manual (antes un "led:azul" guardado lo tapaba todo).

Buzzer
    No bloqueante: ``update(now)`` alterna encendido/apagado según el patrón
    (BUZZER_ON_MS / BUZZER_OFF_MS) usando ticks_ms, sin time.sleep.
    Fuentes de sonido:
      - alarma: se activa al entrar en "alerta" o "frio_extremo"; el botón o
        el comando "buzzer off" la SILENCIAN hasta que se sale de ese nivel.
      - manual: comando remoto "buzzer on" (suena hasta "buzzer off").
"""

import time
from machine import Pin, PWM

# Intensidad de cada canal (R, G, B) entre 0 y 1; se multiplica por el brillo.
COLORES = {
    "verde": (0, 1, 0),
    "amarillo": (1, 1, 0),
    "rojo": (1, 0, 0),
    "azul": (0, 0, 1),
    "celeste": (0, 1, 1),      # azul + verde: claramente distinto del azul puro
    "blanco": (1, 1, 1),
    "apagado": (0, 0, 0),
}
COLOR_POR_NIVEL = {
    "frio_extremo": "azul",
    "frio": "celeste",
    "normal": "verde",
    "precaucion": "amarillo",
    "alerta": "rojo",
}
# Niveles que se muestran aunque haya un color manual o "off".
NIVELES_PRIORITARIOS = ("frio_extremo", "precaucion", "alerta")
MODOS_LED = ("auto", "off") + tuple(c for c in COLORES if c != "apagado")


class LedRGB:
    """LED RGB de cátodo común en tres salidas PWM."""

    def __init__(self, pin_r, pin_g, pin_b, freq, brillo):
        self._canales = []
        for p in (pin_r, pin_g, pin_b):
            pwm = PWM(Pin(p))
            pwm.freq(freq)
            pwm.duty_u16(0)
            self._canales.append(pwm)
        self.brillo = brillo
        self.modo = "auto"
        self.nivel = "normal"
        self.color_actual = "apagado"
        self._aplicar()

    def _poner(self, nombre):
        """Enciende el color ``nombre`` en el hardware."""
        for canal, intensidad in zip(self._canales, COLORES[nombre]):
            canal.duty_u16(int(self.brillo * intensidad))
        self.color_actual = nombre

    def _aplicar(self):
        """Decide el color: los avisos mandan; si no, se respeta el modo."""
        if self.modo == "auto" or self.nivel in NIVELES_PRIORITARIOS:
            self._poner(COLOR_POR_NIVEL.get(self.nivel, "verde"))
        elif self.modo == "off":
            self._poner("apagado")
        else:
            self._poner(self.modo)

    def set_modo(self, modo):
        """Cambia el modo. Devuelve True si el modo es válido."""
        modo = str(modo).lower()
        if modo not in MODOS_LED:
            return False
        self.modo = modo
        self._aplicar()
        return True

    def set_nivel(self, nivel):
        """Informa el nivel de temperatura actual."""
        self.nivel = nivel
        self._aplicar()


class Buzzer:
    """Buzzer piezoeléctrico con patrón intermitente no bloqueante."""

    def __init__(self, pin, freq, on_ms, off_ms):
        self._pwm = PWM(Pin(pin))
        self._pwm.freq(freq)
        self._pwm.duty_u16(0)
        self.on_ms = on_ms
        self.off_ms = off_ms
        self.alarma_activa = False   # hay alerta por calor o frío extremo
        self.silenciado = False      # el usuario silenció la alarma actual
        self.manual = False          # encendido por comando remoto
        self._sonando = False
        self._t_cambio = time.ticks_ms()

    def debe_sonar(self):
        """True si alguna fuente pide sonido."""
        return self.manual or (self.alarma_activa and not self.silenciado)

    def activar_alarma(self):
        """Nueva alerta: suena aunque antes se hubiera silenciado otra."""
        self.alarma_activa = True
        self.silenciado = False

    def desactivar_alarma(self):
        """La condición de alerta terminó: se rearma el silencio."""
        self.alarma_activa = False
        self.silenciado = False

    def silenciar(self):
        """Silencia la alarma actual y el modo manual. Devuelve True si sonaba."""
        sonaba = self.debe_sonar()
        if self.alarma_activa:
            self.silenciado = True
        self.manual = False
        return sonaba

    def set_manual(self, encendido):
        """Comando remoto 'buzzer on/off'."""
        if encendido:
            self.manual = True
        else:
            self.silenciar()

    def _salida(self, on):
        self._pwm.duty_u16(32768 if on else 0)
        self._sonando = on

    def update(self, ahora):
        """Avanza el patrón intermitente; llamar en cada vuelta del bucle."""
        if not self.debe_sonar():
            if self._sonando:
                self._salida(False)
            return
        dur = self.on_ms if self._sonando else self.off_ms
        if time.ticks_diff(ahora, self._t_cambio) >= dur:
            self._t_cambio = ahora
            self._salida(not self._sonando)

    def estado(self):
        """Texto corto para el LCD / ACK."""
        if self.manual:
            return "on"
        if self.alarma_activa and self.silenciado:
            return "silenciado"
        if self.alarma_activa:
            return "alarma"
        return "off"
