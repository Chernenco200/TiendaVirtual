from django.http import Http404
from django.utils import timezone
from django.utils.text import slugify

from django.db.models import Count, F, Q

from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
import json
import datetime 
from django.core.paginator import Paginator
from .models import * 
from . import medicion
from .utils import cookieCart, cartData
from tiendaweb.cotizador import datos_para_ficha

from .filters import ProductoFilter, ProductoFilter2 



from django.http import HttpResponse 
from django.views.decorators.csrf import csrf_exempt
import os
import requests


# ---------- HOME ----------
from django.urls import reverse as _reverse

TIPOS_MONTURA = ["Monturas oftálmicas", "Monturas Solares"]

# (valor guardado en la BD, slug de la URL, nombre que se muestra)
MARCAS_HOME = [
    ("Nike", "nike", "Nike"),
    ("Lacoste", "lacoste", "Lacoste"),
    ("Skechers", "skechers", "Skechers"),
    ("Tommy-Hilfiger", "tommy-hilfiger", "Tommy Hilfiger"),
    ("Guess", "guess", "Guess"),
    ("Nano", "nano", "Nano Vista"),
    ("Razza", "razza", "Razza"),
]
MARCAS_HOME_OTRAS = [
    ("Ray-Ban", "ray-ban", "Ray-Ban"),
    ("OaKley", "oakley", "Oakley"),
    ("Arnette", "arnette", "Arnette"),
]


from django.core.paginator import EmptyPage, PageNotAnInteger


def pagina_o_404(paginator, pagina):
    """Si piden una página que ya no existe (por ejemplo ?page=22), responde 404."""
    try:
        return paginator.page(pagina or 1)
    except (EmptyPage, PageNotAnInteger):
        raise Http404("Página no encontrada")


def con_foto(qs):
    """Solo productos que ya tienen foto principal (imagenF) cargada en facturación."""
    return qs.exclude(imagenF__isnull=True).exclude(imagenF="")


def _monturas_disponibles():
    return con_foto(Producto.objects.filter(activo=True, stock__gte=1, tipo__in=TIPOS_MONTURA))


def _marcas_con_conteo(lista):
    """Cuántos modelos disponibles tiene cada marca y a qué catálogo enlazar."""
    base = _monturas_disponibles()
    def conteo(tipo):
        filas = base.filter(tipo=tipo).values_list("marca").annotate(n=Count("id"))
        return {(marca or "").lower(): n for marca, n in filas}
    oft, sol = conteo("Monturas oftálmicas"), conteo("Monturas Solares")
    marcas = []
    for valor, slug, nombre in lista:
        n_oft, n_sol = oft.get(valor.lower(), 0), sol.get(valor.lower(), 0)
        if n_oft:
            url = _reverse("lentes_marca", args=[slug])
        elif n_sol:
            url = _reverse("gafas_marca", args=[slug])
        else:
            url = None
        marcas.append({"nombre": nombre, "url": url, "n": n_oft + n_sol})
    return marcas


def _mayores_descuentos(n=4):
    """Los n productos (con foto y stock) con mayor % de descuento."""
    qs = con_foto(Producto.objects.filter(activo=True, stock__gte=1)
                  .filter(precio_anterior__gt=0)
                  .filter(precio_anterior__gt=F("precio_venta")))
    productos = list(qs)
    productos.sort(key=lambda p: (p.precio_venta / p.precio_anterior, -p.pk))
    return productos[:n]


# Logos de la portada: (valor en la BD, slug de la URL, nombre, archivo del logo en static/)
# Para agregar un logo nuevo (por ejemplo Lacoste), guarda la imagen en
# static/images/marcas/lacoste.png y aparecerá sola en lugar del nombre en texto.
MARCAS_PORTADA = [
    ("Nike", "nike", "Nike", "images/tb5.jpg"),
    ("Lacoste", "lacoste", "Lacoste", "images/marcas/lacoste.png"),
    ("Skechers", "skechers", "Skechers", "images/marcas/skechers.png"),
    ("Tommy-Hilfiger", "tommy-hilfiger", "Tommy Hilfiger", "images/tb4.jpg"),
    ("Guess", "guess", "Guess", "images/tb3.jpg"),
    ("Nano", "nano", "Nano Vista", "images/tb6.jpg"),
    ("Ray-Ban", "ray-ban", "Ray-Ban", "images/tb1.jpg"),
    ("OaKley", "oakley", "Oakley", "images/tb2.jpg"),
    ("Razza", "razza", "Razza", "images/marcas/razza.png"),
]


