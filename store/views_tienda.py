"""Carrito, checkout y pago con Culqi."""
import json
import logging

from django import forms
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .carrito import MAX_CANTIDAD, Carrito, _decimal, distritos_locales, limpiar_receta
from tiendaweb.cotizador import SOLO_LUNAS, LunaNoDisponible, cotizar
from tiendaweb.models import Pedido, PedidoItem

from .models import Producto
from . import medicion, notificaciones, pagos

logger = logging.getLogger(__name__)

SESSION_PEDIDOS = "pedidos_pendientes"


# ---------------------------------------------------------------------
# Carrito
# ---------------------------------------------------------------------
def carrito(request):
    cart = Carrito(request)
    items = cart.items()
    return render(request, "store/carrito.html", {
        "items": items,
        "resumen": Carrito.resumen(items, "tienda"),  # el envío se elige en el checkout
        "hay_sin_stock": any(i["sin_stock"] for i in items),
    })


def _responder(request, ok, mensaje, destino):
    """Responde JSON a peticiones AJAX y redirección + mensaje al resto."""
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"ok": ok, "mensaje": mensaje, "cantidad": Carrito(request).cantidad_total()},
                            status=200 if ok else 400)
    (messages.success if ok else messages.error)(request, mensaje)
    return redirect(destino)


@require_POST
def carrito_agregar(request):
    if request.POST.get("solo_lunas"):
        producto = SOLO_LUNAS
    else:
        producto = get_object_or_404(Producto, id=request.POST.get("producto_id"), activo=True)
    volver = request.POST.get("next") or producto.get_absolute_url()
    if not volver.startswith("/"):
        volver = "/"

    try:
        cantidad = int(request.POST.get("cantidad") or 1)
    except ValueError:
        cantidad = 1

    if producto.precio_venta is None or (producto.stock or 0) < 1:
        return _responder(request, False, "Este producto no está disponible por ahora.", volver)

    lunas = None
    receta = None
    uso = request.POST.get("uso") or ""
    if producto is SOLO_LUNAS and (not uso or uso == "solo_montura"):
        return _responder(request, False, "Elige tus lunas.", volver)
    if uso and uso != "solo_montura":
        lunas = {
            "uso": uso,
            "tratamiento_id": _entero(request.POST.get("tratamiento_id")),
            "material_id": _entero(request.POST.get("material_id")),
            "color_id": _entero(request.POST.get("color_id")),
        }
        if uso != "sin_medida":
            receta = limpiar_receta(request.POST)
            if receta is None:
                return _responder(request, False, "Indica tu medida o elige enviarla después.", volver)
        try:
            detalle = cotizar(producto, receta=receta, **lunas)
        except LunaNoDisponible as e:
            return _responder(request, False, str(e), volver)

    Carrito(request).agregar(producto, cantidad, lunas, receta)
    medicion.agregar_al_carrito(request, producto, max(1, min(cantidad, MAX_CANTIDAD)),
                                detalle["total"] if lunas else 0)
    texto = "Agregaste lunas para tu montura" if producto is SOLO_LUNAS else f"Agregaste {producto.descripcion}"
    if lunas:
        texto += ("" if producto is SOLO_LUNAS else " con lunas") + \
            f" {detalle['tratamiento']} ({detalle['uso_nombre'].lower()})"
    return _responder(request, True, texto + " al carrito.", reverse("carrito"))


