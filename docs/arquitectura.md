# Arquitectura del sistema IoT

Sistema de monitoreo y control de una **estación meteorológica**. Un
dispositivo simulado en Wokwi mide temperatura, humedad y luz y reacciona en
local con LED, buzzer y LCD. Un puente en Python guarda todo en SQLite y lo
publica en ThingSpeak. Los comandos remotos viajan en sentido inverso, desde la
nube o la consola hasta el dispositivo, con confirmación (ACK).

![Arquitectura](img/arquitectura.png)

Fuente editable del diagrama: [`diagramas/arquitectura.mmd`](diagramas/arquitectura.mmd).

---

## 1. Capas

| Capa | Componente | Tecnología | Responsabilidad |
|---|---|---|---|
| **Percepción y actuación** | Raspberry Pi Pico W simulada en Wokwi | MicroPython | Leer sensores, decidir el nivel de temperatura, controlar LED, buzzer y LCD, atender el botón |
| **Red** | Wi-Fi `Wokwi-GUEST` + broker MQTT público | MQTT 3.1.1 sobre TCP 1883, `broker.hivemq.com` | Transporte publicador/suscriptor bidireccional |
| **Integración y datos** | Puente (`bridge/`) en el PC | Python 3, paho-mqtt 2.1.0, SQLite | Marca de tiempo oficial, persistencia, traducción y entrega de comandos, restauración de configuración |
| **Nube** | ThingSpeak: canal + TalkBack | API REST HTTPS | Panel en tiempo real y cola de comandos desde la nube |
| **Usuario** | Navegador, consola | ThingSpeak web, `enviar_comando.py`, `query_history.py` | Ver datos, enviar comandos, consultar históricos |

### Por qué hay un puente

- MicroPython no tiene `sqlite3` ni `paho-mqtt`, así que la base de datos solo
  puede vivir fuera del dispositivo.
- El Pico W solo necesita MQTT. Las claves de ThingSpeak nunca salen del PC.
- El puente centraliza la marca de tiempo oficial (UTC). El dispositivo no
  depende de NTP, que en Wokwi falla de forma intermitente.
- El límite de ThingSpeak (1 escritura cada 15 s) se controla en un único
  lugar, con el reloj real del PC. El reloj de Wokwi es de tiempo simulado y
  puede ir más lento.

## 2. Hardware simulado (Wokwi)

| Componente | Pin Pico W | Uso |
|---|---|---|
| DHT22 (SDA) | GP15 | Temperatura (°C) y humedad (%), lectura cada 2 s |
| Fotorresistencia `wokwi-photoresistor-sensor` (AO) | GP26 / ADC0 | Luz: ADC → lux → % → nivel (oscuro, tenue, dia, sol) |
| LED RGB cátodo común R / G / B | GP13 / GP12 / GP11 (PWM) | Color según el nivel de temperatura |
| Buzzer | GP14 (PWM) | Alarma intermitente en los niveles extremos |
| LCD 16x2 I2C, dirección 0x27 | SDA GP4 / SCL GP5 (I2C0, 400 kHz) | 3 pantallas + mensajes remotos |
| Botón | GP16 ↔ GND (PULL_UP interno) | Silenciar la alarma o cambiar de pantalla |

Sensores: 2 (DHT22 y fotorresistencia). Actuadores: 3 (LED RGB, buzzer y
LCD), más un botón como entrada de control.

### Niveles de temperatura

| Temperatura | Nivel | LED | Alarma | Campo 5 en ThingSpeak |
|---|---|---|---|---|
| < 5 °C | `frio_extremo` | azul | sí | −2 |
| 5 a 14,9 °C | `frio` | celeste | no | −1 |
| 15 a 29,9 °C | `normal` | verde | no | 0 |
| 30 a 40 °C | `precaucion` | amarillo | no | 1 |
| > 40 °C | `alerta` | rojo | sí | 2 |

- El límite superior (`umbral`, 40 °C) se puede cambiar a distancia. La
  precaución empieza siempre 10 °C antes.
- Subir de nivel es inmediato. Para bajar de un nivel más grave hay que pasar
  el límite por 0,5 °C (histéresis), para que el LED y la alarma no oscilen.
- En los niveles de aviso (frío extremo, precaución y alerta) el LED muestra
  siempre su color, aunque se haya elegido un color manual.

## 3. Firmware (carpeta `wokwi/`)

![Firmware orientado a eventos](img/firmware_eventos.png)