def _marcas_portada():
    from django.contrib.staticfiles import finders
    conteos = _marcas_con_conteo([(v, s, n) for v, s, n, _logo in MARCAS_PORTADA])
    marcas = []
    for (valor, slug, nombre, logo), info in zip(MARCAS_PORTADA, conteos):
        marcas.append({
            "nombre": nombre,
            "url": info["url"],              # None si la marca aún no tiene productos con foto
            "logo": logo if finders.find(logo) else None,
        })
    return marcas


def _maximo_descuento():
    """El mayor % de descuento entre los productos con foto y stock (0 si no hay ofertas)."""
    top = _mayores_descuentos(1)
    if not top:
        return 0
    p = top[0]
    return int((1 - p.precio_venta / p.precio_anterior) * 100)


# ---------- LIQUIDACIÓN ----------
# Último día de la campaña. Al día siguiente se quitan solos el banner del inicio y los textos
# "fin de año". La página /liquidacion/ no depende de esta fecha: muestra las monturas de la lista de
# store/liquidacion.py que tengan precio_anterior mayor que precio_venta, y se vacía cuando se
# devuelven los precios.
LIQUIDACION_FIN = datetime.date(2026, 12, 31)


def _liquidacion_vigente():
    return timezone.localdate() <= LIQUIDACION_FIN


def _monturas_liquidacion():
    """Monturas de la campaña (con foto, stock y precio rebajado), de mayor a menor % de descuento."""
    productos = [p for p in _monturas_disponibles().filter(precio_anterior__gt=F("precio_venta"))
                 if p.en_liquidacion]
    productos.sort(key=lambda p: (p.precio_venta / p.precio_anterior, -p.pk))
    return productos


def _porcentaje_descuento(producto):
    return int((1 - producto.precio_venta / producto.precio_anterior) * 100)


def liquidacion(request):
    productos = _monturas_liquidacion()
    paginator = Paginator(productos, 24)
    products = pagina_o_404(paginator, request.GET.get("page"))
    return render(request, "store/liquidacion.html", {
        "products": products,
        "paginas": paginator.page_range,
        "pagina_actual": products.number,
        "max_dcto": _porcentaje_descuento(productos[0]) if productos else 0,
        "vigente": _liquidacion_vigente(),
        "liquidacion_fin": LIQUIDACION_FIN,
    })


def home(request):
    # Destacadas: las 4 monturas oftálmicas de mayor precio de cada categoría
    base = _monturas_disponibles().filter(tipo="Monturas oftálmicas")
    destacadas = []
    for valor, slug, titulo in [("Mujer", "mujer", "Mujer"), ("Hombre", "hombre", "Hombre"), ("Nino", "nino", "Niños")]:
        productos = list(base.filter(categoria__iexact=valor).order_by("-precio_venta", "-pk")[:4])
        if productos:
            destacadas.append({
                "titulo": titulo,
                "url": _reverse("lentes_categoria", args=[slug]),
                "productos": productos,
            })

    en_liquidacion = _monturas_liquidacion()
    context = {
        # Monturas rebajadas: enlaces a /liquidacion/ y banner (este solo hasta LIQUIDACION_FIN)
        "liquidacion_total": len(en_liquidacion),
        "liquidacion_max": _porcentaje_descuento(en_liquidacion[0]) if en_liquidacion else 0,
        "liquidacion_vigente": _liquidacion_vigente(),
        "liquidacion_fin": LIQUIDACION_FIN,
        "destacadas": destacadas,
        "descuentos": _mayores_descuentos(4),
        # % de descuento más alto real (redondeado hacia abajo) para el banner de portada
        "max_dcto": _maximo_descuento(),
        "marcas_home": _marcas_con_conteo(MARCAS_HOME),
        "marcas_home_otras": [m for m in _marcas_con_conteo(MARCAS_HOME_OTRAS) if m["url"]],
    }
    return render(request, "store/home.html", context)


def lentes_oftalmicos(request):
    return _render_lentes_oftalmicos(request)


def lentes_de_sol(request):
    return _render_lentes_de_sol(request)


def lentes_de_contacto(request):
    return _render_lentes_de_contacto(request)

def uso_lentes_de_contacto(request,uso_id):
	products = Producto.objects.filter(clase=3).filter(uso_id=uso_id).filter(cantidad__gte=1)
	myFilter = ProductoFilter(request.GET, queryset=products)
	Lproducts=myFilter.qs
	paginator=Paginator(Lproducts,24)
	pagina=request.GET.get("page") or 1
	products=paginator.get_page(pagina)
	pagina_actual=int(pagina)
	paginas=range(1, products.paginator.num_pages + 1)

	
	context = {'products':products, 'paginas':paginas,'pagina_actual': pagina_actual, 'myFilter': myFilter}
	return render(request, 'store/uso_lentes_de_contacto.html', context)


