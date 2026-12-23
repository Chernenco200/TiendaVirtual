"""
Tablas propias de la tienda web: lunas, pedidos y sus productos.

IMPORTANTE: esta app está separada de "store" a propósito. Sus tablas tienen nombres
propios (web_...) y su migración no depende de ninguna otra, así que
    python manage.py migrate tiendaweb
solo crea estas tablas y no toca las tablas del sistema de facturación.
"""
import uuid
from decimal import Decimal, InvalidOperation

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
        return cls.objects.filter(activo=True, aplica_a__in=aplica).prefetch_related("rangos")

    # ---------- precio según la medida ----------
    def rangos_ordenados(self):
        return sorted(self.rangos.all(), key=lambda r: (r.esfera_hasta, r.cilindro_hasta, r.precio))

    def calcular_precio(self, receta):
        """
        Precio de las lunas para una receta. Devuelve (precio, estado):
          "base"       -> no hay medida (o no hay rangos): precio base de la luna
          "medida"     -> precio del rango que corresponde a la medida
          "a_confirmar"-> la medida supera todos los rangos: se cobra el rango más alto
                          y la tienda confirma con el cliente
        """
        rangos = self.rangos_ordenados()
        medida = medida_maxima(receta)
        if not rangos or medida is None:
            return self.precio, "base"
        esf, cil = medida
        for r in rangos:
            if esf <= r.esfera_hasta and cil <= r.cilindro_hasta:
                return r.precio, "medida"
        return max(r.precio for r in rangos), "a_confirmar"


def _numero(valor):
    try:
        return abs(Decimal(str(valor).replace(",", ".").replace("+", "").strip()))
    except (InvalidOperation, ValueError):
        return None


def medida_maxima(receta):
    """(esfera, cilindro) más altos de ambos ojos, en valor absoluto. None si no hay medida."""
    if not receta or receta.get("modo") != "ahora":
        return None
    esferas = [n for n in (_numero(receta.get(c)) for c in ("od_esf", "oi_esf")) if n is not None]
    cilindros = [n for n in (_numero(receta.get(c)) for c in ("od_cil", "oi_cil")) if n is not None]
    if not esferas and not cilindros:
        return None
    return max(esferas, default=Decimal("0")), max(cilindros, default=Decimal("0"))


def titulo_luna(nombre):
    """'Filtro de luz azul · Resina' -> 'Lunas Filtro de luz azul · Resina' (sin repetir 'Lunas')."""
    if not nombre:
        return ""
    return nombre if nombre.lower().startswith("lunas") else f"Lunas {nombre}"


class PrecioLuna(models.Model):
    """
    Precio de una luna según la medida. Se usa el primer rango (el más bajo) en el que
    entren la esfera y el cilindro más altos de la receta (sin importar el signo).
    Ejemplo: hasta esfera 2.00 y cilindro 2.00 -> S/ 80; hasta 4.00 / 2.00 -> S/ 120.
    """

    luna = models.ForeignKey(TipoLuna, on_delete=models.CASCADE, related_name="rangos")
    esfera_hasta = models.DecimalField("Esfera hasta (±)", max_digits=5, decimal_places=2)
    cilindro_hasta = models.DecimalField("Cilindro hasta (±)", max_digits=5, decimal_places=2, default=Decimal("2.00"))
    precio = models.DecimalField("Precio (S/)", max_digits=10, decimal_places=2)

    class Meta:
        db_table = "web_precio_luna"
        ordering = ["luna", "esfera_hasta", "cilindro_hasta"]
        verbose_name = "Precio según medida"
        verbose_name_plural = "Precios según medida"

    def __str__(self):
        return f"{self.luna.nombre}: esf ±{self.esfera_hasta} / cil ±{self.cilindro_hasta} = S/ {self.precio}"


# ---------------------------------------------------------------------
# Configurador de lunas (paso a paso en la ficha de la montura)
# ---------------------------------------------------------------------
SERIES = [(1, "Serie I"), (2, "Serie II"), (3, "Serie III")]
DISENOS = [("monofocal", "Monofocal"), ("bifocal", "Bifocal invisible"), ("multifocal", "Multifocal (progresivo)"),
           ("multifocal_digital", "Multifocal digital")]


