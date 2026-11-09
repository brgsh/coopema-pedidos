"""Synthetic fiscal and financial origins, own certificate, no operational copies."""
import json
from pathlib import Path
from datetime import date
from decimal import Decimal as D
from django.conf import settings
from django.db import transaction
from django.contrib.auth.models import User
from pedidos.models import MembroEquipe,Produto
from assembleias.models import Cooperativa,Encontro
from fiscal.models import Configuracao,Participante,ProdutoFiscal,RegraFiscal,Nota,ItemNota
from fiscal.tests import certificado_de_teste
from financeiro.models import Conta,Categoria,Movimento,Projeto
from financeiro import servicos
from fornecimentos.models import Lancamento

@transaction.atomic
def preparar(runtime):
    assert not (runtime/'fixture-lote05.json').exists()
    coop=Cooperativa.atual()  # Keep the public emitter identity shared by synthetic fixtures.
    cfg=Configuracao.atual();cfg.ambiente=2;cfg.ie='0960000000';cfg.telefone='5134000000';cfg.serie=5;cfg.proximo_numero=1;cfg.razao_social='COOPEMA ENSAIO F05 SEM VALOR FISCAL';cfg.logradouro='RUA FICTICIA';cfg.numero='100';cfg.save()
    f=Path(certificado_de_teste(cnpj=coop.cnpj,senha=b'Ficticio-lote05!'));p=runtime/'certificado-FICTICIO.pfx';p.write_bytes(f.read_bytes());f.unlink();p.chmod(0o600)
    u=User.objects.get(username='gestor_demo')
    for user,perfil in [('contador_f05','contador'),('secretario_f05','secretario')]:
        x=User.objects.create_user(user,password='Ensaio-ficticio-2026!',is_staff=True,first_name=user+' FICTICIO');MembroEquipe.objects.create(user=x,perfil=perfil)
    produto=Produto.objects.create(nome='HORTALICA F05 FICTICIA',unidade='kg');ProdutoFiscal.objects.create(produto=produto,ncm='07051900',unidade='KG')
    dest=Participante.objects.create(nome='DESTINATARIO F05 FICTICIO',documento='12345678000195',logradouro='RUA FICTICIA',numero='1',bairro='CENTRO',codigo_municipio='4309209',municipio='Gravataí',cep='94000000')
    rec=Categoria.objects.create(nome='RECEITA F05 FICTICIA',tipo='receita',operacao='outras');des=Categoria.objects.create(nome='DESPESA F05 FICTICIA',tipo='despesa',operacao='outras')
    regra=RegraFiscal.objects.filter(tipo=1).first();regra.nome='REGRA F05 FICTICIA SEM VALOR NORMATIVO';regra.categoria_financeira=rec;regra.conferida=False;regra.save()
    banco=Conta.objects.create(nome='BANCO F05 SINTETICO',tipo='banco',saldo_inicial=D('1000'),data_saldo=date(2026,1,1))
    m=servicos.lancar(Movimento(tipo='despesa',descricao='F05 DESPESA A CONCILIAR',categoria=des,valor=D('25.50'),data=date(2026,11,9)),u)[0]
    co=__import__('cooperados.models',fromlist=['Cooperado']).Cooperado.objects.get(user__username='produtor_a_f04');l=Lancamento.objects.create(cooperado=co,data=date(2026,11,9),tipo='repasse',valor=D('10'),descricao='REPASSE F05 INTEIRAMENTE FICTICIO',criado_por=u)
    project=Projeto.objects.create(nome='PROJETO F05 FICTICIO',investimento=100,receita_anual=50,custo_anual=10,criado_por=u)
    encontro=Encontro.objects.create(tipo='ago',status='realizada',data=date(2027,3,10),hora='09:00',local='LOCAL F05 FICTICIO',criado_por=u)
    sources=runtime/'fontes-lote05';sources.mkdir(exist_ok=True)
    (sources/'extrato-F05-FICTICIO.csv').write_text('Data;Descrição;Valor\n09/11/2026;F05 SAIDA FICTICIA;-25,50\n09/11/2026;F05 ENTRADA FICTICIA;40,00\n',encoding='utf-8')
    (sources/'extrato-F05-INVALIDO.csv').write_text('arquivo inválido sem colunas\n')
    (sources/'extrato-F05-PARCIAL.csv').write_text('Data;Descrição;Valor\n09/11/2026;F05 PARCIAL FICTICIA;-10,00\n')
    fixture={'dados':'EXCLUSIVAMENTE FICTICIOS','produto':produto.pk,'destinatario':dest.pk,'regra':regra.pk,'regra_entrada':RegraFiscal.objects.filter(tipo=0).first().pk,'banco':banco.pk,'categoria_receita':rec.pk,'categoria_despesa':des.pk,'movimento':m.pk,'repasse':l.pk,'projeto':project.pk,'assembleia':encontro.pk,'serie':5}
    (runtime/'fixture-lote05.json').write_text(json.dumps(fixture,indent=2));preparar_sobras(runtime);print(json.dumps(fixture))

@transaction.atomic
def preparar_sobras(runtime):
    f=runtime/'fixture-lote05.json';d=json.loads(f.read_text())
    if 'assembleia_2025' not in d:
        u=User.objects.get(username='gestor_demo')
        e=Encontro.objects.create(tipo=Encontro.AGO,status=Encontro.REALIZADA,data=date(2026,3,10),hora='09:00',local='ASSEMBLEIA 2025 F05 INTEIRAMENTE FICTICIA',criado_por=u)
        d['assembleia_2025']=e.pk;f.write_text(json.dumps(d,indent=2))
    print(json.dumps({'assembleia_sintetica_para_2025':d['assembleia_2025']}))
