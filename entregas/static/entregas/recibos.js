/*
 * Lê o QR de cada página escaneada (no navegador, com jsQR): primeiro o canto onde a guia imprime o QR, depois a
 * página inteira, em alguns tamanhos e girada (foto torta ou página de ponta-cabeça). O código achado vai num campo
 * escondido; o servidor confere a assinatura ao anexar. Nada é anexado sem o botão.
 */
(function () {
  'use strict';
  var PADRAO = /E\d{1,9}-[0-9A-F]{10}/;
  var canvas = document.createElement('canvas');
  var ctx = canvas.getContext('2d', {willReadFrequently: true});

  function tentar(img, recorte, largura, giro) {
    var sx = recorte[0] * img.naturalWidth, sy = recorte[1] * img.naturalHeight;
    var sw = recorte[2] * img.naturalWidth, sh = recorte[3] * img.naturalHeight;
    var escala = largura / sw, w = Math.round(sw * escala), h = Math.round(sh * escala);
    canvas.width = giro % 180 ? h : w; canvas.height = giro % 180 ? w : h;
    ctx.save();
    ctx.translate(canvas.width / 2, canvas.height / 2);
    ctx.rotate(giro * Math.PI / 180);
    ctx.drawImage(img, sx, sy, sw, sh, -w / 2, -h / 2, w, h);
    ctx.restore();
    var dados = ctx.getImageData(0, 0, canvas.width, canvas.height);
    var r = window.jsQR(dados.data, canvas.width, canvas.height, {inversionAttempts: 'attemptBoth'});
    var m = r && String(r.data).toUpperCase().match(PADRAO);
    return m ? m[0] : null;
  }

  function ler(img) {
    var recortes = [[0.45, 0, 0.55, 0.4], [0, 0, 1, 0.5], [0, 0, 1, 1], [0, 0.5, 1, 0.5]];
    var larguras = [700, 1000, 1400];
    for (var g = 0; g < 360; g += 180) {
      for (var i = 0; i < recortes.length; i++) {
        for (var j = 0; j < larguras.length; j++) {
          var c = tentar(img, recortes[i], larguras[j], g);
          if (c) return c;
        }
      }
    }
    return null;
  }

  function carregar(img) {
    return new Promise(function (ok) {
      if (img.complete && img.naturalWidth) ok(img);
      else { img.loading = 'eager'; img.addEventListener('load', function () { ok(img); }, {once: true});
             img.addEventListener('error', function () { ok(null); }, {once: true}); }
    });
  }

  var imagens = Array.prototype.slice.call(document.querySelectorAll('img[data-ler="1"]'));
  var aviso = document.getElementById('leitura');
  if (!imagens.length || !window.jsQR) return;
  var achados = 0, feitos = 0;
  aviso.hidden = false;
  aviso.textContent = 'Lendo os QR das páginas… (0 de ' + imagens.length + ')';
  imagens.reduce(function (anterior, img) {
    return anterior.then(function () { return carregar(img); }).then(function (pronta) {
      var caixa = img.closest('[data-pagina]');
      var codigo = pronta ? ler(pronta) : null;
      feitos++;
      var achado = caixa.querySelector('[data-achado]');
      if (codigo) {
        achados++;
        caixa.querySelector('[data-codigo]').value = codigo;
        achado.className = 'aviso aviso-sucesso';
        var id = codigo.slice(1).split('-')[0];
        var opcao = caixa.querySelector('[data-pedido] option[value="' + id + '"]');
        achado.textContent = 'QR lido: ' + (opcao ? opcao.textContent : 'pedido ' + id) + '. Confira com o papel.';
      } else {
        achado.className = 'texto-perigo';
        achado.textContent = 'QR não lido: escolha o pedido (abra a página para ver a escola e a data).';
      }
      aviso.textContent = 'Lendo os QR das páginas… (' + feitos + ' de ' + imagens.length + ')';
      return new Promise(function (ok) { setTimeout(ok, 10); });
    });
  }, Promise.resolve()).then(function () {
    aviso.className = 'aviso ' + (achados === imagens.length ? 'aviso-sucesso' : 'aviso-atencao');
    aviso.textContent = 'QR lido em ' + achados + ' de ' + imagens.length + ' página(s). Confira e toque em "Anexar as páginas identificadas".';
  });
})();
