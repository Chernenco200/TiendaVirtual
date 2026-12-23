from django.contrib import admin
from django.utils.html import format_html

from .models import ColorLuna, LunaCatalogo, MaterialLuna, Pedido, PedidoItem, PrecioLunaWeb, Reclamo, TratamientoLuna


class PrecioLunaWebInline(admin.TabularInline):
    model = PrecioLunaWeb
    extra = 0
    fields = ("diseno", "serie", "precio_por_ojo")


class ColorLunaInline(admin.TabularInline):
    model = ColorLuna
    extra = 0
    fields = ("nombre", "hex", "grupo", "recargo_por_ojo", "orden", "activo")


@admin.register(TratamientoLuna)
class TratamientoLunaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "marca", "tecnologia", "premium", "recomendado", "orden", "activo")
    list_editable = ("premium", "recomendado", "orden", "activo")
    list_filter = ("premium", "tecnologia", "activo")
    inlines = [PrecioLunaWebInline, ColorLunaInline]
    fieldsets = (
        (None, {
            "fields": ("nombre", "descripcion", "aplica_a", "marca", "tecnologia", "estilo",
                       "premium", "recomendado", "orden", "activo"),
            "description": "Precios POR OJO. Cada ojo se cobra según su serie: "
                           "Serie I = cilindro hasta -2.00 y esfera hasta ±4.00; "
                           "Serie II = cilindro -2.25 a -4.00 o esfera ±4.25 a ±6.00; "
                           "Serie III = cilindro mayor a -4.00 o esfera mayor a ±6.00 (fabricación especial). "
                           "Si falta un precio para un diseño, esa opción no se ofrece.",
        }),
    )


@admin.register(MaterialLuna)
class MaterialLunaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "recargo_por_ojo", "serie_recomendada", "orden", "activo")
    list_editable = ("recargo_por_ojo", "serie_recomendada", "orden", "activo")


@admin.register(LunaCatalogo)
class LunaCatalogoAdmin(admin.ModelAdmin):
    list_display = ("nombre", "tratamiento", "material", "etiqueta", "orden", "activo")
    list_editable = ("etiqueta", "orden", "activo")
    list_filter = ("activo", "etiqueta", "tratamiento")
    fieldsets = (
        (None, {
            "fields": ("nombre", "descripcion", "tratamiento", "material", "estilo", "imagen",
                       "etiqueta", "tratamientos", "usos", "orden", "activo"),
            "description": "Tarjetas de la página «Comprar solo lunas». El precio sale del tratamiento y el material "
                           "(Serie I, ambos ojos). Si no subes imagen se usa la ilustración del estilo elegido. "
                           "«Tratamientos» y «Usos» son etiquetas para los filtros, separadas por comas.",
        }),
    )


class PedidoItemInline(admin.TabularInline):
    model = PedidoItem
    extra = 0
    can_delete = False
    fields = ("producto_cod", "producto_descripcion", "precio_producto", "luna_nombre", "precio_luna", "luna_a_confirmar", "cantidad", "receta", "luna_detalle")
    readonly_fields = fields


@admin.register(Pedido)
class PedidoAdmin(admin.ModelAdmin):
    list_display = ("numero", "creado", "nombres", "apellidos", "telefono", "total", "estado", "entrega",
                    "correo_enviado", "whatsapp_enviado")
    list_filter = ("estado", "entrega", "creado")
    search_fields = ("numero", "nombres", "apellidos", "email", "documento", "telefono", "cargo_id")
    readonly_fields = ("codigo", "numero", "subtotal", "costo_envio", "envio_por_acordar", "ver_mapa", "total", "moneda", "pasarela",
                       "cargo_id", "tarjeta", "respuesta_pasarela", "mensaje_error", "creado", "pagado_en",
                       "correo_enviado", "whatsapp_enviado", "resultado_avisos", "compra_medida", "resultado_medicion")
    inlines = [PedidoItemInline]
    actions = ["reenviar_avisos"]

    @admin.display(description="Mapa")
    def ver_mapa(self, obj):
        if obj.entrega != "envio" or not obj.direccion:
            return "-"
        return format_html('<a href="{}" target="_blank" rel="noopener">Ver dirección en Google Maps</a>', obj.mapa_url)

    @admin.action(description="Reenviar avisos (correo y WhatsApp) de los pedidos pagados")
    def reenviar_avisos(self, request, queryset):
        from django.contrib import messages
        from store.notificaciones import enviar_avisos
        pedidos = list(queryset.exclude(estado__in=["pendiente", "fallido"]))
        if not pedidos:
            self.message_user(request, "Solo se reenvían avisos de pedidos pagados.", messages.WARNING)
        for pedido in pedidos:
            resultado = enviar_avisos(pedido.pk, forzar=True)
            nivel = messages.ERROR if "ERROR" in resultado or "NO ENVIADO" in resultado else messages.SUCCESS
            self.message_user(request, f"{pedido.numero} → " + " · ".join(resultado.splitlines()[1:]), nivel)



@admin.register(Reclamo)
class ReclamoAdmin(admin.ModelAdmin):
    list_display = ("numero", "creado", "tipo", "nombres", "documento", "estado", "fecha_limite", "fecha_respuesta")
    list_filter = ("estado", "tipo")
    search_fields = ("numero", "nombres", "documento", "email", "pedido")
    readonly_fields = ("numero", "creado", "fecha_limite", "nombres", "tipo_documento", "documento", "domicilio",
                       "telefono", "email", "menor_de_edad", "apoderado", "bien", "monto", "descripcion_bien",
                       "pedido", "tipo", "detalle", "pedido_consumidor", "fecha_respuesta", "correo_respuesta_enviado")
    fieldsets = (
        ("Hoja", {"fields": ("numero", "creado", "fecha_limite", "estado")}),
        ("1. Consumidor", {"fields": ("nombres", "tipo_documento", "documento", "domicilio", "telefono", "email",
                                      "menor_de_edad", "apoderado")}),
        ("2. Bien contratado", {"fields": ("bien", "monto", "descripcion_bien", "pedido")}),
        ("3. Detalle", {"fields": ("tipo", "detalle", "pedido_consumidor")}),
        ("4. Respuesta del proveedor (se envía al consumidor por correo al guardar)",
         {"fields": ("respuesta", "fecha_respuesta", "correo_respuesta_enviado")}),
    )

    @admin.display(description="Responder hasta")
    def fecha_limite(self, obj):
        return obj.fecha_limite if obj.pk else ""

    def has_delete_permission(self, request, obj=None):
        return False   # las hojas deben conservarse (mínimo 2 años)

    def has_add_permission(self, request):
        return False   # las hojas las registra el consumidor desde la web

    def save_model(self, request, obj, form, change):
        from django.contrib import messages
        from django.utils import timezone
        from store.notificaciones import reclamo_respondido
        if obj.respuesta.strip() and not obj.correo_respuesta_enviado:
            obj.estado = "respondido"
            obj.fecha_respuesta = obj.fecha_respuesta or timezone.localdate()
            super().save_model(request, obj, form, change)
            if reclamo_respondido(obj):
                obj.correo_respuesta_enviado = True
                obj.save(update_fields=["correo_respuesta_enviado"])
                messages.success(request, f"Respuesta enviada a {obj.email}.")
            else:
                messages.warning(request, "La respuesta se guardó pero NO se pudo enviar por correo "
                                          "(revisa la configuración EMAIL_HOST). Envíala manualmente.")
            return
        super().save_model(request, obj, form, change)