def tipo_lentes_de_contacto(request,tipo_id):
	products = Producto.objects.filter(clase=3).filter(tipo_id=tipo_id).filter(cantidad__gte=1)
	myFilter = ProductoFilter(request.GET, queryset=products)
	Lproducts=myFilter.qs
	paginator=Paginator(Lproducts,24)
	pagina=request.GET.get("page") or 1
	products=paginator.get_page(pagina)
	pagina_actual=int(pagina)
	paginas=range(1, products.paginator.num_pages + 1)

	
	context = {'products':products, 'paginas':paginas,'pagina_actual': pagina_actual, 'myFilter': myFilter}
	return render(request, 'store/tipo_lentes_de_contacto.html', context)


def single(request, id):
    product = get_object_or_404(Producto, id=id)
    context = {'product': product}
    return render(request, 'store/single.html', context)

def legal(request):
	context = {}
	return render(request, 'store/legal.html', context)	



def nosotros(request):
	context = {}
	return render(request, 'store/nosotros.html', context)


def _lunas_para(product):
    """Opciones de lunas. Si la tabla aún no existe (falta 'migrate tiendaweb'), la ficha
    se muestra igual, sin lunas, en vez de dar error 500."""
    from django.db import DatabaseError
    import logging
    try:
        return datos_para_ficha(product)
    except DatabaseError:
        logging.getLogger(__name__).exception(
            "No se pudieron leer las lunas: ¿falta ejecutar 'python manage.py migrate tiendaweb'?")
        return None


#CEO
def producto_detalle(request, slug):
    product = get_object_or_404(
        Producto,
        slug=slug,
        activo=True
    )
    # Mientras no tenga foto en facturación, la ficha "no existe" para la web y para Google
    if not product.imagenF:
        raise Http404("Producto sin foto")

    productos_relacionados = con_foto(Producto.objects.filter(
        tipo=product.tipo,
        activo=True,
        stock__gte=1
    )).exclude(pk=product.pk)[:8]

    lunas = _lunas_para(product)
    context = {
        'product': product,
        'productos_relacionados': productos_relacionados,
        # Opciones de lunas para monturas (se administran en /admin/tiendaweb/tipoluna/)
        'lunas_config': lunas,
        'es_montura': product.tipo in TIPOS_MONTURA,
        'medicion_evento': medicion.ver_producto(product),
    }
    return render(request, 'store/single.html', context)



