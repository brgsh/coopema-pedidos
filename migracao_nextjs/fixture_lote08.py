"""Independent support records and role/model-permission boundaries, exclusively fictitious."""
import json
from django.contrib.auth.models import User,Permission
from django.db import transaction
from pedidos.models import MembroEquipe,Produto
from recibos.models import Rede,Rota,Modalidade,Escola,ModeloRecibo
from fornecimentos.models import TabelaPreco,PrecoProduto
from datetime import date
@transaction.atomic
def preparar(runtime):
 assert not (runtime/'fixture-lote08.json').exists()
 accounts={}
 for username,perfil,superuser in [('administrador_f08','administrador',False),('cadastros_f08','administrativo',False),('consulta_admin_f08','conselho_fiscal',False),('sem_perfil_f08',None,False),('contador_f08','contador',False),('super_tecnico_f08',None,True)]:
  u=User.objects.create_user(username,password='Ensaio-ficticio-2026!',is_staff=True,is_superuser=superuser,first_name=username+' FICTICIO')
  if perfil:MembroEquipe.objects.create(user=u,perfil=perfil)
  if username=='cadastros_f08':u.user_permissions.set(Permission.objects.filter(content_type__app_label='recibos',content_type__model__in=['rede','rota','escola','modalidade','vinculomodalidade']))
  if username=='consulta_admin_f08':u.user_permissions.set(Permission.objects.filter(codename__startswith='view_',content_type__app_label='recibos'))
  accounts[username]={'id':u.pk,'perfil':perfil,'superusuario':superuser}
 rede=Rede.objects.create(codigo='F08-APOIO',nome='REDE F08 FICTICIA');rota=Rota.objects.create(rede=rede,numero=8,nome='ROTA F08 FICTICIA');mod=Modalidade.objects.create(rede=rede,codigo='f08',nome='MODALIDADE F08 FICTICIA',coluna_recibo='EMEF');escola=Escola.objects.create(rede=rede,nome='ESCOLA F08 FICTICIA',rota_padrao=rota)
 modelo=ModeloRecibo.objects.create(rede=rede,codigo='F08-MODELO',nome='MODELO F08 FICTICIO',renderizador='municipal_gravatai_v1');invalido=ModeloRecibo.objects.create(rede=rede,codigo='F08-SEM-LAYOUT',nome='MODELO SEM LAYOUT F08 FICTICIO')
 produto=Produto.objects.create(nome='PRODUTO F08 FICTICIO',unidade='kg',preco_padrao=10);t=TabelaPreco.objects.create(nome='TABELA F08 FICTICIA',inicio=date(2026,11,1),fim=date(2026,12,31),taxa=1);PrecoProduto.objects.create(tabela=t,produto=produto,preco=10)
 f={'ficticio':True,'contas':accounts,'rede':rede.pk,'rota':rota.pk,'modalidade':mod.pk,'escola':escola.pk,'modelo':modelo.pk,'modelo_invalido':invalido.pk,'tabela':t.pk,'produto':produto.pk}
 (runtime/'fixture-lote08.json').write_text(json.dumps(f,indent=2));print(json.dumps(f))
