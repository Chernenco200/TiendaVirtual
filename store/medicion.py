"""
Medición de la tienda: Meta Pixel, Google Analytics 4, Google Ads y TikTok Pixel.

 * Los identificadores se configuran en Heroku (ver settings.py). Vacío = no se carga nada.
 * Nada se carga ni se envía si la persona no eligió "Aceptar todas" en el aviso de cookies.
 * Las vistas arman cada evento aquí; static/js/medicion.js lo envía a cada plataforma.
 * La compra también se envía a Meta desde el servidor (API de conversiones) con el mismo
   event_id (número de pedido), así Meta cuenta una sola venta.

IMPORTANTE: la receta, la medida y las lunas elegidas NUNCA van en los eventos (son datos de salud, Ley 29733).
"""
import hashlib
import ipaddress
import logging
import re
import time

import requests
from django.conf import settings
from django.db import transaction

logger = logging.getLogger(__name__)

COOKIE_PERMISO = "ic_cookies"      # la escribe el aviso de cookies (main.html): "todas" o "necesarias"
SESSION_EVENTOS = "medicion_eventos"
ESTADOS_PAGADOS = ("pagado", "en_preparacion", "enviado", "entregado")


# ---------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------
def _valido(valor, patron):
    """Quita espacios y descarta lo que no tenga el formato esperado (por ejemplo, una llave mal pegada)."""
    valor = (valor or "").strip()
    return valor if re.fullmatch(patron, valor) else ""


def configuracion():
    """Identificadores públicos que usa el navegador. {} si no hay ninguno configurado."""
    ads = (settings.GOOGLE_ADS_ID or "").strip()
    if ads.isdigit():
        ads = f"AW-{ads}"
    # Google muestra "AW-123/AbC": sirve pegar todo o solo lo que va después de la barra
    etiqueta = (settings.GOOGLE_ADS_COMPRA_LABEL or "").strip().split("/")[-1]
    datos = {
        "meta": _valido(settings.META_PIXEL_ID, r"\d+"),
        "ga4": _valido(settings.GA4_ID, r"G-[A-Z0-9]+"),
        "ads": _valido(ads, r"AW-\d+"),
        "ads_compra": _valido(etiqueta, r"[\w-]+"),
        "tiktok": _valido(settings.TIKTOK_PIXEL_ID, r"[A-Z0-9]+"),
    }
    return datos if any(datos[k] for k in ("meta", "ga4", "ads", "tiktok")) else {}


def _acepto_cookies(request):
    return request.COOKIES.get(COOKIE_PERMISO) == "todas"


# ---------------------------------------------------------------------
# Eventos del navegador
# ---------------------------------------------------------------------
def _item(cod, nombre, precio, cantidad=1, marca=""):
    return {"id": (cod or "").strip(), "nombre": nombre or "", "marca": marca or "",
            "precio": float(precio), "cantidad": cantidad}


def ver_producto(producto):
    if producto.precio_venta is None:
        return None
    return {"evento": "ver_producto", "valor": float(producto.precio_venta),
            "items": [_item(producto.cod, producto.descripcion, producto.precio_venta, marca=producto.marca)]}


def agregar_al_carrito(request, producto, cantidad, precio_lunas):
    """Se guarda en la sesión: después de agregar se redirige, y el evento sale en la página siguiente."""
    if not configuracion():
        return
    precio = producto.precio_venta + precio_lunas
    pendientes = request.session.get(SESSION_EVENTOS, [])
    pendientes.append({
        "evento": "agregar_carrito", "valor": float(precio * cantidad),
        "items": [_item(producto.cod, producto.descripcion, precio, cantidad, producto.marca)]})
    request.session[SESSION_EVENTOS] = pendientes[-5:]


def iniciar_checkout(items, subtotal):
    return {"evento": "iniciar_checkout", "valor": float(subtotal),
            "items": [_item(i["producto"].cod, i["producto"].descripcion, i["precio_unitario"], i["cantidad"],
                            i["producto"].marca) for i in items]}


def _items_pedido(pedido):
    return [_item(i.producto_cod, i.producto_descripcion, i.precio_unitario, i.cantidad) for i in pedido.items.all()]


def datos_de_pago(pedido):
    return {"evento": "datos_pago", "valor": float(pedido.total), "items": _items_pedido(pedido)}


def compra(pedido):
    """Evento de compra para la página de confirmación. Solo la primera vez: después devuelve None."""
    if not configuracion() or pedido.estado not in ESTADOS_PAGADOS:
        return None
    primera_vez = type(pedido).objects.filter(pk=pedido.pk, compra_medida=False).update(compra_medida=True)
    if not primera_vez:
        return None
    return {"evento": "compra", "valor": float(pedido.total), "envio": float(pedido.costo_envio),
            "pedido": pedido.numero, "items": _items_pedido(pedido)}


