# Estación meteorológica IoT: monitoreo y control inteligente

**Desarrollo de Software VIII** · Autor: Eliezer López

Una Raspberry Pi Pico W simulada en Wokwi mide temperatura, humedad y luz.
En local reacciona con un LED RGB, un buzzer y un LCD. Envía los datos por
MQTT (broker público de HiveMQ) a un puente en Python, que los guarda en
SQLite y los publica en un panel de ThingSpeak en tiempo real. Desde la nube
(TalkBack) o la consola se pueden enviar comandos al dispositivo, que
confirma cada uno con un ACK.

![Arquitectura](docs/img/arquitectura.png)

- **Proyecto en Wokwi:** <https://wokwi.com/projects/479541769740360705>

---

## Requisitos de la evaluación y dónde se cumplen

| Requisito | Implementación |
|---|---|
| Mínimo 2 sensores distintos | DHT22 (temperatura y humedad) y fotorresistencia (luz) — `wokwi/sensors.py` |
| Mínimo 2 actuadores | LED RGB, buzzer y LCD 16x2 I2C (+ botón físico) — `wokwi/actuators.py`, `wokwi/display.py` |
| Código Python modular y documentado | 9 módulos propios de firmware (+3 bibliotecas) y 8 del puente, con docstrings en español |
| GPIO, sensores en tiempo real, actuadores | PWM, ADC, I2C e IRQ; lectura cada 2 s; bucle no bloqueante |
| Cliente MQTT en el dispositivo (HiveMQ) | `wokwi/mqtt_manager.py` + `wokwi/umqtt_simple.py`, con Last Will, QoS 0/1 y reconexión con backoff |
| Base de datos SQLite | `sql/schema.sql`: `lecturas` con timestamp, `eventos`, `comandos` (con su estado) y `config_dispositivo` |
| Consultas de históricos | `sql/queries.sql` (11 consultas) + `bridge/query_history.py` (CLI con `argparse`) |
| Plataforma cloud con dashboard en tiempo real | ThingSpeak: canal de 8 campos con Gauges, lámparas y gráficas — [`docs/cloud_thingspeak.md`](docs/cloud_thingspeak.md) |
| Comandos desde la nube hacia el dispositivo | TalkBack → puente → MQTT → Pico W → ACK → SQLite |
| Programación modular y orientada a eventos | `wokwi/events.py` (EventBus) + manejadores en `wokwi/main.py` |
| README, requirements.txt, scripts SQL | Este archivo, [`requirements.txt`](requirements.txt), [`sql/`](sql/) |
| Diagrama de arquitectura | [`docs/arquitectura.md`](docs/arquitectura.md) |
| Diagrama de flujo de datos | [`docs/flujo_datos.md`](docs/flujo_datos.md) |
| Configuración de la plataforma cloud | [`docs/cloud_thingspeak.md`](docs/cloud_thingspeak.md) |
| Capturas del circuito y proyecto ZIP de Wokwi | [`docs/capturas/`](docs/capturas/) (guía en [`docs/capturas.md`](docs/capturas.md)) y `wokwi/estacion-wokwi.zip` |

## Estructura del repositorio

```
estacion-meteorologica/
├── README.md                  este archivo
├── requirements.txt           dependencias del puente (paho-mqtt) y componentes usados
├── requirements-dev.txt       + pytest para las pruebas automáticas
├── LICENSE                    MIT (incluye las licencias del código de terceros)
├── wokwi/                     FIRMWARE MicroPython (Raspberry Pi Pico W)
│   ├── diagram.json           circuito de Wokwi
│   ├── main.py                aplicación: eventos, comandos y bucle no bloqueante
│   ├── config.example.py      parámetros (copiar como config.py)
│   ├── events.py              EventBus (publicador/suscriptor)
│   ├── sensors.py             DHT22, fotorresistencia, botón con IRQ
│   ├── alerts.py              5 niveles de temperatura con histéresis
│   ├── actuators.py           LED RGB y buzzer (PWM)
│   ├── display.py             LCD 16x2: pantallas y mensajes remotos
│   ├── wifi_manager.py        Wi-Fi no bloqueante con backoff
│   ├── mqtt_manager.py        MQTT: Last Will, CONNACK no bloqueante, cola, reconexión
│   ├── umqtt_simple.py        cliente MQTT (micropython-lib, adaptado)
│   ├── lcd_api.py, i2c_lcd.py driver del LCD (python_lcd)
│   ├── diag_mqtt.py           diagnóstico de conexión a brokers
│   └── estacion-wokwi.zip     proyecto exportado desde Wokwi
├── bridge/                    PUENTE en el PC (Python 3 + paho-mqtt)
│   ├── main.py                arranque, manejadores y bucle de tareas
│   ├── config.py, .env.example
│   ├── mqtt_bridge.py         cliente paho-mqtt 2.x (VERSION2)
│   ├── database.py            SQLite (WAL, hilos)
│   ├── command_router.py      texto -> JSON, validación, envío, ACK, restauración
│   ├── thingspeak_client.py   canal + TalkBack (hilo propio)
│   ├── enviar_comando.py      CLI para enviar comandos
│   └── query_history.py       CLI de consultas de históricos
├── sql/
│   ├── schema.sql             tablas e índices
│   └── queries.sql            consultas de históricos con nombre
├── docs/
│   ├── arquitectura.md        arquitectura IoT, hardware, módulos, decisiones
│   ├── flujo_datos.md         telemetría, eventos, comandos, reconexión
│   ├── cloud_thingspeak.md    configuración de ThingSpeak paso a paso
│   ├── pruebas.md             plan de pruebas y resultados
│   ├── capturas.md            guía de capturas
│   ├── capturas/              capturas del circuito y del sistema
│   ├── diagramas/             fuentes Mermaid (.mmd)
│   └── img/                   diagramas renderizados (.png)
└── tests/                     62 pruebas automáticas (pytest)
```

