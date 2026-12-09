from decimal import Decimal

from django.db import migrations

# Opciones de ejemplo. Los PRECIOS son referenciales: ajústalos en
# /admin/store/tipoluna/ antes de publicar.
LUNAS = [
    ("Monofocal blanca 1.56", "Lunas de visión sencilla (lejos o cerca), resina 1.56.", "60.00", "oftalmicas", 1),
    ("Monofocal con antirreflejo", "Visión sencilla con capa antirreflejo: menos reflejos y brillos.", "120.00", "oftalmicas", 2),
    ("Filtro de luz azul (blue cut)", "Visión sencilla con antirreflejo y filtro para pantallas.", "160.00", "oftalmicas", 3),
    ("Fotocromáticas", "Se oscurecen con el sol. Con antirreflejo y filtro UV.", "250.00", "oftalmicas", 4),
    ("Progresivas", "Lejos, intermedio y cerca en una sola luna. Con antirreflejo.", "450.00", "oftalmicas", 5),
    ("Lunas de sol graduadas", "Lunas polarizadas con tu medida para monturas de sol.", "220.00", "solares", 6),
]


def crear(apps, schema_editor):
    TipoLuna = apps.get_model("store", "TipoLuna")
    if TipoLuna.objects.exists():
        return
    for nombre, desc, precio, aplica, orden in LUNAS:
        TipoLuna.objects.create(nombre=nombre, descripcion=desc, precio=Decimal(precio),
                                aplica_a=aplica, requiere_receta=True, orden=orden, activo=True)


class Migration(migrations.Migration):
    dependencies = [("store", "0008_carrito_lunas_pedidos")]
    operations = [migrations.RunPython(crear, migrations.RunPython.noop)]
