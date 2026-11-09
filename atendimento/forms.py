from django import forms
from django.contrib.auth.models import User

from cooperados.models import Cooperado
from pedidos.forms import DATA
from pedidos.models import _validar_arquivo

from .models import Aviso, Solicitacao

ANEXO = forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})


class NovaSolicitacaoForm(forms.Form):
    categoria = forms.ChoiceField(label='Assunto é sobre', choices=[('', '— escolha —')] + Solicitacao.CATEGORIAS)
    assunto = forms.CharField(label='Resumo', max_length=150,
                              help_text='Uma frase. Ex.: Preciso de visita técnica para a estufa.')
    texto = forms.CharField(label='Descrição', widget=forms.Textarea(attrs={'rows': 5}), max_length=5000,
                            help_text='Conte o que precisa, onde e para quando.')
    prioridade = forms.ChoiceField(choices=Solicitacao.PRIORIDADES, initial='normal')
    anexo = forms.FileField(label='Foto ou documento', required=False, widget=ANEXO,
                            validators=[_validar_arquivo], help_text='PDF, JPG ou PNG, até 10 MB.')

    def __init__(self, *args, pela_equipe=False, **kwargs):
        super().__init__(*args, **kwargs)
        if pela_equipe:
            # Registro de um pedido feito por telefone ou pessoalmente.
            self.fields = {'cooperado': forms.ModelChoiceField(
                queryset=Cooperado.objects.exclude(situacao=Cooperado.DESLIGADO)), **self.fields}


class MensagemForm(forms.Form):
    texto = forms.CharField(label='Mensagem', widget=forms.Textarea(attrs={'rows': 3}), max_length=5000,
                            required=False)
    anexo = forms.FileField(label='Anexo', required=False, widget=ANEXO, validators=[_validar_arquivo])


class RespostaEquipeForm(MensagemForm):
    interna = forms.BooleanField(label='Nota interna (o cooperado não vê)', required=False)
    status = forms.ChoiceField(label='Situação', choices=Solicitacao.STATUS)
    responsavel = forms.ModelChoiceField(label='Responsável', required=False,
                                         queryset=User.objects.filter(is_staff=True, is_active=True))
    prazo = forms.DateField(label='Prazo interno', required=False, widget=DATA)
    prioridade = forms.ChoiceField(choices=Solicitacao.PRIORIDADES)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['responsavel'].label_from_instance = lambda u: u.get_full_name() or u.username


    def clean(self):
        dados=super().clean()
        if dados.get('interna') and dados.get('status')!=self.initial.get('status'):
            self.add_error('status','Uma nota interna não muda a situação. Salve a nota mantendo a situação atual e registre a mudança em uma resposta visível separada.')
        return dados


class AvisoForm(forms.ModelForm):
    class Meta:
        model = Aviso
        fields = ['tipo', 'titulo', 'texto', 'evento_em', 'local', 'grupo', 'pede_ciencia', 'anexo']
        widgets = {
            'texto': forms.Textarea(attrs={'rows': 6}),
            'evento_em': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'anexo': ANEXO,
        }

    def clean(self):
        dados = super().clean()
        if dados.get('tipo') == 'convocacao' and not dados.get('evento_em'):
            self.add_error('evento_em', 'Informe a data e a hora da convocação.')
        return dados
