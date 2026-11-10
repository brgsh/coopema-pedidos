import copy,logging
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction,IntegrityError,OperationalError
from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone
from pedidos.api_interface import contrato,corpo,erro
from pedidos.perfis import perfil,NOMES
from pedidos.navegacao import menu
from .models import TelaPerfil,Publicacao
from .esquema import validar,padrao,catalogo,TIPOS,ICONES

class Conflito(Exception):pass

def alvo(value):
 if not isinstance(value,str)or value not in NOMES:raise ValidationError('Perfil não permitido.')
 return value

def dto_version(obj):
 return {'numero':obj.numero,'autor':obj.autor_nome,'data':obj.criada_em,'acao':obj.acao,'origem':obj.origem.numero if obj.origem_id else None,'padrao':obj.layout is None}

def estado(role,page=1):
 st=TelaPerfil.objects.filter(tela='inicio',perfil=role).select_related('publicada').first();pages=Paginator(st.versoes.select_related('origem').all()if st else Publicacao.objects.none(),20);p=pages.get_page(page)
 return {'versao':1,'tela':'inicio','perfil':role,'revisao':st.revisao if st else 0,'rascunho':st.rascunho if st else None,'publicada':dto_version(st.publicada)if st and st.publicada_id else None,'layout_publicado':st.publicada.layout if st and st.publicada_id else None,'editado_em':st.editado_em if st else None,'historico':[dto_version(x)for x in p],'paginacao':{'pagina':p.number,'paginas':p.paginator.num_pages,'total':p.paginator.count},'padrao':padrao(),'catalogo':{'perfis':[{'id':k,'titulo':'Escola'if k=='cliente'else v}for k,v in NOMES.items()],'tipos':[{'id':k,'titulo':v}for k,v in TIPOS.items()],'icones':ICONES,'atalhos':catalogo(role)}}

@contrato()
def atual(request):
 if 'perfil'in request.GET:return erro('permissao','O perfil é determinado pela sessão autenticada.',403)
 role=perfil(request.user);st=TelaPerfil.objects.filter(tela='inicio',perfil=role).select_related('publicada').first();layout=None;publication=None;notice=''
 if st and st.publicada_id:
  publication={'numero':st.publicada.numero,'data':st.publicada.criada_em}
  if st.publicada.layout is not None:
   try:layout=validar(st.publicada.layout,role)
   except ValidationError:
    logging.getLogger(__name__).warning('Layout inválido ignorado: estado %s',st.pk);notice='Layout personalizado indisponível. Usando a página padrão.'
  if layout:
   allowed={i['href']for g in menu(request.user,request)for i in g['itens']};bindings={x['id']for x in catalogo(role)if x['href']in allowed}
   layout['elementos']=[n for n in layout['elementos']if n['tipo']!='atalho'or n['props']['destino']in bindings]
 return JsonResponse({'versao':1,'tela':'inicio','perfil':role,'layout':layout,'publicacao':publication,'aviso':notice,'atalhos':catalogo(role)if role in NOMES else []})

@contrato(permissao='layout.editar')
def consultar(request):return JsonResponse(estado(alvo(request.GET.get('perfil',perfil(request.user))),request.GET.get('pagina',1)))

@transaction.atomic
def alterar(request,data,action):
 role=alvo(data.get('perfil'));rev=data.get('revisao')
 if type(rev)is not int or rev<0:raise ValidationError('Revisão inválida.')
 expected={'perfil','revisao'}|({'layout'}if action=='salvar'else {'versao'}if action=='reverter'else set())
 if set(data)!=expected:raise ValidationError('Campos não permitidos nesta operação.')
 document=validar(data.get('layout'),role)if action=='salvar'else None
 st,_=TelaPerfil.objects.get_or_create(tela='inicio',perfil=role)
 if st.revisao!=rev:raise Conflito()
 origin=None
 if action=='publicar':
  if st.rascunho is None:raise ValidationError('Salve um rascunho antes de publicar.')
  document=validar(st.rascunho,role)
 elif action=='reverter':
  numero=data.get('versao')
  if type(numero)is not int:raise ValidationError('Versão inválida.')
  origin=st.versoes.filter(numero=numero).first()
  if not origin:raise ValidationError('A versão não pertence a esta tela e perfil.')
  document=validar(origin.layout,role)if origin.layout is not None else None
 updates={'revisao':F('revisao')+1,'editado_por':request.user,'editado_em':timezone.now()}
 if action=='salvar':updates['rascunho']=document
 if TelaPerfil.objects.filter(pk=st.pk,revisao=rev).update(**updates)!=1:raise Conflito()
 if action!='salvar':
  pub=Publicacao.objects.create(tela_perfil=st,numero=rev+1,layout=document,acao='publicar'if action=='publicar'else 'reverter'if action=='reverter'else'padrao',origem=origin,autor=request.user,autor_nome=(request.user.get_full_name()or request.user.username)[:160]);TelaPerfil.objects.filter(pk=st.pk).update(publicada=pub)
 return role

def executar(request,action):
 try:role=alterar(request,corpo(request),action)
 except (Conflito,IntegrityError):return erro('conflito','Outra edição ou publicação mudou esta tela. Recarregue para comparar; suas alterações locais continuam abertas.',409)
 except OperationalError as exc:
  if 'locked'not in str(exc).lower():raise
  return erro('conflito','Outra operação está em andamento. Atualize a versão antes de tentar novamente.',409)
 return JsonResponse(estado(role))

@contrato(metodo='POST',permissao='layout.editar')
def salvar(request):return executar(request,'salvar')
@contrato(metodo='POST',permissao='layout.publicar')
def publicar(request):return executar(request,'publicar')
@contrato(metodo='POST',permissao='layout.publicar')
def reverter(request):return executar(request,'reverter')
@contrato(metodo='POST',permissao='layout.publicar')
def restaurar_padrao(request):return executar(request,'padrao')
