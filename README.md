# División del trabajo — Estación Meteorológica IoT

**Desarrollo de Software VIII · Parcial #2**

| Integrante | Cédula |
|---|---|
| Andrés Zhang | 8-1013-1433 |
| Eliezer López | 20-14-7983 |
| Sharline Payne | 8-995-1847 |
| Yan Von Chong | 8-942-306 |

El proyecto se dividió en cuatro áreas, siguiendo el recorrido de los datos:
**dispositivo → comunicación → puente y base de datos → nube y documentación**.

| Integrante | Área | Archivos principales |
|---|---|---|
| Andrés Zhang | Hardware, sensores y actuadores | `diagram.json`, `sensors.py`, `alerts.py`, `actuators.py`, `display.py`, `lcd_api.py`, `i2c_lcd.py` |
| Eliezer López | Firmware: eventos y comunicación MQTT | `main.py`, `events.py`, `config.py`, `wifi_manager.py`, `mqtt_manager.py`, `umqtt_simple.py` |
| Sharline Payne | Puente Python y base de datos SQLite | `bridge/main.py`, `bridge/mqtt_bridge.py`, `bridge/database.py`, `bridge/command_router.py`, `bridge/enviar_comando.py`, `bridge/query_history.py`, `sql/` |
| Yan Von Chong | Nube ThingSpeak, pruebas y documentación | `bridge/thingspeak_client.py`, `bridge/.env`, canal y TalkBack de ThingSpeak, `docs/`, diagramas, capturas |

**Orden sugerido de la exposición:** Andrés → Eliezer → Sharline → Yan. Así se sigue el camino del dato, del sensor hasta la nube. Cada uno habla entre 1 y 2 minutos y después se hace la demo.

---

## Andrés Zhang — Hardware, sensores y actuadores

**Responsabilidad:** el circuito en Wokwi y todo lo que mide o actúa sobre el mundo físico.

**Qué hizo:**
- Diseñó el circuito en Wokwi (`diagram.json`) con la Raspberry Pi Pico W.
- Conectó y programó los **sensores**: DHT22 (temperatura y humedad, GP15) y fotorresistencia (luz, GP26/ADC0).
- Programó el **botón** con interrupción (IRQ) y antirrebote (GP16).
- Programó los **actuadores**: LED RGB por PWM (GP11-13), buzzer por PWM (GP14) y LCD 16x2 por I2C (GP4/GP5).
- Implementó la **clasificación de temperatura en 5 niveles** con histéresis (`alerts.py`).

### Qué va a decir

> "Yo me encargué del hardware. Usamos una Raspberry Pi Pico W simulada en Wokwi. Tiene dos sensores: un **DHT22**, que mide temperatura y humedad, y una **fotorresistencia**, que mide la luz. Como actuadores tenemos un **LED RGB**, un **buzzer** y una **pantalla LCD de 16x2**, y además un botón.
>
> El sistema clasifica la temperatura en **5 niveles**: frío extremo con LED azul y alarma, frío en celeste, normal en verde, precaución en amarillo desde 30 °C, y alerta en rojo con alarma por encima de 40 °C. El botón sirve para silenciar la alarma o cambiar de pantalla en el LCD.
>
> Para que el LED no parpadee cuando la temperatura está justo en un límite, usamos **histéresis**: para bajar de nivel hay que pasar el límite por medio grado."

### Preguntas que le pueden hacer

**¿Qué sensores y actuadores usaron y en qué pines?**\
Sensores: DHT22 en GP15 y fotorresistencia en GP26 (ADC0). Actuadores: LED RGB en GP11, GP12 y GP13; buzzer en GP14; LCD en GP4 (SDA) y GP5 (SCL). Botón en GP16.

**¿Qué es PWM?**\
Es encender y apagar una salida muy rápido para controlar cuánta energía recibe. Con eso regulamos el brillo de cada color del LED y el tono del buzzer.

**¿Qué es el ADC?**\
El convertidor analógico-digital. Convierte el voltaje de la fotorresistencia en un número de 0 a 65535. Con ese número calculamos los lux y el nivel de luz: oscuro, tenue, día o sol.

