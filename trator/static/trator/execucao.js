/*
 * Tela de execução do trator (operador, no celular), feita para funcionar sem internet.
 *
 * - Cada foto é reduzida e guardada no celular assim que é tirada; os campos digitados também. Se o iPhone
 *   recarregar a página ao abrir a câmera, nada se perde.
 * - "Registrar" guarda o registro na fila (pedidos/fila.js) e avança para a próxima etapa na hora, com ou sem
 *   internet. A fila envia sozinha quando houver sinal; o servidor confere tudo de novo.
 * - O andamento local (dia, etapa, horímetros) fica guardado; se a tela vier do cache sem internet, ele vale.
 */
(function () {
  'use strict';
  var F = window.CoopemaFila;
  var servidor = JSON.parse(document.getElementById('estado-execucao').textContent);
  var chaveProgresso = 'progresso:' + servidor.servico;
  var NOMES = {saida: 'Saída', inicio: 'Início no local', fim: 'Fim do dia'};
  var estado, formAtual;

  function numero(texto) {
    var n = parseFloat(String(texto || '').replace(/\s/g, '').replace(',', '.'));
    return isNaN(n) ? null : n;
  }

  function prefixo() { return 'r:' + servidor.servico + ':' + estado.dia + ':' + estado.proxima + ':'; }

  function novaChave() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return Date.now().toString(36) + '-' + Math.random().toString(36).slice(2) + '-' + Math.random().toString(36).slice(2);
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

  function prepararFotos(form) {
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

  function restaurarFotos(form) {
    form.querySelectorAll('.foto-campo').forEach(function (campo) {
      var img = campo.querySelector('.foto-previa');
      img.hidden = true;
      campo.querySelector('.foto-texto').textContent = 'Tirar foto';
      F.rascunho.ler(prefixo() + campo.dataset.nome).then(function (r) {
        if (r && r.valor && r.valor.blob) mostrarFoto(campo, r.valor.blob);
      });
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

  function guardarCampos() {
    var valores = camposDe(formAtual).filter(function (c) {
      return ['latitude', 'longitude', 'precisao'].indexOf(c.nome) === -1;
    });
    F.rascunho.gravar(prefixo() + 'campos', valores).catch(function () {});
  }

  function restaurarCampos(form) {
    form.reset();
    var horimetro = form.querySelector('[name=horimetro]');
    if (estado.horimetro && horimetro) horimetro.value = String(estado.horimetro).replace('.', ',');
    F.rascunho.ler(prefixo() + 'campos').then(function (r) {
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

  // ─── Etapas ────────────────────────────────────────────────────────────────

  function mostrar() {
    document.querySelectorAll('.etapa-form').forEach(function (f) { f.hidden = true; });
    var titulo = document.getElementById('passo-titulo');
    document.getElementById('concluido').hidden = !estado.concluido;
    document.getElementById('sem-etapa').hidden = !!(estado.proxima || estado.concluido);
    if (!estado.proxima) { titulo.textContent = ''; return; }
    formAtual = document.querySelector('.etapa-form[data-etapa="' + estado.proxima + '"]');
    titulo.textContent = 'Dia ' + estado.dia + ' · ' + NOMES[estado.proxima];
    formAtual.hidden = false;
    restaurarCampos(formAtual);
    restaurarFotos(formAtual);
    pegarLocalizacao(formAtual);
  }

  function erroDeValidacao(form) {
    var etapa = form.dataset.etapa;
    if (!form.querySelector('[name=latitude]').value) return 'Falta a localização. Toque no aviso da localização para tentar de novo.';
    var h = numero(form.querySelector('[name=horimetro]').value);
    if (h === null) return 'Informe o horímetro.';
    if (etapa === 'fim' && estado.horimetro_inicio !== null && h <= numero(estado.horimetro_inicio)) {
      return 'O horímetro do fim tem que ser maior que o do início (' + estado.horimetro_inicio + ').';
    }
    if (etapa !== 'fim' && estado.n > 0 && h < numero(estado.horimetro)) {
      return 'O horímetro não pode ser menor que o último registrado (' + estado.horimetro + ').';
    }
    var perguntas = form.querySelectorAll('[data-pergunta]');
    for (var i = 0; i < perguntas.length; i++) {
      var p = perguntas[i];
      var marcada = p.querySelector('input:checked');
      var texto = p.querySelector('input[type=text]');
      var resposta = marcada ? marcada.value : (texto ? texto.value.trim() : '');
      if (!resposta && p.dataset.obrigatoria) return 'Responda o checklist: ' + p.dataset.texto;
      if (resposta && p.dataset.esperada && p.dataset.bloqueia && resposta !== p.dataset.esperada) {
        return 'Não siga com o serviço: ' + p.dataset.texto + ' — avise a COOPEMA.';
      }
    }
    if (etapa === 'fim' && !form.querySelector('[name=continua]:checked')) return 'Diga se o serviço foi concluído ou continua amanhã.';
    return null;
  }

  function fotosGuardadas(form) {
    var campos = Array.prototype.slice.call(form.querySelectorAll('.foto-campo'));
    return Promise.all(campos.map(function (campo) {
      return F.rascunho.ler(prefixo() + campo.dataset.nome).then(function (r) {
        return {campo: campo, valor: r && r.valor};
      });
    }));
  }

  function registrar(evento) {
    evento.preventDefault();
    var form = evento.target;
    var erro = erroDeValidacao(form);
    if (erro) { alert(erro); return; }
    var botao = form.querySelector('[type=submit]');
    fotosGuardadas(form).then(function (fotos) {
      var falta = fotos.filter(function (f) { return f.campo.dataset.obrigatoria && !(f.valor && f.valor.blob); })[0];
      if (falta) { alert('Tire a ' + falta.campo.querySelector('label').textContent.trim().toLowerCase() + '.'); return; }
      botao.disabled = true;
      var etapa = form.dataset.etapa;
      var campos = camposDe(form).concat([
        {nome: 'etapa', valor: etapa}, {nome: 'dia', valor: String(estado.dia)},
        {nome: 'capturado_em', valor: new Date().toISOString()}
      ]);
      fotos.forEach(function (f) {
        if (f.valor && f.valor.blob) campos.push({nome: f.campo.dataset.nome, blob: f.valor.blob, arquivo: f.valor.arquivo});
      });
      var chave = novaChave();
      campos.push({nome: 'chave', valor: chave});
      var item = {chave: chave, servico: servidor.servico, url: estado.enviar, etapa: etapa, dia: estado.dia,
                  rotulo: 'Dia ' + estado.dia + ' · ' + NOMES[etapa], campos: campos};
      var h = numero(form.querySelector('[name=horimetro]').value);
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
        mensagem('✓ ' + NOMES[etapa] + ' registrada. ' + (navigator.onLine === false ? 'Sem internet: fica guardada no celular e vai sozinha quando tiver sinal.' : 'Enviando…'), 'success');
        mostrar();
        enviar();
      });
    }).catch(function (e) {
      botao.disabled = false;
      alert('Não foi possível guardar o registro no celular: ' + (e && e.message || e));
    });
  }

  // ─── Fila deste serviço ────────────────────────────────────────────────────

  function mensagem(texto, tipo) {
    var lista = document.querySelector('ul.mensagens');
    if (!lista) {
      lista = document.createElement('ul');
      lista.className = 'mensagens';
      document.querySelector('main').insertBefore(lista, document.querySelector('main').firstChild);
    }
    var li = document.createElement('li');
    li.className = 'msg msg-' + (tipo || 'info');
    li.textContent = texto;
    lista.appendChild(li);
  }

  function enviar() {
    F.enviarTudo().then(enviarResultado).catch(function () {});
  }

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
    if (comErro) {
      var refazer = document.createElement('button');
      refazer.type = 'button';
      refazer.className = 'btn btn-danger btn-sm';
      refazer.textContent = 'Descartar e refazer a partir deste';
      refazer.onclick = function () {
        if (!confirm('Descartar este registro e os seguintes deste serviço? Você vai registrar de novo.')) return;
        F.descartarDesde(comErro.chave).then(function () {
          return F.rascunho.gravar(chaveProgresso, null);
        }).then(function () { location.reload(); });
      };
      botoes.appendChild(refazer);
    } else {
      var agora = document.createElement('button');
      agora.type = 'button';
      agora.className = 'btn btn-secondary btn-sm';
      agora.textContent = 'Tentar enviar agora';
      agora.onclick = function () {
        F.enviarTudo().then(function (r) { if (r.problema) mensagem(r.problema, 'warning'); enviarResultado(r); });
      };
      botoes.appendChild(agora);
    }
    div.appendChild(botoes);
    caixa.appendChild(div);
  }

  function enviarResultado(r) {
    r.mensagens.forEach(function (t) { mensagem(t, 'success'); });
    r.avisos.forEach(function (t) { mensagem(t, 'warning'); });
  }

  // ─── Início ────────────────────────────────────────────────────────────────

  document.querySelectorAll('.etapa-form').forEach(function (form) {
    prepararFotos(form);
    form.addEventListener('submit', registrar);
    form.addEventListener('input', function () { if (form === formAtual) guardarCampos(); });
    form.addEventListener('change', function () { if (form === formAtual) guardarCampos(); });
    form.querySelector('.gps-status').addEventListener('click', function () { pegarLocalizacao(form); });
  });
  F.aoMudar(desenharFila);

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
