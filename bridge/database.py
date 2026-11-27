"""
database.py — Acceso a SQLite del puente.

- Crea/actualiza el esquema ejecutando ``sql/schema.sql`` al abrir.
- Una sola conexión compartida entre el hilo de paho-mqtt y el hilo
  principal, protegida con un ``threading.RLock`` (sqlite3 no permite usar
  una conexión desde varios hilos a la vez).
- Modo WAL: otro proceso (``query_history.py``, ``enviar_comando.py``)
  puede leer/escribir mientras el puente está corriendo.
- Todas las marcas de tiempo se generan con :func:`ahora_iso` (UTC, ``Z``).
"""

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

FORMATO_TS = "%Y-%m-%dT%H:%M:%SZ"


def ahora_utc():
    """Fecha y hora actual en UTC (datetime con zona)."""
    return datetime.now(timezone.utc)


def a_iso(dt):
    """datetime -> 'YYYY-MM-DDTHH:MM:SSZ' en UTC."""
    return dt.astimezone(timezone.utc).strftime(FORMATO_TS)


def ahora_iso():
    """Marca de tiempo oficial del sistema (UTC, ISO 8601)."""
    return a_iso(ahora_utc())


def hace_iso(segundos):
    """Marca de tiempo de hace ``segundos`` segundos."""
    return a_iso(ahora_utc() - timedelta(seconds=segundos))


