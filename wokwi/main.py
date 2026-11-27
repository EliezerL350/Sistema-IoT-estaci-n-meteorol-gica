"""
main.py — Estación meteorológica IoT (Raspberry Pi Pico W + MicroPython).

Punto de entrada del firmware. Une los módulos con un bus de eventos y
ejecuta un bucle NO bloqueante:

    cada vuelta (~10 ms):
      wifi.update()      -> conexión Wi-Fi con backoff
      mqtt.update()      -> check_msg(), keepalive, reconexión, pendientes
      botón              -> si la IRQ marcó la bandera, emite "boton"
      sensores           -> cada LECTURA_MS emite "lectura"
      telemetría         -> cada 'intervalo' s publica por MQTT
      bus.process()      -> ejecuta los callbacks de los eventos
      buzzer/LCD update  -> patrones y refresco sin time.sleep largos

Si no hay red, todo lo local (sensores, alertas, LED, buzzer, LCD, botón)
sigue funcionando; la red se reintenta en segundo plano.

Comandos aceptados en <base>/cmd (JSON {"id": ..., "cmd": ..., "valor": ...}):
    set_led          "auto" | "off" | "verde" | "amarillo" | "rojo" | "azul" | "celeste" | "blanco"
    buzzer           "on" | "off"
    set_umbral_temp  número (°C), entre UMBRAL_TEMP_MIN_C y UMBRAL_TEMP_MAX_C
    set_intervalo    entero (s), entre INTERVALO_MIN_S e INTERVALO_MAX_S
    lcd_mensaje      texto (máx. 32 caracteres)
    set_config       {"umbral": n, "intervalo": n, "led": "modo"} (claves opcionales;
                     lo usa el puente para restaurar la configuración al reconectar)
    get_config       sin valor; responde la configuración actual en el ACK
Cada comando se confirma en <base>/ack con
    {"id", "cmd", "ok": bool, "detalle": str, "config": {...}}.
"""

import gc
import time
import machine
import ubinascii

try:
    import config
except ImportError:
    print("ERROR: falta config.py (copia config.example.py como config.py)")
    raise

from events import EventBus
from sensors import SensorDHT22, SensorLuz, Boton, LectorSensores
from actuators import LedRGB, Buzzer
from alerts import EvaluadorAlertas, NIVELES_ALARMA
from display import Pantalla
from wifi_manager import WiFiManager
from mqtt_manager import MQTTManager


def _id_dispositivo(cfg):
    """Identificador corto para el client_id.

    Orden de preferencia:
    1. ``config.DISPOSITIVO_ID`` si no está vacío (p. ej. "a1", "a2").
    2. Los últimos 3 bytes del ID único del RP2040.
    3. "wokwi" si ese ID es todo ceros.

    Comprobado en Wokwi: ``machine.unique_id()`` devuelve ceros y
    ``os.urandom`` devuelve siempre los mismos bytes (salió "2a2a2a"), así
    que en el simulador NO hay forma fiable de generar un id distinto en
    cada arranque. Si abres dos simulaciones a la vez, pon un
    DISPOSITIVO_ID distinto en cada una; si no, el broker desconectará a
    una cada vez que se conecte la otra.
    """
    propio = str(getattr(cfg, "DISPOSITIVO_ID", "") or "").strip()
    if propio:
        return propio
    uid = ubinascii.hexlify(machine.unique_id()).decode()[-6:]
    if uid.strip("0") == "":
        return "wokwi"
    return uid


