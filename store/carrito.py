"""
Carrito de compras guardado en la sesión del visitante (no requiere login).

Cada línea guarda solo IDs y cantidades; los precios SIEMPRE se vuelven a leer de la
base de datos para que nadie pueda modificar el precio desde el navegador.
"""
import unicodedata
import uuid
from decimal import Decimal

from django.conf import settings

from tiendaweb.cotizador import SOLO_LUNAS, LunaNoDisponible, cotizar
from tiendaweb.models import titulo_luna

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
        # Las líneas del formato antiguo (luna_id) se descartan
        self.lineas = [l for l in (self.session.get(SESSION_KEY) or []) if not l.get("luna_id")]

    # ---------- escritura ----------
    def _guardar(self):
        self.session[SESSION_KEY] = self.lineas
        self.session.modified = True

    def agregar(self, producto, cantidad=1, lunas=None, receta=None):
        """lunas = {"uso", "tratamiento_id", "material_id"} elegidos en el configurador (o None)."""
        cantidad = max(1, min(int(cantidad), MAX_CANTIDAD))
        # Productos sin lunas se agrupan en una sola línea
        if not lunas:
            for linea in self.lineas:
                if linea["producto_id"] == producto.id and not linea.get("lunas") and not linea.get("luna_id"):
                    linea["cantidad"] = min(linea["cantidad"] + cantidad, MAX_CANTIDAD)
                    self._guardar()
                    return linea["id"]
        linea_id = uuid.uuid4().hex[:12]
        self.lineas.append({
            "id": linea_id,
            "producto_id": producto.id,
            "solo_lunas": producto is SOLO_LUNAS,
            "cantidad": cantidad,
            "lunas": lunas,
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
        ids = {l["producto_id"] for l in self.lineas if l.get("producto_id")}
        productos = {p.id: p for p in Producto.objects.filter(id__in=ids, activo=True)}

        resultado = []
        for linea in self.lineas:
            producto = SOLO_LUNAS if linea.get("solo_lunas") else productos.get(linea["producto_id"])
            if producto is None or producto.precio_venta is None or linea.get("luna_id"):
                continue  # luna_id = formato antiguo del carrito
            detalle = None
            if linea.get("lunas"):
                try:
                    detalle = cotizar(producto, receta=linea.get("receta"), **linea["lunas"])
                except LunaNoDisponible:
                    continue
            precio_luna = detalle["total"] if detalle else Decimal("0")
            precio_unitario = producto.precio_venta + precio_luna
            resultado.append({
                "id": linea["id"],
                "producto": producto,
                "es_solo_lunas": producto is SOLO_LUNAS,
                "lunas": linea.get("lunas"),
                "luna_detalle": detalle,
                "luna_nombre": detalle["nombre"] if detalle else "",
                "luna_titulo": titulo_luna(detalle["nombre"]) if detalle else "",
                "luna_a_confirmar": bool(detalle and detalle["estimado"]),
                "receta": linea.get("receta"),
                "cantidad": linea["cantidad"],
                "precio_producto": producto.precio_venta,
                "precio_luna": precio_luna,
                "total_producto": producto.precio_venta * linea["cantidad"],
                "total_luna": precio_luna * linea["cantidad"],
                "precio_unitario": precio_unitario,
                "total": precio_unitario * linea["cantidad"],
                "sin_stock": (producto.stock or 0) < linea["cantidad"],
            })
        return resultado

    def cantidad_total(self):
        return sum(l["cantidad"] for l in self.lineas)

    @staticmethod
    def resumen(items, entrega="envio", distrito=""):
        """
        Totales del pedido. "envio_por_acordar" es True cuando la dirección está fuera de la
        zona local y no hay tarifa definida (COSTO_ENVIO_FUERA vacío): no se cobra envío y se
        coordina con el cliente.
        """
        subtotal = sum((i["total"] for i in items), Decimal("0"))
        envio = Decimal("0")
        por_acordar = False
        if entrega == "envio" and items:
            if es_distrito_local(distrito):
                envio = _decimal(settings.COSTO_ENVIO)
            elif str(settings.COSTO_ENVIO_FUERA).strip() == "":
                por_acordar = True
            else:
                envio = _decimal(settings.COSTO_ENVIO_FUERA)
            minimo = _decimal(settings.ENVIO_GRATIS_DESDE)
            if minimo > 0 and subtotal >= minimo:
                envio = Decimal("0")
        return {"subtotal": subtotal, "envio": envio, "total": subtotal + envio,
                "envio_por_acordar": por_acordar}


def _decimal(valor):
    try:
        return Decimal(str(valor).strip() or "0")
    except Exception:
        return Decimal("0")


def normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()
    return " ".join(texto.lower().replace("-", " ").split())


def distritos_locales():
    return [normalizar(d) for d in settings.ENVIO_DISTRITOS_LOCALES.split(",") if d.strip()]


def es_distrito_local(distrito):
    return normalizar(distrito) in distritos_locales()
