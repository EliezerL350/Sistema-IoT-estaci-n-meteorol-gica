"""
command_router.py — Traducción, registro y envío de comandos remotos.

CONVENCIÓN DE COMANDOS EN TEXTO PLANO (para TalkBack y la línea de comandos)
---------------------------------------------------------------------------
Formato:  ``clave:valor``   (la clave no distingue mayúsculas; se ignoran
espacios alrededor). Se separa por el PRIMER ``:``, así que el valor de
``msg`` puede contener ``:``.

    Texto             JSON enviado al dispositivo                  Validación
    ---------------   -------------------------------------------  -------------------
    led:rojo          {"cmd":"set_led","valor":"rojo"}             auto off verde amarillo
                                                                   rojo azul celeste blanco
    buzzer:on|off     {"cmd":"buzzer","valor":"on"|"off"}          on / off
    umbral:35         {"cmd":"set_umbral_temp","valor":35.0}       20 .. 80 (°C)
    intervalo:10      {"cmd":"set_intervalo","valor":10}           2 .. 3600 (entero, s)
    msg:Hola profe    {"cmd":"lcd_mensaje","valor":"Hola profe"}   1 .. 32 caracteres
    config            {"cmd":"get_config","valor":null}            (sin valor)

Alias aceptados: ``lcd`` = ``msg``; los nombres largos del firmware
(``set_led``, ``set_umbral_temp``, ``set_intervalo``, ``lcd_mensaje``,
``get_config``) también funcionan como clave. También se acepta un JSON
completo ``{"cmd": ..., "valor": ...}``.

CICLO DE VIDA (tabla ``comandos``)
----------------------------------
    registrar()            -> fila 'pendiente' (o 'rechazado' si no valida)
    procesar_pendientes()  -> publica {id, cmd, valor} y pasa a 'enviado'
    on_ack()               -> 'ok' / 'error' (+ guarda config si aplica)
    revisar_tiempos()      -> 'sin_ack' / 'expirado'

El comando SIEMPRE se escribe en SQLite antes de publicarse: si el puente
se cae entre medias, el comando queda registrado como 'pendiente' y se
envía al volver (o expira).
"""

import json
import logging

log = logging.getLogger("router")

# Comandos cuyo ACK correcto actualiza la configuración guardada.
CMDS_CONFIG = ("set_led", "set_umbral_temp", "set_intervalo", "set_config")


class ErrorComando(ValueError):
    """El comando no se pudo traducir o no pasó la validación."""


