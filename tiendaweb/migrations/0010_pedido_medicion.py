from django.db import migrations, models


def marcar_ventas_anteriores(apps, schema_editor):
    """Las ventas de antes de instalar el píxel no deben contarse si el cliente vuelve a abrir su confirmación."""
    apps.get_model("tiendaweb", "Pedido").objects.filter(pagado_en__isnull=False).update(compra_medida=True)


class Migration(migrations.Migration):

    dependencies = [
        ("tiendaweb", "0009_pedido_resultado_avisos"),
    ]

    operations = [
        migrations.AddField(
            model_name="pedido",
            name="compra_medida",
            field=models.BooleanField(
                default=False,
                help_text="La página de confirmación ya entregó el evento de compra (no se repite al recargar)",
                verbose_name="Compra medida",
            ),
        ),
        migrations.AddField(
            model_name="pedido",
            name="resultado_medicion",
            field=models.CharField(
                blank=True, max_length=255,
                help_text="Qué respondió Meta al enviarle la compra desde el servidor",
                verbose_name="Resultado de la medición",
            ),
        ),
        migrations.RunPython(marcar_ventas_anteriores, migrations.RunPython.noop),
    ]
