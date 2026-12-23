"""
Pruebas del carrito y del pago.  Ejecutar con:  python manage.py test store
(No llaman a Culqi de verdad: la respuesta de la API se simula.)
"""
import csv
import datetime
import hashlib
import io
import json
import re
from decimal import Decimal
from unittest import mock

import requests
from django.db import connection
from django.test import TestCase, override_settings
from django.urls import reverse

from tiendaweb.models import MaterialLuna, Pedido, Reclamo, TratamientoLuna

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
        # Datos cargados por la migración 0005 (política de precios por ojo)
        self.trat = TratamientoLuna.objects.get(nombre="Filtro de luz azul")
        self.resina = MaterialLuna.objects.get(nombre="Resina 1.56")
        self.precio_lunas = Decimal("100.00")   # 2 ojos x S/ 50 (Serie I, monofocal)

    def _datos_luna(self, **extra):
        datos = {"producto_id": self.montura.id, "uso": "lejos", "tratamiento_id": self.trat.id,
                 "material_id": self.resina.id}
        datos.update(extra)
        return datos

    def _agregar_montura_con_luna(self):
        return self.client.post(reverse("carrito_agregar"), self._datos_luna(
            receta_modo="ahora", od_esf="-1.25", oi_esf="-1.00"))

    def _checkout(self, entrega="envio", distrito="Cercado de Lima"):
        return self.client.post(reverse("checkout"), {
            "nombres": "Ana", "apellidos": "Pérez", "email": "ana@example.com", "telefono": "999888777",
            "documento": "12345678", "entrega": entrega, "direccion": "Av. Test 123", "distrito": distrito,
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
        esperado = Decimal("200.00") + self.precio_lunas + Decimal("100.00")
        self.assertEqual(resp.context["resumen"]["subtotal"], esperado)
        self.assertContains(resp, self.trat.nombre)

    def test_luna_con_receta_obligatoria(self):
        resp = self.client.post(reverse("carrito_agregar"), self._datos_luna())
        self.assertEqual(self.client.session.get("carrito") or [], [])
        self.assertEqual(resp.status_code, 302)

    def test_luna_no_aplica_a_contacto(self):
        self.client.post(reverse("carrito_agregar"), self._datos_luna(producto_id=self.contacto.id, receta_modo="despues"))
        self.assertEqual(self.client.session.get("carrito") or [], [])

    def test_checkout_crea_pedido_con_envio(self):
        self._agregar_montura_con_luna()
        resp = self._checkout()
        pedido = Pedido.objects.get()
        self.assertRedirects(resp, reverse("pago", args=[pedido.codigo]))
        self.assertEqual(pedido.total, Decimal("200.00") + self.precio_lunas + Decimal("15"))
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
        self.assertEqual(enviado["amount"], int((Decimal("200.00") + self.precio_lunas) * 100))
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
        self.client.post(reverse("carrito_agregar"), self._datos_luna(receta_modo="despues"))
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
        self.assertIn("Correo: enviado a ana@example.com", pedido.resultado_avisos)

    def test_error_de_correo_queda_en_el_pedido(self):
        import smtplib
        error = smtplib.SMTPAuthenticationError(535, b"Username and Password not accepted")
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=error):
            pedido, _ = self._pagar()
        self.assertEqual(pedido.estado, "pagado")
        self.assertFalse(pedido.correo_enviado)
        self.assertIn("SMTPAuthenticationError", pedido.resultado_avisos)
        self.assertIn("Password not accepted", pedido.resultado_avisos)

    def test_reenviar_desde_admin_muestra_el_resultado(self):
        from django.contrib.auth.models import User
        pedido, _ = self._pagar()
        User.objects.create_superuser("admin", "a@a.com", "x")
        self.client.login(username="admin", password="x")
        with mock.patch("requests.post", return_value=mock.Mock(status_code=200, raise_for_status=lambda: None)):
            resp = self.client.post(reverse("admin:tiendaweb_pedido_changelist"),
                                    {"action": "reenviar_avisos", "_selected_action": [pedido.pk]}, follow=True)
        self.assertContains(resp, f"{pedido.numero} → Correo: enviado a ana@example.com")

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


@override_settings(STORAGES=STORAGES_TEST, CULQI_PUBLIC_KEY="pk_test_x", CULQI_SECRET_KEY="sk_test_x",
                   CULQI_YAPE=False, COSTO_ENVIO="0", COSTO_ENVIO_FUERA="", ENVIO_GRATIS_DESDE="0",
                   SITE_URL="http://testserver")
class EnvioYPrecioLunaTests(BaseTienda):
    def _agregar(self, uso="lejos", **receta):
        datos = self._datos_luna(uso=uso, receta_modo="ahora")
        datos.update(receta)
        return self.client.post(reverse("carrito_agregar"), datos)

    def test_series_por_ojo(self):
        from tiendaweb.cotizador import serie_de
        D = Decimal
        casos = [((D("-1.25"), D("-2.00")), 1), ((D("-4.00"), D("0")), 1), ((D("+4.25"), None), 2),
                 ((D("-1"), D("-2.25")), 2), ((D("-6.00"), D("-4.00")), 2), ((D("-6.25"), None), 3),
                 ((None, D("-4.25")), 3)]
        for (esf, cil), serie in casos:
            self.assertEqual(serie_de(esf, cil), serie, (esf, cil))

    def test_precio_por_ojo_segun_su_serie(self):
        from tiendaweb.cotizador import cotizar
        d = cotizar(self.montura, "lejos", self.trat.id, self.resina.id,
                    {"modo": "ahora", "od_esf": "-1.00", "oi_esf": "-1.00", "oi_cil": "-2.50"})
        self.assertEqual((d["ojos"]["od"]["serie"], d["ojos"]["oi"]["serie"]), (1, 2))
        self.assertEqual(d["total"], Decimal("115.00"))   # 50 + 65
        d = cotizar(self.montura, "multifocal", self.trat.id, self.resina.id,
                    {"modo": "ahora", "od_esf": "+2.00", "oi_esf": "+2.00", "add": "+2.00"})
        self.assertEqual(d["total"], Decimal("380.00"))   # 190 x 2
        d = cotizar(self.montura, "multifocal_digital", self.trat.id, self.resina.id,
                    {"modo": "ahora", "od_esf": "+1.00", "oi_esf": "-4.50", "add": "+2.25"})
        self.assertEqual(d["total"], Decimal("780.00"))   # 355 (Serie I) + 425 (Serie II)
        alto = MaterialLuna.objects.get(nombre="Alto índice 1.67")
        d = cotizar(self.montura, "lejos", self.trat.id, alto.id,
                    {"modo": "ahora", "od_esf": "-7.00", "oi_esf": "-6.50"})
        self.assertTrue(d["especial"])
        self.assertEqual(d["total"], Decimal("560.00"))   # (80 + 200) x 2

    def test_receta_despues_cobra_serie_1(self):
        self.client.post(reverse("carrito_agregar"), self._datos_luna(receta_modo="despues"))
        item = self.client.get(reverse("carrito")).context["items"][0]
        self.assertEqual(item["precio_luna"], Decimal("100.00"))
        self.assertTrue(item["luna_a_confirmar"])

    def test_sin_medida_no_pide_receta(self):
        self.client.post(reverse("carrito_agregar"), self._datos_luna(uso="sin_medida"))
        item = self.client.get(reverse("carrito")).context["items"][0]
        self.assertEqual(item["precio_luna"], Decimal("100.00"))

    def test_multifocal_pide_add(self):
        resp = self._agregar(uso="multifocal", od_esf="+2.00", oi_esf="+2.00")
        self.assertEqual(self.client.session.get("carrito") or [], [])
        self._agregar(uso="multifocal", od_esf="+2.00", oi_esf="+2.00", add="+2.00")
        self.assertEqual(len(self.client.session["carrito"]), 1)

    def test_medida_muy_alta_va_a_whatsapp(self):
        self._agregar(od_esf="-14.00")
        self.assertEqual(self.client.session.get("carrito") or [], [])

    def test_lunas_de_sol_solo_para_solares(self):
        sol = TratamientoLuna.objects.get(nombre="Lunas de sol graduadas")
        self.client.post(reverse("carrito_agregar"), self._datos_luna(tratamiento_id=sol.id, receta_modo="despues"))
        self.assertEqual(self.client.session.get("carrito") or [], [])

    def test_solo_montura(self):
        self.client.post(reverse("carrito_agregar"), {"producto_id": self.montura.id, "uso": "solo_montura"})
        item = self.client.get(reverse("carrito")).context["items"][0]
        self.assertEqual((item["precio_luna"], item["total"]), (Decimal("0"), Decimal("200.00")))

    def test_carrito_y_pedido_con_lunas_aparte(self):
        self._agregar(od_esf="-3.00", oi_esf="-2.75", oi_cil="-2.50")
        resp = self.client.get(reverse("carrito"))
        self.assertEqual(resp.context["resumen"]["subtotal"], Decimal("315.00"))   # 200 + 50 + 65
        self.assertContains(resp, "OD Serie I · OI Serie II")
        self._checkout()
        item = Pedido.objects.get().items.get()
        self.assertEqual((item.precio_producto, item.precio_luna), (Decimal("200.00"), Decimal("115.00")))
        self.assertEqual(item.luna_detalle["ojos"]["oi"]["serie"], 2)

    def test_envio_local_gratis(self):
        self._agregar(od_esf="-1")
        self._checkout(distrito="cercado de lima")
        pedido = Pedido.objects.get()
        self.assertFalse(pedido.envio_por_acordar)
        self.assertEqual(pedido.total, Decimal("300.00"))

    def test_envio_fuera_por_acordar(self):
        self._agregar(od_esf="-1")
        self._checkout(distrito="Miraflores")
        pedido = Pedido.objects.get()
        self.assertTrue(pedido.envio_por_acordar)
        self.assertEqual((pedido.costo_envio, pedido.total), (Decimal("0"), Decimal("300.00")))
        resp = self.client.get(reverse("pago", args=[pedido.codigo]))
        self.assertContains(resp, "Por acordar")

    @override_settings(COSTO_ENVIO_FUERA="20")
    def test_envio_fuera_con_tarifa(self):
        self._agregar(od_esf="-1")
        self._checkout(distrito="San Isidro")
        pedido = Pedido.objects.get()
        self.assertFalse(pedido.envio_por_acordar)
        self.assertEqual(pedido.total, Decimal("320.00"))

    def test_checkout_muestra_mapa_y_datos_de_envio(self):
        self._agregar(od_esf="-1")
        resp = self.client.get(reverse("checkout"))
        self.assertContains(resp, 'id="mapa-direccion"')
        self.assertContains(resp, 'id="datos-envio"')
        self.assertContains(resp, '<datalist id="distritos-lima">')

    def test_correo_con_montura_y_lunas_separadas(self):
        from django.core import mail
        from . import notificaciones
        self._agregar(od_esf="-3.00", oi_esf="-1.00")
        self._checkout(distrito="Miraflores")
        pedido = Pedido.objects.get()
        pedido.estado = "pagado"
        pedido.tarjeta = "Visa ****1111"
        pedido.save()
        with override_settings(EMAIL_HOST="smtp.test", EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                               VENTAS_EMAIL="ventas@opticaic.com"):
            notificaciones._correos(pedido)
        cliente = mail.outbox[0]
        html = cliente.alternatives[0][0]
        self.assertIn("1 × Montura test", html)
        self.assertIn("S/ 200.00", html)
        self.assertIn("1 × Lunas Filtro de luz azul · Resina 1.56 · Para ver de lejos", html)
        self.assertIn("S/ 100.00", html)
        self.assertIn("No incluido", html)
        self.assertIn("Lunas Filtro de luz azul · Resina 1.56 · Para ver de lejos: S/ 100.00", cliente.body)
        ventas = mail.outbox[1].body
        self.assertIn("google.com/maps", ventas)
        self.assertIn("OD Serie I S/ 50.00", ventas)

    def test_ficha_incluye_configurador(self):
        from django.core.files.base import ContentFile
        self.montura.imagenF.save("m.jpg", ContentFile(b"x"), save=False)
        Producto.objects.filter(pk=self.montura.pk).update(imagenF=self.montura.imagenF.name)
        resp = self.client.get(self.montura.get_absolute_url())
        self.assertContains(resp, 'id="lunas-config"')
        self.assertContains(resp, 'js/lunas.js')
        self.assertContains(resp, "Comprar solo la montura")


@override_settings(STORAGES=STORAGES_TEST, CULQI_PUBLIC_KEY="pk_test_x", CULQI_SECRET_KEY="sk_test_x",
                   CULQI_YAPE=False, COSTO_ENVIO="0", COSTO_ENVIO_FUERA="", ENVIO_GRATIS_DESDE="0",
                   SITE_URL="http://testserver")
class SoloLunasYColoresTests(BaseTienda):
    def setUp(self):
        super().setUp()
        self.transitions = TratamientoLuna.objects.get(nombre="Transitions Gen S")

    def _color(self, nombre):
        return self.transitions.colores.get(nombre=nombre)

    def test_transitions_tiene_8_colores_y_estilo_cuesta_50_por_ojo(self):
        from tiendaweb.cotizador import cotizar
        self.assertEqual(self.transitions.colores.count(), 8)
        receta = {"modo": "ahora", "od_esf": "-1.00", "oi_esf": "-1.00"}
        gris = cotizar(self.montura, "lejos", self.transitions.id, self.resina.id, receta, self._color("Gris").id)
        zafiro = cotizar(self.montura, "lejos", self.transitions.id, self.resina.id, receta, self._color("Zafiro").id)
        self.assertEqual(gris["total"], Decimal("450.00"))     # 225 x 2
        self.assertEqual(zafiro["total"], Decimal("550.00"))   # (225 + 50) x 2
        self.assertIn("zafiro", zafiro["nombre"])

    def test_color_obligatorio_si_el_tipo_tiene_colores(self):
        from tiendaweb.cotizador import LunaNoDisponible, cotizar
        with self.assertRaises(LunaNoDisponible):
            cotizar(self.montura, "lejos", self.transitions.id, self.resina.id, {"modo": "despues"})
        otro = TratamientoLuna.objects.get(nombre="Fotocromática").colores.first()
        with self.assertRaises(LunaNoDisponible):
            cotizar(self.montura, "lejos", self.transitions.id, self.resina.id, {"modo": "despues"}, otro.id)

    def test_comprar_solo_lunas_hasta_el_pedido(self):
        self.client.post(reverse("carrito_agregar"), {
            "solo_lunas": "1", "uso": "multifocal_digital", "tratamiento_id": self.transitions.id,
            "material_id": self.resina.id, "color_id": self._color("Zafiro").id, "receta_modo": "ahora",
            "od_esf": "+1.00", "oi_esf": "+1.00", "add": "+2.00"})
        resp = self.client.get(reverse("carrito"))
        item = resp.context["items"][0]
        self.assertTrue(item["es_solo_lunas"])
        self.assertEqual((item["precio_producto"], item["total"]), (Decimal("0"), Decimal("1220.00")))  # (560+50) x 2
        self.assertContains(resp, "Trae tu montura")
        self._checkout()
        guardado = Pedido.objects.get().items.get()
        self.assertEqual(guardado.producto_cod, "LUNAS")
        self.assertTrue(guardado.es_solo_lunas)
        self.assertEqual(guardado.luna_detalle["color"], "Zafiro")

    def test_solo_lunas_sin_elegir_no_se_agrega(self):
        self.client.post(reverse("carrito_agregar"), {"solo_lunas": "1"})
        self.assertEqual(self.client.session.get("carrito") or [], [])

    def test_catalogo_y_filtros(self):
        resp = self.client.get(reverse("lunas_catalogo"))
        self.assertEqual(len(resp.context["tarjetas"]), 16)
        resp = self.client.get(reverse("lunas_catalogo"), {"tecnologia": "transitions"})
        self.assertEqual([t["luna"].nombre for t in resp.context["tarjetas"]], ["Transitions Gen S"])
        resp = self.client.get(reverse("lunas_catalogo"), {"tipo": "multifocal_digital", "marca": ["reveal", "xyleris"]})
        self.assertEqual({t["luna"].nombre for t in resp.context["tarjetas"]}, {"Reveal", "Xyleris"})
        resp = self.client.get(reverse("lunas_catalogo"), {"color": "zafiro"})
        self.assertEqual(len(resp.context["tarjetas"]), 1)

    def test_ficha_de_luna_con_configurador(self):
        from tiendaweb.models import LunaCatalogo
        luna = LunaCatalogo.objects.get(nombre="Transitions Gen S")
        resp = self.client.get(luna.get_absolute_url())
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'id="lunas-preset"')
        self.assertContains(resp, 'name="solo_lunas"')
        self.assertContains(resp, "Zafiro")

    def test_menu_lunas_en_la_cabecera(self):
        resp = self.client.get(reverse("lunas_catalogo"))
        self.assertContains(resp, 'id="icn-p4"')
        self.assertContains(resp, "Comprar solo lunas para tu montura")

    def test_filtros_de_uso_e_indice(self):
        resp = self.client.get(reverse("lunas_catalogo"), {"uso": "sol"})
        self.assertEqual({t["luna"].nombre for t in resp.context["tarjetas"]},
                         {"Fotocromática", "Filtro azul + fotocromática", "Transitions Gen S", "Pentax Sensity"})
        resp = self.client.get(reverse("lunas_catalogo"), {"material": "ai-174"})
        self.assertEqual([t["luna"].nombre for t in resp.context["tarjetas"]], ["Alto índice 1.74"])
        resp = self.client.get(reverse("lunas_catalogo"), {"material": "alto-indice"})   # enlace antiguo
        self.assertEqual(len(resp.context["tarjetas"]), 3)
        resp = self.client.get(reverse("lunas_catalogo"))
        self.assertContains(resp, "?uso=computadora")
        self.assertContains(resp, "?tratamiento=hidrofobico")
        self.assertNotContains(resp, "?marca=transitions")


