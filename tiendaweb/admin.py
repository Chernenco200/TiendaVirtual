from django.contrib import admin

from .models import Pedido, PedidoItem, TipoLuna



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
        for pedido in queryset.exclude(estado__in=["pendiente", "fallido", "procesando"]):
            enviar_avisos(pedido.pk, forzar=True)
            n += 1
        self.message_user(request, f"Avisos reenviados para {n} pedido(s). Revisa los logs si alguno falló.")
