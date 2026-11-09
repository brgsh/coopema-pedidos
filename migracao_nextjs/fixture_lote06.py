"""Fresh synthetic governance fixture. No operational database, file or certificate is read."""
import io,json
from datetime import date
from pathlib import Path
from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.db import transaction
from reportlab.pdfgen.canvas import Canvas
from pedidos.models import MembroEquipe
from cooperados.models import Cooperado,DocumentoCooperado,Setor,GrupoCooperado
from cooperados import capital,servicos
from atendimento import servicos as suporte
from atendimento.models import Aviso
from financeiro.models import Conta

@transaction.atomic
def preparar(runtime):
    assert (runtime/'fixture-lote05.json').exists() and not (runtime/'fixture-lote06.json').exists()
    gestor=User.objects.get(username='gestor_demo');bank=Conta.objects.get(pk=json.loads((runtime/'fixture-lote05.json').read_text())['banco'])
    for username,perfil in [('secretaria_f06','secretario'),('tecnico_f06','tecnico')]:
        u=User.objects.create_user(username,password='Ensaio-ficticio-2026!',is_staff=True,first_name=username+' FICTICIO');MembroEquipe.objects.create(user=u,perfil=perfil)
    a=Cooperado.objects.get(user__username='produtor_a_f04');b=Cooperado.objects.get(user__username='produtor_b_f04')
    setor=Setor.objects.create(nome='SETOR F06 FICTICIO',coordenador=a);setor.auxiliares.add(b)
    fontes=runtime/'fontes-lote06';fontes.mkdir()
    def pdf(t):
        out=io.BytesIO();p=Canvas(out,invariant=1);p.drawString(50,780,t);p.drawString(50,750,'INTEIRAMENTE FICTICIO - SEM VALOR OFICIAL');p.save();return out.getvalue()
    for nome,t in [('documento-A.pdf','DOCUMENTO PRIVADO A F06'),('documento-B.pdf','DOCUMENTO PRIVADO B F06'),('ata-assinada-ficticia.pdf','ATA ASSINADA APENAS PARA ENSAIO')]: (fontes/nome).write_bytes(pdf(t))
    (fontes/'invalido.exe').write_text('UPLOAD INVALIDO FICTICIO')
    docs={}
    for k,co in [('a',a),('b',b)]:
        d=DocumentoCooperado(cooperado=co,tipo='identidade',descricao='IDENTIDADE '+k.upper()+' F06 FICTICIA');d.arquivo=ContentFile((fontes/('documento-'+k.upper()+'.pdf')).read_bytes(),name='identidade-'+k+'.pdf');servicos.guardar_documento(d,gestor);docs[k]=d.pk
    grupo=GrupoCooperado.objects.create(nome='GRUPO PRIVADO A F06');a.grupo=grupo;a.save()
    aviso=Aviso.objects.create(tipo='aviso',titulo='AVISO PRIVADO A F06 FICTICIO',texto='Somente grupo A, conteúdo fictício.',grupo=grupo,pede_ciencia=True,publicado_por=gestor,anexo=ContentFile(pdf('ANEXO PRIVADO AVISO A'),name='aviso-a.pdf'))
    chamado=suporte.abrir(cooperado=b,usuario=b.user,categoria='documentacao',assunto='CHAMADO PRIVADO B F06',texto='Texto do titular B FICTICIO',anexo=ContentFile(pdf('ANEXO PRIVADO CHAMADO B'),name='chamado-b.pdf'))
    suporte.responder_equipe(chamado,gestor,texto='SEGREDO INTERNO B F06',interna=True,status='aberta',prioridade='normal')
    cs={}
    for nome,quotas,off in [('cedente',3,False),('cessionario',3,False),('terceiro',3,False),('quarto',3,False),('restituicao',1,True),('vista',1,True)]:
        co=Cooperado.objects.create(nome='CAPITAL '+nome.upper()+' F06 FICTICIO',matricula='F06-'+nome)
        capital.subscrever(co,gestor,data=date(2025,1,2),quotas=quotas)
        for parcela in co.parcelas_capital.all():capital.receber_parcela(parcela,gestor,data=date(2025,2,2),conta=bank)
        if off:co.situacao='desligado';co.desligamento=date(2025,10,1);co.save()
        cs[nome]=co.pk
    # New capital subscription remains unpaid for the browser's single receipt and replay.
    novo=Cooperado.objects.create(nome='CAPITAL PARCELA F06 FICTICIO',matricula='F06-parcela');capital.subscrever(novo,gestor,data=date(2026,10,1));cs['parcela']=novo.pk
    (fontes/'importar-valido.csv').write_text('NOME;CPF;MATRICULA;UNIDADE;CAF\nIMPORTADO F06 FICTICIO;;F06-importado;UNIDADE IMPORTADA F06;CAF-F06-IMPORTADA\n')
    (fontes/'importar-erro-parcial.csv').write_text('NOME;CPF;UNIDADE;CAF\nNAO GRAVAR F06;;NOVA UNIDADE F06;CAF-F06-NOVA\nCONFLITO F06;;UNIDADE A F04 FICTICIA;OUTRA-CAF-F06\n')
    (fontes/'importar-divergente.csv').write_text('NOME;MATRICULA\nIMPORTADO F06 FICTICIO;NAO-SOBRESCREVER\n')
    fixture={'dados':'EXCLUSIVAMENTE FICTICIOS','cooperado_a':a.pk,'cooperado_b':b.pk,'documentos':docs,'setor':setor.pk,'aviso_a':aviso.pk,'chamado_b':chamado.pk,'mensagem_b':chamado.mensagens.first().pk,'mensagem_interna_b':chamado.mensagens.last().pk,'capital':cs,'banco':bank.pk,'parcela':novo.parcelas_capital.first().pk,'grupo_a':grupo.pk}
    (runtime/'fixture-lote06.json').write_text(json.dumps(fixture,indent=2));print(json.dumps(fixture))
