"""
enviar_comando.py — Envía un comando al dispositivo desde la línea de comandos.

No se conecta a MQTT: REGISTRA el comando en SQLite (estado 'pendiente') y
el puente (``bridge/main.py``, que debe estar corriendo) lo publica y
procesa el ACK. Después este script espera y muestra el estado final.
Es el mismo camino que seguirán los comandos de TalkBack en la Fase 3.

Ejemplos (desde la raíz del repositorio):
    python bridge/enviar_comando.py "led:rojo"
    python bridge/enviar_comando.py "buzzer:off"
    python bridge/enviar_comando.py "umbral:28"
    python bridge/enviar_comando.py "intervalo:10"
    python bridge/enviar_comando.py "msg:Hola profe"
    python bridge/enviar_comando.py config
    python bridge/enviar_comando.py '{"cmd":"set_config","valor":{"umbral":30,"led":"auto"}}'
    python bridge/enviar_comando.py --sin-esperar "led:auto"
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config  # noqa: E402
from command_router import CommandRouter  # noqa: E402
from database import Database  # noqa: E402

FINALES = ("ok", "error", "rechazado", "sin_ack", "expirado")


def main(argv=None):
    """Registra el comando y espera su resultado."""
    p = argparse.ArgumentParser(description="Registra un comando para la estacion.")
    p.add_argument("comando", help='texto "clave:valor" o JSON {"cmd":...,"valor":...}')
    p.add_argument("--espera", type=float, default=config.ACK_TIMEOUT_S + 5,
                   help="segundos maximos de espera del resultado")
    p.add_argument("--sin-esperar", action="store_true", help="no esperar el ACK")
    args = p.parse_args(argv)

    db = Database(config.DB_PATH, config.SCHEMA_PATH)
    router = CommandRouter(db, config)
    cid, estado, detalle = router.registrar(args.comando, "cli")
    if estado == "rechazado":
        print("Comando #{} RECHAZADO por el puente: {}".format(cid, detalle))
        db.cerrar()
        return 2
    fila = db.obtener_comando(cid)
    print("Comando #{} registrado: {} {}".format(cid, fila["cmd"], fila["valor"]))
    if args.sin_esperar:
        db.cerrar()
        return 0

    limite = time.monotonic() + args.espera
    ultimo = None
    while time.monotonic() < limite:
        fila = db.obtener_comando(cid)
        if fila["estado"] != ultimo:
            ultimo = fila["estado"]
            print("  estado: {}".format(ultimo))
        if fila["estado"] in FINALES:
            break
        time.sleep(0.5)
    db.cerrar()
    if fila["estado"] == "pendiente":
        print("  Sigue pendiente: ¿esta corriendo bridge/main.py y el dispositivo online?")
        print("  (se enviara en cuanto el dispositivo este online, o expirara)")
        return 1
    if fila["estado"] in ("ok", "error"):
        print("  ACK: {}".format(fila["detalle"]))
    return 0 if fila["estado"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
