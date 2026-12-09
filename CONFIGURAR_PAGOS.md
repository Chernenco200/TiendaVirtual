# Carrito con lunas y pasarela de pago (Culqi + Yape + Mercado Pago)

## Qué se agregó

| Parte | Dónde |
|---|---|
| Carrito en el servidor (sesión, sin login) | `store/carrito.py`, página `/carrito/` |
| Opciones de lunas con precio adicional | Modelo `TipoLuna` (admin: **Tipos de lunas**) |
| Receta (OD/OI, ADD, DIP) o "la envío por WhatsApp" | Ficha del producto, se guarda en el pedido |
| Checkout con datos del cliente y entrega | `/checkout/` |
| Pago con tarjeta o Yape (Culqi Checkout v4 + 3D Secure) | `/pago/<código>/`, `store/pagos.py`, `static/js/pago.js` |
| Mercado Pago Checkout Pro (como GMO): Yape, PagoEfectivo, banca, agentes, tarjeta | `store/mercadopago.py`, webhook `/pagos/mercadopago/webhook/` |
| Pedidos y lunas (tablas propias `web_*`) | App nueva `tiendaweb/` (admin: **Pedidos**, **Tipos de lunas**) |
| Correo de confirmación al cliente y aviso a ventas | `store/notificaciones.py`, `store/templates/emails/` |
| Aviso al bot de WhatsApp (cliente y ventas) | `store/notificaciones.py` (`BOT_WEBHOOK_URL`) |
| Pruebas automáticas | `python manage.py test store` |

El antiguo carrito `minicart.js` (que no tenía pago) se quitó del menú y de las fichas.
Los botones "Agregar al carrito" ahora usan el carrito nuevo. En monturas oftálmicas el
botón del catálogo lleva a la ficha para elegir las lunas.

## Los dos medios de pago

En la página de pago el cliente ve una lista "¿Cómo quieres pagar?" con las opciones que
tengas configuradas (puedes activar una o las dos):

1. **Tarjeta o Yape (Culqi):** el cliente paga sin salir de tu web. Con Yape ingresa su
   celular y el código de aprobación de la app Yape. Requiere tener Yape activado en tu
   cuenta Culqi (se solicita a Culqi).
2. **Mercado Pago:** es lo mismo que usa GMO Perú. El cliente va a la página de Mercado Pago
   y elige Yape, PagoEfectivo, banca por internet / agentes (BCP, BBVA, Interbank) o tarjeta.
   Al terminar vuelve a tu web. Los pagos en efectivo (PagoEfectivo / agentes) se confirman
   más tarde por el *webhook*; mientras tanto el pedido queda en "Pago en proceso".

El estado de cada pago se confirma siempre con la API de la pasarela, nunca con lo que dice
el navegador, y se verifica que el monto coincida con el pedido.

## Pasos para activarlo

1. **Crear la cuenta**: regístrate en https://culqi.com (necesitas RUC). En el panel
   (CulqiPanel) ve a **Desarrollo > API Keys** y copia las llaves de **integración (prueba)**:
   `pk_test_...` y `sk_test_...`.

2. **Configurar variables en Heroku** (Settings > Config Vars), o con la terminal:

   ```bash
   heroku config:set CULQI_PUBLIC_KEY=pk_test_xxxxx CULQI_SECRET_KEY=sk_test_xxxxx
   # Mercado Pago (opcional, como GMO):
   heroku config:set MERCADOPAGO_ACCESS_TOKEN=APP_USR-xxxxx
   heroku config:set MERCADOPAGO_WEBHOOK_SECRET=xxxxx   # clave secreta de Webhooks
   heroku config:set CULQI_YAPE=0   # solo si tu cuenta Culqi aún no tiene Yape
   # Opcionales:
   heroku config:set COSTO_ENVIO=15            # soles por envío a domicilio (0 = gratis)
   heroku config:set ENVIO_GRATIS_DESDE=300    # envío gratis desde este monto (0 = nunca)
   heroku config:set WHATSAPP_TIENDA=51952305913
   ```

   **Nunca** escribas la llave secreta (`sk_...`) en el código ni la compartas.

   **Mercado Pago:** crea tu cuenta en https://www.mercadopago.com.pe, entra a
   **Tus integraciones > Crear aplicación** (tipo "Pagos online", Checkout Pro) y copia el
   *Access Token*. En la misma aplicación ve a **Webhooks > Configurar notificaciones**,
   pon la URL `https://opticaic.com/pagos/mercadopago/webhook/`, marca el evento **Pagos**
   y copia la *clave secreta* en `MERCADOPAGO_WEBHOOK_SECRET`.

