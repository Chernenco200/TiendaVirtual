"""
Avisos automáticos cuando un pedido queda PAGADO:
  1. Correo al cliente (desde tu correo @opticaic.com) con el resumen y los próximos pasos.
  2. Correo al equipo de ventas con todos los datos (incluida la receta).
  3. WhatsApp al cliente y al equipo de ventas:
       A) directo con la API oficial de Meta (WHATSAPP_TOKEN + WHATSAPP_PHONE_NUMBER_ID), o
       B) avisando a tu bot por una URL (BOT_WEBHOOK_URL).

Cada aviso se envía UNA sola vez por pedido (campos correo_enviado / whatsapp_enviado).
Si algo falla, queda registrado en los logs y puedes reenviarlo desde el admin
(acción "Reenviar avisos").
"""
import logging

import requests
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.utils import timezone
from django.template.loader import render_to_string

logger = logging.getLogger(__name__)


def pedido_pagado(pedido):
    """Llamar cuando el pedido pasa a 'pagado'. Los avisos salen cuando se guarda en la BD."""
    pk = pedido.pk
    transaction.on_commit(lambda: enviar_avisos(pk))


def enviar_avisos(pedido_pk, forzar=False):
    """Envía correo y WhatsApp. Guarda en el pedido qué pasó (se ve en el admin) y lo devuelve.
    Nunca lanza errores: el pago ya está cobrado y la página de confirmación no debe fallar."""
    from tiendaweb.models import Pedido
    pedido = Pedido.objects.filter(pk=pedido_pk).first()
    if not pedido or pedido.estado == "pendiente":
        return ""
    lineas = []
    for nombre, funcion in (("Correo", _correos), ("WhatsApp", _whatsapp)):
        try:
            lineas.append(f"{nombre}: {funcion(pedido, forzar) or 'sin cambios'}")
        except Exception as exc:   # noqa: BLE001 - se registra y se muestra en el admin
            logger.exception("Error inesperado en el aviso por %s del pedido %s", nombre, pedido.numero)
            lineas.append(f"{nombre}: ERROR {_error(exc)}")
    resultado = f"{timezone.localtime():%d/%m/%Y %H:%M}\n" + "\n".join(lineas)
    Pedido.objects.filter(pk=pedido.pk).update(resultado_avisos=resultado)
    return resultado


def _error(exc):
    """Texto corto del error, con la respuesta del servidor si la hay (SMTP o API de Meta)."""
    texto = f"{type(exc).__name__}: {exc}"
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "text", ""):
        texto += f" | respuesta: {resp.text[:300]}"
    return texto[:600]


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
        "hay_solo_lunas": any(i.es_solo_lunas for i in items),
        "SITE_URL": settings.SITE_URL,
        "whatsapp": settings.WHATSAPP_TIENDA,
    }


def _correos(pedido, forzar=False):
    if not settings.EMAIL_HOST:
        logger.warning("Correo del pedido %s no enviado: falta configurar EMAIL_HOST", pedido.numero)
        return "NO ENVIADO: falta configurar EMAIL_HOST en Heroku"
    if not _reservar(pedido, "correo_enviado", forzar):
        return "ya se había enviado antes"
    try:
        ctx = _contexto(pedido)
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
        return f"enviado a {pedido.email}" + (f" y a ventas ({settings.VENTAS_EMAIL})" if settings.VENTAS_EMAIL else "")
    except Exception as exc:
        logger.exception("No se pudo enviar el correo del pedido %s", pedido.numero)
        _liberar(pedido, "correo_enviado")
        return f"ERROR {_error(exc)}"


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
            "precio_montura": str(i.total_producto),
            "precio_lunas": str(i.total_luna),
            "receta": i.receta,
            "cantidad": i.cantidad,
            "total": str(i.total),
        } for i in ctx["items"]],
        # Textos listos para enviar tal cual por WhatsApp
        "mensaje_cliente": render_to_string("emails/whatsapp_cliente.txt", ctx).strip(),
        "mensaje_ventas": render_to_string("emails/whatsapp_ventas.txt", ctx).strip(),
        "numeros_ventas": [_telefono_pe(n) for n in settings.VENTAS_WHATSAPP.split(",") if n.strip()],
    }


