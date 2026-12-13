"""
Cotizador de lunas: calcula el precio de las lunas POR OJO según la medida.

Política de precios (sacada del historial de ventas, se edita en el admin):
  * Cada ojo se cobra según su propia serie.
  * Serie I  : cilindro de 0 a -2.00 y esfera hasta ±4.00
  * Serie II : cilindro de -2.25 a -4.00, o esfera de ±4.25 a ±6.00
  * Serie III: cilindro mayor a -4.00, o esfera mayor a ±6.00
               -> se recomienda fabricación especial (alto índice / reducción)
  * Medidas mayores a ±12.00 de esfera o -6.00 de cilindro: solo con asesoría (WhatsApp).

El navegador hace el mismo cálculo para mostrar el precio en vivo (static/js/lunas.js),
pero el precio que se cobra SIEMPRE se calcula aquí, en el servidor.
"""
from decimal import Decimal, InvalidOperation

from .models import ColorLuna, MaterialLuna, PrecioLunaWeb, TratamientoLuna

# Paso 1: "Mis lentes serán"
USOS = {
    "lejos": {"nombre": "Para ver de lejos", "detalle": "Uso diario: calle, TV, manejo", "diseno": "monofocal"},
    "cerca": {"nombre": "Para ver de cerca", "detalle": "Lectura, celular, costura", "diseno": "monofocal"},
    "bifocal": {"nombre": "Bifocal", "detalle": "Lejos y cerca, con línea invisible", "diseno": "bifocal"},
    "multifocal": {"nombre": "Multifocal (progresivo)", "detalle": "Lejos, intermedio y cerca sin líneas", "diseno": "multifocal"},
    "multifocal_digital": {"nombre": "Multifocal digital",
                           "detalle": "Progresivo de alta definición: campos de visión más amplios y adaptación más fácil",
                           "diseno": "multifocal_digital"},
    "sin_medida": {"nombre": "Sin medida", "detalle": "Solo protección (filtro azul, fotocromática)", "diseno": "monofocal"},
}
USOS_SOLARES = ("lejos", "cerca")

ROMANOS = {1: "I", 2: "II", 3: "III"}
ESFERA_MAX = Decimal("12")
CILINDRO_MAX = Decimal("6")


class SoloLunas:
    """Hace las veces de "producto" cuando el cliente compra solo lunas para su propia montura."""

    id = None
    cod = "LUNAS"
    descripcion = "Lunas para tu montura"
    tipo = "Monturas oftálmicas"
    marca = None
    imagenF = None
    precio_venta = Decimal("0")
    stock = 99
    activo = True

    def get_absolute_url(self):
        from django.urls import reverse
        return reverse("lunas_catalogo")


SOLO_LUNAS = SoloLunas()


class LunaNoDisponible(Exception):
    """La combinación elegida no se puede vender en línea (se explica en el mensaje)."""


def numero(valor):
    if valor in (None, ""):
        return None
    texto = str(valor).replace(",", ".").replace(" ", "").replace("+", "")
    try:
        return Decimal(texto)
    except (InvalidOperation, ValueError):
        return None


def serie_de(esf, cil):
    """Serie de un ojo según su esfera y cilindro (en valor absoluto)."""
    e = abs(esf or Decimal("0"))
    c = abs(cil or Decimal("0"))
    if c > 4 or e > 6:
        return 3
    if c > 2 or e > 4:
        return 2
    return 1


def usos_para(producto):
    if producto.tipo == "Monturas Solares":
        return {k: USOS[k] for k in USOS_SOLARES}
    return dict(USOS)


