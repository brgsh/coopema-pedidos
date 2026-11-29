/*
 * Rota do entregador (celular), feita para funcionar sem internet.
 *
 * - A lista vem da página (guardada no celular quando aberta com internet).
 * - Na escola, o entregador lê o QR da guia de entrega: câmera ao vivo (BarcodeDetector, ou jsQR), foto do QR ou
 *   o código digitado. Só abre a confirmação se o QR for de uma escola desta rota.
 * - A localização é pedida só no momento de confirmar (se ele aceitou o termo) e vai direto para o envio: nunca
 *   aparece na tela. Sem localização, o servidor registra a ocorrência "Confirmação sem localização".
 * - "Confirmar" guarda na fila (pedidos/fila.js) e marca a escola como feita na hora; a fila envia quando houver
 *   sinal e o servidor confere tudo de novo (QR, rota, quantidades).
 */
(function () {
  'use strict';
  var F = window.CoopemaFila;
  var estado = JSON.parse(document.getElementById('estado-rota').textContent);
  var CHAVE_LOCAL = 'entregas:' + estado.viagem;
  var feitas = {};
  var atual = null, fluxo = null, lendo = false;
  var $ = function (id) { return document.getElementById(id); };

  function novaChave() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return Date.now().toString(36) + '-' + Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
  }

  function aviso(texto, perigo) {
    var a = $('aviso-rota');
    a.className = 'aviso ' + (perigo ? 'aviso-perigo' : 'aviso-sucesso');
    a.textContent = texto;
    a.hidden = !texto;
  }

  function situacao(e) { return feitas[e.id] || e.status; }

  function desenhar() {
    var ol = $('paradas');
    ol.innerHTML = '';
    var pendentes = 0;
    estado.entregas.forEach(function (e) {
      var s = situacao(e);
      if (s === 'pendente') pendentes++;
      var li = document.createElement('li');
      li.className = 'card';
      li.id = 'e' + e.id;
      li.style.marginBottom = '.75rem';
      var nome = document.createElement('strong');
      nome.textContent = e.ordem + '. ' + e.escola;
      li.appendChild(nome);
      var sit = document.createElement('span');
      sit.className = 'discreto';
      sit.textContent = ' · ' + ({pendente: 'a entregar', entregue: 'entregue ✓', nao_entregue: 'não entregue',
                                   fila: 'guardada no celular ✓ (envia com internet)'}[s] || s);
      li.appendChild(sit);
      if (e.endereco) {
        var end = document.createElement('div');
        var a = document.createElement('a');
        a.href = 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent(e.endereco);
        a.target = '_blank'; a.rel = 'noopener';
        a.textContent = e.endereco.split('\n')[0];
        end.appendChild(a);
        li.appendChild(end);
      }
      var itens = document.createElement('div');
      itens.className = 'discreto';
      itens.textContent = e.itens.map(function (i) { return i.produto + ' ' + i.quantidade.replace('.', ',') + ' ' + i.unidade; }).join(' · ');
      li.appendChild(itens);
      if (s === 'pendente') {
        var b = document.createElement('button');
        b.type = 'button'; b.className = 'btn btn-primary';
        b.textContent = 'Ler QR da guia';
        b.addEventListener('click', abrirLeitor);
        li.appendChild(b);
      }
      ol.appendChild(li);
    });
    if (!pendentes) aviso('Todas as escolas desta rota foram registradas.');
  }

  // ─── Leitura do QR ─────────────────────────────────────────────────────────

  function achar(texto) {
    var m = String(texto || '').toUpperCase().match(/E\d{1,9}-[0-9A-F]{10}/);
    if (!m) return {erro: 'Isso não é um QR de guia de entrega da COOPEMA.'};
    var e = estado.entregas.filter(function (x) { return x.qr === m[0]; })[0];
    if (!e) return {erro: 'Este QR não é de nenhuma escola desta rota. Confira a guia.'};
    if (situacao(e) !== 'pendente') return {erro: e.escola + ': entrega já registrada.'};
    return {entrega: e, codigo: m[0]};
  }

  function lido(texto) {
    var r = achar(texto);
    if (r.erro) { $('leitor-situacao').textContent = r.erro; return false; }
    fecharLeitor();
    abrirConfirmacao(r.entrega, r.codigo);
    return true;
  }

  function decodificar(fonte, largura, altura) {
    var canvas = $('leitor-canvas');
    canvas.width = largura; canvas.height = altura;
    var ctx = canvas.getContext('2d', {willReadFrequently: true});
    ctx.drawImage(fonte, 0, 0, largura, altura);
    if (!window.jsQR) return null;
    var img = ctx.getImageData(0, 0, largura, altura);
    var r = window.jsQR(img.data, largura, altura, {inversionAttempts: 'dontInvert'});
    return r ? r.data : null;
  }

  function abrirLeitor() {
    $('leitor').hidden = false;
    $('leitor-situacao').textContent = 'Aponte a câmera para o QR.';
    var video = $('leitor-video');
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      $('leitor-situacao').textContent = 'Câmera ao vivo indisponível: use "Tirar foto do QR" ou digite o código.';
      return;
    }
    navigator.mediaDevices.getUserMedia({video: {facingMode: 'environment'}, audio: false}).then(function (s) {
      fluxo = s; video.srcObject = s; return video.play();
    }).then(function () {
      lendo = true;
      var detector = ('BarcodeDetector' in window) ? new window.BarcodeDetector({formats: ['qr_code']}) : null;
      var passo = function () {
        if (!lendo) return;
        if (!video.videoWidth) { requestAnimationFrame(passo); return; }
        var p = detector ? detector.detect(video).then(function (c) { return c.length ? c[0].rawValue : null; })
                         : Promise.resolve(decodificar(video, Math.min(640, video.videoWidth),
                                                       Math.round(Math.min(640, video.videoWidth) * video.videoHeight / video.videoWidth)));
        p.then(function (t) { if (!(t && lido(t))) setTimeout(passo, 250); }, function () { detector = null; setTimeout(passo, 250); });
      };
      passo();
    }).catch(function () {
      $('leitor-situacao').textContent = 'Sem acesso à câmera: use "Tirar foto do QR" ou digite o código.';
    });
  }

  function fecharLeitor() {
    lendo = false;
    if (fluxo) { fluxo.getTracks().forEach(function (t) { t.stop(); }); fluxo = null; }
    $('leitor').hidden = true;
  }

  $('leitor-fechar').addEventListener('click', fecharLeitor);
  $('leitor-digitado').addEventListener('click', function () { lido($('leitor-codigo').value); });
  $('leitor-foto').addEventListener('change', function (ev) {
    var arq = ev.target.files && ev.target.files[0];
    if (!arq) return;
    $('leitor-situacao').textContent = 'Lendo a foto…';
    createImageBitmap(arq).then(function (img) {
      var escala = Math.min(1, 1200 / Math.max(img.width, img.height));
      var t = decodificar(img, Math.round(img.width * escala), Math.round(img.height * escala));
      if (!t) $('leitor-situacao').textContent = 'Não achei o QR na foto. Tente de mais perto, com luz, ou digite o código.';
      else lido(t);
    }).catch(function () { $('leitor-situacao').textContent = 'Não consegui abrir a foto.'; });
    ev.target.value = '';
  });

  // ─── Confirmação ───────────────────────────────────────────────────────────

  function abrirConfirmacao(e, codigo) {
    atual = {entrega: e, codigo: codigo};
    var form = $('confirmar');
    form.reset();
    $('c-erro').textContent = '';
    $('c-escola').textContent = e.escola;
    $('c-endereco').textContent = e.endereco || '';
    var itens = $('c-itens');
    itens.innerHTML = '';
    e.itens.forEach(function (i) {
      var l = document.createElement('label');
      l.style.display = 'block';
      l.textContent = i.produto + ' (pedido ' + i.quantidade.replace('.', ',') + ' ' + i.unidade + '): ';
      var inp = document.createElement('input');
      inp.name = 'q_' + i.produto_id; inp.inputMode = 'decimal'; inp.value = i.quantidade.replace('.', ',');
      inp.style.maxWidth = '7rem';
      l.appendChild(inp);
      itens.appendChild(l);
    });
    var oc = $('c-ocorrencias');
    oc.innerHTML = '';
    estado.ocorrencias.forEach(function (o) {
      var l = document.createElement('label');
      l.style.display = 'block';
      var c = document.createElement('input');
      c.type = 'checkbox'; c.name = 'oc'; c.value = o.id;
      l.appendChild(c);
      l.appendChild(document.createTextNode(' ' + o.nome));
      oc.appendChild(l);
    });
    form.hidden = false;
    window.scrollTo(0, 0);
  }

  $('c-cancelar').addEventListener('click', function () { $('confirmar').hidden = true; atual = null; });

  function localizacao() {
    if (!estado.gps) return Promise.resolve({gps: 'recusado'});
    if (!navigator.geolocation) return Promise.resolve({gps: 'indisponivel'});
    return new Promise(function (ok) {
      navigator.geolocation.getCurrentPosition(function (p) {
        ok({gps: 'ok', latitude: p.coords.latitude.toFixed(6), longitude: p.coords.longitude.toFixed(6),
            precisao: String(Math.round(p.coords.accuracy || 0))});
      }, function (erro) {
        ok({gps: erro && erro.code === 1 ? 'recusado' : 'indisponivel'});
      }, {enableHighAccuracy: true, timeout: 20000, maximumAge: 120000});
    });
  }

  function reduzir(arquivo) {
    if (!arquivo) return Promise.resolve(null);
    if (!window.createImageBitmap || arquivo.size < 400 * 1024) return Promise.resolve(arquivo);
    return createImageBitmap(arquivo).then(function (img) {
      var escala = Math.min(1, 1600 / Math.max(img.width, img.height));
      var canvas = document.createElement('canvas');
      canvas.width = Math.round(img.width * escala); canvas.height = Math.round(img.height * escala);
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      return new Promise(function (ok) { canvas.toBlob(ok, 'image/jpeg', 0.82); });
    }).then(function (b) { return b && b.size ? b : arquivo; }, function () { return arquivo; });
  }

  $('confirmar').addEventListener('submit', function (ev) {
    ev.preventDefault();
    if (!atual) return;
    var form = ev.target, e = atual.entrega, codigo = atual.codigo;
    var entregue = form.querySelector('[name=entregue]:checked').value === '1';
    var marcadas = Array.prototype.map.call(form.querySelectorAll('[name=oc]:checked'), function (c) { return c.value; });
    if (!entregue && !marcadas.length) { $('c-erro').textContent = 'Se não entregou, marque o motivo nas ocorrências.'; return; }
    var quantidades = {};
    var invalida = false;
    e.itens.forEach(function (i) {
      var v = String(form.querySelector('[name="q_' + i.produto_id + '"]').value || '').replace(',', '.').trim();
      if (v === '' || isNaN(Number(v)) || Number(v) < 0) invalida = true;
      quantidades[i.produto_id] = v;
    });
    if (entregue && invalida) { $('c-erro').textContent = 'Confira as quantidades (só números, sem negativo).'; return; }
    var descricao = form.querySelector('[name=descricao]').value;
    var ocorrencias = marcadas.map(function (t) { return {tipo: t, descricao: descricao}; });
    var botao = form.querySelector('[type=submit]');
    botao.disabled = true;
    botao.textContent = 'Guardando…';
    Promise.all([localizacao(), reduzir(form.querySelector('[name=foto]').files[0])]).then(function (r) {
      var gps = r[0], foto = r[1], chave = novaChave();
      var campos = [{nome: 'chave', valor: chave}, {nome: 'entrega', valor: String(e.id)}, {nome: 'codigo', valor: codigo},
                    {nome: 'entregue', valor: entregue ? '1' : '0'}, {nome: 'quantidades', valor: JSON.stringify(quantidades)},
                    {nome: 'ocorrencias', valor: JSON.stringify(ocorrencias)},
                    {nome: 'recebedor', valor: form.querySelector('[name=recebedor]').value},
                    {nome: 'capturado_em', valor: new Date().toISOString()}, {nome: 'gps', valor: gps.gps}];
      ['latitude', 'longitude', 'precisao'].forEach(function (k) { if (gps[k]) campos.push({nome: k, valor: gps[k]}); });
      if (foto) campos.push({nome: 'foto', blob: foto, arquivo: 'entrega.jpg'});
      return F.guardar({chave: chave, servico: 'entregas-' + estado.viagem, url: '/entregas/enviar/',
                        rotulo: 'Entrega em ' + e.escola, campos: campos}).then(function () {
        feitas[e.id] = 'fila';
        return F.rascunho.gravar(CHAVE_LOCAL, feitas);
      });
    }).then(function () {
      form.hidden = true; atual = null;
      aviso('Entrega em ' + e.escola + ' guardada. Envia sozinha quando houver internet.');
      desenhar();
      F.enviarTudo().catch(function () {});
    }).catch(function (erro) {
      $('c-erro').textContent = (erro && erro.message) || 'Não consegui guardar. Tente de novo.';
    }).then(function () { botao.disabled = false; botao.textContent = 'Confirmar entrega'; });
  });

  // Registros com erro (o servidor não aceitou): mostra o motivo e permite refazer.
  F.aoMudar(function (itens) {
    var meus = itens.filter(function (i) { return i.servico === 'entregas-' + estado.viagem; });
    var erro = meus.filter(function (i) { return i.erro; })[0];
    if (erro) {
      aviso(erro.rotulo + ': o sistema não aceitou — ' + erro.erro + ' Toque aqui para refazer.', true);
      $('aviso-rota').onclick = function () {
        F.descartarDesde(erro.chave).then(function () {
          Object.keys(feitas).forEach(function (k) { if (feitas[k] === 'fila') delete feitas[k]; });
          return F.rascunho.gravar(CHAVE_LOCAL, feitas);
        }).then(function () { aviso(''); desenhar(); });
      };
    }
  });

  F.rascunho.ler(CHAVE_LOCAL).then(function (r) {
    feitas = (r && r.valor) || {};
    // O que o servidor já recebeu prevalece sobre o "guardado no celular".
    estado.entregas.forEach(function (e) { if (e.status !== 'pendente') delete feitas[e.id]; });
  }).catch(function () {}).then(function () {
    desenhar();
    var alvo = location.hash && document.querySelector(location.hash);
    if (alvo) alvo.scrollIntoView();
  });
})();
