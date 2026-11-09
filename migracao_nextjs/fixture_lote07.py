"""Synthetic field/operator journeys, separate from all predecessor regression objects."""
from pathlib import Path
from datetime import date,time,timedelta
from decimal import Decimal as D
import io,json,uuid
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.utils import timezone
from cooperados.models import Cooperado,UnidadeProdutiva,VinculoUnidade,Propriedade,Talhao
from caderno.models import Cultura,Ciclo,ResponsavelTecnico,Reuniao
from pedidos.models import Produto
from trator.models import Equipamento,TipoServico,Servico
from trator import servicos as trator
from PIL import Image

@transaction.atomic
def preparar(runtime):
 assert (runtime/'fixture-lote06.json').exists() and not (runtime/'fixture-lote07.json').exists()
 gestor=User.objects.get(username='gestor_demo');hoje=timezone.localdate();tecnico=User.objects.get(username='tecnico_f06')
 rt=ResponsavelTecnico.objects.create(user=tecnico,nome='TECNICO F07 FICTICIO',registro='FICTICIO-07',padrao=True)
 produto=Produto.objects.create(nome='ABOBRINHA F07 FICTICIA',unidade='kg');cultura=Cultura.objects.create(nome='CULTURA F07 FICTICIA',sigla='F07',produto=produto,dias_ate_colheita=20,dias_de_colheita=7,produtividade=1000)
 tipo=TipoServico.objects.create(nome='SERVICO F07 FICTICIO',valor_hora=100)
 fontes=runtime/'fontes-lote07';fontes.mkdir();img=Image.new('RGB',(800,600),(28,91,45));buf=io.BytesIO();img.save(buf,format='JPEG');foto=buf.getvalue();(fontes/'foto-FICTICIA.jpg').write_bytes(foto);(fontes/'invalido.exe').write_text('FICTICIO INVALIDO')
 import random
 Image.frombytes('RGB',(3000,3000),random.Random(7).randbytes(3000*3000*3)).save(fontes/'foto-grande-FICTICIA.jpg',quality=97)
 reuniao=Reuniao.objects.create(data=hoje,titulo='PLANEJAMENTO F07 FICTICIO')
 out={'dados':'EXCLUSIVAMENTE FICTICIOS','hoje':hoje.isoformat(),'cultura':cultura.pk,'produto':produto.pk,'tipo_servico':tipo.pk,'responsavel':rt.pk,'reuniao':reuniao.pk,'atualizacao':{},'jornada':{}}
 for grupo,users in [('atualizacao',['campo_a_demo','campo_b_demo']),('jornada',['produtor_a_f04','produtor_b_f04'])]:
  for letra,username in zip(('a','b'),users):
   co=Cooperado.objects.get(user__username=username)
   if grupo=='atualizacao':propriedade=Propriedade.objects.filter(unidade__cooperados=co).first()
   else:
    un=co.unidades.first();propriedade=Propriedade.objects.create(unidade=un,nome=f'PROPRIEDADE {letra.upper()} F07 FICTICIA',municipio='Gravataí',area_ha=3)
   talhao=Talhao.objects.create(propriedade=propriedade,nome=f'TALHAO {grupo} {letra} F07',area_ha=1)
   ciclo=Ciclo.objects.create(cooperado=co,cultura=cultura,propriedade=propriedade,talhao=talhao,plantio_previsto=hoje,area=1,criado_por=gestor,responsavel_tecnico=rt,reuniao=reuniao)
   tr=Equipamento.objects.create(tipo='trator',nome=f'TRATOR {grupo} {letra} F07 FICTICIO',horimetro=100)
   imp=Equipamento.objects.create(tipo='implemento',nome=f'IMPLEMENTO {grupo} {letra} F07 FICTICIO')
   operador=co.user if grupo=='atualizacao' else User.objects.get(username='campo_a_demo')
   serv=trator.solicitar(cooperado=co,usuario=gestor,tipo=tipo,propriedade=propriedade,talhao=talhao,area_estimada=1,data_desejada=hoje,hora_desejada=time(9));trator.agendar(serv,gestor,data=hoje,hora=time(9),trator=tr,implemento=imp,operador=operador)
   for eq in (tr,imp):
    trator.registrar_vistoria(eq,operador,horimetro=D(100) if eq.tipo=='trator' else None,latitude=D('-29.900000'),longitude=D('-50.900000'),foto=SimpleUploadedFile('FICTICIA.jpg',foto,content_type='image/jpeg'),foto_horimetro=SimpleUploadedFile('FICTICIA.jpg',foto,content_type='image/jpeg') if eq.tipo=='trator' else None,respostas={},chave=str(uuid.uuid4()))
   out[grupo][letra]={'cooperado':co.pk,'usuario':username,'user':co.user_id,'ciclo':ciclo.pk,'propriedade':propriedade.pk,'talhao':talhao.pk,'trator':tr.pk,'implemento':imp.pk,'servico':serv.pk,'ordem':serv.ordens.first().pk,'operador':operador.username}
 (runtime/'fixture-lote07.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps(out,ensure_ascii=False))


def complementar(runtime):
 """Additional fictitious delivery/lot fixtures for the browser journey after baseline capture."""
 from fornecimentos.models import Fornecimento,Programa
 from caderno.models import Colheita,NotaInsumo
 from caderno import servicos
 assert (runtime/'ensaio-lote07.json').exists() and not (runtime/'fixture-complemento-lote07.json').exists()
 f=json.loads((runtime/'fixture-lote07.json').read_text());programa=Programa.objects.create(sigla='F07-DEMO',nome='PROGRAMA F07 TOTALMENTE FICTICIO');out={'dados':'FICTICIOS','fornecimentos':{},'programa':programa.pk}
 gestor=User.objects.get(username='gestor_demo')
 for letra in ('a','b'):
  d=f['jornada'][letra];co=Cooperado.objects.get(pk=d['cooperado']);fo=Fornecimento.objects.create(cooperado=co,unidade=co.unidades.first(),produto_id=f['produto'],programa=programa,data_entrega=timezone.localdate(),origem='avulsa',status='confirmado',quantidade_solicitada=10,quantidade_confirmada=10,preco=3,taxa=10,criado_por=gestor,observacoes='ENTREGA F07 FICTICIA PARA RASTREABILIDADE');out['fornecimentos'][letra]=fo.pk
 ci=Ciclo.objects.get(pk=f['jornada']['b']['ciclo']);servicos.registrar_plantio(ci,ci.cooperado.user,data=timezone.localdate(),forma='muda',origem_material='FICTICIO');col=servicos.registrar_colheita(ci,ci.cooperado.user,Colheita(data=timezone.localdate(),quantidade=1,destino='FICTICIO'));out['lote_incompativel']=col.pk
 n=NotaInsumo.objects.create(cooperado_id=f['jornada']['b']['cooperado'],data=timezone.localdate(),fornecedor='FICTICIO B',arquivo=SimpleUploadedFile('FICTICIO-B.pdf',b'%PDF-1.4 FICTICIO'),registrado_por=User.objects.get(pk=f['jornada']['b']['user']));out['nota_b']=n.pk
 (runtime/'fixture-complemento-lote07.json').write_text(json.dumps(out,indent=2));print(json.dumps(out))


def regressao_final(runtime):
 """New fake service for a repeat of R09, preserving the received baseline service."""
 assert not (runtime/'fixture-r09-final-lote07.json').exists()
 f=json.loads((runtime/'fixture.json').read_text());old=Servico.objects.get(pk=f['servico']);gestor=User.objects.get(username='gestor_demo')
 s=trator.solicitar(cooperado=old.cooperado,usuario=gestor,tipo=old.tipo,propriedade=old.propriedade,talhao=old.talhao,data_desejada=timezone.localdate(),hora_desejada=time(9));trator.agendar(s,gestor,data=timezone.localdate(),hora=time(9),trator=old.trator,implemento=old.implemento,operador=old.operador)
 f['servico']=s.pk;f['origem']='Novo serviço fictício de regressão finalL07; fixture original preservada.';(runtime/'fixture-r09-final-lote07.json').write_text(json.dumps(f,indent=2));print(json.dumps(f))