def _render_lentes_oftalmicos(request, filtros_iniciales=None):
    filtros_iniciales = filtros_iniciales or {}
    categoria = filtros_iniciales.get('categoria', request.GET.get('categoria', '').strip())
    marca = filtros_iniciales.get('marca', request.GET.get('marca', '').strip())
    talla = filtros_iniciales.get('talla', request.GET.get('talla', '').strip())
    forma = filtros_iniciales.get('forma', request.GET.get('forma', '').strip())
    material = filtros_iniciales.get('material', request.GET.get('material', '').strip())
    color = filtros_iniciales.get('color', request.GET.get('color', '').strip())
    precio = filtros_iniciales.get('precio', request.GET.get('precio', '').strip())

    base_products = Producto.objects.filter(
        tipo="Monturas oftálmicas",
        stock__gte=1,
        activo=True,
        imagenF__isnull=False   
    ).exclude(
        imagenF=""
    ).order_by('-precio_venta')

    def aplicar_filtros(qs, exclude_field=None):
        if categoria and exclude_field != 'categoria':
            qs = qs.filter(categoria__iexact=categoria)

        if marca and exclude_field != 'marca':
            qs = qs.filter(marca__iexact=marca)

        if talla and exclude_field != 'talla':
            qs = qs.filter(talla__iexact=talla)

        if forma and exclude_field != 'forma':
            qs = qs.filter(forma__iexact=forma)

        if material and exclude_field != 'material':
            qs = qs.filter(material__iexact=material)

        if color and exclude_field != 'color':
            qs = qs.filter(color__iexact=color)

        if precio and exclude_field != 'precio':
            if precio == '0-100':
                qs = qs.filter(precio_venta__gte=0, precio_venta__lte=100)
            elif precio == '101-200':
                qs = qs.filter(precio_venta__gte=101, precio_venta__lte=200)
            elif precio == '201-300':
                qs = qs.filter(precio_venta__gte=201, precio_venta__lte=300)
            elif precio == '301-500':
                qs = qs.filter(precio_venta__gte=301, precio_venta__lte=500)
            elif precio == '500+':
                qs = qs.filter(precio_venta__gt=500)
        return qs

    def obtener_opciones_campo(nombre_campo):
        qs = aplicar_filtros(base_products, exclude_field=nombre_campo)
        qs = qs.exclude(**{nombre_campo: ""}).filter(**{f"{nombre_campo}__isnull": False})

        opciones = (
            qs.values(nombre_campo)
            .annotate(total=Count('pk'))
            .order_by(nombre_campo)
        )

        return [
            {'valor': item[nombre_campo], 'total': item['total']}
            for item in opciones if item[nombre_campo]
        ]

    def obtener_opciones_precio():
        qs = aplicar_filtros(base_products, exclude_field='precio')

        rangos = [
            {'valor': '0-100', 'label': 'Hasta S/100', 'filtro': Q(precio_venta__gte=0, precio_venta__lte=100)},
            {'valor': '101-200', 'label': 'S/101 a S/200', 'filtro': Q(precio_venta__gte=101, precio_venta__lte=200)},
            {'valor': '201-300', 'label': 'S/201 a S/300', 'filtro': Q(precio_venta__gte=201, precio_venta__lte=300)},
            {'valor': '301-500', 'label': 'S/301 a S/500', 'filtro': Q(precio_venta__gte=301, precio_venta__lte=500)},
            {'valor': '500+', 'label': 'Más de S/500', 'filtro': Q(precio_venta__gt=500)},
        ]

        resultado = []
        for rango in rangos:
            total = qs.filter(rango['filtro']).count()
            if total > 0:
                resultado.append({
                    'valor': rango['valor'],
                    'label': rango['label'],
                    'total': total,
                })
        return resultado

    products_qs = aplicar_filtros(base_products)

    paginator = Paginator(products_qs, 24)
    pagina = request.GET.get("page") or 1
    products = pagina_o_404(paginator, pagina)

    try:
        pagina_actual = int(pagina)
    except ValueError:
        pagina_actual = 1

    paginas = range(1, products.paginator.num_pages + 1)

    marcas_opciones = obtener_opciones_campo('marca')
    categorias_opciones = obtener_opciones_campo('categoria')
    tallas_opciones = obtener_opciones_campo('talla')
    formas_opciones = obtener_opciones_campo('forma')
    materiales_opciones = obtener_opciones_campo('material')
    colores_opciones = obtener_opciones_campo('color')
    precios_opciones = obtener_opciones_precio()

    filtros_activos = []

    if categoria:
        filtros_activos.append({'tipo': 'categoria', 'label': categoria})
    if marca:
        filtros_activos.append({'tipo': 'marca', 'label': marca})
    if talla:
        filtros_activos.append({'tipo': 'talla', 'label': talla})
    if forma:
        filtros_activos.append({'tipo': 'forma', 'label': forma})
    if material:
        filtros_activos.append({'tipo': 'material', 'label': material})
    if color:
        filtros_activos.append({'tipo': 'color', 'label': color})
    if precio:
        mapa_precios = {
            '0-100': 'Hasta S/100',
            '101-200': 'S/101 a S/200',
            '201-300': 'S/201 a S/300',
            '301-500': 'S/301 a S/500',
            '500+': 'Más de S/500',
        }
        filtros_activos.append({'tipo': 'precio', 'label': mapa_precios.get(precio, precio)})

    context = {
        'products': products,
        'paginas': paginas,
        'pagina_actual': pagina_actual,

        'categoria_actual': categoria,
        'marca_actual': marca,
        'talla_actual': talla,
        'forma_actual': forma,
        'material_actual': material,
        'color_actual': color,
        'precio_actual': precio,

        'marcas_opciones': marcas_opciones,
        'categorias_opciones': categorias_opciones,
        'tallas_opciones': tallas_opciones,
        'formas_opciones': formas_opciones,
        'materiales_opciones': materiales_opciones,
        'colores_opciones': colores_opciones,
        'precios_opciones': precios_opciones,

        'filtros_activos': filtros_activos,
    }

    return render(request, 'store/lentes_oftalmicos.html', context)


def lentes_categoria(request, valor):
    mapa_categoria = {
        'hombre': 'Hombre',
        'mujer': 'Mujer',
        'nino': 'Nino',
    }

    categoria_real = mapa_categoria.get(valor.lower())
    if not categoria_real:
        raise Http404("Género no encontrado")

    return _render_lentes_oftalmicos(request, filtros_iniciales={
        'categoria': categoria_real
    })

