"""
umqtt_simple.py — Cliente MQTT 3.1.1 mínimo para MicroPython.

Basado en ``umqtt.simple`` de micropython-lib (licencia MIT), copiado al
proyecto porque el firmware de Wokwi no siempre lo incluye. Cambios respecto
al original (todos para que la red NUNCA congele el bucle principal):

1. ``timeout`` (segundos) en el constructor: se aplica al socket ANTES de
   ``connect()`` y se restaura después de cada ``check_msg()``. Cualquier
   lectura o escritura que tarde más lanza ``OSError`` (ETIMEDOUT).
2. ``publish(qos=1)`` tiene un plazo máximo para recibir el PUBACK; si no
   llega, lanza ``OSError`` en vez de esperar para siempre.
3. ``last_rx`` guarda el instante (ticks_ms) del último byte recibido, para
   detectar conexiones "zombis" (sin PINGRESP) desde fuera.
4. Se eliminó el soporte SSL (no se usa en este proyecto).
5. La conexión se divide en ``connect_iniciar()`` (DNS, TCP y CONNECT) y
   ``connect_comprobar()`` (espera NO bloqueante del CONNACK). Cuando el
   broker público está saturado, el CONNACK puede tardar más de 5 s; así se
   le puede dar más tiempo sin congelar el bucle. Los errores indican la
   etapa que falló: "DNS: ...", "TCP: ...", "CONNECT: ..." o "CONNACK: ...".

Uso:
    from umqtt_simple import MQTTClient
    c = MQTTClient("id", "broker.hivemq.com", 1883, keepalive=60, timeout=5)
"""

import socket
import struct
import time


class MQTTException(Exception):
    """Error de protocolo devuelto por el broker (p. ej. CONNACK != 0)."""