@override_settings(STORAGES=STORAGES_TEST, CULQI_PUBLIC_KEY="pk_live_x", CULQI_SECRET_KEY="sk_live_x",
                   CULQI_YAPE=True, COSTO_ENVIO="0", COSTO_ENVIO_FUERA="", ENVIO_GRATIS_DESDE="0",
                   SITE_URL="http://testserver")
class PedidoUnicoYYapeTests(BaseTienda):
    def test_volver_al_checkout_reutiliza_el_pedido(self):
        self._agregar_montura_con_luna()
        self._checkout()
        primero = Pedido.objects.get()
        self.client.post(reverse("carrito_agregar"), {"producto_id": self.contacto.id, "cantidad": 1})
        self._checkout(distrito="Miraflores")
        self.assertEqual(Pedido.objects.count(), 1)
        pedido = Pedido.objects.get()
        self.assertEqual((pedido.pk, pedido.numero), (primero.pk, primero.numero))
        self.assertEqual(pedido.items.count(), 2)
        self.assertEqual(pedido.distrito, "Miraflores")

    def test_pedido_pagado_no_se_reutiliza(self):
        self._agregar_montura_con_luna()
        self._checkout()
        Pedido.objects.update(estado="pagado")
        self._agregar_montura_con_luna()
        self._checkout()
        self.assertEqual(Pedido.objects.count(), 2)

    def test_motivo_si_yape_no_aparece(self):
        self._agregar_montura_con_luna()
        self._checkout()
        pedido = Pedido.objects.get()
        rechazo = mock.Mock(status_code=400, json=lambda: {"merchant_message": "Comercio sin Yape habilitado"})
        with mock.patch("requests.post", return_value=rechazo):
            resp = self.client.get(reverse("pago", args=[pedido.codigo]))
        self.assertEqual(resp.context["culqi_orden"], "")
        pedido.refresh_from_db()
        self.assertIn("Comercio sin Yape habilitado", pedido.mensaje_error)


