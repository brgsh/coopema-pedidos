/*
 * Peças comuns das telas do operador no celular (execução do serviço e vistoria da manhã), que funcionam sem
 * internet: fotos reduzidas e guardadas no celular assim que tiradas, campos guardados enquanto digita, GPS e
 * conferência do checklist antes de guardar na fila (pedidos/fila.js).
 */
(function () {
  'use strict';
  var F = window.CoopemaFila;

  function numero(texto) {
    var n = parseFloat(String(texto || '').replace(/\s/g, '').replace(',', '.'));
    return isNaN(n) ? null : n;
  }

  function novaChave() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return Date.now().toString(36) + '-' + Math.random().toString(36).slice(2) + '-' + Math.random().toString(36).slice(2);
  }

  // Data de hoje no celular (AAAA-MM-DD), que vale sem internet.
  function hoje() {
    var d = new Date();
    return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0');
  }

  // ─── Fotos ─────────────────────────────────────────────────────────────────

  function reduzir(arquivo) {
    if (!window.createImageBitmap || arquivo.size < 500 * 1024) return Promise.resolve(arquivo);
    return createImageBitmap(arquivo).then(function (img) {
      var escala = Math.min(1, 1600 / Math.max(img.width, img.height));
      var canvas = document.createElement('canvas');
      canvas.width = Math.round(img.width * escala);
      canvas.height = Math.round(img.height * escala);
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      return new Promise(function (ok) { canvas.toBlob(ok, 'image/jpeg', 0.82); });
    }).then(function (blob) { return blob && blob.size ? blob : arquivo; }, function () { return arquivo; });
  }

  function mostrarFoto(campo, blob) {
    var img = campo.querySelector('.foto-previa');
    if (img.src) URL.revokeObjectURL(img.src);
    img.src = URL.createObjectURL(blob);
    img.hidden = false;
    campo.querySelector('.foto-texto').textContent = 'Foto guardada ✓ (toque para trocar)';
  }

  // `prefixo()` devolve o começo da chave do rascunho (muda com o dia/etapa/equipamento).
  function prepararFotos(form, prefixo) {
    form.querySelectorAll('.foto-campo').forEach(function (campo) {
      var input = campo.querySelector('input[type=file]');
      input.onchange = function () {
        var arquivo = input.files && input.files[0];
        if (!arquivo) return;
        campo.querySelector('.foto-texto').textContent = 'Guardando a foto…';
        reduzir(arquivo).then(function (blob) {
          return F.rascunho.gravar(prefixo() + campo.dataset.nome, {blob: blob, arquivo: 'foto.jpg'})
            .then(function () { mostrarFoto(campo, blob); });
        }).catch(function () {
          campo.querySelector('.foto-texto').textContent = 'Não foi possível guardar a foto. Tente de novo.';
        });
        input.value = '';
      };
    });
  }

  function restaurarFotos(form, prefixo) {
    form.querySelectorAll('.foto-campo').forEach(function (campo) {
      campo.querySelector('.foto-previa').hidden = true;
      campo.querySelector('.foto-texto').textContent = 'Tirar foto';
      F.rascunho.ler(prefixo() + campo.dataset.nome).then(function (r) {
        if (r && r.valor && r.valor.blob) mostrarFoto(campo, r.valor.blob);
      });
    });
  }

  function fotosGuardadas(form, prefixo) {
    var campos = Array.prototype.slice.call(form.querySelectorAll('.foto-campo'));
    return Promise.all(campos.map(function (campo) {
      return F.rascunho.ler(prefixo() + campo.dataset.nome).then(function (r) { return {campo: campo, valor: r && r.valor}; });
    }));
  }

  // Fotos que faltam (texto) ou null; e a lista de campos de foto prontos para a fila.
  function conferirFotos(fotos) {
    var falta = fotos.filter(function (f) { return f.campo.dataset.obrigatoria && !(f.valor && f.valor.blob); })[0];
    return falta ? 'Tire a ' + falta.campo.querySelector('label').textContent.trim().toLowerCase() + '.' : null;
  }

  function camposDasFotos(fotos) {
    return fotos.filter(function (f) { return f.valor && f.valor.blob; }).map(function (f) {
      return {nome: f.campo.dataset.nome, blob: f.valor.blob, arquivo: f.valor.arquivo};
    });
  }

  // ─── Campos digitados (rascunho) ───────────────────────────────────────────

  function camposDe(form) {
    var lista = [];
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.name || el.type === 'file' || el.type === 'submit' || el.name === 'csrfmiddlewaretoken') return;
      if ((el.type === 'radio' || el.type === 'checkbox') && !el.checked) return;
      lista.push({nome: el.name, valor: el.value});
    });
    return lista;
  }

  function guardarCampos(form, chave) {
    var valores = camposDe(form).filter(function (c) { return ['latitude', 'longitude', 'precisao'].indexOf(c.nome) === -1; });
    F.rascunho.gravar(chave, valores).catch(function () {});
  }

  function restaurarCampos(form, chave) {
    return F.rascunho.ler(chave).then(function (r) {
      (r && r.valor || []).forEach(function (c) {
        form.querySelectorAll('[name="' + c.nome + '"]').forEach(function (el) {
          if (el.type === 'radio' || el.type === 'checkbox') el.checked = el.value === c.valor;
          else el.value = c.valor;
        });
      });
    });
  }

  // ─── GPS ───────────────────────────────────────────────────────────────────

  function pegarLocalizacao(form) {
    var caixa = form.querySelector('.gps-status');
    var lat = form.querySelector('[name=latitude]'), lon = form.querySelector('[name=longitude]');
    var prec = form.querySelector('[name=precisao]');
    lat.value = lon.value = prec.value = '';
    if (!navigator.geolocation) {
      caixa.className = 'aviso aviso-perigo gps-status';
      caixa.textContent = 'Este aparelho não informa a localização. Use o celular com GPS.';
      return;
    }
    caixa.className = 'aviso aviso-info gps-status';
    caixa.textContent = '📍 Pegando a localização… (sem internet pode levar um pouco mais)';
    navigator.geolocation.getCurrentPosition(function (pos) {
      lat.value = pos.coords.latitude.toFixed(6);
      lon.value = pos.coords.longitude.toFixed(6);
      prec.value = Math.round(pos.coords.accuracy);
      var ruim = pos.coords.accuracy > 100;
      caixa.className = 'aviso gps-status ' + (ruim ? 'aviso-atencao' : 'aviso-info');
      caixa.textContent = '📍 Localização registrada (±' + Math.round(pos.coords.accuracy) + ' m).' +
        (ruim ? ' Pouca precisão: se puder, vá para céu aberto e toque aqui para tentar de novo.' : '');
    }, function (erro) {
      caixa.className = 'aviso aviso-perigo gps-status';
      caixa.textContent = (erro.code === 1
        ? 'Localização bloqueada. Permita o acesso à localização para este site nos ajustes do navegador'
        : 'Não foi possível pegar a localização') + ' e toque aqui para tentar de novo.';
    }, {enableHighAccuracy: true, timeout: 60000, maximumAge: 0});
  }

  // ─── Checklist ─────────────────────────────────────────────────────────────

  // {erro: texto ou null, bloqueios: [perguntas que impedem, com resposta fora do esperado]}
  function conferirChecklist(form) {
    var bloqueios = [];
    var perguntas = form.querySelectorAll('[data-pergunta]');
    for (var i = 0; i < perguntas.length; i++) {
      var p = perguntas[i];
      var marcada = p.querySelector('input:checked');
      var texto = p.querySelector('input[type=text]');
      var resposta = marcada ? marcada.value : (texto ? texto.value.trim() : '');
      if (!resposta && p.dataset.obrigatoria) return {erro: 'Responda o checklist: ' + p.dataset.texto, bloqueios: []};
      if (resposta && p.dataset.esperada && p.dataset.bloqueia && resposta !== p.dataset.esperada) bloqueios.push(p.dataset.texto);
    }
    return {erro: null, bloqueios: bloqueios};
  }

  // ─── Mensagens ─────────────────────────────────────────────────────────────

  function mensagem(texto, tipo) {
    var main = document.querySelector('main');
    var lista = document.querySelector('ul.mensagens');
    if (!lista) {
      lista = document.createElement('ul');
      lista.className = 'mensagens';
      main.insertBefore(lista, main.firstChild);
    }
    var li = document.createElement('li');
    li.className = 'msg msg-' + (tipo || 'info');
    li.textContent = texto;
    lista.appendChild(li);
  }

  function resultadoDoEnvio(r) {
    if (!r) return;
    r.mensagens.forEach(function (t) { mensagem(t, 'success'); });
    r.avisos.forEach(function (t) { mensagem(t, 'warning'); });
  }

  // ─── Vistorias feitas neste celular (valem sem internet) ───────────────────

  function vistoriasLocais(dia) {
    return F.rascunho.ler('vistorias:' + dia).then(function (r) { return (r && r.valor) || {}; });
  }

  function marcarVistoria(dia, equipamento, estado) {
    return vistoriasLocais(dia).then(function (v) {
      v[equipamento] = estado;
      return F.rascunho.gravar('vistorias:' + dia, v);
    });
  }

  window.TratorComum = {
    numero: numero, novaChave: novaChave, hoje: hoje, prepararFotos: prepararFotos, restaurarFotos: restaurarFotos,
    fotosGuardadas: fotosGuardadas, conferirFotos: conferirFotos, camposDasFotos: camposDasFotos, camposDe: camposDe,
    guardarCampos: guardarCampos, restaurarCampos: restaurarCampos, pegarLocalizacao: pegarLocalizacao,
    conferirChecklist: conferirChecklist, mensagem: mensagem, resultadoDoEnvio: resultadoDoEnvio,
    vistoriasLocais: vistoriasLocais, marcarVistoria: marcarVistoria
  };
})();