def lentes_forma(request, valor):
    mapa_forma = {
        'agatado': 'Agatado',
        'almendra': 'Almendra',
        'piloto': 'Piloto',
        'cuadrado': 'Cuadrado',
        'redondo': 'Redondo',
        'exagonal': 'Exagonal',
        'otros': 'Otros',
    }

    forma_real = mapa_forma.get(valor.lower())
    if not forma_real:
        raise Http404("Forma no encontrada")

    return _render_lentes_oftalmicos(request, filtros_iniciales={
        'forma': forma_real
    })    




def lentes_marca(request, valor):
    mapa_marca = {
        'ray-ban': 'Ray-Ban',
        'nike': 'Nike',
        'oakley': 'Oakley',
        'guess': 'Guess',
        'tommy-hilfiger': 'Tommy-Hilfiger',
        'arnette': 'Arnette',
        'nano': 'Nano',
        'razza': 'Razza',
        'lacoste': 'Lacoste',
        'skechers': 'Skechers',
        'otros': 'Otros',
    }

    marca_real = mapa_marca.get(valor.lower())
    if not marca_real:
        raise Http404("Marca no encontrada")

    return _render_lentes_oftalmicos(request, filtros_iniciales={
        'marca': marca_real
    })

def lentes_talla(request, valor):
    mapa_talla = {
        'grande': 'Grande',
        'mediana': 'Mediana',
        'chica': 'Chica',
    }

    talla_real = mapa_talla.get(valor.lower())
    if not talla_real:
        raise Http404("Talla no encontrada")

    return _render_lentes_oftalmicos(request, filtros_iniciales={
        'talla': talla_real
    })






#................GAFAS.................

def _render_lentes_de_sol(request, filtros_iniciales=None):
    filtros_iniciales = filtros_iniciales or {}
    categoria = filtros_iniciales.get('categoria', request.GET.get('categoria', '').strip())
    marca = filtros_iniciales.get('marca', request.GET.get('marca', '').strip())
    talla = filtros_iniciales.get('talla', request.GET.get('talla', '').strip())
    forma = filtros_iniciales.get('forma', request.GET.get('forma', '').strip())
    material = filtros_iniciales.get('material', request.GET.get('material', '').strip())
    color = filtros_iniciales.get('color', request.GET.get('color', '').strip())
    precio = filtros_iniciales.get('precio', request.GET.get('precio', '').strip())

    base_products = con_foto(Producto.objects.filter(
        tipo="Monturas Solares",
        stock__gte=1,
        activo=True
    )).order_by('-precio_venta')

    def aplicar_filtros(qs, exclude_field=None):
        if categoria and exclude_field != 'categoria':
            qs = qs.filter(categoria__iexact=categoria)

        if marca and exclude_field != 'marca':
            qs = qs.filter(marca__iexact=marca)

        if talla and exclude_field != 'talla':
            qs = qs.filter(talla__iexact=talla)

        if forma and exclude_field != 'forma':
            qs = qs.filter(forma__iexact=forma)

        if material and exclude_field != 'material':
            qs = qs.filter(material__iexact=material)

        if color and exclude_field != 'color':
            qs = qs.filter(color__iexact=color)

        if precio and exclude_field != 'precio':
            if precio == '0-100':
                qs = qs.filter(precio_venta__gte=0, precio_venta__lte=100)
            elif precio == '101-200':
                qs = qs.filter(precio_venta__gte=101, precio_venta__lte=200)
            elif precio == '201-300':
                qs = qs.filter(precio_venta__gte=201, precio_venta__lte=300)
            elif precio == '301-500':
                qs = qs.filter(precio_venta__gte=301, precio_venta__lte=500)
            elif precio == '500+':
                qs = qs.filter(precio_venta__gt=500)
        return qs

    def obtener_opciones_campo(nombre_campo):
        qs = aplicar_filtros(base_products, exclude_field=nombre_campo)
        qs = qs.exclude(**{nombre_campo: ""}).filter(**{f"{nombre_campo}__isnull": False})

        opciones = (
            qs.values(nombre_campo)
            .annotate(total=Count('pk'))
            .order_by(nombre_campo)
        )

        return [
            {'valor': item[nombre_campo], 'total': item['total']}
            for item in opciones if item[nombre_campo]
        ]

    def obtener_opciones_precio():
        qs = aplicar_filtros(base_products, exclude_field='precio')

        rangos = [
            {'valor': '0-100', 'label': 'Hasta S/100', 'filtro': Q(precio_venta__gte=0, precio_venta__lte=100)},
            {'valor': '101-200', 'label': 'S/101 a S/200', 'filtro': Q(precio_venta__gte=101, precio_venta__lte=200)},
            {'valor': '201-300', 'label': 'S/201 a S/300', 'filtro': Q(precio_venta__gte=201, precio_venta__lte=300)},
            {'valor': '301-500', 'label': 'S/301 a S/500', 'filtro': Q(precio_venta__gte=301, precio_venta__lte=500)},
            {'valor': '500+', 'label': 'Más de S/500', 'filtro': Q(precio_venta__gt=500)},
        ]

        resultado = []
        for rango in rangos:
            total = qs.filter(rango['filtro']).count()
            if total > 0:
                resultado.append({
                    'valor': rango['valor'],
                    'label': rango['label'],
                    'total': total,
                })
        return resultado

    products_qs = aplicar_filtros(base_products)

    paginator = Paginator(products_qs, 24)
    pagina = request.GET.get("page") or 1
    products = pagina_o_404(paginator, pagina)

    try:
        pagina_actual = int(pagina)
    except ValueError:
        pagina_actual = 1

    paginas = range(1, products.paginator.num_pages + 1)

    marcas_opciones = obtener_opciones_campo('marca')
    categorias_opciones = obtener_opciones_campo('categoria')
    tallas_opciones = obtener_opciones_campo('talla')
    formas_opciones = obtener_opciones_campo('forma')
    materiales_opciones = obtener_opciones_campo('material')
    colores_opciones = obtener_opciones_campo('color')
    precios_opciones = obtener_opciones_precio()

    filtros_activos = []

    if categoria:
        filtros_activos.append({'tipo': 'categoria', 'label': categoria})
    if marca:
        filtros_activos.append({'tipo': 'marca', 'label': marca})
    if talla:
        filtros_activos.append({'tipo': 'talla', 'label': talla})
    if forma:
        filtros_activos.append({'tipo': 'forma', 'label': forma})
    if material:
        filtros_activos.append({'tipo': 'material', 'label': material})
    if color:
        filtros_activos.append({'tipo': 'color', 'label': color})
    if precio:
        mapa_precios = {
            '0-100': 'Hasta S/100',
            '101-200': 'S/101 a S/200',
            '201-300': 'S/201 a S/300',
            '301-500': 'S/301 a S/500',
            '500+': 'Más de S/500',
        }
        filtros_activos.append({'tipo': 'precio', 'label': mapa_precios.get(precio, precio)})

    context = {
        'products': products,
        'paginas': paginas,
        'pagina_actual': pagina_actual,

        'categoria_actual': categoria,
        'marca_actual': marca,
        'talla_actual': talla,
        'forma_actual': forma,
        'material_actual': material,
        'color_actual': color,
        'precio_actual': precio,

        'marcas_opciones': marcas_opciones,
        'categorias_opciones': categorias_opciones,
        'tallas_opciones': tallas_opciones,
        'formas_opciones': formas_opciones,
        'materiales_opciones': materiales_opciones,
        'colores_opciones': colores_opciones,
        'precios_opciones': precios_opciones,

        'filtros_activos': filtros_activos,
    }

    return render(request, 'store/lentes_de_sol.html', context)

