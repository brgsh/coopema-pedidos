"""Schools, contracts, quotas, PDF sources and users generated from nothing."""
from datetime import date,datetime
from zoneinfo import ZoneInfo
CALENDARIO=datetime(2026,11,9,9,0,tzinfo=ZoneInfo('America/Sao_Paulo'))

def preparar(runtime):
 import io,json
 from decimal import Decimal as D
 from django.contrib.auth.models import User
 from django.core.files.base import ContentFile
 from reportlab.pdfgen.canvas import Canvas
 from pedidos.models import Cliente,Contrato,Chamada,ClienteProduto,Produto,Pedido,ItemPedido
 from fornecimentos.models import Programa
 assert (runtime/'fixture-lote02.json').exists() and not (runtime/'fixture-lote03.json').exists()
 def pdf(titulo):
  out=io.BytesIO();c=Canvas(out,invariant=1);c.drawString(60,780,titulo);c.drawString(60,750,'INTEIRAMENTE FICTICIO - SEM VALOR OFICIAL');c.save();return out.getvalue()
 programa=Programa.objects.first();produto=Produto.objects.get(nome='ALFACE');p2=Produto.objects.get(nome='BETERRABA')
 chamada=Chamada.objects.create(nome='Chamada FICTICIA Lote03',inicio=date(2026,1,1),fim=date(2026,12,31))
 out={'dados':'EXCLUSIVAMENTE FICTÍCIOS','calendario':CALENDARIO.isoformat(),'entrega':'2026-11-16','produto':produto.pk,'produto2':p2.pk,'chamada':chamada.pk,'escolas':{}}
 fontes=runtime/'fontes-lote03';fontes.mkdir()
 for letra in ('a','b'):
  u=User.objects.create_user('escola_'+letra+'_demo',password='Ensaio-ficticio-2026!',first_name='Escola '+letra.upper()+' FICTÍCIA')
  cl=Cliente.objects.create(user=u,nome='Escola '+letra.upper()+' FICTÍCIA',endereco='Rua do Ensaio '+letra.upper()+', 1',documento='FICTICIO '+letra,programa=programa,trocar_senha=letra=='b')
  contrato=Contrato.objects.create(cliente=cl,chamada=chamada,numero='CONTRATO-'+letra.upper()+'-FICTICIO',inicio=date(2026,1,1),fim=date(2026,12,31))
  contrato.arquivo.save('contrato-'+letra+'-FICTICIO.pdf',ContentFile(pdf('Contrato da escola '+letra+' FICTICIO')))
  for p,q,valor in [(produto,10 if letra=='a' else 4,'3.66'),(p2,5,'4.50')]:ClienteProduto.objects.create(cliente=cl,contrato=contrato,produto=p,quantidade_total=q,preco=D(valor))
  if letra=='a':
   antigo=Pedido.objects.create(cliente=cl,data_entrega=date(2026,11,9));ItemPedido.objects.create(pedido=antigo,produto=produto,quantidade=1,preco=D('3.66'))
   out['pedido_anterior_a']=antigo.pk
  out['escolas'][letra]={'cliente':cl.pk,'user':u.pk,'contrato':contrato.pk,'usuario':u.username}
 (fontes/'AF-FICTICIA.pdf').write_bytes(pdf('Autorizacao de Fornecimento FICTICIA'))
 (fontes/'invalido.exe').write_text('UPLOAD INVALIDO FICTICIO')
 (runtime/'fixture-lote03.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
 print(json.dumps({'fixture_lote03':True,'escolas_ficticias':2,'chamadas_reais':0,'calendario':out['calendario']}))

def instalar_calendario():
 from django.conf import settings
 from pedidos import prazo
 prazo.agora=lambda:CALENDARIO
 settings.COOPEMA_PEDIDOS_CALENDARIO_FICTICIO=CALENDARIO.isoformat()
