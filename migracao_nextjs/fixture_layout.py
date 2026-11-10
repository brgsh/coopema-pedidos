"""Additional demonstrable tasks, all synthetic, using existing business services."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from migracao_nextjs.ambiente import RUNTIME
from django.contrib.auth.models import User
from django.utils import timezone
from decimal import Decimal
from fornecimentos import servicos
from fornecimentos.models import Fornecimento,Programa
from cooperados.models import Cooperado
from pedidos.models import Produto
from trator.models import Equipamento
from django.db import transaction
p=RUNTIME/'fixture-layout.json'
assert not p.exists()
f=json.loads((RUNTIME/'fixture-lote04.json').read_text());u=User.objects.get(username='gestor_demo');co=Cooperado.objects.get(pk=f['cooperados']['a']['cooperado']);pr=Produto.objects.get(pk=f['produto']);pg=Programa.objects.get(pk=f['programa']);hoje=timezone.localdate()
with transaction.atomic():
 values=[]
 for detalhe in ['ATRIBUICAO DA DEMONSTRACAO DE LAYOUT FICTICIA','ENTREGA A CONFERIR DEMONSTRACAO LAYOUT FICTICIA']:
  obj,_=servicos.atribuir(cooperado=co,produto=pr,programa=pg,data_entrega=hoje,quantidade=Decimal('1'),usuario=u,origem=Fornecimento.AVULSA,observacoes=detalhe);values.append(obj)
 servicos.responder(values[1],'confirmar');servicos.registrar_entrega(values[1],Decimal('1'),'ENTREGA INTEIRAMENTE FICTICIA')
 e=Equipamento.objects.create(nome='TRATOR DA DEMONSTRACAO DE LAYOUT FICTICIO',identificacao='LAYOUT-VISTORIA-FICTICIA',tipo='trator',horimetro=100)
 out={'dados':'EXCLUSIVAMENTE FICTICIOS','data':str(hoje),'cooperado':co.pk,'atribuicao':values[0].pk,'entrega':values[1].pk,'programa':pg.pk,'equipamento_vistoria':e.pk}
p.write_text(json.dumps(out,indent=2));print(json.dumps(out))
