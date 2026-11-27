"""
lcd_api.py — API genérica para displays de caracteres HD44780.

Basado en ``python_lcd`` de Dave Hylands (licencia MIT). Esta clase define
las operaciones de alto nivel (limpiar, mover cursor, escribir texto); la
clase hija (``i2c_lcd.I2cLcd``) implementa cómo se envían los bytes al
hardware (métodos ``hal_*``).
"""

import time


class LcdApi:
    """Operaciones de alto nivel sobre un LCD HD44780."""

    # Comandos HD44780
    LCD_CLR = 0x01
    LCD_HOME = 0x02
    LCD_ENTRY_MODE = 0x04
    LCD_ENTRY_INC = 0x02
    LCD_ENTRY_SHIFT = 0x01
    LCD_ON_CTRL = 0x08
    LCD_ON_DISPLAY = 0x04
    LCD_ON_CURSOR = 0x02
    LCD_ON_BLINK = 0x01
    LCD_MOVE = 0x10
    LCD_MOVE_DISP = 0x08
    LCD_MOVE_RIGHT = 0x04
    LCD_FUNCTION = 0x20
    LCD_FUNCTION_8BIT = 0x10
    LCD_FUNCTION_2LINES = 0x08
    LCD_FUNCTION_10DOTS = 0x04
    LCD_FUNCTION_RESET = 0x30
    LCD_CGRAM = 0x40
    LCD_DDRAM = 0x80
    LCD_RS_CMD = 0
    LCD_RS_DATA = 1
    LCD_RW_WRITE = 0
    LCD_RW_READ = 1

    def __init__(self, num_lines, num_columns):
        """Inicializa el display: lo apaga, limpia, configura y enciende."""
        self.num_lines = min(num_lines, 4)
        self.num_columns = min(num_columns, 40)
        self.cursor_x = 0
        self.cursor_y = 0
        self.implied_newline = False
        self.backlight = True
        self.display_off()
        self.backlight_on()
        self.clear()
        self.hal_write_command(self.LCD_ENTRY_MODE | self.LCD_ENTRY_INC)
        self.hide_cursor()
        self.display_on()

    def clear(self):
        """Borra la pantalla y lleva el cursor a (0, 0)."""
        self.hal_write_command(self.LCD_CLR)
        self.hal_write_command(self.LCD_HOME)
        self.cursor_x = 0
        self.cursor_y = 0

    def show_cursor(self):
        """Muestra el cursor."""
        self.hal_write_command(self.LCD_ON_CTRL | self.LCD_ON_DISPLAY |
                               self.LCD_ON_CURSOR)

    def hide_cursor(self):
        """Oculta el cursor."""
        self.hal_write_command(self.LCD_ON_CTRL | self.LCD_ON_DISPLAY)

    def blink_cursor_on(self):
        """Cursor visible y parpadeante."""
        self.hal_write_command(self.LCD_ON_CTRL | self.LCD_ON_DISPLAY |
                               self.LCD_ON_CURSOR | self.LCD_ON_BLINK)

    def blink_cursor_off(self):
        """Cursor visible sin parpadeo."""
        self.hal_write_command(self.LCD_ON_CTRL | self.LCD_ON_DISPLAY |
                               self.LCD_ON_CURSOR)

    def display_on(self):
        """Enciende el display (sin borrar su contenido)."""
        self.hal_write_command(self.LCD_ON_CTRL | self.LCD_ON_DISPLAY)

    def display_off(self):
        """Apaga el display (sin borrar su contenido)."""
        self.hal_write_command(self.LCD_ON_CTRL)

    def backlight_on(self):
        """Enciende la retroiluminación."""
        self.backlight = True
        self.hal_backlight_on()

    def backlight_off(self):
        """Apaga la retroiluminación."""
        self.backlight = False
        self.hal_backlight_off()

    def move_to(self, cursor_x, cursor_y):
        """Mueve el cursor a la columna ``cursor_x`` y fila ``cursor_y`` (desde 0)."""
        self.cursor_x = cursor_x
        self.cursor_y = cursor_y
        addr = cursor_x & 0x3F
        if cursor_y & 1:
            addr += 0x40  # filas 1 y 3
        if cursor_y & 2:
            addr += self.num_columns  # filas 2 y 3
        self.hal_write_command(self.LCD_DDRAM | addr)

    def putchar(self, char):
        """Escribe un carácter y avanza el cursor (con salto de línea automático)."""
        if char == "\n":
            if self.implied_newline:
                self.implied_newline = False
            else:
                self.cursor_x = self.num_columns
        else:
            self.hal_write_data(ord(char))
            self.cursor_x += 1
        if self.cursor_x >= self.num_columns:
            self.cursor_x = 0
            self.cursor_y += 1
            self.implied_newline = (char != "\n")
        if self.cursor_y >= self.num_lines:
            self.cursor_y = 0
        self.move_to(self.cursor_x, self.cursor_y)

    def putstr(self, string):
        """Escribe una cadena a partir de la posición actual del cursor."""
        for char in string:
            self.putchar(char)

    def custom_char(self, location, charmap):
        """Define un carácter propio (0..7) a partir de 8 bytes de mapa de bits."""
        location &= 0x7
        self.hal_write_command(self.LCD_CGRAM | (location << 3))
        self.hal_sleep_us(40)
        for i in range(8):
            self.hal_write_data(charmap[i])
            self.hal_sleep_us(40)
        self.move_to(self.cursor_x, self.cursor_y)

    # --------------------------------------------- capa de hardware (HAL)
    def hal_backlight_on(self):
        """Debe implementarlo la clase hija si controla la retroiluminación."""

    def hal_backlight_off(self):
        """Debe implementarlo la clase hija si controla la retroiluminación."""

    def hal_write_command(self, cmd):
        """Envía un comando al LCD (lo implementa la clase hija)."""
        raise NotImplementedError

    def hal_write_data(self, data):
        """Envía un byte de datos al LCD (lo implementa la clase hija)."""
        raise NotImplementedError

    def hal_sleep_us(self, usecs):
        """Pausa de microsegundos."""
        time.sleep_us(usecs)
