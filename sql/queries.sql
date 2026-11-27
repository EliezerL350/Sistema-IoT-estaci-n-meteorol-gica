-- =====================================================================
-- queries.sql — Consultas de históricos de la estación meteorológica
-- =====================================================================
-- Cada consulta empieza con una línea "-- name: <nombre>". query_history.py
-- lee este archivo y ejecuta la consulta por su nombre, así que este es el
-- ÚNICO lugar donde están escritas (no hay SQL duplicado en Python).
--
-- Parámetros (con nombre):
--   :n       número de filas
--   :desde   fecha/hora inicial INCLUIDA, 'YYYY-MM-DDTHH:MM:SSZ' (UTC) o NULL
--   :hasta   fecha/hora final EXCLUIDA, mismo formato, o NULL
--   :zona    modificador de SQLite para agrupar por hora/día:
--              '+0 hours'  -> agrupa en UTC
--              'localtime' -> agrupa en la zona horaria del PC del puente
--   :tipo    tipo de evento o NULL (todos)
--   :estado  estado de comando o NULL (todos)
--
-- Uso desde la consola de sqlite3 (ejemplo):
--   sqlite3 bridge/estacion.db
--   .mode box
--   .param set :n 10
--   -- y pega la consulta 'ultimas_lecturas'
-- =====================================================================

-- name: ultimas_lecturas
-- Últimas N lecturas (la más reciente primero).
SELECT id, ts, seq, temp, hum, lux, luz_pct, luz_nivel, nivel, umbral, buzzer
FROM lecturas
ORDER BY ts DESC, id DESC
LIMIT :n;

-- name: lecturas_rango
-- Lecturas entre dos fechas (orden cronológico).
SELECT id, ts, seq, temp, hum, lux, luz_nivel, nivel
FROM lecturas
WHERE (:desde IS NULL OR ts >= :desde)
  AND (:hasta IS NULL OR ts <  :hasta)
ORDER BY ts, id;

-- name: resumen_por_hora
-- Promedio, mínimo y máximo por hora (solo lecturas válidas del DHT22 para T/H).
SELECT strftime('%Y-%m-%d %H:00', ts, :zona)            AS hora,
       COUNT(*)                                          AS lecturas,
       ROUND(AVG(temp), 2)                               AS temp_prom,
       MIN(temp)                                         AS temp_min,
       MAX(temp)                                         AS temp_max,
       ROUND(AVG(hum), 2)                                AS hum_prom,
       MIN(hum)                                          AS hum_min,
       MAX(hum)                                          AS hum_max,
       ROUND(AVG(lux), 1)                                AS lux_prom,
       SUM(CASE WHEN nivel IN ('alerta', 'frio_extremo') THEN 1 ELSE 0 END) AS en_alarma
FROM lecturas
WHERE (:desde IS NULL OR ts >= :desde)
  AND (:hasta IS NULL OR ts <  :hasta)
GROUP BY hora
ORDER BY hora;

-- name: resumen_por_dia
-- Promedio, mínimo y máximo por día.
SELECT strftime('%Y-%m-%d', ts, :zona)                   AS dia,
       COUNT(*)                                          AS lecturas,
       ROUND(AVG(temp), 2)                               AS temp_prom,
       MIN(temp)                                         AS temp_min,
       MAX(temp)                                         AS temp_max,
       ROUND(AVG(hum), 2)                                AS hum_prom,
       MIN(hum)                                          AS hum_min,
       MAX(hum)                                          AS hum_max,
       ROUND(AVG(lux), 1)                                AS lux_prom,
       SUM(CASE WHEN nivel IN ('alerta', 'frio_extremo') THEN 1 ELSE 0 END) AS en_alarma
FROM lecturas
WHERE (:desde IS NULL OR ts >= :desde)
  AND (:hasta IS NULL OR ts <  :hasta)
GROUP BY dia
ORDER BY dia;

-- name: eventos_recientes
-- Últimos N eventos, opcionalmente de un solo tipo.
SELECT id, ts, origen, tipo, detalle, nivel, diferido, retraso_s
FROM eventos
WHERE (:tipo IS NULL OR tipo = :tipo)
ORDER BY ts DESC, id DESC
LIMIT :n;

-- name: eventos_por_tipo
-- Cuántos eventos de cada tipo hubo en el rango.
SELECT tipo, origen, COUNT(*) AS total, MIN(ts) AS primero, MAX(ts) AS ultimo
FROM eventos
WHERE (:desde IS NULL OR ts >= :desde)
  AND (:hasta IS NULL OR ts <  :hasta)
GROUP BY tipo, origen
ORDER BY total DESC;

-- name: alertas
-- Historial de alarmas: calor extremo (umbral superado) y frío extremo.
SELECT ts, tipo, detalle,
       json_extract(payload, '$.temp')                                       AS temp,
       COALESCE(json_extract(payload, '$.umbral'), json_extract(payload, '$.limite')) AS limite
FROM eventos
WHERE tipo IN ('umbral_superado', 'frio_extremo')
  AND (:desde IS NULL OR ts >= :desde)
  AND (:hasta IS NULL OR ts <  :hasta)
ORDER BY ts;

-- name: comandos_recientes
-- Últimos N comandos con su estado, opcionalmente filtrados por estado.
SELECT id, ts_creado, origen, texto_original, cmd, valor, estado, detalle,
       CAST(ROUND((julianday(ts_ack) - julianday(ts_enviado)) * 86400) AS INTEGER)
           AS latencia_s
FROM comandos
WHERE (:estado IS NULL OR estado = :estado)
ORDER BY id DESC
LIMIT :n;

-- name: comandos_por_estado
-- Resumen de comandos por estado y origen.
SELECT estado, origen, COUNT(*) AS total
FROM comandos
GROUP BY estado, origen
ORDER BY estado, origen;

-- name: config_actual
-- Última configuración confirmada por el dispositivo (la que se restaura).
SELECT clave, valor, actualizado_en, comando_id
FROM config_dispositivo
ORDER BY clave;

-- name: resumen_general
-- Una fila con los totales de cada tabla y el rango de fechas registrado.
SELECT (SELECT COUNT(*) FROM lecturas)                        AS lecturas,
       (SELECT MIN(ts) FROM lecturas)                         AS primera_lectura,
       (SELECT MAX(ts) FROM lecturas)                         AS ultima_lectura,
       (SELECT COUNT(*) FROM eventos)                         AS eventos,
       (SELECT COUNT(*) FROM comandos)                        AS comandos,
       (SELECT COUNT(*) FROM comandos WHERE estado = 'ok')    AS comandos_ok,
       (SELECT COUNT(*) FROM eventos
         WHERE tipo IN ('umbral_superado', 'frio_extremo'))   AS alarmas;