3. **Crear SOLO las tablas nuevas** (lee esto con calma):

   ```bash
   heroku run python manage.py migrate tiendaweb
   ```

   - Escribe `migrate tiendaweb`, **no** `migrate` a secas.
   - `tiendaweb` es una app aparte, y su migración no depende de ninguna otra. Este comando
     solo crea 3 tablas nuevas: `web_pedido`, `web_pedido_item` y `web_tipo_luna`. También
     carga 6 tipos de lunas de ejemplo. No modifica ni borra ninguna tabla existente.
   - El SQL exacto que se ejecuta está en `docs/sql_tiendaweb_0001.sql`, para que lo revises
     antes. También puedes verlo con `heroku run python manage.py sqlmigrate tiendaweb 0001`.
   - **Por qué no `migrate` a secas:** las migraciones antiguas de la app `store`
     (0001 a 0007) tratan la tabla de productos como si fuera de esta web. Si nunca se
     aplicaron en tu base, `migrate` a secas intentaría crear tablas viejas y renombrar
     `core_producto`. Para comprobar en qué estado están:
     `heroku run python manage.py showmigrations store`. En cualquier caso, `migrate tiendaweb`
     no las ejecuta.
   - Haz un respaldo antes, por precaución: `heroku pg:backups:capture`.

4. **Revisar los precios de las lunas** en `/admin/tiendaweb/tipoluna/`. Los precios cargados
   son solo de ejemplo. Puedes editar, desactivar o agregar opciones, y elegir si aplican a
   monturas oftálmicas, solares o ambas.

5. **Probar con tarjetas de prueba** de Culqi (en su documentación: https://docs.culqi.com,
   sección "Tarjetas de prueba"). Mientras uses llaves `pk_test`, la página de pago muestra el
   aviso "Modo de prueba" y no se cobra dinero real. En Mercado Pago, prueba con
   **cuentas de prueba** (Tus integraciones > Cuentas de prueba). Ojo: Mercado Pago no envía
   webhooks de pagos de prueba; usa "Simular notificación" en el panel de Webhooks.

6. **Pasar a producción**: cuando Culqi active tu comercio, cambia las variables por las
   llaves de producción `pk_live_...` y `sk_live_...`. No hay que cambiar código.

## Probar en tu computadora sin llaves

Con `DEBUG=1` y sin llaves de Culqi ni de Mercado Pago, la página de pago muestra el botón **"Simular pago
aprobado"** para recorrer todo el flujo. Ese botón no existe en producción (`DEBUG` apagado)
ni cuando hay llaves configuradas.

## Correo de confirmación (desde @opticaic.com)

Cuando un pago se confirma, se envían dos correos:

- **Al cliente:** pago aprobado, resumen, dirección de entrega y "¿Qué sigue?". Si eligió
  enviar la receta después, el correo se la pide.
- **Al equipo de ventas** (`VENTAS_EMAIL`): todos los datos, incluida la receta.

### Configuración con Google Workspace (tu caso)

1. Entra a la cuenta que enviará los correos (por ejemplo `ventas@opticaic.com`).
2. Activa la **verificación en 2 pasos**: https://myaccount.google.com/security
   (si no aparece, el administrador de Google Workspace debe permitirla en
   admin.google.com > Seguridad > Verificación en 2 pasos).
3. Crea una **contraseña de aplicación**: https://myaccount.google.com/apppasswords
   (nombre: "Web Óptica IC"). Google muestra 16 letras: cópialas sin espacios.
4. En Heroku:

   ```bash
   heroku config:set EMAIL_HOST=smtp.gmail.com EMAIL_PORT=587 EMAIL_USE_TLS=1 \
     EMAIL_HOST_USER=ventas@opticaic.com EMAIL_HOST_PASSWORD=abcdefghijklmnop \
     "DEFAULT_FROM_EMAIL=Óptica IC <ventas@opticaic.com>" \
     VENTAS_EMAIL=ventas@opticaic.com
   ```

   Usa la contraseña de aplicación, **no** tu contraseña normal. Google permite unos
   2.000 correos al día por cuenta, más que suficiente para la tienda.

Si `EMAIL_HOST` está vacío, no se envían correos y el resto funciona igual.

## WhatsApp automático (cliente y equipo de ventas)

Hay dos formas. Basta con configurar una.

### Opción A (recomendada): directo con la API oficial de Meta

Si tu bot usa la API de Meta (WhatsApp Cloud API), la web puede enviar los mensajes con el
mismo número y el mismo token, sin tocar el bot.

