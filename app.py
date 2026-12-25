import streamlit as st
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

st.set_page_config(page_title="Mi tienda", layout="wide")
st.title("Mi tienda")

# Lee los datos de conexión de .streamlit/secrets.toml
conn = st.connection("postgresql", type="sql")


def consultar(sql):
    """Devuelve un DataFrame de pandas, siempre con datos frescos."""
    return conn.query(sql, ttl=0)


def registrar_venta(cliente_id, cantidades):
    """Guarda cabecera, detalle y stock juntos: o se guarda todo o nada."""
    with conn.engine.begin() as tx:
        venta_id = tx.execute(
            text("INSERT INTO venta (cliente_id) VALUES (:c) RETURNING id"),
            {"c": cliente_id},
        ).scalar_one()

        for producto_id, cantidad in cantidades.items():
            # Descuenta el stock solo si alcanza, y devuelve el precio actual
            precio = tx.execute(
                text("""
                    UPDATE producto SET stock = stock - :cant
                    WHERE id = :p AND stock >= :cant
                    RETURNING precio
                """),
                {"cant": cantidad, "p": producto_id},
            ).scalar_one_or_none()
            if precio is None:
                raise ValueError("No hay stock suficiente. No se guardó la venta.")

            tx.execute(
                text("""
                    INSERT INTO detalle_venta
                        (venta_id, producto_id, cantidad, precio_unitario)
                    VALUES (:v, :p, :cant, :precio)
                """),
                {"v": venta_id, "p": producto_id, "cant": cantidad, "precio": precio},
            )
    return venta_id


tab_venta, tab_cliente, tab_producto, tab_ultimas = st.tabs(
    ["Nueva venta", "Nuevo cliente", "Nuevo producto", "Últimas ventas"]
)

with tab_venta:
    clientes = consultar("SELECT id, nombre FROM cliente ORDER BY nombre")
    productos = consultar(
        "SELECT id, nombre, precio, stock FROM producto WHERE stock > 0 ORDER BY nombre"
    )

    if clientes.empty or productos.empty:
        st.info("Primero registra al menos un cliente y un producto con stock.")
    else:
        nombres = {int(f.id): f.nombre for f in clientes.itertuples()}
        catalogo = {int(f.id): f for f in productos.itertuples()}

        cliente_id = st.selectbox("Cliente", list(nombres), format_func=nombres.get)
        elegidos = st.multiselect(
            "Productos", list(catalogo), format_func=lambda i: catalogo[i].nombre
        )

        cantidades = {}
        total = 0
        for i in elegidos:
            p = catalogo[i]
            cantidades[i] = int(st.number_input(
                f"{p.nombre} (S/ {p.precio:.2f}, stock {p.stock})",
                min_value=1, max_value=int(p.stock), value=1, key=f"cant_{i}",
            ))
            total += cantidades[i] * p.precio

        st.metric("Total", f"S/ {total:.2f}")

        if st.button("Registrar venta", type="primary", disabled=not elegidos):
            try:
                venta_id = registrar_venta(cliente_id, cantidades)
                st.success(f"Venta {venta_id} registrada.")
            except ValueError as error:
                st.error(str(error))

with tab_cliente:
    with st.form("form_cliente", clear_on_submit=True):
        nombre = st.text_input("Nombre", max_chars=100)
        dni = st.text_input("DNI (opcional)", max_chars=15)
        if st.form_submit_button("Guardar cliente"):
            if not nombre.strip():
                st.error("Escribe el nombre.")
            else:
                try:
                    with conn.engine.begin() as tx:
                        tx.execute(
                            text("INSERT INTO cliente (nombre, dni) VALUES (:n, :d)"),
                            {"n": nombre.strip(), "d": dni.strip() or None},
                        )
                    st.success("Cliente guardado. Recarga la página para verlo en Nueva venta.")
                except IntegrityError:
                    st.error("Ya existe un cliente con ese DNI.")

with tab_producto:
    with st.form("form_producto", clear_on_submit=True):
        nombre_p = st.text_input("Nombre del producto", max_chars=100)
        categoria = st.text_input("Categoría", max_chars=50)
        precio_p = st.number_input("Precio (S/)", min_value=0.10, step=0.50)
        stock_p = st.number_input("Stock inicial", min_value=0, step=1)
        if st.form_submit_button("Guardar producto"):
            if not nombre_p.strip():
                st.error("Escribe el nombre.")
            else:
                with conn.engine.begin() as tx:
                    tx.execute(
                        text("""
                            INSERT INTO producto (nombre, categoria, precio, stock)
                            VALUES (:n, :c, :p, :s)
                        """),
                        {"n": nombre_p.strip(), "c": categoria.strip() or None,
                         "p": round(precio_p, 2), "s": int(stock_p)},
                    )
                st.success("Producto guardado. Recarga la página para verlo en Nueva venta.")

with tab_ultimas:
    st.dataframe(consultar("""
        SELECT v.id, v.fecha, c.nombre AS cliente,
               SUM(d.cantidad * d.precio_unitario) AS total
        FROM venta v
        JOIN cliente c ON c.id = v.cliente_id
        JOIN detalle_venta d ON d.venta_id = v.id
        GROUP BY v.id, v.fecha, c.nombre
        ORDER BY v.id DESC
        LIMIT 20
    """), hide_index=True)
