"""Only a synthetic isolated history fixture; idempotent after its first seed."""
from pathlib import Path
import json
from migracao_nextjs.ambiente import RUNTIME
from recibos.models import Rede
from django.contrib.auth.models import User
p=RUNTIME/'fixture-historico-layout.json'
if not p.exists():
 r=Rede.objects.create(codigo='HIST-LAYOUT',nome='HISTORICO FICTICIO LAYOUT');u=User.objects.get(username='gestor_demo')
 for n in range(102):
  r.nome='HISTORICO FICTICIO '+str(n);r._history_user=u;r._change_reason='ENSAIO DE PAGINACAO FICTICIO';r.save()
 p.write_text(json.dumps({'rede':r.pk,'eventos':r.history.count()}))
print('Fixture de histórico fictício disponível.')
