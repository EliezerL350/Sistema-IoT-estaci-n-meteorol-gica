# Flujo de datos

Este documento describe los cuatro recorridos de la información:
1. **Telemetría:** del sensor al panel en la nube.
2. **Eventos:** cambios de nivel, alarmas, botón y red.
3. **Comandos:** de la nube o la consola al dispositivo, con confirmación.
4. **Reconexión:** qué pasa cuando se corta la red y cómo se recupera el estado.

Los diagramas están en Mermaid en la carpeta [`diagramas/`](diagramas/) y
renderizados como PNG en [`img/`](img/).

---

## 1. Telemetría: sensor → SQLite → ThingSpeak

![Flujo de telemetría](img/flujo_telemetria.png)

| Paso | Dónde | Qué ocurre | Frecuencia |
|---|---|---|---|
| 1 | Pico W | `LectorSensores.leer()` mide DHT22 y fotorresistencia y emite `lectura` | cada 2 s |
| 2 | Pico W | `EvaluadorAlertas` calcula el nivel; los manejadores actualizan LED, buzzer y LCD | en cada lectura |
| 3 | Pico W → broker | `publicar_telemetria()` envía el JSON a `…/telemetria` (QoS 0) | cada `intervalo` s (10 s) |
| 4 | Puente | `on_telemetria()` añade la marca UTC y hace `INSERT` en `lecturas` | por cada mensaje |
| 5 | Puente → ThingSpeak | El hilo nube toma la última lectura no enviada y hace `POST /update.json` con `created_at` | 1 cada 20 s |
| 6 | Puente | Marca `lecturas.ts_thingspeak` | tras cada escritura correcta |

Ejemplo real de telemetría recibida (prueba del 5 de noviembre):

```json
{"seq": 7, "temp": 34.1, "hum": 40.0, "luz_raw": 16003, "lux": 500.6, "luz_pct": 61,
 "luz_nivel": "dia", "nivel": "alerta", "umbral": 30.0, "led": "auto",
 "buzzer": "alarma", "dht_ok": true, "uptime_s": 45}
```

En esa prueba la escala de temperatura era la anterior, con umbral de 30 °C.

### De la fotorresistencia al nivel de luz

`read_u16()` devuelve 0 a 65535. Con más luz, el valor **baja**. Pasos:
1. `r = raw / 65535`
2. `R_ldr = 10 kΩ · r / (1 − r)`
3. `lux = (50 kΩ · 10^0,7 / R_ldr)^(1/0,7)`
4. Porcentaje en escala logarítmica entre 0,1 y 100 000 lux.
5. Nivel: < 10 `oscuro`, < 400 `tenue`, < 10 000 `dia`, resto `sol`.

| lux | 0,1 | 1 | 10 | 100 | 500 | 1 000 | 10 000 | 100 000 |
|---|---|---|---|---|---|---|---|---|
| raw esperado | ~65 020 | ~63 010 | ~54 610 | ~32 750 | ~16 010 | ~10 880 | ~2 500 | ~510 |

Valor medido en Wokwi a 500 lux: `luz_raw = 16003` → `lux = 500.6`.

### Campos del canal de ThingSpeak

| Campo | Dato | Origen en `lecturas` |
|---|---|---|
| field1 | Temperatura (°C) | `temp` |
| field2 | Humedad (%) | `hum` |
| field3 | Luz (lux) | `lux` |
| field4 | Luz (%) | `luz_pct` |
| field5 | Nivel (−2 a 2) | `nivel` → −2 frío extremo, −1 frío, 0 normal, 1 precaución, 2 alerta |
| field6 | Umbral (°C) | `umbral` |
| field7 | Dispositivo online (1/0) | estado del Last Will |
| field8 | Buzzer sonando (1/0) | `buzzer` ∈ {`on`, `alarma`} |
| status | Texto | `nivel=… led=… buzzer=… seq=…` |

## 2. Eventos

