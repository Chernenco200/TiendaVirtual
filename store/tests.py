"""
Pruebas del carrito y del pago.  Ejecutar con:  python manage.py test store
(No llaman a Culqi de verdad: la respuesta de la API se simula.)
"""
import json
from decimal import Decimal
from unittest import mock

from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import Pedido, Producto, TipoLuna

STORAGES_TEST = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(STORAGES=STORAGES_TEST, CULQI_PUBLIC_KEY="pk_test_x", CULQI_SECRET_KEY="sk_test_x",
                   COSTO_ENVIO="15", ENVIO_GRATIS_DESDE="0", SITE_URL="http://testserver")
class CarritoPagoTests(TestCase):
    @classmethod
    def setUpClass(cls):
        # La tabla de productos la administra el sistema de facturación (managed=False):
        # en la BD de pruebas hay que crearla a mano.
        Producto._meta.managed = True
        with connection.schema_editor() as editor:
            editor.create_model(Producto)
        Producto._meta.managed = False
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        with connection.schema_editor() as editor:
            editor.delete_model(Producto)

    def setUp(self):
        self.montura = Producto.objects.create(cod="M1", tipo="Monturas oftálmicas", descripcion="Montura test",
                                               precio_venta=Decimal("200.00"), stock=2, activo=True)
        self.contacto = Producto.objects.create(cod="C1", tipo="Lentes de Contacto", descripcion="Contacto test",
                                                precio_venta=Decimal("50.00"), stock=10, activo=True)
        self.luna = TipoLuna.objects.filter(aplica_a="oftalmicas").first()

    def _agregar_montura_con_luna(self):
        return self.client.post(reverse("carrito_agregar"), {
            "producto_id": self.montura.id, "luna_id": self.luna.id,
            "receta_modo": "ahora", "od_esf": "-1.25", "oi_esf": "-1.00",
        })

    def _checkout(self, entrega="envio"):
        return self.client.post(reverse("checkout"), {
            "nombres": "Ana", "apellidos": "Pérez", "email": "ana@example.com", "telefono": "999888777",
            "documento": "12345678", "entrega": entrega, "direccion": "Av. Test 123", "distrito": "Miraflores",
            "provincia": "Lima", "departamento": "Lima", "acepto": "on",
        })

    def test_precio_de_luna_se_suma(self):
        self._agregar_montura_con_luna()
        self.client.post(reverse("carrito_agregar"), {"producto_id": self.contacto.id, "cantidad": 2})
        resp = self.client.get(reverse("carrito"))
        esperado = Decimal("200.00") + self.luna.precio + Decimal("100.00")
        self.assertEqual(resp.context["resumen"]["subtotal"], esperado)
        self.assertContains(resp, self.luna.nombre)

    def test_luna_con_receta_obligatoria(self):
        resp = self.client.post(reverse("carrito_agregar"), {"producto_id": self.montura.id, "luna_id": self.luna.id})
        self.assertEqual(self.client.session.get("carrito") or [], [])
        self.assertEqual(resp.status_code, 302)

    def test_luna_no_aplica_a_contacto(self):
        self.client.post(reverse("carrito_agregar"), {"producto_id": self.contacto.id, "luna_id": self.luna.id})
        self.assertEqual(self.client.session.get("carrito") or [], [])

    def test_checkout_crea_pedido_con_envio(self):
        self._agregar_montura_con_luna()
        resp = self._checkout()
        pedido = Pedido.objects.get()
        self.assertRedirects(resp, reverse("pago", args=[pedido.codigo]))
        self.assertEqual(pedido.total, Decimal("200.00") + self.luna.precio + Decimal("15"))
        self.assertEqual(pedido.items.get().receta["od_esf"], "-1.25")
        self.assertEqual(pedido.numero, f"IC-{pedido.pk:06d}")

    def test_pago_aprobado(self):
        self._agregar_montura_con_luna()
        self._checkout("tienda")
        pedido = Pedido.objects.get()
        cargo = {"object": "charge", "id": "chr_test_1", "source": {"card_number": "411111******1111", "iin": {"card_brand": "Visa"}}}
        with mock.patch("store.pagos.requests.post") as post:
            post.return_value = mock.Mock(status_code=201, json=lambda: cargo)
            resp = self.client.post(reverse("pago_cargo", args=[pedido.codigo]),
                                    json.dumps({"token": "tkn_test_1"}), content_type="application/json")
            enviado = post.call_args.kwargs["json"]
        self.assertTrue(resp.json()["ok"])
        self.assertEqual(enviado["amount"], int((Decimal("200.00") + self.luna.precio) * 100))
        self.assertEqual(enviado["currency_code"], "PEN")
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, "pagado")
        self.assertEqual(pedido.tarjeta, "Visa ****1111")
        self.assertEqual(self.client.session["carrito"], [])
        self.assertContains(self.client.get(reverse("pedido_confirmado", args=[pedido.codigo])), pedido.numero)

    def test_pago_requiere_3ds(self):
        self._agregar_montura_con_luna()
        self._checkout()
        pedido = Pedido.objects.get()
        with mock.patch("store.pagos.requests.post") as post:
            post.return_value = mock.Mock(status_code=200, json=lambda: {"action_code": "REVIEW"})
            resp = self.client.post(reverse("pago_cargo", args=[pedido.codigo]),
                                    json.dumps({"token": "tkn_test_1"}), content_type="application/json")
        self.assertTrue(resp.json()["requiere_3ds"])
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, "pendiente")

    def test_pago_rechazado(self):
        self._agregar_montura_con_luna()
        self._checkout()
        pedido = Pedido.objects.get()
        with mock.patch("store.pagos.requests.post") as post:
            post.return_value = mock.Mock(status_code=402, json=lambda: {"object": "error", "user_message": "Tarjeta sin fondos."})
            resp = self.client.post(reverse("pago_cargo", args=[pedido.codigo]),
                                    json.dumps({"token": "tkn_test_1"}), content_type="application/json")
        self.assertEqual(resp.json()["mensaje"], "Tarjeta sin fondos.")
        pedido.refresh_from_db()
        self.assertEqual(pedido.estado, "fallido")

    def test_otro_visitante_no_ve_el_pedido(self):
        self._agregar_montura_con_luna()
        self._checkout()
        pedido = Pedido.objects.get()
        self.client.logout()
        self.client.cookies.clear()
        self.assertEqual(self.client.get(reverse("pago", args=[pedido.codigo])).status_code, 404)
