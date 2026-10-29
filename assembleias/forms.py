from django import forms

from caderno.models import Reuniao as Planejamento
from pedidos.forms import DATA
from pedidos.models import _validar_arquivo

from .models import Cooperativa, Encontro, ItemPauta, Modelo, Livro

HORA = forms.TimeInput(attrs={'type': 'time'}, format='%H:%M')


class NovoEncontroForm(forms.Form):
    tipo = forms.ChoiceField(choices=Encontro.TIPOS)
    data = forms.DateField(widget=DATA)
    hora = forms.TimeField(label='Hora de início', required=False, widget=HORA)
    local = forms.CharField(max_length=250, required=False, help_text='Em branco: o endereço da sede.')
    titulo = forms.CharField(label='Título', max_length=200, required=False,
                             help_text='Opcional. Ex.: AGO 2026 — prestação de contas de 2025.')
    extraordinaria = forms.BooleanField(label='Reunião extraordinária', required=False,
                                        help_text='Só nos conselhos. As reuniões ordinárias são mensais (art. 35 e 43).')
    planejamento = forms.ModelChoiceField(label='Reunião de planejamento (caderno de campo)', required=False,
                                          queryset=Planejamento.objects.all(),
                                          help_text='Só para planejamento de plantio: traz os compromissos para a ata.')


class EncontroForm(forms.ModelForm):
    class Meta:
        model = Encontro
        fields = ['titulo', 'data', 'hora', 'hora_fim', 'local', 'extraordinaria', 'convocacao', 'hora_segunda',
                  'hora_terceira', 'convocada_por', 'edital_em', 'ca_deliberou_em', 'aptos', 'presidente_mesa',
                  'secretario_mesa', 'coordenador_contas', 'secretario_contas', 'comissao_ata', 'planejamento']
        widgets = {'data': DATA, 'edital_em': DATA, 'ca_deliberou_em': DATA, 'hora': HORA, 'hora_fim': HORA,
                   'hora_segunda': HORA, 'hora_terceira': HORA, 'comissao_ata': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        e = self.instance
        retirar = []
        if not e.assembleia():
            retirar += ['convocacao', 'hora_segunda', 'hora_terceira', 'aptos', 'ca_deliberou_em', 'comissao_ata']
        if e.tipo != Encontro.AGO:
            retirar += ['coordenador_contas', 'secretario_contas']
        if e.tipo not in Encontro.CONSELHOS:
            retirar += ['extraordinaria']
        if e.tipo != Encontro.PLANEJAMENTO:
            retirar += ['planejamento']
        for campo in retirar:
            del self.fields[campo]
        if e.tipo == Encontro.FISCAL:
            self.fields['presidente_mesa'].label = 'relator'
            self.fields['secretario_mesa'].required = False


class ItemPautaForm(forms.ModelForm):
    class Meta:
        model = ItemPauta
        fields = ['titulo', 'discussao', 'deliberacao', 'favor', 'contra', 'abstencoes', 'exclusiva', 'secreta']
        widgets = {'discussao': forms.Textarea(attrs={'rows': 3}), 'deliberacao': forms.Textarea(attrs={'rows': 3})}


class CooperativaForm(forms.ModelForm):
    class Meta:
        model = Cooperativa
        fields = ['razao_social', 'cnpj', 'sede', 'municipio', 'presidente', 'secretario', 'jornal_edital',
                  'fim_exercicio_mes']


class ModeloForm(forms.ModelForm):
    class Meta:
        model = Modelo
        fields = ['nome', 'corpo', 'pauta_padrao', 'ativo']
        widgets = {'corpo': forms.Textarea(attrs={'rows': 22, 'style': 'font-family:monospace;'}),
                   'pauta_padrao': forms.Textarea(attrs={'rows': 6})}


class AtaAssinadaForm(forms.Form):
    arquivo = forms.FileField(label='Ata assinada (foto ou PDF)', validators=[_validar_arquivo])


class LivroForm(forms.ModelForm):
    class Meta:
        model = Livro
        fields = ['tipo', 'numero', 'formato', 'aberto_em', 'encerrado_em', 'autenticado_em', 'folhas', 'observacoes']
        widgets = {'aberto_em': DATA, 'encerrado_em': DATA, 'autenticado_em': DATA}
