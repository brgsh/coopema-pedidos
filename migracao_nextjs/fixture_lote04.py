"""Independent fabricated demand, producer accounts and PDF evidence."""
def preparar(runtime):
 import json,io
 from datetime import date
 from decimal import Decimal as D
 from django.contrib.auth.models import User
 from django.core.files.base import ContentFile
 from reportlab.pdfgen.canvas import Canvas
 from pedidos.models import Cliente,Contrato,ClienteProduto,Pedido,ItemPedido,Produto
 from cooperados.models import Cooperado,UnidadeProdutiva,VinculoUnidade
 from fornecimentos.models import Programa,RegraLimite,TabelaPreco,PrecoProduto,Compromisso,Comprador,Empenho,NotaFiscal,Lancamento,Fornecimento
 from fornecimentos import servicos as s
 assert (runtime/'fixture-lote03.json').exists() and not (runtime/'fixture-lote04.json').exists()
 admin=User.objects.get(username='gestor_demo');d=date(2026,11,16);p=Programa.objects.create(sigla='F04-FICTICIO',nome='Programa INTEIRAMENTE FICTICIO')
 produto=Produto.objects.create(nome='LEGUME F04 FICTICIO',unidade='kg',preco_padrao=12)
 tab=TabelaPreco.objects.create(nome='Tabela F04 FICTICIA',inicio=date(2026,1,1),fim=date(2026,12,31),taxa=10)
 PrecoProduto.objects.create(tabela=tab,produto=produto,preco=10);RegraLimite.objects.create(programa=p,exercicio=2026,limite=1000,bloquear=True,fundamento='REGRA FICTICIA SEM VALOR NORMATIVO')
 out={'dados':'EXCLUSIVAMENTE FICTÍCIOS','data':d.isoformat(),'programa':p.pk,'produto':produto.pk,'tabela':tab.pk,'cooperados':{}}
 def pdf(texto):
  b=io.BytesIO();c=Canvas(b,invariant=1);c.drawString(50,780,texto);c.drawString(50,750,'INTEIRAMENTE FICTICIO - SEM VALOR OFICIAL');c.save();return b.getvalue()
 fontes=runtime/'fontes-lote04';fontes.mkdir();(fontes/'nota-A-FICTICIA.pdf').write_bytes(pdf('NOTA DO PRODUTOR A FICTICIA'));(fontes/'comprovante-A-FICTICIO.pdf').write_bytes(pdf('REPASSE A FICTICIO'));(fontes/'invalido.exe').write_text('UPLOAD INVALIDO FICTICIO')
 for a in ('a','b'):
  u=User.objects.create_user('produtor_'+a+'_f04',password='Ensaio-ficticio-2026!',first_name='Produtor '+a.upper()+' FICTICIO')
  co=Cooperado.objects.create(user=u,nome='Produtor '+a.upper()+' F04 FICTICIO')
  un=UnidadeProdutiva.objects.create(nome='UNIDADE '+a.upper()+' F04 FICTICIA',caf_numero='CAF-F04-'+a.upper());VinculoUnidade.objects.create(cooperado=co,unidade=un)
  Compromisso.objects.create(cooperado=co,programa=p,produto=produto);out['cooperados'][a]={'cooperado':co.pk,'user':u.pk,'usuario':u.username,'unidade':un.pk}
 cl=Cliente.objects.create(user=User.objects.create_user('escola_f04',password='Ensaio-ficticio-2026!'),nome='ESCOLA F04 FICTICIA',programa=p)
 ct=Contrato.objects.create(cliente=cl,numero='CONTRATO F04 FICTICIO',inicio=date(2026,1,1),fim=date(2026,12,31));ClienteProduto.objects.create(cliente=cl,contrato=ct,produto=produto,quantidade_total=50,preco=12)
 ped=Pedido.objects.create(cliente=cl,data_entrega=d);ItemPedido.objects.create(pedido=ped,produto=produto,quantidade=10,preco=12)
 comprador=Comprador.objects.create(nome='COMPRADOR F04 FICTICIO',programa=p);emp=Empenho.objects.create(comprador=comprador,numero='EMP-F04-FICTICIO',inicio=d,fim=d,criado_por=admin);emp.arquivo.save('empenho-F04-FICTICIO.pdf',ContentFile(pdf('EMPENHO F04 FICTICIO')));s.salvar_cronograma(emp,{(d,produto.pk):D(2)})
 b=Cooperado.objects.get(pk=out['cooperados']['b']['cooperado']);antigo,_=s.atribuir(cooperado=b,produto=produto,programa=p,data_entrega=date(2026,11,2),quantidade=D(1),usuario=admin,origem='avulsa');s.responder(antigo,'confirmar');s.registrar_entrega(antigo,D(1));s.conferir(antigo,D(1))
 nf=NotaFiscal.objects.create(cooperado=b,numero='NF-B-F04-FICTICIA',emissao=date(2026,11,2),valor=10,status='aprovada',enviada_por=b.user,conferida_por=admin);nf.arquivo.save('nota-B-FICTICIA.pdf',ContentFile(pdf('NOTA B PRIVADA FICTICIA')));nf.fornecimentos.add(antigo)
 l=Lancamento.objects.create(cooperado=b,data=date(2026,11,2),tipo='repasse',valor=2,descricao='REPASSE B FICTICIO',criado_por=admin);l.comprovante.save('comprovante-B-FICTICIO.pdf',ContentFile(pdf('COMPROVANTE B PRIVADO FICTICIO')))
 out.update(escola=cl.pk,pedido=ped.pk,empenho=emp.pk,comprador=comprador.pk,nota_b=nf.pk,lancamento_b=l.pk)
 (runtime/'fixture-lote04.json').write_text(json.dumps(out,ensure_ascii=False,indent=2));print(json.dumps({'fixture_lote04':True,'programa':p.pk,'data':d.isoformat(),'cooperados_ficticios':2,'SEFAZ_real':0}))
