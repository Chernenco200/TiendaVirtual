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
    tarjeta = models.CharField("Medio de pago", max_length=60, blank=True, help_text="Tarjeta (marca y últimos 4) o Yape")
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


class Reclamo(models.Model):
    """
    Hoja del Libro de Reclamaciones virtual (Ley 29571 y D.S. 011-2011-PCM, modificado por
    D.S. 101-2022-PCM). El proveedor debe responder en un plazo máximo de 15 días hábiles.
    """

    TIPO_DOC = [("DNI", "DNI"), ("CE", "Carné de extranjería"), ("PAS", "Pasaporte"), ("RUC", "RUC")]
    BIEN = [("producto", "Producto"), ("servicio", "Servicio")]
    TIPO = [("reclamo", "Reclamo"), ("queja", "Queja")]
    ESTADOS = [("pendiente", "Pendiente de respuesta"), ("respondido", "Respondido")]

    codigo = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    numero = models.CharField("N.° de hoja", max_length=20, unique=True, blank=True)
    creado = models.DateTimeField("Fecha", auto_now_add=True)
    estado = models.CharField(max_length=12, choices=ESTADOS, default="pendiente")

    # 1. Consumidor
    nombres = models.CharField("Nombres y apellidos", max_length=150)
    tipo_documento = models.CharField("Tipo de documento", max_length=3, choices=TIPO_DOC, default="DNI")
    documento = models.CharField("N.° de documento", max_length=15)
    domicilio = models.CharField(max_length=255)
    telefono = models.CharField("Teléfono", max_length=20)
    email = models.EmailField("Correo electrónico")
    menor_de_edad = models.BooleanField("Soy menor de edad", default=False)
    apoderado = models.CharField("Nombre del padre, madre o apoderado", max_length=150, blank=True)

    # 2. Bien contratado
    bien = models.CharField("Bien contratado", max_length=10, choices=BIEN, default="producto")
    monto = models.DecimalField("Monto reclamado (S/)", max_digits=10, decimal_places=2, null=True, blank=True)
    descripcion_bien = models.CharField("Descripción del producto o servicio", max_length=255)
    pedido = models.CharField("N.° de pedido o comprobante (opcional)", max_length=50, blank=True)

    # 3. Detalle
    tipo = models.CharField(max_length=10, choices=TIPO, default="reclamo")
    detalle = models.TextField("Detalle")
    pedido_consumidor = models.TextField("Pedido del consumidor")

    # 4. Respuesta del proveedor
    respuesta = models.TextField("Observaciones y acciones adoptadas por el proveedor", blank=True)
    fecha_respuesta = models.DateField(null=True, blank=True)
    correo_respuesta_enviado = models.BooleanField(default=False)

    class Meta:
        db_table = "web_reclamo"
        ordering = ["-creado"]
        verbose_name = "Hoja de reclamación"
        verbose_name_plural = "Libro de reclamaciones"

    def __str__(self):
        return f"{self.numero} - {self.get_tipo_display()} - {self.nombres}"

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if not self.numero:
            self.numero = f"LR-{self.creado:%Y}-{self.pk:06d}"
            super().save(update_fields=["numero"])

    @property
    def fecha_limite(self):
        """Fecha máxima de respuesta: 15 días hábiles (lunes a viernes; no descuenta feriados)."""
        from datetime import timedelta
        dia = self.creado.date()
        habiles = 0
        while habiles < 15:
            dia += timedelta(days=1)
            if dia.weekday() < 5:
                habiles += 1
        return dia