class EstacionApp:
    """Aplicación principal: crea los módulos y conecta sus eventos."""

    def __init__(self):
        cfg = config
        self.cfg = cfg
        self.bus = EventBus()
        self.t_arranque = time.ticks_ms()
        self.seq = 0
        self.intervalo_s = cfg.INTERVALO_PUBLICACION_S
        self.reconexiones = 0
        self.dev_id = _id_dispositivo(cfg)
        self.client_id = "ds8-{}-{}-pico-{}".format(cfg.APELLIDO, cfg.SUFIJO, self.dev_id)

        print("=" * 48)
        print(" Estacion meteorologica IoT - Pico W")
        print(" Topico base :", cfg.TOPIC_BASE)
        print(" Client ID   :", self.client_id)
        print("=" * 48)

        # --- Hardware local (no depende de la red)
        self.pantalla = Pantalla(cfg)
        self.led = LedRGB(cfg.PIN_LED_R, cfg.PIN_LED_G, cfg.PIN_LED_B,
                          cfg.LED_FREQ, cfg.LED_BRILLO)
        self.buzzer = Buzzer(cfg.PIN_BUZZER, cfg.BUZZER_FREQ,
                             cfg.BUZZER_ON_MS, cfg.BUZZER_OFF_MS)
        self.boton = Boton(cfg.PIN_BOTON, cfg.BOTON_ANTIRREBOTE_MS)
        self.sensores = LectorSensores(
            self.bus,
            SensorDHT22(cfg.PIN_DHT),
            SensorLuz(cfg.PIN_LDR_ADC, cfg.LDR_RL10_KOHM, cfg.LDR_GAMMA,
                      cfg.LDR_R_FIJA_OHM, cfg.LDR_MUESTRAS, cfg.LUZ_NIVELES,
                      cfg.LUZ_NIVEL_MAXIMO, cfg.DEBUG_LUZ),
            cfg.DHT_FALLOS_PARA_EVENTO)
        self.alertas = EvaluadorAlertas(self.bus, cfg.UMBRAL_TEMP_C,
                                        cfg.MARGEN_PRECAUCION_C, cfg.TEMP_NORMAL_MIN_C,
                                        cfg.TEMP_FRIO_EXTREMO_C, cfg.HISTERESIS_C)

        # --- Red
        self.wifi = WiFiManager(self.bus, cfg.WIFI_SSID, cfg.WIFI_PASSWORD,
                                cfg.WIFI_TIMEOUT_MS, cfg.WIFI_BACKOFF_MIN_MS,
                                cfg.WIFI_BACKOFF_MAX_MS, cfg.WIFI_REINICIO_CADA)
        self.mqtt = MQTTManager(self.bus, self.client_id, cfg, uptime_fn=self.uptime_s)

        # --- Suscripciones a eventos (programación orientada a eventos)
        self.bus.on("lectura", self._on_lectura)
        self.bus.on("nivel_cambio", self._on_nivel_cambio)
        self.bus.on("umbral_superado", self._on_umbral_superado)
        self.bus.on("frio_extremo", self._on_frio_extremo)
        self.bus.on("boton", self._on_boton)
        self.bus.on("comando", self._on_comando)
        self.bus.on("comando_invalido", self._on_comando_invalido)
        self.bus.on("wifi", self._on_wifi)
        self.bus.on("mqtt", self._on_mqtt)
        self.bus.on("sensor_error", self._on_sensor_error)

        # Tabla de comandos remotos -> manejador
        self.comandos = {
            "set_led": self._cmd_set_led,
            "buzzer": self._cmd_buzzer,
            "set_umbral_temp": self._cmd_set_umbral,
            "set_intervalo": self._cmd_set_intervalo,
            "lcd_mensaje": self._cmd_lcd_mensaje,
            "set_config": self._cmd_set_config,
            "get_config": self._cmd_get_config,
        }

        ahora = time.ticks_ms()
        self.t_lectura = ahora
        self.t_publicacion = time.ticks_add(ahora, 3000)  # primera tras 3 s
        self.t_gc = ahora
        self.ultima_lectura = None
        self._actualizar_estado_lcd()
        self.evento("inicio", "firmware iniciado")

    # =============================================================== utilidades
    def uptime_s(self):
        """Segundos desde el arranque."""
        return time.ticks_diff(time.ticks_ms(), self.t_arranque) // 1000

    def config_actual(self):
        """Configuración modificable a distancia (se incluye en cada ACK)."""
        return {"umbral": self.alertas.umbral, "intervalo": self.intervalo_s,
                "led": self.led.modo}

    def evento(self, tipo, detalle, extra=None):
        """Imprime y publica un evento en <base>/eventos (QoS 1, encolado)."""
        datos = {"tipo": tipo, "detalle": detalle, "uptime_s": self.uptime_s(),
                 "nivel": self.alertas.nivel_actual()}
        if extra:
            datos.update(extra)
        print("[EVT] {}: {}".format(tipo, detalle))
        self.mqtt.publicar("eventos", datos, qos=1, encolar=True)

    def _actualizar_estado_lcd(self):
        """Copia el estado actual al diccionario que dibuja el LCD."""
        e = self.pantalla.estado
        lec = self.ultima_lectura or {}
        e["temp"] = lec.get("temp") if lec.get("dht_ok") else None
        e["hum"] = lec.get("hum") if lec.get("dht_ok") else None
        e["luz_pct"] = lec.get("luz_pct")
        e["nivel"] = self.alertas.nivel_actual()
        e["wifi"] = self.wifi.conectado()
        e["mqtt"] = self.mqtt.conectado
        e["umbral"] = self.alertas.umbral
        e["intervalo"] = self.intervalo_s
        e["led"] = self.led.modo
        e["buzzer"] = self.buzzer.estado()
        e["seq"] = self.seq

    # ============================================================ manejadores
    def _on_lectura(self, d):
        self.ultima_lectura = d
        self._actualizar_estado_lcd()

    def _on_nivel_cambio(self, d):
        """Nuevo nivel de temperatura: color del LED y alarma sonora."""
        self.led.set_nivel(d["nivel"])
        if d["nivel"] in NIVELES_ALARMA:
            self.buzzer.activar_alarma()       # calor extremo o frío extremo
        elif d["anterior"] in NIVELES_ALARMA:
            self.buzzer.desactivar_alarma()
        self.evento("nivel_cambio", "{} -> {} (T={} C)".format(
            d["anterior"], d["nivel"], d["temp"]),
            {"anterior": d["anterior"], "temp": d["temp"], "umbral": d["umbral"]})
        self._actualizar_estado_lcd()

    def _on_umbral_superado(self, d):
        self.evento("umbral_superado", "T={} C > umbral {} C".format(d["temp"], d["umbral"]),
                    {"temp": d["temp"], "umbral": d["umbral"]})

    def _on_frio_extremo(self, d):
        self.evento("frio_extremo", "T={} C < {} C".format(d["temp"], d["limite"]),
                    {"temp": d["temp"], "limite": d["limite"]})

    def _on_boton(self, _d):
        if self.buzzer.debe_sonar():
            self.buzzer.silenciar()
            print("[BTN] alarma silenciada")
            self.evento("alarma_silenciada", "boton fisico")
        else:
            nombre = self.pantalla.siguiente()
            print("[BTN] pantalla ->", nombre)
            self.evento("boton_pantalla", nombre)
        self._actualizar_estado_lcd()

    def _on_wifi(self, d):
        self._actualizar_estado_lcd()
        if not d["conectado"]:
            self.mqtt.desconectar_por_wifi()
            self.evento("wifi_perdida", "se perdio la conexion Wi-Fi")
        else:
            self.evento("wifi_conectada", "IP {}".format(d["ip"]))

    def _on_mqtt(self, d):
        self._actualizar_estado_lcd()
        if d["conectado"]:
            self.reconexiones += 1
            self.evento("mqtt_conectado", "conexion #{}".format(self.reconexiones),
                        {"config": self.config_actual(), "client_id": self.client_id})

    def _on_sensor_error(self, d):
        self.evento("sensor_error", "{}: {}".format(d["sensor"], d["detalle"]))

    def _on_comando_invalido(self, d):
        print("[CMD] invalido:", d)
        self.evento("comando_invalido", d["detalle"], {"crudo": d["crudo"]})

    def _on_comando(self, d):
        """Ejecuta un comando remoto y responde SIEMPRE con un ACK."""
        cid = d.get("id")
        cmd = str(d.get("cmd"))
        valor = d.get("valor")
        print("[CMD] recibido id={} cmd={} valor={}".format(cid, cmd, valor))
        manejador = self.comandos.get(cmd)
        if manejador is None:
            ok, detalle = False, "comando desconocido"
        else:
            try:
                ok, detalle = manejador(valor)
            except Exception as e:
                ok, detalle = False, "error: {}".format(e)
        ack = {"id": cid, "cmd": cmd, "ok": ok, "detalle": detalle,
               "config": self.config_actual()}
        print("[ACK] id={} ok={} {}".format(cid, ok, detalle))
        self.mqtt.publicar("ack", ack, qos=1, encolar=True)
        self._actualizar_estado_lcd()

    # ============================================================== comandos
    # Cada comando devuelve (ok: bool, detalle: str).
    def _cmd_set_led(self, valor):
        if self.led.set_modo(valor):
            return True, "led={}".format(self.led.modo)
        return False, "modo de LED invalido: {}".format(valor)

    def _cmd_buzzer(self, valor):
        v = str(valor).lower()
        if v in ("on", "1", "true"):
            self.buzzer.set_manual(True)
            return True, "buzzer on"
        if v in ("off", "0", "false"):
            self.buzzer.set_manual(False)
            return True, "buzzer off"
        return False, "valor invalido (on/off)"

    def _cmd_set_umbral(self, valor):
        u = float(valor)
        if not self.cfg.UMBRAL_TEMP_MIN_C <= u <= self.cfg.UMBRAL_TEMP_MAX_C:
            return False, "umbral fuera de rango"
        self.alertas.set_umbral(u)
        return True, "umbral={} C".format(u)

    def _cmd_set_intervalo(self, valor):
        s = int(float(valor))
        if not self.cfg.INTERVALO_MIN_S <= s <= self.cfg.INTERVALO_MAX_S:
            return False, "intervalo fuera de rango ({}..{} s)".format(
                self.cfg.INTERVALO_MIN_S, self.cfg.INTERVALO_MAX_S)
        self.intervalo_s = s
        self.t_publicacion = time.ticks_add(time.ticks_ms(), s * 1000)
        return True, "intervalo={} s".format(s)

    def _cmd_lcd_mensaje(self, valor):
        texto = "" if valor is None else str(valor).strip()
        if not texto:
            return False, "mensaje vacio"
        self.pantalla.mostrar_mensaje(texto)
        return True, "mensaje mostrado ({} s)".format(self.cfg.LCD_MENSAJE_MS // 1000)

    def _cmd_set_config(self, valor):
        if not isinstance(valor, dict):
            return False, "se esperaba un objeto JSON"
        partes, errores = [], []
        if "umbral" in valor:
            ok, det = self._cmd_set_umbral(valor["umbral"])
            (partes if ok else errores).append(det)
        if "intervalo" in valor:
            ok, det = self._cmd_set_intervalo(valor["intervalo"])
            (partes if ok else errores).append(det)
        if "led" in valor:
            ok, det = self._cmd_set_led(valor["led"])
            (partes if ok else errores).append(det)
        if errores:
            return False, "; ".join(errores)
        return True, ", ".join(partes) if partes else "sin cambios"

    def _cmd_get_config(self, _valor):
        return True, "config actual"

    # ============================================================ telemetría
    def publicar_telemetria(self):
        """Publica la última lectura en <base>/telemetria (QoS 0, sin cola)."""
        lec = self.ultima_lectura
        if lec is None:
            return
        self.seq += 1
        ok_dht = lec.get("dht_ok")
        datos = {
            "seq": self.seq,
            "temp": lec.get("temp") if ok_dht else None,
            "hum": lec.get("hum") if ok_dht else None,
            "luz_raw": lec.get("luz_raw"),
            "lux": lec.get("lux"),
            "luz_pct": lec.get("luz_pct"),
            "luz_nivel": lec.get("luz_nivel"),
            "nivel": self.alertas.nivel_actual(),
            "umbral": self.alertas.umbral,
            "led": self.led.modo,
            "buzzer": self.buzzer.estado(),
            "dht_ok": bool(ok_dht),
            "uptime_s": self.uptime_s(),
        }
        enviado = self.mqtt.publicar("telemetria", datos, qos=0)
        print("[TEL] #{} {} T={} H={} lux={} ({}) nivel={}".format(
            self.seq, "enviada" if enviado else "SIN RED (local)",
            datos["temp"], datos["hum"], datos["lux"], datos["luz_nivel"], datos["nivel"]))

    # ================================================================ bucle
    def paso(self):
        """Una vuelta del bucle principal (no bloqueante)."""
        ahora = time.ticks_ms()
        wifi_antes = self.wifi.conectado()
        self.wifi.update(ahora)
        self.mqtt.update(ahora, self.wifi.conectado())
        if wifi_antes != self.wifi.conectado():
            self._actualizar_estado_lcd()

        if self.boton.consumir():
            self.bus.emit("boton")

        if time.ticks_diff(ahora, self.t_lectura) >= 0:
            self.t_lectura = time.ticks_add(ahora, self.cfg.LECTURA_MS)
            self.sensores.leer()

        if time.ticks_diff(ahora, self.t_publicacion) >= 0:
            self.t_publicacion = time.ticks_add(ahora, self.intervalo_s * 1000)
            self.publicar_telemetria()

        self.bus.process()
        ahora = time.ticks_ms()
        self.buzzer.update(ahora)
        self.pantalla.update(ahora)

        if time.ticks_diff(ahora, self.t_gc) >= 10000:
            self.t_gc = ahora
            gc.collect()

    def run(self):
        """Bucle infinito. Un error inesperado se registra y el bucle sigue."""
        while True:
            try:
                self.paso()
            except KeyboardInterrupt:
                raise
            except Exception as e:
                print("[MAIN] error no previsto (se continua):", e)
                time.sleep_ms(200)
            time.sleep_ms(10)


def main():
    """Crea la aplicación y la ejecuta."""
    app = EstacionApp()
    app.run()


main()