def _entero(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


@require_POST
def carrito_actualizar(request, linea_id):
    try:
        cantidad = int(request.POST.get("cantidad", 1))
    except ValueError:
        cantidad = 1
    Carrito(request).actualizar(linea_id, cantidad)
    return redirect("carrito")


@require_POST
def carrito_eliminar(request, linea_id):
    Carrito(request).eliminar(linea_id)
    messages.info(request, "Producto eliminado del carrito.")
    return redirect("carrito")


# ---------------------------------------------------------------------
# Checkout (datos del cliente)
# ---------------------------------------------------------------------
# Sugerencias para el campo distrito (el cliente puede escribir otro)
DISTRITOS_LIMA = [
    "Cercado de Lima", "Ancón", "Ate", "Barranco", "Breña", "Carabayllo", "Chaclacayo", "Chorrillos",
    "Cieneguilla", "Comas", "El Agustino", "Independencia", "Jesús María", "La Molina", "La Victoria",
    "Lince", "Los Olivos", "Lurigancho-Chosica", "Lurín", "Magdalena del Mar", "Miraflores",
    "Pachacámac", "Pucusana", "Pueblo Libre", "Puente Piedra", "Punta Hermosa", "Punta Negra",
    "Rímac", "San Bartolo", "San Borja", "San Isidro", "San Juan de Lurigancho",
    "San Juan de Miraflores", "San Luis", "San Martín de Porres", "San Miguel", "Santa Anita",
    "Santa María del Mar", "Santa Rosa", "Santiago de Surco", "Surquillo", "Villa El Salvador",
    "Villa María del Triunfo", "Callao", "Bellavista", "Carmen de la Legua", "La Perla", "La Punta",
    "Ventanilla", "Mi Perú",
]

class CheckoutForm(forms.ModelForm):
    acepto = forms.BooleanField(required=True, label="Acepto los términos y condiciones")

    class Meta:
        model = Pedido
        fields = ["nombres", "apellidos", "email", "telefono", "documento", "entrega",
                  "direccion", "distrito", "provincia", "departamento", "referencia", "notas"]
        labels = {"telefono": "Teléfono / celular", "direccion": "Dirección", "email": "Correo electrónico"}
        widgets = {
            "entrega": forms.RadioSelect,
            "notas": forms.Textarea(attrs={"rows": 3, "placeholder": "Indicaciones adicionales (opcional)"}),
            "direccion": forms.TextInput(attrs={"placeholder": "Ej.: Jr. Camaná 560", "autocomplete": "street-address"}),
            "distrito": forms.TextInput(attrs={"list": "distritos-lima", "placeholder": "Ej.: Cercado de Lima",
                                               "autocomplete": "off"}),
        }

    def clean(self):
        datos = super().clean()
        if datos.get("entrega") == "envio":
            for campo in ("direccion", "distrito", "provincia", "departamento"):
                if not datos.get(campo):
                    self.add_error(campo, "Obligatorio para envío a domicilio.")
        return datos


def _detalle_json(detalle):
    if not detalle:
        return None
    return {k: (str(v) if k == "total" else v) for k, v in detalle.items()}


def _pedido_sin_pagar(request):
    """Último pedido de esta sesión que aún no se pagó (pendiente o rechazado), creado hace menos de 1 día."""
    from datetime import timedelta
    codigos = request.session.get(SESSION_PEDIDOS, [])
    if not codigos:
        return None
    return (Pedido.objects.filter(codigo__in=codigos, estado__in=["pendiente", "fallido"],
                                  creado__gte=timezone.now() - timedelta(days=1))
            .order_by("-creado").first())


def checkout(request):
    cart = Carrito(request)
    items = cart.items()
    if not items:
        messages.info(request, "Tu carrito está vacío.")
        return redirect("carrito")
    if any(i["sin_stock"] for i in items):
        messages.error(request, "Algún producto ya no tiene stock suficiente. Revisa tu carrito.")
        return redirect("carrito")

    # Si el cliente vuelve atrás desde el pago, se reutiliza su pedido sin pagar (no se crea otro)
    previo = _pedido_sin_pagar(request)
    if previo:
        form = CheckoutForm(request.POST or None, instance=previo)
    else:
        form = CheckoutForm(request.POST or None,
                            initial={"entrega": "envio", "provincia": "Lima", "departamento": "Lima"})
    if request.method == "POST" and form.is_valid():
        resumen = Carrito.resumen(items, form.cleaned_data["entrega"], form.cleaned_data.get("distrito"))
        with transaction.atomic():
            pedido = form.save(commit=False)
            if previo:
                previo.items.all().delete()
                pedido.estado = "pendiente"
                pedido.mensaje_error = ""
            pedido.subtotal = resumen["subtotal"]
            pedido.costo_envio = resumen["envio"]
            pedido.envio_por_acordar = resumen["envio_por_acordar"]
            pedido.total = resumen["total"]
            pedido.save()
            for i in items:
                PedidoItem.objects.create(
                    pedido=pedido,
                    producto_id=i["producto"].id,  # None si son solo lunas
                    producto_cod=i["producto"].cod or "",
                    producto_descripcion=(i["producto"].descripcion or str(i["producto"]))[:255],
                    precio_producto=i["precio_producto"],
                    luna_nombre=i["luna_nombre"][:100],
                    precio_luna=i["precio_luna"],
                    luna_a_confirmar=i["luna_a_confirmar"],
                    luna_detalle=_detalle_json(i["luna_detalle"]),
                    receta=i["receta"],
                    cantidad=i["cantidad"],
                )
        pendientes = [c for c in request.session.get(SESSION_PEDIDOS, []) if c != str(pedido.codigo)]
        pendientes.append(str(pedido.codigo))
        request.session[SESSION_PEDIDOS] = pendientes[-10:]
        return redirect("pago", codigo=pedido.codigo)

    entrega = form["entrega"].value() or "envio"
    resumen = Carrito.resumen(items, entrega, form["distrito"].value() or "")
    return render(request, "store/checkout.html", {
        "form": form,
        "items": items,
        "resumen": resumen,
        # Datos para recalcular el envío en el navegador al escribir el distrito
        "envio_js": {
            "subtotal": float(resumen["subtotal"]),
            "local": float(_decimal(settings.COSTO_ENVIO)),
            "fuera": None if str(settings.COSTO_ENVIO_FUERA).strip() == "" else float(_decimal(settings.COSTO_ENVIO_FUERA)),
            "gratis_desde": float(_decimal(settings.ENVIO_GRATIS_DESDE)),
            "distritos_locales": distritos_locales(),
        },
        "distritos_lima": DISTRITOS_LIMA,
        # Solo al entrar (no si el formulario vuelve con errores)
        "medicion_evento": medicion.iniciar_checkout(items, resumen["subtotal"]) if request.method == "GET" else None,
    })


# ---------------------------------------------------------------------
# Pago
# ---------------------------------------------------------------------
def _pedido_de_sesion(request, codigo):
    """Solo quien creó el pedido (misma sesión) puede pagarlo o ver su confirmación."""
    if str(codigo) not in request.session.get(SESSION_PEDIDOS, []):
        raise Http404("Pedido no encontrado")
    return get_object_or_404(Pedido, codigo=codigo)


def pago(request, codigo):
    pedido = _pedido_de_sesion(request, codigo)
    if pedido.estado not in ("pendiente", "fallido"):
        return redirect("pedido_confirmado", codigo=pedido.codigo)
    culqi_ok = pagos.culqi_configurado()
    # Yape en Culqi Checkout necesita una "orden" creada desde el servidor
    culqi_orden = ""
    if culqi_ok and settings.CULQI_YAPE:
        culqi_orden, motivo = pagos.crear_orden_culqi(pedido)
        if not culqi_orden:
            # Queda a la vista en el admin para saber por qué no apareció Yape
            Pedido.objects.filter(pk=pedido.pk).update(mensaje_error=f"Yape no disponible: {motivo}"[:255])
    return render(request, "store/pago.html", {
        "pedido": pedido,
        "items": pedido.items.all(),
        "culqi_public_key": settings.CULQI_PUBLIC_KEY,
        "culqi_configurado": culqi_ok,
        "culqi_orden": culqi_orden,
        "modo_prueba": settings.CULQI_PUBLIC_KEY.startswith("pk_test"),
        "simular_pago": settings.DEBUG and not culqi_ok,
        "medicion_evento": medicion.datos_de_pago(pedido),
    })


def _marcar_pagado(request, pedido, cargo_id, tarjeta, datos):
    pedido.estado = "pagado"
    pedido.cargo_id = cargo_id
    pedido.tarjeta = tarjeta[:60]
    pedido.respuesta_pasarela = datos
    pedido.mensaje_error = ""
    pedido.pagado_en = timezone.now()
    pedido.save()
    Carrito(request).vaciar()
    notificaciones.pedido_pagado(pedido)
    medicion.compra_meta_servidor(request, pedido)
    logger.info("Pedido %s pagado (cargo %s)", pedido.numero, cargo_id)


@require_POST
def pago_cargo(request, codigo):
    """Recibe el token de Culqi desde el navegador y crea el cargo."""
    pedido = _pedido_de_sesion(request, codigo)
    destino = reverse("pedido_confirmado", args=[pedido.codigo])

    with transaction.atomic():
        pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
        if pedido.estado == "pagado":
            return JsonResponse({"ok": True, "redirect": destino})
        if pedido.estado not in ("pendiente", "fallido"):
            return JsonResponse({"ok": False, "mensaje": "Este pedido ya no se puede pagar."}, status=400)

        try:
            cuerpo = json.loads(request.body or "{}")
        except ValueError:
            cuerpo = {}

        # Pago simulado: solo en desarrollo (DEBUG=1) y sin llaves de Culqi configuradas
        if cuerpo.get("simulado"):
            if not (settings.DEBUG and not pagos.culqi_configurado()):
                return JsonResponse({"ok": False, "mensaje": "Pago simulado no permitido."}, status=403)
            _marcar_pagado(request, pedido, "SIMULADO", "Simulación", {"simulado": True})
            return JsonResponse({"ok": True, "redirect": destino})

        token = (cuerpo.get("token") or "").strip()
        if not token:
            return JsonResponse({"ok": False, "mensaje": "No se recibió el token de pago."}, status=400)

        resultado = pagos.crear_cargo(
            pedido,
            token,
            device_id=(cuerpo.get("device_id") or "")[:100],
            parametros_3ds=cuerpo.get("parameters3DS") or None,
        )

        if resultado.estado == pagos.ResultadoCargo.APROBADO:
            _marcar_pagado(request, pedido, resultado.datos.get("id", ""), resultado.datos.get("_tarjeta", ""), resultado.datos)
            return JsonResponse({"ok": True, "redirect": destino})

        if resultado.estado == pagos.ResultadoCargo.REQUIERE_3DS:
            return JsonResponse({"ok": False, "requiere_3ds": True})

        pedido.estado = "fallido"
        pedido.mensaje_error = resultado.mensaje[:255]
        pedido.respuesta_pasarela = resultado.datos
        pedido.save()
        return JsonResponse({"ok": False, "mensaje": resultado.mensaje}, status=402)


def pedido_confirmado(request, codigo):
    pedido = _pedido_de_sesion(request, codigo)
    if pedido.estado in ("pendiente", "fallido"):
        return redirect("pago", codigo=pedido.codigo)
    return render(request, "store/pedido_confirmado.html", {
        "pedido": pedido,
        "items": pedido.items.all(),
        "whatsapp": settings.WHATSAPP_TIENDA,
        "bot_activo": notificaciones.whatsapp_configurado(),
        "correo_activo": bool(settings.EMAIL_HOST),
        "receta_pendiente": any((i.receta or {}).get("modo") == "despues" for i in pedido.items.all()),
        "hay_solo_lunas": any(i.es_solo_lunas for i in pedido.items.all()),
        "medicion_evento": medicion.compra(pedido),   # solo la primera vez que se abre
    })
