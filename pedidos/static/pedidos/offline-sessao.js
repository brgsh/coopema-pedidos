/* Só a chave da conta corrente vive nesta aba; nunca na fila/cache persistente. */
(function () {
  'use strict';
  var COOKIE='coopema_offline_owner', CHAVE='coopema-contexto-v2';
  function owner() { var p=document.cookie.split('; ').find(function(x){return x.startsWith(COOKIE+'=');});return p?decodeURIComponent(p.slice(COOKIE.length+1)):''; }
  function conferir() {
    var atual=owner(), salvo;
    try {salvo=JSON.parse(sessionStorage.getItem(CHAVE)||'null');} catch(e) {}
    if (!atual || salvo && salvo.owner!==atual) sessionStorage.removeItem(CHAVE);
    localStorage.setItem('coopema-owner-atual-v2',atual);
    return atual;
  }
  conferir();
  window.addEventListener('storage',function(e){if(e.key==='coopema-owner-atual-v2'){
    var salvo;try{salvo=JSON.parse(sessionStorage.getItem(CHAVE)||'null');}catch(x){}
    if(salvo && salvo.owner!==owner()){sessionStorage.removeItem(CHAVE);document.documentElement.style.visibility='hidden';location.reload();}
  }});
  document.addEventListener('submit',function(e){if(e.target.querySelector('button.sair')){
    sessionStorage.removeItem(CHAVE);localStorage.setItem('coopema-owner-atual-v2','');
  }});
  window.addEventListener('pageshow',conferir);
  window.CoopemaOwnerAtual=owner;
})();
