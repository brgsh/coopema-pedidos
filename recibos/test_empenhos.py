import io
import os
from datetime import date
from decimal import Decimal as D

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from pedidos.models import Produto

from . import empenhos as emp
from .models import EmpenhoSmed
from .tests import MIDIA, Base


def nota_pdf(numero='1101/2026', historico='AQUISIÇÃO DE ALIMENTO ESCOLAR PARA ESCOLAS EMEFS, 1° TRIMESTRE DE 2026.',
             itens=(('1', '850,00000', 'UNIDADE', 'Alface (conforme termo de referência).', '3,6600', '3.111,00'),
                    ('2', '1.900,00000', 'KG', 'Beterraba, vegetal firme, limpo e íntegro, textura e consistência|'
                     'de vegetal fresco. (conforme termo de referência)', '5,8600', '11.134,00')),
             valor='14.245,00'):
    """PDF no formato da nota de empenho da prefeitura de Gravataí (texto como o pypdf extrai do original)."""
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    linhas = ['MUNICÍPIO DE GRAVATAI', 'Nota de Empenho',
              f'Empenho: {numero} Espécie: Ordinário Data Emissão: 19/01/2026', 'Número do Contrato: CAGA 007/2025',
              'Pedido: PD 7835/2026', 'Ordem de Compra: 314 - 000/2026',
              'Item Qtde Unid. Marca Especificação Val. Unitário Valor Total']
    for n, q, u, desc, p, t in itens:
        partes = desc.split('|')
        if len(partes) == 1:
            linhas.append(f'{n} {q}{u}  {desc} {p} {t}')
        else:
            linhas += [f'{n} {q}{u}  {partes[0]}', partes[1], f'{p} {t}']
    linhas += [f'Total: {valor}', f'Valor deste Empenho: {valor}', 'Histórico', historico,
               'Fica empenhada a importância de: R$ ' + valor]
    y = 800
    for l in linhas:
        c.drawString(30, y, l)
        y -= 16
    c.save()
    return buf.getvalue()


@override_settings(MEDIA_ROOT=MIDIA)
class EmpenhoTests(Base):
    def test_leitura_por_regra(self):
        lido = emp.ler(nota_pdf())
        self.assertEqual((lido['numero'], lido['emissao'], lido['valor']), ('1101/2026', date(2026, 1, 19), D('14245.00')))
        self.assertEqual([(i['unidade'], i['quantidade'], i['total']) for i in lido['itens']],
                         [('UNIDADE', D('850'), D('3111.00')), ('KG', D('1900'), D('11134.00'))])
        self.assertEqual(lido['avisos'], [])
        self.assertEqual(lido['contrato'], 'CAGA 007/2025')

    def test_soma_que_nao_bate_vira_aviso(self):
        lido = emp.ler(nota_pdf(valor='99.999,00'))
        self.assertIn('não bate', lido['avisos'][0])

    def test_nao_e_empenho(self):
        from reportlab.pdfgen import canvas
        buf = io.BytesIO()
        canvas.Canvas(buf).save()
        with self.assertRaisesMessage(ValidationError, 'nota de empenho'):
            emp.ler(buf.getvalue())

    def test_registro_e_saldo(self):
        e, novo = emp.registrar(self.rede, 'empenho.pdf', nota_pdf(), self.adm)
        self.assertTrue(novo)
        self.assertEqual((e.modalidade, e.inicio, e.fim), (self.m['emef'], date(2026, 1, 1), date(2026, 3, 31)))
        self.assertEqual({i.produto for i in e.itens.all()}, {self.alface, self.beterraba})
        self.assertEqual(emp.registrar(self.rede, 'outro.pdf', nota_pdf(), self.adm), (e, False), 'não duplica')
        self.entrega(self.alfa, self.m['emef'], {self.alface: '800', self.beterraba: '100'}, data=date(2026, 2, 9))
        self.entrega(self.gama, self.m['emef'], {self.alface: '80'}, data=date(2026, 3, 2))
        self.entrega(self.alfa, self.m['emef'], {self.alface: '999'}, data=date(2026, 4, 6))   # outro trimestre
        self.entrega(self.beta, self.m['emei'], {self.alface: '999'}, data=date(2026, 2, 9))   # outro grupo
        linhas, pendentes = emp.saldo(self.rede)
        por = {l['produto']: l for l in linhas}
        self.assertEqual((por[self.alface]['programado'], por[self.alface]['saldo'], por[self.alface]['situacao']),
                         (D('880'), D('-30'), 'estourado'))
        self.assertEqual((por[self.beterraba]['uso'], por[self.beterraba]['situacao']), (D('5'), 'ok'))
        self.assertEqual(pendentes, [])

    def test_sem_grupo_e_periodo_pede_correcao(self):
        e, _ = emp.registrar(self.rede, 'e.pdf', nota_pdf(numero='9/2026', historico='AQUISIÇÃO DE ALIMENTOS.'), self.adm)
        self.assertEqual(len(e.avisos), 2)
        self.assertEqual(len(emp.saldo(self.rede)[1]), 2)
        emp.corrigir(e, self.adm, modalidade=self.m['emei'], inicio=date(2026, 1, 1), fim=date(2026, 3, 31))
        self.assertEqual(len(emp.saldo(self.rede)[0]), 2)

    def test_tela(self):
        self.client.force_login(self.adm)
        r = self.client.post(reverse('recibos_empenhos'), {'rede': self.rede.codigo, 'acao': 'receber',
                                                           'arquivos': [SimpleUploadedFile('e.pdf', nota_pdf())]}, follow=True)
        self.assertContains(r, 'Empenho 1101/2026')
        self.assertEqual(EmpenhoSmed.objects.count(), 1)
        self.client.force_login(self.operador)
        self.assertEqual(self.client.get(reverse('recibos_empenhos')).status_code, 403)


@override_settings(MEDIA_ROOT=MIDIA)
class EmpenhosReaisTests(Base):
    """RECIBOS_SMED_EMPENHOS=/pasta com os PDFs das notas de empenho (opcional; somente leitura)."""

    def test_todos_os_pdfs_somam_certo(self):
        pasta = os.environ.get('RECIBOS_SMED_EMPENHOS', '')
        if not pasta or not os.path.isdir(pasta):
            self.skipTest('RECIBOS_SMED_EMPENHOS não informado')
        for nome in sorted(os.listdir(pasta)):
            lido = emp.ler(open(os.path.join(pasta, nome), 'rb').read())
            self.assertEqual(lido['avisos'], [], nome)
            self.assertTrue(lido['itens'], nome)