**¿Qué es I2C?**\
Un bus de comunicación de 2 cables (SDA para datos y SCL para el reloj). Lo usamos para hablar con el LCD, que tiene la dirección 0x27.

**¿Qué es la histéresis?**\
Un margen de 0,5 °C para bajar de nivel. Si la temperatura oscila justo en 40 °C, sin histéresis la alarma se encendería y apagaría sin parar.

**¿Cómo funciona el botón?**\
Usa una interrupción (IRQ) que solo marca una bandera. El trabajo se hace después en el bucle principal, porque dentro de una interrupción no es seguro usar la red ni el I2C. Además tiene antirrebote, para que una pulsación no se cuente varias veces.

**¿Dónde se cambian los límites de temperatura?**\
En `config.py`: `UMBRAL_TEMP_C` (40), `MARGEN_PRECAUCION_C` (10), `TEMP_NORMAL_MIN_C` (15) y `TEMP_FRIO_EXTREMO_C` (5). El color de cada nivel está en `actuators.py`, en `COLOR_POR_NIVEL`.

---

## Eliezer López — Firmware: eventos y comunicación MQTT

**Responsabilidad:** la lógica central del dispositivo y su conexión a internet.

**Qué hizo:**
- Programó el **bucle principal no bloqueante** (`main.py`).
- Implementó la **programación orientada a eventos** con un `EventBus` (`events.py`).
- Centralizó los parámetros en `config.py`.
- Programó la **conexión Wi-Fi** con reintentos (`wifi_manager.py`).
- Programó el **cliente MQTT** (`mqtt_manager.py`): Last Will, QoS 0 y 1, cola de pendientes y reconexión automática.
- Implementó la ejecución de **comandos remotos** con respuesta ACK.

### Qué va a decir

> "Yo me encargué del programa del dispositivo y de su comunicación. El programa está hecho en **MicroPython** y es **orientado a eventos**: hay un **EventBus** donde los sensores, el botón y la red publican eventos como *lectura*, *botón* o *comando*, y otros módulos los escuchan y reaccionan. Así cada módulo es independiente.
>
> El bucle principal **nunca se bloquea**: cada vuelta dura unos 10 milisegundos, así que los sensores y la pantalla siguen funcionando aunque la red esté lenta.
>
> Para comunicarse usamos **MQTT** con el broker público de **HiveMQ**. El dispositivo publica la telemetría, los eventos y las confirmaciones, y está suscrito al tópico de comandos. Si se cae la conexión, sigue funcionando en local y reintenta solo, esperando cada vez más tiempo."

### Preguntas que le pueden hacer

**¿Qué es MQTT?**\
Un protocolo liviano de mensajes, basado en publicar y suscribirse, muy usado en IoT. Un cliente publica en un tópico y el broker se lo entrega a todos los que están suscritos a ese tópico.

**¿Qué es un broker?**\
El servidor intermedio que recibe y reparte los mensajes. Usamos `broker.hivemq.com`, en el puerto 1883.

**¿Cuáles son los tópicos?**\
Todos empiezan con `ds8/lopez-q7m3/estacion/`. El dispositivo publica en `telemetria`, `eventos`, `estado` y `ack`, y está suscrito a `cmd`.

**¿Qué es QoS?**\
El nivel de garantía de entrega. Con QoS 0 el mensaje se envía una vez, sin confirmación, y lo usamos en la telemetría porque si se pierde una lectura llega otra enseguida. Con QoS 1 el mensaje llega al menos una vez, y lo usamos en eventos, comandos y ACK.

**¿Qué es el Last Will?**\
Un mensaje que el dispositivo deja registrado en el broker al conectarse. Si se cae sin avisar, el broker publica `offline` en su nombre a los 90 segundos aproximadamente. Así el resto del sistema se entera de que se desconectó.

**¿Qué significa "orientado a eventos"?**\
Que los módulos no se llaman directamente entre sí. Uno emite un evento (por ejemplo, `lectura`) y los que están suscritos a ese evento reaccionan. Eso lo hace el `EventBus` de `events.py`.

