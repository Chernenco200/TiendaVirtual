"""
Avisos automáticos cuando un pedido queda PAGADO:
  1. Correo al cliente (desde tu correo @opticaic.com) con el resumen y los próximos pasos.
  2. Correo al equipo de ventas con todos los datos (incluida la receta).
  3. Aviso a tu bot de WhatsApp (si configuras BOT_WEBHOOK_URL) para que escriba al cliente
     y al equipo de ventas.

Cada aviso se envía UNA sola vez por pedido (campos correo_enviado / whatsapp_enviado).
Si algo falla, queda registrado en los logs y puedes reenviarlo desde el admin
(acción "Reenviar avisos").
"""
import logging

import requests
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def pedido_pagado(pedido):
    """Llamar cuando el pedido pasa a 'pagado'. Los avisos salen cuando se guarda en la BD."""
    pk = pedido.pk
    transaction.on_commit(lambda: enviar_avisos(pk))


def enviar_avisos(pedido_pk, forzar=False):
    from tiendaweb.models import Pedido
    pedido = Pedido.objects.filter(pk=pedido_pk).first()
    if not pedido or pedido.estado == "pendiente":
        return
    _correos(pedido, forzar)
    _whatsapp(pedido, forzar)


# ---------------------------------------------------------------------
# Correo
# ---------------------------------------------------------------------
def _reservar(pedido, campo, forzar):
    """Marca el aviso como enviado de forma atómica (evita duplicados si llegan 2 avisos a la vez)."""
    from tiendaweb.models import Pedido
    qs = Pedido.objects.filter(pk=pedido.pk)
    if not forzar:
        qs = qs.filter(**{campo: False})
    return qs.update(**{campo: True}) == 1


def _liberar(pedido, campo):
    from tiendaweb.models import Pedido
    Pedido.objects.filter(pk=pedido.pk).update(**{campo: False})


def _contexto(pedido):
    items = list(pedido.items.all())
    return {
        "pedido": pedido,
        "items": items,
        "receta_pendiente": any((i.receta or {}).get("modo") == "despues" for i in items),
        "SITE_URL": settings.SITE_URL,
        "whatsapp": settings.WHATSAPP_TIENDA,
    }


def _correos(pedido, forzar=False):
    if not settings.EMAIL_HOST:
        logger.info("Correo del pedido %s no enviado: falta configurar EMAIL_HOST", pedido.numero)
        return
    if not _reservar(pedido, "correo_enviado", forzar):
        return
    ctx = _contexto(pedido)
    try:
        cliente = EmailMultiAlternatives(
            subject=f"Óptica IC: confirmamos tu pedido {pedido.numero}",
            body=render_to_string("emails/pedido_cliente.txt", ctx),
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[pedido.email],
            reply_to=[settings.VENTAS_EMAIL] if settings.VENTAS_EMAIL else None,
        )
        cliente.attach_alternative(render_to_string("emails/pedido_cliente.html", ctx), "text/html")
        cliente.send()

        if settings.VENTAS_EMAIL:
            EmailMultiAlternatives(
                subject=f"[Venta web] {pedido.numero} - S/ {pedido.total} - {pedido.nombre_completo}",
                body=render_to_string("emails/pedido_ventas.txt", ctx),
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[e.strip() for e in settings.VENTAS_EMAIL.split(",") if e.strip()],
                reply_to=[pedido.email],
            ).send()
        logger.info("Correos del pedido %s enviados", pedido.numero)
    except Exception:
        logger.exception("No se pudo enviar el correo del pedido %s", pedido.numero)
        _liberar(pedido, "correo_enviado")


# ---------------------------------------------------------------------
# Bot de WhatsApp
# ---------------------------------------------------------------------
def _telefono_pe(numero):
    """Normaliza un celular peruano a formato internacional sin '+': 51987654321."""
    digitos = "".join(c for c in (numero or "") if c.isdigit())
    if len(digitos) == 9 and digitos.startswith("9"):
        digitos = "51" + digitos
    return digitos


def datos_para_bot(pedido):
    """Lo que se envía al bot. Ajusta los nombres de campos a lo que espere tu bot."""
    ctx = _contexto(pedido)
    return {
        "evento": "pedido_pagado",
        "pedido": pedido.numero,
        "estado": pedido.estado,
        "total": str(pedido.total),
        "moneda": pedido.moneda,
        "medio_pago": pedido.tarjeta,
        "entrega": pedido.get_entrega_display(),
        "cliente": {
            "nombre": pedido.nombre_completo,
            "telefono": _telefono_pe(pedido.telefono),
            "email": pedido.email,
            "documento": pedido.documento,
        },
        "items": [{
            "codigo": i.producto_cod,
            "descripcion": i.producto_descripcion,
            "lunas": i.luna_nombre,
            "receta": i.receta,
            "cantidad": i.cantidad,
            "total": str(i.total),
        } for i in ctx["items"]],
        # Textos listos para enviar tal cual por WhatsApp
        "mensaje_cliente": render_to_string("emails/whatsapp_cliente.txt", ctx).strip(),
        "mensaje_ventas": render_to_string("emails/whatsapp_ventas.txt", ctx).strip(),
        "numeros_ventas": [_telefono_pe(n) for n in settings.VENTAS_WHATSAPP.split(",") if n.strip()],
    }


def _whatsapp(pedido, forzar=False):
    if not settings.BOT_WEBHOOK_URL:
        return
    if not _reservar(pedido, "whatsapp_enviado", forzar):
        return
    headers = {"Content-Type": "application/json"}
    if settings.BOT_WEBHOOK_TOKEN:
        headers["Authorization"] = f"Bearer {settings.BOT_WEBHOOK_TOKEN}"
    try:
        resp = requests.post(settings.BOT_WEBHOOK_URL, json=datos_para_bot(pedido), headers=headers, timeout=15)
        resp.raise_for_status()
        logger.info("Bot de WhatsApp avisado del pedido %s", pedido.numero)
    except requests.RequestException:
        logger.exception("No se pudo avisar al bot de WhatsApp (pedido %s)", pedido.numero)
        _liberar(pedido, "whatsapp_enviado")
