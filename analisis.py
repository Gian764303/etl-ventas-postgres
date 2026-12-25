import tomllib
import pandas as pd
from sqlalchemy import create_engine, URL

# Usa la misma conexión que tu web, sin escribir la contraseña aquí
with open(".streamlit/secrets.toml", "rb") as f:
    c = tomllib.load(f)["connections"]["postgresql"]

engine = create_engine(URL.create(
    "postgresql+psycopg2", username=c["username"], password=c["password"],
    host=c["host"], port=c["port"], database=c["database"],
))

# 1. Cargar las tablas
detalle = pd.read_sql("SELECT * FROM detalle_venta", engine)
venta = pd.read_sql("SELECT * FROM venta", engine)
producto = pd.read_sql("SELECT id, nombre, categoria FROM producto", engine)

# 2. Unirlas (las relaciones de Power BI)
df = (detalle
      .merge(venta, left_on="venta_id", right_on="id")
      .merge(producto, left_on="producto_id", right_on="id", suffixes=("_venta", "_producto")))

# 3. Calcular (tus medidas)
df["ingreso"] = df["cantidad"] * df["precio_unitario"]
ingresos = df["ingreso"].sum()
ticket = ingresos / df["venta_id"].nunique()

print(f"Ingresos: S/ {ingresos:,.2f}")
print(f"Ticket promedio: S/ {ticket:,.2f}")

# 4. Agrupar (el X-axis)
print(df.groupby("nombre")["ingreso"].sum().sort_values(ascending=False))
print(df.groupby(df["fecha"].dt.month)["ingreso"].sum())