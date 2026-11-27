"""
query_history.py — Consultas de históricos desde la línea de comandos.

Las consultas SQL están en ``sql/queries.sql`` (bloques ``-- name: ...``);
este script solo las carga, les pasa los parámetros y muestra el resultado.

Ejemplos (desde la raíz del repositorio):
    python bridge/query_history.py lecturas -n 10
    python bridge/query_history.py rango --desde 2026-11-05 --hasta 2026-11-06
    python bridge/query_history.py por-hora --local
    python bridge/query_history.py por-dia --desde 2026-11-01
    python bridge/query_history.py eventos -n 20 --tipo umbral_superado
    python bridge/query_history.py eventos-tipo
    python bridge/query_history.py alertas
    python bridge/query_history.py comandos --estado ok
    python bridge/query_history.py comandos-estado
    python bridge/query_history.py config
    python bridge/query_history.py resumen
    python bridge/query_history.py lecturas -n 100 --csv lecturas.csv

Fechas
    --desde / --hasta aceptan 'YYYY-MM-DD', 'YYYY-MM-DD HH:MM' o
    'YYYY-MM-DDTHH:MM:SS'. --desde es inclusivo y --hasta exclusivo.
    Sin --local se interpretan en UTC; con --local, en la hora del PC (y
    también se muestran y agrupan las horas en hora local).
"""

import argparse
import csv
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config  # noqa: E402

RE_TS = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
FORMATOS_ENTRADA = ("%Y-%m-%d", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M",
                    "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S")

# subcomando -> (nombre en queries.sql, ayuda, parámetros que usa)
SUBCOMANDOS = {
    "lecturas": ("ultimas_lecturas", "ultimas N lecturas", ("n",)),
    "rango": ("lecturas_rango", "lecturas entre dos fechas", ("desde", "hasta")),
    "por-hora": ("resumen_por_hora", "promedio/min/max por hora", ("desde", "hasta", "zona")),
    "por-dia": ("resumen_por_dia", "promedio/min/max por dia", ("desde", "hasta", "zona")),
    "eventos": ("eventos_recientes", "ultimos N eventos", ("n", "tipo")),
    "eventos-tipo": ("eventos_por_tipo", "eventos agrupados por tipo", ("desde", "hasta")),
    "alertas": ("alertas", "historial de alarmas (calor y frio extremo)", ("desde", "hasta")),
    "comandos": ("comandos_recientes", "ultimos N comandos y su estado", ("n", "estado")),
    "comandos-estado": ("comandos_por_estado", "comandos agrupados por estado", ()),
    "config": ("config_actual", "ultima configuracion confirmada", ()),
    "resumen": ("resumen_general", "totales de la base de datos", ()),
}


def cargar_consultas(ruta):
    """Lee queries.sql y devuelve {nombre: sql}."""
    consultas, nombre, lineas = {}, None, []
    for linea in Path(ruta).read_text(encoding="utf-8").splitlines():
        m = re.match(r"^--\s*name:\s*(\w+)", linea)
        if m:
            if nombre:
                consultas[nombre] = "\n".join(lineas).strip()
            nombre, lineas = m.group(1), []
        elif nombre:
            lineas.append(linea)
    if nombre:
        consultas[nombre] = "\n".join(lineas).strip()
    return consultas


def a_utc_iso(texto, local):
    """Fecha del usuario -> 'YYYY-MM-DDTHH:MM:SSZ' (UTC)."""
    if texto is None:
        return None
    for fmt in FORMATOS_ENTRADA:
        try:
            dt = datetime.strptime(texto, fmt)
            break
        except ValueError:
            continue
    else:
        raise SystemExit("fecha no reconocida: '{}' (use YYYY-MM-DD o "
                         "'YYYY-MM-DD HH:MM')".format(texto))
    dt = dt.astimezone() if local else dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def formatear(valor, local):
    """Muestra las marcas UTC en hora local si se pidió --local."""
    if valor is None:
        return ""
    if local and isinstance(valor, str) and RE_TS.match(valor):
        dt = datetime.strptime(valor, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    return str(valor)


def imprimir_tabla(columnas, filas):
    """Tabla de texto con columnas alineadas."""
    anchos = [len(c) for c in columnas]
    for f in filas:
        for i, v in enumerate(f):
            anchos[i] = max(anchos[i], len(v))
    sep = "+".join("-" * (a + 2) for a in anchos)
    print(" | ".join(c.ljust(a) for c, a in zip(columnas, anchos)))
    print(sep)
    for f in filas:
        print(" | ".join(v.ljust(a) for v, a in zip(f, anchos)))
    print("({} fila{})".format(len(filas), "" if len(filas) == 1 else "s"))


def crear_parser():
    """Define los subcomandos y opciones."""
    p = argparse.ArgumentParser(description="Consultas de historicos de la estacion "
                                            "meteorologica (SQLite).")
    p.add_argument("--db", default=str(config.DB_PATH), help="ruta de la base de datos")
    p.add_argument("--local", action="store_true",
                   help="fechas de entrada, salida y agrupacion en hora local del PC")
    p.add_argument("--csv", metavar="ARCHIVO", help="ademas, guardar el resultado en CSV")
    sub = p.add_subparsers(dest="subcomando", required=True)
    for nombre, (_q, ayuda, params) in SUBCOMANDOS.items():
        sp = sub.add_parser(nombre, help=ayuda)
        if "n" in params:
            sp.add_argument("-n", type=int, default=10, help="numero de filas (10)")
        if "desde" in params:
            sp.add_argument("--desde", help="fecha inicial incluida")
            sp.add_argument("--hasta", help="fecha final excluida")
        if "tipo" in params:
            sp.add_argument("--tipo", help="filtrar por tipo de evento")
        if "estado" in params:
            sp.add_argument("--estado", help="filtrar por estado",
                            choices=("pendiente", "rechazado", "enviado", "ok", "error",
                                     "sin_ack", "expirado"))
    return p


def main(argv=None):
    """Ejecuta la consulta pedida."""
    args = crear_parser().parse_args(argv)
    if not Path(args.db).exists():
        raise SystemExit("no existe la base de datos {} (ejecuta primero bridge/main.py)"
                         .format(args.db))
    nombre_sql, _ayuda, params = SUBCOMANDOS[args.subcomando]
    sql = cargar_consultas(config.QUERIES_PATH)[nombre_sql]
    valores = {}
    if "n" in params:
        valores["n"] = args.n
    if "desde" in params:
        valores["desde"] = a_utc_iso(args.desde, args.local)
        valores["hasta"] = a_utc_iso(args.hasta, args.local)
    if "zona" in params:
        valores["zona"] = "localtime" if args.local else "+0 hours"
    if "tipo" in params:
        valores["tipo"] = args.tipo
    if "estado" in params:
        valores["estado"] = args.estado

    conn = sqlite3.connect("file:{}?mode=ro".format(Path(args.db).as_posix()), uri=True)
    try:
        cur = conn.execute(sql, valores)
        columnas = [c[0] for c in cur.description]
        filas = cur.fetchall()
    finally:
        conn.close()

    texto = [[formatear(v, args.local) for v in f] for f in filas]
    print("== {} ({}){} ==".format(args.subcomando, nombre_sql,
                                   " [hora local]" if args.local else " [UTC]"))
    imprimir_tabla(columnas, texto)
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(columnas)
            w.writerows(texto)
        print("CSV guardado en", args.csv)


if __name__ == "__main__":
    main()