## Puesta en marcha

### 1. Dispositivo (Wokwi)

**Opción A:** abre el [proyecto publicado](https://wokwi.com/projects/479541769740360705) y pulsa ▶.

**Opción B:** crea un proyecto nuevo y súbele los archivos:
1. En <https://wokwi.com>, elige **New Project → Raspberry Pi Pico W → MicroPython**.
2. Reemplaza `diagram.json` por el de `wokwi/`.
3. Sube todos los `.py` de `wokwi/`, salvo `diag_mqtt.py`. Crea `config.py`
   con el contenido de `config.example.py`.
4. Pulsa ▶. La consola debe terminar en `[MQTT] conectado; suscrito a ds8/lopez-q7m3/estacion/cmd`.

En Wokwi, la conexión a Wi-Fi puede tardar unos 30 s y la de MQTT hasta 20 s.
Mientras tanto el dispositivo ya mide y avisa en local.

### 2. Puente (PC con Windows, PowerShell)

```powershell
cd C:\DS8\estacion-meteorologica
python -m pip install -r requirements.txt
copy bridge\.env.example bridge\.env      # y completa las claves de ThingSpeak
python bridge\main.py
```

La base de datos se crea sola en `bridge\estacion.db`.

### 3. ThingSpeak

Sigue [`docs/cloud_thingspeak.md`](docs/cloud_thingspeak.md):
1. Crea el canal con 8 campos.
2. Monta el panel: Gauges, lámparas y gráficas.
3. Crea el TalkBack.
4. Copia las claves en `bridge\.env`.

## Uso

### Comandos

Se pueden enviar desde la consola o desde TalkBack, con el mismo texto:

```powershell
python bridge\enviar_comando.py "led:auto"          # auto | off | verde | amarillo | rojo | azul | celeste | blanco
python bridge\enviar_comando.py "buzzer:off"
python bridge\enviar_comando.py "umbral:40"         # alerta por encima de 40 °C (20..80)
python bridge\enviar_comando.py "intervalo:10"      # segundos entre telemetrías (2..3600)
python bridge\enviar_comando.py "msg:Hola profe"    # mensaje en el LCD (máx. 32 caracteres)
python bridge\enviar_comando.py config              # devuelve la configuración en el ACK
```

### Consultas de históricos

```powershell
python bridge\query_history.py resumen
python bridge\query_history.py lecturas -n 10
python bridge\query_history.py rango --desde 2026-11-18 --hasta 2026-11-19 --local
python bridge\query_history.py por-hora --local
python bridge\query_history.py por-dia
python bridge\query_history.py eventos -n 20 --tipo frio_extremo
python bridge\query_history.py alertas
python bridge\query_history.py comandos --estado ok
python bridge\query_history.py config
python bridge\query_history.py lecturas -n 100 --csv lecturas.csv
```

### Niveles de temperatura

| Temperatura | Nivel | LED | Alarma |
|---|---|---|---|
| < 5 °C | Frío extremo | Azul | Sí |
| 5 a 14,9 °C | Frío | Celeste | No |
| 15 a 29,9 °C | Normal | Verde | No |
| 30 a 40 °C | Precaución | Amarillo | No |
| > 40 °C | Alerta | Rojo | Sí |

El botón silencia la alarma; si no hay alarma, cambia la pantalla del LCD.

### Tópicos MQTT

Prefijo `ds8/lopez-q7m3/estacion/`, configurable con `APELLIDO` y `SUFIJO`.

| Tópico | Sentido | QoS | Uso |
|---|---|---|---|
| `telemetria` | Pico → puente | 0 | Lecturas |
| `eventos` | Pico → puente | 1 | Cambios de nivel, alarmas, botón, red |
| `estado` | Pico → puente | 1, retenido | `online` / `offline` (Last Will) |
| `cmd` | puente → Pico | 1 | `{id, cmd, valor}` |
| `ack` | Pico → puente | 1 | `{id, cmd, ok, detalle, config}` |

## Pruebas

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -v
```

Son 62 pruebas automáticas del firmware (con hardware simulado), de la
conexión MQTT (con un broker simulado normal, lento y mudo) y del puente. El
plan completo, con los resultados de las pruebas en Wokwi, está en
[`docs/pruebas.md`](docs/pruebas.md).

## Documentación

- [Arquitectura IoT](docs/arquitectura.md): capas, hardware, módulos, MQTT,
  base de datos y decisiones de diseño.
- [Flujo de datos](docs/flujo_datos.md): telemetría, eventos, comandos y
  reconexión.
- [Configuración de ThingSpeak](docs/cloud_thingspeak.md): canal, panel,
  TalkBack, claves y límites.
- [Plan de pruebas](docs/pruebas.md): pruebas automáticas, de integración e
  incidencias resueltas.
- [Guía de capturas](docs/capturas.md).

## Seguridad y secretos

- `bridge/.env` (claves de ThingSpeak) y `wokwi/config.py` están en
  `.gitignore`. En el repositorio solo van las plantillas `.env.example` y
  `config.example.py`.
- MQTT usa el puerto 1883 sin cifrado ni autenticación, porque así lo exige el
  broker público de la evaluación. No es apto para producción (ver
  [limitaciones](docs/arquitectura.md#7-limitaciones-conocidas)).

## Créditos y licencia

- Código del proyecto: Eliezer López, licencia [MIT](LICENSE).
- `wokwi/umqtt_simple.py`: basado en `umqtt.simple` de micropython-lib (MIT).
- `wokwi/lcd_api.py` y `wokwi/i2c_lcd.py`: basados en `python_lcd` de Dave Hylands (MIT).