| Evento (`tipo`) | Lo genera | Cuándo |
|---|---|---|
| `inicio` | firmware | al arrancar |
| `nivel_cambio` | `alerts.py` | cambia el nivel de temperatura |
| `umbral_superado` | `alerts.py` | se entra en `alerta` (> umbral) |
| `frio_extremo` | `alerts.py` | se entra en `frio_extremo` (< 5 °C) |
| `alarma_silenciada` / `boton_pantalla` | botón | pulsación con o sin alarma sonando |
| `wifi_conectada` / `wifi_perdida` / `wifi_reinicio` | `wifi_manager.py` | cambios del enlace |
| `mqtt_conectado` | `mqtt_manager.py` | cada conexión al broker (incluye la configuración vigente) |
| `sensor_error` | `sensors.py` | 3 lecturas fallidas seguidas del DHT22 |
| `comando_invalido` | `mqtt_manager.py` | JSON mal formado en `…/cmd` |
| `estado_online` / `estado_offline` | broker (puente) | mensaje en `…/estado`, incluido el Last Will |
| `puente_inicio` / `puente_detenido` / `ack_desconocido` | puente | ciclo de vida del puente |

### Hora de un evento diferido

Si el Pico no tiene red, el evento espera en su cola. Al enviarlo, el
firmware añade `uptime_tx_s` (uptime en el momento del envío) y el puente
calcula:

```
retraso   = uptime_tx_s − uptime_s
ts        = hora de recepción − retraso
diferido  = 1 si retraso ≥ 2 s
```

En las pruebas se registró un evento diferido con **33 s** de retraso, fechado
correctamente en el momento en que ocurrió.

## 3. Comandos: nube o consola → dispositivo → ACK

![Flujo de comandos](img/flujo_comandos.png)

1. **Entrada.**
   - Desde la nube: el usuario añade un texto en TalkBack (`umbral:40`). Cada
     5 s el puente lee la cola **sin consumirla**.
   - Desde la consola: `enviar_comando.py "umbral:40"`.
2. **Traducción y validación** (`command_router.py`): `umbral:40` →
   `{"cmd":"set_umbral_temp","valor":40.0}`. Si no valida, queda `rechazado`
   y no se envía.
3. **Registro antes de enviar:** `INSERT` en `comandos` con estado
   `pendiente`. Solo después se borra de TalkBack.
4. **Envío:** cuando el dispositivo está `online`, el puente publica
   `{"id":33,"cmd":"set_umbral_temp","valor":40.0}` en `…/cmd` (QoS 1) y pasa
   el comando a `enviado`.
5. **Ejecución y ACK:** el Pico valida, ejecuta y responde en `…/ack`:
   ```json
   {"id": 33, "cmd": "set_umbral_temp", "ok": true, "detalle": "umbral=40.0 C",
    "config": {"umbral": 40.0, "intervalo": 10, "led": "auto"}}
   ```
6. **Cierre:** el puente pasa el comando a `ok` o `error` y, si es un comando
   de configuración, guarda `config` en `config_dispositivo`. Sin ACK en
   30 s → `sin_ack`. Pendiente más de 10 min → `expirado`.

![Estados de un comando](img/estados_comando.png)

## 4. Reconexión y restauración de la configuración

![Flujo de reconexión](img/flujo_reconexion.png)

1. **Sin red:** el Pico sigue midiendo y mostrando en LCD, LED y buzzer. Los
   eventos y ACK van a una cola de hasta 20.
2. **Reintentos con espera creciente:** 2 s, 4 s, 8 s… hasta 60 s. Si el DNS
   falla 3 veces seguidas, se reinicia la interfaz Wi-Fi.
3. **Conexión:** TCP, CONNECT con Last Will `estado=offline` y espera no
   bloqueante del CONNACK (hasta 20 s). Luego SUBSCRIBE a `…/cmd` y
   `estado=online` (retenido).
4. **Restauración:** al ver `online`, el puente envía `set_config` con la
   última configuración confirmada (`auto_restore`). Sale antes que cualquier
   otro comando pendiente.
5. **Vaciado de la cola:** el Pico envía los eventos acumulados con
   `uptime_tx_s`; el puente los fecha y los marca como diferidos.
6. **Caída sin aviso:** si el Pico se apaga o pierde la red, el broker publica
   el Last Will `offline` tras 1,5 × keepalive (unos 90 s). El puente lo
   registra y ThingSpeak apaga la lámpara *Dispositivo online*.

Ejemplo real (prueba del 16 de noviembre): tras un `ETIMEDOUT` el Pico
reconectó en 2 s y el puente le restauró `{"umbral": 40.0, "intervalo": 10, "led": "auto"}`.