def gafas_genero(request, valor):
    mapa_genero = {
        'hombre': 'Hombre',
        'mujer': 'Mujer',
        'nino': 'Nino',
    }

    genero_real = mapa_genero.get(valor.lower())
    if not genero_real:
        raise Http404("Género no encontrado")

    return _render_lentes_de_sol(request, filtros_iniciales={
        'categoria': genero_real
    })

def gafas_forma(request, valor):
    mapa_forma = {
        'agatado': 'Agatado',
        'almendra': 'Almendra',
        'piloto': 'Piloto',
        'cuadrado': 'Cuadrado',
        'redondo': 'Redondo',
        'exagonal': 'Exagonal',
        'otros': 'Otros',
    }

    forma_real = mapa_forma.get(valor.lower())
    if not forma_real:
        raise Http404("Forma no encontrada")

    return _render_lentes_de_sol(request, filtros_iniciales={
        'forma': forma_real
    })    




def gafas_marca(request, valor):
    mapa_marca = {
        'ray-ban': 'Ray-Ban',
        'nike': 'Nike',
        'oakley': 'Oakley',
        'guess': 'Guess',
        'tommy-hilfiger': 'Tommy-Hilfiger',
        'arnette': 'Arnette',
        'nano': 'Nano',
        'razza': 'Razza',
        'lacoste': 'Lacoste',
        'skechers': 'Skechers',
        'otros': 'Otros',
    }

    marca_real = mapa_marca.get(valor.lower())
    if not marca_real:
        raise Http404("Marca no encontrada")

    return _render_lentes_de_sol(request, filtros_iniciales={
        'marca': marca_real
    })

