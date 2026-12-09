# Carrito con lunas y pasarela de pago (Culqi)

## Qué se agregó

| Parte | Dónde |
|---|---|
| Carrito en el servidor (sesión, sin login) | `store/carrito.py`, página `/carrito/` |
| Opciones de lunas con precio adicional | Modelo `TipoLuna` (admin: **Tipos de lunas**) |
| Receta (OD/OI, ADD, DIP) o "la envío por WhatsApp" | Ficha del producto, se guarda en el pedido |
| Checkout con datos del cliente y entrega | `/checkout/` |
| Pago con tarjeta (Culqi Checkout v4 + 3D Secure) | `/pago/<código>/`, `store/pagos.py`, `static/js/pago.js` |
| Pedidos | Modelos `Pedido` y `PedidoItem` (admin: **Pedidos**) |
| Pruebas automáticas | `python manage.py test store` |

El antiguo carrito `minicart.js` (que no tenía pago) se quitó del menú y de las fichas.
Los botones "Agregar al carrito" ahora usan el carrito nuevo. En monturas oftálmicas el
botón del catálogo lleva a la ficha para elegir las lunas.

## Por qué Culqi y no GMO

GMO Payment Gateway opera en Japón y no cobra en soles. Culqi funciona igual que GMO
(el formulario de tarjeta es de la pasarela, devuelve un *token* y el servidor hace el cobro
con la llave secreta), pero es peruano: cobra en **PEN**, acepta Visa, Mastercard, Amex y
Diners, soporta 3D Secure y deposita en cuentas de bancos peruanos.

## Pasos para activarlo

1. **Crear la cuenta**: regístrate en https://culqi.com (necesitas RUC). En el panel
   (CulqiPanel) ve a **Desarrollo > API Keys** y copia las llaves de **integración (prueba)**:
   `pk_test_...` y `sk_test_...`.

2. **Configurar variables en Heroku** (Settings > Config Vars), o con la terminal:

   ```bash
   heroku config:set CULQI_PUBLIC_KEY=pk_test_xxxxx CULQI_SECRET_KEY=sk_test_xxxxx
   # Opcionales:
   heroku config:set COSTO_ENVIO=15            # soles por envío a domicilio (0 = gratis)
   heroku config:set ENVIO_GRATIS_DESDE=300    # envío gratis desde este monto (0 = nunca)
   heroku config:set WHATSAPP_TIENDA=51952305913
   ```

   **Nunca** escribas la llave secreta (`sk_...`) en el código ni la compartas.

3. **Crear las tablas nuevas**:

   ```bash
   heroku run python manage.py migrate
   ```

   Esto crea `TipoLuna`, `Pedido` y `PedidoItem` y carga 6 tipos de lunas de ejemplo.
   **No modifica la tabla de productos** (`core_producto`) del sistema de facturación.

4. **Revisar los precios de las lunas** en `/admin/store/tipoluna/`. Los precios cargados
   son solo de ejemplo. Puedes editar, desactivar o agregar opciones, y elegir si aplican a
   monturas oftálmicas, solares o ambas.

5. **Probar con tarjetas de prueba** de Culqi (en su documentación: https://docs.culqi.com,
   sección "Tarjetas de prueba"). Mientras uses llaves `pk_test`, la página de pago muestra el
   aviso "Modo de prueba" y no se cobra dinero real.

6. **Pasar a producción**: cuando Culqi active tu comercio, cambia las variables por las
   llaves de producción `pk_live_...` y `sk_live_...`. No hay que cambiar código.

## Probar en tu computadora sin llaves

Con `DEBUG=1` y sin llaves de Culqi, la página de pago muestra el botón **"Simular pago
aprobado"** para recorrer todo el flujo. Ese botón no existe en producción (`DEBUG` apagado)
ni cuando hay llaves configuradas.

## Cómo atender un pedido

En `/admin/store/pedido/` verás cada pedido con su estado (Pendiente, Pagado, Rechazado…),
los datos del cliente, la entrega, las lunas elegidas, la receta y el ID del cargo de Culqi.
Cambia el estado a "En preparación", "Enviado" o "Entregado" a medida que avances.

## Pendientes recomendados

- **Stock**: el pago no descuenta stock en `core_producto`, porque esa tabla la maneja tu
  sistema de facturación. Descuéntalo allí al confirmar la venta (o pide que se agregue aquí).
- **Correo de confirmación**: el proyecto no tiene servidor de correo configurado. Si
  configuras `EMAIL_HOST` (por ejemplo con SendGrid), se puede enviar el resumen al cliente.
- **Yape / PagoEfectivo**: Culqi los ofrece, pero requieren crear "órdenes" en su API.
  Se puede agregar después. Por ahora solo está activo el pago con tarjeta.
- **Comprobante electrónico** (boleta/factura SUNAT): sigue emitiéndose desde tu sistema
  de facturación.
