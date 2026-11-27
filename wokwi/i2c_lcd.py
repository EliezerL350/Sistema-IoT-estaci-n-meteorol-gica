"""
i2c_lcd.py — Driver del LCD HD44780 con mochila I2C PCF8574.

Basado en ``python_lcd`` de Dave Hylands (licencia MIT).

Mapeo de bits del PCF8574 (el estándar de las mochilas comerciales y del
componente ``wokwi-lcd1602`` con ``"pins": "i2c"``):
    P0 = RS, P1 = RW, P2 = E, P3 = retroiluminación, P4..P7 = D4..D7
"""

from lcd_api import LcdApi
from time import sleep_ms

MASK_RS = 0x01
MASK_RW = 0x02
MASK_E = 0x04
SHIFT_BACKLIGHT = 3
SHIFT_DATA = 4


class I2cLcd(LcdApi):
    """LCD de caracteres controlado por I2C en modo de 4 bits."""

    def __init__(self, i2c, i2c_addr, num_lines, num_columns):
        """Ejecuta la secuencia de inicialización del HD44780 en 4 bits.

        :param i2c: objeto ``machine.I2C`` ya configurado.
        :param i2c_addr: dirección I2C (0x27 normalmente).
        """
        self.i2c = i2c
        self.i2c_addr = i2c_addr
        self.i2c.writeto(self.i2c_addr, bytes([0]))
        sleep_ms(20)
        # Reset "por software": 3 veces el comando de 8 bits y luego 4 bits.
        self.hal_write_init_nibble(self.LCD_FUNCTION_RESET)
        sleep_ms(5)
        self.hal_write_init_nibble(self.LCD_FUNCTION_RESET)
        sleep_ms(1)
        self.hal_write_init_nibble(self.LCD_FUNCTION_RESET)
        sleep_ms(1)
        self.hal_write_init_nibble(self.LCD_FUNCTION)
        sleep_ms(1)
        LcdApi.__init__(self, num_lines, num_columns)
        cmd = self.LCD_FUNCTION
        if num_lines > 1:
            cmd |= self.LCD_FUNCTION_2LINES
        self.hal_write_command(cmd)

    def _pulso(self, byte):
        """Envía ``byte`` con un pulso en la línea E (flanco que el LCD lee)."""
        self.i2c.writeto(self.i2c_addr, bytes([byte | MASK_E]))
        self.i2c.writeto(self.i2c_addr, bytes([byte]))

    def hal_write_init_nibble(self, nibble):
        """Envía solo el nibble alto (usado durante la inicialización)."""
        byte = ((nibble >> 4) & 0x0F) << SHIFT_DATA
        self._pulso(byte)

    def hal_backlight_on(self):
        """Activa el bit de retroiluminación."""
        self.i2c.writeto(self.i2c_addr, bytes([1 << SHIFT_BACKLIGHT]))

    def hal_backlight_off(self):
        """Desactiva el bit de retroiluminación."""
        self.i2c.writeto(self.i2c_addr, bytes([0]))

    def hal_write_command(self, cmd):
        """Envía un comando (RS = 0) en dos nibbles."""
        bl = self.backlight << SHIFT_BACKLIGHT
        self._pulso(bl | (((cmd >> 4) & 0x0F) << SHIFT_DATA))
        self._pulso(bl | ((cmd & 0x0F) << SHIFT_DATA))
        if cmd <= 3:
            # CLEAR y HOME tardan hasta ~1.6 ms en el HD44780.
            sleep_ms(5)

    def hal_write_data(self, data):
        """Envía un byte de datos (RS = 1) en dos nibbles."""
        bl = self.backlight << SHIFT_BACKLIGHT
        self._pulso(MASK_RS | bl | (((data >> 4) & 0x0F) << SHIFT_DATA))
        self._pulso(MASK_RS | bl | ((data & 0x0F) << SHIFT_DATA))