**¿Qué pasa si se cae la red?**\
El dispositivo sigue midiendo y mostrando alertas en local, y guarda los eventos pendientes en una cola de hasta 20. Reintenta esperando 2, 4, 8 segundos y así hasta 60. Cuando vuelve la conexión, envía lo que tenía en cola.

**¿Qué es el CONNACK?**\
La respuesta del broker que confirma la conexión. Como HiveMQ a veces tarda mucho, la esperamos hasta 20 segundos sin congelar el programa.

---

## Sharline Payne — Puente Python y base de datos SQLite

**Responsabilidad:** el programa del PC que conecta el dispositivo con la base de datos y procesa los comandos.

**Qué hizo:**
- Programó el **puente** (`bridge/main.py`, `mqtt_bridge.py`) con paho-mqtt.
- Diseñó la **base de datos SQLite** (`sql/schema.sql`) con 4 tablas.
- Programó el **enrutador de comandos** (`command_router.py`), con traducción, validación y estados.
- Implementó la **restauración automática** de la configuración.
- Escribió las **11 consultas de históricos** (`sql/queries.sql`) y las herramientas de consola.

### Qué va a decir

> "Yo me encargué del **puente**, que es un programa en Python que corre en la computadora. Hace falta porque MicroPython no tiene base de datos: el puente recibe por MQTT todo lo que manda el dispositivo y lo guarda en **SQLite** con la hora exacta.
>
> La base tiene **4 tablas**: *lecturas*, con cada medición; *eventos*, con las alarmas y conexiones; *comandos*, con cada comando y su estado; y *config_dispositivo*, con la última configuración confirmada.
>
> El puente también procesa los **comandos**. Por ejemplo, si uno escribe `umbral:40`, el puente lo traduce a JSON, lo valida, lo guarda y recién después lo envía. Cuando el dispositivo responde con su confirmación, el comando pasa a *ok*. Si el comando no es válido, lo rechaza sin enviarlo.
>
> Para consultar el historial tenemos 11 consultas SQL, y las ejecutamos con `query_history.py`."

### Preguntas que le pueden hacer

**¿Por qué usan un puente? ¿Por qué el Pico no guarda los datos directamente?**\
Porque MicroPython no tiene SQLite. Además, con el puente las claves de la nube no salen de la computadora y hay una sola hora oficial para todo el sistema.

**¿Qué guarda cada tabla?**\
`lecturas`: temperatura, humedad, luz, nivel y hora de cada medición. `eventos`: alarmas, pulsaciones del botón y conexiones o desconexiones. `comandos`: cada comando con su origen, estado y respuesta. `config_dispositivo`: el umbral, el intervalo y el modo del LED vigentes.

**¿Cuáles son los estados de un comando?**\
`pendiente` cuando se registra, `enviado` cuando sale por MQTT, `ok` o `error` según la respuesta del dispositivo, y `rechazado` si no es válido. Queda `sin_ack` si no hay respuesta en 30 segundos y `expirado` si pasa más de 10 minutos pendiente.

**¿Por qué guardan el comando antes de enviarlo?**\
Para no perderlo si se cae la red o el puente a mitad del envío. Queda registrado y se puede reenviar.

**¿Qué pasa si mando `umbral:abc`?**\
El puente lo rechaza porque no es un número. No llega al dispositivo y queda guardado como `rechazado`, junto con el motivo.

**¿Qué es la restauración de configuración?**\
Cuando el dispositivo se reinicia vuelve a sus valores por defecto. Por eso, cuando se conecta, el puente le reenvía automáticamente la última configuración confirmada.

**¿Qué consultas de históricos tienen?**\
Once: últimas lecturas, lecturas entre dos fechas, promedio por hora y por día, eventos, eventos por tipo, alertas, comandos, comandos por estado, configuración actual y un resumen general. También se pueden exportar a CSV.

---

## Yan Von Chong — Nube ThingSpeak, pruebas y documentación

**Responsabilidad:** la plataforma en la nube, la verificación del sistema y la documentación de la entrega.

