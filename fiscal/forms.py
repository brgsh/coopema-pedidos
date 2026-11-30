from django import forms

from pedidos.forms import DATA

from .models import (Configuracao, ItemNota, Nota, Participante, ProdutoFiscal, ProgramaEntrega, ReferenciaProdutor,
                     RegraFiscal)


class ConfiguracaoForm(forms.ModelForm):
    GRUPOS = [('Emitente e ambiente', ['ambiente', 'razao_social', 'nome_fantasia', 'ie', 'crt', 'cnae', 'im', 'telefone',
                                       'dados_bancarios']),
              ('Numeração', ['serie', 'proximo_numero']),
              ('Endereço do emitente', ['logradouro', 'numero', 'complemento', 'bairro', 'codigo_municipio', 'municipio',
                                        'uf', 'cep']),
              ('Reforma tributária: alíquotas do ano (IBS e CBS)', ['reforma_ano', 'aliquota_ibs_uf', 'aliquota_ibs_mun',
                                                                    'aliquota_cbs', 'informar_ibscbs']),
              ('Responsável técnico pelo sistema', ['resp_cnpj', 'resp_contato', 'resp_email', 'resp_fone']),
              ('Avisos', ['avisar_escola_por_email'])]

    class Meta:
        model = Configuracao
        exclude = ['ncm_historico', 'contingencia_inicio', 'contingencia_justificativa']  # contingência: ação própria


class RegraForm(forms.ModelForm):
    GRUPOS = [('Identificação da operação', ['nome', 'tipo', 'finalidade', 'natureza', 'cfop', 'cfop_interestadual',
                                             'consumidor_final', 'ativa']),
              ('Destinatário esperado', ['destinatario_tipo', 'destinatario_ie']),
              ('ICMS', ['cst_icms', 'aliquota_icms', 'cbenef', 'observacao_icms']),
              ('PIS e COFINS', ['cst_pis', 'aliquota_pis', 'cst_cofins', 'aliquota_cofins']),
              ('IBS e CBS (reforma tributária)', ['cst_ibscbs', 'classificacao_tributaria', 'reducao_ibscbs']),
              ('Compra governamental', ['ente_governamental', 'redutor_compra_governamental']),
              ('Pagamento e fatura', ['pagamento', 'a_prazo', 'prazo_pagamento', 'descricao_pagamento']),
              ('Informações complementares (na ordem em que saem na nota)',
               ['informacoes', 'modelo_observacoes', 'irpj', 'listar_recibos', 'listar_produtores']),
              ('Entrada da produção do associado', ['exige_referencia', 'funrural']),
              ('Financeiro', ['categoria_financeira']),
              ('Conferência', ['conferida'])]

    class Meta:
        model = RegraFiscal
        exclude = ['historico']
        widgets = {'informacoes': forms.Textarea(attrs={'rows': 3}), 'observacao_icms': forms.Textarea(attrs={'rows': 3}),
                   'modelo_observacoes': forms.Textarea(attrs={'rows': 3})}


def agrupar(form):
    """[(título, [campos do formulário])] para a tela agrupada."""
    return [(titulo, [(form[c], isinstance(form.fields[c].widget, forms.Textarea)) for c in campos if c in form.fields])
            for titulo, campos in form.GRUPOS]


class NotaForm(forms.ModelForm):
    class Meta:
        model = Nota
        fields = ['regra', 'participante', 'empenho_numero', 'entrega_em', 'programa_entrega', 'recibos', 'informacoes',
                  'referencias']
        widgets = {'referencias': forms.Textarea(attrs={'rows': 2}), 'informacoes': forms.Textarea(attrs={'rows': 2}),
                   'recibos': forms.Textarea(attrs={'rows': 2}), 'entrega_em': DATA}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['regra'].queryset = RegraFiscal.objects.filter(ativa=True)
        self.fields['regra'].label = 'operação (regra fiscal)'
        self.fields['informacoes'].label = 'observações desta nota'
        self.fields['informacoes'].help_text = 'Somam-se às da operação. Ex.: nº do empenho, período de entrega.'


class ReferenciaProdutorForm(forms.ModelForm):
    class Meta:
        model = ReferenciaProdutor
        fields = ['emissao', 'serie', 'numero', 'cpf', 'ie', 'modelo', 'uf']
        widgets = {'emissao': DATA}


class ParticipanteForm(forms.ModelForm):
    class Meta:
        model = Participante
        exclude = ['cliente', 'comprador', 'cooperado']

    def clean_documento(self):
        documento = ''.join(c for c in self.cleaned_data['documento'] if c.isdigit())
        if len(documento) not in (11, 14):
            raise forms.ValidationError('CPF tem 11 números e CNPJ tem 14.')
        return documento


class ProdutoFiscalForm(forms.ModelForm):
    class Meta:
        model = ProdutoFiscal
        fields = ['ncm', 'cest', 'unidade', 'origem']


class NovaNotaForm(forms.Form):
    """Operação e destinatário do tipo escolhido; o destinatário segue o que a operação espera (CPF ou CNPJ)."""

    regra = forms.ModelChoiceField(RegraFiscal.objects.none(), label='operação')
    participante = forms.ModelChoiceField(Participante.objects.none(), label='destinatário / remetente')
    referencias = forms.CharField(label='NF-e referenciadas (chaves, uma por linha)', required=False,
                                  widget=forms.Textarea(attrs={'rows': 2}))
    informacoes = forms.CharField(label='observações desta nota', required=False, widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, tipo=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['regra'].queryset = RegraFiscal.objects.filter(ativa=True, tipo=tipo) if tipo is not None \
            else RegraFiscal.objects.none()
        self.fields['participante'].queryset = Participante.objects.order_by('nome')
        self.fields['participante'].label_from_instance = lambda p: (
            f'{p.nome} — {"CNPJ" if p.cnpj() else "CPF"} {p.documento}'
            + (' (cooperado)' if p.cooperado_id else ' (comprador)' if p.cliente_id or p.comprador_id else ''))

    def clean(self):
        dados = super().clean()
        regra, p = dados.get('regra'), dados.get('participante')
        if regra and p and regra.destinatario_tipo:
            if (regra.destinatario_tipo == 'cpf') == p.cnpj():
                raise forms.ValidationError(f'A operação "{regra}" é para {regra.destinatario_tipo.upper()}: escolha '
                                            + ('um produtor.' if regra.destinatario_tipo == 'cpf' else 'uma escola ou entidade.'))
        return dados


class ItemForm(forms.ModelForm):
    class Meta:
        model = ItemNota
        fields = ['produto', 'quantidade', 'valor_unitario', 'descricao']


class ProgramaEntregaForm(forms.ModelForm):
    class Meta:
        model = ProgramaEntrega
        fields = ['nome', 'descricao', 'ativo']
