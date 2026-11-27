"""
thingspeak_client.py — Integración del puente con ThingSpeak.

Tres piezas:

ThingSpeakClient
    Llamadas HTTP a la API REST (solo biblioteca estándar: urllib).
      escribir()          POST /update.json                       (Write API Key del canal)
      talkback_listar()   GET  /talkbacks/<id>/commands.json      (TalkBack API Key)
      talkback_borrar()   DELETE /talkbacks/<id>/commands/<cid>.json
      talkback_agregar()  POST /talkbacks/<id>/commands.json      (para pruebas)

SincronizadorNube
    La política de uso:
    * ESCRITURA: como máximo una cada THINGSPEAK_INTERVALO_S (20 s; la
      licencia gratuita admite 1 cada 15 s). Envía la lectura más reciente
      no enviada, con ``created_at`` = marca del puente, y la marca como
      enviada en SQLite (columna lecturas.ts_thingspeak). Si cambia el
      estado online/offline del dispositivo y no hay lectura nueva, envía
      solo el campo 7 para que el panel lo refleje.
    * TALKBACK: cada TALKBACK_INTERVALO_S lee la cola SIN consumirla,
      registra cada comando en SQLite (origen 'talkback', origen_ref
      'tb:<id>') y DESPUÉS lo borra de la cola. Si el borrado falla, en la
      siguiente lectura el comando aparece otra vez, se detecta por su
      origen_ref y no se duplica: ningún comando se pierde.

      Por qué no se usa "Execute Next Command": esa llamada devuelve el
      comando y lo saca de la cola en el mismo paso. Si la respuesta se
      pierde (corte de red, cierre del puente), el comando desaparece sin
      quedar registrado. MathWorks recomienda leer y luego eliminar.

HiloNube
    Ejecuta el sincronizador en un hilo propio para que una petición HTTP
    lenta (hasta THINGSPEAK_TIMEOUT_S) no retrase el envío de comandos MQTT.

Mapeo de campos del canal
    field1 Temperatura (°C)        field5 Nivel: -2 frío extremo, -1 frío, 0 normal,
                                          1 precaución, 2 alerta
    field2 Humedad (%)             field6 Umbral (°C)
    field3 Luz (lux)               field7 Dispositivo online (1/0)
    field4 Luz (%)                 field8 Buzzer sonando (1/0)
    status "nivel=... led=... buzzer=... seq=..."

Uso como herramienta de comprobación (desde la raíz del repositorio):
    python bridge/thingspeak_client.py estado
    python bridge/thingspeak_client.py probar
    python bridge/thingspeak_client.py agregar "led:rojo"
    python bridge/thingspeak_client.py listar
"""

import argparse
import json
import logging
import sys
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

log = logging.getLogger("nube")

USER_AGENT = "ds8-estacion-puente/1.0"
NIVEL_NUM = {"frio_extremo": -2, "frio": -1, "normal": 0, "precaucion": 1, "alerta": 2}
BUZZER_SONANDO = ("on", "alarma")


class ErrorThingSpeak(Exception):
    """ThingSpeak respondió, pero rechazó la petición."""

    def __init__(self, mensaje, codigo=None):
        super().__init__(mensaje)
        self.codigo = codigo


class ErrorRed(Exception):
    """No se pudo hablar con ThingSpeak (DNS, conexión, timeout)."""


MENSAJES_HTTP = {
    400: "peticion mal formada",
    401: "API key incorrecta",
    402: "limite de mensajes de la licencia agotado",
    404: "ID inexistente (revisa THINGSPEAK_CANAL_ID / TALKBACK_ID)",
    429: "demasiadas peticiones; hay que esperar",
}


