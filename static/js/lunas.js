/*
 * Configurador de lunas paso a paso (ficha de montura).
 * Uso -> Medida -> Tipo de luna -> Material -> Resumen.
 * Los precios que se muestran aquí son referenciales: el servidor vuelve a calcularlos
 * (tiendaweb/cotizador.py) con la misma regla de series.
 */
(function () {
  'use strict';
  var nodo = document.getElementById('lunas-config');
  var form = document.getElementById('form-carrito');
  if (!nodo || !form) return;
  var cfg = JSON.parse(nodo.textContent);
  var MONTURA = window.LC_PRECIO_MONTURA || 0;
  var $ = function (id) { return document.getElementById(id); };
  var panel = $('lc-panel');
  // El panel se mueve al final de <body> para quedar por encima del menú del sitio
  // (el tema crea capas que lo tapaban). Sus campos siguen enviándose con el formulario
  // gracias al atributo form="form-carrito".
  document.body.appendChild(panel);
  panel.querySelectorAll('input, select, button[type=submit]').forEach(function (el) {
    el.setAttribute('form', 'form-carrito');
  });
  var DISENO = {};
  cfg.usos.forEach(function (u) { DISENO[u.clave] = u.diseno; });
  var ICONOS = {
    lejos: '<svg viewBox="0 0 48 48"><ellipse cx="24" cy="24" rx="18" ry="16" fill="none" stroke="currentColor" stroke-width="2"/><ellipse cx="24" cy="24" rx="13" ry="11" fill="none" stroke="currentColor" stroke-dasharray="2 3"/></svg>',
    cerca: '<svg viewBox="0 0 48 48"><path d="M6 12c6-2 12-2 18 2v24c-6-4-12-4-18-2zM42 12c-6-2-12-2-18 2v24c6-4 12-4 18-2z" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"/></svg>',
    bifocal: '<svg viewBox="0 0 48 48"><ellipse cx="24" cy="24" rx="18" ry="16" fill="none" stroke="currentColor" stroke-width="2"/><path d="M14 30h20" stroke="currentColor" stroke-width="2"/></svg>',
    multifocal: '<svg viewBox="0 0 48 48"><ellipse cx="24" cy="24" rx="18" ry="16" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 20h24M14 28h20" stroke="currentColor" stroke-dasharray="2 3"/></svg>',
    multifocal_digital: '<svg viewBox="0 0 48 48"><ellipse cx="24" cy="24" rx="18" ry="16" fill="none" stroke="currentColor" stroke-width="2"/><path d="M12 20h24M14 28h20" stroke="currentColor" stroke-dasharray="2 3"/><circle cx="38" cy="10" r="5" fill="currentColor"/></svg>',
    sin_medida: '<svg viewBox="0 0 48 48"><ellipse cx="22" cy="26" rx="16" ry="14" fill="none" stroke="currentColor" stroke-width="2"/><path d="M34 6l8 8M42 6l-8 8" stroke="currentColor" stroke-width="2"/></svg>'
  };

  var estado = { uso: null, tratamiento: null, material: null, color: null };
  var SOLO = !!window.LC_SOLO_LUNAS;
  var nodoPreset = document.getElementById('lunas-preset');
  var PRESET = nodoPreset ? JSON.parse(nodoPreset.textContent) : null;
  if (PRESET) { estado.tratamiento = PRESET.tratamiento; estado.material = PRESET.material; }
  var pasoActual = 'uso';

  // ---------- utilidades ----------
  function soles(n) { return 'S/ ' + n.toFixed(2); }
  function num(v) { var n = parseFloat(String(v || '').replace(',', '.').replace('+', '')); return isNaN(n) ? null : n; }
  function campo(n) { return panel.querySelector('[name=' + n + ']'); }
  function modoReceta() { var r = panel.querySelector('[name=receta_modo]:checked'); return r ? r.value : null; }
  function necesitaMedida() { return estado.uso && estado.uso !== 'sin_medida'; }
  function necesitaAdd() { var d = DISENO[estado.uso]; return d === 'bifocal' || d === 'multifocal' || d === 'multifocal_digital'; }

  function serieDe(esf, cil) {
    var e = Math.abs(esf || 0), c = Math.abs(cil || 0);
    if (c > 4 || e > 6) return 3;
    if (c > 2 || e > 4) return 2;
    return 1;
  }
  function series() {
    if (!necesitaMedida() || modoReceta() !== 'ahora') return { od: 1, oi: 1 };
    return {
      od: serieDe(num(campo('od_esf').value), num(campo('od_cil').value)),
      oi: serieDe(num(campo('oi_esf').value), num(campo('oi_cil').value))
    };
  }
  function serieMax() { var s = series(); return Math.max(s.od, s.oi); }
  function romano(n) { return ['', 'I', 'II', 'III'][n]; }
  function tratamiento(id) { return cfg.tratamientos.filter(function (t) { return t.id === id; })[0]; }
  function material(id) { return cfg.materiales.filter(function (m) { return m.id === id; })[0]; }
  function precioOjo(t, serie) { return t.precios[DISENO[estado.uso] + '-' + serie]; }
  function colorSel(t) { return (t && t.colores || []).filter(function (c) { return c.id === estado.color; })[0]; }
  function disponibleEn(t, diseno) { return t.precios[diseno + '-1'] !== undefined; }

  // Precio de las lunas (ambos ojos) para un tipo y material. null = no disponible.
  function precioLunas(t, m) {
    var s = series(), total = 0, ok = true;
    var c = colorSel(t), extra = (m ? m.recargo : 0) + (c ? c.recargo : 0);
    ['od', 'oi'].forEach(function (ojo) {
      var p = precioOjo(t, s[ojo]);
      if (p === undefined) ok = false; else total += p + extra;
    });
    return ok ? total : null;
  }
  function totalActual() {
    var t = tratamiento(estado.tratamiento), m = material(estado.material);
    if (!t || !m) return MONTURA;
    var p = precioLunas(t, m);
    return MONTURA + (p || 0);
  }

  // ---------- selects de la receta ----------
  function opciones(select, desde, hasta, paso, conSigno, vacio) {
    var html = '<option value="">' + vacio + '</option>';
    for (var v = desde; v <= hasta + 1e-9; v += paso) {
      var r = Math.round(v * 100) / 100;
      var t = (conSigno && r > 0 ? '+' : '') + r.toFixed(2);
      html += '<option value="' + t + '">' + t + '</option>';
    }
    select.innerHTML = html;
  }
  panel.querySelectorAll('select[data-tipo=esf]').forEach(function (s) {
    opciones(s, -cfg.limites.esfera, cfg.limites.esfera, 0.25, true, 'Neutro (0.00)');
  });
  panel.querySelectorAll('select[data-tipo=cil]').forEach(function (s) {
    opciones(s, -cfg.limites.cilindro, 0, 0.25, false, 'Sin cilindro');
    // Cilindros de menor a mayor (0.25, 0.50 ...)
    var ops = Array.prototype.slice.call(s.options, 1).reverse();
    ops.forEach(function (o) { s.appendChild(o); });
    s.querySelectorAll('option').forEach(function (o) { if (o.value === '0.00') o.remove(); });
  });
  panel.querySelectorAll('select[data-tipo=add]').forEach(function (s) { opciones(s, 0.75, 3.5, 0.25, true, 'Selecciona'); });

  // ---------- pintar opciones ----------
  function tarjeta(nombre, valor, titulo, detalle, precio, extra) {
    return '<label class="lc-op' + (extra && extra.clase ? ' ' + extra.clase : '') + '">' +
      '<input type="radio" name="' + nombre + '" value="' + valor + '"' + (extra && extra.checked ? ' checked' : '') +
      (extra && extra.disabled ? ' disabled' : '') + '>' +
      (extra && extra.icono ? '<span class="lc-op-icono">' + extra.icono + '</span>' : '') +
      '<span class="lc-op-txt"><strong>' + titulo + (extra && extra.etiqueta ? ' <em class="lc-tag">' + extra.etiqueta + '</em>' : '') +
      '</strong><small>' + detalle + '</small></span>' +
      (precio ? '<span class="lc-op-precio">' + precio + '</span>' : '') + '</label>';
  }
  function pintarUsos() {
    var pre = PRESET ? tratamiento(PRESET.tratamiento) : null;
    $('lc-usos').innerHTML = cfg.usos.filter(function (u) {
      return !pre || disponibleEn(pre, u.diseno);
    }).map(function (u) {
      return tarjeta('lc_uso', u.clave, u.nombre, u.detalle, '', { icono: ICONOS[u.clave], checked: estado.uso === u.clave });
    }).join('');
  }
  function pintarTipos() {
    var s = series();
    var lista = cfg.tratamientos.filter(function (t) { return precioLunas(t, null) !== null || t.id === estado.tratamiento; });
    $('lc-tipos').innerHTML = lista.map(function (t) {
      var p = precioLunas(t, null);
      var etiqueta = t.recomendado ? 'Recomendado' : (t.premium ? 'Premium' : '');
      var html = tarjeta('lc_tipo', t.id, t.nombre, t.descripcion,
        p === null ? 'No disponible' : '+ ' + soles(p),
        { checked: estado.tratamiento === t.id, disabled: p === null, etiqueta: etiqueta,
          clase: t.premium ? 'lc-op--premium' : '' });
      if (estado.tratamiento === t.id && t.colores.length) html += pintarColores(t);
      return html;
    }).join('') + '<p class="lc-ayuda"></p>';
    var ayuda = $('lc-tipos').querySelector('.lc-ayuda');
    ayuda.textContent = (necesitaMedida() && modoReceta() === 'ahora')
      ? 'Precio por el par, según tu medida: OD Serie ' + romano(s.od) + ' · OI Serie ' + romano(s.oi) + '.'
      : 'Precio por el par (Serie I).';
    $('lc-tipo-ok').disabled = !tipoValido();
  }
  function pintarColores(t) {
    var grupos = { clasico: [], estilo: [] };
    t.colores.forEach(function (c) { (grupos[c.grupo] || grupos.clasico).push(c); });
    function bloque(titulo, lista) {
      if (!lista.length) return '';
      var rec = lista[0].recargo ? ' <small>· + ' + soles(lista[0].recargo * 2) + ' el par</small>' : ' <small>· incluidos</small>';
      return '<p class="lc-sub">' + titulo + rec + '</p><div class="lc-swatches">' + lista.map(function (c) {
        return '<label class="lc-swatch" title="' + c.nombre + '"><input type="radio" name="lc_color" value="' + c.id + '"' +
          (estado.color === c.id ? ' checked' : '') + '><i style="background:' + c.hex + '"></i><span>' + c.nombre + '</span></label>';
      }).join('') + '</div>';
    }
    var titulo = grupos.estilo.length ? 'Colores clásicos' : 'Elige el color al oscurecer';
    return '<div class="lc-colores">' + bloque(titulo, grupos.clasico) + bloque('Colores de estilo', grupos.estilo) + '</div>';
  }
  function tipoValido() {
    var t = tratamiento(estado.tratamiento);
    if (!t || precioLunas(t, null) === null) return false;
    return !t.colores.length || !!colorSel(t);
  }
  function pintarMateriales() {
    var sm = serieMax();
    $('lc-materiales').innerHTML = cfg.materiales.map(function (m) {
      var rec = m.serie_recomendada && sm >= m.serie_recomendada;
      return tarjeta('lc_material', m.id, m.nombre, m.descripcion,
        m.recargo ? '+ ' + soles(m.recargo * 2) : 'Incluido',
        { checked: estado.material === m.id, etiqueta: rec ? 'Recomendado para tu medida' : '', clase: rec ? 'lc-op--rec' : '' });
    }).join('');
    $('lc-material-ok').disabled = !estado.material;
  }
  function pintarResumen() {
    var t = tratamiento(estado.tratamiento), m = material(estado.material), s = series();
    var uso = cfg.usos.filter(function (u) { return u.clave === estado.uso; })[0];
    var filas = [['Montura', SOLO ? 'La tuya' : soles(MONTURA)], ['Tipo de lentes', uso.nombre]];
    if (necesitaMedida()) {
      filas.push(['Receta', modoReceta() === 'ahora' ? 'Ingresada' : 'La enviarás por WhatsApp']);
    }
    var c = colorSel(t);
    filas.push(['Lunas', t.nombre + (c ? ' ' + c.nombre.toLowerCase() : '') + ' › ' + m.nombre]);
    ['od', 'oi'].forEach(function (ojo) {
      var p = precioOjo(t, s[ojo]) + m.recargo + (c ? c.recargo : 0);
      filas.push([(ojo === 'od' ? 'Ojo derecho' : 'Ojo izquierdo') + (necesitaMedida() ? ' · Serie ' + romano(s[ojo]) : ''), soles(p)]);
    });
    $('lc-resumen').innerHTML = filas.map(function (f) { return '<dt>' + f[0] + '</dt><dd>' + f[1] + '</dd>'; }).join('') +
      '<dt class="lc-resumen-total">Total</dt><dd class="lc-resumen-total">' + soles(totalActual()) + '</dd>';
    var nota = '';
    if (necesitaMedida() && modoReceta() === 'despues') nota = 'Precio calculado para Serie I. Cuando recibamos tu receta, si es Serie II o III te avisaremos la diferencia antes de fabricar.';
    else if (serieMax() === 3) nota = 'Tu medida es Serie III: tus lunas se fabrican especialmente. El plazo de entrega puede ser mayor.';
    $('lc-nota').hidden = !nota;
    $('lc-nota').textContent = nota;
  }

  // ---------- navegación ----------
  var ORDEN = ['uso', 'medida', 'tipo', 'material', 'resumen'];
  function disponible(paso) {
    if (paso === 'uso') return true;
    if (!estado.uso) return false;
    if (paso === 'medida') return necesitaMedida();
    if (paso === 'tipo') return !necesitaMedida() || medidaValida();
    if (paso === 'material') return disponible('tipo') && tipoValido();
    if (paso === 'resumen') return disponible('material') && !!estado.material;
    return false;
  }
  function ir(paso) {
    if (!disponible(paso)) return;
    pasoActual = paso;
    if (paso === 'tipo') pintarTipos();
    if (paso === 'material') pintarMateriales();
    if (paso === 'resumen') pintarResumen();
    panel.querySelectorAll('.lc-paso').forEach(function (s) { s.hidden = s.dataset.paso !== paso; });
    panel.querySelectorAll('.lc-pasos [data-ir]').forEach(function (b) {
      b.classList.toggle('activo', b.dataset.ir === paso);
      b.disabled = !disponible(b.dataset.ir);
      b.hidden = b.dataset.ir === 'medida' && estado.uso === 'sin_medida';
    });
    panel.querySelector('.lc-cuerpo').scrollTop = 0;
    actualizarTotal();
  }
  function siguiente(desde) {
    var i = ORDEN.indexOf(desde) + 1;
    while (i < ORDEN.length && ORDEN[i] === 'medida' && !necesitaMedida()) i++;
    ir(ORDEN[i]);
  }
  function anterior() {
    var i = ORDEN.indexOf(pasoActual) - 1;
    while (i > 0 && ORDEN[i] === 'medida' && !necesitaMedida()) i--;
    if (i < 0) cerrar(); else ir(ORDEN[i]);
  }
  function abrir() { panel.hidden = false; document.body.classList.add('lc-abierto'); pintarUsos(); ir(pasoActual); }
  function cerrar() { panel.hidden = true; document.body.classList.remove('lc-abierto'); }

  // ---------- medida ----------
  function medidaValida() {
    var modo = modoReceta();
    if (modo === 'despues') return true;
    if (modo !== 'ahora') return false;
    var algo = ['od_esf', 'od_cil', 'oi_esf', 'oi_cil'].some(function (n) { return campo(n).value !== ''; });
    if (!algo) return false;
    if (necesitaAdd() && !campo('add').value) return false;
    return true;
  }
  function actualizarMedida() {
    var modo = modoReceta();
    $('lc-receta').hidden = modo !== 'ahora';
    $('lc-add-campo').hidden = !necesitaAdd();
    var s = series();
    ['od', 'oi'].forEach(function (ojo) {
      var p = $('lc-serie-' + ojo);
      p.textContent = modo === 'ahora' ? 'Serie ' + romano(s[ojo]) : '';
      p.className = 'lc-serie lc-serie--' + s[ojo];
    });
    $('lc-alerta-serie3').hidden = !(modo === 'ahora' && serieMax() === 3);
    var err = '';
    if (modo === 'ahora' && necesitaAdd() && !campo('add').value) err = 'Indica la adición (ADD) de tu receta.';
    $('lc-error-medida').hidden = !err;
    $('lc-error-medida').textContent = err;
    $('lc-medida-ok').disabled = !medidaValida();
    // Si la serie cambió, el material recomendado puede cambiar: se vuelve a validar
    actualizarTotal();
  }

  function actualizarTotal() {
    $('lc-total').textContent = soles(totalActual());
    var btn = $('lc-agregar');
    if (btn) btn.disabled = !disponible('resumen');
  }

  // ---------- eventos ----------
  $('lc-abrir').addEventListener('click', abrir);
  if ($('lc-solo')) $('lc-solo').addEventListener('click', function () { $('cfg-uso').value = 'solo_montura'; });
  panel.querySelectorAll('[data-cerrar]').forEach(function (b) { b.addEventListener('click', cerrar); });
  $('lc-atras').addEventListener('click', anterior);
  panel.querySelectorAll('[data-ir]').forEach(function (b) { b.addEventListener('click', function () { ir(b.dataset.ir); }); });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !panel.hidden) cerrar(); });

  panel.addEventListener('change', function (e) {
    var n = e.target.name;
    if (n === 'lc_uso') {
      var nuevo = e.target.value;
      if (estado.uso !== nuevo && estado.tratamiento) {
        var ta = tratamiento(estado.tratamiento), un = cfg.usos.filter(function (u) { return u.clave === nuevo; })[0];
        if (!ta || !un || !disponibleEn(ta, un.diseno)) { estado.tratamiento = null; estado.color = null; $('cfg-color').value = ''; }
      }
      estado.uso = nuevo;
      $('cfg-uso').value = estado.uso;
      actualizarMedida();
      siguiente('uso');
    } else if (n === 'lc_tipo') {
      estado.tratamiento = parseInt(e.target.value, 10);
      $('cfg-tratamiento').value = estado.tratamiento;
      if (!estado.material) {
        var base = cfg.materiales[0];
        estado.material = base.id; $('cfg-material').value = base.id;
      }
      var t = tratamiento(estado.tratamiento);
      estado.color = t.colores.length ? t.colores[0].id : null;
      $('cfg-color').value = estado.color || '';
      if (t.colores.length) { pintarTipos(); actualizarTotal(); } else { siguiente('tipo'); }
    } else if (n === 'lc_color') {
      estado.color = parseInt(e.target.value, 10);
      $('cfg-color').value = estado.color;
      pintarTipos(); actualizarTotal();
    } else if (n === 'lc_material') {
      estado.material = parseInt(e.target.value, 10);
      $('cfg-material').value = estado.material;
      siguiente('material');
    } else {
      actualizarMedida();
    }
  });
  panel.addEventListener('input', function (e) { if (e.target.closest('#lc-receta')) actualizarMedida(); });
  $('lc-medida-ok').addEventListener('click', function () { siguiente('medida'); });
  $('lc-tipo-ok').addEventListener('click', function () { siguiente('tipo'); });
  $('lc-material-ok').addEventListener('click', function () { siguiente('material'); });

  form.addEventListener('submit', function (e) {
    var solo = e.submitter && e.submitter.id === 'lc-solo';
    if (solo) { $('cfg-uso').value = 'solo_montura'; return; }
    if (!disponible('resumen')) { e.preventDefault(); abrir(); }
    // Si envía la receta después, los campos de medida no se mandan
    if (modoReceta() !== 'ahora') {
      panel.querySelectorAll('#lc-receta select, #lc-receta input').forEach(function (i) { i.disabled = true; });
    }
  });

  if (PRESET) {
    $('cfg-tratamiento').value = estado.tratamiento; $('cfg-material').value = estado.material;
    var tp = tratamiento(estado.tratamiento);
    if (tp && tp.colores.length) { estado.color = tp.colores[0].id; $('cfg-color').value = estado.color; }
  }
  // Precio "desde" (lunas más económicas, Serie I, material incluido)
  var minimo = null;
  cfg.tratamientos.forEach(function (t) {
    Object.keys(t.precios).forEach(function (k) {
      if (k.slice(-2) === '-1' && (minimo === null || t.precios[k] < minimo)) minimo = t.precios[k];
    });
  });
  if ($('lc-desde')) $('lc-desde').textContent = minimo === null ? '' : soles(minimo * 2);
  if (location.hash === '#lunas') abrir();
})();
