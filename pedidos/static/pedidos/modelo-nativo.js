/* Somente navegação e acessibilidade; não lê nem altera fila, conta ou formulários. */
(function(){
 'use strict';
 // Os ícones de ajuda gerados pelo seletor nativo precisam de papel acessível.
 addEventListener('load',function(){document.querySelectorAll('.admin-coopema .help-tooltip[aria-label]:not([role])').forEach(function(e){e.setAttribute('role','img');});});
 var panel=document.getElementById('painel-menu'),main=document.getElementById('conteudo'),overlay=document.querySelector('.fundo-menu'),openers=Array.from(document.querySelectorAll('.menu-botao,.abrir-menu')),close=document.querySelector('.menu-fechar'),previous=null;
 if(panel){
  function setOpen(open){panel.classList.toggle('aberto',open);openers.forEach(function(b){b.setAttribute('aria-expanded',String(open));});var mobile=matchMedia('(max-width:740px)').matches,modal=open&&mobile;if(overlay)overlay.hidden=!modal;if(main)main.inert=modal;if(modal){panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','true');document.body.style.overflow='hidden';close?.focus();}else{panel.removeAttribute('role');panel.removeAttribute('aria-modal');document.body.style.overflow='';if(!open&&previous?.isConnected)previous.focus();}}
  openers.forEach(function(b){b.addEventListener('click',function(){previous=b;setOpen(!panel.classList.contains('aberto'));});});close?.addEventListener('click',function(){setOpen(false);});overlay?.addEventListener('click',function(){setOpen(false);});
  document.addEventListener('keydown',function(e){if(!panel.classList.contains('aberto')||!matchMedia('(max-width:740px)').matches)return;if(e.key==='Escape'){e.preventDefault();setOpen(false);}if(e.key==='Tab'){var fields=Array.from(panel.querySelectorAll('a[href],button:not([disabled])')).filter(function(n){return n.getClientRects().length;});var first=fields[0],last=fields[fields.length-1];if(e.shiftKey&&document.activeElement===first){e.preventDefault();last?.focus();}else if(!e.shiftKey&&document.activeElement===last){e.preventDefault();first?.focus();}}});addEventListener('resize',function(){if(!matchMedia('(max-width:740px)').matches)setOpen(false);});
 }
 document.querySelectorAll('.tabela,.results').forEach(function(t){t.tabIndex=0;t.setAttribute('role','region');if(!t.hasAttribute('aria-label'))t.setAttribute('aria-label','Tabela: '+(document.querySelector('h1')?.textContent||'dados da página').trim());});
})();

/* O menu da conta usa a mesma navegação por teclado do shell Next. */
document.querySelectorAll('.usuario-menu').forEach(function(menu) {
 menu.addEventListener('keydown', function(evento) {
  if (evento.key === 'Escape') {
   menu.open = false;
   menu.querySelector('summary')?.focus();
  }
 });
});
