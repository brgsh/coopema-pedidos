/*
 * Modelo único de tabela (telas Django). Melhora toda <table> da página sem mudar os templates:
 * - etiqueta colorida na coluna Situação/Status;  - R$ com milhar e números à direita;
 * - coluna sem nenhum valor some; coluna com o mesmo valor em todas as linhas vira "resumo" acima da tabela;
 * - busca (a partir de 8 linhas), ordenar clicando no título, filtro por situação;
 * - linha inteira abre o primeiro link dela;  - no celular, cada linha vira um cartão (via data-label).
 * Grades de digitação (com campos no corpo) e tabelas com mescla de células só ganham o visual.
 * Para ficar de fora: <table data-tc="nao">.
 */
(function () {
  'use strict';
  var SEM_ACENTO = function (s) { return String(s || '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase(); };
  var ETIQUETAS = [
    ['perigo', /vencid|cancelad|recusad|rejeitad|\berro\b|com erro|divergen|atrasad|bloquead|reprovad|denegad|inativ|falhou|sem cienc|nao concorda|excedid/],
    ['ok', /\bpag[ao]s?\b|recebid|autorizad|conferid|conclu|confirmad|\bativ[ao]s?\b|entregue|virou|em dia|aprovad|liberad|baixad|emitid|anexad|vigente|\bok\b|\bsim\b|pronto/],
    ['atencao', /a conferir|pendent|aguard|andamento|agendad|a pagar|a receber|rascunho|em aberto|\baberto|prepara|programad|solicitad|a vencer|parcial|ajuste|atribuid|\bnov[ao]s?\b|futuro|assinad/],
    ['info', /encerrad|ignorad|arquivad|substituid|\bnao\b/]
  ];
  var COLUNA_SITUACAO = /situa|status|estado|cobran/;

  function texto(el) { return (el.textContent || '').replace(/\s+/g, ' ').trim(); }
  function simples(el) { return !el.querySelector('a,button,input,select,textarea,form,table,span.etiqueta,ul,details,img'); }

  function dinheiro(s) {
    var m = /^(-?)\s*R\$\s*(-?)\s*([\d.,]+)$/.exec(s);
    if (!m) return null;
    var n = m[3], v;
    if (n.indexOf(',') >= 0) v = parseFloat(n.replace(/\./g, '').replace(',', '.'));
    else if (/^\d+\.\d{1,2}$/.test(n)) v = parseFloat(n);
    else if (/^\d{1,3}(\.\d{3})+$/.test(n)) v = parseFloat(n.replace(/\./g, ''));
    else v = parseFloat(n);
    if (isNaN(v)) return null;
    if (m[1] || m[2]) v = -v;
    return v;
  }
  function numero(s) {
    var d = dinheiro(s);
    if (d !== null) return d;
    if (/^-?\d{1,3}(\.\d{3})*(,\d+)?$/.test(s) || /^-?\d+(,\d+)?$/.test(s)) return parseFloat(s.replace(/\./g, '').replace(',', '.'));
    if (/^-?\d+\.\d+$/.test(s)) return parseFloat(s);
    return null;
  }
  function data(s) {
    var m = /^(\d{2})\/(\d{2})\/(\d{2,4})(?:\s+(\d{2}):(\d{2}))?/.exec(s);
    if (!m) return null;
    var ano = m[3].length === 2 ? 2000 + +m[3] : +m[3];
    return new Date(ano, m[2] - 1, m[1], m[4] || 0, m[5] || 0).getTime();
  }
  var BRL = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });

  function cabecalhos(table) {
    var thead = table.tHead;
    if (!thead || thead.rows.length !== 1) return null;
    var ths = Array.prototype.slice.call(thead.rows[0].cells);
    if (ths.some(function (th) { return th.colSpan > 1 || th.rowSpan > 1; })) return null;
    return ths;
  }

  function linhasDeDados(table, n) {
    var rows = [];
    Array.prototype.forEach.call(table.tBodies, function (tb) {
      Array.prototype.forEach.call(tb.rows, function (tr) { if (tr.cells.length === n) rows.push(tr); });
    });
    return rows;
  }

  function melhorar(table) {
    if (table.dataset.tc === 'nao' || table.closest('.tc') || table.closest('.data-grid') || table.parentElement.closest('table')) return;
    var embrulho = table.parentElement.classList.contains('tabela') ? table.parentElement : null;
    var tc = document.createElement('div');
    tc.className = 'tc';
    var rolagem = document.createElement('div');
    rolagem.className = 'tc-rolagem';
    if (embrulho) {
      embrulho.parentNode.insertBefore(tc, embrulho);
      tc.appendChild(rolagem); rolagem.appendChild(embrulho);
      embrulho.classList.remove('tabela'); embrulho.classList.add('tc-interno');
    } else {
      table.parentNode.insertBefore(tc, table);
      tc.appendChild(rolagem); rolagem.appendChild(table);
    }
    var ths = cabecalhos(table);
    var grade = !!table.querySelector('tbody input:not([type=hidden]), tbody select, tbody textarea');
    if (grade) tc.classList.add('tc-grade');
    if (!ths) { tc.classList.add('tc-grade'); return; }
    var nomes = ths.map(texto);
    var rows = linhasDeDados(table, ths.length);
    var vazias = Array.prototype.filter.call(table.querySelectorAll('tbody tr'), function (tr) { return tr.cells.length !== ths.length; });

    // rótulos para o modo cartão
    rows.forEach(function (tr) { Array.prototype.forEach.call(tr.cells, function (c, i) { if (nomes[i] && !c.hasAttribute('data-label')) c.setAttribute('data-label', nomes[i]); }); });

    var situacao = -1;
    ths.forEach(function (th, i) {
      var celulas = rows.map(function (tr) { return tr.cells[i]; });
      var valores = celulas.map(texto);
      var preenchidas = valores.filter(function (v) { return v && v !== '—' && v !== '-'; });
      // R$ com milhar
      celulas.forEach(function (c) {
        if (!simples(c)) return;
        var v = dinheiro(texto(c));
        if (v !== null) { c.textContent = BRL.format(v); c.classList.add('tc-num'); }
      });
      // números à direita
      if (preenchidas.length && preenchidas.filter(function (v) { return numero(v) !== null; }).length >= preenchidas.length * 0.8) {
        th.classList.add('tc-num'); celulas.forEach(function (c) { c.classList.add('tc-num'); });
      }
      // etiqueta na situação
      if (COLUNA_SITUACAO.test(SEM_ACENTO(nomes[i]))) {
        if (situacao < 0) situacao = i;
        celulas.forEach(function (c) {
          if (!simples(c)) return;
          var t = texto(c); if (!t) return;
          var s = SEM_ACENTO(t), tipo = '';
          for (var k = 0; k < ETIQUETAS.length; k++) { if (ETIQUETAS[k][1].test(s)) { tipo = ETIQUETAS[k][0]; break; } }
          c.textContent = '';
          var e = document.createElement('span'); e.className = 'etiqueta ' + tipo; e.textContent = t; c.appendChild(e);
        });
      }
      // coluna vazia some
      if (rows.length && !preenchidas.length && !celulas.some(function (c) { return !simples(c); })) {
        th.classList.add('tc-oculta'); celulas.forEach(function (c) { c.classList.add('tc-oculta'); });
      }
    });

    // coluna com o mesmo valor em todas as linhas → resumo acima
    var resumo = [];
    if (rows.length >= 4) {
      ths.forEach(function (th, i) {
        if (i === 0 || i === situacao || th.classList.contains('tc-oculta') || th.classList.contains('tc-num')) return;
        var celulas = rows.map(function (tr) { return tr.cells[i]; });
        if (celulas.some(function (c) { return !simples(c); })) return;
        var v = texto(celulas[0]);
        if (v && celulas.every(function (c) { return texto(c) === v; })) {
          resumo.push([nomes[i], v]);
          th.classList.add('tc-oculta'); celulas.forEach(function (c) { c.classList.add('tc-oculta'); });
        }
      });
    }
    if (resumo.length) {
      var r = document.createElement('div'); r.className = 'tc-resumo';
      resumo.forEach(function (p) { var s = document.createElement('span'); s.appendChild(document.createTextNode(p[0] + ': ')); var b = document.createElement('b'); b.textContent = p[1]; s.appendChild(b); r.appendChild(s); });
      tc.insertBefore(r, rolagem);
    }

    // linha inteira abre o primeiro link
    rows.forEach(function (tr) {
      var a = tr.querySelector('a[href]:not([href^="#"]):not([target=_blank])');
      if (!a || tr.querySelector('form,button,input,select')) return;
      tr.classList.add('tc-clicavel');
      tr.addEventListener('click', function (ev) {
        if (ev.target.closest('a,button,input,select,label,summary,details') || (window.getSelection && String(window.getSelection()))) return;
        if (ev.ctrlKey || ev.metaKey) window.open(a.href, '_blank'); else a.click();
      });
    });

    if (grade || rows.length < 2 || vazias.length > 1) return;

    // ordenar pelo título
    var tbody = rows[0].parentNode;
    if (rows.some(function (tr) { return tr.parentNode !== tbody; })) return;
    ths.forEach(function (th, i) {
      if (!nomes[i] || th.classList.contains('tc-oculta')) return;
      var b = document.createElement('button'); b.type = 'button'; b.className = 'tc-ordenar';
      while (th.firstChild) b.appendChild(th.firstChild);
      th.appendChild(b);
      b.addEventListener('click', function () {
        var dir = th.getAttribute('aria-sort') === 'ascending' ? -1 : 1;
        ths.forEach(function (x) { x.removeAttribute('aria-sort'); });
        th.setAttribute('aria-sort', dir === 1 ? 'ascending' : 'descending');
        var chave = function (tr) {
          var t = texto(tr.cells[i]);
          var d = data(t); if (d !== null) return [0, d];
          var n = numero(t); if (n !== null) return [0, n];
          return [1, SEM_ACENTO(t)];
        };
        var ordenadas = rows.slice().sort(function (x, y) {
          var a = chave(x), c = chave(y);
          if (a[0] !== c[0]) return a[0] - c[0];
          return (a[1] < c[1] ? -1 : a[1] > c[1] ? 1 : 0) * dir;
        });
        ordenadas.forEach(function (tr) { tbody.appendChild(tr); });
        vazias.forEach(function (tr) { tbody.appendChild(tr); });
      });
    });

    // busca e filtro por situação
    var distintos = {};
    if (situacao >= 0) rows.forEach(function (tr) { var t = texto(tr.cells[situacao]); if (t) distintos[t] = (distintos[t] || 0) + 1; });
    var nomesSit = Object.keys(distintos);
    var comFiltro = nomesSit.length >= 2 && nomesSit.length <= 8 && rows.length >= 6;
    if (rows.length < 8 && !comFiltro) return;
    var barra = document.createElement('div'); barra.className = 'tc-barra';
    var busca = document.createElement('input'); busca.type = 'search'; busca.className = 'tc-busca';
    busca.placeholder = 'Buscar nesta lista'; busca.setAttribute('aria-label', 'Buscar nesta lista');
    var contagem = document.createElement('span'); contagem.className = 'tc-contagem'; contagem.setAttribute('aria-live', 'polite');
    var escolhida = '';
    var filtros = document.createElement('div'); filtros.className = 'tc-filtros';
    function aplicar() {
      var q = SEM_ACENTO(busca.value).trim(), vis = 0;
      rows.forEach(function (tr) {
        var ok = (!q || SEM_ACENTO(texto(tr)).indexOf(q) >= 0) && (!escolhida || texto(tr.cells[situacao]) === escolhida);
        tr.hidden = !ok; if (ok) vis++;
      });
      contagem.textContent = vis === rows.length ? rows.length + (rows.length === 1 ? ' registro' : ' registros') : 'mostrando ' + vis + ' de ' + rows.length;
    }
    if (comFiltro) {
      var botoes = [];
      var botao = function (rotulo, valor) {
        var b = document.createElement('button'); b.type = 'button'; b.className = 'tc-filtro'; b.textContent = rotulo;
        b.setAttribute('aria-pressed', valor === '' ? 'true' : 'false');
        b.addEventListener('click', function () { escolhida = valor; botoes.forEach(function (x) { x.setAttribute('aria-pressed', x === b ? 'true' : 'false'); }); aplicar(); });
        botoes.push(b); filtros.appendChild(b);
      };
      botao('Todas (' + rows.length + ')', '');
      nomesSit.forEach(function (n) { botao(n + ' (' + distintos[n] + ')', n); });
    }
    if (rows.length >= 8) barra.appendChild(busca);
    if (comFiltro) barra.appendChild(filtros);
    barra.appendChild(contagem);
    busca.addEventListener('input', aplicar);
    tc.insertBefore(barra, tc.firstChild);
    aplicar();
  }

  function tudo(raiz) {
    Array.prototype.forEach.call((raiz || document).querySelectorAll('main table, .conteudo table, #conteudo table'), function (t) {
      try { melhorar(t); } catch (e) { if (window.console) console.warn('tabela não melhorada', e); }
    });
  }
  window.COOPEMA_TABELAS = { melhorar: melhorar, tudo: tudo };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', function () { tudo(); }); else tudo();
})();
