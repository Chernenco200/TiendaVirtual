from django.contrib import admin

from .models import Pedido, PedidoItem, Reclamo, TipoLuna



@admin.register(TipoLuna)
class TipoLunaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "precio", "aplica_a", "requiere_receta", "orden", "activo")
    list_editable = ("precio", "orden", "activo")
    list_filter = ("aplica_a", "activo")


class PedidoItemInline(admin.TabularInline):
    model = PedidoItem
    extra = 0
    can_delete = False
    fields = ("producto_cod", "producto_descripcion", "precio_producto", "luna_nombre", "precio_luna", "cantidad", "receta")
    readonly_fields = fields


@admin.register(Pedido)
class PedidoAdmin(admin.ModelAdmin):
    list_display = ("numero", "creado", "nombres", "apellidos", "telefono", "total", "estado", "entrega",
                    "correo_enviado", "whatsapp_enviado")
    list_filter = ("estado", "entrega", "creado")
    search_fields = ("numero", "nombres", "apellidos", "email", "documento", "telefono", "cargo_id")
    readonly_fields = ("codigo", "numero", "subtotal", "costo_envio", "total", "moneda", "pasarela",
                       "cargo_id", "tarjeta", "respuesta_pasarela", "mensaje_error", "creado", "pagado_en",
                       "correo_enviado", "whatsapp_enviado")
    inlines = [PedidoItemInline]
    actions = ["reenviar_avisos"]

    @admin.action(description="Reenviar avisos (correo y WhatsApp) de los pedidos pagados")
    def reenviar_avisos(self, request, queryset):
        from store.notificaciones import enviar_avisos
        n = 0
        for pedido in queryset.exclude(estado__in=["pendiente", "fallido"]):
            enviar_avisos(pedido.pk, forzar=True)
            n += 1
        self.message_user(request, f"Avisos reenviados para {n} pedido(s). Revisa los logs si alguno falló.")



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