# ---------------------------------------------------------------------
# API de conversiones de Meta (servidor)
# ---------------------------------------------------------------------
def _hash(texto):
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _celular(telefono):
    """Solo dígitos, sin ceros iniciales y con código de país (51 si es un número peruano)."""
    numero = re.sub(r"\D", "", telefono or "").lstrip("0")
    if not numero:
        return ""
    return numero if len(numero) > 9 else f"51{numero}"


def _ip(request):
    """IP del cliente. La web pasa por Cloudflare y Heroku, que la informan en estas cabeceras."""
    candidatas = [request.META.get("HTTP_CF_CONNECTING_IP", ""),
                  request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0],
                  request.META.get("REMOTE_ADDR", "")]
    for ip in candidatas:
        try:
            return str(ipaddress.ip_address(ip.strip()))
        except ValueError:
            continue
    return ""


def compra_meta_servidor(request, pedido):
    """Llamar cuando el pedido pasa a 'pagado'. Se envía cuando el pago ya quedó guardado en la BD."""
    pixel = configuracion().get("meta")
    if not pixel or not settings.META_CAPI_TOKEN:
        return
    if not _acepto_cookies(request):
        pedido.__class__.objects.filter(pk=pedido.pk).update(
            resultado_medicion="Meta: no se envió, el cliente no aceptó las cookies")
        return
    usuario = {
        "em": [_hash(pedido.email.strip().lower())],
        "ph": [_hash(_celular(pedido.telefono))] if _celular(pedido.telefono) else None,
        "client_ip_address": _ip(request),
        "client_user_agent": request.META.get("HTTP_USER_AGENT", ""),
        "fbp": request.COOKIES.get("_fbp"),
        "fbc": request.COOKIES.get("_fbc"),
    }
    usuario = {k: v for k, v in usuario.items() if v}
    transaction.on_commit(lambda: _enviar_compra_meta(pixel, pedido, usuario))


def _enviar_compra_meta(pixel, pedido, usuario):
    """Nunca lanza errores: el pago ya está cobrado y la confirmación no debe fallar por la medición."""
    try:
        resultado = _post_meta(pixel, pedido, usuario)
    except Exception as exc:   # noqa: BLE001
        logger.warning("No se envió a Meta la compra %s (%s)", pedido.numero, type(exc).__name__)
        resultado = f"Meta: ERROR {type(exc).__name__}"
    try:
        type(pedido).objects.filter(pk=pedido.pk).update(resultado_medicion=resultado[:255])
    except Exception:   # noqa: BLE001
        logger.exception("No se pudo guardar el resultado de medición del pedido %s", pedido.numero)


def _post_meta(pixel, pedido, usuario):
    items = _items_pedido(pedido)
    productos = [i for i in items if i["id"] and i["id"] != "LUNAS"]   # "LUNAS" no está en el catálogo
    datos = {
        "currency": pedido.moneda,
        "value": float(pedido.total),
        "order_id": pedido.numero,
        "num_items": sum(i["cantidad"] for i in items),
    }
    if productos:
        datos["content_type"] = "product"
        datos["content_ids"] = [i["id"] for i in productos]
        datos["contents"] = [{"id": i["id"], "quantity": i["cantidad"], "item_price": i["precio"]} for i in productos]
    cuerpo = {
        "data": [{
            "event_name": "Purchase",
            "event_time": int(time.time()),
            "event_id": pedido.numero,          # el mismo que usa el píxel en el navegador
            "action_source": "website",
            "event_source_url": f"{settings.SITE_URL}/pedido/",
            "user_data": usuario,
            "custom_data": datos,
        }],
        "access_token": settings.META_CAPI_TOKEN,   # en el cuerpo, no en la URL: así no aparece en los logs
    }
    if settings.META_TEST_EVENT_CODE:
        cuerpo["test_event_code"] = settings.META_TEST_EVENT_CODE.strip()
    resp = requests.post(f"https://graph.facebook.com/{settings.META_API_VERSION}/{pixel}/events",
                         json=cuerpo, timeout=(3, 5))
    if resp.status_code == 200:
        logger.info("Compra %s enviada a Meta", pedido.numero)
        return "Meta: compra enviada"
    try:
        motivo = resp.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        motivo = ""
    motivo = motivo.replace(settings.META_CAPI_TOKEN, "***")
    logger.warning("Meta rechazó la compra %s (HTTP %s): %s", pedido.numero, resp.status_code, motivo)
    return f"Meta: ERROR HTTP {resp.status_code} {motivo}"