class CommandRouter:
    """Traduce texto -> JSON, lo registra en SQLite y lo envía por MQTT."""

    def __init__(self, db, cfg):
        self.db = db
        self.cfg = cfg
        # Tabla de traducción: clave de texto -> (cmd del firmware, validador)
        self.tabla = {
            "led": ("set_led", self._v_led),
            "buzzer": ("buzzer", self._v_buzzer),
            "umbral": ("set_umbral_temp", self._v_umbral),
            "intervalo": ("set_intervalo", self._v_intervalo),
            "msg": ("lcd_mensaje", self._v_mensaje),
            "lcd": ("lcd_mensaje", self._v_mensaje),
            "config": ("get_config", self._v_sin_valor),
        }
        # Los nombres largos también sirven como clave.
        for _clave, (cmd, validador) in list(self.tabla.items()):
            self.tabla.setdefault(cmd, (cmd, validador))
        self.tabla["set_config"] = ("set_config", self._v_config)

    # ============================================================ validadores
    # Cada validador recibe el valor en bruto y devuelve el valor ya tipado,
    # o lanza ErrorComando.
    def _v_led(self, v):
        v = str(v).strip().lower()
        if v not in self.cfg.MODOS_LED:
            raise ErrorComando("modo de LED invalido '{}' (use: {})".format(
                v, ", ".join(self.cfg.MODOS_LED)))
        return v

    @staticmethod
    def _v_buzzer(v):
        v = str(v).strip().lower()
        if v not in ("on", "off"):
            raise ErrorComando("buzzer acepta on u off")
        return v

    def _v_umbral(self, v):
        try:
            u = float(str(v).replace(",", "."))
        except ValueError:
            raise ErrorComando("umbral no numerico: '{}'".format(v))
        if not self.cfg.UMBRAL_MIN_C <= u <= self.cfg.UMBRAL_MAX_C:
            raise ErrorComando("umbral fuera de rango ({} .. {} C)".format(
                self.cfg.UMBRAL_MIN_C, self.cfg.UMBRAL_MAX_C))
        return u

    def _v_intervalo(self, v):
        try:
            f = float(str(v).replace(",", "."))
        except ValueError:
            raise ErrorComando("intervalo no numerico: '{}'".format(v))
        if f != int(f):
            raise ErrorComando("el intervalo debe ser un entero de segundos")
        s = int(f)
        if not self.cfg.INTERVALO_MIN_S <= s <= self.cfg.INTERVALO_MAX_S:
            raise ErrorComando("intervalo fuera de rango ({} .. {} s)".format(
                self.cfg.INTERVALO_MIN_S, self.cfg.INTERVALO_MAX_S))
        return s

    def _v_mensaje(self, v):
        texto = "" if v is None else str(v).strip()
        if not texto:
            raise ErrorComando("mensaje vacio")
        if len(texto) > self.cfg.LCD_MAX_CHARS:
            raise ErrorComando("mensaje de {} caracteres (max {})".format(
                len(texto), self.cfg.LCD_MAX_CHARS))
        return texto

    @staticmethod
    def _v_sin_valor(v):
        if v not in (None, "", "?"):
            raise ErrorComando("este comando no lleva valor")
        return None

    def _v_config(self, v):
        if not isinstance(v, dict) or not v:
            raise ErrorComando("set_config requiere un objeto con umbral/intervalo/led")
        salida = {}
        if "umbral" in v:
            salida["umbral"] = self._v_umbral(v["umbral"])
        if "intervalo" in v:
            salida["intervalo"] = self._v_intervalo(v["intervalo"])
        if "led" in v:
            salida["led"] = self._v_led(v["led"])
        if not salida:
            raise ErrorComando("set_config sin claves conocidas")
        return salida

    # ============================================================ traducción
    def traducir(self, entrada):
        """Convierte texto plano o JSON en ``(cmd, valor)`` validados.

        :param entrada: ``"umbral:30"``, ``"config"``, ``'{"cmd":...}'`` o un dict.
        :raises ErrorComando: si no se reconoce o no valida.
        """
        if isinstance(entrada, dict):
            clave, valor = entrada.get("cmd"), entrada.get("valor")
        else:
            texto = str(entrada).strip()
            if not texto:
                raise ErrorComando("comando vacio")
            if texto.startswith("{"):
                try:
                    d = json.loads(texto)
                except ValueError as e:
                    raise ErrorComando("JSON invalido: {}".format(e))
                if not isinstance(d, dict):
                    raise ErrorComando("se esperaba un objeto JSON")
                clave, valor = d.get("cmd"), d.get("valor")
            elif ":" in texto:
                clave, valor = texto.split(":", 1)
                valor = valor.strip()
            else:
                clave, valor = texto, None
        clave = str(clave or "").strip().lower().rstrip("?")
        if clave not in self.tabla:
            raise ErrorComando("comando desconocido '{}' (use: led, buzzer, umbral, "
                               "intervalo, msg, config)".format(clave))
        cmd, validador = self.tabla[clave]
        return cmd, validador(valor)

    # ============================================================== registro
    def registrar(self, entrada, origen, origen_ref=None):
        """Traduce y GUARDA el comando en SQLite (antes de cualquier envío).

        :return: ``(id, estado, detalle)``; estado es 'pendiente' o 'rechazado'.
        """
        texto = entrada if isinstance(entrada, str) else json.dumps(entrada, ensure_ascii=False)
        try:
            cmd, valor = self.traducir(entrada)
        except ErrorComando as e:
            cid = self.db.insertar_comando(origen, texto, None, None, estado="rechazado",
                                           detalle=str(e), origen_ref=origen_ref)
            log.warning("comando #%s rechazado (%s): %s -> %s", cid, origen, texto, e)
            return cid, "rechazado", str(e)
        cid = self.db.insertar_comando(origen, texto, cmd, valor, origen_ref=origen_ref)
        log.info("comando #%s registrado (%s): %s -> %s %s", cid, origen, texto, cmd,
                 json.dumps(valor, ensure_ascii=False))
        return cid, "pendiente", None

    def restaurar_config(self, motivo):
        """Reenvía la última configuración confirmada (ajuste: dispositivo online).

        :return: id del comando creado, o None si no hay nada que restaurar.
        """
        conf = self.db.obtener_config()
        if not conf:
            log.info("sin configuracion guardada: no hay nada que restaurar (%s)", motivo)
            return None
        if self.db.hay_restore_reciente(self.cfg.RESTORE_VENTANA_S):
            log.info("restauracion ya en curso; se omite (%s)", motivo)
            return None
        cid, _estado, _ = self.registrar({"cmd": "set_config", "valor": conf},
                                         "auto_restore", origen_ref=motivo)
        return cid

    # ================================================================= envío
    def procesar_pendientes(self, publicar):
        """Publica los comandos pendientes.

        :param publicar: función ``publicar(payload_dict) -> bool``; False si
            no hay conexión (el comando sigue pendiente y se reintenta).
        :return: número de comandos enviados.
        """
        enviados = 0
        for fila in self.db.comandos_pendientes():
            valor = None if fila["valor"] is None else json.loads(fila["valor"])
            payload = {"id": fila["id"], "cmd": fila["cmd"], "valor": valor}
            if not publicar(payload):
                break  # sin conexión: se reintenta en la próxima vuelta
            self.db.marcar_enviado(fila["id"])
            enviados += 1
            log.info("comando #%s enviado: %s", fila["id"], json.dumps(payload, ensure_ascii=False))
        return enviados

    def on_ack(self, ack, payload_crudo):
        """Procesa un ACK ``{id, cmd, ok, detalle, config}`` del dispositivo.

        :return: True si correspondía a un comando registrado.
        """
        cid = ack.get("id")
        ok = bool(ack.get("ok"))
        detalle = ack.get("detalle")
        if not isinstance(cid, int) or self.db.obtener_comando(cid) is None:
            log.warning("ACK de un comando desconocido: %s", payload_crudo)
            return False
        self.db.registrar_ack(cid, ok, detalle, payload_crudo)
        log.info("comando #%s -> %s (%s)", cid, "ok" if ok else "error", detalle)
        if ok and ack.get("cmd") in CMDS_CONFIG and isinstance(ack.get("config"), dict):
            self.db.guardar_config(ack["config"], cid)
            log.info("configuracion guardada: %s", ack["config"])
        return True

    def revisar_tiempos(self):
        """Marca 'sin_ack' y 'expirado'. Devuelve (ids_sin_ack, ids_expirados)."""
        sin_ack = self.db.marcar_sin_ack(self.cfg.ACK_TIMEOUT_S)
        expirados = self.db.expirar_pendientes(self.cfg.PENDIENTE_EXPIRA_S)
        for cid in sin_ack:
            log.warning("comando #%s sin ACK en %s s", cid, self.cfg.ACK_TIMEOUT_S)
        for cid in expirados:
            log.warning("comando #%s expirado (sin conexion)", cid)
        return sin_ack, expirados
