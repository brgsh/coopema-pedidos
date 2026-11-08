"""Extra representative sources and fiscal chain, all fabricated, no production input."""
def preparar(runtime):
    import copy,json
    from datetime import date,datetime
    from decimal import Decimal as D
    from types import SimpleNamespace
    from django.conf import settings
    from django.contrib.auth.models import User
    from pedidos.models import Produto
    from recibos.models import Rede,Escola,VinculoModalidade
    from recibos.tests import Base,planilha_semana
    from recibos.test_smed import planilha_smed
    from recibos.fixtures_documentais import confianca_ficticia,anexar_documento_ficticio
    from fornecimentos.models import Empenho
    assert (runtime/'fixture.json').exists() and not (runtime/'fixture-lote02.json').exists()
    rede=Rede.objects.get(codigo=Rede.MUNICIPAL_GRAVATAI)
    nova=confianca_ficticia();antiga=settings.RECIBOS_CERTIFICADOS_CONFIAVEIS
    for grupo,vals in nova.items():
        for chave,certs in vals.items():antiga.setdefault(grupo,{}).setdefault(chave,[]).extend(certs)
    settings.RECIBOS_CERTIFICADOS_CONFIAVEIS=antiga
    h=SimpleNamespace(rede=rede,m={m.codigo:m for m in rede.modalidades.all()},alface=Produto.objects.get(nome='ALFACE'),_confianca_ficticia_ativa=True)
    notas=[]
    for num in (40000001,40000002,40000003,40000004):
        n=Base.nf_de_teste(h,num);item=n.itens.get();item.quantidade=5;item.valor_unitario=D('3.66');item.save()
        n.valor_total=D('18.30')
        if num==40000002:
            regra=copy.copy(n.regra);regra.pk=None;regra.tipo=0;regra.finalidade=4;regra.nome='DEVOLUCAO FICTICIA LOTE02';regra.cfop='1202';regra.save()
            n.tipo=0;n.regra=regra;n.referencias=notas[0].chave
        anexar_documento_ficticio(h,n);notas.append(n)
    futuro=date(2026,11,16)
    escola=Escola.objects.create(rede=rede,nome='Escola Lote 02 FICTÍCIA',endereco='Rua de ensaio, 1',rota_padrao=rede.rotas.get(numero=1))
    VinculoModalidade.objects.create(escola=escola,modalidade=h.m['emef'],ordem=100)
    fontes=runtime/'fontes-ficticias';fontes.mkdir()
    (fontes/'consolidada-FICTICIA.xlsx').write_bytes(planilha_semana([('EMEF',[escola.nome])],['ALFACE'],{(escola.nome,'ALFACE'):5},semana=futuro))
    (fontes/'EMEF-ALFACE-FICTICIA.xlsx').write_bytes(planilha_smed(grupo='EMEF',produto='ALFACE',unidade='UN',colunas=('1 X','2 X'),escolas=[(escola.nome,[5,5])],cronograma=[(datetime(2026,11,16),'ENTREGA DE 5 UN')]))
    (fontes/'determinacao-FICTICIA.txt').write_text('DOCUMENTO FICTÍCIO: fixar alface em 5 unidades na Escola Lote 02. Sem valor oficial.')
    (fontes/'fonte-fiscal-FICTICIA.txt').write_text('FONTE FISCAL INTEIRAMENTE FICTÍCIA. SEM VALOR OFICIAL OU TRIBUTÁRIO.')
    (fontes/'nota-a-fornecer-FICTICIA.xml').write_text(notas[3].xml_autorizado)
    notas[3].xml_autorizado='';notas[3].save(update_fields=['xml_autorizado'])
    empenho=Empenho.objects.create(comprador=rede.comprador,numero='27028/2026',inicio=futuro,fim=futuro,criado_por=User.objects.get(username='gestor_demo'))
    out={'dados':'EXCLUSIVAMENTE FICTÍCIOS','data':futuro.isoformat(),'rede':rede.codigo,'escola':escola.pk,'modalidade':h.m['emef'].pk,
         'original':notas[0].pk,'devolucao':notas[1].pk,'nova':notas[2].pk,'xml_ausente':notas[3].pk,'chave_original':notas[0].chave,
         'numero_original':notas[0].numero,'programa':notas[0].programa_entrega_id,'empenho':empenho.pk}
    (runtime/'confianca-ficticia.json').write_text(json.dumps(antiga))
    (runtime/'fixture-lote02.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
    print(json.dumps({'fixture_lote02':True,'data':out['data'],'notas_ficticias':4,'fontes_ficticias':6,'chamadas_reais':0}))
