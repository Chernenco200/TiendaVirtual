"""
Mercado Pago Checkout Pro (el mismo que usa GMO Perú).

El cliente es llevado a la página de Mercado Pago, donde elige: tarjeta, Yape,
PagoEfectivo o banca por internet / agentes (BCP, BBVA, Interbank...).

Seguridad: nunca se confía en los parámetros de la URL de retorno. El estado del pago
siempre se consulta a la API de Mercado Pago (GET /v1/payments/{id}) y se verifica que
corresponda al pedido (external_reference) y al monto.

Documentación: https://www.mercadopago.com.pe/developers/es/docs/checkout-pro
"""
import hashlib
import hmac
import logging
from decimal import Decimal

import requests
from django.conf import settings
from django.urls import reverse

logger = logging.getLogger(__name__)

API_URL = "https://api.mercadopago.com"

NOMBRES_METODO = {
    "yape": "Yape",
    "pagoefectivo_atm": "PagoEfectivo",
    "bank_transfer": "Banca por internet",
    "ticket": "Agente / efectivo",
    "credit_card": "Tarjeta de crédito",
    "debit_card": "Tarjeta de débito",
    "prepaid_card": "Tarjeta prepago",
    "account_money": "Saldo Mercado Pago",
}


def configurado():
    return bool(settings.MERCADOPAGO_ACCESS_TOKEN)


def _headers():
    return {"Authorization": f"Bearer {settings.MERCADOPAGO_ACCESS_TOKEN}", "Content-Type": "application/json"}


def _url(path):
    return f"{settings.SITE_URL}{path}"


def crear_preferencia(pedido):
    """Crea la preferencia de pago y devuelve la URL de Mercado Pago (o "" si falla)."""
    retorno = _url(reverse("mp_retorno", args=[pedido.codigo]))
    items = [{
        "id": item.producto_cod or str(item.pk),
        "title": (item.producto_descripcion + (f" + lunas {item.luna_nombre}" if item.luna_nombre else ""))[:250],
        "quantity": item.cantidad,
        "unit_price": float(item.precio_unitario),
        "currency_id": "PEN",
    } for item in pedido.items.all()]
    if pedido.costo_envio:
        items.append({"id": "envio", "title": "Envío a domicilio", "quantity": 1,
                      "unit_price": float(pedido.costo_envio), "currency_id": "PEN"})

    cuerpo = {
        "items": items,
        "payer": {"name": pedido.nombres, "surname": pedido.apellidos, "email": pedido.email},
        "external_reference": pedido.numero,
        "statement_descriptor": "OPTICA IC",
        "back_urls": {"success": retorno, "pending": retorno, "failure": retorno},
        "auto_return": "approved",
        "notification_url": _url(reverse("mp_webhook")),
        "metadata": {"pedido": pedido.numero},
    }
    try:
        resp = requests.post(f"{API_URL}/checkout/preferences", json=cuerpo, headers=_headers(), timeout=20)
        datos = resp.json()
    except (requests.RequestException, ValueError):
        logger.exception("No se pudo crear la preferencia MP (pedido %s)", pedido.numero)
        return ""
    if resp.status_code in (200, 201) and datos.get("init_point"):
        return datos["init_point"]
    logger.warning("Preferencia MP rechazada (pedido %s): %s", pedido.numero, datos)
    return ""


def consultar_pago(payment_id):
    """Lee el pago desde la API de Mercado Pago. Devuelve dict o None."""
    if not str(payment_id).isdigit():
        return None
    try:
        resp = requests.get(f"{API_URL}/v1/payments/{payment_id}", headers=_headers(), timeout=20)
        if resp.status_code == 200:
            return resp.json()
    except (requests.RequestException, ValueError):
        logger.exception("No se pudo consultar el pago MP %s", payment_id)
    return None


def aplicar_pago(pedido, pago):
    """
    Actualiza el pedido según el pago consultado a la API. Devuelve el nuevo estado.
    Solo acepta pagos cuyo external_reference y monto coinciden con el pedido.
    """
    if pago.get("external_reference") != pedido.numero:
        logger.warning("Pago MP %s no corresponde al pedido %s", pago.get("id"), pedido.numero)
        return pedido.estado
    if pedido.estado == "pagado":
        return pedido.estado

    from django.utils import timezone

    estado_mp = pago.get("status")
    monto = Decimal(str(pago.get("transaction_amount") or 0))
    metodo = NOMBRES_METODO.get(pago.get("payment_method_id")) or NOMBRES_METODO.get(pago.get("payment_type_id")) \
        or pago.get("payment_method_id") or ""

    pedido.pasarela = "mercadopago"
    pedido.cargo_id = str(pago.get("id", ""))
    pedido.tarjeta = metodo[:60]
    pedido.respuesta_pasarela = {k: pago.get(k) for k in (
        "id", "status", "status_detail", "payment_method_id", "payment_type_id",
        "transaction_amount", "currency_id", "date_approved", "external_reference")}

    if estado_mp == "approved":
        if monto < pedido.total:
            logger.error("Monto MP menor al pedido %s: %s < %s", pedido.numero, monto, pedido.total)
            pedido.mensaje_error = "Monto pagado no coincide con el pedido. Revisar."
            pedido.save()
            return pedido.estado
        pedido.estado = "pagado"
        pedido.pagado_en = timezone.now()
        pedido.mensaje_error = ""
        from .notificaciones import pedido_pagado
        pedido_pagado(pedido)
    elif estado_mp in ("pending", "in_process", "authorized"):
        pedido.estado = "procesando"
        pedido.mensaje_error = ""
    elif estado_mp in ("rejected", "cancelled", "refunded", "charged_back"):
        pedido.estado = "fallido"
        pedido.mensaje_error = f"Mercado Pago: {pago.get('status_detail') or estado_mp}"[:255]
    pedido.save()
    return pedido.estado


def firma_valida(request, data_id):
    """Valida la cabecera x-signature del webhook (si se configuró MERCADOPAGO_WEBHOOK_SECRET)."""
    secreto = settings.MERCADOPAGO_WEBHOOK_SECRET
    if not secreto:
        return True   # sin secreto igual es seguro: el estado se consulta siempre a la API
    cabecera = request.headers.get("x-signature", "")
    partes = dict(p.strip().split("=", 1) for p in cabecera.split(",") if "=" in p)
    ts, v1 = partes.get("ts"), partes.get("v1")
    if not ts or not v1:
        return False
    manifiesto = ""
    if data_id:
        manifiesto += f"id:{str(data_id).lower()};"
    if request.headers.get("x-request-id"):
        manifiesto += f"request-id:{request.headers['x-request-id']};"
    manifiesto += f"ts:{ts};"
    esperado = hmac.new(secreto.encode(), manifiesto.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(esperado, v1)