class ThingSpeakClient:
    """Cliente mínimo de la API REST de ThingSpeak."""

    def __init__(self, url_base, write_key="", talkback_id="", talkback_key="", timeout=10):
        self.url_base = url_base.rstrip("/")
        self.write_key = write_key
        self.talkback_id = str(talkback_id)
        self.talkback_key = talkback_key
        self.timeout = timeout

    def _http(self, metodo, ruta, query=None, form=None):
        """Hace la petición y devuelve ``(status, cuerpo_texto)``.

        :raises ErrorRed: si no hay respuesta HTTP.
        """
        url = self.url_base + ruta
        if query:
            url += "?" + urlencode(query)
        cabeceras = {"User-Agent": USER_AGENT}
        datos = None
        if form is not None:
            datos = urlencode(form).encode("utf-8")
            cabeceras["Content-Type"] = "application/x-www-form-urlencoded"
        req = Request(url, data=datos, method=metodo, headers=cabeceras)
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")
        except (URLError, OSError) as e:
            raise ErrorRed(str(getattr(e, "reason", e)))

    @staticmethod
    def _verificar(status, cuerpo, que):
        if status != 200:
            raise ErrorThingSpeak("{}: HTTP {} ({})".format(
                que, status, MENSAJES_HTTP.get(status, cuerpo[:80])), status)

    # ============================================================ canal
    def escribir(self, campos, created_at=None, status=None):
        """Escribe una entrada en el canal. Devuelve el entry_id.

        :param campos: {numero_de_campo: valor}; los valores None se omiten.
        :raises ErrorThingSpeak: incluido el caso "0" (ThingSpeak responde 0
            cuando rechaza la escritura, típicamente por escribir antes de 15 s).
        """
        form = {"api_key": self.write_key}
        for n, v in campos.items():
            if v is not None:
                form["field{}".format(n)] = v
        if created_at:
            form["created_at"] = created_at
        if status:
            form["status"] = status[:255]
        st, cuerpo = self._http("POST", "/update.json", form=form)
        self._verificar(st, cuerpo, "escritura")
        texto = cuerpo.strip()
        if texto in ("", "0", "-1"):
            raise ErrorThingSpeak("escritura rechazada (respuesta '{}'); ¿menos de 15 s desde "
                                  "la anterior o created_at repetido?".format(texto), 0)
        try:
            entry_id = json.loads(texto).get("entry_id")
        except (ValueError, AttributeError):
            raise ErrorThingSpeak("respuesta inesperada: {}".format(texto[:80]))
        if not entry_id:
            raise ErrorThingSpeak("escritura sin entry_id: {}".format(texto[:80]), 0)
        return entry_id

    # ========================================================== TalkBack
    def _ruta_tb(self, sufijo=""):
        return "/talkbacks/{}/commands{}.json".format(self.talkback_id, sufijo)

    def talkback_listar(self):
        """Comandos en la cola (NO los consume), ordenados por posición."""
        st, cuerpo = self._http("GET", self._ruta_tb(), query={"api_key": self.talkback_key})
        self._verificar(st, cuerpo, "TalkBack listar")
        texto = cuerpo.strip()
        if not texto:
            return []
        datos = json.loads(texto)
        if isinstance(datos, dict):  # cola vacía puede venir como {}
            datos = [datos] if datos.get("id") else []
        return sorted(datos, key=lambda c: (c.get("position") or 0, c.get("id") or 0))

    def talkback_borrar(self, comando_id):
        """Elimina un comando de la cola por su id."""
        st, cuerpo = self._http("DELETE", self._ruta_tb("/{}".format(comando_id)),
                                query={"api_key": self.talkback_key})
        self._verificar(st, cuerpo, "TalkBack borrar #{}".format(comando_id))

    def talkback_agregar(self, texto):
        """Añade un comando al final de la cola (máx. 255 caracteres). Devuelve su id."""
        if len(texto) > 255:
            raise ErrorThingSpeak("TalkBack admite como maximo 255 caracteres")
        st, cuerpo = self._http("POST", self._ruta_tb(),
                                form={"api_key": self.talkback_key, "command_string": texto})
        self._verificar(st, cuerpo, "TalkBack agregar")
        return json.loads(cuerpo).get("id")


