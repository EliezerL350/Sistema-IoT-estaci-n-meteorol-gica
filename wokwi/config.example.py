"""
config.example.py — Plantilla de configuración del firmware (Raspberry Pi Pico W).

USO
- En el repositorio: copia este archivo como ``config.py`` y ajusta los valores.
  ``config.py`` está en .gitignore (no se sube a GitHub).
- En Wokwi: crea un archivo llamado ``config.py`` y pega este contenido.

Todos los módulos leen sus parámetros de aquí; no hay valores "mágicos"
escondidos en el código.
"""

# ---------------------------------------------------------------------------
# Identidad y tópicos MQTT
# ---------------------------------------------------------------------------
# El broker público es compartido por todo el mundo: el prefijo debe ser único.
APELLIDO = "lopez"
# Sufijo aleatorio de 4 caracteres [a-z0-9]. Cámbialo si quieres otro.
# (Debe ser el MISMO en el puente de la Fase 2.)
SUFIJO = "q7m3"
# Tópico base -> ds8/lopez-q7m3/estacion
TOPIC_BASE = "ds8/{}-{}/estacion".format(APELLIDO, SUFIJO)

# ---------------------------------------------------------------------------
# Wi-Fi (Wokwi: red abierta "Wokwi-GUEST", contraseña vacía)
# ---------------------------------------------------------------------------
WIFI_SSID = "Wokwi-GUEST"
WIFI_PASSWORD = ""
WIFI_TIMEOUT_MS = 15000        # tiempo máximo de un intento de conexión
WIFI_BACKOFF_MIN_MS = 2000     # espera inicial entre intentos fallidos
WIFI_BACKOFF_MAX_MS = 60000    # espera máxima (backoff exponencial)
WIFI_REINICIO_CADA = 3         # cada N fallos se reinicia la interfaz (active False/True)

# ---------------------------------------------------------------------------
# MQTT
# ---------------------------------------------------------------------------
MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
MQTT_KEEPALIVE_S = 60          # keepalive negociado con el broker
MQTT_SOCKET_TIMEOUT_S = 5      # timeout de cada operación de socket (connect/publish/read)
MQTT_BACKOFF_MIN_MS = 2000
MQTT_BACKOFF_MAX_MS = 60000
MQTT_COLA_MAX = 20             # eventos/ACK pendientes guardados mientras no hay conexión

# ---------------------------------------------------------------------------
# Pines (Raspberry Pi Pico W)
# ---------------------------------------------------------------------------
PIN_DHT = 15                   # DHT22 -> SDA (dato)
PIN_LDR_ADC = 26               # Fotorresistencia AO -> GP26 (ADC0)
PIN_LED_R = 13                 # LED RGB (cátodo común), PWM
PIN_LED_G = 12
PIN_LED_B = 11
PIN_BUZZER = 14                # Buzzer, PWM
I2C_ID = 0                     # I2C0 en GP4/GP5
PIN_I2C_SDA = 4
PIN_I2C_SCL = 5
I2C_FREQ = 400000
LCD_ADDR = 0x27
LCD_FILAS = 2
LCD_COLUMNAS = 16
PIN_BOTON = 16                 # Botón entre GP16 y GND (PULL_UP interno)
BOTON_ANTIRREBOTE_MS = 200     # tiempo mínimo entre dos pulsaciones válidas

# ---------------------------------------------------------------------------
# Tiempos del bucle
# ---------------------------------------------------------------------------
LECTURA_MS = 2000              # lectura de sensores (el DHT22 no admite < 2 s)
INTERVALO_PUBLICACION_S = 5    # telemetría por MQTT (modificable con set_intervalo)
INTERVALO_MIN_S = 2
INTERVALO_MAX_S = 3600
LCD_REFRESCO_MS = 500
LCD_MENSAJE_MS = 10000         # duración de un mensaje remoto (lcd_mensaje)

# ---------------------------------------------------------------------------
# Umbrales de alerta
# ---------------------------------------------------------------------------
UMBRAL_TEMP_C = 30.0           # >= umbral -> ALERTA (modificable con set_umbral_temp)
MARGEN_PRECAUCION_C = 2.0      # >= umbral - margen -> PRECAUCIÓN
HISTERESIS_C = 0.5             # evita que el nivel "parpadee" en el límite
UMBRAL_TEMP_MIN_C = -40.0      # rango aceptado por set_umbral_temp
UMBRAL_TEMP_MAX_C = 80.0
HUM_PRECAUCION_ALTA = 90.0     # humedad >= 90 % -> al menos PRECAUCIÓN
HUM_PRECAUCION_BAJA = 20.0     # humedad <= 20 % -> al menos PRECAUCIÓN
DHT_FALLOS_PARA_EVENTO = 3     # lecturas fallidas seguidas antes de reportar error

# ---------------------------------------------------------------------------
# Fotorresistencia (deben coincidir con los atributos rl10 y gamma del
# componente en diagram.json; los valores por defecto de Wokwi son 50 y 0.7)
# ---------------------------------------------------------------------------
LDR_RL10_KOHM = 50
LDR_GAMMA = 0.7
LDR_R_FIJA_OHM = 10000         # resistencia en serie del módulo
LDR_MUESTRAS = 4               # promedio de N lecturas ADC
# Niveles de luz por lux: (límite superior exclusivo, nombre). Por encima -> "sol"
LUZ_NIVELES = ((10, "oscuro"), (400, "tenue"), (10000, "dia"))
LUZ_NIVEL_MAXIMO = "sol"
DEBUG_LUZ = False              # True: imprime raw/lux en cada lectura (calibración)

# ---------------------------------------------------------------------------
# Actuadores
# ---------------------------------------------------------------------------
LED_BRILLO = 40000             # duty PWM 0..65535
LED_FREQ = 1000
BUZZER_FREQ = 2000             # Hz del tono
BUZZER_ON_MS = 200             # patrón intermitente
BUZZER_OFF_MS = 300