def gafas_talla(request, valor):
    mapa_talla = {
        'grande': 'Grande',
        'mediana': 'Mediana',
        'chica': 'Chica',
    }

    talla_real = mapa_talla.get(valor.lower())
    if not talla_real:
        raise Http404("Talla no encontrada")

    return _render_lentes_de_sol(request, filtros_iniciales={
        'talla': talla_real
    })


#-------------------Lentes de Contacto-----------------------

def _render_lentes_de_contacto(request, filtros_iniciales=None):
    filtros_iniciales = filtros_iniciales or {}

    marca = filtros_iniciales.get('marca', request.GET.get('marca', '').strip())
    uso = filtros_iniciales.get('uso', request.GET.get('uso', '').strip())
    condicion = filtros_iniciales.get('condicion', request.GET.get('condicion', '').strip())
    precio = filtros_iniciales.get('precio', request.GET.get('precio', '').strip())

    base_products = con_foto(Producto.objects.filter(
        tipo="Lentes de Contacto",
        stock__gte=0,
        activo=True
    )).order_by('-precio_venta')

    def aplicar_filtros(qs, exclude_field=None):
        if marca and exclude_field != 'marca':
            qs = qs.filter(marca__iexact=marca)

        if uso and exclude_field != 'uso':
            qs = qs.filter(uso__iexact=uso)

        if condicion and exclude_field != 'condicion':
            qs = qs.filter(condicion__iexact=condicion)

        if precio and exclude_field != 'precio':
            if precio == '0-100':
                qs = qs.filter(precio_venta__gte=0, precio_venta__lte=100)
            elif precio == '101-200':
                qs = qs.filter(precio_venta__gte=101, precio_venta__lte=200)
            elif precio == '201-300':
                qs = qs.filter(precio_venta__gte=201, precio_venta__lte=300)
            elif precio == '301-500':
                qs = qs.filter(precio_venta__gte=301, precio_venta__lte=500)
            elif precio == '500+':
                qs = qs.filter(precio_venta__gt=500)
        return qs

    def obtener_opciones_campo(nombre_campo):
        qs = aplicar_filtros(base_products, exclude_field=nombre_campo)
        qs = qs.exclude(**{nombre_campo: ""}).filter(**{f"{nombre_campo}__isnull": False})

        opciones = (
            qs.values(nombre_campo)
            .annotate(total=Count('pk'))
            .order_by(nombre_campo)
        )

        return [
            {'valor': item[nombre_campo], 'total': item['total']}
            for item in opciones if item[nombre_campo]
        ]

    def obtener_opciones_precio():
        qs = aplicar_filtros(base_products, exclude_field='precio')

        rangos = [
            {'valor': '0-100', 'label': 'Hasta S/100', 'filtro': Q(precio_venta__gte=0, precio_venta__lte=100)},
            {'valor': '101-200', 'label': 'S/101 a S/200', 'filtro': Q(precio_venta__gte=101, precio_venta__lte=200)},
            {'valor': '201-300', 'label': 'S/201 a S/300', 'filtro': Q(precio_venta__gte=201, precio_venta__lte=300)},
            {'valor': '301-500', 'label': 'S/301 a S/500', 'filtro': Q(precio_venta__gte=301, precio_venta__lte=500)},
            {'valor': '500+', 'label': 'Más de S/500', 'filtro': Q(precio_venta__gt=500)},
        ]

        resultado = []
        for rango in rangos:
            total = qs.filter(rango['filtro']).count()
            if total > 0:
                resultado.append({
                    'valor': rango['valor'],
                    'label': rango['label'],
                    'total': total,
                })
        return resultado

    products_qs = aplicar_filtros(base_products)

    paginator = Paginator(products_qs, 24)
    pagina = request.GET.get("page") or 1
    products = pagina_o_404(paginator, pagina)

    try:
        pagina_actual = int(pagina)
    except ValueError:
        pagina_actual = 1

    paginas = range(1, products.paginator.num_pages + 1)

    marcas_opciones = obtener_opciones_campo('marca')
    uso_opciones = obtener_opciones_campo('uso')
    condicion_opciones = obtener_opciones_campo('condicion')
    precios_opciones = obtener_opciones_precio()
    filtros_activos = []

    if marca:
        filtros_activos.append({'tipo': 'marca', 'label': marca})
    if uso:
        filtros_activos.append({'tipo': 'uso', 'label': uso})
    if condicion:
        filtros_activos.append({'tipo': 'condicion', 'label': condicion})
    if precio:
        mapa_precios = {
            '0-100': 'Hasta S/100',
            '101-200': 'S/101 a S/200',
            '201-300': 'S/201 a S/300',
            '301-500': 'S/301 a S/500',
            '500+': 'Más de S/500',
        }
        filtros_activos.append({'tipo': 'precio', 'label': mapa_precios.get(precio, precio)})

    context = {
        'products': products,
        'paginas': paginas,
        'pagina_actual': pagina_actual,

        'marca_actual': marca,
        'uso_actual': uso,
        'condicion_actual': condicion,
        'precio_actual': precio,

        'marcas_opciones': marcas_opciones,
        'uso_opciones': uso_opciones,
        'condicion_opciones': condicion_opciones,
        'precios_opciones': precios_opciones,

        'filtros_activos': filtros_activos,
    }

    return render(request, 'store/lentes_de_contacto.html', context)