| Módulo | Responsabilidad |
|---|---|
| `main.py` | Crea los módulos, conecta los eventos con sus manejadores, ejecuta comandos remotos y el bucle principal |
| `config.py` | Todos los parámetros: pines, tiempos, tópicos y umbrales. Se crea a partir de `config.example.py` |
| `events.py` | `EventBus`: cola de eventos con suscriptores (`on`, `emit`, `process`) |
| `sensors.py` | `SensorDHT22`, `SensorLuz` (mapeo ADC → lux), `Boton` (IRQ con antirrebote) y `LectorSensores` |
| `alerts.py` | `EvaluadorAlertas`: clasifica la temperatura en 5 niveles con histéresis |
| `actuators.py` | `LedRGB` (PWM, colores por nivel) y `Buzzer` (patrón no bloqueante) |
| `display.py` | `Pantalla`: 3 pantallas del LCD + mensaje remoto; solo reescribe las líneas que cambian |
| `wifi_manager.py` | Máquina de estados de Wi-Fi no bloqueante con backoff y reinicio de interfaz |
| `mqtt_manager.py` | Cliente MQTT robusto: Last Will, espera no bloqueante del CONNACK, keepalive, cola de pendientes y reconexión |
| `umqtt_simple.py`, `lcd_api.py`, `i2c_lcd.py` | Bibliotecas incluidas en el proyecto porque Wokwi no las trae (licencia MIT) |
| `diag_mqtt.py` | Diagnóstico independiente: mide DNS, TCP y CONNACK contra varios brokers |

### Programación orientada a eventos

- **Productores:** el bucle de lectura (`lectura`), la IRQ del botón (`boton`),
  MQTT (`comando`, `mqtt`, `red_reiniciar`) y Wi-Fi (`wifi`).
- **Evaluador:** escucha `lectura` y emite `nivel_cambio`, `umbral_superado` y
  `frio_extremo`.
- **Consumidores:** los manejadores de `main.py` cambian el LED, la alarma y el
  LCD, publican eventos y responden ACK.
- La interrupción del botón **solo marca una bandera**. El trabajo real se
  hace en el bucle principal, donde se pueden usar red, I2C y memoria dinámica
  sin riesgo.

### Bucle no bloqueante

No hay `time.sleep` largos. Cada vuelta dura unos 10 ms y usa
`ticks_ms`/`ticks_diff` para decidir qué toca hacer. Las operaciones de red
tienen tiempos máximos:

| Operación | Bloqueo máximo |
|---|---|
| Conexión TCP al broker | `MQTT_SOCKET_TIMEOUT_S` = 5 s |
| Espera del CONNACK | **ninguno**: se comprueba en cada vuelta, hasta 20 s |
| `publish` con QoS 1 (espera del PUBACK) | 5 s, luego error y reconexión |
| Lectura de mensajes (`check_msg`) | ninguno (socket no bloqueante) |
| Wi-Fi | ninguno (máquina de estados) |

## 4. Comunicación MQTT

Prefijo único en el broker compartido: `ds8/lopez-q7m3/estacion`
(`APELLIDO`-`SUFIJO`, configurable). Client ID del dispositivo:
`ds8-lopez-q7m3-pico-<id>`.

| Tópico | Sentido | QoS | Retenido | Contenido |
|---|---|---|---|---|
| `…/telemetria` | Pico → puente | 0 | no | `{seq, temp, hum, luz_raw, lux, luz_pct, luz_nivel, nivel, umbral, led, buzzer, dht_ok, uptime_s, uptime_tx_s}` |
| `…/eventos` | Pico → puente | 1 | no | `{tipo, detalle, nivel, uptime_s, uptime_tx_s, …}` |
| `…/estado` | Pico → puente | 1 | **sí** | `online` al conectar; `offline` como **Last Will** |
| `…/cmd` | puente → Pico | 1 | no | `{id, cmd, valor}` |
| `…/ack` | Pico → puente | 1 | no | `{id, cmd, ok, detalle, config}` |
| `…/puente/estado` | puente | 1 | sí | `online` / `offline` (Last Will del puente) |

La telemetría usa QoS 0 y no se guarda en cola durante una caída, porque un
dato viejo no aporta. Los eventos y los ACK usan QoS 1 y se guardan (hasta 20)
para enviarlos al reconectar.

### Comandos remotos

| Comando JSON | Texto (TalkBack / consola) | Efecto |
|---|---|---|
| `set_led` | `led:auto` · `led:rojo` · `led:off` | Modo del LED (`auto` recomendado) |
| `buzzer` | `buzzer:on` · `buzzer:off` | Encender o silenciar el buzzer |
| `set_umbral_temp` | `umbral:40` | Límite de alerta por calor (20 a 80 °C) |
| `set_intervalo` | `intervalo:10` | Segundos entre telemetrías (2 a 3600) |
| `lcd_mensaje` | `msg:Hola profe` | Mensaje en el LCD durante 10 s (máx. 32 caracteres) |
| `set_config` | JSON | Umbral, intervalo y LED a la vez; lo usa la restauración automática |
| `get_config` | `config` | Devuelve la configuración en el ACK |

