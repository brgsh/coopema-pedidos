"""A new inspection after the staging run crosses midnight; never edits yesterday's evidence."""
import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from migracao_nextjs.ambiente import RUNTIME
from trator.models import Servico,Vistoria
from trator.tests import Base
from django.utils import timezone
out=[]
for s in Servico.objects.filter(status__in=['agendado','em_execucao']):
 for equip in filter(None,[s.trator,s.implemento]):
  if not Vistoria.do_dia(equip,timezone.localdate()):
   obj,_=Base().vistoriar(equip,usuario=s.operador);out.append({'id':obj.pk,'data':str(obj.data),'equipamento':equip.pk,'autor':s.operador_id})
p=RUNTIME/'vistorias-dia-seguinte.json';old=json.loads(p.read_text()) if p.exists() else [];p.write_text(json.dumps(old+out,indent=2));print('Novas vistorias fictícias, sem alterar anteriores:',len(out))