def lentes_uso_contacto(request, valor):
    mapa_uso = {
        'diario': 'Diario',
        'mensual': 'Mensual',
        'anual': 'Anual',
        'cosmetico': 'Cosmetico',
    }

    uso_real = mapa_uso.get(valor.lower())
    if not uso_real:
        raise Http404("Uso no encontrao")

    return _render_lentes_de_contacto(request, filtros_iniciales={
        'uso': uso_real
    })   

def lentes_marca_contacto(request, valor):
    mapa_marca = {
        'acuvue': 'Acuvue',
        'air-optix': 'Air-Optix',
        'dailies-aqua': 'Dailies-Aqua',
        'freshlook': 'Freshlook',
        'licryl': 'Licryl',
        'soflens': 'Soflens',
        'purevision': 'Purevision',
        'otros': 'Otros',
    }
    marca_real = mapa_marca.get(valor.lower())
    if not marca_real:
        raise Http404("Marca no encontrada")

    return _render_lentes_de_contacto(request, filtros_iniciales={
        'marca': marca_real
    })

def lentes_condicion_contacto(request, valor):
    mapa_condicion = {
        'miopia-e-hipermetropia': 'Miopia-e-Hipermetropia',
        'astigmatismo': 'Astigmatismo',
        'presbicia': 'Presbicia',
    }

    condicion_real = mapa_condicion.get(valor.lower())
    if not condicion_real:
        raise Http404("Condicion no encontrada")

    return _render_lentes_de_contacto(request, filtros_iniciales={
        'condicion': condicion_real
    })


def buscar_productos(request):
    q = request.GET.get("q", "")
    
    productos = Producto.objects.filter(
        Q(descripcion__icontains=q) |
        Q(cod__icontains=q) |
        Q(marca__icontains=q)
    ).filter(activo=True) if q else []
    if q:
        productos = con_foto(productos)

    return render(request, "store/resultados_busqueda.html", {
        "productos": productos,
        "q": q
    })


def autocomplete_productos(request):
    q = request.GET.get("q", "")
    
    resultados = []

    if q:
        productos = Producto.objects.filter(
            Q(descripcion__icontains=q) |
            Q(cod__icontains=q) |
            Q(marca__icontains=q)
        ).filter(activo=True)
        productos = con_foto(productos)[:10]

        for p in productos:
            resultados.append({
                "text": p.descripcion,
                "precio": str(p.precio_venta),
                "url": p.get_absolute_url(),
                "imagen": p.imagenF.url if p.imagenF else ""
            })

    return JsonResponse(resultados, safe=False)


# ---------- SEO ----------
from django.conf import settings as _settings
from django.views.decorators.http import require_GET


@require_GET
def robots_txt(request):
    lineas = [
        "User-agent: *",
        "Disallow: /admin/",
        "Disallow: /buscar/",
        "Disallow: /autocomplete-productos/",
        # combinaciones de filtros por parámetros (las páginas /marca/, /genero/, etc. sí se rastrean)
        "Disallow: /*?*marca=",
        "Disallow: /*?*categoria=",
        "Disallow: /*?*talla=",
        "Disallow: /*?*forma=",
        "Disallow: /*?*material=",
        "Disallow: /*?*color=",
        "Disallow: /*?*precio=",
        "Disallow: /*?*uso=",
        "Disallow: /*?*condicion=",
        "Disallow: /*%22",
        "",
        # El rastreador de Meta recorre todas las combinaciones de filtros: que solo vea páginas sin parámetros
        "User-agent: meta-webindexer",
        "Disallow: /admin/",
        "Disallow: /buscar/",
        "Disallow: /carrito/",
        "Disallow: /*?",
        "",
        f"Sitemap: {_settings.SITE_URL}/sitemap.xml",
    ]
    return HttpResponse("\n".join(lineas) + "\n", content_type="text/plain")
