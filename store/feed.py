"""
Catálogo de productos para anuncios (Meta, Google, TikTok): /feed/productos.csv

Solo productos activos, con stock y con foto. La columna "id" es el código del producto, el mismo
que envían los eventos de medición, para que los anuncios reconozcan qué montura vio cada persona.
"""
import csv

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_safe

from .models import Producto
from .templatetags.myapp_extras import foto_anuncio

COLUMNAS = ["id", "title", "description", "availability", "condition", "price", "sale_price", "link",
            "image_link", "additional_image_link", "brand", "google_product_category"]

# Números de la taxonomía de productos de Google
CATEGORIAS = {
    "Monturas oftálmicas": "524",    # Vision Care > Eyeglasses
    "Monturas Solares": "178",       # Clothing Accessories > Sunglasses
    "Lentes de Contacto": "2923",    # Vision Care > Contact Lenses
    "Líquidos": "3011",              # Vision Care > Contact Lens Care
    "Accesorios": "2521",            # Vision Care > Eyewear Accessories
}
TIPOS = {
    "Monturas oftálmicas": "Montura oftálmica", "Monturas Solares": "Lentes de sol",
    "Lentes de Contacto": "Lentes de contacto", "Líquidos": "Líquido para lentes", "Accesorios": "Accesorio",
}


def _marca(p):
    if not p.marca or p.marca == "Otros":
        return ""
    return p.get_marca_display().replace("OaKley", "Oakley").replace("Tommy-Hilfiger", "Tommy Hilfiger")


def _descripcion(p):
    partes = [f"{TIPOS.get(p.tipo, 'Producto')} {_marca(p)}".strip()]
    for etiqueta, valor in (("material", p.material), ("forma", p.forma), ("color", p.color)):
        if valor and valor != "Otros":
            partes.append(f"{etiqueta} {valor.replace('-', ' ').lower()}")
    if p.talla_luna and p.puente and p.largo:
        partes.append(f"medidas {p.talla_luna}-{p.puente}-{p.largo} mm")
    return f"{', '.join(partes)}. {p.descripcion}. Disponible en Óptica IC, Lima."


def _precio(valor):
    return f"{valor:.2f} PEN"


def _fila(p):
    rebajado = p.precio_anterior is not None and p.precio_anterior > p.precio_venta
    return [
        p.cod.strip(), p.descripcion, _descripcion(p), "in stock", "new",
        _precio(p.precio_anterior if rebajado else p.precio_venta),
        _precio(p.precio_venta) if rebajado else "",
        f"{settings.SITE_URL}{p.get_absolute_url()}",
        foto_anuncio(p.imagenF.url),
        ",".join(foto_anuncio(i.url) for i in (p.imagenD, p.imagenL) if i),
        _marca(p) or "Genérico",
        CATEGORIAS.get(p.tipo, ""),
    ]


@require_safe
@cache_control(public=True, max_age=900)
def feed_productos(request):
    productos = (Producto.objects.filter(activo=True, stock__gte=1, precio_venta__gt=0)
                 .exclude(imagenF__isnull=True).exclude(imagenF="")
                 .exclude(slug__isnull=True).exclude(slug="")
                 .exclude(descripcion__isnull=True).exclude(descripcion="")
                 .order_by("pk"))
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8")
    respuesta["Content-Disposition"] = 'inline; filename="productos.csv"'
    respuesta["X-Robots-Tag"] = "noindex"
    tabla = csv.writer(respuesta)
    tabla.writerow(COLUMNAS)
    tabla.writerows(_fila(p) for p in productos)
    return respuesta
