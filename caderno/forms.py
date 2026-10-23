from django import forms
from django.contrib.auth.models import User

from cooperados.models import Cooperado, Talhao
from pedidos.forms import DATA
from pedidos.perfis import TECNICO

from .models import (Aplicacao, Colheita, Cultura, NotaInsumo, Ocorrencia, Operacao, OperacaoModelo,
                     ResponsavelTecnico, Reuniao)

DECIMAL = forms.TextInput(attrs={'inputmode': 'decimal'})
ARQUIVO = forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})


class CicloForm(forms.Form):
    """Compromisso de plantio (normalmente lançado na reunião de planejamento)."""

    cooperado = forms.ModelChoiceField(queryset=Cooperado.objects.filter(situacao=Cooperado.ATIVO))
    talhao = forms.ModelChoiceField(label='Talhão', queryset=Talhao.objects.filter(ativo=True).select_related(
        'propriedade__unidade'))
    cultura = forms.ModelChoiceField(queryset=Cultura.objects.filter(ativa=True))
    variedade = forms.CharField(label='Variedade/cultivar', max_length=100, required=False)
    area = forms.DecimalField(label='Área (ha)', min_value=0.01, max_digits=8, decimal_places=2, localize=True,
                              widget=DECIMAL)
    plantio_previsto = forms.DateField(label='Plantio previsto', widget=DATA)
    reuniao = forms.ModelChoiceField(label='Reunião', queryset=Reuniao.objects.all(), required=False)
    observacoes = forms.CharField(label='Observações', required=False, widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['talhao'].label_from_instance = (
            lambda t: f'{t.propriedade.unidade} — {t.propriedade} — {t.nome}'
                      + (f' ({t.area_ha:g} ha)' if t.area_ha else ''))


class PlantioForm(forms.Form):
    data = forms.DateField(label='Data do plantio', widget=DATA)
    forma = forms.ChoiceField(choices=[('semente', 'Semeadura'), ('muda', 'Transplante de mudas')])
    origem_material = forms.CharField(label='Origem das sementes/mudas', max_length=200,
                                      help_text='Fornecedor ou "produção própria".')
    material_organico = forms.BooleanField(label='Sementes/mudas orgânicas', required=False)
    variedade = forms.CharField(label='Variedade/cultivar', max_length=100, required=False)
    area = forms.DecimalField(label='Área plantada (ha)', min_value=0.01, max_digits=8, decimal_places=2,
                              localize=True, widget=DECIMAL, required=False)


class AplicacaoForm(forms.ModelForm):
    class Meta:
        model = Aplicacao
        fields = ['data', 'tipo', 'produto', 'principio_ativo', 'dose', 'area', 'alvo', 'carencia', 'receituario',
                  'receituario_arquivo', 'aplicador', 'observacoes']
        localized_fields = ['area']
        widgets = {'data': DATA, 'area': DECIMAL, 'receituario_arquivo': ARQUIVO,
                   'observacoes': forms.Textarea(attrs={'rows': 2})}


class OperacaoForm(forms.ModelForm):
    class Meta:
        model = Operacao
        fields = ['data', 'tipo', 'descricao', 'horas', 'observacoes']
        localized_fields = ['horas']
        widgets = {'data': DATA, 'horas': DECIMAL, 'observacoes': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Serviço de trator entra sozinho, pelo próprio trator.
        self.fields['tipo'].choices = [c for c in self.fields['tipo'].choices if c[0] != 'maquina']


class ColheitaForm(forms.ModelForm):
    class Meta:
        model = Colheita
        fields = ['data', 'quantidade', 'destino', 'observacoes']
        localized_fields = ['quantidade']
        widgets = {'data': DATA, 'quantidade': DECIMAL, 'observacoes': forms.Textarea(attrs={'rows': 2})}


class OcorrenciaForm(forms.ModelForm):
    class Meta:
        model = Ocorrencia
        fields = ['data', 'tipo', 'descricao', 'intensidade', 'foto', 'observacoes']
        widgets = {'data': DATA, 'foto': forms.ClearableFileInput(attrs={'accept': 'image/*'}),
                   'observacoes': forms.Textarea(attrs={'rows': 2})}


class NotaInsumoForm(forms.ModelForm):
    class Meta:
        model = NotaInsumo
        fields = ['data', 'fornecedor', 'numero', 'descricao', 'arquivo']
        widgets = {'data': DATA, 'arquivo': ARQUIVO}


class CulturaForm(forms.ModelForm):
    class Meta:
        model = Cultura
        fields = ['nome', 'sigla', 'produto', 'dias_ate_colheita', 'dias_de_colheita', 'produtividade', 'observacoes',
                  'ativa']
        localized_fields = ['produtividade']
        widgets = {'produtividade': DECIMAL, 'observacoes': forms.Textarea(attrs={'rows': 2})}

    def clean_sigla(self):
        return self.cleaned_data['sigla'].strip().upper()


class OperacaoModeloForm(forms.ModelForm):
    class Meta:
        model = OperacaoModelo
        fields = ['servico', 'dias_antes', 'folga']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['servico'].queryset = self.fields['servico'].queryset.filter(ativo=True)


class ReuniaoForm(forms.ModelForm):
    class Meta:
        model = Reuniao
        fields = ['data', 'titulo', 'ata', 'observacoes']
        widgets = {'data': DATA, 'ata': ARQUIVO, 'observacoes': forms.Textarea(attrs={'rows': 3})}


class ResponsavelForm(forms.ModelForm):
    class Meta:
        model = ResponsavelTecnico
        fields = ['user', 'nome', 'conselho', 'registro', 'telefone', 'email', 'padrao', 'cooperados', 'ativo']
        widgets = {'cooperados': forms.CheckboxSelectMultiple}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Quem tem o perfil "Responsável técnico" (criado em Cadastros → Equipe); o já ligado continua na lista.
        usuarios = User.objects.filter(is_staff=True, equipe__perfil=TECNICO)
        if self.instance.pk:
            usuarios = usuarios | User.objects.filter(pk=self.instance.user_id)
        self.fields['user'].queryset = usuarios.distinct()
        self.fields['user'].label_from_instance = lambda u: u.get_full_name() or u.username
        self.fields['cooperados'].queryset = Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO)
