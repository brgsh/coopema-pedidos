"""Only fabricated records and fabricated certificate trust, in a new staging DB."""
import json
from django.contrib.auth.models import User
from django.conf import settings
from django.test import Client


def preparar(runtime):
    assert User.objects.count() == 0, 'Fixture requires an unused staging database.'
    from recibos.test_documental import ControleDocumentalTests
    from recibos.tests import SEMANA
    from recibos import servicos
    from recibos.models import DocumentosSemana, Escola, VinculoModalidade
    h = ControleDocumentalTests()
    h.client = Client()
    h.setUp()
    h.alfa.nome = 'Escola Aurora · FICTÍCIA'
    h.alfa.save()
    h.beta.nome = 'Escola Sementes · FICTÍCIA'
    h.beta.save()
    h.gama.nome = 'Escola Horizontes · FICTÍCIA'
    h.gama.save()
    h.entrega(h.beta, h.m['emei'], {h.alface: '7', h.beterraba: '2.5'})
    entregue = h.entrega(h.gama, h.m['emef'], {h.alface: '9'})
    servicos.emitir(h.rede, SEMANA, h.adm, entregas=[entregue])
    h.entrega(h.alfa, h.m['eja'], {h.beterraba: '10'})
    DocumentosSemana.objects.filter(rede=h.rede, modalidade=h.m['eja']).update(notas='', empenhos='')
    for i in range(23):
        e = Escola.objects.create(rede=h.rede, nome=f'Escola de ensaio {i+1:02d} · FICTÍCIA', rota_padrao=h.r1)
        VinculoModalidade.objects.create(escola=e, modalidade=h.m['emef'], ordem=10+i)
        h.entrega(e, h.m['emef'], {h.alface: str(i+1)})
    for user, name in [(h.admin,'gestor_demo'), (h.adm,'equipe_demo'), (h.tesoureiro,'tesouraria_demo'),
                       (h.operador,'operador_demo'), (h.direcao,'direcao_demo')]:
        user.username = name
        user.set_password('Ensaio-ficticio-2026!')
        user.save()
    consulta = h._equipe('consulta_demo', 'conselho_fiscal')
    consulta.set_password('Ensaio-ficticio-2026!'); consulta.save()
    # Two actual field/operator accounts for offline coexistence tests, no production data.
    from trator.tests import Base as BaseTrator
    from pedidos.models import MembroEquipe
    from caderno.models import Cultura, Ciclo
    from django.utils import timezone
    t = BaseTrator(); t.setUp(); settings.MEDIA_ROOT = runtime/'midia'
    for co, name in [(t.ana,'campo_a_demo'), (t.beto,'campo_b_demo')]:
        co.user.username=name; co.user.is_staff=True; co.user.set_password('Ensaio-ficticio-2026!'); co.user.save()
        MembroEquipe.objects.create(user=co.user,perfil='operador')
        co.trocar_senha=False;co.save()
    t.operador=t.ana.user; s=t.agendado()
    for equipamento in (t.trator,t.grade):t.vistoriar(equipamento,usuario=t.operador)
    for name in ('admin','ze'):
        User.objects.filter(username=name).update(is_active=False)
    cultura=Cultura.objects.create(nome='CULTURA FICTÍCIA NEXT',sigla='next',dias_ate_colheita=20)
    ciclos=[]
    for co in (t.ana,t.beto):
        ciclos.append(Ciclo.objects.create(cooperado=co,cultura=cultura,propriedade=co.unidades.get().propriedades.get(),
                     plantio_previsto=timezone.localdate(),criado_por=co.user,area=1).pk)
    (runtime/'confianca-ficticia.json').write_text(json.dumps(settings.RECIBOS_CERTIFICADOS_CONFIAVEIS))
    prova={'dados':'EXCLUSIVAMENTE FICTÍCIOS','data':SEMANA.isoformat(),'rede':h.rede.codigo,
           'usuario_a':t.ana.user.pk,'usuario_b':t.beto.user.pk,'ciclo_A':ciclos[0],'ciclo_B':ciclos[1],
           'servico':s.pk,'hoje':timezone.localdate().isoformat(), 'chamadas_sefaz':0}
    (runtime/'fixture.json').write_text(json.dumps(prova,indent=2))
    print(json.dumps(prova,ensure_ascii=False))
