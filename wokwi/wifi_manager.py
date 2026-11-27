"""
wifi_manager.py — Conexión Wi-Fi NO bloqueante con reintentos y backoff.

Máquina de estados que avanza en cada llamada a ``update(now)``:

    ESPERA --(toca reintentar)--> CONECTANDO --(isconnected)--> CONECTADO
       ^                              |                            |
       +------(timeout / error)-------+-----(se pierde la red)-----+

- Nunca hay bucles de espera: ``update`` vuelve en pocos milisegundos.
- Cada fallo duplica la espera (backoff exponencial, de MIN a MAX).
- Cada ``WIFI_REINICIO_CADA`` fallos se reinicia la interfaz
  (``active(False)`` / ``active(True)``), útil ante errores del chip CYW43.
- Todo acceso al driver va en try/except: un error de red no detiene el
  programa, solo programa un nuevo intento.
- Emite el evento ``wifi`` con {"conectado": bool, "ip": str | None}.
"""

import time

try:
    import network
except ImportError:
    network = None

ESPERA = "espera"
CONECTANDO = "conectando"
CONECTADO = "conectado"


class WiFiManager:
    """Gestor de Wi-Fi en modo estación (STA)."""

    def __init__(self, bus, ssid, password, timeout_ms, backoff_min_ms,
                 backoff_max_ms, reinicio_cada):
        self.bus = bus
        self.ssid = ssid
        self.password = password
        self.timeout_ms = timeout_ms
        self.backoff_min = backoff_min_ms
        self.backoff_max = backoff_max_ms
        self.reinicio_cada = reinicio_cada
        self.backoff = backoff_min_ms
        self.estado = ESPERA
        self.fallos = 0
        self.ip = None
        self._wlan = None
        self._t_inicio = 0
        self._t_proximo = time.ticks_ms()  # primer intento inmediato

    def conectado(self):
        """True si hay conexión Wi-Fi con IP."""
        return self.estado == CONECTADO

    def _obtener_wlan(self):
        """Crea/activa la interfaz la primera vez (o tras un reinicio)."""
        if self._wlan is None:
            self._wlan = network.WLAN(network.STA_IF)
            self._wlan.active(True)
        return self._wlan

    def _iniciar_intento(self, ahora):
        """Lanza wlan.connect() (vuelve inmediatamente) y pasa a CONECTANDO."""
        wlan = self._obtener_wlan()
        if wlan.isconnected():
            self._marcar_conectado(ahora)
            return
        print("[WIFI] conectando a '{}' (intento {})...".format(self.ssid, self.fallos + 1))
        wlan.connect(self.ssid, self.password)
        self.estado = CONECTANDO
        self._t_inicio = ahora

    def _marcar_conectado(self, ahora):
        self.estado = CONECTADO
        self.fallos = 0
        self.backoff = self.backoff_min
        try:
            self.ip = self._wlan.ifconfig()[0]
        except Exception:
            self.ip = None
        print("[WIFI] conectado, IP:", self.ip)
        self.bus.emit("wifi", {"conectado": True, "ip": self.ip})

    def _fallo(self, ahora, motivo):
        """Registra un fallo y programa el próximo intento con backoff."""
        estaba_conectado = self.estado == CONECTADO
        self.fallos += 1
        self.estado = ESPERA
        self.ip = None
        print("[WIFI] fallo: {} -> reintento en {} ms".format(motivo, self.backoff))
        self._t_proximo = time.ticks_add(ahora, self.backoff)
        self.backoff = min(self.backoff * 2, self.backoff_max)
        try:
            if self._wlan is not None:
                self._wlan.disconnect()
                if self.reinicio_cada and self.fallos % self.reinicio_cada == 0:
                    print("[WIFI] reiniciando interfaz")
                    self._wlan.active(False)
                    self._wlan = None
        except Exception as e:
            print("[WIFI] error al reiniciar interfaz:", e)
            self._wlan = None
        if estaba_conectado:
            self.bus.emit("wifi", {"conectado": False, "ip": None})

    def update(self, ahora):
        """Avanza la máquina de estados. Nunca lanza excepciones."""
        if network is None:
            return
        try:
            if self.estado == ESPERA:
                if time.ticks_diff(ahora, self._t_proximo) >= 0:
                    self._iniciar_intento(ahora)
            elif self.estado == CONECTANDO:
                if self._wlan.isconnected():
                    self._marcar_conectado(ahora)
                else:
                    st = self._wlan.status()
                    # status < 0: error definitivo (contraseña, sin red, fallo).
                    if st < 0:
                        self._fallo(ahora, "status {}".format(st))
                    elif time.ticks_diff(ahora, self._t_inicio) >= self.timeout_ms:
                        self._fallo(ahora, "timeout")
            elif self.estado == CONECTADO:
                if not self._wlan.isconnected():
                    self._fallo(ahora, "conexion perdida")
        except Exception as e:
            self._fallo(ahora, "excepcion {}".format(e))
