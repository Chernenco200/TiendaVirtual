/*
 * Medición: Meta Pixel, Google Analytics 4, Google Ads y TikTok Pixel.
 * Se carga SOLO si la persona eligió "Aceptar todas" en el aviso de cookies (window.icCookies)
 * y solo las plataformas que tengan su identificador configurado en Heroku.
 * Los eventos los arma el servidor (store/medicion.py).
 */
(function () {
  function leer(id) {
    var el = document.getElementById(id);
    return el ? JSON.parse(el.textContent) : null;
  }
  var ID = leer('medicion-config');
  var eventos = leer('medicion-eventos') || [];
  if (!ID || !window.icCookies) return;

  var MONEDA = 'PEN';
  var activo = false;

  // Nombre del evento en cada plataforma
  var NOMBRES = {
    ver_producto:     { meta: 'ViewContent',      ga4: 'view_item',        tiktok: 'ViewContent' },
    agregar_carrito:  { meta: 'AddToCart',        ga4: 'add_to_cart',      tiktok: 'AddToCart' },
    iniciar_checkout: { meta: 'InitiateCheckout', ga4: 'begin_checkout',   tiktok: 'InitiateCheckout' },
    datos_pago:       { meta: 'AddPaymentInfo',   ga4: 'add_payment_info', tiktok: 'AddPaymentInfo' },
    // TikTok cambió el nombre de CompletePayment a Purchase
    compra:           { meta: 'Purchase',         ga4: 'purchase',         tiktok: 'Purchase' }
  };

  function script(src) {
    var s = document.createElement('script');
    s.async = true;
    s.src = src;
    document.head.appendChild(s);
  }

  // Cada plataforma va por separado: si una falla o está bloqueada, las demás siguen
  function intentar(f) { try { f(); } catch (e) { if (window.console) console.warn('Medición:', e); } }

  // ---------- Carga de cada plataforma + vista de página ----------
  function cargarMeta() {
    var n = window.fbq = function () {
      n.callMethod ? n.callMethod.apply(n, arguments) : n.queue.push(arguments);
    };
    if (!window._fbq) window._fbq = n;
    n.push = n; n.loaded = true; n.version = '2.0'; n.queue = [];
    script('https://connect.facebook.net/en_US/fbevents.js');
    // Sin eventos automáticos: así Meta no lee botones ni formularios (la receta es un dato de salud)
    window.fbq('set', 'autoConfig', false, ID.meta);
    window.fbq('init', ID.meta);
    window.fbq('track', 'PageView');
  }

  function cargarGoogle() {
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { window.dataLayer.push(arguments); };
    window.gtag('js', new Date());
    if (ID.ga4) {
      // Quita el código privado del pedido de la dirección (/pago/<código>/ -> /pago/)
      var opciones = { page_location: location.href.replace(/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}\/?/i, '') };
      if (depurar()) opciones.debug_mode = true;
      window.gtag('config', ID.ga4, opciones);
    }
    if (ID.ads) window.gtag('config', ID.ads);
    script('https://www.googletagmanager.com/gtag/js?id=' + (ID.ga4 || ID.ads));
  }

  function cargarTikTok() {
    window.TiktokAnalyticsObject = 'ttq';
    var ttq = window.ttq = window.ttq || [];
    ttq.methods = ['page', 'track', 'identify', 'instances', 'debug', 'on', 'off', 'once', 'ready', 'alias', 'group',
      'enableCookie', 'disableCookie', 'holdConsent', 'revokeConsent', 'grantConsent'];
    ttq.setAndDefer = function (obj, m) {
      obj[m] = function () { obj.push([m].concat(Array.prototype.slice.call(arguments, 0))); };
    };
    ttq.methods.forEach(function (m) { ttq.setAndDefer(ttq, m); });
    ttq.instance = function (id) {
      var e = ttq._i[id] || [];
      ttq.methods.forEach(function (m) { ttq.setAndDefer(e, m); });
      return e;
    };
    var url = 'https://analytics.tiktok.com/i18n/pixel/events.js';
    ttq._i = {}; ttq._i[ID.tiktok] = []; ttq._i[ID.tiktok]._u = url;
    ttq._t = {}; ttq._t[ID.tiktok] = +new Date();
    ttq._o = {}; ttq._o[ID.tiktok] = {};
    script(url + '?sdkid=' + ID.tiktok + '&lib=ttq');
    ttq.page();
  }

  /* Para DebugView de GA4: abre cualquier página con ?medir=prueba (dura hasta cerrar la pestaña) */
  function depurar() {
    try {
      if (/[?&]medir=prueba(&|$)/.test(location.search)) sessionStorage.setItem('ic_medir', '1');
      return sessionStorage.getItem('ic_medir') === '1';
    } catch (e) { return false; }
  }

  // ---------- Eventos ----------
  function enviarMeta(ev, nombre) {
    // Las lunas sueltas no están en el catálogo de Meta
    var productos = ev.items.filter(function (i) { return i.id && i.id !== 'LUNAS'; });
    var d = { value: ev.valor, currency: MONEDA };
    if (productos.length) {
      d.content_type = 'product';
      d.content_ids = productos.map(function (i) { return i.id; });
      d.contents = productos.map(function (i) { return { id: i.id, quantity: i.cantidad, item_price: i.precio }; });
    }
    if (ev.evento === 'iniciar_checkout' || ev.evento === 'compra') {
      d.num_items = ev.items.reduce(function (n, i) { return n + i.cantidad; }, 0);
    }
    if (ev.pedido) window.fbq('track', nombre, d, { eventID: ev.pedido });
    else window.fbq('track', nombre, d);
  }

  function enviarGA4(ev, nombre) {
    var d = {
      send_to: ID.ga4, currency: MONEDA, value: ev.valor,
      items: ev.items.map(function (i) {
        var it = { item_id: i.id, item_name: i.nombre, price: i.precio, quantity: i.cantidad };
        if (i.marca) it.item_brand = i.marca;
        return it;
      })
    };
    if (ev.pedido) { d.transaction_id = ev.pedido; d.shipping = ev.envio; }
    window.gtag('event', nombre, d);
  }

  function enviarAds(ev) {
    window.gtag('event', 'conversion', {
      send_to: ID.ads + '/' + ID.ads_compra, value: ev.valor, currency: MONEDA, transaction_id: ev.pedido
    });
  }

  function enviarTikTok(ev, nombre) {
    var d = {
      value: ev.valor, currency: MONEDA,
      contents: ev.items.map(function (i) {
        return { content_id: i.id, content_type: 'product', content_name: i.nombre, quantity: i.cantidad, price: i.precio };
      })
    };
    if (ev.pedido) window.ttq.track(nombre, d, { event_id: ev.pedido });
    else window.ttq.track(nombre, d);
  }

  function enviar(ev) {
    var n = NOMBRES[ev.evento];
    if (!n) return;
    if (ID.meta) intentar(function () { enviarMeta(ev, n.meta); });
    if (ID.ga4) intentar(function () { enviarGA4(ev, n.ga4); });
    if (ID.ads && ID.ads_compra && ev.evento === 'compra') intentar(function () { enviarAds(ev); });
    if (ID.tiktok) intentar(function () { enviarTikTok(ev, n.tiktok); });
  }

  // ---------- Permiso ----------
  window.icCookies.siAcepta(function () {
    if (activo) return;
    activo = true;
    if (ID.meta) intentar(cargarMeta);
    if (ID.ga4 || ID.ads) intentar(cargarGoogle);
    if (ID.tiktok) intentar(cargarTikTok);
    eventos.forEach(enviar);
  });

  // Si la persona cambia a "Solo necesarias": se deja de medir y se borran las cookies de medición
  window.icCookies.siRechaza(function () {
    if (activo) {
      if (window.fbq) window.fbq('consent', 'revoke');
      if (window.ttq) { window.ttq.revokeConsent(); window.ttq.disableCookie(); }
      if (ID.ga4) window['ga-disable-' + ID.ga4] = true;
      if (window.gtag) {
        window.gtag('consent', 'update', {
          ad_storage: 'denied', analytics_storage: 'denied', ad_user_data: 'denied', ad_personalization: 'denied'
        });
      }
    }
    var dominio = location.hostname.replace(/^www\./, '');
    document.cookie.split(';').forEach(function (c) {
      var nombre = c.split('=')[0].trim();
      if (!/^(_fbp|_fbc|_ga|_ga_.+|_gid|_gcl_.+|_ttp|_tt_.+|ttcsid.*)$/.test(nombre)) return;
      ['', '; domain=' + location.hostname, '; domain=.' + dominio].forEach(function (d) {
        document.cookie = nombre + '=; path=/; max-age=0' + d;
      });
    });
  });
})();
