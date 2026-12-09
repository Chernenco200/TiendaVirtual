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

Variables a configurar (los datos los da tu proveedor de correo):

| Variable | Ejemplo |
|---|---|
| `EMAIL_HOST` | `smtp.gmail.com` (Google Workspace), `smtp.zoho.com` (Zoho), `mail.opticaic.com` (cPanel) |
| `EMAIL_PORT` | `587` (o `465`) |
| `EMAIL_USE_TLS` / `EMAIL_USE_SSL` | `1` / `0` para el puerto 587; `0` / `1` para el 465 |
| `EMAIL_HOST_USER` | `ventas@opticaic.com` |
| `EMAIL_HOST_PASSWORD` | la contraseña (con Google o Zoho, una "contraseña de aplicación") |
| `DEFAULT_FROM_EMAIL` | `Óptica IC <ventas@opticaic.com>` |
| `VENTAS_EMAIL` | `ventas@opticaic.com,jefe@opticaic.com` |

Si `EMAIL_HOST` está vacío, no se envían correos y el resto funciona igual.

## Bot de WhatsApp

Cuando un pago se confirma, la web hace un `POST` a `BOT_WEBHOOK_URL` con un JSON que trae
los datos del pedido y dos textos listos para enviar: `mensaje_cliente` y `mensaje_ventas`.
También incluye `numeros_ventas`, el celular del cliente en formato `51XXXXXXXXX` y el
detalle de los productos. Si defines `BOT_WEBHOOK_TOKEN`, va en la cabecera
`Authorization: Bearer ...`.

Para conectarlo hay que saber cómo recibe mensajes tu bot. Mientras tanto hay otra opción:
como el bot usa la misma base de datos, puede leer directamente la tabla `web_pedido`
(los pedidos con `estado = 'pagado'` y `whatsapp_enviado = false`) y marcarlos como enviados.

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