**Paso 1: averigua si tu bot usa Meta.** Revisa la configuración de tu sistema de facturación
(archivo `.env`, Config Vars de Heroku o `settings.py`). Si encuentras algo como
`WHATSAPP_TOKEN` / `ACCESS_TOKEN` (empieza con `EAA...`) y `PHONE_NUMBER_ID` (un número
largo), entonces sí usa Meta y esos son los dos datos que necesitas. También puedes verlos en
https://developers.facebook.com > Mis apps > tu app > **WhatsApp > Configuración de la API**,
donde aparece el **Identificador del número de teléfono**.

**Paso 2: el token.** El token temporal de la página de pruebas dura solo 24 horas. Usa un
token **permanente**: en https://business.facebook.com > Configuración del negocio >
**Usuarios del sistema**, crea uno (rol Administrador), asígnale tu app y la cuenta de
WhatsApp, y genera un token con los permisos `whatsapp_business_messaging` y
`whatsapp_business_management`. Si tu bot ya funciona hace tiempo, probablemente ya
tiene uno así.

**Paso 3: crea 2 plantillas** en WhatsApp Manager
(https://business.facebook.com/wa/manage/message-templates/), categoría **Utilidad**,
idioma **Español**. Meta exige plantillas aprobadas para escribir primero al cliente.
Copia los textos tal cual:

- Nombre `pedido_confirmado`:

  > Hola {{1}}, confirmamos el pago de tu pedido {{2}} por S/ {{3}} en Óptica IC. {{4}} Gracias por tu compra.

  Ejemplos que pide Meta: `Ana`, `IC-000123`, `319.00`,
  `Te avisaremos por aquí cuando tu pedido salga a despacho.`

- Nombre `nueva_venta_web`:

  > Nueva venta web {{1}} por S/ {{2}}. Cliente: {{3}}, celular {{4}}. Entrega: {{5}}. Productos: {{6}}. Revisa el pedido en el panel de administración.

  Ejemplos: `IC-000123`, `319.00 (Visa ****1111)`, `Ana Pérez`, `999888777`,
  `Envío a domicilio - Miraflores`, `1 x Montura Nano + Monofocal con antirreflejo`

La aprobación suele tardar desde minutos hasta 1 día.

**Paso 4: variables en Heroku**

```bash
heroku config:set WHATSAPP_TOKEN=EAAxxxx WHATSAPP_PHONE_NUMBER_ID=1234567890 \
  VENTAS_WHATSAPP=51952305913,51999999999
# Solo si aprobaste las plantillas con otro idioma o nombre:
# heroku config:set WHATSAPP_IDIOMA=es WHATSAPP_PLANTILLA_CLIENTE=... WHATSAPP_PLANTILLA_VENTAS=...
```

`VENTAS_WHATSAPP` son los celulares del equipo que reciben el aviso, separados por coma.
Los mensajes llegan desde el número del bot. Cuando el cliente responde (por ejemplo,
enviando la foto de su receta), lo recibe tu bot como cualquier otro mensaje.

### Opción B: avisar a tu bot por una URL

Si tu bot tiene una URL para recibir avisos, configura `BOT_WEBHOOK_URL` (y, si quieres,
`BOT_WEBHOOK_TOKEN`). La web le envía un `POST` con los datos del pedido y dos textos listos:
`mensaje_cliente` y `mensaje_ventas`. Esta opción solo se usa si **no** configuraste la A.

También puedes hacer que el bot lea directamente la tabla `web_pedido` (pedidos con
`estado = 'pagado'` y `whatsapp_enviado = false`) y los marque como enviados.

Cada aviso (correo o WhatsApp) se envía una sola vez por pedido. Si alguno falló, en
**Pedidos** selecciona el pedido y usa la acción **"Reenviar avisos"**.

## Cómo atender un pedido

En `/admin/tiendaweb/pedido/` verás cada pedido con su estado (Pendiente, Pagado, Rechazado…),
los datos del cliente, la entrega, las lunas elegidas, la receta y el ID del cargo de Culqi.
Cambia el estado a "En preparación", "Enviado" o "Entregado" a medida que avances.

## Pendientes recomendados

- **Stock**: el pago no descuenta stock en `core_producto`, porque esa tabla la maneja tu
  sistema de facturación. Descuéntalo allí al confirmar la venta (o pide que se agregue aquí).
- **Comprobante electrónico** (boleta/factura SUNAT): sigue emitiéndose desde tu sistema
  de facturación.
