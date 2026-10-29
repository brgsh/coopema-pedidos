from django import forms

from cooperados.models import Cooperado, GrupoCooperado
from pedidos.forms import DATA, _Vigencia
from pedidos.models import Produto

from .models import Comprador, Empenho, Fornecimento, Lancamento, NotaFiscal, Programa, RegraLimite, TabelaPreco

DECIMAL = forms.TextInput(attrs={'inputmode': 'decimal'})


class AtribuirForm(forms.Form):
    cooperado = forms.ModelChoiceField(queryset=Cooperado.objects.filter(situacao=Cooperado.ATIVO))
    produto = forms.ModelChoiceField(queryset=Produto.objects.filter(ativo=True))
    quantidade = forms.DecimalField(min_value=0.01, max_digits=10, decimal_places=2, localize=True, widget=DECIMAL)
    programa = forms.ModelChoiceField(queryset=Programa.objects.filter(ativo=True))
    modalidade = forms.CharField(max_length=100, required=False)
    origem = forms.ChoiceField(label='Demanda', choices=Fornecimento.ORIGENS)
    data_entrega = forms.DateField(label='Entrega', widget=DATA)
    destino = forms.CharField(max_length=200, required=False, help_text='Se não for na COOPEMA.')
    observacoes = forms.CharField(label='Observações', required=False, widget=forms.Textarea(attrs={'rows': 2}))



class NotaFiscalForm(forms.ModelForm):
    class Meta:
        model = NotaFiscal
        fields = ['numero', 'serie', 'emissao', 'valor', 'chave', 'link', 'arquivo', 'fornecimentos']
        localized_fields = ['valor']
        widgets = {
            'emissao': DATA, 'valor': DECIMAL,
            'chave': forms.TextInput(attrs={'inputmode': 'numeric'}),
            'arquivo': forms.ClearableFileInput(attrs={'accept': '.pdf,.xml,.jpg,.jpeg,.png'}),
            'fornecimentos': forms.CheckboxSelectMultiple,
        }
        help_texts = {'fornecimentos': 'Marque as entregas que esta nota cobre.'}

    def __init__(self, *args, cooperado, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['fornecimentos'].queryset = (cooperado.fornecimentos
                                                 .filter(status__in=(Fornecimento.ENTREGUE, Fornecimento.CONFERIDO))
                                                 .select_related('produto').order_by('-data_entrega'))
        self.fields['fornecimentos'].label_from_instance = (
            lambda f: f'{f.data_entrega:%d/%m/%Y} — {f.produto} ({f.quantidade():g} {f.produto.unidade})')

    def clean_chave(self):
        chave = ''.join(c for c in self.cleaned_data['chave'] if c.isdigit())
        if chave and len(chave) != 44:
            raise forms.ValidationError('A chave de acesso tem 44 números.')
        if chave and NotaFiscal.objects.filter(chave=chave).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Esta nota já foi enviada.')
        return chave

    def clean(self):
        dados = super().clean()
        if not dados.get('link') and not dados.get('arquivo'):
            raise forms.ValidationError('Envie o arquivo da nota (PDF, XML ou foto) ou cole o link.')
        return dados


class LancamentoForm(forms.ModelForm):
    class Meta:
        model = Lancamento
        fields = ['tipo', 'data', 'valor', 'descricao', 'comprovante']
        localized_fields = ['valor']
        widgets = {'data': DATA, 'valor': DECIMAL,
                   'comprovante': forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})}


class TabelaForm(_Vigencia):
    class Meta:
        model = TabelaPreco
        fields = ['nome', 'grupo', 'inicio', 'fim', 'taxa', 'aprovada_em', 'observacoes']
        localized_fields = ['taxa']
        widgets = {'inicio': DATA, 'fim': DATA, 'taxa': DECIMAL, 'observacoes': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['grupo'].empty_label = '— tabela geral (todos os cooperados) —'
        from assembleias.models import Encontro
        self.fields['aprovada_em'].queryset = Encontro.objects.filter(
            tipo__in=Encontro.ASSEMBLEIAS, status__in=(Encontro.REALIZADA, Encontro.ASSINADA)).order_by('-data')
        self.fields['aprovada_em'].label_from_instance = lambda e: f'{e.get_tipo_display()} de {e.data:%d/%m/%Y}'

    def clean(self):
        dados = super().clean()
        if dados.get('inicio') and dados.get('fim') and not self.errors:
            tabela = TabelaPreco(pk=self.instance.pk, grupo=dados.get('grupo'), inicio=dados['inicio'], fim=dados['fim'])
            conflito = tabela.sobrepostas().first()
            if conflito:
                raise forms.ValidationError(
                    f'A tabela "{conflito}" ({conflito.inicio:%d/%m/%Y} a {conflito.fim:%d/%m/%Y}) já vale para '
                    f'{dados.get("grupo") or "todos os cooperados"} nestas datas.')
        return dados


class GrupoForm(forms.ModelForm):
    class Meta:
        model = GrupoCooperado
        fields = ['nome', 'descricao']


class ProgramaForm(forms.ModelForm):
    class Meta:
        model = Programa
        fields = ['sigla', 'nome', 'tem_limite', 'ativo']

    def clean_sigla(self):
        return self.cleaned_data['sigla'].strip().upper()


class RegraForm(forms.ModelForm):
    class Meta:
        model = RegraLimite
        fields = ['programa', 'exercicio', 'modalidade', 'limite', 'alerta_1', 'alerta_2', 'bloquear', 'fundamento']
        localized_fields = ['limite']
        widgets = {'limite': DECIMAL, 'fundamento': forms.Textarea(attrs={'rows': 2})}

    def clean(self):
        dados = super().clean()
        if dados.get('alerta_1') and dados.get('alerta_2') and dados['alerta_1'] > dados['alerta_2']:
            self.add_error('alerta_2', 'O segundo alerta deve ser maior que o primeiro.')
        return dados


class CompradorForm(forms.ModelForm):
    class Meta:
        model = Comprador
        fields = ['nome', 'programa', 'documento', 'contato', 'observacoes', 'ativo']
        widgets = {'observacoes': forms.Textarea(attrs={'rows': 2})}


class EmpenhoForm(_Vigencia):
    class Meta:
        model = Empenho
        fields = ['comprador', 'numero', 'inicio', 'fim', 'arquivo', 'observacoes']
        widgets = {'inicio': DATA, 'fim': DATA, 'observacoes': forms.Textarea(attrs={'rows': 2}),
                   'arquivo': forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['comprador'].queryset = Comprador.objects.filter(ativo=True)
        if self.instance.pk:
            self.fields['comprador'].disabled = True

    def clean(self):
        dados = super().clean()
        if self.instance.pk and dados.get('inicio') and dados.get('fim'):
            fora = self.instance.itens.filter(quantidade__gt=0).exclude(data_entrega__range=(dados['inicio'], dados['fim']))
            if fora.exists():
                raise forms.ValidationError('Há itens programados fora do novo período. Cancele-os no cronograma antes.')
        return dados
