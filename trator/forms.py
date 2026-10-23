from datetime import datetime

from django import forms
from django.utils import timezone
from django.contrib.auth.models import User

from cooperados.models import Cooperado, Propriedade, Talhao
from pedidos.forms import DATA
from pedidos.perfis import OPERADOR

from .models import (Configuracao, Equipamento, Manutencao, PerguntaChecklist, Registro, Servico, TipoServico,
                     validar_foto)

DECIMAL = forms.TextInput(attrs={'inputmode': 'decimal'})


def _hora(texto):
    return datetime.strptime(texto, '%H:%M').time()


def _opcoes_horario(configuracao):
    return [(h.strftime('%H:%M'), h.strftime('%H:%M')) for h in configuracao.horarios()]


def _decimal(rotulo, obrigatorio=True, casas=1, **extra):
    return forms.DecimalField(label=rotulo, required=obrigatorio, min_value=0, max_digits=10, decimal_places=casas,
                              localize=True, widget=DECIMAL, **extra)


class SolicitarForm(forms.Form):
    tipo = forms.ModelChoiceField(label='Serviço', queryset=TipoServico.objects.filter(ativo=True),
                                  empty_label='— escolha o serviço —')
    propriedade = forms.ModelChoiceField(queryset=Propriedade.objects.none(), required=False)
    talhao = forms.ModelChoiceField(label='Talhão', queryset=Talhao.objects.none(), required=False)
    area_estimada = _decimal('Área estimada (ha)', obrigatorio=False, casas=2)
    data_desejada = forms.DateField(label='Data desejada', widget=DATA,
                                    help_text='Pode pedir com antecedência, para qualquer data futura.')
    hora_desejada = forms.TypedChoiceField(label='Horário de início', coerce=_hora)
    data_limite = forms.DateField(label='Pode ser até', required=False, widget=DATA,
                                  help_text='Se puder ser em outro dia, até quando. Ajuda a COOPEMA a montar a agenda.')
    prioridade = forms.ChoiceField(choices=Servico.PRIORIDADES, initial='normal')
    observacoes = forms.CharField(label='Observações', required=False, max_length=2000,
                                  widget=forms.Textarea(attrs={'rows': 3}),
                                  help_text='Como chegar, o que já foi feito na área, horário melhor.')

    def __init__(self, *args, cooperado=None, **kwargs):
        super().__init__(*args, **kwargs)
        configuracao = Configuracao.atual()
        self.fields['hora_desejada'].choices = [('', '— escolha —')] + _opcoes_horario(configuracao)
        self.fields['hora_desejada'].help_text = f'Atendimento {configuracao.descricao_expediente()}.'
        self.fields['data_desejada'].widget.attrs['min'] = timezone.localdate().isoformat()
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
    hora = forms.TypedChoiceField(label='Horário de início', coerce=_hora)
    trator = forms.ModelChoiceField(queryset=Equipamento.objects.filter(tipo=Equipamento.TRATOR, ativo=True))
    implemento = forms.ModelChoiceField(queryset=Equipamento.objects.filter(tipo=Equipamento.IMPLEMENTO, ativo=True),
                                        required=False)
    operador = forms.ModelChoiceField(queryset=User.objects.none(), required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['hora'].choices = [('', '— escolha —')] + _opcoes_horario(Configuracao.atual())
        # Operadores primeiro; qualquer um da equipe pode operar.
        self.fields['operador'].queryset = User.objects.filter(is_staff=True, is_active=True).order_by(
            '-equipe__perfil', 'first_name', 'username')
        self.fields['operador'].label_from_instance = lambda u: (
            (u.get_full_name() or u.username) + (' (operador)' if getattr(getattr(u, 'equipe', None), 'perfil', '')
                                                 == OPERADOR else ''))


def _adicionar_checklist(form, perguntas):
    """Uma pergunta do checklist vira o campo p_<id> do formulário."""
    for p in perguntas:
        if p.tipo == PerguntaChecklist.SIM_NAO:
            campo = forms.ChoiceField(widget=forms.RadioSelect, choices=[('sim', 'Sim'), ('nao', 'Não')])
        elif p.tipo == PerguntaChecklist.NUMERO:
            campo = forms.CharField(max_length=20, widget=forms.TextInput(attrs={'inputmode': 'decimal'}))
        else:
            campo = forms.CharField(max_length=250)
        campo.label, campo.required = p.texto, p.obrigatoria
        form.fields[f'p_{p.pk}'] = campo


class _Checklist:
    def checklist_itens(self):
        return [(p, self[f'p_{p.pk}']) for p in self.perguntas]

    def respostas(self):
        return {str(p.pk): self.cleaned_data.get(f'p_{p.pk}') or '' for p in self.perguntas}


FOTO = forms.ClearableFileInput(attrs={'accept': 'image/*', 'capture': 'environment', 'data-foto': '1'})


class EtapaForm(_Checklist, forms.Form):
    """Registro de uma etapa da OS. As perguntas do checklist entram como campos p_<id>."""

    horimetro = _decimal('Horímetro')
    foto_trator = forms.FileField(label='Foto do trator', validators=[validar_foto], widget=FOTO)
    foto_horimetro = forms.FileField(label='Foto do horímetro', validators=[validar_foto], widget=FOTO)
    latitude = forms.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90,
                                  widget=forms.HiddenInput, error_messages={
                                      'required': 'Sem a localização do GPS. Ative a localização e tente de novo.'})
    longitude = forms.DecimalField(max_digits=9, decimal_places=6, min_value=-180, max_value=180,
                                   widget=forms.HiddenInput)
    precisao = forms.IntegerField(required=False, min_value=0, widget=forms.HiddenInput)
    observacoes = forms.CharField(label='Observações', required=False, max_length=2000,
                                  widget=forms.Textarea(attrs={'rows': 2}))
    # Só no fim do dia
    combustivel_litros = _decimal('Combustível abastecido hoje (litros)', obrigatorio=False)
    combustivel_valor = _decimal('Valor do combustível (R$)', obrigatorio=False, casas=2,
                                 help_text='Custo da COOPEMA; não é cobrado do cooperado.')
    area_atendida = _decimal('Área atendida no serviço todo (ha)', obrigatorio=False, casas=2)
    continua = forms.ChoiceField(label='E agora?', widget=forms.RadioSelect, choices=[
        ('nao', 'Serviço concluído'),
        ('sim', 'Continua no dia seguinte (o trator fica na propriedade)'),
    ])

    def __init__(self, *args, etapa, perguntas, **kwargs):
        super().__init__(*args, **kwargs)
        self.etapa, self.perguntas = etapa, list(perguntas)
        if etapa == Registro.SAIDA:
            self.fields['foto_horimetro'].required = False
        if etapa != Registro.FIM:
            for campo in ('combustivel_litros', 'combustivel_valor', 'area_atendida', 'continua'):
                del self.fields[campo]
        _adicionar_checklist(self, self.perguntas)

    def campos_checklist(self):
        return [self[f'p_{p.pk}'] for p in self.perguntas]



