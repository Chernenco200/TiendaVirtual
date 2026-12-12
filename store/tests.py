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

from tiendaweb.models import Pedido, Reclamo, TipoLuna

from .models import Producto

STORAGES_TEST = {
    "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}


@override_settings(SECURE_SSL_REDIRECT=False)
class BaseTienda(TestCase):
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


@override_settings(STORAGES=STORAGES_TEST, CULQI_PUBLIC_KEY="pk_test_x", CULQI_SECRET_KEY="sk_test_x",
                   CULQI_YAPE=False,
                   COSTO_ENVIO="15", ENVIO_GRATIS_DESDE="0", SITE_URL="http://testserver")
class CarritoPagoTests(BaseTienda):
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

    @override_settings(CULQI_YAPE=True)
    def test_yape_culqi_crea_orden(self):
        self._agregar_montura_con_luna()
        self._checkout()
        pedido = Pedido.objects.get()
        with mock.patch("store.pagos.requests.post") as post:
            post.return_value = mock.Mock(status_code=201, json=lambda: {"id": "ord_test_1"})
            resp = self.client.get(reverse("pago", args=[pedido.codigo]))
        self.assertEqual(post.call_args.kwargs["json"]["amount"], pedido.total_centimos)
        self.assertContains(resp, "ord_test_1")
        self.assertContains(resp, "Tarjeta o Yape")

    def test_otro_visitante_no_ve_el_pedido(self):
        self._agregar_montura_con_luna()
        self._checkout()
        pedido = Pedido.objects.get()
        self.client.logout()
        self.client.cookies.clear()
        self.assertEqual(self.client.get(reverse("pago", args=[pedido.codigo])).status_code, 404)


@override_settings(STORAGES=STORAGES_TEST, CULQI_PUBLIC_KEY="pk_test_x", CULQI_SECRET_KEY="sk_test_x",
                   CULQI_YAPE=False, COSTO_ENVIO="0", ENVIO_GRATIS_DESDE="0",
                   SITE_URL="http://testserver", EMAIL_HOST="smtp.test",
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   DEFAULT_FROM_EMAIL="Óptica IC <ventas@opticaic.com>", VENTAS_EMAIL="equipo@opticaic.com",
                   BOT_WEBHOOK_URL="https://bot.example/webhook", BOT_WEBHOOK_TOKEN="tok", VENTAS_WHATSAPP="987654321")
class AvisosTests(BaseTienda):
    def _pagar(self):
        self.client.post(reverse("carrito_agregar"), {"producto_id": self.montura.id, "luna_id": self.luna.id,
                                                      "receta_modo": "despues"})
        self._checkout()
        pedido = Pedido.objects.get()
        cargo = {"object": "charge", "id": "chr_1", "source": {"card_number": "411111******1111", "iin": {"card_brand": "Visa"}}}
        bot = mock.Mock(return_value=mock.Mock(status_code=200, raise_for_status=lambda: None))

        def falso_post(url, **kwargs):   # Culqi y el bot usan el mismo módulo requests
            if "culqi" in url:
                return mock.Mock(status_code=201, json=lambda: cargo)
            return bot(url, **kwargs)

        with mock.patch("requests.post", side_effect=falso_post), self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("pago_cargo", args=[pedido.codigo]), json.dumps({"token": "tkn"}),
                             content_type="application/json")
        return Pedido.objects.get(), bot

    def test_correo_cliente_y_ventas(self):
        from django.core import mail
        pedido, _ = self._pagar()
        self.assertEqual(len(mail.outbox), 2)
        cliente, ventas = mail.outbox
        self.assertEqual(cliente.to, ["ana@example.com"])
        self.assertIn(pedido.numero, cliente.subject)
        self.assertIn("receta", cliente.body)
        self.assertEqual(ventas.to, ["equipo@opticaic.com"])
        self.assertIn("PENDIENTE", ventas.body)
        self.assertTrue(pedido.correo_enviado)

    def test_bot_whatsapp(self):
        pedido, post_bot = self._pagar()
        datos = post_bot.call_args.kwargs["json"]
        self.assertEqual(post_bot.call_args.args[0], "https://bot.example/webhook")
        self.assertEqual(post_bot.call_args.kwargs["headers"]["Authorization"], "Bearer tok")
        self.assertEqual(datos["cliente"]["telefono"], "51999888777")
        self.assertEqual(datos["numeros_ventas"], ["51987654321"])
        self.assertIn(pedido.numero, datos["mensaje_cliente"])
        self.assertTrue(pedido.whatsapp_enviado)

    def test_avisos_no_se_duplican(self):
        from django.core import mail
        from store.notificaciones import enviar_avisos
        pedido, _ = self._pagar()
        with mock.patch("store.notificaciones.requests.post") as post_bot:
            enviar_avisos(pedido.pk)
        self.assertEqual(len(mail.outbox), 2)
        post_bot.assert_not_called()


@override_settings(STORAGES=STORAGES_TEST, CULQI_PUBLIC_KEY="pk_test_x", CULQI_SECRET_KEY="sk_test_x",
                   CULQI_YAPE=False, COSTO_ENVIO="0", ENVIO_GRATIS_DESDE="0",
                   SITE_URL="http://testserver", EMAIL_HOST="", BOT_WEBHOOK_URL="",
                   WHATSAPP_TOKEN="EAAG", WHATSAPP_PHONE_NUMBER_ID="1234", WHATSAPP_API_VERSION="v26.0",
                   VENTAS_WHATSAPP="987654321,912345678")
