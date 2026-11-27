"""
wifi_manager.py — Conexión Wi-Fi NO bloqueante con reintentos y backoff.

Máquina de estados que avanza en cada llamada a ``update(now)``:

    ESPERA --(toca reintentar)--> CONECTANDO --(isconnected)--> CONECTADO
       ^                              |                            |
       +----(error / reinicio)--------+-----(se pierde la red)-----+

- Nunca hay bucles de espera: ``update`` vuelve en pocos milisegundos.
- Un intento LENTO no se aborta: en Wokwi la asociación y el DHCP pueden
  tardar más que WIFI_TIMEOUT_MS. Al vencer el plazo se imprime el estado
  del enlace y se SIGUE esperando (antes se llamaba a ``disconnect()`` y el
  intento volvía a empezar desde cero, sin terminar nunca).
- Solo tras ``WIFI_REINICIO_CADA`` plazos seguidos sin éxito se reinicia la
  interfaz (``active(False)`` / ``active(True)``), útil ante errores CYW43.
- Un error definitivo (status < 0) cuenta como fallo y se reintenta con
  backoff exponencial (de MIN a MAX).
- Todo acceso al driver va en try/except: un error de red no detiene el
  programa, solo programa un nuevo intento.
- Emite el evento ``wifi`` con {"conectado": bool, "ip": str | None}.

Códigos de ``wlan.status()`` en el Pico W (driver CYW43):
     0 inactivo   1 asociando   2 asociado, esperando IP (DHCP)   3 conectado
    -1 fallo     -2 red no encontrada   -3 contraseña incorrecta
"""

import time

try:
    import network
except ImportError:
    network = None

ESPERA = "espera"
CONECTANDO = "conectando"
CONECTADO = "conectado"

TEXTO_STATUS = {
    0: "inactivo",
    1: "asociando",
    2: "asociado, esperando IP",
    3: "conectado",
    -1: "fallo",
    -2: "red no encontrada",
    -3: "contrasena incorrecta",
}


def texto_status(st):
    """Descripción legible de un código de ``wlan.status()``."""
    return TEXTO_STATUS.get(st, "desconocido")


class WiFiManager:
    """Gestor de Wi-Fi en modo estación (STA)."""

    def __init__(self, bus, ssid, password, timeout_ms, backoff_min_ms,
                 backoff_max_ms, reinicio_cada):
        """
        :param timeout_ms: cada cuánto se informa de un intento que sigue en curso.
        :param reinicio_cada: plazos seguidos sin conexión antes de reiniciar la
            interfaz (también: cada cuántos fallos se reinicia).
        """
        self.bus = bus
        self.ssid = ssid
        self.password = password
        self.timeout_ms = timeout_ms
        self.backoff_min = backoff_min_ms
        self.backoff_max = backoff_max_ms
        self.reinicio_cada = max(1, reinicio_cada)
        self.backoff = backoff_min_ms
        self.estado = ESPERA
        self.fallos = 0
        self.esperas = 0          # plazos vencidos en el intento actual
        self.ip = None
        self._wlan = None
        self._t_inicio = 0
        self._t_intento = 0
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
        self.esperas = 0
        self._t_inicio = ahora
        self._t_intento = ahora

    def _marcar_conectado(self, ahora):
        self.estado = CONECTADO
        self.fallos = 0
        self.esperas = 0
        self.backoff = self.backoff_min
        try:
            self.ip = self._wlan.ifconfig()[0]
        except Exception:
            self.ip = None
        print("[WIFI] conectado en {} s, IP: {}".format(
            time.ticks_diff(ahora, self._t_intento) // 1000, self.ip))
        self.bus.emit("wifi", {"conectado": True, "ip": self.ip})

    def _fallo(self, ahora, motivo, reiniciar=False):
        """Registra un fallo y programa el próximo intento con backoff.

        :param reiniciar: además de desconectar, apaga la interfaz para que
            el siguiente intento empiece con el chip recién inicializado.
        """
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
                if reiniciar or self.fallos % self.reinicio_cada == 0:
                    print("[WIFI] reiniciando interfaz")
                    self._wlan.active(False)
                    self._wlan = None
        except Exception as e:
            print("[WIFI] error al reiniciar interfaz:", e)
            self._wlan = None
        if estaba_conectado:
            self.bus.emit("wifi", {"conectado": False, "ip": None})

    def _revisar_intento(self, ahora):
        """Estado CONECTANDO: comprueba el enlace sin abortar intentos lentos."""
        if self._wlan.isconnected():
            self._marcar_conectado(ahora)
            return
        st = self._wlan.status()
        if st < 0:
            self._fallo(ahora, "status {} ({})".format(st, texto_status(st)))
            return
        if time.ticks_diff(ahora, self._t_inicio) < self.timeout_ms:
            return
        # Venció un plazo: informar y decidir si seguir esperando.
        self.esperas += 1
        self._t_inicio = ahora
        transcurrido = time.ticks_diff(ahora, self._t_intento) // 1000
        if self.esperas >= self.reinicio_cada:
            self._fallo(ahora, "sin conexion tras {} s (status {}: {})".format(
                transcurrido, st, texto_status(st)), reiniciar=True)
            return
        print("[WIFI] {} s y sigue en status {} ({}); se espera sin reiniciar".format(
            transcurrido, st, texto_status(st)))
        if st == 0:
            # El driver quedó inactivo: el intento se perdió, se relanza.
            self._wlan.connect(self.ssid, self.password)

    def update(self, ahora):
        """Avanza la máquina de estados. Nunca lanza excepciones."""
        if network is None:
            return
        try:
            if self.estado == ESPERA:
                if time.ticks_diff(ahora, self._t_proximo) >= 0:
                    self._iniciar_intento(ahora)
            elif self.estado == CONECTANDO:
                self._revisar_intento(ahora)
            elif self.estado == CONECTADO:
                if not self._wlan.isconnected():
                    self._fallo(ahora, "conexion perdida")
        except Exception as e:
            self._fallo(ahora, "excepcion {}".format(e))