class VistoriaForm(_Checklist, forms.Form):
    """Vistoria da manhã de um equipamento. Horímetro e foto dele só para trator."""

    foto = forms.FileField(label='Foto do equipamento', validators=[validar_foto], widget=FOTO)
    foto_horimetro = forms.FileField(label='Foto do horímetro', validators=[validar_foto], widget=FOTO)
    horimetro = _decimal('Horímetro')
    latitude = forms.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90,
                                  widget=forms.HiddenInput, error_messages={
                                      'required': 'Sem a localização do GPS. Ative a localização e tente de novo.'})
    longitude = forms.DecimalField(max_digits=9, decimal_places=6, min_value=-180, max_value=180,
                                   widget=forms.HiddenInput)
    precisao = forms.IntegerField(required=False, min_value=0, widget=forms.HiddenInput)
    observacoes = forms.CharField(label='Observações', required=False, max_length=2000,
                                  widget=forms.Textarea(attrs={'rows': 2}))

    def __init__(self, *args, equipamento, perguntas, **kwargs):
        super().__init__(*args, **kwargs)
        self.equipamento, self.perguntas = equipamento, list(perguntas)
        self.fields['foto'].label = f'Foto do {equipamento}'
        if equipamento.tipo != Equipamento.TRATOR:
            del self.fields['foto_horimetro'], self.fields['horimetro']
        _adicionar_checklist(self, self.perguntas)


class PerguntaForm(forms.ModelForm):
    class Meta:
        model = PerguntaChecklist
        fields = ['texto', 'tipo', 'na_vistoria', 'na_saida', 'no_inicio', 'no_fim', 'obrigatoria', 'esperada',
                  'bloqueia', 'tipo_equipamento', 'equipamentos', 'servicos', 'ordem', 'ativa']
        widgets = {'servicos': forms.CheckboxSelectMultiple, 'equipamentos': forms.CheckboxSelectMultiple}
        help_texts = {'bloqueia': 'No serviço, não deixa o operador seguir. Na vistoria da manhã, reprova o '
                                  'equipamento: ele fica parado até a COOPEMA liberar.'}

    def clean(self):
        dados = super().clean()
        if not any(dados.get(c) for c in ('na_vistoria', 'na_saida', 'no_inicio', 'no_fim')):
            raise forms.ValidationError('Marque pelo menos um momento (vistoria da manhã, antes de sair, ao começar '
                                        'ou ao terminar).')
        if dados.get('bloqueia') and not dados.get('esperada'):
            self.add_error('esperada', 'Para impedir de continuar, diga qual é a resposta esperada.')
        if dados.get('esperada') and dados.get('tipo') != PerguntaChecklist.SIM_NAO:
            self.add_error('esperada', 'Resposta esperada só vale para perguntas de sim ou não.')
        return dados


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
        fields = ['taxa_deslocamento', 'expediente_inicio', 'expediente_fim', 'pausa_inicio', 'pausa_fim']
        localized_fields = ['taxa_deslocamento']
        widgets = {'taxa_deslocamento': DECIMAL, **{c: forms.TimeInput(attrs={'type': 'time'}, format='%H:%M')
                   for c in ('expediente_inicio', 'expediente_fim', 'pausa_inicio', 'pausa_fim')}}

    def clean(self):
        dados = super().clean()
        inicio, fim = dados.get('expediente_inicio'), dados.get('expediente_fim')
        pausa_inicio, pausa_fim = dados.get('pausa_inicio'), dados.get('pausa_fim')
        if inicio and fim and fim <= inicio:
            self.add_error('expediente_fim', 'O expediente tem que terminar depois de começar.')
        if bool(pausa_inicio) != bool(pausa_fim):
            self.add_error('pausa_fim', 'Informe o começo e o fim do intervalo, ou deixe os dois em branco.')
        elif pausa_inicio and pausa_fim <= pausa_inicio:
            self.add_error('pausa_fim', 'O intervalo tem que terminar depois de começar.')
        return dados
