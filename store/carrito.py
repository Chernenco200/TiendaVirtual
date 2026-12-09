"""
Carrito de compras guardado en la sesión del visitante (no requiere login).

Cada línea guarda solo IDs y cantidades; los precios SIEMPRE se vuelven a leer de la
base de datos para que nadie pueda modificar el precio desde el navegador.
"""
import uuid
from decimal import Decimal

from django.conf import settings

from tiendaweb.models import TipoLuna

from .models import Producto

SESSION_KEY = "carrito"
MAX_CANTIDAD = 10

TIPOS_MONTURA = ("Monturas oftálmicas", "Monturas Solares")

# Campos de receta que se aceptan desde el formulario de la ficha
CAMPOS_RECETA = [
    "od_esf", "od_cil", "od_eje",
    "oi_esf", "oi_cil", "oi_eje",
    "add", "dip",
]


def limpiar_receta(data):
    """Extrae la receta del POST. Devuelve None si el cliente no eligió lunas con medida."""
    modo = data.get("receta_modo")
    if modo not in ("ahora", "despues"):
        return None
    receta = {"modo": modo}
    if modo == "ahora":
        for campo in CAMPOS_RECETA:
            valor = (data.get(campo) or "").strip()[:10]
            if valor:
                receta[campo] = valor
    return receta


class Carrito:
    def __init__(self, request):
        self.session = request.session
        self.lineas = self.session.get(SESSION_KEY) or []

    # ---------- escritura ----------
    def _guardar(self):
        self.session[SESSION_KEY] = self.lineas
        self.session.modified = True

    def agregar(self, producto, cantidad=1, luna=None, receta=None):
        cantidad = max(1, min(int(cantidad), MAX_CANTIDAD))
        luna_id = luna.id if luna else None
        # Productos sin lunas ni receta se agrupan en una sola línea
        if not luna_id and not receta:
            for linea in self.lineas:
                if linea["producto_id"] == producto.id and not linea.get("luna_id") and not linea.get("receta"):
                    linea["cantidad"] = min(linea["cantidad"] + cantidad, MAX_CANTIDAD)
                    self._guardar()
                    return linea["id"]
        linea_id = uuid.uuid4().hex[:12]
        self.lineas.append({
            "id": linea_id,
            "producto_id": producto.id,
            "cantidad": cantidad,
            "luna_id": luna_id,
            "receta": receta,
        })
        self._guardar()
        return linea_id

    def actualizar(self, linea_id, cantidad):
        cantidad = int(cantidad)
        for linea in self.lineas:
            if linea["id"] == linea_id:
                if cantidad <= 0:
                    self.lineas.remove(linea)
                else:
                    linea["cantidad"] = min(cantidad, MAX_CANTIDAD)
                break
        self._guardar()

    def eliminar(self, linea_id):
        self.lineas = [l for l in self.lineas if l["id"] != linea_id]
        self._guardar()

    def vaciar(self):
        self.lineas = []
        self._guardar()

    # ---------- lectura ----------
    def items(self):
        """Líneas con los datos actuales de la BD. Descarta productos que ya no existen."""
        ids = {l["producto_id"] for l in self.lineas}
        productos = {p.id: p for p in Producto.objects.filter(id__in=ids, activo=True)}
        luna_ids = {l["luna_id"] for l in self.lineas if l.get("luna_id")}
        lunas = {t.id: t for t in TipoLuna.objects.filter(id__in=luna_ids, activo=True)}

        resultado = []
        for linea in self.lineas:
            producto = productos.get(linea["producto_id"])
            if producto is None or producto.precio_venta is None:
                continue
            luna = lunas.get(linea.get("luna_id"))
            precio_luna = luna.precio if luna else Decimal("0")
            precio_unitario = producto.precio_venta + precio_luna
            resultado.append({
                "id": linea["id"],
                "producto": producto,
                "luna": luna,
                "receta": linea.get("receta"),
                "cantidad": linea["cantidad"],
                "precio_producto": producto.precio_venta,
                "precio_luna": precio_luna,
                "precio_unitario": precio_unitario,
                "total": precio_unitario * linea["cantidad"],
                "sin_stock": (producto.stock or 0) < linea["cantidad"],
            })
        return resultado

    def cantidad_total(self):
        return sum(l["cantidad"] for l in self.lineas)

    @staticmethod
    def resumen(items, entrega="envio"):
        subtotal = sum((i["total"] for i in items), Decimal("0"))
        envio = Decimal("0")
        if entrega == "envio" and items:
            envio = Decimal(str(settings.COSTO_ENVIO))
            minimo = Decimal(str(settings.ENVIO_GRATIS_DESDE))
            if minimo > 0 and subtotal >= minimo:
                envio = Decimal("0")
        return {"subtotal": subtotal, "envio": envio, "total": subtotal + envio}