class SincronizadorNube:
    """Decide cuándo escribir en el canal y cuándo leer TalkBack."""

    BACKOFF_MAX_S = 300

    def __init__(self, cfg, db, router, cliente, online_fn):
        """
        :param online_fn: función sin argumentos -> estado online del dispositivo.
        """
        self.cfg = cfg
        self.db = db
        self.router = router
        self.cliente = cliente
        self.online_fn = online_fn
        self.escritura = cfg.THINGSPEAK_HABILITADO
        self.talkback = cfg.TALKBACK_HABILITADO
        self._t_escritura = 0.0
        self._t_talkback = 0.0
        self._backoff_escritura = cfg.THINGSPEAK_INTERVALO_S
        self._backoff_talkback = cfg.TALKBACK_INTERVALO_S
        self._online_enviado = None   # último valor del campo 7 enviado
        self.escrituras_ok = 0

    # ============================================================ escritura
    def _campos(self, fila, online):
        return {
            1: fila["temp"],
            2: fila["hum"],
            3: fila["lux"],
            4: fila["luz_pct"],
            5: NIVEL_NUM.get(fila["nivel"]),
            6: fila["umbral"],
            7: 1 if online else 0,
            8: 1 if fila["buzzer"] in BUZZER_SONANDO else 0,
        }

    def _escribir(self, ahora):
        online = bool(self.online_fn())
        fila = self.db.lectura_para_thingspeak()
        if fila is None and online == self._online_enviado:
            # Nada nuevo: se vuelve a mirar en 2 s sin gastar mensajes.
            self._t_escritura = ahora + 2
            return
        try:
            if fila is not None:
                entry = self.cliente.escribir(
                    self._campos(fila, online), created_at=fila["ts"],
                    status="nivel={} led={} buzzer={} seq={}".format(
                        fila["nivel"], fila["led"], fila["buzzer"], fila["seq"]))
                self.db.marcar_thingspeak(fila["id"])
                log.info("ThingSpeak entrada %s <- lectura #%s (T=%s H=%s nivel=%s)", entry,
                         fila["id"], fila["temp"], fila["hum"], fila["nivel"])
            else:
                entry = self.cliente.escribir({7: 1 if online else 0},
                                              status="dispositivo {}".format(
                                                  "online" if online else "offline"))
                log.info("ThingSpeak entrada %s <- dispositivo %s", entry,
                         "online" if online else "offline")
            self._online_enviado = online
            self.escrituras_ok += 1
            self._backoff_escritura = self.cfg.THINGSPEAK_INTERVALO_S
            self._t_escritura = ahora + self.cfg.THINGSPEAK_INTERVALO_S
        except ErrorThingSpeak as e:
            # Rechazo: se respeta el intervalo (un reintento inmediato volvería a fallar).
            espera = self.cfg.THINGSPEAK_INTERVALO_S
            if e.codigo in (401, 402, 404):
                espera = self.BACKOFF_MAX_S
            log.warning("ThingSpeak: %s (reintento en %s s)", e, espera)
            self._t_escritura = ahora + espera
        except ErrorRed as e:
            espera = self._backoff_escritura
            self._backoff_escritura = min(self._backoff_escritura * 2, self.BACKOFF_MAX_S)
            log.warning("ThingSpeak sin conexion: %s (reintento en %s s)", e, espera)
            self._t_escritura = ahora + espera

    # ============================================================== TalkBack
    def _leer_talkback(self, ahora):
        try:
            cola = self.cliente.talkback_listar()
            for cmd in cola:
                ref = "tb:{}".format(cmd.get("id"))
                texto = str(cmd.get("command_string", ""))
                if self.db.existe_origen_ref("talkback", ref):
                    log.info("TalkBack %s ya registrado; solo se borra de la cola", ref)
                else:
                    cid, estado, detalle = self.router.registrar(texto, "talkback", ref)
                    log.info("TalkBack %s '%s' -> comando #%s (%s%s)", ref, texto, cid, estado,
                             ": " + detalle if detalle else "")
                # Solo se borra DESPUÉS de haberlo guardado en SQLite.
                self.cliente.talkback_borrar(cmd.get("id"))
            self._backoff_talkback = self.cfg.TALKBACK_INTERVALO_S
            self._t_talkback = ahora + self.cfg.TALKBACK_INTERVALO_S
        except (ErrorThingSpeak, ErrorRed, ValueError) as e:
            espera = self._backoff_talkback
            if isinstance(e, ErrorThingSpeak) and e.codigo in (401, 404):
                espera = self.BACKOFF_MAX_S
            else:
                self._backoff_talkback = min(self._backoff_talkback * 2, self.BACKOFF_MAX_S)
            log.warning("TalkBack: %s (reintento en %s s)", e, espera)
            self._t_talkback = ahora + espera

    # ================================================================ ciclo
    def paso(self, ahora=None):
        """Ejecuta lo que toque en este instante (``time.monotonic()``)."""
        ahora = time.monotonic() if ahora is None else ahora
        if self.escritura and ahora >= self._t_escritura:
            self._escribir(ahora)
        if self.talkback and ahora >= self._t_talkback:
            self._leer_talkback(ahora)