class WhatsAppMetaTests(AvisosTests.__bases__[0]):
    def test_plantillas_cliente_y_ventas(self):
        _, bot = AvisosTests._pagar(self)
        llamadas = bot.call_args_list
        self.assertEqual(len(llamadas), 3)   # cliente + 2 de ventas
        url = llamadas[0].args[0]
        self.assertEqual(url, "https://graph.facebook.com/v26.0/1234/messages")
        cliente = llamadas[0].kwargs["json"]
        self.assertEqual(cliente["to"], "51999888777")
        self.assertEqual(cliente["template"]["name"], "pedido_confirmado")
        params = [p["text"] for p in cliente["template"]["components"][0]["parameters"]]
        self.assertEqual(len(params), 4)
        self.assertIn("receta", params[3])
        ventas = llamadas[1].kwargs["json"]
        self.assertEqual(ventas["to"], "51987654321")
        self.assertEqual(ventas["template"]["name"], "nueva_venta_web")
        textos = [p["text"] for p in ventas["template"]["components"][0]["parameters"]]
        self.assertEqual(len(textos), 6)
        self.assertTrue(all("\n" not in t for t in textos))



@override_settings(STORAGES=STORAGES_TEST, SECURE_SSL_REDIRECT=False, SITE_URL="http://testserver",
                   EMAIL_HOST="smtp.test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   DEFAULT_FROM_EMAIL="Óptica IC <ventas@opticaic.com>", VENTAS_EMAIL="", RECLAMOS_EMAIL="reclamos@opticaic.com",
                   EMPRESA_RAZON_SOCIAL="EMPRESA DE PRUEBA S.A.C.", EMPRESA_RUC="20123456789")
class LegalTests(TestCase):
    DATOS = {
        "nombres": "Ana Pérez", "tipo_documento": "DNI", "documento": "12345678", "domicilio": "Av. Test 123, Lima",
        "telefono": "999888777", "email": "ana@example.com", "bien": "producto", "monto": "319.00",
        "descripcion_bien": "Montura con lunas", "pedido": "IC-000001", "tipo": "reclamo",
        "detalle": "Llegó rayada.", "pedido_consumidor": "Cambio de lunas.", "acepto": "on",
    }

    def test_paginas_legales_y_enlaces_en_pie(self):
        for nombre in ["legal", "cambios_devoluciones", "politica_privacidad", "politica_cookies", "libro_reclamaciones"]:
            resp = self.client.get(reverse(nombre))
            self.assertEqual(resp.status_code, 200, nombre)
        for texto in ["libro-reclamaciones", "Términos y condiciones", "Cambios y devoluciones",
                      "facebook.com/SoyOpticaIC", "instagram.com/opticasic", "wa.me/51914300701",
                      "ic-cookies", "RUC 20123456789"]:
            self.assertContains(resp, texto)

    def test_hoja_de_reclamacion(self):
        from django.core import mail
        resp = self.client.post(reverse("libro_reclamaciones"), self.DATOS)
        reclamo = Reclamo.objects.get()
        self.assertRedirects(resp, reverse("reclamo_enviado", args=[reclamo.codigo]))
        self.assertTrue(reclamo.numero.startswith("LR-"))
        self.assertEqual([m.to for m in mail.outbox], [["ana@example.com"], ["reclamos@opticaic.com"]])
        self.assertIn("RUC 20123456789", mail.outbox[0].body)
        self.assertIn("INDECOPI", mail.outbox[0].body)
        pagina = self.client.get(reverse("reclamo_enviado", args=[reclamo.codigo]))
        self.assertContains(pagina, reclamo.numero)
        self.assertGreater(reclamo.fecha_limite, reclamo.creado.date())

    def test_menor_requiere_apoderado(self):
        datos = dict(self.DATOS, menor_de_edad="on")
        self.client.post(reverse("libro_reclamaciones"), datos)
        self.assertFalse(Reclamo.objects.exists())

    def test_hoja_privada(self):
        self.client.post(reverse("libro_reclamaciones"), self.DATOS)
        reclamo = Reclamo.objects.get()
        otro = self.client_class()
        self.assertEqual(otro.get(reverse("reclamo_enviado", args=[reclamo.codigo])).status_code, 404)

    def test_respuesta_desde_admin(self):
        from django.contrib.auth.models import User
        from django.core import mail
        self.client.post(reverse("libro_reclamaciones"), self.DATOS)
        reclamo = Reclamo.objects.get()
        admin = User.objects.create_superuser("adm", "a@a.com", "x")
        self.client.force_login(admin)
        url = reverse("admin:tiendaweb_reclamo_change", args=[reclamo.pk])
        self.client.post(url, {"estado": "pendiente", "respuesta": "Cambiamos sus lunas sin costo."})
        reclamo.refresh_from_db()
        self.assertEqual(reclamo.estado, "respondido")
        self.assertTrue(reclamo.correo_respuesta_enviado)
        self.assertIn("Cambiamos sus lunas", mail.outbox[-1].body)
