"""Carrito, checkout y pago con Culqi."""
import json
import logging

from django import forms
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .carrito import Carrito, limpiar_receta
from tiendaweb.models import Pedido, PedidoItem, TipoLuna

from .models import Producto
from . import mercadopago, notificaciones, pagos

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

    luna = None
    receta = None
    luna_id = request.POST.get("luna_id")
    if luna_id and luna_id != "0":
        luna = TipoLuna.para_producto(producto).filter(id=luna_id).first()
        if luna is None:
            return _responder(request, False, "La opción de lunas elegida no está disponible.", volver)
        if luna.requiere_receta:
            receta = limpiar_receta(request.POST)
            if receta is None:
                return _responder(request, False, "Indica tu medida o elige enviarla después.", volver)

    Carrito(request).agregar(producto, cantidad, luna, receta)
    texto = f"Agregaste {producto.descripcion}"
    if luna:
        texto += f" con lunas {luna.nombre}"
    return _responder(request, True, texto + " al carrito.", reverse("carrito"))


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
        }

    def clean(self):
        datos = super().clean()
        if datos.get("entrega") == "envio":
            for campo in ("direccion", "distrito", "provincia", "departamento"):
                if not datos.get(campo):
                    self.add_error(campo, "Obligatorio para envío a domicilio.")
        return datos


def checkout(request):
    cart = Carrito(request)
    items = cart.items()
    if not items:
        messages.info(request, "Tu carrito está vacío.")
        return redirect("carrito")
    if any(i["sin_stock"] for i in items):
        messages.error(request, "Algún producto ya no tiene stock suficiente. Revisa tu carrito.")
        return redirect("carrito")

    form = CheckoutForm(request.POST or None, initial={"entrega": "envio", "provincia": "Lima", "departamento": "Lima"})
    if request.method == "POST" and form.is_valid():
        resumen = Carrito.resumen(items, form.cleaned_data["entrega"])
        with transaction.atomic():
            pedido = form.save(commit=False)
            pedido.subtotal = resumen["subtotal"]
            pedido.costo_envio = resumen["envio"]
            pedido.total = resumen["total"]
            pedido.save()
            for i in items:
                PedidoItem.objects.create(
                    pedido=pedido,
                    producto_id=i["producto"].id,
                    producto_cod=i["producto"].cod or "",
                    producto_descripcion=(i["producto"].descripcion or str(i["producto"]))[:255],
                    precio_producto=i["precio_producto"],
                    luna=i["luna"],
                    luna_nombre=i["luna"].nombre if i["luna"] else "",
                    precio_luna=i["precio_luna"],
                    receta=i["receta"],
                    cantidad=i["cantidad"],
                )
        pendientes = request.session.get(SESSION_PEDIDOS, [])
        pendientes.append(str(pedido.codigo))
        request.session[SESSION_PEDIDOS] = pendientes[-10:]
        return redirect("pago", codigo=pedido.codigo)

    entrega = form["entrega"].value() or "envio"
    return render(request, "store/checkout.html", {
        "form": form,
        "items": items,
        "resumen": Carrito.resumen(items, entrega),
        "resumen_envio": Carrito.resumen(items, "envio"),
        "resumen_tienda": Carrito.resumen(items, "tienda"),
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
    mp_ok = mercadopago.configurado()
    # Yape en Culqi Checkout necesita una "orden" creada desde el servidor
    culqi_orden = pagos.crear_orden_culqi(pedido) if (culqi_ok and settings.CULQI_YAPE) else ""
    return render(request, "store/pago.html", {
        "pedido": pedido,
        "items": pedido.items.all(),
        "culqi_public_key": settings.CULQI_PUBLIC_KEY,
        "culqi_configurado": culqi_ok,
        "culqi_orden": culqi_orden,
        "mp_configurado": mp_ok,
        "hay_pasarela": culqi_ok or mp_ok,
        "modo_prueba": settings.CULQI_PUBLIC_KEY.startswith("pk_test")
                       or settings.MERCADOPAGO_ACCESS_TOKEN.startswith("TEST-"),
        "simular_pago": settings.DEBUG and not (culqi_ok or mp_ok),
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
            if not (settings.DEBUG and not pagos.culqi_configurado() and not mercadopago.configurado()):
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


# ---------------------------------------------------------------------
# Mercado Pago Checkout Pro
# ---------------------------------------------------------------------
@require_POST
def pago_mercadopago(request, codigo):
    pedido = _pedido_de_sesion(request, codigo)
    if pedido.estado not in ("pendiente", "fallido") or not mercadopago.configurado():
        return redirect("pago", codigo=pedido.codigo)
    url = mercadopago.crear_preferencia(pedido)
    if not url:
        messages.error(request, "No pudimos conectar con Mercado Pago. Intenta nuevamente o paga con Culqi.")
        return redirect("pago", codigo=pedido.codigo)
    return redirect(url)


def mp_retorno(request, codigo):
    """El cliente vuelve de Mercado Pago. El estado se confirma consultando la API, no la URL."""
    pedido = _pedido_de_sesion(request, codigo)
    payment_id = request.GET.get("payment_id") or request.GET.get("collection_id")
    pago = mercadopago.consultar_pago(payment_id) if payment_id else None
    if pago:
        with transaction.atomic():
            pedido = Pedido.objects.select_for_update().get(pk=pedido.pk)
            mercadopago.aplicar_pago(pedido, pago)
    if pedido.estado in ("pagado", "procesando"):
        Carrito(request).vaciar()
        return redirect("pedido_confirmado", codigo=pedido.codigo)
    if pedido.estado == "fallido":
        messages.error(request, "El pago no se completó. Puedes intentar con otro medio de pago.")
    return redirect("pago", codigo=pedido.codigo)


@csrf_exempt
@require_POST
def mp_webhook(request):
    """Aviso de Mercado Pago (importante para PagoEfectivo y agentes, que se pagan después)."""
    try:
        cuerpo = json.loads(request.body or "{}")
    except ValueError:
        cuerpo = {}
    tipo = request.GET.get("type") or request.GET.get("topic") or cuerpo.get("type") or cuerpo.get("topic")
    data_id = request.GET.get("data.id") or request.GET.get("id") or (cuerpo.get("data") or {}).get("id")
    if tipo != "payment" or not data_id:
        return HttpResponse(status=200)
    if not mercadopago.firma_valida(request, request.GET.get("data.id") or data_id):
        logger.warning("Webhook MP con firma inválida")
        return HttpResponse(status=401)
    pago = mercadopago.consultar_pago(data_id)
    if pago:
        with transaction.atomic():
            pedido = Pedido.objects.select_for_update().filter(numero=pago.get("external_reference")).first()
            if pedido:
                mercadopago.aplicar_pago(pedido, pago)
    return HttpResponse(status=200)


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
    })
