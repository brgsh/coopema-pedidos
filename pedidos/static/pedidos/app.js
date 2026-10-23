/*
 * App instalável: registra o service worker e oferece "Instalar o app" (Android) ou explica como adicionar à
 * tela de início (iPhone). Some quando o sistema já está aberto como app ou se a pessoa disser "agora não".
 */
(function () {
  'use strict';
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('/sw.js').catch(function () {});

  var comoApp = window.matchMedia('(display-mode: standalone)').matches || window.navigator.standalone === true;
  var logado = !!document.querySelector('.topo');
  var CHAVE = 'coopema-instalar-adiado';

  function adiado() {
    try { return Date.now() - Number(localStorage.getItem(CHAVE) || 0) < 30 * 24 * 3600 * 1000; } catch (e) { return false; }
  }

  function faixa(texto, botao, aoClicar) {
    var main = document.querySelector('main');
    if (!main || document.getElementById('instalar-app')) return;
    var div = document.createElement('div');
    div.id = 'instalar-app';
    div.className = 'aviso aviso-info';
    div.style.display = 'flex';
    div.style.flexWrap = 'wrap';
    div.style.gap = '.5rem';
    div.style.alignItems = 'center';
    var p = document.createElement('span');
    p.style.flex = '1 1 14rem';
    p.textContent = texto;
    div.appendChild(p);
    if (botao) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'btn btn-primary btn-sm';
      b.textContent = botao;
      b.onclick = aoClicar;
      div.appendChild(b);
    }
    var nao = document.createElement('button');
    nao.type = 'button';
    nao.className = 'btn btn-secondary btn-sm';
    nao.textContent = 'Agora não';
    nao.onclick = function () {
      try { localStorage.setItem(CHAVE, String(Date.now())); } catch (e) {}
      div.remove();
    };
    div.appendChild(nao);
    main.insertBefore(div, main.firstChild);
  }

  if (comoApp || !logado || adiado()) return;

  // Android (Chrome): o navegador avisa que dá para instalar.
  window.addEventListener('beforeinstallprompt', function (evento) {
    evento.preventDefault();
    faixa('📲 Instale o app da COOPEMA: abre direto da tela inicial e envia os registros do trator mesmo fechado.',
      'Instalar', function () {
        evento.prompt();
        evento.userChoice.finally(function () {
          var div = document.getElementById('instalar-app');
          if (div) div.remove();
        });
      });
  });

  // iPhone (Safari): não há botão; explica o caminho.
  var iphone = /iPhone|iPad|iPod/.test(navigator.userAgent) && !/CriOS|FxiOS/.test(navigator.userAgent);
  if (iphone) {
    faixa('📲 Para usar como app: toque em Compartilhar (o quadrado com a seta) e depois em "Adicionar à Tela de Início".');
  }
})();