def whatsapp_configurado():
    return bool((settings.WHATSAPP_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID) or settings.BOT_WEBHOOK_URL)


def _whatsapp(pedido, forzar=False):
    if settings.WHATSAPP_TOKEN and settings.WHATSAPP_PHONE_NUMBER_ID:
        return _whatsapp_meta(pedido, forzar)
    if not settings.BOT_WEBHOOK_URL:
        return "no configurado (opcional)"
    if not _reservar(pedido, "whatsapp_enviado", forzar):
        return "ya se había enviado antes"
    headers = {"Content-Type": "application/json"}
    if settings.BOT_WEBHOOK_TOKEN:
        headers["Authorization"] = f"Bearer {settings.BOT_WEBHOOK_TOKEN}"
    try:
        resp = requests.post(settings.BOT_WEBHOOK_URL, json=datos_para_bot(pedido), headers=headers, timeout=15)
        resp.raise_for_status()
        logger.info("Bot de WhatsApp avisado del pedido %s", pedido.numero)
        return "bot avisado"
    except requests.RequestException as exc:
        logger.exception("No se pudo avisar al bot de WhatsApp (pedido %s)", pedido.numero)
        _liberar(pedido, "whatsapp_enviado")
        return f"ERROR {_error(exc)}"


# ---------------------------------------------------------------------
# WhatsApp Cloud API de Meta (plantillas)
# ---------------------------------------------------------------------
def _param(texto, maximo=400):
    """Meta no acepta saltos de línea, tabs ni más de 4 espacios seguidos en las variables."""
    limpio = " ".join(str(texto or "-").split())
    return (limpio or "-")[:maximo]


def _enviar_plantilla(numero, plantilla, variables):
    url = f"https://graph.facebook.com/{settings.WHATSAPP_API_VERSION}/{settings.WHATSAPP_PHONE_NUMBER_ID}/messages"
    cuerpo = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": numero,
        "type": "template",
        "template": {
            "name": plantilla,
            "language": {"code": settings.WHATSAPP_IDIOMA},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": _param(v)} for v in variables]}],
        },
    }
    resp = requests.post(url, json=cuerpo, timeout=15,
                         headers={"Authorization": f"Bearer {settings.WHATSAPP_TOKEN}"})
    if resp.status_code >= 400:
        raise requests.HTTPError(f"Meta respondió {resp.status_code}: {resp.text[:300]}")


def variables_cliente(pedido, receta_pendiente):
    """{{1}} nombre, {{2}} pedido, {{3}} total, {{4}} siguiente paso."""
    if receta_pendiente:
        paso = "Para preparar tus lunas, envíanos por este chat una foto de tu receta."
    elif pedido.entrega == "envio":
        paso = "Te avisaremos por aquí cuando tu pedido salga a despacho."
    else:
        paso = "Te avisaremos por aquí cuando esté listo para recoger en Jr. Camaná 560."
    return [pedido.nombres, pedido.numero, str(pedido.total), paso]


def variables_ventas(pedido, items):
    """{{1}} pedido, {{2}} total, {{3}} cliente, {{4}} celular, {{5}} entrega, {{6}} productos."""
    productos = "; ".join(
        f"{i.cantidad} x {i.producto_descripcion}"
        + (f" + {i.luna_titulo} (S/ {i.total_luna})" if i.luna_nombre else "")
        + (" (receta pendiente)" if (i.receta or {}).get("modo") == "despues" else "")
        for i in items)
    entrega = pedido.get_entrega_display() + (f" - {pedido.distrito}" if pedido.entrega == "envio" else "")
    if pedido.entrega == "envio" and pedido.envio_por_acordar:
        entrega += " (envío por acordar)"
    return [pedido.numero, f"{pedido.total} ({pedido.tarjeta})", pedido.nombre_completo,
            pedido.telefono, entrega, productos]