@override_settings(STORAGES=STORAGES_TEST, SITE_URL="http://testserver")
class LiquidacionTests(BaseTienda):
    PROMO = "50% en el 2do par</"     # etiqueta de la promoción (no la nota de /liquidacion/)

    def _producto(self, cod, venta, anterior=None, **extra):
        datos = dict(cod=cod, tipo="Monturas oftálmicas", descripcion=f"Montura {cod}", precio_venta=Decimal(venta),
                     precio_anterior=Decimal(anterior) if anterior else None, stock=1, activo=True,
                     imagenF="productos/x.jpg")
        datos.update(extra)
        return Producto.objects.create(**datos)

    def _hoy(self, *fecha):
        return mock.patch("store.views.timezone.localdate", return_value=datetime.date(*fecha))

    def setUp(self):
        super().setUp()
        # La campaña solo muestra los códigos de store/liquidacion.py: aquí se usa una lista de prueba
        codigos = {"L1", "L2", "N1", "N2", "N3", "X1", "X2", "X3", "X4", *(f"P{i}" for i in range(30))}
        parche = mock.patch("store.liquidacion.CODIGOS_LIQUIDACION", codigos)
        parche.start()
        self.addCleanup(parche.stop)
        self.rebajada = self._producto("L1", "100", "200")
        self.solar = self._producto("L2", "150", "200", tipo="Monturas Solares")
        self.normal = self._producto("N1", "300")

    def test_solo_monturas_rebajadas_y_visibles(self):
        self._producto("N2", "300", "300")
        self._producto("N3", "300", "250")
        self._producto("X1", "100", "200", stock=0)
        self._producto("X2", "100", "200", activo=False)
        self._producto("X3", "100", "200", imagenF="")
        self._producto("X4", "100", "200", tipo="Lentes de Contacto")
        resp = self.client.get("/liquidacion/")
        self.assertEqual([p.cod for p in resp.context["products"]], ["L1", "L2"])   # mayor descuento primero
        self.assertEqual(resp.context["max_dcto"], 50)
        self.assertNotContains(resp, self.PROMO)

    def test_sin_barra_final_conserva_parametros_de_anuncios(self):
        resp = self.client.get("/liquidacion?utm_source=flyer", follow=True)
        self.assertEqual(resp.redirect_chain, [("/liquidacion/?utm_source=flyer", 301)])
        self.assertEqual(resp.status_code, 200)

    def test_se_vacia_al_devolver_precios(self):
        Producto.objects.filter(pk=self.rebajada.pk).update(precio_venta=200, precio_anterior=None)
        Producto.objects.filter(pk=self.solar.pk).update(precio_venta=200, precio_anterior=200)
        resp = self.client.get("/liquidacion/")
        self.assertContains(resp, "no hay monturas en liquidación")
        self.assertContains(resp, "noindex, follow")
        with self._hoy(2026, 12, 25):
            self.assertNotContains(self.client.get("/"), reverse("liquidacion"))

    def test_paginacion(self):
        for i in range(30):
            self._producto(f"P{i}", "100", "150")
        self.assertEqual(len(self.client.get("/liquidacion/").context["products"]), 24)
        self.assertEqual(len(self.client.get("/liquidacion/?page=2").context["products"]), 8)
        self.assertEqual(self.client.get("/liquidacion/?page=3").status_code, 404)

    def test_banner_del_inicio_solo_hasta_el_31(self):
        with self._hoy(2026, 12, 31):
            self.assertContains(self.client.get("/"), 'class="ich-liq"')
        with self._hoy(2027, 1, 1):
            resp = self.client.get("/")
            self.assertNotContains(resp, 'class="ich-liq"')
            self.assertContains(resp, "Ver todas las monturas en liquidación (2)")
            self.assertNotContains(self.client.get("/liquidacion/"), "fin de año")

    def test_promo_2do_par_oculta_solo_en_liquidacion(self):
        self.assertNotContains(self.client.get(self.rebajada.get_absolute_url()), self.PROMO)
        self.assertNotContains(self.client.get(self.solar.get_absolute_url()), self.PROMO)
        self.assertContains(self.client.get(self.normal.get_absolute_url()), self.PROMO)
        # catálogos: oftálmicos tiene 1 normal y 1 rebajada; sol solo tiene la rebajada
        self.assertContains(self.client.get("/lentes-oftalmicos/"), self.PROMO, count=1)
        self.assertNotContains(self.client.get("/lentes-de-sol/"), self.PROMO)


