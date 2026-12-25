"""ETL: pasa las ventas de ventas_db (operación) a ventas_dw (análisis)."""
import logging
import sys
import tomllib
from pathlib import Path

import pandas as pd
from sqlalchemy import URL, create_engine, text

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("etl")

SECRETS = Path(__file__).parent / ".streamlit" / "secrets.toml"


def conectar(base):
    with open(SECRETS, "rb") as f:
        c = tomllib.load(f)["connections"]["postgresql"]
    return create_engine(URL.create(
        "postgresql+psycopg2", username=c["username"], password=c["password"],
        host=c["host"], port=c["port"], database=base,
    ))


# ---------- E: extraer ----------
def extraer(origen):
    with origen.connect() as con:
        clientes = pd.read_sql(text("SELECT id AS cliente_id, nombre FROM cliente"), con)
        productos = pd.read_sql(
            text("SELECT id AS producto_id, nombre, categoria FROM producto"), con)
        ventas = pd.read_sql(text("""
            SELECT d.venta_id, d.producto_id, v.cliente_id, v.fecha,
                   d.cantidad, d.precio_unitario
            FROM detalle_venta d
            JOIN venta v ON v.id = d.venta_id
        """), con)
    log.info("Extraídos: %d clientes, %d productos, %d líneas de venta",
             len(clientes), len(productos), len(ventas))
    return clientes, productos, ventas


# ---------- T: transformar ----------
def transformar(clientes, productos, ventas):
    if ventas.empty:
        raise ValueError("No hay ventas en ventas_db")

    clientes["nombre"] = clientes["nombre"].str.strip()
    productos["nombre"] = productos["nombre"].str.strip()
    productos["categoria"] = productos["categoria"].fillna("Sin categoría")

    ventas["ingreso"] = (ventas["cantidad"] * ventas["precio_unitario"]).round(2)

    # Una fila por cada día en que hubo ventas
    dias = ventas["fecha"].dt.normalize().drop_duplicates().sort_values()
    fechas = pd.DataFrame({
        "fecha": dias.dt.date,
        "anio": dias.dt.year,
        "mes": dias.dt.month,
        "dia": dias.dt.day,
        "dia_semana": dias.dt.dayofweek + 1,  # 1 = lunes, 7 = domingo
    })
    ventas["fecha"] = ventas["fecha"].dt.date  # se queda solo con el día
    return clientes, productos, fechas, ventas


# ---------- L: cargar ----------
def upsert(con, tabla, df, clave):
    """Inserta las filas nuevas y actualiza las que ya existen."""
    columnas = list(df.columns)
    cambios = ", ".join(f"{c} = EXCLUDED.{c}" for c in columnas if c not in clave)
    con.execute(text(f"""
        INSERT INTO {tabla} ({", ".join(columnas)})
        VALUES ({", ".join(":" + c for c in columnas)})
        ON CONFLICT ({", ".join(clave)}) DO UPDATE SET {cambios}
    """), df.to_dict("records"))
    log.info("Cargadas %d filas en %s", len(df), tabla)


def cargar(destino, clientes, productos, fechas, ventas):
    # Una sola transacción: se carga todo o nada.
    # Las dimensiones van primero porque fact_ventas apunta a ellas.
    with destino.begin() as con:
        upsert(con, "dim_cliente", clientes, ["cliente_id"])
        upsert(con, "dim_producto", productos, ["producto_id"])
        upsert(con, "dim_fecha", fechas, ["fecha"])
        upsert(con, "fact_ventas", ventas, ["venta_id", "producto_id"])


def verificar(origen, destino):
    with origen.connect() as con:
        a = con.execute(text(
            "SELECT COUNT(*), SUM(cantidad * precio_unitario) FROM detalle_venta")).one()
    with destino.connect() as con:
        b = con.execute(text("SELECT COUNT(*), SUM(ingreso) FROM fact_ventas")).one()
    log.info("ventas_db: %s filas, S/ %s | ventas_dw: %s filas, S/ %s", *a, *b)
    if tuple(a) != tuple(b):
        raise ValueError("Los totales de ventas_db y ventas_dw no coinciden")


def main():
    origen, destino = conectar("ventas_db"), conectar("ventas_dw")
    cargar(destino, *transformar(*extraer(origen)))
    verificar(origen, destino)
    log.info("ETL terminado correctamente")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("El ETL falló")
        sys.exit(1)  # avisa a Airflow, más adelante, que hubo un error
