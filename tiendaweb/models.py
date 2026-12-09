"""
Tablas propias de la tienda web: lunas, pedidos y sus productos.

IMPORTANTE: esta app está separada de "store" a propósito. Sus tablas tienen nombres
propios (web_...) y su migración no depende de ninguna otra, así que
    python manage.py migrate tiendaweb
solo crea estas 3 tablas y no toca las tablas del sistema de facturación.
"""
import uuid
from decimal import Decimal

from django.db import models



class TipoLuna(models.Model):
    """Opciones de lunas que el cliente puede agregar a una montura (se editan en el admin)."""

    APLICA_CHOICES = [
        ("oftalmicas", "Monturas oftálmicas"),
        ("solares", "Monturas solares"),
        ("ambas", "Ambas"),
    ]

    nombre = models.CharField(max_length=100)
    descripcion = models.CharField(max_length=255, blank=True)
    precio = models.DecimalField(max_digits=10, decimal_places=2, help_text="Precio adicional en soles (S/)")
    aplica_a = models.CharField(max_length=20, choices=APLICA_CHOICES, default="oftalmicas")
    requiere_receta = models.BooleanField(default=True, help_text="Pide la medida (receta) al cliente")
    orden = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = "web_tipo_luna"
        ordering = ["orden", "precio"]
        verbose_name = "Tipo de luna"
        verbose_name_plural = "Tipos de lunas"

    def __str__(self):
        return f"{self.nombre} (+S/ {self.precio})"

    @classmethod
    def para_producto(cls, producto):
        """Lunas disponibles para el tipo de producto (vacío si no es montura)."""
        if producto.tipo == "Monturas oftálmicas":
            aplica = ["oftalmicas", "ambas"]
        elif producto.tipo == "Monturas Solares":
            aplica = ["solares", "ambas"]
        else:
            return cls.objects.none()
        return cls.objects.filter(activo=True, aplica_a__in=aplica)


class Pedido(models.Model):
    ESTADOS = [
        ("pendiente", "Pendiente de pago"),
        ("procesando", "Pago en proceso (PagoEfectivo / agente)"),
        ("pagado", "Pagado"),
        ("fallido", "Pago rechazado"),
        ("en_preparacion", "En preparación"),
        ("enviado", "Enviado / listo para recoger"),
        ("entregado", "Entregado"),
        ("cancelado", "Cancelado"),
    ]
    ENTREGA_CHOICES = [
        ("envio", "Envío a domicilio"),
        ("tienda", "Recojo en tienda"),
    ]

    codigo = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    numero = models.CharField(max_length=20, unique=True, blank=True)
    estado = models.CharField(max_length=20, choices=ESTADOS, default="pendiente")

    nombres = models.CharField(max_length=100)
    apellidos = models.CharField(max_length=100)
    email = models.EmailField()
    telefono = models.CharField(max_length=20)
    documento = models.CharField("DNI / CE / RUC", max_length=15)
    entrega = models.CharField(max_length=10, choices=ENTREGA_CHOICES, default="envio")
    direccion = models.CharField(max_length=255, blank=True)
    distrito = models.CharField(max_length=100, blank=True)
    provincia = models.CharField(max_length=100, blank=True)
    departamento = models.CharField(max_length=100, blank=True)
    referencia = models.CharField(max_length=255, blank=True)
    notas = models.TextField(blank=True)

    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    costo_envio = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    total = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    moneda = models.CharField(max_length=3, default="PEN")

    pasarela = models.CharField(max_length=20, default="culqi")
    cargo_id = models.CharField("ID del cargo en la pasarela", max_length=100, blank=True)
    tarjeta = models.CharField("Medio de pago", max_length=60, blank=True, help_text="Tarjeta (marca y últimos 4), Yape, PagoEfectivo…")
    respuesta_pasarela = models.JSONField(null=True, blank=True)
    mensaje_error = models.CharField(max_length=255, blank=True)

    creado = models.DateTimeField(auto_now_add=True)
    pagado_en = models.DateTimeField(null=True, blank=True)
    # Avisos automáticos (se envían una sola vez al confirmarse el pago)
    correo_enviado = models.BooleanField(default=False)
    whatsapp_enviado = models.BooleanField(default=False)

    class Meta:
        db_table = "web_pedido"
        ordering = ["-creado"]

    def __str__(self):
        return f"Pedido {self.numero} - {self.nombres} {self.apellidos}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.numero:
            self.numero = f"IC-{self.pk:06d}"
            super().save(update_fields=["numero"])

    @property
    def total_centimos(self):
        """Culqi y la mayoría de pasarelas reciben el monto en céntimos (entero)."""
        return int((self.total * 100).quantize(Decimal("1")))

    @property
    def nombre_completo(self):
        return f"{self.nombres} {self.apellidos}".strip()


class PedidoItem(models.Model):
    """Copia de lo que se compró (precio y descripción al momento de la compra)."""

    pedido = models.ForeignKey(Pedido, on_delete=models.CASCADE, related_name="items")
    # Solo se guarda el id: la tabla de productos es del sistema de facturación y no se toca
    producto_id = models.IntegerField(null=True, blank=True, db_index=True)
    producto_cod = models.CharField(max_length=20, blank=True)
    producto_descripcion = models.CharField(max_length=255)
    precio_producto = models.DecimalField(max_digits=10, decimal_places=2)
    luna = models.ForeignKey(TipoLuna, on_delete=models.SET_NULL, null=True, blank=True)
    luna_nombre = models.CharField(max_length=100, blank=True)
    precio_luna = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0"))
    receta = models.JSONField(null=True, blank=True)
    cantidad = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = "web_pedido_item"

    def __str__(self):
        return f"{self.cantidad} x {self.producto_descripcion}"

    @property
    def producto(self):
        from store.models import Producto
        return Producto.objects.filter(pk=self.producto_id).first() if self.producto_id else None

    @property
    def precio_unitario(self):
        return self.precio_producto + self.precio_luna

    @property
    def total(self):
        return self.precio_unitario * self.cantidad
