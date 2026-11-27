"""
main.py — Puente MQTT -> SQLite de la estación meteorológica.

Ejecución (desde la raíz del repositorio):
    python bridge/main.py

Qué hace
  * Recibe por MQTT la telemetría, los eventos, el estado (Last Will) y los
    ACK del dispositivo, les pone la marca de tiempo oficial (UTC) y los
    guarda en SQLite.
  * Envía los comandos registrados en la tabla ``comandos`` (estado
    'pendiente'), vengan de ``enviar_comando.py``, de TalkBack (Fase 3) o de
    la restauración automática de configuración, SOLO cuando el dispositivo
    está online (si no, esperan y expiran a los PENDIENTE_EXPIRA_S).
  * Si está habilitado en ``.env``: publica en ThingSpeak una lectura cada
    THINGSPEAK_INTERVALO_S y recoge los comandos de TalkBack (ver
    ``thingspeak_client.py``), en un hilo propio.
  * Cuando el dispositivo publica ``estado = online``, reenvía la última
    configuración confirmada (umbral, intervalo, modo de LED).
  * Marca como 'sin_ack' los comandos sin respuesta y como 'expirado' los
    que no se pudieron enviar.

Hilos: paho-mqtt corre su propio hilo de red (callbacks ``_on_*``); el hilo
"nube" habla con ThingSpeak; el hilo principal ejecuta el bucle de tareas
periódicas. SQLite está protegido con
un lock dentro de :class:`database.Database`.

Ctrl+C detiene el puente limpiamente (publica puente/estado = offline).
"""

import json
import logging
import logging.handlers
import signal
import sys
import time
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config  # noqa: E402
from command_router import CommandRouter  # noqa: E402
from database import Database, a_iso, ahora_iso, ahora_utc  # noqa: E402
from mqtt_bridge import PuenteMQTT  # noqa: E402
from thingspeak_client import crear_desde_config  # noqa: E402

log = logging.getLogger("puente")

PERIODO_COMANDOS_S = 0.5
PERIODO_TIEMPOS_S = 5.0


def configurar_logs():
    """Logs en consola y en ``bridge/puente.log`` (rotativo, 1 MB x 3)."""
    formato = logging.Formatter("%(asctime)s %(levelname)-7s [%(name)s] %(message)s",
                                "%H:%M:%S")
    raiz = logging.getLogger()
    raiz.setLevel(config.LOG_NIVEL)
    consola = logging.StreamHandler()
    consola.setFormatter(formato)
    raiz.addHandler(consola)
    archivo = logging.handlers.RotatingFileHandler(config.LOG_ARCHIVO, maxBytes=1_000_000,
                                                   backupCount=3, encoding="utf-8")
    archivo.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s [%(name)s] %(message)s"))
    raiz.addHandler(archivo)


def _json(payload):
    """bytes -> dict; lanza ValueError si no es un objeto JSON."""
    datos = json.loads(payload.decode("utf-8"))
    if not isinstance(datos, dict):
        raise ValueError("se esperaba un objeto JSON")
    return datos


