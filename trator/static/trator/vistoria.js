/*
 * Vistoria da manhã (operador, no celular), sem precisar de internet: um bloco por equipamento. Ao registrar,
 * a vistoria entra na fila (pedidos/fila.js) e fica marcada no celular como feita hoje, o que libera a saída e
 * o início dos serviços na tela de execução mesmo antes de chegar ao servidor.
 */
(function () {
  'use strict';
  var host=document.getElementById('estado-vistoria');if(!host||host.dataset.iniciado==='1')return;host.dataset.iniciado='1';
  var remover=[];function observar(f){var r=F.aoMudar(f);if(r)remover.push(r);}
  window.addEventListener('coopema-captura-sair',function(){remover.forEach(function(r){r();});},{once:true});
  var F = window.CoopemaFila, C = window.TratorComum;
  var servidor = JSON.parse(document.getElementById('estado-vistoria').textContent);
  var dia = C.hoje();

  function prefixoDe(form) { return function () { return 'v:' + dia + ':' + form.dataset.equipamento + ':'; }; }

  function mostrarSituacao(form, situacao) {
    var bloco = form.closest('.vistoria-equipamento');
    var resumo = bloco.querySelector('.vistoria-situacao');
    var textos = {ok: '✓ Vistoria de hoje feita.', reprovada: '⛔ Reprovado na vistoria de hoje: não use. A COOPEMA precisa liberar.',
                  parado: '⛔ Parado em manutenção. Depois que a COOPEMA liberar, faça a vistoria.'};
    var pendente = !textos[situacao];
    form.hidden = !pendente;
    resumo.hidden = pendente;
    if (!pendente) {
      resumo.textContent = textos[situacao];
      resumo.className = 'aviso vistoria-situacao ' + (situacao === 'ok' ? 'aviso-info' : 'aviso-perigo');
    }
    return pendente;
  }

  function registrar(evento) {
    evento.preventDefault();
    var form = evento.target, prefixo = prefixoDe(form);
    if (!form.querySelector('[name=latitude]').value) { alert('Falta a localização. Toque no aviso da localização para tentar de novo.'); return; }
    var horimetro = form.querySelector('[name=horimetro]');
    if (horimetro && C.numero(horimetro.value) === null) { alert('Informe o horímetro.'); return; }
    var checklist = C.conferirChecklist(form);
    if (checklist.erro) { alert(checklist.erro); return; }
    var reprova = checklist.bloqueios.length > 0;
    if (reprova && !confirm('Com essa resposta (' + checklist.bloqueios.join('; ') + '), o ' + form.dataset.nome +
                           ' fica REPROVADO e parado até a COOPEMA liberar. Confirmar?')) return;
    var botao = form.querySelector('[type=submit]');
    C.fotosGuardadas(form, prefixo).then(function (fotos) {
      var falta = C.conferirFotos(fotos);
      if (falta) { alert(falta); return; }
      botao.disabled = true;
      var chave = C.novaChave();
      var campos = C.camposDe(form).concat([
        {nome: 'capturado_em', valor: new Date().toISOString()}, {nome: 'chave', valor: chave}
      ], C.camposDasFotos(fotos));
      return F.guardar({chave: chave, servico: 'vistoria-' + form.dataset.equipamento, url: form.dataset.url,
                        rotulo: 'Vistoria · ' + form.dataset.nome, campos: campos}).then(function () {
        return C.marcarVistoria(dia, form.dataset.equipamento, reprova ? 'reprovada' : 'ok');
      }).then(function () {
        return F.rascunho.apagarPrefixo(prefixo());
      }).then(function () {
        botao.disabled = false;
        mostrarSituacao(form, reprova ? 'reprovada' : 'ok');
        C.mensagem(reprova ? '⛔ ' + form.dataset.nome + ' reprovado. Avise a COOPEMA.'
          : '✓ Vistoria do ' + form.dataset.nome + ' registrada.' + (navigator.onLine === false
            ? ' Sem internet: fica guardada no celular e vai sozinha quando tiver sinal.' : ''), reprova ? 'error' : 'success');
        F.enviarTudo().then(C.resultadoDoEnvio).catch(function () {});
      });
    }).catch(function (e) {
      botao.disabled = false;
      alert('Não foi possível guardar a vistoria no celular: ' + (e && e.message || e));
    });
  }

  C.vistoriasLocais(dia).then(function (locais) {
    var doServidor = servidor.data === dia ? servidor.estados : {};
    document.querySelectorAll('.vistoria-form').forEach(function (form) {
      var id = form.dataset.equipamento, prefixo = prefixoDe(form);
      // O servidor manda quando o equipamento está parado; senão, vale o que o celular registrou hoje.
      var situacao = doServidor[id] === 'parado' ? 'parado' : (locais[id] || doServidor[id] || 'pendente');
      C.prepararFotos(form, prefixo);
      form.addEventListener('submit', registrar);
      form.addEventListener('input', function () { C.guardarCampos(form, prefixo() + 'campos'); });
      form.addEventListener('change', function () { C.guardarCampos(form, prefixo() + 'campos'); });
      form.querySelector('.gps-status').addEventListener('click', function () { C.pegarLocalizacao(form); });
      if (mostrarSituacao(form, situacao)) {
        var horimetro = form.querySelector('[name=horimetro]');
        if (horimetro && form.dataset.horimetro) horimetro.value = form.dataset.horimetro.replace('.', ',');
        C.restaurarCampos(form, prefixo() + 'campos');
        C.restaurarFotos(form, prefixo);
        C.pegarLocalizacao(form);
      }
    });
  });
})();
