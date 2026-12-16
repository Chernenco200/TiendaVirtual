"""
Integración con la pasarela Culqi (Perú, soles).

Flujo (igual de seguro que GMO / Stripe):
 1. El navegador abre el formulario de Culqi (Checkout v4). Los datos de la tarjeta van
    directo a Culqi, nunca pasan por nuestro servidor.
 2. Culqi devuelve un token (tkn_...).
 3. Nuestro servidor crea el cargo con la LLAVE SECRETA y el monto leído de la BD.
 4. Si el banco pide 3D Secure, Culqi responde action_code=REVIEW; el navegador hace la
    autenticación 3DS y se vuelve a llamar al cargo con los parámetros 3DS.

Documentación: https://docs.culqi.com
"""
import logging

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

API_URL = "https://api.culqi.com/v2"


class ResultadoCargo:
    APROBADO = "aprobado"
    REQUIERE_3DS = "requiere_3ds"
    RECHAZADO = "rechazado"

    def __init__(self, estado, datos=None, mensaje=""):
        self.estado = estado
        self.datos = datos or {}
        self.mensaje = mensaje


def culqi_configurado():
    return bool(settings.CULQI_PUBLIC_KEY and settings.CULQI_SECRET_KEY)


def crear_orden_culqi(pedido):
    """
    Crea una "orden" en Culqi. El Checkout v4 la necesita para mostrar Yape.
    Devuelve (id, motivo): el id (ord_...) o "" si falla (en ese caso solo se ofrece tarjeta) y el motivo del fallo.
    """
    import time
    cuerpo = {
        "amount": pedido.total_centimos,
        "currency_code": pedido.moneda,
        "description": f"Pedido {pedido.numero} - Óptica IC"[:80],
        "order_number": f"{pedido.numero}-{int(time.time())}",
        "client_details": {
            "first_name": pedido.nombres[:50],
            "last_name": pedido.apellidos[:50],
            "email": pedido.email,
            "phone_number": pedido.telefono[:15],
        },
        "expiration_date": int(time.time()) + 24 * 3600,
        "confirm": False,
    }
    try:
        resp = requests.post(f"{API_URL}/orders", json=cuerpo, timeout=20,
                             headers={"Authorization": f"Bearer {settings.CULQI_SECRET_KEY}"})
        datos = resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.exception("No se pudo crear la orden Culqi (pedido %s)", pedido.numero)
        return "", f"sin respuesta de Culqi ({type(exc).__name__})"
    if resp.status_code in (200, 201) and datos.get("id"):
        return datos["id"], ""
    motivo = datos.get("merchant_message") or datos.get("user_message") or f"HTTP {resp.status_code}"
    logger.warning("Orden Culqi rechazada (pedido %s): %s", pedido.numero, motivo)
    return "", f"Culqi rechazó la orden: {motivo}"


def _tarjeta_desde_cargo(datos):
    fuente = datos.get("source") or {}
    if str(fuente.get("id", "")).startswith("ype_") or fuente.get("type") == "yape":
        return "Yape"
    marca = ((fuente.get("iin") or {}).get("card_brand")) or ""
    numero = fuente.get("card_number") or ""
    ultimos = numero[-4:] if numero else ""
    return f"{marca} ****{ultimos}".strip() if ultimos else marca


def crear_cargo(pedido, token_id, device_id="", parametros_3ds=None):
    """Crea el cargo en Culqi. El monto SIEMPRE sale del pedido guardado en la BD."""
    cuerpo = {
        "amount": pedido.total_centimos,
        "currency_code": pedido.moneda,
        "email": pedido.email,
        "source_id": token_id,
        "description": f"Pedido {pedido.numero} - Óptica IC"[:80],
        "capture": True,
        "metadata": {"pedido": pedido.numero},
        "antifraud_details": {
            "first_name": pedido.nombres[:50],
            "last_name": pedido.apellidos[:50],
            "phone_number": pedido.telefono[:15],
            "address": (pedido.direccion or "Recojo en tienda")[:100],
            "address_city": (pedido.distrito or pedido.provincia or "Lima")[:30],
            "country_code": "PE",
        },
    }
    if device_id:
        cuerpo["antifraud_details"]["device_finger_print_id"] = device_id
    if parametros_3ds:
        cuerpo["authentication_3DS"] = parametros_3ds

    try:
        resp = requests.post(
            f"{API_URL}/charges",
            json=cuerpo,
            headers={
                "Authorization": f"Bearer {settings.CULQI_SECRET_KEY}",
                "Content-Type": "application/json",
            },
            timeout=45,
        )
        datos = resp.json()
    except (requests.RequestException, ValueError):
        logger.exception("Error de conexión con Culqi (pedido %s)", pedido.numero)
        return ResultadoCargo(ResultadoCargo.RECHAZADO, mensaje="No pudimos conectar con la pasarela de pago. Intenta nuevamente.")

    if resp.status_code == 201 and datos.get("object") == "charge":
        datos["_tarjeta"] = _tarjeta_desde_cargo(datos)
        return ResultadoCargo(ResultadoCargo.APROBADO, datos)

    if resp.status_code == 200 and datos.get("action_code") == "REVIEW":
        return ResultadoCargo(ResultadoCargo.REQUIERE_3DS, datos)

    mensaje = datos.get("user_message") or datos.get("merchant_message") or "El pago fue rechazado."
    logger.warning("Cargo rechazado (pedido %s): %s", pedido.numero, datos.get("merchant_message"))
    return ResultadoCargo(ResultadoCargo.RECHAZADO, datos, mensaje)
