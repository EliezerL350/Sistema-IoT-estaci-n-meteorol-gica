# Guía de capturas

Las capturas van en la carpeta [`docs/capturas/`](capturas/), con los nombres
exactos de la tabla para que el README y el plan de pruebas las encuentren.
El proyecto exportado desde Wokwi se guarda como `wokwi/estacion-wokwi.zip`.

## Preparación (una sola vez)

1. **Puente en marcha** con ThingSpeak habilitado: `python bridge\main.py`.
2. **Configuración guardada correcta.** `python bridge\query_history.py config`
   debe mostrar `umbral 40.0`, `intervalo 10` y `led "auto"`. Si no, ejecuta
   `enviar_comando.py "umbral:40"` y `"led:auto"`.
3. **Wokwi** abierto y la simulación en marcha, con la consola serial visible.
4. **Navegador** con dos pestañas: el canal de ThingSpeak (*Private View*) y la
   página del TalkBack.
5. **Herramienta de capturas:** en Windows, `Win + Shift + S`. Guarda en PNG.

> Para que las capturas de ThingSpeak muestren cada cambio, deja **unos 30 s**
> entre un valor de temperatura y el siguiente: el puente envía 1 lectura cada 20 s.

## Capturas

| # | Archivo | Qué debe verse | Cómo obtenerla | Prueba |
|---|---|---|---|---|
| 1 | `01_circuito.png` | El circuito completo: Pico W, DHT22, fotorresistencia, LED RGB, buzzer, LCD y botón con sus cables | Wokwi, simulación **detenida**, zoom para que se vean todos los componentes | — |
| 2 | `02_diagram_json.png` | La pestaña `diagram.json` con las conexiones | Wokwi, pestaña `diagram.json` | — |
| 3 | `03_arranque_consola.png` | Consola desde `Estacion meteorologica IoT` hasta `[MQTT] conectado; suscrito a …/cmd` | Wokwi, tras iniciar | P01–P03 |
| 4 | `04_nivel_frio_extremo.png` | DHT22 a **0 °C**: LED **azul**, LCD `FRIO EXT`, consola con `frio_extremo` | Clic en el DHT22, temperatura 0 | P06 |
| 5 | `05_nivel_frio.png` | DHT22 a **10 °C**: LED **celeste**, LCD `FRIO` | Temperatura 10 | P06 |
| 6 | `06_nivel_normal.png` | DHT22 a **20 °C**: LED **verde**, LCD `NORMAL` | Temperatura 20 | P06 |
| 7 | `07_nivel_precaucion.png` | DHT22 a **35 °C**: LED **amarillo**, LCD `PRECAUC` | Temperatura 35 | P07 |
| 8 | `08_nivel_alerta.png` | DHT22 a **45 °C**: LED **rojo**, LCD `ALERTA`, consola con `umbral_superado: T=45.0 C > umbral 40.0 C` | Temperatura 45 | P08 |
| 9 | `09_boton_silencio.png` | Con la alerta activa, consola con `[BTN] alarma silenciada` | Clic en el botón azul durante la alerta | P09 |
| 10 | `10_lcd_pantallas.png` | Las pantallas 2 y 3 del LCD: `WiFi:OK MQTT:OK / Umbral:40.0°C` e `Int:10s LED:auto` | Sin alarma, pulsar el botón dos veces (dos recortes en una imagen, o dos archivos `10a`/`10b`) | P09 |
| 11 | `11_hivemq_mqtt.png` | El cliente web de HiveMQ suscrito a `ds8/lopez-q7m3/estacion/#` con mensajes de `telemetria`, `eventos` y `estado` | <https://www.hivemq.com/demos/websocket-client/> | P04 |
| 12 | `12_puente_log.png` | Consola del puente con `lectura #…`, `ThingSpeak entrada …` y un comando `-> ok` | PowerShell donde corre `bridge\main.py` | P13, P21 |
| 13 | `13_enviar_comando.png` | `enviar_comando.py "msg:Hola profe"` → `pendiente / enviado / ok` y, en Wokwi, el LCD con el mensaje | Dos ventanas lado a lado | P14 |
| 14 | `14_comando_rechazado.png` | `enviar_comando.py "umbral:abc"` → `RECHAZADO por el puente: umbral no numerico` | PowerShell | P15 |
| 15 | `15_restauracion.png` | Tras reiniciar Wokwi, la consola con `[CMD] recibido … cmd=set_config` y su `[ACK] … ok=True` | Detener ▶ y volver a iniciar | P16 |
| 16 | `16_query_history.png` | Salidas de `resumen`, `lecturas -n 10`, `por-hora --local` y `comandos` | PowerShell (puede ser más de una captura: `16a`, `16b`…) | P20 |
| 17 | `17_thingspeak_panel.png` | Panel completo: Gauges, Numeric Display, lámparas y gráficas con datos recientes | ThingSpeak, *Private View* | P21 |
| 18 | `18_thingspeak_alerta.png` | Gauge de temperatura en **rojo** y lámparas *CALOR EXTREMO* y *Buzzer sonando* encendidas | Con el DHT22 a 45 °C, tras unos 30 s | P22 |
| 19 | `19_thingspeak_frio.png` | Gauge en **azul** y lámpara *FRÍO EXTREMO* encendida | Con el DHT22 a 0 °C | P22 |
| 20 | `20_talkback_comando.png` | Página del TalkBack con el comando `msg:Hola desde la nube` añadido, y el LCD de Wokwi mostrándolo | Añadir el comando y capturar ambas ventanas | P23 |
| 21 | `21_talkback_sqlite.png` | `query_history.py comandos` con una fila de origen `talkback` y estado `ok` | PowerShell | P23 |
| 22 | `22_offline.png` | Lámpara *Dispositivo online* apagada y, en el puente, `dispositivo OFFLINE` | Detener Wokwi y esperar 2 minutos | P05, P24 |

## Exportar el proyecto de Wokwi

1. En Wokwi, pulsa **Save** para guardar los últimos cambios.
2. Abre el menú desplegable junto al botón **Save** y elige
   **Download project ZIP**.
3. Renombra el archivo a `estacion-wokwi.zip` y colócalo en `wokwi/`. El
   `.gitignore` deja pasar exactamente ese nombre.
4. Comprueba que dentro están `diagram.json`, `main.py` y el resto de módulos.
   Los ZIP de Wokwi incluyen también `wokwi-project.txt` con el enlace al
   proyecto.

> ⚠️ El ZIP lleva el `config.py` que tengas en Wokwi. Este proyecto no tiene
> secretos en el firmware (el apellido y el sufijo de los tópicos son
> públicos), así que se puede subir tal cual.