def cotizar(producto, uso, tratamiento_id, material_id, receta, color_id=None):
    """
    Devuelve un dict con el detalle y el precio de las lunas (total de ambos ojos), o lanza
    LunaNoDisponible. "receta" es lo que guarda carrito.limpiar_receta (modo ahora/despues).
    """
    usos = usos_para(producto)
    if uso not in usos:
        raise LunaNoDisponible("Elige para qué usarás tus lentes.")
    diseno = usos[uso]["diseno"]

    tratamiento = TratamientoLuna.para_producto(producto).filter(pk=tratamiento_id).first()
    if tratamiento is None:
        raise LunaNoDisponible("El tipo de luna elegido no está disponible.")
    material = MaterialLuna.objects.filter(pk=material_id, activo=True).first()
    if material is None:
        raise LunaNoDisponible("El material elegido no está disponible.")

    precios = {(p.diseno, p.serie): p.precio_por_ojo for p in tratamiento.precios.all()}
    colores = [c for c in tratamiento.colores.all() if c.activo]
    color = None
    if colores:
        color = next((c for c in colores if c.pk == color_id), None)
        if color is None:
            raise LunaNoDisponible(f"Elige el color de tus lunas {tratamiento.nombre}.")
    recargo = material.recargo_por_ojo + (color.recargo_por_ojo if color else Decimal("0"))

    # Series de cada ojo
    estimado = False
    if uso == "sin_medida":
        series = {"od": 1, "oi": 1}
    elif not receta or receta.get("modo") != "ahora":
        # Enviará la receta después: se cobra Serie I y se avisa si hay diferencia
        series = {"od": 1, "oi": 1}
        estimado = True
    else:
        series = {}
        for ojo in ("od", "oi"):
            esf, cil = numero(receta.get(f"{ojo}_esf")), numero(receta.get(f"{ojo}_cil"))
            if (esf is not None and abs(esf) > ESFERA_MAX) or (cil is not None and abs(cil) > CILINDRO_MAX):
                raise LunaNoDisponible(
                    "Tu medida necesita una fabricación especial. Escríbenos por WhatsApp y te cotizamos.")
            series[ojo] = serie_de(esf, cil)
        if diseno in ("bifocal", "multifocal", "multifocal_digital") and not numero(receta.get("add")):
            raise LunaNoDisponible("Para lunas bifocales o multifocales indica la adición (ADD) de tu receta.")

    ojos = {}
    for ojo, serie in series.items():
        base = precios.get((diseno, serie))
        if base is None:
            raise LunaNoDisponible(
                f"{tratamiento.nombre} no está disponible en {dict(PrecioLunaWeb._meta.get_field('diseno').choices)[diseno].lower()}"
                f" para tu medida. Escríbenos por WhatsApp.")
        ojos[ojo] = {"serie": serie, "precio": base + recargo}

    serie_max = max(series.values())
    total = sum((o["precio"] for o in ojos.values()), Decimal("0"))
    nombre_trat = f"{tratamiento.nombre} {color.nombre.lower()}" if color else tratamiento.nombre
    nombre = f"{nombre_trat} · {material.nombre} · {usos[uso]['nombre']}"
    return {
        "uso": uso,
        "uso_nombre": usos[uso]["nombre"],
        "diseno": diseno,
        "tratamiento_id": tratamiento.pk,
        "tratamiento": tratamiento.nombre,
        "estilo": tratamiento.estilo or "antirreflejo",
        "material_id": material.pk,
        "material": material.nombre,
        "color_id": color.pk if color else None,
        "color": color.nombre if color else "",
        "ojos": {k: {"serie": v["serie"], "serie_txt": ROMANOS[v["serie"]], "precio": str(v["precio"])}
                 for k, v in ojos.items()},
        "serie_max": serie_max,
        "especial": serie_max >= 3,
        "estimado": estimado,
        "nombre": nombre,
        "total": total,
    }


def datos_para_ficha(producto):
    """Todo lo que necesita el configurador en el navegador (para mostrar precios en vivo)."""
    tratamientos = list(TratamientoLuna.para_producto(producto))
    if not tratamientos:
        return None
    return {
        "usos": [{"clave": k, **v} for k, v in usos_para(producto).items()],
        "tratamientos": [{
            "id": t.pk, "nombre": t.nombre, "descripcion": t.descripcion, "recomendado": t.recomendado,
            "premium": t.premium, "marca": t.marca,
            "precios": {f"{p.diseno}-{p.serie}": float(p.precio_por_ojo) for p in t.precios.all()},
            "colores": [{"id": c.pk, "nombre": c.nombre, "hex": c.hex, "grupo": c.grupo,
                         "recargo": float(c.recargo_por_ojo)} for c in t.colores.all() if c.activo],
        } for t in tratamientos],
        "materiales": [{
            "id": m.pk, "nombre": m.nombre, "descripcion": m.descripcion,
            "recargo": float(m.recargo_por_ojo), "serie_recomendada": m.serie_recomendada,
        } for m in MaterialLuna.objects.filter(activo=True)],
        "limites": {"esfera": float(ESFERA_MAX), "cilindro": float(CILINDRO_MAX)},
    }
