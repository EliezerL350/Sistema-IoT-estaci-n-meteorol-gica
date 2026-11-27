"""
mqtt_bridge.py — Cliente MQTT del puente (paho-mqtt 2.x, CallbackAPIVersion.VERSION2).

- Se suscribe a ``<base>/telemetria``, ``<base>/eventos``, ``<base>/estado``
  y ``<base>/ack`` con QoS 1.
- Publica comandos en ``<base>/cmd`` con QoS 1.
- Tiene su propio Last Will en ``<base>/puente/estado`` (online/offline).
- Reconexión automática de paho (``reconnect_delay_set`` 1..60 s); al
  reconectar se vuelve a suscribir dentro de ``on_connect``.

Los mensajes se reparten a manejadores registrados por subtópico. Los
manejadores se ejecutan en el hilo de red de paho: deben ser rápidos y no
lanzar excepciones (se capturan aquí igualmente).
"""

import json
import logging
import secrets

import paho.mqtt.client as mqtt

log = logging.getLogger("mqtt")

SUBTOPICOS = ("telemetria", "eventos", "estado", "ack")


class PuenteMQTT:
    """Envoltura de ``paho.mqtt.client.Client`` para el puente."""

    def __init__(self, cfg, client_id=None):
        self.cfg = cfg
        self.base = cfg.TOPIC_BASE
        self.client_id = client_id or "ds8-{}-{}-puente-{}".format(
            cfg.APELLIDO, cfg.SUFIJO, secrets.token_hex(3))
        self.manejadores = {}
        self.t_estado_puente = self.topico("puente/estado")

        self.cliente = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=self.client_id,
            clean_session=True,
            protocol=mqtt.MQTTv311,
        )
        self.cliente.will_set(self.t_estado_puente, "offline", qos=1, retain=True)
        self.cliente.reconnect_delay_set(min_delay=cfg.MQTT_RECONEXION_MIN_S,
                                         max_delay=cfg.MQTT_RECONEXION_MAX_S)
        self.cliente.on_connect = self._on_connect
        self.cliente.on_disconnect = self._on_disconnect
        self.cliente.on_message = self._on_message

    def topico(self, sub):
        """``<base>/<sub>``."""
        return "{}/{}".format(self.base, sub)

    def on(self, subtopico, funcion):
        """Registra ``funcion(subtopico, payload_bytes, retain)`` para un subtópico."""
        self.manejadores[subtopico] = funcion

    # ============================================================ ciclo de vida
    def iniciar(self):
        """Conecta en segundo plano (no bloquea aunque el broker no responda)."""
        log.info("conectando a %s:%s como %s", self.cfg.MQTT_BROKER, self.cfg.MQTT_PORT,
                 self.client_id)
        self.cliente.connect_async(self.cfg.MQTT_BROKER, self.cfg.MQTT_PORT,
                                   keepalive=self.cfg.MQTT_KEEPALIVE_S)
        self.cliente.loop_start()

    def detener(self):
        """Publica 'offline' del puente, desconecta y detiene el hilo de red."""
        try:
            if self.cliente.is_connected():
                info = self.cliente.publish(self.t_estado_puente, "offline", qos=1, retain=True)
                info.wait_for_publish(timeout=3)
            self.cliente.disconnect()
        except Exception as e:  # al salir no importa si falla
            log.debug("error al desconectar: %s", e)
        self.cliente.loop_stop()

    def conectado(self):
        """True si hay sesión MQTT activa."""
        return self.cliente.is_connected()

    # ================================================================ envío
    def publicar_comando(self, payload):
        """Publica un comando JSON en ``<base>/cmd`` (QoS 1). True si se encoló."""
        if not self.cliente.is_connected():
            return False
        info = self.cliente.publish(self.topico("cmd"),
                                    json.dumps(payload, ensure_ascii=False), qos=1)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            log.warning("publish de comando fallo: %s", mqtt.error_string(info.rc))
            return False
        return True

    # ============================================================== callbacks
    def _on_connect(self, client, userdata, flags, reason_code, properties):
        """VERSION2: (client, userdata, flags, reason_code, properties)."""
        if reason_code.is_failure:
            log.error("conexion rechazada por el broker: %s", reason_code)
            return
        log.info("conectado al broker")
        client.subscribe([(self.topico(s), 1) for s in SUBTOPICOS])
        client.publish(self.t_estado_puente, "online", qos=1, retain=True)
        log.info("suscrito a %s/{%s}", self.base, ",".join(SUBTOPICOS))

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        """VERSION2: (client, userdata, disconnect_flags, reason_code, properties)."""
        if reason_code == 0:
            log.info("desconectado del broker")
        else:
            log.warning("conexion perdida (%s); paho reintentara", reason_code)

    def _on_message(self, client, userdata, msg):
        """Reparte el mensaje al manejador de su subtópico."""
        prefijo = self.base + "/"
        if not msg.topic.startswith(prefijo):
            return
        sub = msg.topic[len(prefijo):]
        funcion = self.manejadores.get(sub)
        if funcion is None:
            return
        try:
            funcion(sub, msg.payload, bool(msg.retain))
        except Exception:
            log.exception("error procesando mensaje de %s", msg.topic)
