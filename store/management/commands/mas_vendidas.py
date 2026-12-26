"""
Muestra las monturas más vendidas según las tablas de facturación.

    python manage.py mas_vendidas

Es de SOLO LECTURA: no cambia precios, stock ni ningún otro dato. No muestra clientes ni costos.
Facturación no está en este proyecto, así que busca solo las tablas que apuntan a core_producto
y tienen una columna de cantidad (ventas, pero quizá también compras o movimientos de stock).
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db import connection, transaction
from django.utils import timezone

from store import liquidacion
from store.models import Producto

TABLA = Producto._meta.db_table
CANTIDADES = ("cantidad", "cant", "quantity", "unidades")
TIPOS_FECHA = ("DateField", "DateTimeField")


class Command(BaseCommand):
    help = "Monturas más vendidas (solo lectura)"

    def add_arguments(self, parser):
        parser.add_argument("--top", type=int, default=45)

    def handle(self, *args, **opciones):
        with transaction.atomic(), connection.cursor() as cursor:
            if connection.vendor == "postgresql":
                cursor.execute("SET TRANSACTION READ ONLY")
            fuentes = self._fuentes(cursor)
            if not fuentes:
                self.stdout.write("No encontré tablas con cantidades por producto. Tablas que hay:")
                self.stdout.write(", ".join(sorted(connection.introspection.table_names(cursor))))
                return
            for fuente in fuentes:
                self._informe(cursor, fuente, opciones["top"])

    def _columnas(self, cursor, tabla):
        """{columna: tipo de Django}"""
        intro = connection.introspection
        tipos = {}
        for col in intro.get_table_description(cursor, tabla):
            try:
                tipos[col.name] = intro.get_field_type(col.type_code, col)
            except KeyError:
                tipos[col.name] = ""
        return tipos

    def _fuentes(self, cursor):
        intro = connection.introspection
        fuentes = []
        for tabla in sorted(intro.table_names(cursor)):
            relaciones = {c: (r[1], r[0]) for c, r in intro.get_relations(cursor, tabla).items()}
            producto = next((c for c, (destino, _) in relaciones.items() if destino == TABLA), None)
            if not producto:
                continue
            columnas = self._columnas(cursor, tabla)
            cantidad = next((c for c in CANTIDADES if c in columnas), None)
            if not cantidad:
                continue
            # La fecha está en la misma tabla o en la cabecera (la venta o el ticket)
            fecha = next(((None, None, None, c) for c, t in columnas.items() if t in TIPOS_FECHA), None)
            for col, (destino, clave) in relaciones.items():
                if fecha or destino in (TABLA, tabla):
                    continue
                fecha = next(((col, destino, clave, c) for c, t in self._columnas(cursor, destino).items()
                              if t in TIPOS_FECHA), None)
            fuentes.append({"tabla": tabla, "producto": producto, "cantidad": cantidad, "fecha": fecha,
                            "columnas": columnas})
        return fuentes

    def _sumar(self, cursor, f, desde=None):
        q = connection.ops.quote_name
        sql = f"SELECT d.{q(f['producto'])}, SUM(d.{q(f['cantidad'])}) FROM {q(f['tabla'])} d"
        params = []
        if desde:
            col, destino, clave, fecha = f["fecha"]
            alias = "d"
            if destino:
                sql += f" JOIN {q(destino)} v ON v.{q(clave)} = d.{q(col)}"
                alias = "v"
            sql += f" WHERE {alias}.{q(fecha)} >= %s"
            params.append(desde)
        cursor.execute(sql + " GROUP BY 1", params)
        return {pk: n or 0 for pk, n in cursor.fetchall()}

    def _informe(self, cursor, f, top):
        escribir = self.stdout.write
        fecha = f["fecha"]
        origen = f"{fecha[1] or f['tabla']}.{fecha[3]}" if fecha else "no encontrada"
        escribir(f"\n##### TABLA {f['tabla']} | fecha: {origen} | columnas: {', '.join(f['columnas'])}")
        total = self._sumar(cursor, f)
        anio = self._sumar(cursor, f, timezone.now() - timedelta(days=365)) if fecha else {}

        def orden(p):
            return (-anio.get(p.pk, 0), -total.get(p.pk, 0), p.pk)

        def lineas(productos):
            escribir("cod|marca|descripcion|unid_12m|unid_total|stock|precio|anterior|foto")
            for p in productos:
                escribir("|".join(str(x) for x in (
                    p.cod, p.marca or "", p.descripcion or "", anio.get(p.pk, 0) if fecha else "?",
                    total.get(p.pk, 0), p.stock or 0, p.precio_venta, p.precio_anterior or "",
                    "si" if p.imagenF else "NO")))

        actuales = liquidacion.CODIGOS_LIQUIDACION
        monturas = list(Producto.objects.filter(activo=True, tipo__in=["Monturas oftálmicas", "Monturas Solares"]))
        nuevas = [p for p in monturas if (p.cod or "").strip() not in actuales
                  and (p.stock or 0) >= 1 and total.get(p.pk, 0) > 0]
        escribir(f"--- MÁS VENDIDAS con stock, fuera de la liquidación (primeras {top} de {len(nuevas)})")
        lineas(sorted(nuevas, key=orden)[:top])
        marca = getattr(liquidacion, "CODIGOS_DE_MARCA", frozenset())
        otras = [p for p in Producto.objects.all() if (p.cod or "").strip() in actuales - marca]
        escribir(f"--- OTRAS MARCAS en la liquidación ({len(otras)}), de menos a más vendida")
        lineas(sorted(otras, key=orden, reverse=True))
