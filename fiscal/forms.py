from django import forms

from pedidos.forms import DATA  # noqa: F401  (padrão dos formulários do sistema)

from .models import Configuracao, ItemNota, Nota, Participante, ProdutoFiscal, RegraFiscal


class ConfiguracaoForm(forms.ModelForm):
    class Meta:
        model = Configuracao
        exclude = []


class RegraForm(forms.ModelForm):
    class Meta:
        model = RegraFiscal
        exclude = []
        widgets = {'informacoes': forms.Textarea(attrs={'rows': 3})}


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


class NovaNotaForm(forms.ModelForm):
    class Meta:
        model = Nota
        fields = ['regra', 'participante', 'referencias', 'informacoes']
        widgets = {'referencias': forms.Textarea(attrs={'rows': 2}), 'informacoes': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['regra'].queryset = RegraFiscal.objects.filter(ativa=True)


class ItemForm(forms.ModelForm):
    class Meta:
        model = ItemNota
        fields = ['produto', 'quantidade', 'valor_unitario', 'descricao']