class FotoMonturaTests(TestCase):
    def test_encuadra_solo_fotos_de_cloudinary(self):
        from store.templatetags.myapp_extras import foto_montura
        url = "https://res.cloudinary.com/demo/image/upload/v1/productos/rb.jpg"
        self.assertEqual(
            foto_montura(url),
            "https://res.cloudinary.com/demo/image/upload/e_trim:10/c_pad,w_640,h_480,b_white/f_auto,q_auto/v1/productos/rb.jpg")
        self.assertIn("w_1200,h_900", foto_montura(url, "ficha"))
        self.assertEqual(foto_montura("/media/rb.jpg"), "/media/rb.jpg")
        self.assertEqual(foto_montura(None), "")


MEDICION_ON = dict(META_PIXEL_ID="111222333", META_CAPI_TOKEN="tok_secreto", GA4_ID="G-ABC123", GOOGLE_ADS_ID="AW-999",
                   GOOGLE_ADS_COMPRA_LABEL="AW-999/EtiQ-1", TIKTOK_PIXEL_ID="C4ABC", META_TEST_EVENT_CODE="",
                   META_API_VERSION="v26.0")


@override_settings(STORAGES=STORAGES_TEST, CULQI_PUBLIC_KEY="pk_test_x", CULQI_SECRET_KEY="sk_test_x", CULQI_YAPE=False,
                   COSTO_ENVIO="15", ENVIO_GRATIS_DESDE="0", SITE_URL="http://testserver", **MEDICION_ON)