class Database:
    """Operaciones de alto nivel sobre la base de datos de la estación."""

    def __init__(self, ruta_db, ruta_schema):
        """Abre (o crea) la base de datos y aplica el esquema."""
        self.ruta = str(ruta_db)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.ruta, check_same_thread=False,
                                    isolation_level=None, timeout=10)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA busy_timeout=5000")
            self.conn.executescript(open(ruta_schema, encoding="utf-8").read())

    def cerrar(self):
        """Cierra la conexión."""
        with self._lock:
            self.conn.close()

    def _ejecutar(self, sql, params=()):
        with self._lock:
            return self.conn.execute(sql, params)

    def consultar(self, sql, params=()):
        """Ejecuta un SELECT y devuelve una lista de sqlite3.Row."""
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    # ================================================================ lecturas
    def insertar_lectura(self, ts, d, payload):
        """Guarda una lectura de telemetría. Devuelve el id."""
        cur = self._ejecutar(
            """INSERT INTO lecturas (ts, seq, temp, hum, luz_raw, lux, luz_pct, luz_nivel,
                                     nivel, umbral, led, buzzer, dht_ok, uptime_s, payload)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ts, d.get("seq"), d.get("temp"), d.get("hum"), d.get("luz_raw"), d.get("lux"),
             d.get("luz_pct"), d.get("luz_nivel"), d.get("nivel"), d.get("umbral"),
             d.get("led"), d.get("buzzer"), 1 if d.get("dht_ok", True) else 0,
             d.get("uptime_s"), payload))
        return cur.lastrowid

    # ================================================================= eventos
    def insertar_evento(self, ts, ts_recepcion, origen, tipo, detalle=None, nivel=None,
                        uptime_s=None, retraso_s=0, diferido=False, payload=None):
        """Guarda un evento. Devuelve el id."""
        cur = self._ejecutar(
            """INSERT INTO eventos (ts, ts_recepcion, origen, tipo, detalle, nivel,
                                    uptime_s, retraso_s, diferido, payload)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ts, ts_recepcion, origen, tipo, detalle, nivel, uptime_s, int(retraso_s),
             1 if diferido else 0, payload))
        return cur.lastrowid

    # ================================================================ comandos
    def insertar_comando(self, origen, texto_original, cmd, valor, estado="pendiente",
                         detalle=None, origen_ref=None):
        """Registra un comando ANTES de enviarlo. Devuelve su id (el que viaja por MQTT)."""
        cur = self._ejecutar(
            """INSERT INTO comandos (ts_creado, origen, origen_ref, texto_original,
                                     cmd, valor, estado, detalle)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (ahora_iso(), origen, origen_ref, texto_original, cmd,
             None if valor is None else json.dumps(valor, ensure_ascii=False),
             estado, detalle))
        return cur.lastrowid

    def obtener_comando(self, cid):
        """Fila del comando ``cid`` o None."""
        filas = self.consultar("SELECT * FROM comandos WHERE id = ?", (cid,))
        return filas[0] if filas else None

    def comandos_pendientes(self, limite=20):
        """Comandos en estado 'pendiente' en orden de envío.

        Primero los de restauración automática y después el resto por
        antigüedad: así un comando del usuario registrado mientras el
        dispositivo estaba apagado se aplica DESPUÉS de la restauración y
        no queda pisado por ella.
        """
        return self.consultar(
            "SELECT * FROM comandos WHERE estado = 'pendiente' "
            "ORDER BY (origen = 'auto_restore') DESC, id LIMIT ?", (limite,))

    def marcar_enviado(self, cid):
        """pendiente -> enviado."""
        self._ejecutar("UPDATE comandos SET estado = 'enviado', ts_enviado = ? "
                       "WHERE id = ? AND estado = 'pendiente'", (ahora_iso(), cid))

    def registrar_ack(self, cid, ok, detalle, ack_payload):
        """Aplica el ACK: -> ok / error. Acepta ACK tardíos (estado sin_ack).

        :return: True si el comando existía.
        """
        cur = self._ejecutar(
            """UPDATE comandos SET estado = ?, detalle = ?, ts_ack = ?, ack_payload = ?
               WHERE id = ? AND estado IN ('enviado', 'sin_ack', 'pendiente')""",
            ("ok" if ok else "error", detalle, ahora_iso(), ack_payload, cid))
        return cur.rowcount > 0

    def marcar_sin_ack(self, timeout_s):
        """enviado hace más de ``timeout_s`` sin ACK -> sin_ack. Devuelve ids afectados."""
        limite = hace_iso(timeout_s)
        with self._lock:
            ids = [r["id"] for r in self.conn.execute(
                "SELECT id FROM comandos WHERE estado = 'enviado' AND ts_enviado < ?",
                (limite,))]
            if ids:
                self.conn.execute(
                    "UPDATE comandos SET estado = 'sin_ack', detalle = 'sin ACK en {} s' "
                    "WHERE id IN ({})".format(timeout_s, ",".join("?" * len(ids))), ids)
        return ids

    def expirar_pendientes(self, expira_s):
        """pendiente hace más de ``expira_s`` -> expirado. Devuelve ids afectados."""
        limite = hace_iso(expira_s)
        with self._lock:
            ids = [r["id"] for r in self.conn.execute(
                "SELECT id FROM comandos WHERE estado = 'pendiente' AND ts_creado < ?",
                (limite,))]
            if ids:
                self.conn.execute(
                    "UPDATE comandos SET estado = 'expirado', "
                    "detalle = 'dispositivo offline o broker no disponible' "
                    "WHERE id IN ({})".format(",".join("?" * len(ids))), ids)
        return ids

    def hay_restore_reciente(self, ventana_s):
        """True si hay un auto_restore pendiente/enviado creado hace < ventana_s."""
        filas = self.consultar(
            "SELECT 1 FROM comandos WHERE origen = 'auto_restore' "
            "AND estado IN ('pendiente', 'enviado') AND ts_creado >= ? LIMIT 1",
            (hace_iso(ventana_s),))
        return bool(filas)

    # ========================================================== configuración
    def guardar_config(self, config, comando_id):
        """Guarda umbral/intervalo/led confirmados por un ACK."""
        ts = ahora_iso()
        with self._lock:
            for clave in ("umbral", "intervalo", "led"):
                if clave in config:
                    self.conn.execute(
                        """INSERT INTO config_dispositivo (clave, valor, actualizado_en, comando_id)
                           VALUES (?, ?, ?, ?)
                           ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor,
                               actualizado_en = excluded.actualizado_en,
                               comando_id = excluded.comando_id""",
                        (clave, json.dumps(config[clave]), ts, comando_id))

    def obtener_config(self):
        """Configuración guardada como dict (vacío si nunca se guardó)."""
        return {r["clave"]: json.loads(r["valor"])
                for r in self.consultar("SELECT clave, valor FROM config_dispositivo")}

    # ========================================================== ThingSpeak
    def lectura_para_thingspeak(self):
        """La lectura más reciente posterior a la última enviada, o None.

        ThingSpeak recibe una MUESTRA (1 cada THINGSPEAK_INTERVALO_S); el
        historial completo queda en SQLite. Las lecturas intermedias se
        quedan con ts_thingspeak = NULL.
        """
        filas = self.consultar(
            """SELECT * FROM lecturas
               WHERE ts_thingspeak IS NULL
                 AND id > COALESCE((SELECT MAX(id) FROM lecturas
                                    WHERE ts_thingspeak IS NOT NULL), 0)
               ORDER BY id DESC LIMIT 1""")
        return filas[0] if filas else None

    def marcar_thingspeak(self, lectura_id):
        """Marca una lectura como enviada a ThingSpeak."""
        self._ejecutar("UPDATE lecturas SET ts_thingspeak = ? WHERE id = ?",
                       (ahora_iso(), lectura_id))

    def existe_origen_ref(self, origen, origen_ref):
        """True si ya hay un comando con ese origen y referencia externa.

        Se usa para no registrar dos veces el mismo comando de TalkBack si
        se leyó pero no se llegó a borrar de la cola.
        """
        return bool(self.consultar(
            "SELECT 1 FROM comandos WHERE origen = ? AND origen_ref = ? LIMIT 1",
            (origen, origen_ref)))
