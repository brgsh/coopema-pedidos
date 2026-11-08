from unittest import mock
from django.core.exceptions import ValidationError
from . import sefaz,tests as fixtures
from .test_diagnostico_conexao import erro_encadeado


class DiagnosticoHttpTests(fixtures.Base):
    def test_transporte_real_classifica_erro_sanitiza_e_nao_repete(self):
        c=sefaz.Conexao(2,self.certificado)
        with mock.patch.object(c.sessao,'post',side_effect=erro_encadeado()) as post:
            with self.assertLogs('fiscal.diagnostico_conexao',level='WARNING') as logs:
                with self.assertRaisesMessage(ValidationError,'sem rota de rede') as erro:
                    sefaz.status_servico(2,c)
        post.assert_called_once()
        self.assertNotIn('SEGREDO_FICTICIO',str(erro.exception))
        self.assertIn('"errno": [101]',''.join(logs.output))
