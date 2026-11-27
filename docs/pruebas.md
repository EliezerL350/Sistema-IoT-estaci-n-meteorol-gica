# Plan de pruebas y resultados

El sistema se verificó de dos formas:
1. **Pruebas automáticas** (`tests/`): ejecutan el firmware y el puente en el PC
   con hardware, broker y ThingSpeak simulados. Se pueden repetir en cualquier
   momento con un solo comando.
2. **Pruebas de integración** en Wokwi con el broker público de HiveMQ, el
   puente en el PC y ThingSpeak real. Los resultados de abajo son los
   observados en las consolas durante el desarrollo, con su fecha.

Estados: ✅ verificado · 🧪 verificado solo en pruebas automáticas · 📸 falta la captura de evidencia.

---

## 1. Pruebas automáticas

```
python -m pip install -r requirements-dev.txt
python -m pytest -v
```

Resultado del 18/11/2026: **62 pruebas superadas** en unos 11 s.

| Archivo | Pruebas | Qué verifica |
|---|---|---|
| `tests/test_firmware.py` | 29 | Los 10 límites de la escala de temperatura (4,9 / 5,0 / 14,9 / 15,0 / 29,9 / 30,0 / 40,0 / 40,1…), histéresis al bajar, eventos `umbral_superado` y `frio_extremo`, color del LED y alarma por nivel, prioridad de los avisos sobre un color manual, botón (silenciar, cambiar pantalla, antirrebote), ACK de los 7 comandos con valores válidos e inválidos, `set_config`, que el LCD quepa en 16 columnas, y el reinicio de Wi-Fi tras 3 fallos de DNS |
| `tests/test_mqtt_conexion.py` | 3 | Conexión MQTT contra un broker simulado **normal**, **lento** (CONNACK tardío, como HiveMQ saturado) y **mudo**. En los tres, ninguna vuelta del bucle se bloquea más de 0,5 s |
| `tests/test_puente.py` | 30 | Traducción texto → JSON (11 casos), rechazos (11 casos), ciclo pendiente → enviado → ok con la configuración guardada, comando pendiente sin conexión, orden restauración/usuario, ACK desconocido, `sin_ack`, ejecución de las 11 consultas de `sql/queries.sql`, intervalo de 20 s y mapeo de campos de ThingSpeak, y TalkBack sin duplicados cuando falla el borrado |

## 2. Pruebas de integración

### 2.1 Dispositivo (Wokwi)

| ID | Prueba | Pasos | Resultado esperado | Resultado obtenido | Estado |
|---|---|---|---|---|---|
| P01 | Arranque sin red | Iniciar la simulación | Mide y muestra datos antes de tener red (`SIN RED (local)`) | 18/11: lecturas #1 a #6 en local mientras el Wi-Fi conectaba | ✅ |
| P02 | Wi-Fi lento | Iniciar la simulación | Espera sin abortar un intento en curso | 18/11: `30 s y sigue en status 2 … se espera sin reiniciar` → `conectado en 32 s` | ✅ |
| P03 | MQTT con broker saturado | Iniciar con HiveMQ lento | Espera el CONNACK hasta 20 s sin congelar el bucle | 18/11: `TCP abierto en 4733 ms` → `CONNACK recibido en 8239 ms` → conectado | ✅ |
| P04 | Telemetría | Suscribirse a `ds8/lopez-q7m3/estacion/#` en el cliente web de HiveMQ | JSON en `telemetria` cada intervalo | 05/11: `seq` 3 a 7 recibidos con temp, hum, lux y nivel | ✅ |
| P05 | Last Will | Detener la simulación | `estado = offline` en unos 90 s | 05/11: último mensaje 15:00:26 → `offline` 15:01:57 (91 s) | ✅ |
| P06 | Nivel normal / frío / frío extremo | Mover el DHT22 a 20, 10 y −7 °C | Verde, celeste, azul + alarma | 16/11 y 18/11: 16,1 → normal; 12,9 y 8,7 → frío; 3,3 y −7,3 → frío extremo con evento `frio_extremo` | ✅ 📸 |
| P07 | Precaución | DHT22 a 34 y 38 °C | Amarillo, sin alarma | 16/11: 34,1 y 38,4 → precaución | ✅ 📸 |
| P08 | Alerta | DHT22 a 45 °C | Rojo + alarma + evento `umbral_superado` | Verificado con la escala anterior (05/11, 34,1 °C con umbral 30). Con el umbral de 40 °C, solo en pruebas automáticas | 🧪 📸 |
| P09 | Botón | Pulsar sin alarma y con alarma | Sin alarma cambia de pantalla; con alarma la silencia | 05/11: validado (pantallas y silencio) | ✅ |
| P10 | Fotorresistencia | Lux = 500 | raw ≈ 16 010, nivel `dia` | 05/11: `luz_raw 16003`, `lux 500.6`, `dia` | ✅ |
| P11 | Sin red durante el uso | Corte del DNS de Wokwi | Sigue midiendo y alarma en local; eventos a la cola | 18/11: `DNS: -2` repetido; detectó frío extremo (−7,3 °C) y siguió en local | ✅ |
| P12 | Reinicio de Wi-Fi tras fallos de DNS | 3 fallos de DNS seguidos | Evento `wifi_reinicio` y nueva conexión | Añadido el 18/11 tras observar P11 | 🧪 |

### 2.2 Puente, comandos y base de datos

