from django.contrib import admin 

from .models import *
admin.site.register(Customer)
admin.site.register(Producto)
#admin.site.register(Usos)
#admin.site.register(Tipos)
#admin.site.register(Marcacontactos)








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
    list_display = ("numero", "creado", "nombres", "apellidos", "telefono", "total", "estado", "entrega")
    list_filter = ("estado", "entrega", "creado")
    search_fields = ("numero", "nombres", "apellidos", "email", "documento", "telefono", "cargo_id")
    readonly_fields = ("codigo", "numero", "subtotal", "costo_envio", "total", "moneda", "pasarela",
                       "cargo_id", "tarjeta", "respuesta_pasarela", "mensaje_error", "creado", "pagado_en")
    inlines = [PedidoItemInline]
