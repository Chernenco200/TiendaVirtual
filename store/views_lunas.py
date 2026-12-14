"""
Catálogo "Comprar solo lunas" (para la montura del cliente) con filtros como los de las ópticas grandes:
tipo, uso, tratamiento, tecnología, material, color y marca. Todo sale de las tablas web_luna_*.
"""
import logging
import unicodedata

from django.db import DatabaseError
from django.shortcuts import get_object_or_404, render

from tiendaweb.cotizador import SOLO_LUNAS, datos_para_ficha
from tiendaweb.models import DISENOS, TECNOLOGIAS, LunaCatalogo

logger = logging.getLogger(__name__)

TIPOS = dict(DISENOS)
TRATAMIENTOS = {
    "filtro-azul": "Filtro luz azul", "antirreflejo": "Antirreflejo", "antirrayas": "Antirrayas",
    "hidrofobico": "Hidrofóbico", "uv400": "Protección UV400",
}
MATERIALES = {"resina": "Resina 1.56", "policarbonato": "Policarbonato 1.59", "ai-160": "Alto índice 1.60",
              "ai-167": "Alto índice 1.67", "ai-174": "Alto índice 1.74"}
USOS = {"lectura": "Lectura", "computadora": "Computadora y pantallas", "conducir": "Conducir", "sol": "Sol"}


def _slug(texto):
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return "-".join(texto.split())


def _material(luna):
    nombre = luna.material.nombre.lower()
    if "policarb" in nombre:
        return {"policarbonato"}
    for indice in ("1.60", "1.67", "1.74"):
        if indice in nombre:
            # "alto-indice" mantiene funcionando los enlaces antiguos
            return {"ai-" + indice.replace(".", ""), "alto-indice"}
    return {"resina"}


def _facetas(luna):
    """Valores de cada filtro para una tarjeta del catálogo."""
    t = luna.tratamiento
    precios = list(t.precios.all())
    return {
        "tipo": {p.diseno for p in precios},
        "tratamiento": set(luna.lista_tratamientos),
        "tecnologia": {t.tecnologia} if t.tecnologia else set(),
        "material": _material(luna),
        "uso": set(luna.lista_usos),
        "color": {_slug(c.nombre) for c in t.colores.all() if c.activo},
        "marca": {_slug(t.marca)} if t.marca else set(),
    }


def _precio_desde(luna):
    """Precio más bajo del par: diseño más económico disponible, Serie I, material elegido."""
    serie1 = [p.precio_por_ojo for p in luna.tratamiento.precios.all() if p.serie == 1]
    if not serie1:
        return None
    return (min(serie1) + luna.material.recargo_por_ojo) * 2


def lunas_catalogo(request):
    try:
        lunas = list(LunaCatalogo.objects.filter(activo=True, tratamiento__activo=True, material__activo=True)
                     .select_related("tratamiento", "material")
                     .prefetch_related("tratamiento__precios", "tratamiento__colores"))
    except DatabaseError:
        logger.exception("Falta ejecutar 'python manage.py migrate tiendaweb'")
        lunas = []

    elegidos = {k: set(request.GET.getlist(k)) for k in ("tipo", "uso", "tratamiento", "tecnologia", "material", "color", "marca")}
    tarjetas = []
    conteo = {k: {} for k in elegidos}
    nombres_color, nombres_marca = {}, {}
    for luna in lunas:
        f = _facetas(luna)
        for c in luna.tratamiento.colores.all():
            nombres_color.setdefault(_slug(c.nombre), (c.nombre, c.hex))
        if luna.tratamiento.marca:
            nombres_marca.setdefault(_slug(luna.tratamiento.marca), luna.tratamiento.marca)
        for faceta, valores in f.items():
            for v in valores:
                conteo[faceta][v] = conteo[faceta].get(v, 0) + 1
        # Dentro de un filtro se suma (OR); entre filtros se cruza (AND)
        if all(not sel or (sel & f[faceta]) for faceta, sel in elegidos.items()):
            tarjetas.append({"luna": luna, "desde": _precio_desde(luna)})

    orden = request.GET.get("orden", "")
    if orden == "precio":
        tarjetas.sort(key=lambda t: (t["desde"] is None, t["desde"] or 0))
    elif orden == "precio-desc":
        tarjetas.sort(key=lambda t: -(t["desde"] or 0))

    def opciones(faceta, nombres):
        return [{"valor": v, "nombre": n if not isinstance(n, tuple) else n[0],
                 "hex": n[1] if isinstance(n, tuple) else "",
                 "n": conteo[faceta].get(v, 0), "on": v in elegidos[faceta]}
                for v, n in nombres.items() if conteo[faceta].get(v)]

    filtros = [
        ("tipo", "Tipo", opciones("tipo", TIPOS)),
        ("uso", "Uso", opciones("uso", USOS)),
        ("tratamiento", "Tratamiento", opciones("tratamiento", TRATAMIENTOS)),
        ("tecnologia", "Tecnología", opciones("tecnologia", {k: v for k, v in TECNOLOGIAS if k})),
        ("material", "Material e índice", opciones("material", MATERIALES)),
        ("color", "Color", opciones("color", nombres_color)),
        ("marca", "Marca", opciones("marca", dict(sorted(nombres_marca.items())))),
    ]
    activos = [(k, o["valor"], o["nombre"]) for k, _, ops in filtros for o in ops if o["on"]]
    return render(request, "store/lunas_catalogo.html", {
        "tarjetas": tarjetas, "filtros": filtros, "activos": activos, "orden": orden,
        "total": len(lunas),
    })


def luna_detalle(request, pk):
    luna = get_object_or_404(LunaCatalogo.objects.select_related("tratamiento", "material"),
                             pk=pk, activo=True)
    config = datos_para_ficha(SOLO_LUNAS)
    return render(request, "store/luna_detalle.html", {
        "luna": luna,
        "desde": _precio_desde(luna),
        "lunas_config": config,
        "preset": {"tratamiento": luna.tratamiento_id, "material": luna.material_id},
        "product": SOLO_LUNAS,
        "solo_lunas": True,
        "otras": LunaCatalogo.objects.filter(activo=True).exclude(pk=pk).select_related("tratamiento", "material")[:4],
    })