class HiloNube(threading.Thread):
    """Hilo que ejecuta el sincronizador hasta que se llama a ``detener()``."""

    def __init__(self, sincronizador):
        super().__init__(name="nube", daemon=True)
        self.sinc = sincronizador
        self._parar = threading.Event()

    def run(self):
        log.info("hilo de ThingSpeak iniciado (escritura=%s, talkback=%s)",
                 self.sinc.escritura, self.sinc.talkback)
        while not self._parar.is_set():
            try:
                self.sinc.paso()
            except Exception:
                log.exception("error inesperado en el hilo de ThingSpeak (se continua)")
            self._parar.wait(0.5)

    def detener(self):
        """Pide al hilo que termine y espera como máximo el timeout HTTP."""
        self._parar.set()
        self.join(timeout=self.sinc.cfg.THINGSPEAK_TIMEOUT_S + 1)


def crear_desde_config(cfg, db, router, online_fn):
    """Construye el hilo según la configuración; None si no hay nada habilitado.

    Comprueba que estén las claves necesarias y explica cuál falta.
    """
    faltan = []
    if cfg.THINGSPEAK_HABILITADO and not cfg.THINGSPEAK_WRITE_KEY:
        faltan.append("THINGSPEAK_WRITE_KEY")
    if cfg.TALKBACK_HABILITADO and not (cfg.TALKBACK_ID and cfg.TALKBACK_KEY):
        faltan.append("TALKBACK_ID / TALKBACK_KEY")
    if faltan:
        log.error("ThingSpeak habilitado pero falta en bridge/.env: %s", ", ".join(faltan))
        return None
    if not (cfg.THINGSPEAK_HABILITADO or cfg.TALKBACK_HABILITADO):
        log.info("ThingSpeak deshabilitado (THINGSPEAK_HABILITADO / TALKBACK_HABILITADO)")
        return None
    cliente = ThingSpeakClient(cfg.THINGSPEAK_URL, cfg.THINGSPEAK_WRITE_KEY, cfg.TALKBACK_ID,
                               cfg.TALKBACK_KEY, cfg.THINGSPEAK_TIMEOUT_S)
    return HiloNube(SincronizadorNube(cfg, db, router, cliente, online_fn))


# ============================================================ herramienta CLI
def _cli(argv=None):
    """Comprobaciones manuales de claves y de TalkBack."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import config as cfg

    p = argparse.ArgumentParser(description="Comprobaciones de ThingSpeak/TalkBack.")
    sub = p.add_subparsers(dest="accion", required=True)
    sub.add_parser("estado", help="muestra la configuracion leida (claves ocultas)")
    sub.add_parser("probar", help="escribe una entrada de prueba (solo status) en el canal")
    sub.add_parser("listar", help="lista la cola de TalkBack sin consumirla")
    sp = sub.add_parser("agregar", help="agrega un comando de texto a la cola de TalkBack")
    sp.add_argument("texto")
    args = p.parse_args(argv)

    def oculto(v):
        return (v[:3] + "..." + v[-2:]) if len(v) > 6 else ("(vacia)" if not v else "***")

    c = ThingSpeakClient(cfg.THINGSPEAK_URL, cfg.THINGSPEAK_WRITE_KEY, cfg.TALKBACK_ID,
                         cfg.TALKBACK_KEY, cfg.THINGSPEAK_TIMEOUT_S)
    try:
        if args.accion == "estado":
            print("URL              :", cfg.THINGSPEAK_URL)
            print("Escritura        :", cfg.THINGSPEAK_HABILITADO, "| canal", cfg.THINGSPEAK_CANAL_ID or "(vacio)",
                  "| write key", oculto(cfg.THINGSPEAK_WRITE_KEY), "| cada", cfg.THINGSPEAK_INTERVALO_S, "s")
            print("TalkBack         :", cfg.TALKBACK_HABILITADO, "| id", cfg.TALKBACK_ID or "(vacio)",
                  "| key", oculto(cfg.TALKBACK_KEY), "| cada", cfg.TALKBACK_INTERVALO_S, "s")
        elif args.accion == "probar":
            entry = c.escribir({}, status="prueba de conexion desde el puente")
            print("OK: entrada", entry, "creada en el canal", cfg.THINGSPEAK_CANAL_ID)
        elif args.accion == "listar":
            cola = c.talkback_listar()
            if not cola:
                print("La cola de TalkBack esta vacia.")
            for cmd in cola:
                print("#{} pos {} creado {}: {}".format(cmd.get("id"), cmd.get("position"),
                                                        cmd.get("created_at"), cmd.get("command_string")))
        elif args.accion == "agregar":
            print("OK: comando TalkBack", c.talkback_agregar(args.texto), "en cola")
    except (ErrorThingSpeak, ErrorRed) as e:
        print("ERROR:", e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(_cli())