ESTILOS_IMAGEN = [
    ("antirreflejo", "Antirreflejo (transparente)"), ("azul", "Filtro de luz azul"), ("foto", "Fotocromática"),
    ("transitions", "Transitions"), ("poli", "Policarbonato"), ("premium", "Premium (reflejo verde)"),
    ("alto_indice", "Alto índice (perfil delgado)"), ("progresivo", "Multifocal / progresivo"), ("sol", "Sol"),
]
TECNOLOGIAS = [("", "Ninguna"), ("fotocromatica", "Fotocromática"), ("transitions", "Transitions"),
               ("polarizada", "Polarizada")]


class TratamientoLuna(models.Model):
    """Tipo de luna que elige el cliente (antirreflejo, filtro azul, fotocromática, marcas premium...)."""

    APLICA_CHOICES = TipoLuna.APLICA_CHOICES

    nombre = models.CharField(max_length=80)
    descripcion = models.CharField(max_length=255, blank=True)
    aplica_a = models.CharField(max_length=20, choices=APLICA_CHOICES, default="oftalmicas")
    recomendado = models.BooleanField(default=False, help_text="Se muestra con la etiqueta 'Recomendado'")
    premium = models.BooleanField(default=False, help_text="Se muestra con la etiqueta 'Premium'")
    marca = models.CharField(max_length=40, blank=True, help_text="Ej.: Transitions, Pentax, Kodak")
    tecnologia = models.CharField(max_length=20, choices=TECNOLOGIAS, blank=True, default="")
    estilo = models.CharField("Imagen", max_length=20, choices=ESTILOS_IMAGEN, default="antirreflejo")
    orden = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = "web_luna_tratamiento"
        ordering = ["orden", "id"]
        verbose_name = "Tipo de luna (configurador)"
        verbose_name_plural = "Tipos de luna (configurador)"

    def __str__(self):
        return self.nombre

    @classmethod
    def para_producto(cls, producto):
        if producto.tipo == "Monturas oftálmicas":
            aplica = ["oftalmicas", "ambas"]
        elif producto.tipo == "Monturas Solares":
            aplica = ["solares", "ambas"]
        else:
            return cls.objects.none()
        return cls.objects.filter(activo=True, aplica_a__in=aplica).prefetch_related("precios", "colores")


class ColorLuna(models.Model):
    """Colores que puede elegir el cliente (fotocromáticas y Transitions)."""

    GRUPOS = [("clasico", "Clásico"), ("estilo", "De estilo")]

    tratamiento = models.ForeignKey(TratamientoLuna, on_delete=models.CASCADE, related_name="colores")
    nombre = models.CharField(max_length=40)
    hex = models.CharField("Color (hex)", max_length=7, default="#6b7280")
    grupo = models.CharField(max_length=10, choices=GRUPOS, default="clasico")
    recargo_por_ojo = models.DecimalField("Recargo por ojo (S/)", max_digits=10, decimal_places=2, default=Decimal("0"))
    orden = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = "web_luna_color"
        ordering = ["tratamiento", "orden", "id"]
        verbose_name = "Color de luna"
        verbose_name_plural = "Colores de luna"

    def __str__(self):
        return f"{self.tratamiento} - {self.nombre}"


class PrecioLunaWeb(models.Model):
    """Precio POR OJO según tipo de luna, diseño y serie de la medida (sacado del historial de ventas)."""

    tratamiento = models.ForeignKey(TratamientoLuna, on_delete=models.CASCADE, related_name="precios")
    diseno = models.CharField("Diseño", max_length=20, choices=DISENOS)
    serie = models.PositiveSmallIntegerField(choices=SERIES)
    precio_por_ojo = models.DecimalField("Precio por ojo (S/)", max_digits=10, decimal_places=2)

    class Meta:
        db_table = "web_luna_precio"
        ordering = ["tratamiento", "diseno", "serie"]
        unique_together = [("tratamiento", "diseno", "serie")]
        verbose_name = "Precio por ojo"
        verbose_name_plural = "Precios por ojo"

    def __str__(self):
        return f"{self.tratamiento} · {self.get_diseno_display()} · {self.get_serie_display()}: S/ {self.precio_por_ojo}"