class Puente:
    """Une MQTT, base de datos y enrutador de comandos."""

    def __init__(self):
        self.db = Database(config.DB_PATH, config.SCHEMA_PATH)
        self.router = CommandRouter(self.db, config)
        self.mqtt = PuenteMQTT(config)
        # Último estado conocido del dispositivo (Last Will). Los comandos
        # solo se publican con el dispositivo online: el cliente del Pico usa
        # clean_session, así que un comando publicado mientras está apagado
        # se perdería en el broker.
        self.dispositivo_online = False
        self.mqtt.on("telemetria", self.on_telemetria)
        self.mqtt.on("eventos", self.on_evento)
        self.mqtt.on("estado", self.on_estado)
        self.mqtt.on("ack", self.on_ack)
        self.nube = crear_desde_config(config, self.db, self.router,
                                       lambda: self.dispositivo_online)

    # ============================================================ manejadores
    def on_telemetria(self, _sub, payload, _retain):
        """Guarda una lectura. La telemetría nunca va diferida (QoS 0, sin cola)."""
        try:
            d = _json(payload)
        except ValueError as e:
            log.warning("telemetria invalida (%s): %r", e, payload[:120])
            return
        ts = ahora_iso()
        lid = self.db.insertar_lectura(ts, d, payload.decode("utf-8"))
        log.info("lectura #%s seq=%s T=%s H=%s lux=%s nivel=%s", lid, d.get("seq"),
                 d.get("temp"), d.get("hum"), d.get("lux"), d.get("nivel"))

    def on_evento(self, _sub, payload, _retain):
        """Guarda un evento estimando cuándo ocurrió.

        retraso = uptime_tx_s - uptime_s  (segundos que el evento pasó en la
        cola del dispositivo). ts = recepción - retraso. Los segundos son de
        tiempo SIMULADO en Wokwi (puede ir más lento que el reloj real), así
        que es una estimación; ts_recepcion guarda el instante exacto.
        """
        try:
            d = _json(payload)
        except ValueError as e:
            log.warning("evento invalido (%s): %r", e, payload[:120])
            return
        recepcion = ahora_utc()
        retraso = 0
        if isinstance(d.get("uptime_tx_s"), int) and isinstance(d.get("uptime_s"), int):
            retraso = max(0, d["uptime_tx_s"] - d["uptime_s"])
        diferido = retraso >= config.DIFERIDO_MIN_S
        ts = a_iso(recepcion - timedelta(seconds=retraso))
        tipo = str(d.get("tipo", "desconocido"))
        self.db.insertar_evento(ts, a_iso(recepcion), "dispositivo", tipo, d.get("detalle"),
                                d.get("nivel"), d.get("uptime_s"), retraso, diferido,
                                payload.decode("utf-8"))
        log.info("evento %s: %s%s", tipo, d.get("detalle"),
                 " (diferido {} s)".format(retraso) if diferido else "")

    def on_estado(self, _sub, payload, retain):
        """online/offline del dispositivo (Last Will). online -> restaurar config."""
        estado = payload.decode("utf-8", "replace").strip().lower()
        ts = ahora_iso()
        detalle = "mensaje retenido (estado previo al arranque del puente)" if retain else None
        self.db.insertar_evento(ts, ts, "broker", "estado_" + estado, detalle)
        log.info("dispositivo %s%s", estado.upper(), " (retenido)" if retain else "")
        self.dispositivo_online = estado == "online"
        if estado == "online":
            cid = self.router.restaurar_config("estado online" + (" retenido" if retain else ""))
            if cid:
                log.info("restauracion de configuracion: comando #%s", cid)

    def on_ack(self, _sub, payload, _retain):
        """ACK de un comando -> actualiza su estado en SQLite."""
        try:
            d = _json(payload)
        except ValueError as e:
            log.warning("ACK invalido (%s): %r", e, payload[:120])
            return
        if not self.router.on_ack(d, payload.decode("utf-8")):
            ts = ahora_iso()
            self.db.insertar_evento(ts, ts, "puente", "ack_desconocido",
                                    "ACK con id {} no registrado".format(d.get("id")),
                                    payload=payload.decode("utf-8"))

    # ================================================================= bucle
    def ejecutar(self):
        """Bucle principal hasta Ctrl+C."""
        log.info("base de datos: %s", config.DB_PATH)
        log.info("topico base:   %s", config.TOPIC_BASE)
        ts = ahora_iso()
        self.db.insertar_evento(ts, ts, "puente", "puente_inicio", "client_id " + self.mqtt.client_id)
        self.mqtt.iniciar()
        if self.nube is not None:
            self.nube.start()
        t_cmd = t_tiempos = 0.0
        try:
            while True:
                ahora = time.monotonic()
                if ahora - t_cmd >= PERIODO_COMANDOS_S:
                    t_cmd = ahora
                    if self.dispositivo_online:
                        self.router.procesar_pendientes(self.mqtt.publicar_comando)
                if ahora - t_tiempos >= PERIODO_TIEMPOS_S:
                    t_tiempos = ahora
                    self.router.revisar_tiempos()
                time.sleep(0.1)
        except KeyboardInterrupt:
            log.info("deteniendo puente...")
        finally:
            if self.nube is not None:
                self.nube.detener()
            self.mqtt.detener()
            ts = ahora_iso()
            self.db.insertar_evento(ts, ts, "puente", "puente_detenido", None)
            self.db.cerrar()
            log.info("puente detenido")


def _salir_por_senal(signum, _frame):
    """SIGTERM (p. ej. ``kill`` o un gestor de servicios) = Ctrl+C."""
    raise KeyboardInterrupt


def main():
    """Punto de entrada."""
    configurar_logs()
    signal.signal(signal.SIGTERM, _salir_por_senal)
    Puente().ejecutar()


if __name__ == "__main__":
    main()
