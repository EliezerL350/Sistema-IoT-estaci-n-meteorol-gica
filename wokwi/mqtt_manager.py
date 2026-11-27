"""
mqtt_manager.py — Cliente MQTT del dispositivo, robusto ante caídas de red.

Responsabilidades
- Conectar al broker (con Last Will), suscribirse a ``<base>/cmd`` y
  publicar ``online`` (retenido) en ``<base>/estado``.
- En cada ``update(now)``: procesar mensajes entrantes con ``check_msg()``
  (no bloqueante), enviar PINGREQ por keepalive y vaciar la cola de
  pendientes.
- Cualquier OSError/excepción de red -> cerrar socket, emitir
  ``mqtt {"conectado": False}`` y reintentar con backoff exponencial.
- Mensajes entrantes en ``cmd``: se decodifican como JSON y se emite el
  evento ``comando``; si el JSON es inválido, ``comando_invalido``.

Tópicos (base = config.TOPIC_BASE, p. ej. ds8/lopez-q7m3/estacion)
    <base>/telemetria  QoS 0   dispositivo -> puente
    <base>/estado      QoS 1   retenido, "online" / "offline" (Last Will)
    <base>/eventos     QoS 1   dispositivo -> puente
    <base>/cmd         QoS 1   puente -> dispositivo (suscripción)
    <base>/ack         QoS 1   dispositivo -> puente

Conexión en dos tiempos (el bucle NUNCA espera al broker):
    1. ``connect_iniciar()``: DNS + TCP + envío de CONNECT (como máximo
       MQTT_SOCKET_TIMEOUT_S para el TCP).
    2. En cada vuelta, ``connect_comprobar()`` mira sin bloquear si llegó el
       CONNACK, hasta MQTT_CONNACK_TIMEOUT_S (20 s). Mientras tanto los
       sensores, el LCD, el LED y el botón siguen funcionando.
    El broker público de HiveMQ, cuando está saturado, retrasa o rechaza
    conexiones nuevas; con 5 s de espera fallaba siempre con ETIMEDOUT.

Límite de bloqueo: el TCP y ``publish(qos=1)`` pueden tardar como máximo
``MQTT_SOCKET_TIMEOUT_S`` (salvo la resolución DNS, que depende del driver).
La cola de pendientes evita perder eventos/ACK durante una caída.
"""

import time
import ujson as json
from umqtt_simple import MQTTClient


