from django import forms
from django.contrib.auth.models import User

from cooperados.models import Cooperado, Propriedade, Talhao
from pedidos.forms import DATA
from pedidos.models import _validar_arquivo
from pedidos.perfis import OPERADOR

from .models import Configuracao, Equipamento, Manutencao, Servico, TipoServico

DECIMAL = forms.TextInput(attrs={'inputmode': 'decimal'})


def _decimal(rotulo, obrigatorio=True, casas=1, **extra):
    return forms.DecimalField(label=rotulo, required=obrigatorio, min_value=0, max_digits=10, decimal_places=casas,
                              localize=True, widget=DECIMAL, **extra)


class SolicitarForm(forms.Form):
    tipo = forms.ModelChoiceField(label='Serviço', queryset=TipoServico.objects.filter(ativo=True),
                                  empty_label='— escolha o serviço —')
    propriedade = forms.ModelChoiceField(queryset=Propriedade.objects.none(), required=False)
    talhao = forms.ModelChoiceField(label='Talhão', queryset=Talhao.objects.none(), required=False)
    area_estimada = _decimal('Área estimada (ha)', obrigatorio=False, casas=2)
    periodo_inicio = forms.DateField(label='A partir de', required=False, widget=DATA)
    periodo_fim = forms.DateField(label='Até', required=False, widget=DATA)
    prioridade = forms.ChoiceField(choices=Servico.PRIORIDADES, initial='normal')
    observacoes = forms.CharField(label='Observações', required=False, max_length=2000,
                                  widget=forms.Textarea(attrs={'rows': 3}),
                                  help_text='Como chegar, o que já foi feito na área, horário melhor.')

    def __init__(self, *args, cooperado=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['tipo'].label_from_instance = lambda t: f'{t} — R$ {t.valor_hora:.2f}/h'.replace('.', ',')
        if cooperado is None:
            # Registro pela equipe: escolhe o cooperado; a regra confere se a propriedade é dele.
            self.fields = {'cooperado': forms.ModelChoiceField(
                queryset=Cooperado.objects.filter(situacao=Cooperado.ATIVO)), **self.fields}
            propriedades = Propriedade.objects.select_related('unidade')
        else:
            propriedades = Propriedade.objects.filter(unidade__cooperados=cooperado).distinct()
        self.fields['propriedade'].queryset = propriedades
        self.fields['talhao'].queryset = (Talhao.objects.filter(propriedade__in=propriedades, ativo=True)
                                          .select_related('propriedade'))
        self.fields['talhao'].label_from_instance = lambda t: f'{t.propriedade} — {t.nome}'


class AgendarForm(forms.Form):
    data = forms.DateField(label='Data', widget=DATA)
    trator = forms.ModelChoiceField(queryset=Equipamento.objects.filter(tipo=Equipamento.TRATOR, ativo=True))
    implemento = forms.ModelChoiceField(queryset=Equipamento.objects.filter(tipo=Equipamento.IMPLEMENTO, ativo=True),
                                        required=False)
    operador = forms.ModelChoiceField(queryset=User.objects.none(), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Operadores primeiro; qualquer um da equipe pode operar.
        self.fields['operador'].queryset = User.objects.filter(is_staff=True, is_active=True).order_by(
            '-equipe__perfil', 'first_name', 'username')
        self.fields['operador'].label_from_instance = lambda u: (
            (u.get_full_name() or u.username) + (' (operador)' if getattr(getattr(u, 'equipe', None), 'perfil', '')
                                                 == OPERADOR else ''))


class ExecucaoForm(forms.Form):
    executado_em = forms.DateField(label='Data do serviço', widget=DATA)
    horimetro_inicial = _decimal('Horímetro inicial')
    horimetro_final = _decimal('Horímetro final')
    area_atendida = _decimal('Área atendida (ha)', obrigatorio=False, casas=2)
    dias = forms.IntegerField(label='Dias na propriedade', min_value=1, max_value=60, initial=1)
    combustivel_litros = _decimal('Combustível (litros)', obrigatorio=False)
    combustivel_valor = _decimal('Combustível (R$)', obrigatorio=False, casas=2,
                                 help_text='Custo da COOPEMA; não é cobrado do cooperado.')
    observacoes = forms.CharField(label='Observações', required=False, max_length=2000,
                                  widget=forms.Textarea(attrs={'rows': 2}))
    foto = forms.FileField(label='Foto', required=False, validators=[_validar_arquivo],
                           widget=forms.ClearableFileInput(attrs={'accept': '.jpg,.jpeg,.png,.pdf'}))


class ConferirForm(forms.Form):
    horas_cobradas = _decimal('Horas cobradas')
    taxa_deslocamento = _decimal('Taxa de deslocamento (R$)', casas=2)
    cobranca = forms.ChoiceField(label='Como cobrar', widget=forms.RadioSelect, choices=[
        (Servico.EXTRATO, 'Descontar no extrato do cooperado'),
        (Servico.A_PARTE, 'Cooperado paga à parte (marcar como pago depois)'),
        (Servico.ISENTO, 'Não cobrar'),
    ], initial=Servico.EXTRATO)
    motivo = forms.CharField(label='Observação', required=False, max_length=250,
                             help_text='Obrigatória se mudar horas ou taxa, se houver divergência, se o cooperado '
                                       'não confirmou ou se não cobrar.')


class EquipamentoForm(forms.ModelForm):
    class Meta:
        model = Equipamento
        fields = ['tipo', 'nome', 'identificacao', 'horimetro', 'revisao_a_cada', 'ativo', 'observacoes']
        localized_fields = ['horimetro', 'revisao_a_cada']
        widgets = {'horimetro': DECIMAL, 'revisao_a_cada': DECIMAL, 'observacoes': forms.Textarea(attrs={'rows': 2})}
        help_texts = {'revisao_a_cada': 'O alerta conta a partir da última revisão registrada com horímetro.'}


class ManutencaoForm(forms.ModelForm):
    class Meta:
        model = Manutencao
        fields = ['tipo', 'inicio', 'fim', 'horimetro', 'custo', 'descricao']
        localized_fields = ['horimetro', 'custo']
        widgets = {'inicio': DATA, 'fim': DATA, 'horimetro': DECIMAL, 'custo': DECIMAL,
                   'descricao': forms.Textarea(attrs={'rows': 2})}

    def clean(self):
        dados = super().clean()
        if dados.get('fim') and dados.get('inicio') and dados['fim'] < dados['inicio']:
            self.add_error('fim', 'O fim é antes do início.')
        return dados


class TipoServicoForm(forms.ModelForm):
    class Meta:
        model = TipoServico
        fields = ['nome', 'valor_hora', 'descricao', 'ativo']
        localized_fields = ['valor_hora']
        widgets = {'valor_hora': DECIMAL}


class ConfiguracaoForm(forms.ModelForm):
    class Meta:
        model = Configuracao
        fields = ['taxa_deslocamento']
        localized_fields = ['taxa_deslocamento']
        widgets = {'taxa_deslocamento': DECIMAL}
