"""
display.py — Pantallas del LCD 16x2 I2C.

Pantallas (el botón las recorre en orden):
  0 "datos"  T:24.5°C H:40%     /  Luz:62% FRIO   (nivel de temperatura)
  1 "red"    WiFi:OK MQTT:OK    /  Umbral:30.0°C
  2 "config" Int:5s LED:auto    /  Buz:off #123
Pantalla especial "mensaje": texto recibido con el comando ``lcd_mensaje``;
se muestra LCD_MENSAJE_MS y luego vuelve a la pantalla anterior (o antes,
si se pulsa el botón).

Si el LCD no responde en el bus I2C, el módulo sigue funcionando en modo
"sin pantalla" (imprime un aviso y no lanza excepciones): el resto del
sistema no se ve afectado.
"""

import time
from machine import I2C, Pin

GRADO = chr(223)  # símbolo ° en la ROM del HD44780 (código 0xDF)
PANTALLAS = ("datos", "red", "config")
# Nombres cortos (máx. 8) para que "Luz:100% PRECAUC." quepa en 16 columnas.
ETIQUETA_NIVEL = {
    "frio_extremo": "FRIO EXT",
    "frio": "FRIO",
    "normal": "NORMAL",
    "precaucion": "PRECAUC",
    "alerta": "ALERTA",
}


class Pantalla:
    """Gestiona qué se muestra en el LCD y lo refresca sin parpadeo."""

    def __init__(self, cfg):
        self.columnas = cfg.LCD_COLUMNAS
        self.filas = cfg.LCD_FILAS
        self.refresco_ms = cfg.LCD_REFRESCO_MS
        self.mensaje_ms = cfg.LCD_MENSAJE_MS
        self.lcd = None
        self.indice = 0
        self.mensaje = None
        self._t_mensaje = 0
        self._t_refresco = time.ticks_ms()
        self._lineas = ["", ""]  # lo que hay escrito ahora mismo
        self.estado = {}          # lo actualiza main.py
        try:
            i2c = I2C(cfg.I2C_ID, sda=Pin(cfg.PIN_I2C_SDA), scl=Pin(cfg.PIN_I2C_SCL),
                      freq=cfg.I2C_FREQ)
            encontrados = i2c.scan()
            print("[LCD] dispositivos I2C:", [hex(d) for d in encontrados])
            if cfg.LCD_ADDR not in encontrados:
                print("[LCD] AVISO: no se encontró 0x{:02X}; se sigue sin pantalla".format(
                    cfg.LCD_ADDR))
                return
            from i2c_lcd import I2cLcd
            self.lcd = I2cLcd(i2c, cfg.LCD_ADDR, self.filas, self.columnas)
            self._escribir(["Estacion meteo", "Iniciando..."])
        except Exception as e:
            print("[LCD] error al iniciar:", e)
            self.lcd = None

    # ----------------------------------------------------------- utilidades
    def _ajustar(self, texto):
        """Recorta/rellena a la anchura exacta del LCD."""
        texto = str(texto)[: self.columnas]
        return texto + " " * (self.columnas - len(texto))

    def _escribir(self, lineas):
        """Escribe solo las líneas que cambiaron (evita parpadeo)."""
        if self.lcd is None:
            return
        try:
            for fila, txt in enumerate(lineas[: self.filas]):
                txt = self._ajustar(txt)
                if txt != self._lineas[fila]:
                    self.lcd.move_to(0, fila)
                    self.lcd.putstr(txt)
                    self._lineas[fila] = txt
        except Exception as e:
            print("[LCD] error de escritura:", e)

    # ---------------------------------------------------------- acciones
    def siguiente(self):
        """Pasa a la siguiente pantalla (o cierra el mensaje remoto)."""
        if self.mensaje is not None:
            self.mensaje = None
        else:
            self.indice = (self.indice + 1) % len(PANTALLAS)
        self._t_refresco = time.ticks_add(time.ticks_ms(), -self.refresco_ms)
        return PANTALLAS[self.indice]

    def mostrar_mensaje(self, texto):
        """Muestra un mensaje remoto (máx. 32 caracteres en 2 líneas)."""
        texto = str(texto).replace("\n", " ")[: self.columnas * self.filas]
        self.mensaje = texto
        self._t_mensaje = time.ticks_ms()
        self._t_refresco = time.ticks_add(time.ticks_ms(), -self.refresco_ms)

    # ---------------------------------------------------------- render
    def _componer(self):
        """Devuelve las 2 líneas de la pantalla actual."""
        e = self.estado
        if self.mensaje is not None:
            return [self.mensaje[: self.columnas], self.mensaje[self.columnas:]]
        nombre = PANTALLAS[self.indice]
        if nombre == "datos":
            t = e.get("temp")
            h = e.get("hum")
            l1 = "T:{}{}C H:{}%".format(
                "--.-" if t is None else "{:.1f}".format(t), GRADO,
                "--" if h is None else "{:.0f}".format(h))
            pct = e.get("luz_pct")
            nivel = str(e.get("nivel", "normal"))
            l2 = "Luz:{}% {}".format("--" if pct is None else pct,
                                     ETIQUETA_NIVEL.get(nivel, nivel.upper())[:8])
            return [l1, l2]
        if nombre == "red":
            l1 = "WiFi:{} MQTT:{}".format("OK" if e.get("wifi") else "--",
                                          "OK" if e.get("mqtt") else "--")
            l2 = "Umbral:{:.1f}{}C".format(e.get("umbral", 0.0), GRADO)
            return [l1, l2]
        l1 = "Int:{}s LED:{}".format(e.get("intervalo", 0), e.get("led", "?"))
        l2 = "Buz:{} #{}".format(e.get("buzzer", "off"), e.get("seq", 0))
        return [l1, l2]

    def update(self, ahora):
        """Refresca el LCD cada LCD_REFRESCO_MS; caduca el mensaje remoto."""
        if self.mensaje is not None and time.ticks_diff(ahora, self._t_mensaje) >= self.mensaje_ms:
            self.mensaje = None
        if time.ticks_diff(ahora, self._t_refresco) < self.refresco_ms:
            return
        self._t_refresco = ahora
        self._escribir(self._componer())