class MedicionTests(BaseTienda):
    def _eventos(self, resp):
        m = re.search(r'<script id="medicion-eventos" type="application/json">(.*?)</script>', resp.content.decode())
        return json.loads(m.group(1)) if m else None

    def _pagar(self, permiso="todas", meta=None):
        """Paga el último pedido. Devuelve (pedido, llamadas a Meta)."""
        if permiso:
            self.client.cookies["ic_cookies"] = permiso
        self.client.cookies["_fbp"] = "fb.1.1.2"
        pedido = Pedido.objects.latest("pk")
        cargo = {"object": "charge", "id": "chr_1", "source": {}}
        a_meta = []

        def falso_post(url, **kwargs):   # Culqi y Meta usan el mismo módulo requests
            if "graph.facebook.com" in url:
                a_meta.append((url, kwargs["json"]))
                if isinstance(meta, Exception):
                    raise meta
                return meta or mock.Mock(status_code=200)
            return mock.Mock(status_code=201, json=lambda: cargo)

        with mock.patch("requests.post", side_effect=falso_post), self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(reverse("pago_cargo", args=[pedido.codigo]), json.dumps({"token": "tkn"}),
                                    content_type="application/json", HTTP_USER_AGENT="Navegador",
                                    HTTP_X_FORWARDED_FOR="190.1.2.3, 10.0.0.1")
        self.assertTrue(resp.json()["ok"])
        pedido.refresh_from_db()
        return pedido, a_meta

    def test_recorrido_completo(self):
        Producto.objects.filter(pk=self.montura.pk).update(imagenF="productos/x.jpg", marca="Ray-Ban")
        self.montura.refresh_from_db()
        ficha = self._eventos(self.client.get(self.montura.get_absolute_url()))
        self.assertEqual([(e["evento"], e["valor"], e["items"][0]["id"]) for e in ficha], [("ver_producto", 200.0, "M1")])

        self._agregar_montura_con_luna()
        agregado = self._eventos(self.client.get(reverse("carrito")))
        self.assertEqual([(e["evento"], e["valor"]) for e in agregado], [("agregar_carrito", 300.0)])  # montura + lunas
        self.assertEqual(self._eventos(self.client.get(reverse("carrito"))), [])                       # una sola vez

        inicio = self._eventos(self.client.get(reverse("checkout")))
        self.assertEqual([(e["evento"], e["valor"]) for e in inicio], [("iniciar_checkout", 300.0)])
        self.assertEqual(self._eventos(self.client.post(reverse("checkout"), {})), [])                 # con errores no repite
        pago = self._eventos(self.client.get(self._checkout().url))
        self.assertEqual([(e["evento"], e["valor"]) for e in pago], [("datos_pago", 315.0)])

        pedido, _ = self._pagar()
        url = reverse("pedido_confirmado", args=[pedido.codigo])
        resp = self.client.get(url)
        compra, = self._eventos(resp)
        self.assertEqual((compra["evento"], compra["valor"], compra["pedido"]), ("compra", 315.0, pedido.numero))
        self.assertNotIn("-1.25", json.dumps(compra))
        self.assertNotIn("azul", json.dumps(compra).lower())
        self.assertEqual(self._eventos(self.client.get(url)), [])   # recargar no cuenta otra venta

    def test_compra_desde_el_servidor(self):
        self._agregar_montura_con_luna()
        self._checkout()
        pedido, a_meta = self._pagar()
        (url, cuerpo), = a_meta
        self.assertEqual(url, "https://graph.facebook.com/v26.0/111222333/events")
        self.assertNotIn("test_event_code", cuerpo)
        evento, = cuerpo["data"]
        self.assertEqual((evento["event_name"], evento["event_id"]), ("Purchase", pedido.numero))
        self.assertEqual(evento["custom_data"]["value"], 315.0)
        self.assertEqual(evento["custom_data"]["currency"], "PEN")
        self.assertEqual(evento["custom_data"]["content_ids"], ["M1"])
        usuario = evento["user_data"]
        self.assertEqual(usuario["em"], [hashlib.sha256(b"ana@example.com").hexdigest()])
        self.assertEqual(usuario["ph"], [hashlib.sha256(b"51999888777").hexdigest()])
        self.assertEqual((usuario["client_ip_address"], usuario["client_user_agent"], usuario["fbp"]),
                         ("190.1.2.3", "Navegador", "fb.1.1.2"))
        self.assertNotIn("fbc", usuario)
        for privado in ("ana@example.com", "999888777", "-1.25", "azul", "12345678"):
            self.assertNotIn(privado, json.dumps(evento).lower())
        self.assertEqual(pedido.resultado_medicion, "Meta: compra enviada")

    def test_sin_permiso_no_se_envia(self):
        for permiso in (None, "necesarias"):
            self._agregar_montura_con_luna()
            self._checkout()
            pedido, a_meta = self._pagar(permiso)
            self.assertEqual(a_meta, [])
            self.assertIn("no aceptó", pedido.resultado_medicion)

    def test_un_fallo_de_meta_no_afecta_el_pago(self):
        rechazo = mock.Mock(status_code=400, json=lambda: {"error": {"message": "Token tok_secreto inválido"}})
        for meta, texto in ((requests.ConnectionError("x"), "ConnectionError"), (rechazo, "HTTP 400 Token *** inválido")):
            self._agregar_montura_con_luna()
            self._checkout()
            pedido, _ = self._pagar(meta=meta)
            self.assertEqual(pedido.estado, "pagado")
            self.assertIn(texto, pedido.resultado_medicion)

    def test_token_secreto_no_llega_al_navegador(self):
        resp = self.client.get("/politica-de-cookies/")
        self.assertContains(resp, "medicion.js")
        self.assertContains(resp, '"ads_compra": "EtiQ-1"')
        self.assertContains(resp, "_fbp")
        self.assertNotContains(resp, "tok_secreto")

    @override_settings(META_PIXEL_ID="", GA4_ID="", GOOGLE_ADS_ID="", TIKTOK_PIXEL_ID="")
    def test_sin_variables_no_carga_nada(self):
        self._agregar_montura_con_luna()
        resp = self.client.get("/politica-de-cookies/")
        self.assertNotContains(resp, "medicion-config")
        self.assertContains(resp, "Por ahora no usamos cookies de analítica")
        self.assertNotIn("medicion_eventos", self.client.session)
        self._checkout()
        pedido, a_meta = self._pagar()
        self.assertEqual(a_meta, [])
        self.client.get(reverse("pedido_confirmado", args=[pedido.codigo]))
        pedido.refresh_from_db()
        self.assertFalse(pedido.compra_medida)

    def test_feed_de_productos(self):
        def crear(cod, **extra):
            datos = dict(cod=cod, tipo="Monturas oftálmicas", descripcion=f'Montura "{cod}", negra', marca="Emporio",
                         precio_venta=Decimal("100"), stock=1, activo=True, imagenF="productos/x.jpg")
            Producto.objects.create(**{**datos, **extra})
        crear("F1", precio_anterior=Decimal("250"), imagenD="productos/d.jpg", imagenL="productos/l.jpg")
        crear("F2", tipo="Monturas Solares", precio_anterior=Decimal("80"), marca="Otros")
        crear("SIN_STOCK", stock=0)
        crear("SIN_FOTO", imagenF="")
        crear("INACTIVO", activo=False)
        crear("SIN_PRECIO", precio_venta=None)
        resp = self.client.get("/feed/productos.csv")
        self.assertIn("text/csv", resp["Content-Type"])
        filas = {f["id"]: f for f in csv.DictReader(io.StringIO(resp.content.decode()))}
        self.assertEqual(set(filas), {"F1", "F2"})
        f1, f2 = filas["F1"], filas["F2"]
        self.assertEqual((f1["price"], f1["sale_price"]), ("250.00 PEN", "100.00 PEN"))
        self.assertEqual((f2["price"], f2["sale_price"]), ("100.00 PEN", ""))
        self.assertEqual((f1["brand"], f2["brand"]), ("Emporio Armani", "Genérico"))
        self.assertEqual((f1["google_product_category"], f2["google_product_category"]), ("524", "178"))
        self.assertEqual(f1["title"], 'Montura "F1", negra')
        self.assertEqual(len(f1["additional_image_link"].split(",")), 2)
        self.assertTrue(f1["link"].startswith("http://testserver/"))

    def test_foto_del_feed_sin_comas(self):
        from store.templatetags.myapp_extras import foto_anuncio
        foto = foto_anuncio("http://res.cloudinary.com/demo/image/upload/v1/productos/rb.jpg")
        self.assertTrue(foto.startswith("https://res.cloudinary.com/demo/image/upload/e_trim:10/c_pad%2Cw_900"))
        self.assertNotIn(",", foto)
