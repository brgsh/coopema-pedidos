from django import forms
from django.db.models import Case, When

from pedidos.forms import DATA
from pedidos.models import _validar_arquivo

from . import servicos
from .models import Categoria, Conta, Movimento, Projeto

DECIMAL = forms.TextInput(attrs={'inputmode': 'decimal'})
ARQUIVO = forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})


class MovimentoForm(forms.ModelForm):
    parcelas = forms.IntegerField(label='Parcelas', min_value=1, max_value=120, initial=1, required=False,
                                  help_text='Mais de 1 cria um lançamento por mês, a partir do vencimento.')

    class Meta:
        model = Movimento
        fields = ['tipo', 'descricao', 'categoria', 'valor', 'data', 'data_pagamento', 'conta', 'conta_destino',
                  'contraparte', 'documento', 'autorizacao', 'anexo', 'observacoes']
        localized_fields = ['valor']
        widgets = {'data': DATA, 'data_pagamento': DATA, 'valor': DECIMAL, 'anexo': ARQUIVO,
                   'observacoes': forms.Textarea(attrs={'rows': 2})}

    versao = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['categoria'].queryset = Categoria.objects.filter(ativa=True).order_by(
            Case(When(codigo='', then=1), default=0), 'codigo', 'tipo', 'nome')
        self.fields['categoria'].label_from_instance = lambda c: (f'{c.codigo + " " if c.codigo else ""}'
                                                                  f'{c.grupo + " · " if c.grupo else ""}{c.nome}')
        self.fields['conta'].queryset = self.fields['conta_destino'].queryset = Conta.objects.filter(ativa=True)
        from assembleias.models import Encontro
        self.fields['autorizacao'].queryset = Encontro.objects.filter(
            tipo__in=Encontro.ASSEMBLEIAS, status__in=(Encontro.REALIZADA, Encontro.ASSINADA)).order_by('-data')
        self.fields['autorizacao'].label_from_instance = lambda e: f'{e.get_tipo_display()} de {e.data:%d/%m/%Y}'
        if self.instance.pk:
            # Edição: a data do pagamento só muda por pagar/desfazer baixa, e o que o serviço trava aparece desabilitado.
            del self.fields['parcelas']
            del self.fields['data_pagamento']
            for campo in servicos.campos_travados(self.instance):
                if campo in self.fields:
                    self.fields[campo].disabled = True
        else:
            del self.fields['versao']

    def clean_parcelas(self):
        return self.cleaned_data.get('parcelas') or 1


class BaixaForm(forms.Form):
    data = forms.DateField(label='Pago/recebido em', widget=DATA)
    conta = forms.ModelChoiceField(queryset=Conta.objects.filter(ativa=True))


class ContaForm(forms.ModelForm):
    class Meta:
        model = Conta
        fields = ['nome', 'tipo', 'saldo_inicial', 'data_saldo', 'ativa']
        localized_fields = ['saldo_inicial']
        widgets = {'data_saldo': DATA, 'saldo_inicial': DECIMAL}


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = Categoria
        fields = ['codigo', 'nome', 'tipo', 'grupo', 'operacao', 'patrimonial', 'autorizacao', 'ativa']


class ImportarForm(forms.Form):
    conta = forms.ModelChoiceField(queryset=Conta.objects.filter(ativa=True, tipo=Conta.BANCO))
    arquivo = forms.FileField(label='Extrato (OFX, CSV ou Excel)',
                              widget=forms.ClearableFileInput(attrs={'accept': '.ofx,.csv,.xlsx'}))


class ProjetoForm(forms.ModelForm):
    class Meta:
        model = Projeto
        fields = ['nome', 'descricao', 'investimento', 'anos', 'receita_anual', 'custo_anual', 'crescimento',
                  'inflacao_custos', 'valor_residual', 'taxa_desconto']
        localized_fields = ['investimento', 'receita_anual', 'custo_anual', 'crescimento', 'inflacao_custos',
                            'valor_residual', 'taxa_desconto']
        widgets = {'descricao': forms.Textarea(attrs={'rows': 2}), **{c: DECIMAL for c in (
            'investimento', 'receita_anual', 'custo_anual', 'crescimento', 'inflacao_custos', 'valor_residual',
            'taxa_desconto')}}

    def clean_anos(self):
        anos = self.cleaned_data['anos']
        if not 1 <= anos <= 40:
            raise forms.ValidationError('O horizonte vai de 1 a 40 anos.')
        return anos
