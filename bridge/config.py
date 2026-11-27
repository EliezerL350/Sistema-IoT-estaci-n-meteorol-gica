"""
config.py — Configuración del puente (Python estándar en el PC).

Los valores se leen, por orden de prioridad:
  1. Variables de entorno del sistema.
  2. El archivo ``bridge/.env`` (copia ``.env.example`` como ``.env``).
  3. Los valores por defecto de este archivo.

Los SECRETOS (API keys de ThingSpeak, apellido/sufijo de tópicos) van solo
en ``.env``, que está en .gitignore. Este archivo no contiene secretos y sí
se sube al repositorio.
"""

import os
from pathlib import Path

DIR_BRIDGE = Path(__file__).resolve().parent
DIR_REPO = DIR_BRIDGE.parent


def _cargar_env(ruta):
    """Carga un archivo KEY=VALUE en os.environ (sin pisar variables ya definidas).

    Formato admitido: líneas ``CLAVE=valor``; se ignoran líneas vacías y las
    que empiezan por ``#``; las comillas que rodean el valor se quitan.
    """
    if not ruta.exists():
        return
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        clave = clave.strip()
        valor = valor.strip().strip('"').strip("'")
        os.environ.setdefault(clave, valor)


_cargar_env(DIR_BRIDGE / ".env")


def _str(nombre, defecto):
    return os.environ.get(nombre, defecto)


def _int(nombre, defecto):
    return int(os.environ.get(nombre, defecto))


def _float(nombre, defecto):
    return float(os.environ.get(nombre, defecto))


def _bool(nombre, defecto):
    return os.environ.get(nombre, str(defecto)).strip().lower() in ("1", "true", "si", "sí", "yes")


# ---------------------------------------------------------------------------
# Tópicos MQTT (deben coincidir con APELLIDO/SUFIJO del firmware)
# ---------------------------------------------------------------------------
APELLIDO = _str("APELLIDO", "lopez")
SUFIJO = _str("SUFIJO", "q7m3")
TOPIC_BASE = "ds8/{}-{}/estacion".format(APELLIDO, SUFIJO)

# ---------------------------------------------------------------------------
# Broker
# ---------------------------------------------------------------------------
MQTT_BROKER = _str("MQTT_BROKER", "broker.hivemq.com")
MQTT_PORT = _int("MQTT_PORT", 1883)
MQTT_KEEPALIVE_S = _int("MQTT_KEEPALIVE_S", 60)
MQTT_RECONEXION_MIN_S = 1
MQTT_RECONEXION_MAX_S = 60

# ---------------------------------------------------------------------------
# Base de datos
# ---------------------------------------------------------------------------
DB_PATH = Path(_str("DB_PATH", str(DIR_BRIDGE / "estacion.db")))
SCHEMA_PATH = DIR_REPO / "sql" / "schema.sql"
QUERIES_PATH = DIR_REPO / "sql" / "queries.sql"

# ---------------------------------------------------------------------------
# Comandos
# ---------------------------------------------------------------------------
ACK_TIMEOUT_S = _int("ACK_TIMEOUT_S", 30)          # enviado sin ACK -> sin_ack
PENDIENTE_EXPIRA_S = _int("PENDIENTE_EXPIRA_S", 600)  # pendiente sin broker -> expirado
RESTORE_VENTANA_S = 15     # no repetir auto_restore si ya hubo uno hace < 15 s
# Rangos (iguales a los del firmware; se validan antes de enviar)
UMBRAL_MIN_C = 20.0
UMBRAL_MAX_C = 80.0
INTERVALO_MIN_S = 2
INTERVALO_MAX_S = 3600
LCD_MAX_CHARS = 32
MODOS_LED = ("auto", "off", "verde", "amarillo", "rojo", "azul", "celeste", "blanco")

# ---------------------------------------------------------------------------
# Eventos
# ---------------------------------------------------------------------------
DIFERIDO_MIN_S = 2         # retraso >= 2 s -> el evento se marca como diferido

# ---------------------------------------------------------------------------
# ThingSpeak (ver docs/cloud_thingspeak.md)
# ---------------------------------------------------------------------------
THINGSPEAK_URL = _str("THINGSPEAK_URL", "https://api.thingspeak.com")
THINGSPEAK_TIMEOUT_S = _int("THINGSPEAK_TIMEOUT_S", 10)
# Escritura del canal
THINGSPEAK_HABILITADO = _bool("THINGSPEAK_HABILITADO", False)
THINGSPEAK_CANAL_ID = _str("THINGSPEAK_CANAL_ID", "")
THINGSPEAK_WRITE_KEY = _str("THINGSPEAK_WRITE_KEY", "")
# Licencia gratuita: 1 escritura cada 15 s por canal. Se fuerza un mínimo
# de 16 s aunque el .env diga menos; el valor recomendado es 20.
THINGSPEAK_INTERVALO_S = max(16, _int("THINGSPEAK_INTERVALO_S", 20))
# Comandos desde la nube (TalkBack)
TALKBACK_HABILITADO = _bool("TALKBACK_HABILITADO", False)
TALKBACK_ID = _str("TALKBACK_ID", "")
TALKBACK_KEY = _str("TALKBACK_KEY", "")
TALKBACK_INTERVALO_S = max(3, _int("TALKBACK_INTERVALO_S", 5))

# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------
LOG_NIVEL = _str("LOG_NIVEL", "INFO")
LOG_ARCHIVO = DIR_BRIDGE / "puente.log"