| ID | Prueba | Pasos | Resultado esperado | Resultado obtenido | Estado |
|---|---|---|---|---|---|
| P13 | Registro de telemetría | Puente + Wokwi en marcha; `query_history.py resumen` | Lecturas con fecha UTC | 08/11: 19 lecturas (19:32:04Z → 19:33:36Z) y 12 eventos | ✅ |
| P14 | Comandos desde la consola | `enviar_comando.py "led:rojo"`, `"umbral:28"`, `"intervalo:10"`, `"msg:Hola profe"` | `pendiente → enviado → ok` y efecto visible | 08/11: 6 comandos, todos `ok`; LED rojo, LCD con mensaje | ✅ |
| P15 | Comando inválido | `enviar_comando.py "umbral:abc"` | `RECHAZADO` sin llegar al dispositivo | Verificado en pruebas automáticas y con broker local | 🧪 |
| P16 | Restauración de configuración | Reiniciar la simulación | `set_config` automático con la última configuración | 08/11: restauró `{'umbral': 28.0, 'intervalo': 10, 'led': 'rojo'}`; 16/11 y 18/11: `{umbral 40, intervalo 10, led auto}` | ✅ |
| P17 | Orden restauración / comando del usuario | `umbral:40` registrado antes de que el Pico reconecte | Primero la restauración y después el comando del usuario | 16/11: restauración #34 (umbral 35) → comando #33 (umbral 40). Resultado final 40 | ✅ |
| P18 | Evento diferido | Corte de red con un evento en cola | `diferido = 1` y hora estimada | 08/11: evento con retraso de 33 s | ✅ |
| P19 | Caída en publish | Timeout del broker al publicar | Reconexión automática + restauración | 08/11 y 16/11: `publish: ETIMEDOUT` → reconectado en 2 s → `set_config` ok | ✅ |
| P20 | Consultas de históricos | `lecturas`, `eventos`, `comandos`, `por-hora --local`, `alertas`, `config` | Tablas con datos | 08/11: `resumen`, `comandos` y `eventos -n 20` correctos | ✅ 📸 |

### 2.3 Nube (ThingSpeak)

| ID | Prueba | Pasos | Resultado esperado | Resultado obtenido | Estado |
|---|---|---|---|---|---|
| P21 | Panel en tiempo real | Puente con `THINGSPEAK_HABILITADO=true` | 1 entrada cada 20 s; gráficas, Gauges y lámparas actualizados | 18/11: panel funcionando con el dispositivo en línea | ✅ 📸 |
| P22 | Colores del Gauge por nivel | DHT22 a 0, 10, 20, 35 y 45 °C | Azul, celeste, verde, amarillo y rojo | Pendiente de captura | 📸 |
| P23 | Comando desde TalkBack | **Add a new command** `msg:Hola desde la nube` | Mensaje en el LCD en ≤ 5 s; comando con origen `talkback` y estado `ok` | Verificado contra un ThingSpeak simulado (incluido el fallo de borrado) | 🧪 📸 |
| P24 | Lámpara *Dispositivo online* | Detener Wokwi | Se apaga tras el Last Will | Pendiente de captura | 📸 |
| P25 | Límite de la licencia | Puente en marcha 10 min | Ninguna respuesta `0` de ThingSpeak | Sin rechazos en el log del puente | ✅ |

Las filas 🧪 y 📸 son las que conviene ejecutar en la sesión de capturas
(ver [capturas.md](capturas.md)). Con eso, todas quedan con evidencia real.

## 3. Incidencias encontradas durante las pruebas y su solución

| Fecha | Síntoma | Causa | Solución |
|---|---|---|---|
| 05/11 | `client_id` terminaba en `000000` | En Wokwi `machine.unique_id()` devuelve ceros | `DISPOSITIVO_ID` configurable; por defecto `wokwi` |
| 05/11 | El evento `inicio` llegaba después de `mqtt_conectado` | Se generó sin red y esperó en la cola | `uptime_tx_s` en cada mensaje; el puente fecha el evento cuando ocurrió (`diferido`) |
| 05/11 | Los mensajes llegaban más espaciados que el intervalo | La simulación de Wokwi corre más lenta que el tiempo real | Documentado; el límite de ThingSpeak lo controla el puente con el reloj del PC |
| 05/11 | Un comando enviado con el Pico apagado se perdía (prueba automática) | `clean_session`: el broker no guarda mensajes para clientes desconectados | Los comandos esperan a que el dispositivo esté `online`; la restauración sale primero |
| 08/11 | El Wi-Fi no conectaba nunca (`timeout` en bucle) | Se abortaba el intento a los 15 s y Wokwi tardaba más | Un intento lento ya no se aborta; solo se reinicia la interfaz tras 3 plazos |
| 08/11 | `os.urandom` generaba siempre `2a2a2a` | El generador aleatorio de Wokwi es determinista | Id fijo configurable (`DISPOSITIVO_ID`) |
| 15/11 | El LED seguía azul con temperatura de alerta | Un `led:azul` guardado tenía prioridad y la restauración lo reaplicaba | Los avisos siempre muestran su color; recomendado `led:auto` |
| 16/11 | La alerta saltaba a 35 °C con la escala nueva | La restauración reenviaba el umbral guardado (35) | Se envió `umbral:40` una vez; queda guardado |
| 17/11 | `connect: ETIMEDOUT` en todos los intentos | HiveMQ público saturado: el CONNACK tardaba más de 5 s | Espera no bloqueante del CONNACK hasta 20 s; errores con la etapa (`DNS`/`TCP`/`CONNACK`) |
| 18/11 | `DNS: -2` en bucle tras perder el broker | Enlace Wi-Fi colgado en Wokwi | 3 fallos de DNS seguidos → reinicio de la interfaz Wi-Fi |
