"""Cinco perguntas com HTTP, PDFs e restore reais sobre fixtures fictícias."""
import copy
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from unittest import skipUnless

from django.conf import settings
from django.db import connection
from django.test import TransactionTestCase
from django.urls import reverse
from fiscal.models import Nota

from deploy.captura_coerente import capturar, restaurar, sha, validar_conjunto
from pedidos.management.commands.backup_coerente import contrato_django
from . import servicos, smed_servicos
from .models import DocumentosSemana, Importacao, NumeracaoSemana, Recibo, SequenciaRecibo
from .tests import Base, SEMANA


@skipUnless(os.environ.get('COOPEMA_TESTE_CONCORRENCIA') == '1', 'Demonstração exige SQLite sintético em arquivo.')
class DemonstracaoGestorTests(TransactionTestCase):
    serialized_rollback = True
    _equipe, nf_de_teste = Base._equipe, Base.nf_de_teste
    entrega, publicar = Base.entrega, Base.publicar

    def setUp(self):
        Base.setUp(self)
        self.alfa.endereco = 'Rua Fictícia, 100 — Município Exemplo'
        self.alfa.save()
        self.modelo.configuracao = dict(self.modelo.configuracao, cabecalho='DEMONSTRAÇÃO FICTÍCIA — SEM VALOR FISCAL')
        self.modelo.save()
        self.publicar()
        self.client.force_login(self.adm)

    def estado(self):
        s = SequenciaRecibo.objects.get(rede=self.rede)
        return {'recibos': Recibo.objects.count(), 'historico_recibos': Recibo.history.count(),
                'blocos': NumeracaoSemana.objects.count(), 'proximo': s.proximo, 'historico_sequencia': s.history.count()}

    def http_emitir(self):
        return self.client.post(reverse('recibos_emitir'), {'rede': self.rede.codigo, 'data': SEMANA.isoformat()})

    def test_referencia_historica_de_anexo_tambem_e_obrigatoria(self):
        from django.core.files.base import ContentFile
        from deploy.protecao_captura import CapturaRecusada
        entrada = Importacao(rede=self.rede, tipo=Importacao.SMED, nome_original='ficticio.txt', criada_por=self.adm,
                             sha256='0' * 64)
        entrada.arquivo.save('original-ficticio.txt', ContentFile(b'ORIGINAL FICTICIO'))
        antigo = Path(entrada.arquivo.path)
        entrada.arquivo.save('revisado-ficticio.txt', ContentFile(b'REVISADO FICTICIO'))
        antigo.unlink()
        self.assertTrue(Path(entrada.arquivo.path).is_file())
        contrato = contrato_django()
        self.assertIn((Importacao.history.model._meta.db_table, 'arquivo'), contrato['arquivos'])
        root = Path(os.environ['DJANGO_DB_PATH']).parent
        trabalho = Path(tempfile.mkdtemp(prefix='historico-incompleto-', dir=root))
        codigo = Path(settings.BASE_DIR)
        release = {'alvo': 'f93601f211dc57c560eef1175f702d46818f49d2',
                   'arquivos': {p.relative_to(codigo).as_posix(): sha(p) for p in codigo.rglob('*')
                                if p.is_file() and '.git' not in p.relative_to(codigo).parts}}
        with self.assertRaises(CapturaRecusada):
            capturar(connection.settings_dict['NAME'], settings.MEDIA_ROOT, codigo, release, contrato, trabalho / 'backups')
        self.assertEqual(list((trabalho / 'backups').glob('conjunto-*')), [])

    def test_cinco_perguntas_restore_reimpressao_e_continuidade(self):
        from django.core.files.base import ContentFile
        self.entrega(self.alfa, self.m['emef'], {self.alface: '5'})
        self.entrega(self.gama, self.m['emef'], {self.alface: '7'})
        raiz = Path(os.environ['DJANGO_DB_PATH']).parent.parent
        evidencia = raiz / 'evidencias'
        pdfs = evidencia / 'pdfs'
        pdfs.mkdir(exist_ok=True)
        nota = Nota.objects.get(numero=32565541)
        doc = DocumentosSemana.objects.get(rede=self.rede, data=SEMANA, modalidade=self.m['emef'])
        xml = nota.xml_autorizado
        nota.xml_autorizado = ''
        nota.save()
        antes = self.estado()
        c = smed_servicos.conferir_documentos(doc)[0]
        self.assertFalse(c['conferida'])
        self.assertEqual(self.http_emitir().status_code, 302)
        self.assertEqual(self.estado(), antes)
        tela_pendente = self.client.get(reverse('recibos_documentos'), {'rede': self.rede.codigo, 'data': SEMANA.isoformat()})
        self.assertEqual(tela_pendente.status_code, 200)
        self.assertIn('XML autorizado com protocolo ausente', tela_pendente.content.decode())
        mensagem = c['problemas']
        # Resolução fictícia: fonte original já construída, sem mexer em NF real.
        nota.xml_autorizado = xml
        nota.save()
        self.assertTrue(smed_servicos.conferir_documentos(doc)[0]['conferida'])
        # Resolução realmente oferecida pelo formulário existente: corrigir
        # referência digitada, sem editar ou substituir uma NF autorizada.
        doc.notas = '999999999'
        doc.save()
        antes_correcao = self.estado()
        self.assertFalse(smed_servicos.conferir_documentos(doc)[0]['conferida'])
        self.http_emitir()
        self.assertEqual(self.estado(), antes_correcao)
        correcao = self.client.post(reverse('recibos_documentos'), {
            'rede': self.rede.codigo, 'data': SEMANA.isoformat(), 'modalidade': self.m['emef'].pk,
            'empenhos': '27028/2026', 'notas': '32565541', 'fonte': 'Processo FICTÍCIO conferido na demonstração'})
        self.assertEqual(correcao.status_code, 302)
        doc.refresh_from_db()
        self.assertTrue(smed_servicos.conferir_documentos(doc)[0]['conferida'])
        self.assertEqual(self.estado(), antes_correcao)
        self.assertEqual(self.http_emitir().status_code, 302)
        self.assertEqual(self.estado()['recibos'], 2)
        r = Recibo.objects.get(numero=6507)
        pdf = servicos.pdf_emitidos([r])
        (pdfs / 'recibo_6507_emitido_FICTICIO.pdf').write_bytes(pdf)
        snapshot = copy.deepcopy(r.dados)
        digest = r.hash
        primeiro = Recibo.objects.get(numero=6505)
        servicos.anular(primeiro, self.adm, 'Anulação fictícia para demonstrar recuperação e continuidade')
        # Número 6505 permanece no anulado; vagas 6506/6508 continuam reservadas.
        entrada = Importacao(rede=self.rede, tipo=Importacao.SMED, nome_original='fonte-ficticia.txt', criada_por=self.adm,
                             sha256='')
        entrada.arquivo.save('fonte-ficticia.txt', ContentFile(b'FONTE FICTICIA DO ENSAIO\n'))
        entrada.sha256 = sha(entrada.arquivo.path)
        entrada.save()
        codigo = Path(settings.BASE_DIR)
        arquivos = {p.relative_to(codigo).as_posix(): sha(p) for p in sorted(codigo.rglob('*'))
                    if p.is_file() and '.git' not in p.relative_to(codigo).parts}
        release = {'alvo': 'f93601f211dc57c560eef1175f702d46818f49d2', 'arquivos': arquivos}
        trabalho = Path(tempfile.mkdtemp(prefix='demo-coerente-', dir=raiz / 'temp'))
        from django.core.management import call_command
        release_path = trabalho / 'release.json'
        release_path.write_text(json.dumps(release))
        saida = io.StringIO()
        call_command('backup_coerente', release=str(release_path), destino=str(trabalho / 'backups'), prazo=60, stdout=saida)
        captura = json.loads(saida.getvalue())
        conjunto = Path(captura['conjunto'])
        manifesto = validar_conjunto(conjunto)
        destino = trabalho / 'restaurado'
        restauro = restaurar(conjunto, destino)
        # ORM alterna SOMENTE entre dois bancos sintéticos do ensaio, não uma restauração real.
        original_db, original_media = connection.settings_dict['NAME'], settings.MEDIA_ROOT
        connection.close()
        connection.settings_dict['NAME'] = str(destino / 'banco.sqlite3')
        settings.MEDIA_ROOT = destino / 'midia'
        try:
            recuperado = Recibo.objects.get(numero=6507)
            self.assertEqual((recuperado.dados, recuperado.hash), (snapshot, digest))
            self.assertEqual(servicos.pdf_emitidos([recuperado]), pdf)
            reimpressao = self.client.get(reverse('recibos_imprimir'), {'rede': self.rede.codigo, 'data': SEMANA.isoformat(), 'recibo': recuperado.pk})
            self.assertEqual(reimpressao.status_code, 200)
            self.assertEqual(reimpressao.content, pdf)
            (pdfs / 'recibo_6507_reimpresso_RESTAURADO_FICTICIO.pdf').write_bytes(reimpressao.content)
            nota_recuperada = Nota.objects.get(numero=32565541)
            nota_recuperada.xml_autorizado = ''
            nota_recuperada.save()
            depois_restore = self.estado()
            self.http_emitir()
            self.assertEqual(self.estado(), depois_restore)
            # Nova emissão da entrega anulada somente com documentação válida.
            nota_recuperada.xml_autorizado = xml
            nota_recuperada.save()
            self.http_emitir()
            novo = Recibo.objects.get(numero=6509)
            self.assertEqual(Recibo.objects.get(numero=6505).status, Recibo.ANULADO)
            self.assertEqual(SequenciaRecibo.objects.get(rede=self.rede).proximo, 6510)
            bloco = NumeracaoSemana.objects.get(rede=self.rede)
            self.assertEqual((bloco.inicio, bloco.quantidade), (6505, 4))
            self.assertEqual(list(Recibo.objects.order_by('numero').values_list('numero', flat=True)), [6505, 6507, 6509])
            (pdfs / 'recibo_6509_continuidade_FICTICIO.pdf').write_bytes(servicos.pdf_emitidos([novo]))
            estado_final = self.estado()
        finally:
            connection.close()
            connection.settings_dict['NAME'] = original_db
            settings.MEDIA_ROOT = original_media
        resultado = {'exclusivamente_ficticio': True, 'meio': 'serviços e HTTP Django; PDFs gerados; sem browser/impresso físico',
                     'bloqueado_antes': antes, 'bloqueado_depois': antes, 'mensagem': mensagem,
                     'resolucao': 'fiscal fornece processo original; no ensaio foi reposta a fixture assinada',
                     'resolucao_operador_http': {'perfil': 'administrativo fictício habilitado', 'pendencia': 'referência de NF digitada errada',
                                                'post_formulario': 302, 'conferencia_apos_correcao': True, 'sem_consumo_de_numeros': True,
                                                'fonte': 'documento fictício correspondente já cadastrado e verificado',
                                                'limite': 'não comprova resolução de XML ausente ou procedência; esses casos dependem do fiscal/procedimento próprio'},
                     'emissao_valida': {'http': 302, 'numeros': [6505, 6507], 'proximo': 6509},
                     'restauracao': {'captura_segundos': captura['segundos'], 'restore_segundos': restauro['segundos'],
                                    'mesmo_corte_demonstrado': True, 'arquivos_midia': len(manifesto['arquivos']) - 2,
                                    'banco_bytes': (destino / 'banco.sqlite3').stat().st_size,
                                    'fronteira': 'emitido 6507; anulado 6505; bloco 6505..6508; vagas 6506/6508; proximo 6509'},
                     'reimpressao': {'numero': 6507, 'snapshot_hash': digest, 'pdf_sha256': sha(pdfs / 'recibo_6507_emitido_FICTICIO.pdf'),
                                    'pdf_restaurado_igual': True},
                     'continuidade': {'numeros': [6505, 6507, 6509], 'anulado': 6505, 'vagas': [6506, 6508], 'estado': estado_final},
                     'limite_fiscal': 'protocolo assinado opcional e confiança local fictícia; sem prova de cadeia/revogação/situação externa real'}
        (evidencia / 'demonstracao_gestor.json').write_text(json.dumps(resultado, ensure_ascii=False, indent=2))
