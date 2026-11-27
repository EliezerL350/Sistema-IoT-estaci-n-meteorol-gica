# Configuración de la nube: ThingSpeak

Este documento explica, paso a paso, cómo crear y conectar la parte en la nube
de la estación meteorológica: el **canal** con su panel en tiempo real y el
**TalkBack** para enviar comandos desde la nube al dispositivo.

> El Pico W **no** habla con ThingSpeak. Lo hace el puente (`bridge/`), que ya
> tiene los datos en SQLite. Así el dispositivo solo necesita MQTT y las claves
> de ThingSpeak nunca salen del PC.

```mermaid
flowchart LR
    P[Pico W<br/>Wokwi] -- MQTT telemetria/eventos/ack --> B[(Puente<br/>Python + SQLite)]
    B -- MQTT cmd --> P
    B -- "POST /update.json<br/>1 cada 20 s" --> C[Canal ThingSpeak<br/>panel en tiempo real]
    U[Usuario] -- "Add a new command<br/>p. ej. led:rojo" --> T[TalkBack<br/>cola de comandos]
    B -- "GET commands.json (leer)<br/>DELETE command (borrar)" --> T
```

---

## 1. Crear la cuenta

1. Entra en <https://thingspeak.mathworks.com> y pulsa **Sign In**.
2. Inicia sesión con tu cuenta de MathWorks o crea una con **Create one!**.
3. Si te pregunta el uso, elige la licencia gratuita (*Free*). Sus límites
   están en la [sección 7](#7-límites-de-la-licencia-gratuita-y-decisiones).

## 2. Crear el canal

1. Menú **Channels → My Channels** y botón **New Channel**.
2. Completa el formulario:
   - **Name:** `Estacion meteorologica DS8 - Lopez`
   - **Description:** `Pico W (Wokwi) -> MQTT -> puente Python -> ThingSpeak. DHT22 + LDR.`
   - Marca las casillas de **Field 1 a Field 8** y escribe sus nombres
     **exactamente en este orden**. El puente escribe por número de campo:

     | Campo | Nombre | Valor que envía el puente |
     |---|---|---|
     | Field 1 | `Temperatura (C)` | °C del DHT22 |
     | Field 2 | `Humedad (%)` | % del DHT22 |
     | Field 3 | `Luz (lux)` | lux estimados de la fotorresistencia |
     | Field 4 | `Luz (%)` | 0–100, escala logarítmica |
     | Field 5 | `Nivel` | −2 = frío extremo, −1 = frío, 0 = normal, 1 = precaución, 2 = alerta |
     | Field 6 | `Umbral (C)` | umbral vigente en el dispositivo |
     | Field 7 | `Online` | 1 = dispositivo conectado, 0 = desconectado |
     | Field 8 | `Buzzer` | 1 = sonando (alarma o manual), 0 = apagado |

   - Los demás campos (Metadata, Tags, Latitude, etc.) son opcionales.
3. Pulsa **Save Channel** al final del formulario.
4. En la página del canal, anota el **Channel ID** que aparece bajo el nombre.
5. (Opcional, recomendado para la entrega) En la pestaña **Sharing**, elige
   compartir la vista del canal con todo el mundo. Así el profesor puede ver
   la **Public View** sin tu cuenta.

## 3. Copiar la Write API Key

1. En el canal, abre la pestaña **API Keys**.
2. Copia la **Write API Key**. El puente solo necesita esta. La *Read API Key*
   no hace falta.
3. Pégala en `bridge/.env`, como se explica en la [sección 8](#8-configurar-el-puente).

> ⚠️ Nunca pongas la clave en un archivo que se suba a GitHub. `bridge/.env`
> está en `.gitignore`. Si la expones por error, usa **Generate New Write API
> Key** en la misma pestaña.

## 4. Panel en tiempo real

ThingSpeak crea automáticamente una gráfica por cada campo en las pestañas
**Private View** y **Public View**. Los widgets que añadas en la vista
privada solo se ven allí; para la vista pública hay que repetirlos en esa
pestaña.

### 4.1 Ajustar las gráficas

En cada gráfica, abre sus opciones con el icono de edición de su esquina
superior derecha y ajusta:
- **Title:** igual que el campo.
- **Results:** `60`, para ver unos 20 minutos a 1 punto cada 20 s.
- **Type:** `line`. Para *Nivel*, *Online* y *Buzzer* queda mejor `step`.
- **Y-Axis Min / Y-Axis Max:** en *Nivel* pon `-2` y `2`, y en el campo *Y-Axis*
  escribe `-2 frio ext | -1 frio | 0 normal | 1 precauc | 2 alerta`. En *Online*
  y *Buzzer*, `0` y `1`.
- **Dynamic:** `true`, para que se actualice sola.

Puedes cerrar las gráficas de los campos 7 y 8 y dejar solo sus lámparas
(4.2).

### 4.2 Añadir widgets

Pulsa **Add Widgets**, elige el tipo, rellena las opciones y guarda. Panel
propuesto:

| Widget | Name | Field | Opciones |
|---|---|---|---|
| **Gauge** | Temperatura | 1 | Min `-10`, Max `60`, Units `C`, Tick Interval `5`. Range, **en este orden**: `-10–5` azul, `5–15` celeste, `15–30` verde, `30–40` amarillo, `40–60` rojo |
| **Gauge** | Humedad | 2 | Min `0`, Max `100`, Units `%`. Range: `0–20` amarillo, `20–90` verde, `90–100` amarillo |
| **Numeric Display** | Luz | 3 | Units `lux`, Data Type decimal con 1 decimal |
| **Numeric Display** | Umbral | 6 | Units `C`, 1 decimal |
| **Lamp Indicator** | CALOR EXTREMO | 5 | Condición: field 5 mayor que `1.5`, color rojo |
| **Lamp Indicator** | FRÍO EXTREMO | 5 | Condición: field 5 menor que `-1.5`, color azul |
| **Lamp Indicator** | Dispositivo online | 7 | Condición: field 7 mayor que `0.5`, color verde |
| **Lamp Indicator** | Buzzer sonando | 8 | Condición: field 8 mayor que `0.5`, color naranja (o el más parecido) |

Las lámparas usan "mayor que" / "menor que" con valores intermedios (1.5,
0.5) para no depender de una comparación de igualdad: cada lámpara solo
admite una condición y un color. La precaución no lleva lámpara propia; se
ve en el color amarillo del Gauge y en la gráfica *Nivel*.

- **Update Interval:** pon `15` en todos. Es el mínimo que admite la lámpara y
  no tiene sentido refrescar más rápido que los datos (1 cada 20 s).
- **Rangos del Gauge:** si dos rangos se solapan, el que está más abajo en la
  lista gana. Los colores de *Temperatura* reproducen los niveles del LED: azul
  < 5 °C, celeste 5–14,9, verde 15–29,9, amarillo 30–40 y rojo > 40 (el
  umbral). La precaución empieza 10 °C por debajo del umbral. Si cambias
  el umbral con un comando, el Gauge no se ajusta solo; edítalo a mano si
  quieres que coincida.

Para la captura del panel, arrastra los widgets para dejar arriba los dos
Gauges y las lámparas, y debajo las gráficas.

## 5. Crear el TalkBack (comandos desde la nube)

1. Menú **Apps → TalkBack** y botón **New TalkBack**.
2. Completa:
   - **Name:** `Comandos estacion DS8`
   - **Logged to Channel:** déjalo **sin canal** (*None*). Si eliges el canal
     de la estación, TalkBack escribiría en su *Status* al ejecutar comandos,
     gastando mensajes y compitiendo con el límite de 15 s del puente. Además,
     con el diseño de la sección 6 los comandos nunca se "ejecutan" en
     ThingSpeak, así que no habría nada que registrar.
3. Pulsa **Save TalkBack**.
4. En la página del TalkBack, anota el **TalkBack ID** y la **API Key**. Esta
   clave es distinta de las del canal. Si no ves el ID en la página, es el
   número que aparece en la URL del navegador (`.../talkbacks/<ID>/...`).
5. Para enviar un comando: en esa misma página, usa **Add a new command**,
   escribe el texto (tabla de abajo) y guárdalo. El puente lo recoge en unos
   5 s.

### Comandos que entiende el puente

Formato `clave:valor`. La clave no distingue mayúsculas y se ignoran los
espacios. TalkBack admite hasta 255 caracteres por comando.

| Texto en TalkBack | Comando que recibe el Pico | Valores válidos |
|---|---|---|
| `led:auto` | `set_led` | `auto` (recomendado), `off`, `verde`, `amarillo`, `rojo`, `azul`, `celeste`, `blanco`. Un color fijo solo se ve en frío y normal: los avisos siempre muestran su color |
| `buzzer:on` / `buzzer:off` | `buzzer` | `on`, `off` |
| `umbral:40` | `set_umbral_temp` | 20 a 80 °C: la alerta salta por encima de este valor; la precaución empieza 10 °C antes (acepta `40.5` o `40,5`) |
| `intervalo:10` | `set_intervalo` | 2 a 3600 s, entero |
| `msg:Hola profe` | `lcd_mensaje` | 1 a 32 caracteres (el texto puede contener `:`) |
| `config` | `get_config` | sin valor: el ACK devuelve la configuración actual |

Alias: `lcd:` funciona igual que `msg:`. También se aceptan los nombres largos
(`set_led:rojo`, `set_umbral_temp:40`...) y un JSON completo
`{"cmd":"set_config","valor":{"umbral":40,"led":"auto"}}`.

Un texto que no cumple la tabla, como `umbral:abc` o `foo:1`, **no llega al
dispositivo**. Se guarda en SQLite con estado `rechazado` y el motivo.

## 6. Cómo recoge el puente los comandos de TalkBack

**¿Leer un comando de TalkBack lo saca de la cola?** Depende de la llamada:

| Llamada de la API | ¿Saca el comando de la cola? |
|---|---|
| **Execute Next Command** (`POST .../commands/execute.json`) | **Sí.** La documentación dice que el comando se muestra en la respuesta *y se elimina de la cola* |
| **Write Data and Execute** (`/update` con `talkback_key`) | **Sí**, igual que la anterior |
| **Get All Commands** (`GET .../commands.json`) | No. Solo lista la cola |
| **Delete Command** (`DELETE .../commands/<id>.json`) | Sí, el comando indicado |

Con *Execute*, si la respuesta se pierde (corte de red, puente cerrado en ese
instante), el comando ya salió de la cola pero nadie lo registró: se pierde.
MathWorks recomienda leer el comando sin ejecutarlo y eliminarlo después. Ese
es el diseño del puente, en `bridge/thingspeak_client.py`:

```mermaid
sequenceDiagram
    participant T as TalkBack (nube)
    participant B as Puente
    participant DB as SQLite
    participant P as Pico W
    loop cada 5 s
        B->>T: GET commands.json (no consume)
        T-->>B: [{id: 1001, command_string: "led:rojo"}]
        B->>DB: ¿existe origen_ref 'tb:1001'?
        alt no existe
            B->>DB: INSERT comando (pendiente, origen talkback, ref tb:1001)
        end
        B->>T: DELETE command 1001 (solo después de guardar)
    end
    B->>P: MQTT cmd {"id":7,"cmd":"set_led","valor":"rojo"} (si está online)
    P-->>B: MQTT ack {"id":7,"ok":true,...}
    B->>DB: UPDATE comando 7 -> ok
```

- **Registro antes de reenviar:** el comando se escribe en la tabla `comandos`
  antes de borrarlo de TalkBack y antes de publicarlo por MQTT.
- **Sin duplicados:** si el borrado falla, el comando vuelve a aparecer en la
  siguiente lectura. Como ya existe un registro con `origen_ref = 'tb:<id>'`,
  solo se reintenta el borrado. Esto se probó forzando un fallo en el primer
  borrado.
- **Dispositivo desconectado:** el comando queda `pendiente` y sale en cuanto
  el Pico vuelva a estar `online`, después de la restauración automática de
  configuración. Si pasan `PENDIENTE_EXPIRA_S` (10 min) pasa a `expirado`.

## 7. Límites de la licencia gratuita y decisiones

Según las preguntas frecuentes de licencias de ThingSpeak:

| Límite (licencia gratuita) | Valor | Cómo se respeta |
|---|---|---|
| Intervalo mínimo entre escrituras | 15 s por canal | El puente escribe cada `THINGSPEAK_INTERVALO_S = 20` s y nunca menos de 16 s, aunque el `.env` diga menos |
| Mensajes por año | 3 millones | 1 cada 20 s ≈ 4 320/día ≈ 1,6 millones/año |
| Canales | 4 | Se usa 1 |

- Un "mensaje" es una escritura de hasta 8 campos en un canal. Las preguntas
  frecuentes no dicen si las llamadas a TalkBack cuentan.
- **Muestreo:** ThingSpeak recibe la lectura más reciente cada 20 s. El
  historial completo (una lectura cada `intervalo` del dispositivo) queda en
  SQLite, y las lecturas enviadas tienen la columna `ts_thingspeak` rellena.
- **Hora:** cada escritura lleva `created_at` = la marca UTC que puso el
  puente al recibir la lectura. Así la gráfica de ThingSpeak coincide con la
  tabla `lecturas`.
- **Online/offline:** si cambia el estado del dispositivo y no hay lectura
  nueva (por ejemplo, al apagarlo), el puente escribe solo el campo 7, para
  que la lámpara *Dispositivo online* se apague.

## 8. Configurar el puente

En `bridge/.env` (copia de `bridge/.env.example`):

```ini
THINGSPEAK_HABILITADO=true
THINGSPEAK_CANAL_ID=1234567
THINGSPEAK_WRITE_KEY=XXXXXXXXXXXXXXXX
THINGSPEAK_INTERVALO_S=20

TALKBACK_HABILITADO=true
TALKBACK_ID=12345
TALKBACK_KEY=YYYYYYYYYYYYYYYY
TALKBACK_INTERVALO_S=5
```

`THINGSPEAK_CANAL_ID` solo se usa para mostrarlo en los mensajes; escribir en
el canal solo requiere la Write API Key.

## 9. Comprobación paso a paso

Ejecuta todo desde la raíz del repositorio (`C:\DS8\...`):

| # | Acción | Resultado esperado |
|---|---|---|
| 1 | `python bridge/thingspeak_client.py estado` | Muestra `True`, tu canal, tu TalkBack y las claves ocultas (`ABC...yz`) |
| 2 | `python bridge/thingspeak_client.py probar` | `OK: entrada N creada en el canal ...`. En el canal aparece una entrada con el status "prueba de conexion desde el puente". Si responde `escritura rechazada`, espera 15 s y repite |
| 3 | `python bridge/thingspeak_client.py agregar "led:azul"` y luego `... listar` | El comando aparece en la cola y también en la página del TalkBack |
| 4 | `python bridge/main.py` con Wokwi en marcha | En el log: `hilo de ThingSpeak iniciado`, el comando `led:azul` registrado y enviado, `-> ok`, y el LED azul en Wokwi. Después, una línea `ThingSpeak entrada N <- lectura #M` cada 20 s |
| 5 | En la página del TalkBack, **Add a new command** `msg:Hola desde la nube` | En ≤ 5 s el LCD de Wokwi muestra el mensaje y el log dice `TalkBack tb:... -> comando #...` |
| 6 | Añade `umbral:abc` | Log: `rechazado: umbral no numerico`. La cola de TalkBack queda vacía y el Pico no recibe nada |
| 7 | Sube la temperatura del DHT22 en Wokwi por encima de 40 °C; después bájala a menos de 5 °C | En ≤ 20 s el Gauge se pone en rojo y se encienden *CALOR EXTREMO* y *Buzzer sonando*; con frío, el Gauge en azul y *FRÍO EXTREMO* + *Buzzer sonando* |
| 8 | Detén la simulación de Wokwi | En unos 90 s llega el Last Will y en ≤ 20 s más se apaga la lámpara *Dispositivo online* |
| 9 | `python bridge/query_history.py comandos` | Los comandos con origen `talkback` y su estado (`ok` / `rechazado`) |

## 10. Problemas frecuentes

| Síntoma en el log | Causa probable | Solución |
|---|---|---|
| `HTTP 401 (API key incorrecta)` | Clave mal copiada, o la del canal usada en TalkBack (o al revés) | Vuelve a copiarla de **API Keys** (canal) o de la página del TalkBack |
| `HTTP 404 (ID inexistente...)` | `TALKBACK_ID` incorrecto | Revisa el número en la URL del TalkBack |
| `escritura rechazada (respuesta '0')` | Otra escritura en menos de 15 s (otro programa, o "Logged to Channel" activo en el TalkBack) | Usa el canal solo desde el puente y deja el TalkBack sin canal |
| `ThingSpeak sin conexion: ...` | Sin internet o firewall | El puente reintenta con espera creciente (hasta 5 min); MQTT y SQLite siguen funcionando |
| `ThingSpeak habilitado pero falta en bridge/.env: ...` | `*_HABILITADO=true` sin clave | Completa la clave indicada |
| El comando de TalkBack queda `pendiente` | El Pico no está `online` | Arranca la simulación; el comando sale al reconectar |
| `HTTP 402` | Se agotaron los mensajes del año | No debería ocurrir a 1 cada 20 s; revisa que nadie más escriba en el canal |

## Fuentes

- [Write Data (`/update`)](https://www.mathworks.com/help/thingspeak/writedata.html)
- [Execute Next TalkBack Command](https://www.mathworks.com/help/thingspeak/executetalkbackcommand.html)
- [Write Data and Execute TalkBack Command](https://www.mathworks.com/help/thingspeak/writedataandexecutetalkbackcommand.html)
- [Get All TalkBack Commands](https://www.mathworks.com/help/thingspeak/getalltalkbackcommands.html)
- [Delete TalkBack Command](https://www.mathworks.com/help/thingspeak/deletetalkbackcommand.html)
- [Add TalkBack Command](https://www.mathworks.com/help/thingspeak/addtalkbackcommand.html)
- [TalkBack App](https://www.mathworks.com/help/thingspeak/talkback-app.html)
- [Collect Data in a New Channel](https://www.mathworks.com/help/thingspeak/collect-data-in-a-new-channel.html)
- [Channel Display Widgets](https://www.mathworks.com/help/thingspeak/channel_display_widgets.html)
- [Error Codes](https://www.mathworks.com/help/thingspeak/error-codes.html)
- [ThingSpeak Licensing FAQ](https://thingspeak.mathworks.com/pages/license_faq)
- [ThingSpeak TalkBack Idempotency issue (MATLAB Answers)](https://www.mathworks.com/matlabcentral/answers/804161-thingspeak-talkback-idempotency-issue)
