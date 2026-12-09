/*
 * Pago con Culqi Checkout v4 + 3D Secure.
 * 1) Culqi.open() muestra el formulario de tarjeta de Culqi.
 * 2) Culqi llama a window.culqi() con el token -> lo enviamos a nuestro servidor.
 * 3) Si el banco pide 3DS, el servidor responde requiere_3ds y se autentica con Culqi3DS;
 *    al terminar, se vuelve a enviar el token con los parámetros 3DS.
 */
(function () {
  var P = window.PAGO;
  var errorBox = document.getElementById('pago-error');
  var btn = document.getElementById('btn-pagar');
  var btnSimular = document.getElementById('btn-simular');
  var tokenId = null;
  var deviceId = '';

  function mostrarError(msg) {
    errorBox.textContent = msg || 'No se pudo completar el pago. Intenta nuevamente.';
    errorBox.hidden = false;
    errorBox.scrollIntoView({ behavior: 'smooth', block: 'center' });
    ocupado(false);
  }

  function ocupado(si) {
    var b = btn || btnSimular;
    if (!b) return;
    b.disabled = si;
    if (b === btnSimular) b.textContent = si ? 'Procesando pago…' : 'Simular pago aprobado';
    else b.classList.toggle('is-ocupado', si);
  }

  function enviar(datos) {
    ocupado(true);
    errorBox.hidden = true;
    return fetch(P.url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': P.csrf },
      credentials: 'same-origin',
      body: JSON.stringify(datos)
    })
      .then(function (r) { return r.json(); })
      .then(function (res) {
        if (res.ok) { window.location.href = res.redirect; return; }
        if (res.requiere_3ds) { iniciar3DS(); return; }
        mostrarError(res.mensaje);
      })
      .catch(function () { mostrarError('Error de conexión. Revisa tu internet e intenta otra vez.'); });
  }

  // ---------- Pago simulado (solo desarrollo) ----------
  if (btnSimular) {
    btnSimular.addEventListener('click', function () { enviar({ simulado: true }); });
    return;
  }
  if (!btn || typeof Culqi === 'undefined') return;

  // ---------- Configuración de Culqi Checkout ----------
  Culqi.publicKey = P.publicKey;
  var ajustes = {
    title: 'Óptica IC',
    currency: 'PEN',
    description: P.descripcion,
    amount: P.monto
  };
  if (P.orden) ajustes.order = P.orden;   // necesario para mostrar Yape
  Culqi.settings(ajustes);
  Culqi.options({
    lang: 'auto',
    installments: false,
    paymentMethods: {
      tarjeta: true,
      yape: !!P.orden,    // Yape (el cliente ingresa su celular y el código de aprobación de la app)
      bancaMovil: false,  // banca / agentes / PagoEfectivo se ofrecen por Mercado Pago
      agente: false,
      billetera: false,
      cuotealo: false
    },
    style: {
      logo: '',
      bannerColor: '#3c43a4',
      buttonBackground: '#3c43a4',
      menuColor: '#3c43a4',
      linksColor: '#3c43a4',
      buttonText: '',
      buttonTextColor: '#ffffff',
      priceColor: '#3c43a4'
    }
  });

  // Huella del dispositivo para el antifraude (cuando carga el script 3DS)
  window.addEventListener('load', function () {
    if (typeof Culqi3DS !== 'undefined') {
      Culqi3DS.publicKey = P.publicKey;
      Culqi3DS.options = { showModal: true, showLoading: true, showIcon: true, closeModalAction: function () { ocupado(false); } };
      Culqi3DS.generateDevice().then(function (id) { deviceId = id || ''; }).catch(function () {});
    }
  });

  btn.addEventListener('click', function (e) {
    e.preventDefault();
    Culqi.open();
  });

  // Culqi llama a esta función global al obtener el token (o un error)
  window.culqi = function () {
    if (Culqi.token) {
      tokenId = Culqi.token.id;
      Culqi.close();
      enviar({ token: tokenId, device_id: deviceId });
    } else if (Culqi.error) {
      mostrarError(Culqi.error.user_message);
    }
  };

  // ---------- 3D Secure ----------
  function iniciar3DS() {
    if (typeof Culqi3DS === 'undefined') { mostrarError('No se pudo iniciar la verificación 3D Secure.'); return; }
    Culqi3DS.settings = {
      charge: { totalAmount: P.monto, returnUrl: P.retorno },
      card: { email: P.email }
    };
    Culqi3DS.initAuthentication(tokenId);
  }

  window.addEventListener('message', function (event) {
    if (event.origin !== window.location.origin) return;
    var d = event.data || {};
    if (d.parameters3DS) {
      enviar({ token: tokenId, device_id: deviceId, parameters3DS: d.parameters3DS });
      Culqi3DS.reset();
    } else if (d.error) {
      mostrarError('La verificación 3D Secure no se completó.');
    }
  }, false);
})();