class MaterialLuna(models.Model):
    nombre = models.CharField(max_length=80)
    descripcion = models.CharField(max_length=255, blank=True)
    recargo_por_ojo = models.DecimalField("Recargo por ojo (S/)", max_digits=10, decimal_places=2, default=Decimal("0"))
    serie_recomendada = models.PositiveSmallIntegerField(
        "Recomendado desde", choices=SERIES, null=True, blank=True,
        help_text="Se sugiere al cliente cuando su medida es de esta serie o mayor")
    orden = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = "web_luna_material"
        ordering = ["orden", "recargo_por_ojo"]
        verbose_name = "Material de luna"
        verbose_name_plural = "Materiales de luna"

    def __str__(self):
        return self.nombre


class LunaCatalogo(models.Model):
    """Tarjeta del catálogo "Comprar solo lunas": un tipo de luna + material, con imagen y filtros."""

    ETIQUETAS = [("", "Ninguna"), ("mas_vendida", "Más vendida"), ("premium", "Premium"), ("nuevo", "Nuevo")]
    FILTROS_TRATAMIENTO = "antirreflejo, filtro-azul, antirrayas, hidrofobico, uv400"
    FILTROS_USO = "lectura, computadora, conducir, sol"

    nombre = models.CharField(max_length=80)
    descripcion = models.CharField(max_length=255, blank=True)
    tratamiento = models.ForeignKey(TratamientoLuna, on_delete=models.CASCADE, related_name="catalogo")
    material = models.ForeignKey(MaterialLuna, on_delete=models.CASCADE, related_name="catalogo")
    estilo = models.CharField("Imagen", max_length=20, choices=ESTILOS_IMAGEN, default="antirreflejo",
                              help_text="Ilustración que se muestra si no subes una foto")
    imagen = models.ImageField("Foto (opcional)", upload_to="lunas/", blank=True)
    etiqueta = models.CharField(max_length=12, choices=ETIQUETAS, blank=True, default="")
    tratamientos = models.CharField("Filtros de tratamiento", max_length=120, blank=True,
                                    help_text=f"Separados por coma. Opciones: {FILTROS_TRATAMIENTO}")
    usos = models.CharField("Filtros de uso", max_length=120, blank=True,
                            help_text=f"Separados por coma. Opciones: {FILTROS_USO}")
    orden = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)

    class Meta:
        db_table = "web_luna_catalogo"
        ordering = ["orden", "id"]
        verbose_name = "Luna del catálogo"
        verbose_name_plural = "Catálogo 'Comprar solo lunas'"

    def __str__(self):
        return self.nombre

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse("luna_detalle", args=[self.pk])

    @property
    def lista_tratamientos(self):
        return [t.strip() for t in self.tratamientos.split(",") if t.strip()]

    @property
    def lista_usos(self):
        return [u.strip() for u in self.usos.split(",") if u.strip()]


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
    envio_por_acordar = models.BooleanField("Envío por acordar", default=False,
                                            help_text="Fuera de la zona de envío: el costo se coordina con el cliente")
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
    resultado_avisos = models.TextField(
        "Resultado de los avisos", blank=True,
        help_text="Qué pasó en el último envío de correo y WhatsApp (incluye el error si falló)")
    # Píxeles y API de conversiones (store/medicion.py)
    compra_medida = models.BooleanField(
        "Compra medida", default=False,
        help_text="La página de confirmación ya entregó el evento de compra (no se repite al recargar)")
    resultado_medicion = models.CharField(
        "Resultado de la medición", max_length=255, blank=True,
        help_text="Qué respondió Meta al enviarle la compra desde el servidor")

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
    def direccion_completa(self):
        partes = [self.direccion, self.distrito, self.provincia, self.departamento]
        return ", ".join(p for p in partes if p)

    @property
    def mapa_url(self):
        from urllib.parse import quote_plus
        return "https://www.google.com/maps/search/?api=1&query=" + quote_plus(self.direccion_completa + ", Perú")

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
    luna_a_confirmar = models.BooleanField(default=False, help_text="El precio de las lunas se confirma con la medida")
    luna_detalle = models.JSONField(null=True, blank=True, help_text="Uso, tipo, material y precio por ojo")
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

    @property
    def es_solo_lunas(self):
        return self.producto_cod == "LUNAS"

    @property
    def luna_titulo(self):
        return titulo_luna(self.luna_nombre)

    @property
    def total_producto(self):
        return self.precio_producto * self.cantidad

    @property
    def total_luna(self):
        return self.precio_luna * self.cantidad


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
