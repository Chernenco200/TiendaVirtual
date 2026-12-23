from django import template

register = template.Library()

@register.simple_tag
def my_url(value, field_nombre, urlencode=None):
    url = '?{}={}'.format(field_nombre, value)
    if urlencode:
        querystring = urlencode.split('&')
        filtered_querystring = filter(lambda p: p.split('=')[0] != field_nombre, querystring)
        encoded_querystring = '&'.join(filtered_querystring)
        url = '{}&{}'.format(url, encoded_querystring)
    return url


# Textos legibles para títulos SEO: "Tommy-Hilfiger" -> "Tommy Hilfiger",
# "Miopia-e-Hipermetropia" -> "miopía e hipermetropía"
_TEXTOS_SEO = {
    "Ray-Ban": "Ray-Ban",
    "Nino": "niños",
    "Miopia-e-Hipermetropia": "miopía e hipermetropía",
    "Cosmetico": "cosmético",
}


@register.filter
def texto_seo(value):
    if not value:
        return ""
    value = str(value)
    return _TEXTOS_SEO.get(value, value.replace("-", " "))


# Encuadre uniforme de las fotos de monturas. Cloudinary quita el margen sobrante,
# centra la montura y la lleva al mismo tamaño, sin modificar la foto original.
# Valor: (ancho y alto de la montura, ancho y alto de la foto final). La ficha lleva margen.
_ENCUADRES = {
    "tarjeta": (640, 480, 640, 480),
    "ficha": (1100, 800, 1200, 900),
    "mini": (240, 180, 240, 180),
}


@register.filter
def foto_montura(url, encuadre="tarjeta"):
    """{{ producto.imagenF.url|foto_montura:"ficha" }}. Si la foto no está en Cloudinary, no la cambia."""
    url = str(url or "")
    marca = "/image/upload/"
    if "res.cloudinary.com/" not in url or marca not in url:
        return url
    ancho, alto, ancho_final, alto_final = _ENCUADRES[encuadre]
    base, resto = url.split(marca, 1)
    # e_trim:10 se probó con las fotos reales: con 15 o más corta monturas claras.
    pasos = f"e_trim:10/c_pad,w_{ancho},h_{alto},b_white"
    if (ancho, alto) != (ancho_final, alto_final):
        pasos += f"/c_lpad,w_{ancho_final},h_{alto_final},b_white"
    pasos += "/f_auto,q_auto"
    return f"{base}{marca}{pasos}/{resto}"


def foto_anuncio(url):
    """Foto cuadrada de 1000x1000 en JPG para el catálogo de anuncios (Meta pide al menos 500x500
    y muchas fotos miden 500x250). Las comas van como %2C: en el catálogo separan una foto de otra."""
    url = str(url or "").replace("http://", "https://", 1)
    marca = "/image/upload/"
    if "res.cloudinary.com/" not in url or marca not in url:
        return url
    base, resto = url.split(marca, 1)
    pasos = "e_trim:10/c_pad,w_900,h_900,b_white/c_lpad,w_1000,h_1000,b_white/f_jpg,q_auto:good"
    return f"{base}{marca}{pasos}/{resto}".replace(",", "%2C")


@register.simple_tag(takes_context=True)
def medicion_eventos(context):
    """Eventos de esta página más los que quedaron pendientes en la sesión (agregar al carrito)."""
    from store.medicion import SESSION_EVENTOS
    eventos = []
    request = context.get("request")
    if request is not None and hasattr(request, "session") and SESSION_EVENTOS in request.session:
        eventos += request.session.pop(SESSION_EVENTOS)
    if context.get("medicion_evento"):
        eventos.append(context["medicion_evento"])
    return eventos