**Qué hizo:**
- Creó y configuró el **canal de ThingSpeak** con 8 campos y el **panel en tiempo real**.
- Configuró **TalkBack** para enviar comandos desde la nube.
- Programó el **cliente de ThingSpeak** (`thingspeak_client.py`).
- Manejó las claves de forma segura en `bridge/.env`.
- Hizo las **pruebas de integración** y redactó la **documentación**.

### Qué va a decir

> "Yo me encargué de la **nube**, las pruebas y la documentación. Usamos **ThingSpeak**, la plataforma IoT de MathWorks, la empresa de MATLAB. Tiene un **canal** con 8 campos (temperatura, humedad, luz, nivel, umbral, estado de conexión y buzzer) y un **panel en tiempo real** con medidores, lámparas y gráficas.
>
> El puente escribe en ThingSpeak **cada 20 segundos**, porque la versión gratuita solo permite una escritura cada 15 segundos.
>
> Para el **control desde la nube** usamos **TalkBack**, que es una cola de comandos. Uno escribe, por ejemplo, `msg:Hola`; el puente revisa la cola cada 5 segundos, guarda el comando, lo borra de la cola y se lo manda al dispositivo.
>
> Probé el sistema completo: conexión, alertas, comandos desde la consola y desde la nube, y reconexión cuando se cae la red."

### Preguntas que le pueden hacer

**¿Qué es ThingSpeak?**\
Una plataforma IoT en la nube de MathWorks. Recibe datos por internet, los guarda y los grafica. La usamos para el panel en tiempo real y para enviar comandos con TalkBack.

**¿Por qué ThingSpeak y no otra plataforma?**\
El enunciado la recomendaba para empezar. Además es gratuita y ya trae el panel y la cola de comandos sin programar nada extra.

**¿Qué campos tiene el canal?**\
1 temperatura, 2 humedad, 3 luz en lux, 4 luz en %, 5 nivel (de −2 a 2), 6 umbral, 7 online (1 o 0) y 8 buzzer (1 o 0).

**¿Por qué cada 20 segundos?**\
Porque la licencia gratuita solo permite una escritura cada 15 segundos por canal, y dejamos un margen. El historial completo, con todas las lecturas, queda en SQLite.

**¿Cómo llega un comando desde la nube al dispositivo?**\
Se escribe en TalkBack. El puente lee la cola cada 5 segundos, guarda el comando en SQLite, lo borra de TalkBack, lo valida y lo envía por MQTT. El dispositivo lo ejecuta y responde con un ACK.

**¿Por qué el puente guarda el comando antes de borrarlo de TalkBack?**\
Para que no se pierda. Si se borrara primero y justo se cayera la red, el comando desaparecería sin haberse ejecutado.

**¿Dónde están las claves de ThingSpeak?**\
En `bridge/.env`, solo en la computadora del puente. Ese archivo no se sube al repositorio, así que las claves no quedan expuestas.

**¿Cómo probaron que funciona?**\
Con el sistema completo corriendo: Wokwi, HiveMQ, el puente y ThingSpeak. Probamos los 5 niveles de temperatura, el botón, los comandos desde la consola, el registro en SQLite, el panel de la nube y la reconexión cuando se cae la red.

**¿El sistema es seguro?**\
Para la evaluación no: MQTT va sin cifrado por un broker público, porque así lo pide el examen. En un sistema real usaríamos un broker propio con TLS y contraseña.

---

## Trabajo en conjunto

Todo el grupo participó en:
- La elección del escenario (estación meteorológica) y el diseño de la arquitectura.
- La integración final de todas las partes.
- La resolución de problemas de conexión con Wokwi y HiveMQ.
- La preparación de la sustentación.

**Pregunta que puede ir a cualquiera: "¿Qué hace el sistema en general?"**

> "Es una estación meteorológica IoT. Un dispositivo simulado en Wokwi mide temperatura, humedad y luz, y reacciona en local con el LED, el buzzer y la pantalla. Envía los datos por MQTT a un puente en Python, que los guarda en SQLite y los publica en ThingSpeak. Desde la consola o desde la nube se pueden enviar comandos al dispositivo, y este confirma cada uno."
