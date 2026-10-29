from django import forms

from pedidos.forms import DATA

from .models import (AREA_DE_ACAO, Admissao, Cooperado, Desligamento, DocumentoCooperado, Propriedade, Representante,
                     Setor, Talhao, UnidadeProdutiva,
                     VinculoUnidade, so_digitos)

AREA = forms.TextInput(attrs={'inputmode': 'decimal'})
TELEFONE = forms.TextInput(attrs={'inputmode': 'tel', 'placeholder': '(51) 99999-9999'})


class _ComCPF(forms.ModelForm):
    """Aceita o CPF com ou sem pontuação e guarda só os dígitos (o modelo confere os verificadores)."""

    cpf = forms.CharField(label='CPF', max_length=14, required=False,
                          widget=forms.TextInput(attrs={'inputmode': 'numeric', 'placeholder': '000.000.000-00'}))

    def clean_cpf(self):
        cpf = so_digitos(self.cleaned_data['cpf'])
        if cpf and len(cpf) != 11:
            raise forms.ValidationError('O CPF tem 11 números.')
        return cpf


class CooperadoForm(_ComCPF):
    class Meta:
        model = Cooperado
        fields = ['nome', 'cpf', 'matricula', 'codigo_ms2', 'nascimento', 'telefone', 'email', 'endereco',
                  'situacao', 'grupo', 'admissao', 'desligamento', 'observacoes']
        widgets = {
            'nascimento': DATA, 'admissao': DATA, 'desligamento': DATA, 'telefone': TELEFONE,
            'endereco': forms.Textarea(attrs={'rows': 2}), 'observacoes': forms.Textarea(attrs={'rows': 2}),
        }

    def clean_nome(self):
        return ' '.join(self.cleaned_data['nome'].split())

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()

    def clean(self):
        dados = super().clean()
        if dados.get('situacao') == Cooperado.DESLIGADO and not dados.get('desligamento'):
            self.add_error('desligamento', 'Informe a data do desligamento.')
        if dados.get('cpf') and Cooperado.objects.filter(cpf=dados['cpf']).exclude(pk=self.instance.pk).exists():
            self.add_error('cpf', 'Já existe um cooperado com este CPF.')
        return dados


class UnidadeForm(forms.ModelForm):
    class Meta:
        model = UnidadeProdutiva
        fields = ['nome', 'caf_numero', 'caf_validade', 'municipio', 'localidade', 'observacoes']
        widgets = {'caf_validade': DATA, 'observacoes': forms.Textarea(attrs={'rows': 2})}

    def clean_caf_numero(self):
        caf = self.cleaned_data['caf_numero'].strip().upper()
        if caf and UnidadeProdutiva.objects.filter(caf_numero=caf).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Esta CAF já está cadastrada em outra unidade produtiva.')
        return caf


class VinculoForm(forms.Form):
    """Liga o cooperado a uma unidade existente ou cria uma nova com o nome informado."""

    unidade = forms.ModelChoiceField(label='Unidade produtiva', queryset=UnidadeProdutiva.objects.all(),
                                     required=False, empty_label='— criar uma unidade nova —')
    nome_nova = forms.CharField(label='Nome da unidade nova', max_length=200, required=False)
    papel = forms.ChoiceField(label='Papel', choices=VinculoUnidade.PAPEIS)

    def __init__(self, *args, cooperado, **kwargs):
        super().__init__(*args, **kwargs)
        self.cooperado = cooperado
        self.fields['unidade'].queryset = UnidadeProdutiva.objects.exclude(cooperados=cooperado)

    def clean(self):
        dados = super().clean()
        if not dados.get('unidade') and not (dados.get('nome_nova') or '').strip():
            raise forms.ValidationError('Escolha uma unidade ou informe o nome da unidade nova.')
        return dados


class PropriedadeForm(forms.ModelForm):
    class Meta:
        model = Propriedade
        fields = ['nome', 'municipio', 'localidade', 'area_ha', 'condicao', 'car', 'observacoes']
        localized_fields = ['area_ha']
        widgets = {'area_ha': AREA, 'observacoes': forms.Textarea(attrs={'rows': 2})}


class TalhaoForm(forms.ModelForm):
    class Meta:
        model = Talhao
        fields = ['nome', 'area_ha', 'observacoes']
        localized_fields = ['area_ha']
        widgets = {'area_ha': AREA}

    def __init__(self, *args, propriedade, **kwargs):
        super().__init__(*args, **kwargs)
        self.propriedade = propriedade

    def clean_nome(self):
        nome = ' '.join(self.cleaned_data['nome'].split())
        if Talhao.objects.filter(propriedade=self.propriedade, nome__iexact=nome).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Já existe um talhão com este nome nesta propriedade.')
        return nome


class RepresentanteForm(_ComCPF):
    class Meta:
        model = Representante
        fields = ['nome', 'relacao', 'cpf', 'telefone']
        widgets = {'telefone': TELEFONE}


class DocumentoForm(forms.ModelForm):
    class Meta:
        model = DocumentoCooperado
        fields = ['tipo', 'descricao', 'validade', 'arquivo']
        widgets = {'validade': DATA, 'arquivo': forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})}
        help_texts = {'arquivo': 'PDF ou foto (JPG/PNG), até 10 MB.'}


class SetorForm(forms.ModelForm):
    class Meta:
        model = Setor
        fields = ['nome', 'descricao', 'coordenador', 'auxiliares', 'ativo']
        widgets = {'auxiliares': forms.SelectMultiple(attrs={'size': 6})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ativos = Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO)
        self.fields['coordenador'].queryset = ativos
        self.fields['auxiliares'].queryset = ativos
        self.fields['auxiliares'].help_text = 'Segure Ctrl (ou Cmd) para marcar mais de um.'

    def clean(self):
        dados = super().clean()
        if dados.get('coordenador') and dados['coordenador'] in (dados.get('auxiliares') or []):
            raise forms.ValidationError('O coordenador não pode ser também auxiliar do mesmo setor.')
        return dados


class AdmissaoForm(_ComCPF):
    class Meta:
        model = Admissao
        fields = ['nome', 'cpf', 'nascimento', 'telefone', 'email', 'municipio', 'caf_numero', 'caf_validade',
                  'setor', 'assistido', 'proposta_em']
        widgets = {'nascimento': DATA, 'caf_validade': DATA, 'proposta_em': DATA, 'telefone': TELEFONE,
                   'municipio': forms.Select(choices=[('', '---------')] + [(m, m) for m in AREA_DE_ACAO])}

    cpf = forms.CharField(label='CPF', max_length=14,
                          widget=forms.TextInput(attrs={'inputmode': 'numeric', 'placeholder': '000.000.000-00'}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['setor'].queryset = Setor.objects.filter(ativo=True)


class DesligamentoForm(forms.ModelForm):
    class Meta:
        model = Desligamento
        fields = ['cooperado', 'tipo', 'motivo', 'pedido_em']
        widgets = {'pedido_em': DATA, 'motivo': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cooperado'].queryset = Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO)
