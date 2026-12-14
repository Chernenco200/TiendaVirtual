from django.db import migrations, models

# Filtros de uso para las tarjetas del catálogo "Comprar solo lunas" (editables en el admin)
USOS = {
    "Filtro de luz azul": "lectura, computadora",
    "Antirreflejo": "lectura, conducir",
    "Fotocromática": "sol, conducir",
    "Filtro azul + fotocromática": "computadora, sol",
    "Filtro de luz azul · Policarbonato": "computadora",
    "Transitions Gen S": "sol, conducir",
    "Pentax Sensity": "sol, conducir",
    "Circadian": "computadora, lectura",
    "Blue Protect NOX": "computadora, conducir",
    "Alto índice 1.60": "lectura, computadora",
    "Alto índice 1.67": "computadora",
    "Kodak Precise": "lectura, computadora",
    "Vifit": "lectura, computadora",
    "Reveal": "lectura, computadora, conducir",
    "Xyleris": "lectura, computadora, conducir",
}


def cargar(apps, schema_editor):
    T = apps.get_model("tiendaweb", "TratamientoLuna")
    M = apps.get_model("tiendaweb", "MaterialLuna")
    L = apps.get_model("tiendaweb", "LunaCatalogo")

    for nombre, usos in USOS.items():
        L.objects.filter(nombre=nombre).update(usos=usos)

    # Alto índice 1.74: en el historial se vendió a S/ 335–365 por ojo con filtro azul (Series II y III)
    m174, _ = M.objects.get_or_create(nombre="Alto índice 1.74", defaults={
        "descripcion": "Las más delgadas. Para medidas muy altas (más de ±8.00).",
        "recargo_por_ojo": 280, "serie_recomendada": 3, "orden": 4,
    })
    azul = T.objects.filter(nombre="Filtro de luz azul").first()
    fin = L.objects.count()
    if azul and not L.objects.filter(nombre="Alto índice 1.74").exists():
        L.objects.create(nombre="Alto índice 1.74", descripcion="Filtro azul · las más delgadas para medidas muy altas",
                         tratamiento=azul, material=m174, estilo="alto_indice",
                         tratamientos="antirreflejo, filtro-azul, uv400", usos="computadora", orden=fin)


def borrar(apps, schema_editor):
    L = apps.get_model("tiendaweb", "LunaCatalogo")
    L.objects.filter(nombre="Alto índice 1.74").delete()
    apps.get_model("tiendaweb", "MaterialLuna").objects.filter(nombre="Alto índice 1.74").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("tiendaweb", "0007_catalogo_colores_premium"),
    ]

    operations = [
        migrations.AddField(
            model_name="lunacatalogo",
            name="usos",
            field=models.CharField(blank=True, help_text="Separados por coma. Opciones: lectura, computadora, conducir, sol",
                                   max_length=120, verbose_name="Filtros de uso"),
        ),
        migrations.RunPython(cargar, borrar),
    ]
