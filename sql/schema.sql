-- =====================================================================
-- schema.sql — Esquema SQLite del puente de la estación meteorológica
-- =====================================================================
-- Convenciones
--   * Todas las marcas de tiempo son TEXT en ISO 8601 UTC con sufijo Z:
--       'YYYY-MM-DDTHH:MM:SSZ'   (ej. '2026-11-05T22:42:07Z')
--     Las pone el PUENTE al recibir el mensaje (el dispositivo no tiene NTP
--     fiable). Ese formato se ordena bien como texto y lo entienden las
--     funciones de fecha de SQLite (date, strftime, datetime).
--   * Booleanos como INTEGER 0/1.
--   * 'payload' guarda el JSON original recibido, para auditoría.
--
-- El puente ejecuta este archivo al arrancar (es idempotente: IF NOT EXISTS).
-- Manualmente:  sqlite3 estacion.db < sql/schema.sql
-- =====================================================================

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------
-- Lecturas de sensores (tópico <base>/telemetria)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS lecturas (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT    NOT NULL,              -- recepción en el puente (UTC)
    seq             INTEGER,                       -- contador del dispositivo
    temp            REAL,                          -- °C   (NULL si el DHT22 falló)
    hum             REAL,                          -- %    (NULL si el DHT22 falló)
    luz_raw         INTEGER,                       -- ADC read_u16 (0..65535)
    lux             REAL,                          -- lux estimados
    luz_pct         INTEGER,                       -- 0..100 (escala logarítmica)
    luz_nivel       TEXT,                          -- oscuro | tenue | dia | sol
    nivel           TEXT,                          -- normal | precaucion | alerta
    umbral          REAL,                          -- umbral vigente (°C)
    led             TEXT,                          -- modo del LED
    buzzer          TEXT,                          -- off | on | alarma | silenciado
    dht_ok          INTEGER NOT NULL DEFAULT 1,
    uptime_s        INTEGER,                       -- uptime del dispositivo (s simulados)
    ts_thingspeak   TEXT,                          -- cuándo se envió a ThingSpeak (Fase 3)
    payload         TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lecturas_ts ON lecturas(ts);

-- ---------------------------------------------------------------------
-- Eventos (tópicos <base>/eventos, <base>/estado y eventos del propio puente)
-- ---------------------------------------------------------------------
-- origen:   dispositivo | broker (estado online/offline) | puente
-- ts:       momento ESTIMADO en que ocurrió el evento
--           = ts_recepcion - (uptime_tx_s - uptime_s)
-- diferido: 1 si el evento esperó en la cola del dispositivo (sin red)
CREATE TABLE IF NOT EXISTS eventos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts              TEXT    NOT NULL,
    ts_recepcion    TEXT    NOT NULL,
    origen          TEXT    NOT NULL DEFAULT 'dispositivo'
                    CHECK (origen IN ('dispositivo', 'broker', 'puente')),
    tipo            TEXT    NOT NULL,
    detalle         TEXT,
    nivel           TEXT,
    uptime_s        INTEGER,
    retraso_s       INTEGER NOT NULL DEFAULT 0,
    diferido        INTEGER NOT NULL DEFAULT 0,
    payload         TEXT
);
CREATE INDEX IF NOT EXISTS idx_eventos_ts   ON eventos(ts);
CREATE INDEX IF NOT EXISTS idx_eventos_tipo ON eventos(tipo);

-- ---------------------------------------------------------------------
-- Comandos remotos y su ciclo de vida
-- ---------------------------------------------------------------------
-- El 'id' es el que viaja en el JSON {id, cmd, valor} y vuelve en el ACK.
-- Estados:
--   pendiente  registrado y válido, esperando a publicarse por MQTT
--   rechazado  el puente no pudo traducirlo / validarlo (no se envía)
--   enviado    publicado en <base>/cmd, esperando ACK
--   ok         el dispositivo lo ejecutó (ACK ok=true)
--   error      el dispositivo lo rechazó (ACK ok=false)
--   sin_ack    se envió pero no llegó ACK a tiempo
--   expirado   estuvo 'pendiente' demasiado tiempo (sin conexión al broker)
-- origen: cli | talkback | auto_restore | mqtt
CREATE TABLE IF NOT EXISTS comandos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_creado       TEXT    NOT NULL,
    ts_enviado      TEXT,
    ts_ack          TEXT,
    origen          TEXT    NOT NULL,
    origen_ref      TEXT,                          -- p. ej. id del comando en TalkBack
    texto_original  TEXT,                          -- tal como llegó ("umbral:30")
    cmd             TEXT,                          -- nombre traducido (set_umbral_temp)
    valor           TEXT,                          -- valor en JSON ('30.0', '"rojo"', '{...}')
    estado          TEXT    NOT NULL DEFAULT 'pendiente'
                    CHECK (estado IN ('pendiente', 'rechazado', 'enviado', 'ok',
                                      'error', 'sin_ack', 'expirado')),
    detalle         TEXT,                          -- motivo de rechazo o detalle del ACK
    ack_payload     TEXT
);
CREATE INDEX IF NOT EXISTS idx_comandos_estado ON comandos(estado);
CREATE INDEX IF NOT EXISTS idx_comandos_ts     ON comandos(ts_creado);

-- ---------------------------------------------------------------------
-- Última configuración confirmada del dispositivo
-- ---------------------------------------------------------------------
-- Se actualiza con el campo 'config' de cada ACK correcto de un comando
-- de configuración. Cuando el dispositivo publica estado=online, el puente
-- la reenvía con un comando set_config (origen 'auto_restore').
CREATE TABLE IF NOT EXISTS config_dispositivo (
    clave           TEXT PRIMARY KEY CHECK (clave IN ('umbral', 'intervalo', 'led')),
    valor           TEXT NOT NULL,                 -- valor en JSON
    actualizado_en  TEXT NOT NULL,
    comando_id      INTEGER REFERENCES comandos(id)
);