## 5. Puente (carpeta `bridge/`)

| Módulo | Responsabilidad |
|---|---|
| `main.py` | Arranque, manejadores MQTT, bucle de tareas, cierre limpio (Ctrl+C / SIGTERM) |
| `config.py` | Lee `bridge/.env` y las variables de entorno |
| `mqtt_bridge.py` | Cliente paho-mqtt 2.x (`CallbackAPIVersion.VERSION2`), reconexión automática y Last Will propio |
| `database.py` | Acceso a SQLite (modo WAL, lock entre hilos) y marcas de tiempo UTC |
| `command_router.py` | Traducción texto → JSON, validación, registro, envío, ACK, tiempos máximos y restauración |
| `thingspeak_client.py` | Escritura en el canal y lectura de TalkBack, en un hilo propio |
| `enviar_comando.py` | CLI: registra un comando y espera su resultado |
| `query_history.py` | CLI con `argparse` para las consultas de `sql/queries.sql` |

Hilos del puente:
- **Red de paho-mqtt:** recibe los mensajes y los guarda.
- **Principal:** cada 0,5 s envía los comandos pendientes, y cada 5 s revisa
  los tiempos máximos (`sin_ack`, `expirado`).
- **Nube:** habla con ThingSpeak. Una petición HTTP lenta no retrasa los
  comandos MQTT.

### Base de datos

![Modelo de datos](img/base_datos.png)

| Tabla | Contenido |
|---|---|
| `lecturas` | Cada telemetría, con la marca UTC del puente y `ts_thingspeak` si se envió a la nube |
| `eventos` | Eventos del dispositivo, del broker (online/offline) y del puente. `ts` es la hora estimada en que ocurrió el evento; `diferido = 1` si esperó en la cola del Pico |
| `comandos` | Ciclo de vida de cada comando: origen, texto original, JSON enviado, estado y ACK |
| `config_dispositivo` | Última configuración confirmada por un ACK (umbral, intervalo y LED) |

Esquema en [`sql/schema.sql`](../sql/schema.sql); consultas de históricos en
[`sql/queries.sql`](../sql/queries.sql).

### Ciclo de vida de un comando

![Estados de un comando](img/estados_comando.png)

## 6. Decisiones de diseño

| Decisión | Motivo |
|---|---|
| Marca de tiempo oficial en el puente (UTC, ISO 8601) | Sin NTP fiable en Wokwi; un único reloj para SQLite y ThingSpeak |
| `uptime_tx_s` en cada mensaje | Permite calcular cuánto esperó un evento en la cola del Pico y fecharlo cuando ocurrió, no cuando llegó |
| El comando se guarda en SQLite **antes** de enviarlo | Nada se pierde si el puente o la red caen a mitad de camino |
| TalkBack: leer → guardar → borrar (no *Execute*) | *Execute* saca el comando de la cola al leerlo; si la respuesta se pierde, el comando desaparece |
| Los comandos solo salen con el dispositivo `online` | El Pico usa `clean_session`: lo publicado mientras está apagado se perdería |
| La restauración de configuración sale antes que los comandos pendientes | Un comando del usuario enviado con el Pico apagado no queda pisado por la configuración anterior |
| Espera del CONNACK no bloqueante (20 s) | El broker público de HiveMQ, cuando está saturado, tarda más de 5 s en aceptar conexiones |
| 3 fallos de DNS seguidos → reinicio del Wi-Fi | Recupera un enlace que el driver da por conectado pero que no resuelve nombres |
| ThingSpeak: 1 muestra cada 20 s; historial completo en SQLite | Respeta el límite de 15 s de la licencia gratuita con margen |
| LED: los avisos tienen prioridad sobre el color manual | Una alerta nunca queda oculta por un color fijo guardado |

## 7. Limitaciones conocidas

- **Broker público compartido:** HiveMQ puede retrasar o rechazar conexiones
  cuando está saturado. El sistema reintenta y sigue funcionando en local,
  pero la entrega depende de un servicio sin garantías. Para producción se
  usaría un broker propio o de pago con TLS y autenticación.
- **Sin cifrado ni autenticación en MQTT (puerto 1883):** cualquiera que
  conozca el prefijo podría publicar comandos. El prefijo con sufijo
  aleatorio reduce las colisiones accidentales, pero no es una medida de
  seguridad.
- **Tiempo simulado:** en Wokwi, `uptime_s` cuenta segundos de simulación,
  que pueden ir más lentos que los reales. La hora estimada de los eventos
  diferidos es aproximada; `ts_recepcion` guarda el instante exacto.
- **Un solo dispositivo por prefijo:** la configuración guardada no distingue
  dispositivos.
