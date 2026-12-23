from django.conf import settings


def seo(request):
    """Datos para las etiquetas SEO de main.html."""
    site_url = settings.SITE_URL
    pagina = request.GET.get("page")
    canonical = f"{site_url}{request.path}"
    if pagina and pagina != "1":
        canonical += f"?page={pagina}"
    return {
        "SITE_URL": site_url,
        "SITE_NAME": "Óptica IC",
        "canonical_url": canonical,
    }


def carrito(request):
    """Cantidad de productos en el carrito, para el ícono del menú."""
    lineas = request.session.get("carrito") or [] if hasattr(request, "session") else []
    return {"carrito_cantidad": sum(l.get("cantidad", 0) for l in lineas)}


def empresa(request):
    """Datos de la empresa y redes sociales para el pie de página y las páginas legales."""
    from django.conf import settings as s
    return {
        "EMPRESA": {
            "nombre": s.EMPRESA_NOMBRE_COMERCIAL,
            "razon_social": s.EMPRESA_RAZON_SOCIAL,
            "ruc": s.EMPRESA_RUC,
            "direccion": s.EMPRESA_DIRECCION,
            "email": s.EMPRESA_EMAIL,
            "telefono": s.EMPRESA_TELEFONO,
            "whatsapp": s.WHATSAPP_TIENDA,
        },
        # (nombre, url, ícono) - solo las que tienen dirección
        "REDES": [r for r in (
            ("Facebook", s.REDES_FACEBOOK, "facebook"),
            ("Instagram", s.REDES_INSTAGRAM, "instagram"),
            ("TikTok", s.REDES_TIKTOK, "tiktok"),
            ("WhatsApp", f"https://wa.me/{s.WHATSAPP_TIENDA}", "whatsapp"),
            ("Google Maps", "https://goo.gl/maps/pcW9JhXcpZapwYHT7", "mapa"),
        ) if r[1]],
    }


def medicion(request):
    """Identificadores de Meta, Google y TikTok ({} = medición apagada)."""
    from .medicion import configuracion
    return {"MEDICION": configuracion()}