def _whatsapp_meta(pedido, forzar=False):
    if not _reservar(pedido, "whatsapp_enviado", forzar):
        return "ya se había enviado antes"
    ctx = _contexto(pedido)
    try:
        _enviar_plantilla(_telefono_pe(pedido.telefono), settings.WHATSAPP_PLANTILLA_CLIENTE,
                          variables_cliente(pedido, ctx["receta_pendiente"]))
        logger.info("WhatsApp al cliente enviado (pedido %s)", pedido.numero)
        resultado = "enviado al cliente"
    except requests.RequestException as exc:
        logger.exception("No se pudo enviar el WhatsApp al cliente (pedido %s)", pedido.numero)
        _liberar(pedido, "whatsapp_enviado")
        resultado = f"ERROR al cliente {_error(exc)}"
    # Aviso al equipo de ventas (si falla, no impide el del cliente)
    for numero in [n for n in settings.VENTAS_WHATSAPP.split(",") if n.strip()]:
        try:
            _enviar_plantilla(_telefono_pe(numero), settings.WHATSAPP_PLANTILLA_VENTAS,
                              variables_ventas(pedido, ctx["items"]))
        except requests.RequestException as exc:
            logger.exception("No se pudo avisar por WhatsApp a ventas %s (pedido %s)", numero, pedido.numero)
            resultado += f" | ERROR a ventas {numero}: {_error(exc)}"
    return resultado


# ---------------------------------------------------------------------
# Libro de Reclamaciones
# ---------------------------------------------------------------------
def _empresa():
    from .context_processors import empresa
    return empresa(None)["EMPRESA"]


def _destino_reclamos():
    texto = settings.RECLAMOS_EMAIL or settings.VENTAS_EMAIL
    return [e.strip() for e in texto.split(",") if e.strip()]


def reclamo_registrado(reclamo):
    """Copia de la hoja al consumidor (obligatoria) y aviso al equipo."""
    if not settings.EMAIL_HOST:
        logger.warning("Hoja %s registrada pero sin correo configurado (EMAIL_HOST)", reclamo.numero)
        return
    ctx = {"reclamo": reclamo, "SITE_URL": settings.SITE_URL, "EMPRESA": _empresa()}
    try:
        texto = render_to_string("emails/reclamo_hoja.txt", ctx)
        EmailMultiAlternatives(
            subject=f"Libro de Reclamaciones - Copia de tu hoja {reclamo.numero}",
            body=texto, from_email=settings.DEFAULT_FROM_EMAIL, to=[reclamo.email],
            reply_to=_destino_reclamos() or None,
        ).send()
        if _destino_reclamos():
            EmailMultiAlternatives(
                subject=f"[Libro de Reclamaciones] {reclamo.get_tipo_display()} {reclamo.numero} - "
                        f"responder antes del {reclamo.fecha_limite:%d/%m/%Y}",
                body=texto + f"\nResponder desde: {settings.SITE_URL}/admin/tiendaweb/reclamo/{reclamo.pk}/change/\n",
                from_email=settings.DEFAULT_FROM_EMAIL, to=_destino_reclamos(), reply_to=[reclamo.email],
            ).send()
        logger.info("Correo de la hoja %s enviado a %s y a %s", reclamo.numero, reclamo.email,
                    _destino_reclamos() or "(sin RECLAMOS_EMAIL/VENTAS_EMAIL)")
    except Exception:
        logger.exception("No se pudo enviar la copia de la hoja %s", reclamo.numero)


def reclamo_respondido(reclamo):
    """Envía la respuesta del proveedor al consumidor. Devuelve True si se envió."""
    if not settings.EMAIL_HOST:
        return False
    try:
        EmailMultiAlternatives(
            subject=f"Respuesta a tu {reclamo.get_tipo_display().lower()} {reclamo.numero} - {settings.EMPRESA_NOMBRE_COMERCIAL}",
            body=render_to_string("emails/reclamo_respuesta.txt", {"reclamo": reclamo, "SITE_URL": settings.SITE_URL,
                                                                  "EMPRESA": _empresa()}),
            from_email=settings.DEFAULT_FROM_EMAIL, to=[reclamo.email],
            reply_to=_destino_reclamos() or None,
        ).send()
        return True
    except Exception:
        logger.exception("No se pudo enviar la respuesta de la hoja %s", reclamo.numero)
        return False
