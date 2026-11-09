/*
 * Tela de execução do trator (operador, no celular), feita para funcionar sem internet.
 *
 * - Cada foto é reduzida e guardada no celular assim que é tirada; os campos digitados também. Se o iPhone
 *   recarregar a página ao abrir a câmera, nada se perde (comum.js).
 * - "Registrar" guarda o registro na fila (pedidos/fila.js) e avança para a próxima etapa na hora, com ou sem
 *   internet. A fila envia sozinha quando houver sinal; o servidor confere tudo de novo.
 * - O andamento local (dia, etapa, horímetros) fica guardado; se a tela vier do cache sem internet, ele vale.
 * - Saída e início só aparecem depois da vistoria da manhã do trator e do implemento (vistoria.js).
 */
(function () {
  'use strict';
  var host=document.getElementById('estado-execucao');if(!host||host.dataset.iniciado==='1')return;host.dataset.iniciado='1';
  var remover=[];function observar(f){var r=F.aoMudar(f);if(r)remover.push(r);}
  window.addEventListener('coopema-captura-sair',function(){remover.forEach(function(r){r();});},{once:true});
  var F = window.CoopemaFila, C = window.TratorComum;
  var servidor = JSON.parse(document.getElementById('estado-execucao').textContent);
  var chaveProgresso = 'progresso:' + servidor.servico;
  var NOMES = {saida: 'Saída', inicio: 'Início no local', fim: 'Fim do dia'};
  var estado, formAtual;

  function prefixo() { return 'r:' + servidor.servico + ':' + estado.dia + ':' + estado.proxima + ':'; }

  // ─── Vistoria da manhã ─────────────────────────────────────────────────────

  // Promessa de [{nome, estado}] dos equipamentos do serviço sem vistoria aprovada hoje (vazia = pode seguir).
  function vistoriasFaltando() {
    var dia = C.hoje();
    var doServidor = servidor.vistorias.data === dia ? servidor.vistorias.estados : {};
    return C.vistoriasLocais(dia).then(function (locais) {
      return servidor.equipamentos.map(function (e) {
        return {nome: e.nome, estado: locais[e.id] || doServidor[e.id] || 'pendente'};
      }).filter(function (e) { return e.estado !== 'ok'; });
    });
  }

  function mostrarBloqueio(faltando) {
    var caixa = document.getElementById('falta-vistoria');
    var lista = caixa.querySelector('.falta-lista');
    lista.innerHTML = '';
    faltando.forEach(function (e) {
      var li = document.createElement('li');
      li.textContent = e.nome + ': ' + ({pendente: 'falta a vistoria de hoje', reprovada: 'REPROVADO na vistoria — não use',
                                          parado: 'parado em manutenção'}[e.estado] || e.estado);
      lista.appendChild(li);
    });
    caixa.hidden = false;
  }

  // ─── Etapas ────────────────────────────────────────────────────────────────

  function mostrar() {
    document.querySelectorAll('.etapa-form').forEach(function (f) { f.hidden = true; });
    document.getElementById('falta-vistoria').hidden = true;
    var titulo = document.getElementById('passo-titulo');
    document.getElementById('concluido').hidden = !estado.concluido;
    document.getElementById('sem-etapa').hidden = !!(estado.proxima || estado.concluido);
    if (!estado.proxima) { titulo.textContent = ''; return; }
    formAtual = document.querySelector('.etapa-form[data-etapa="' + estado.proxima + '"]');
    titulo.textContent = 'Dia ' + estado.dia + ' · ' + NOMES[estado.proxima];
    var precisaVistoria = estado.proxima === 'saida' || estado.proxima === 'inicio';
    (precisaVistoria ? vistoriasFaltando() : Promise.resolve([])).then(function (faltando) {
      if (faltando.length) { mostrarBloqueio(faltando); return; }
      formAtual.hidden = false;
      formAtual.reset();
      var horimetro = formAtual.querySelector('[name=horimetro]');
      if (estado.horimetro && horimetro) horimetro.value = String(estado.horimetro).replace('.', ',');
      C.restaurarCampos(formAtual, prefixo() + 'campos');
      C.restaurarFotos(formAtual, prefixo);
      C.pegarLocalizacao(formAtual);
    });
  }

  function erroDeValidacao(form) {
    var etapa = form.dataset.etapa;
    if (!form.querySelector('[name=latitude]').value) return 'Falta a localização. Toque no aviso da localização para tentar de novo.';
    var h = C.numero(form.querySelector('[name=horimetro]').value);
    if (h === null) return 'Informe o horímetro.';
    if (etapa === 'fim' && estado.horimetro_inicio !== null && h <= C.numero(estado.horimetro_inicio)) {
      return 'O horímetro do fim tem que ser maior que o do início (' + estado.horimetro_inicio + ').';
    }
    if (etapa !== 'fim' && estado.n > 0 && h < C.numero(estado.horimetro)) {
      return 'O horímetro não pode ser menor que o último registrado (' + estado.horimetro + ').';
    }
    var checklist = C.conferirChecklist(form);
    if (checklist.erro) return checklist.erro;
    if (checklist.bloqueios.length) return 'Não siga com o serviço: ' + checklist.bloqueios.join('; ') + ' — avise a COOPEMA.';
    if (etapa === 'fim' && !form.querySelector('[name=continua]:checked')) return 'Diga se o serviço foi concluído ou continua amanhã.';
    return null;
  }

  function registrar(evento) {
    evento.preventDefault();
    var form = evento.target;
    var erro = erroDeValidacao(form);
    if (erro) { alert(erro); return; }
    var botao = form.querySelector('[type=submit]');
    C.fotosGuardadas(form, prefixo).then(function (fotos) {
      var falta = C.conferirFotos(fotos);
      if (falta) { alert(falta); return; }
      botao.disabled = true;
      var etapa = form.dataset.etapa;
      var chave = C.novaChave();
      var campos = C.camposDe(form).concat([
        {nome: 'etapa', valor: etapa}, {nome: 'dia', valor: String(estado.dia)},
        {nome: 'capturado_em', valor: new Date().toISOString()}, {nome: 'chave', valor: chave}
      ], C.camposDasFotos(fotos));
      var item = {chave: chave, servico: servidor.servico, url: estado.enviar, etapa: etapa, dia: estado.dia,
                  rotulo: 'Dia ' + estado.dia + ' · ' + NOMES[etapa], campos: campos};
      var h = C.numero(form.querySelector('[name=horimetro]').value);
      var continua = etapa === 'fim' && form.querySelector('[name=continua]:checked').value === 'sim';
      var antigo = prefixo();
      return F.guardar(item).then(function () {
        estado.n += 1;
        estado.horimetro = String(h);
        if (etapa === 'saida') estado.proxima = 'inicio';
        else if (etapa === 'inicio') { estado.proxima = 'fim'; estado.horimetro_inicio = String(h); }
        else if (continua) { estado.dia += 1; estado.proxima = 'inicio'; estado.horimetro_inicio = null; }
        else { estado.proxima = null; estado.concluido = true; }
        return F.rascunho.gravar(chaveProgresso, estado);
      }).then(function () {
        return F.rascunho.apagarPrefixo(antigo);
      }).then(function () {
        botao.disabled = false;
        window.scrollTo(0, 0);
        C.mensagem('✓ ' + NOMES[etapa] + ' registrada. ' + (navigator.onLine === false
          ? 'Sem internet: fica guardada no celular e vai sozinha quando tiver sinal.' : 'Enviando…'), 'success');
        mostrar();
        F.enviarTudo().then(C.resultadoDoEnvio).catch(function () {});
      });
    }).catch(function (e) {
      botao.disabled = false;
      alert('Não foi possível guardar o registro no celular: ' + (e && e.message || e));
    });
  }

  // ─── Fila deste serviço ────────────────────────────────────────────────────

  function desenharFila(itens) {
    var caixa = document.getElementById('fila-servico');
    var meus = itens.filter(function (i) { return i.servico === servidor.servico; });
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
      linha.textContent = i.rotulo + (i.erro ? ' — ' + i.erro : ' — aguardando envio');
      div.appendChild(linha);
    });
    var botoes = document.createElement('div');
    botoes.className = 'botoes';
    botoes.style.marginTop = '.5rem';
    var botao = document.createElement('button');
    botao.type = 'button';
    if (comErro) {
      botao.className = 'btn btn-danger btn-sm';
      botao.textContent = 'Descartar e refazer a partir deste';
      botao.onclick = function () {
        if (!confirm('Descartar este registro e os seguintes deste serviço? Você vai registrar de novo.')) return;
        F.descartarDesde(comErro.chave).then(function () {
          return F.rascunho.gravar(chaveProgresso, null);
        }).then(function () { location.reload(); });
      };
    } else {
      botao.className = 'btn btn-secondary btn-sm';
      botao.textContent = 'Tentar enviar agora';
      botao.onclick = function () {
        F.enviarTudo().then(function (r) { if (r.problema) C.mensagem(r.problema, 'warning'); C.resultadoDoEnvio(r); });
      };
    }
    botoes.appendChild(botao);
    div.appendChild(botoes);
    caixa.appendChild(div);
  }

  // ─── Início ────────────────────────────────────────────────────────────────

  document.querySelectorAll('.etapa-form').forEach(function (form) {
    C.prepararFotos(form, prefixo);
    form.addEventListener('submit', registrar);
    form.addEventListener('input', function () { if (form === formAtual) C.guardarCampos(form, prefixo() + 'campos'); });
    form.addEventListener('change', function () { if (form === formAtual) C.guardarCampos(form, prefixo() + 'campos'); });
    form.querySelector('.gps-status').addEventListener('click', function () { C.pegarLocalizacao(form); });
  });
  observar(desenharFila);

  F.rascunho.ler(chaveProgresso).then(function (r) {
    var local = r && r.valor;
    // Vale o que estiver mais adiantado: o servidor (se a tela veio da internet e já recebeu tudo) ou o celular.
    estado = local && local.n > servidor.n ? local : JSON.parse(JSON.stringify(servidor));
    estado.concluido = !!estado.concluido;
    mostrar();
    F.itens().then(desenharFila);
  }, function () {
    estado = JSON.parse(JSON.stringify(servidor));
    mostrar();
  });
})();
