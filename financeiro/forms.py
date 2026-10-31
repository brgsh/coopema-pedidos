from datetime import datetime

from django import forms
from django.db.models import Case, When

from pedidos.forms import DATA
from pedidos.models import _validar_arquivo

from . import extrato, servicos
from .models import Categoria, Conta, Movimento, Projeto

DECIMAL = forms.TextInput(attrs={'inputmode': 'decimal'})
ARQUIVO = forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})


class MovimentoForm(forms.ModelForm):
    parcelas = forms.IntegerField(label='Parcelas', min_value=1, max_value=120, initial=1, required=False,
                                  help_text='Mais de 1 cria um lançamento por mês, a partir do vencimento.')

    class Meta:
        model = Movimento
        fields = ['tipo', 'descricao', 'categoria', 'valor', 'data', 'emissao', 'vencimento', 'data_pagamento', 'conta',
                  'conta_destino', 'contraparte', 'documento', 'autorizacao', 'anexo', 'observacoes']
        localized_fields = ['valor']
        labels = {'data': 'Competência'}
        widgets = {'data': DATA, 'emissao': DATA, 'vencimento': DATA, 'data_pagamento': DATA, 'valor': DECIMAL,
                   'anexo': ARQUIVO,
                   'observacoes': forms.Textarea(attrs={'rows': 2})}

    parcelas_livres = forms.CharField(
        label='Parcelas com datas e valores livres', required=False, widget=forms.Textarea(attrs={'rows': 3}),
        help_text='Uma por linha: data e valor, ex.: 10/03/2026 1.500,00. A soma tem de ser o valor do lançamento. '
                  'Em branco, vale o número de parcelas acima.')
    justificativa_duplicidade = forms.CharField(
        label='Justificativa para lançar mesmo assim', required=False, widget=forms.Textarea(attrs={'rows': 3}),
        help_text='Só a direção autoriza. Explique o caso concreto (por que não é repetição).')
    versao = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(self, *args, mostrar_justificativa=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['data'].help_text = 'Mês a que o fato pertence (resultado, orçamento e sobras). O que vence é o vencimento.'
        self.fields['vencimento'].help_text = 'Em branco, vence na data de competência.'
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
            del self.fields['parcelas_livres']
            del self.fields['justificativa_duplicidade']
            del self.fields['data_pagamento']
            for campo in servicos.campos_travados(self.instance):
                if campo in self.fields:
                    self.fields[campo].disabled = True
        else:
            del self.fields['versao']
            if not (mostrar_justificativa or 'justificativa_duplicidade' in self.data):
                del self.fields['justificativa_duplicidade']

    def clean_parcelas(self):
        return self.cleaned_data.get('parcelas') or 1

    def clean_parcelas_livres(self):
        texto = self.cleaned_data.get('parcelas_livres', '').strip()
        if not texto:
            return None
        parcelas = []
        for n, linha in enumerate(texto.splitlines(), 1):
            partes = linha.split()
            if len(partes) != 2:
                raise forms.ValidationError(f'Linha {n}: escreva a data e o valor, ex.: 10/03/2026 1.500,00.')
            for formato in ('%d/%m/%Y', '%Y-%m-%d'):
                try:
                    dia = datetime.strptime(partes[0], formato).date()
                    break
                except ValueError:
                    dia = None
            if dia is None:
                raise forms.ValidationError(f'Linha {n}: data inválida ("{partes[0]}").')
            try:
                valor = extrato._decimal(partes[1])
            except Exception:
                raise forms.ValidationError(f'Linha {n}: valor inválido ("{partes[1]}").')
            parcelas.append((dia, valor))
        return parcelas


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
