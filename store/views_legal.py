"""Páginas legales: términos, cambios y devoluciones, y Libro de Reclamaciones virtual."""
from django import forms
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from tiendaweb.models import Reclamo

from . import notificaciones

SESSION_RECLAMOS = "reclamos"


def cambios_devoluciones(request):
    return render(request, "store/cambios_devoluciones.html")


def politica_privacidad(request):
    return render(request, "store/politica_privacidad.html")


def politica_cookies(request):
    return render(request, "store/politica_cookies.html")


class ReclamoForm(forms.ModelForm):
    acepto = forms.BooleanField(
        required=True,
        label="Declaro que los datos consignados son correctos y acepto que la respuesta se me envíe al correo indicado.")

    class Meta:
        model = Reclamo
        fields = ["nombres", "tipo_documento", "documento", "domicilio", "telefono", "email",
                  "menor_de_edad", "apoderado", "bien", "monto", "descripcion_bien", "pedido",
                  "tipo", "detalle", "pedido_consumidor"]
        widgets = {
            "bien": forms.RadioSelect,
            "tipo": forms.RadioSelect,
            "detalle": forms.Textarea(attrs={"rows": 5}),
            "pedido_consumidor": forms.Textarea(attrs={"rows": 3}),
            "monto": forms.NumberInput(attrs={"step": "0.01", "min": "0"}),
        }

    def clean(self):
        datos = super().clean()
        if datos.get("menor_de_edad") and not datos.get("apoderado"):
            self.add_error("apoderado", "Obligatorio si eres menor de edad.")
        return datos


def libro_reclamaciones(request):
    form = ReclamoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        reclamo = form.save()
        vistos = request.session.get(SESSION_RECLAMOS, [])
        vistos.append(str(reclamo.codigo))
        request.session[SESSION_RECLAMOS] = vistos[-10:]
        notificaciones.reclamo_registrado(reclamo)
        return redirect("reclamo_enviado", codigo=reclamo.codigo)
    return render(request, "store/libro_reclamaciones.html", {"form": form})


def reclamo_enviado(request, codigo):
    if str(codigo) not in request.session.get(SESSION_RECLAMOS, []):
        raise Http404("Hoja no encontrada")
    reclamo = get_object_or_404(Reclamo, codigo=codigo)
    from django.conf import settings
    return render(request, "store/reclamo_enviado.html", {"reclamo": reclamo, "correo_activo": bool(settings.EMAIL_HOST)})