class MQTTManager:
    """Envoltura de MQTTClient con reconexión, backoff y cola de pendientes."""

    def __init__(self, bus, client_id, cfg, uptime_fn=None):
        """
        :param uptime_fn: función sin argumentos que devuelve el uptime en s.
            Si se indica, a cada payload dict se le añade ``uptime_tx_s``
            (uptime en el MOMENTO DEL ENVÍO). El puente calcula el retraso
            de un mensaje diferido como ``uptime_tx_s - uptime_s``.
        """
        self.bus = bus
        self.uptime_fn = uptime_fn
        self.client_id = client_id
        self.base = cfg.TOPIC_BASE
        self.broker = cfg.MQTT_BROKER
        self.port = cfg.MQTT_PORT
        self.keepalive = cfg.MQTT_KEEPALIVE_S
        self.timeout = cfg.MQTT_SOCKET_TIMEOUT_S
        self.backoff_min = cfg.MQTT_BACKOFF_MIN_MS
        self.backoff_max = cfg.MQTT_BACKOFF_MAX_MS
        self.cola_max = cfg.MQTT_COLA_MAX
        self.connack_timeout_ms = int(getattr(cfg, "MQTT_CONNACK_TIMEOUT_S", 20) * 1000)
        self._pendiente = None         # cliente esperando el CONNACK
        self._t_inicio = 0
        self.backoff = self.backoff_min
        self.cliente = None
        self.conectado = False
        self.pendientes = []           # [(subtopico, datos, qos, retain)]
        self._t_proximo = time.ticks_ms()
        self._t_ping = time.ticks_ms()
        self.t_cmd = self.topico("cmd")

    def topico(self, sub):
        """Tópico completo: ``<base>/<sub>`` en bytes."""
        return "{}/{}".format(self.base, sub).encode()

    # ------------------------------------------------------------ conexión
    def _iniciar_conexion(self, ahora):
        """Paso 1: DNS + TCP + CONNECT. Lanza excepción si falla."""
        print("[MQTT] conectando a {}:{} como {}".format(self.broker, self.port, self.client_id))
        c = MQTTClient(self.client_id, self.broker, self.port,
                       keepalive=self.keepalive, timeout=self.timeout)
        c.set_callback(self._on_mensaje)
        c.set_last_will(self.topico("estado"), b"offline", retain=True, qos=1)
        try:
            c.connect_iniciar(clean_session=True)
        except Exception:
            c.close()
            raise
        self._pendiente = c
        self._t_inicio = ahora
        print("[MQTT] TCP abierto en {} ms; esperando CONNACK (max {} s)...".format(
            time.ticks_diff(time.ticks_ms(), ahora), self.connack_timeout_ms // 1000))

    def _esperar_connack(self, ahora):
        """Paso 2 (cada vuelta): ¿llegó el CONNACK? Si sí, suscribirse y anunciarse."""
        c = self._pendiente
        if not c.connect_comprobar():
            espera = time.ticks_diff(ahora, self._t_inicio)
            if espera > self.connack_timeout_ms:
                raise OSError("CONNACK: sin respuesta en {} s (broker saturado o "
                              "inaccesible)".format(espera // 1000))
            return
        print("[MQTT] CONNACK recibido en {} ms".format(time.ticks_diff(ahora, self._t_inicio)))
        self._pendiente = None
        try:
            c.subscribe(self.t_cmd, qos=1)
            c.publish(self.topico("estado"), b"online", retain=True, qos=1)
        except Exception as e:
            c.close()
            raise OSError("SUBSCRIBE/online: {}".format(e))
        self.cliente = c
        self.conectado = True
        self.backoff = self.backoff_min
        self._t_ping = ahora
        print("[MQTT] conectado; suscrito a", self.t_cmd.decode())
        self.bus.emit("mqtt", {"conectado": True})

    def _perder_conexion(self, ahora, motivo):
        """Cierra el socket y programa un reintento con backoff."""
        print("[MQTT] desconectado: {} -> reintento en {} ms".format(motivo, self.backoff))
        if self.cliente is not None:
            self.cliente.close()
        if self._pendiente is not None:
            self._pendiente.close()
        self.cliente = None
        self._pendiente = None
        estaba = self.conectado
        self.conectado = False
        self._t_proximo = time.ticks_add(ahora, self.backoff)
        self.backoff = min(self.backoff * 2, self.backoff_max)
        if estaba:
            self.bus.emit("mqtt", {"conectado": False})

    def desconectar_por_wifi(self):
        """La Wi-Fi cayó: se suelta el socket sin esperar a que falle."""
        if self.conectado or self.cliente is not None or self._pendiente is not None:
            self._perder_conexion(time.ticks_ms(), "sin wifi")
            # Reintentar en cuanto vuelva la Wi-Fi.
            self.backoff = self.backoff_min
            self._t_proximo = time.ticks_ms()

    # ------------------------------------------------------------ recepción
    def _on_mensaje(self, topic, msg):
        """Callback de umqtt (se ejecuta dentro de check_msg, no en IRQ)."""
        if topic != self.t_cmd:
            return
        try:
            datos = json.loads(msg)
            if not isinstance(datos, dict) or "cmd" not in datos:
                raise ValueError("falta 'cmd'")
            self.bus.emit("comando", datos)
        except Exception as e:
            self.bus.emit("comando_invalido", {"detalle": str(e),
                                               "crudo": msg.decode()[:80]})

    # ------------------------------------------------------------ envío
    def publicar(self, sub, datos, qos=0, retain=False, encolar=False):
        """Publica ``datos`` (dict -> JSON, o str/bytes) en ``<base>/<sub>``.

        :param encolar: si no se puede enviar ahora (sin conexión o error),
            se guarda en la cola de pendientes (máx. MQTT_COLA_MAX; se
            descarta el más antiguo). Úsalo para eventos y ACK, NO para
            telemetría (un dato viejo no aporta).
        :return: True si se envió.
        """
        if self.conectado:
            try:
                self.cliente.publish(self.topico(sub), self._serializar(datos),
                                     retain=retain, qos=qos)
                return True
            except Exception as e:
                self._perder_conexion(time.ticks_ms(), "publish: {}".format(e))
        if encolar:
            if len(self.pendientes) >= self.cola_max:
                self.pendientes.pop(0)
            # Se guarda SIN serializar: uptime_tx_s se pone al enviarlo.
            self.pendientes.append((sub, datos, qos, retain))
        return False

    def _serializar(self, datos):
        """dict -> JSON en bytes (añadiendo uptime_tx_s); str -> bytes."""
        if isinstance(datos, dict):
            if self.uptime_fn is not None:
                datos["uptime_tx_s"] = self.uptime_fn()
            return json.dumps(datos).encode()
        if isinstance(datos, str):
            return datos.encode()
        return datos

    def _vaciar_pendientes(self):
        """Envía lo acumulado durante la desconexión (de a uno por vuelta)."""
        if self.pendientes and self.conectado:
            sub, datos, qos, retain = self.pendientes[0]
            try:
                self.cliente.publish(self.topico(sub), self._serializar(datos),
                                     retain=retain, qos=qos)
                self.pendientes.pop(0)
            except Exception as e:
                self._perder_conexion(time.ticks_ms(), "pendiente: {}".format(e))

    # ------------------------------------------------------------ bucle
    def update(self, ahora, wifi_ok):
        """Llamar en cada vuelta del bucle. Nunca lanza excepciones."""
        if not wifi_ok:
            if self.conectado or self._pendiente is not None:
                self.desconectar_por_wifi()
            return
        if not self.conectado:
            try:
                if self._pendiente is not None:
                    self._esperar_connack(ahora)
                elif time.ticks_diff(ahora, self._t_proximo) >= 0:
                    self._iniciar_conexion(ahora)
            except Exception as e:
                self._perder_conexion(ahora, "connect: {}".format(e))
            return
        try:
            # Procesa como máximo unos pocos paquetes por vuelta.
            for _ in range(5):
                if self.cliente.check_msg() is None:
                    break
            # Keepalive: PINGREQ a la mitad del periodo.
            if time.ticks_diff(ahora, self._t_ping) >= self.keepalive * 500:
                self._t_ping = ahora
                self.cliente.ping()
            # Conexión "zombi": nada recibido en 1,5 x keepalive.
            if time.ticks_diff(ahora, self.cliente.last_rx) > self.keepalive * 1500:
                raise OSError("sin respuesta del broker")
        except Exception as e:
            self._perder_conexion(ahora, "check_msg: {}".format(e))
            return
        self._vaciar_pendientes()
