/*
 * Caderno de campo do produtor sem internet. Escolhe a lavoura (ciclo), o que fez e registra: o registro entra na
 * fila do celular (pedidos/fila.js) e vai sozinho quando houver sinal. Fotos e campos ficam guardados enquanto
 * preenche (trator/comum.js). Na colheita, o código do lote aparece na hora, para anotar na caixa.
 */
(function () {
  'use strict';
  var host=document.getElementById('estado-campo');if(!host||host.dataset.iniciado==='1')return;host.dataset.iniciado='1';
  var remover=[];function observar(f){var r=F.aoMudar(f);if(r)remover.push(r);}
  window.addEventListener('coopema-captura-sair',function(){remover.forEach(function(r){r();});},{once:true});
  var F = window.CoopemaFila, C = window.TratorComum;
  var estado = JSON.parse(document.getElementById('estado-campo').textContent);
  var NOMES = {plantio: 'Plantio', aplicacao: 'Aplicação de insumo', operacao: 'Trato cultural', colheita: 'Colheita',
               ocorrencia: 'Ocorrência'};
  var ciclo = null, aberto = null;

  function prefixo() { return 'c:' + (ciclo ? ciclo.id : 0) + ':' + aberto + ':'; }
  function formDe(acao) { return document.querySelector('.campo-form[data-acao="' + acao + '"]'); }

  // Andamento guardado no celular: lavouras plantadas e lotes criados sem internet.
  function local() {
    return F.rascunho.ler('caderno:local').then(function (r) { return (r && r.valor) || {plantados: [], lotes: []}; });
  }

  function escolherCiclo(id) {
    ciclo = estado.ciclos.filter(function (c) { return String(c.id) === String(id); })[0];
    document.getElementById('acoes').hidden = !ciclo;
    document.querySelectorAll('.campo-form').forEach(function (f) { f.hidden = true; });
    aberto = null;
    local().then(function (l) {
      var plantado = ciclo.status !== 'planejado' || l.plantados.indexOf(ciclo.id) > -1;
      // .btn tem display próprio, que venceria o atributo hidden.
      document.querySelector('[data-abrir="plantio"]').style.display = plantado ? 'none' : '';
      document.querySelector('[data-abrir="colheita"]').style.display = plantado ? '' : 'none';
    });
  }

  function abrir(acao) {
    aberto = acao;
    document.querySelectorAll('.campo-form').forEach(function (f) { f.hidden = f.dataset.acao !== acao; });
    var form = formDe(acao);
    form.querySelector('.campo-titulo').textContent = NOMES[acao] + ' — ' + ciclo.rotulo;
    form.reset();
    var area = form.querySelector('[name$="-area"]');
    if (area) area.value = String(ciclo.area).replace('.', ',');
    var data = form.querySelector('[name$="-data"]');
    if (data && !data.value) data.value = C.hoje();
    C.restaurarCampos(form, prefixo() + 'campos');
    C.restaurarFotos(form, prefixo);
    form.scrollIntoView({behavior: 'smooth'});
  }

  function codigoDoLote(data, conhecidos) {
    var base = (ciclo.lote + '-' + data.slice(2, 4) + data.slice(5, 7) + data.slice(8, 10)).toUpperCase();
    var codigo = base, n = 1;
    while (conhecidos.indexOf(codigo) > -1) { n += 1; codigo = base + '-' + n; }
    return codigo;
  }

  function registrar(evento) {
    evento.preventDefault();
    var form = evento.target, acao = form.dataset.acao;
    if (!form.reportValidity()) return;
    var botao = form.querySelector('[type=submit]');
    C.fotosGuardadas(form, prefixo).then(function (fotos) {
      if (acao === 'aplicacao' && form.querySelector('[name="aplicacao-tipo"]').value === 'agrotoxico' &&
          !form.querySelector('[name="aplicacao-receituario"]').value.trim() && !C.camposDasFotos(fotos).length) {
        alert('Agrotóxico: informe o número do receituário agronômico ou tire a foto dele.');
        return;
      }
      botao.disabled = true;
      return local().then(function (l) {
        var chave = C.novaChave();
        var campos = C.camposDe(form).concat([
          {nome: 'acao', valor: acao}, {nome: 'ciclo', valor: String(ciclo.id)}, {nome: 'chave', valor: chave},
          {nome: 'capturado_em', valor: new Date().toISOString()}
        ], C.camposDasFotos(fotos));
        var rotulo = NOMES[acao] + ' · ' + ciclo.rotulo, lote = null;
        if (acao === 'colheita') {
          lote = codigoDoLote(form.querySelector('[name="colheita-data"]').value, estado.lotes.concat(l.lotes));
          campos.push({nome: 'lote', valor: lote});
          rotulo += ' · lote ' + lote;
          l.lotes.push(lote);
        }
        if (acao === 'plantio') l.plantados.push(ciclo.id);
        var antigo = prefixo();
        return F.guardar({chave: chave, servico: 'caderno-' + ciclo.id, url: estado.enviar, rotulo: rotulo,
                          campos: campos}).then(function () {
          return F.rascunho.gravar('caderno:local', l);
        }).then(function () {
          return F.rascunho.apagarPrefixo(antigo);
        }).then(function () {
          botao.disabled = false;
          form.hidden = true;
          window.scrollTo(0, 0);
          if (lote) {
            C.mensagem('🧺 Colheita registrada. Anote na caixa o LOTE ' + lote, 'success');
            alert('Anote na caixa:\nLOTE ' + lote);
          } else {
            C.mensagem('✓ ' + NOMES[acao] + ' registrado(a).' + (navigator.onLine === false
              ? ' Sem internet: fica guardado no celular e vai sozinho quando tiver sinal.' : ''), 'success');
          }
          escolherCiclo(ciclo.id);
          F.enviarTudo().then(C.resultadoDoEnvio).catch(function () {});
        });
      });
    }).catch(function (e) {
      botao.disabled = false;
      alert('Não foi possível guardar o registro no celular: ' + (e && e.message || e));
    });
  }

  function desenharFila(itens) {
    var caixa = document.getElementById('fila-caderno');
    var meus = itens.filter(function (i) { return String(i.servico).indexOf('caderno-') === 0; });
    caixa.innerHTML = '';
    if (!meus.length) return;
    var div = document.createElement('div');
    var comErro = meus.filter(function (i) { return i.erro; })[0];
    div.className = 'aviso ' + (comErro ? 'aviso-perigo' : 'aviso-atencao');
    var titulo = document.createElement('strong');
    titulo.textContent = comErro ? 'O sistema não aceitou um registro' : meus.length + ' registro(s) guardado(s) no celular, esperando internet';
    div.appendChild(titulo);
    meus.forEach(function (i) {
      var linha = document.createElement('div');
      linha.textContent = i.rotulo + (i.erro ? ' — ' + i.erro : '');
      div.appendChild(linha);
    });
    var botao = document.createElement('button');
    botao.type = 'button';
    botao.style.marginTop = '.5rem';
    if (comErro) {
      botao.className = 'btn btn-danger btn-sm';
      botao.textContent = 'Descartar este registro (e os seguintes da mesma lavoura)';
      botao.onclick = function () {
        if (confirm('Descartar? Depois registre de novo, corrigido.')) F.descartarDesde(comErro.chave);
      };
    } else {
      botao.className = 'btn btn-secondary btn-sm';
      botao.textContent = 'Tentar enviar agora';
      botao.onclick = function () {
        F.enviarTudo().then(function (r) { if (r.problema) C.mensagem(r.problema, 'warning'); C.resultadoDoEnvio(r); });
      };
    }
    div.appendChild(botao);
    caixa.appendChild(div);
  }

  document.querySelectorAll('input[name="ciclo-escolhido"]').forEach(function (r) {
    r.addEventListener('change', function () { escolherCiclo(r.value); });
  });
  document.querySelectorAll('[data-abrir]').forEach(function (b) {
    b.addEventListener('click', function () { abrir(b.dataset.abrir); });
  });
  document.querySelectorAll('.campo-form').forEach(function (form) {
    C.prepararFotos(form, prefixo);
    form.addEventListener('submit', registrar);
    form.addEventListener('input', function () { if (form.dataset.acao === aberto) C.guardarCampos(form, prefixo() + 'campos'); });
    form.addEventListener('change', function () { if (form.dataset.acao === aberto) C.guardarCampos(form, prefixo() + 'campos'); });
  });
  observar(desenharFila);
  F.itens().then(desenharFila);
})();