class MQTTClient:
    """Cliente MQTT mínimo (QoS 0 y 1) con timeouts de socket."""

    def __init__(self, client_id, server, port=1883, user=None, password=None,
                 keepalive=0, timeout=5):
        """Guarda la configuración; no abre ninguna conexión todavía.

        :param client_id: identificador único del cliente en el broker.
        :param server: host del broker.
        :param port: puerto TCP (1883 sin TLS).
        :param user: usuario (opcional).
        :param password: contraseña (opcional).
        :param keepalive: segundos de keepalive MQTT (0 = desactivado).
        :param timeout: segundos máximos por operación de socket.
        """
        self.client_id = client_id
        self.sock = None
        self.server = server
        self.port = port
        self.pid = 0
        self.cb = None
        self.user = user
        self.pswd = password
        self.keepalive = keepalive
        self.timeout = timeout
        self.lw_topic = None
        self.lw_msg = None
        self.lw_qos = 0
        self.lw_retain = False
        self.last_rx = time.ticks_ms()

    # ------------------------------------------------------------------ util
    def _send_str(self, s):
        """Escribe una cadena con prefijo de longitud de 2 bytes (formato MQTT)."""
        self.sock.write(struct.pack("!H", len(s)))
        self.sock.write(s)

    def _read(self, n):
        """Lee exactamente ``n`` bytes; lanza OSError si el socket se cerró."""
        data = self.sock.read(n)
        if data is None or len(data) < n:
            raise OSError(-1)
        self.last_rx = time.ticks_ms()
        return data

    def _recv_len(self):
        """Decodifica el campo 'remaining length' de longitud variable."""
        n = 0
        sh = 0
        while True:
            b = self._read(1)[0]
            n |= (b & 0x7F) << sh
            if not b & 0x80:
                return n
            sh += 7

    # ------------------------------------------------------------ API pública
    def set_callback(self, f):
        """Registra ``f(topic: bytes, msg: bytes)`` para mensajes entrantes."""
        self.cb = f

    def set_last_will(self, topic, msg, retain=False, qos=0):
        """Configura el Last Will; debe llamarse ANTES de ``connect()``."""
        assert 0 <= qos <= 1
        assert topic
        self.lw_topic = topic
        self.lw_msg = msg
        self.lw_qos = qos
        self.lw_retain = retain

    def connect_iniciar(self, clean_session=True):
        """Etapas 1-3 de la conexión: DNS, TCP y envío del paquete CONNECT.

        NO espera el CONNACK: después hay que llamar a ``connect_comprobar()``
        (no bloqueante) hasta que devuelva True. Así el bucle principal sigue
        funcionando aunque el broker tarde en responder.

        :raises OSError: con la etapa que falló ("DNS: ...", "TCP: ...",
            "CONNECT: ...") para saber dónde está el problema.
        """
        etapa = "DNS"
        try:
            addr = socket.getaddrinfo(self.server, self.port)[0][-1]
            etapa = "TCP"
            self.sock = socket.socket()
            self.sock.settimeout(self.timeout)
            self.sock.connect(addr)
            etapa = "CONNECT"

            premsg = bytearray(b"\x10\0\0\0\0\0")
            msg = bytearray(b"\x04MQTT\x04\x02\0\0")
            sz = 10 + 2 + len(self.client_id)
            msg[6] = clean_session << 1
            if self.user:
                sz += 2 + len(self.user) + 2 + len(self.pswd)
                msg[6] |= 0xC0
            if self.keepalive:
                assert self.keepalive < 65536
                msg[7] |= self.keepalive >> 8
                msg[8] |= self.keepalive & 0x00FF
            if self.lw_topic:
                sz += 2 + len(self.lw_topic) + 2 + len(self.lw_msg)
                msg[6] |= 0x4 | (self.lw_qos & 0x1) << 3 | (self.lw_qos & 0x2) << 3
                msg[6] |= self.lw_retain << 5

            i = 1
            while sz > 0x7F:
                premsg[i] = (sz & 0x7F) | 0x80
                sz >>= 7
                i += 1
            premsg[i] = sz

            self.sock.write(premsg, i + 2)
            self.sock.write(msg)
            self._send_str(self.client_id)
            if self.lw_topic:
                self._send_str(self.lw_topic)
                self._send_str(self.lw_msg)
            if self.user:
                self._send_str(self.user)
                self._send_str(self.pswd)
        except OSError as e:
            raise OSError("{}: {}".format(etapa, e))
        self._connack = b""

    def connect_comprobar(self):
        """Etapa 4: mira, SIN bloquear, si ya llegó el CONNACK.

        :return: False si todavía no llegó; True si el broker aceptó la conexión.
        :raises OSError: si el broker cerró la conexión.
        :raises MQTTException: si el broker rechazó la conexión (código CONNACK).
        """
        self.sock.setblocking(False)
        try:
            datos = self.sock.read(4 - len(self._connack))
        except OSError as e:
            if e.args and e.args[0] == 11:   # EAGAIN: aún no hay datos
                datos = None
            else:
                raise OSError("CONNACK: {}".format(e))
        finally:
            self.sock.settimeout(self.timeout)
        if datos is None:
            return False
        if datos == b"":
            raise OSError("CONNACK: el broker cerro la conexion")
        self.last_rx = time.ticks_ms()
        self._connack += datos
        if len(self._connack) < 4:
            return False
        resp = self._connack
        if resp[0] != 0x20 or resp[1] != 0x02:
            raise MQTTException("CONNACK invalido")
        if resp[3] != 0:
            raise MQTTException("CONNACK rechazado, codigo {}".format(resp[3]))
        return True

    def connect(self, clean_session=True, connack_timeout_ms=None):
        """Conexión completa BLOQUEANTE (DNS, TCP, CONNECT y espera del CONNACK).

        Se conserva por compatibilidad y para scripts de prueba; el firmware
        usa ``connect_iniciar()`` + ``connect_comprobar()`` para no bloquear.

        :param connack_timeout_ms: espera máxima del CONNACK (por defecto, el
            timeout del socket).
        """
        self.connect_iniciar(clean_session)
        limite = connack_timeout_ms or int(self.timeout * 1000)
        inicio = time.ticks_ms()
        while not self.connect_comprobar():
            if time.ticks_diff(time.ticks_ms(), inicio) > limite:
                raise OSError("CONNACK: sin respuesta en {} ms".format(limite))
            time.sleep_ms(20)
        return self._connack[2] & 1

    def close(self):
        """Cierra el socket sin enviar DISCONNECT (útil tras un error de red)."""
        if self.sock is not None:
            try:
                self.sock.close()
            except Exception:
                pass
            self.sock = None

    def disconnect(self):
        """Envía DISCONNECT (el broker NO publicará el Last Will) y cierra."""
        try:
            self.sock.write(b"\xe0\0")
        finally:
            self.close()

    def ping(self):
        """Envía PINGREQ; la respuesta PINGRESP se procesa en ``wait_msg``."""
        self.sock.write(b"\xc0\0")

    def publish(self, topic, msg, retain=False, qos=0, ack_timeout_ms=None):
        """Publica un mensaje.

        Con ``qos=1`` espera el PUBACK como máximo ``ack_timeout_ms``
        (por defecto, el timeout del socket) y lanza OSError si no llega.
        """
        pkt = bytearray(b"\x30\0\0\0")
        pkt[0] |= qos << 1 | retain
        sz = 2 + len(topic) + len(msg)
        if qos > 0:
            sz += 2
        assert sz < 2097152
        i = 1
        while sz > 0x7F:
            pkt[i] = (sz & 0x7F) | 0x80
            sz >>= 7
            i += 1
        pkt[i] = sz
        self.sock.write(pkt, i + 1)
        self._send_str(topic)
        if qos > 0:
            self.pid = (self.pid % 65535) + 1
            pid = self.pid
            struct.pack_into("!H", pkt, 0, pid)
            self.sock.write(pkt, 2)
        self.sock.write(msg)
        if qos == 1:
            if ack_timeout_ms is None:
                ack_timeout_ms = int(self.timeout * 1000)
            inicio = time.ticks_ms()
            while True:
                if time.ticks_diff(time.ticks_ms(), inicio) > ack_timeout_ms:
                    raise OSError(110)  # ETIMEDOUT: sin PUBACK
                op = self.wait_msg()
                if op == 0x40:
                    sz = self._read(1)
                    if sz != b"\x02":
                        raise MQTTException("PUBACK invalido")
                    rcv_pid = self._read(2)
                    rcv_pid = rcv_pid[0] << 8 | rcv_pid[1]
                    if pid == rcv_pid:
                        return
        elif qos == 2:
            raise MQTTException("QoS 2 no soportado")

    def subscribe(self, topic, qos=0):
        """Se suscribe a ``topic`` y espera el SUBACK (con timeout)."""
        assert self.cb is not None, "Falta set_callback()"
        pkt = bytearray(b"\x82\0\0\0")
        self.pid = (self.pid % 65535) + 1
        struct.pack_into("!BH", pkt, 1, 2 + 2 + len(topic) + 1, self.pid)
        self.sock.write(pkt)
        self._send_str(topic)
        self.sock.write(qos.to_bytes(1, "little"))
        inicio = time.ticks_ms()
        while True:
            if time.ticks_diff(time.ticks_ms(), inicio) > int(self.timeout * 1000):
                raise OSError(110)
            op = self.wait_msg()
            if op == 0x90:
                resp = self._read(4)
                if resp[1] != pkt[2] or resp[2] != pkt[3]:
                    raise MQTTException("SUBACK con PID distinto")
                if resp[3] == 0x80:
                    raise MQTTException(resp[3])
                return

    def wait_msg(self):
        """Lee y procesa UN paquete entrante.

        Devuelve el código de operación, o None si no había datos
        (modo no bloqueante) o si fue un PINGRESP.
        """
        res = self.sock.read(1)
        # Restaurar el modo "bloqueante con timeout" (check_msg lo desactiva).
        self.sock.settimeout(self.timeout)
        if res is None:
            return None
        if res == b"":
            raise OSError(-1)  # el broker cerró la conexión
        self.last_rx = time.ticks_ms()
        if res == b"\xd0":  # PINGRESP
            sz = self._read(1)[0]
            if sz != 0:
                raise MQTTException("PINGRESP invalido")
            return None
        op = res[0]
        if op & 0xF0 != 0x30:
            return op
        sz = self._recv_len()
        topic_len = self._read(2)
        topic_len = (topic_len[0] << 8) | topic_len[1]
        topic = self._read(topic_len)
        sz -= topic_len + 2
        pid = 0
        if op & 6:
            pid = self._read(2)
            pid = pid[0] << 8 | pid[1]
            sz -= 2
        msg = self._read(sz) if sz > 0 else b""
        self.cb(topic, msg)
        if op & 6 == 2:
            pkt = bytearray(b"\x40\x02\0\0")
            struct.pack_into("!H", pkt, 2, pid)
            self.sock.write(pkt)
        elif op & 6 == 4:
            raise MQTTException("QoS 2 no soportado")
        return op

    def check_msg(self):
        """Procesa un paquete pendiente SIN bloquear; None si no hay nada."""
        self.sock.setblocking(False)
        try:
            return self.wait_msg()
        except OSError as e:
            # Algunos puertos lanzan EAGAIN (11) en vez de devolver None.
            if e.args and e.args[0] == 11:
                self.sock.settimeout(self.timeout)
                return None
            raise
