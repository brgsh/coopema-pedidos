import re

from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from .models import UNIDADES, Cliente, Contrato, Produto

USUARIO_VALIDO = re.compile(r'^[a-z0-9._-]{3,150}$')


class _ComUsuario(forms.ModelForm):
    """Campos de login (usuário, e-mail, senha) para formulários que criam/editam um User."""

    usuario = forms.CharField(
        label='Usuário (login)', max_length=150,
        help_text='Letras minúsculas, números, ponto, hífen ou sublinhado. Ex.: joao.silva',
    )
    email = forms.EmailField(label='E-mail', required=False)
    senha = forms.CharField(
        label='Senha', required=False,
        help_text='Sugerida pelo sistema; pode trocar. Você verá a senha de novo na próxima tela.',
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields['usuario'].initial = user.username
            self.fields['email'].initial = user.email
            del self.fields['senha']  # senha de quem já existe muda pelo botão "gerar nova senha"
        else:
            self.fields['senha'].required = True

    def clean_usuario(self):
        usuario = self.cleaned_data['usuario'].strip().lower()
        if not USUARIO_VALIDO.match(usuario):
            raise forms.ValidationError('Use de 3 a 150 caracteres: letras minúsculas, números, ponto, hífen ou sublinhado.')
        outros = User.objects.filter(username__iexact=usuario)
        if self.user is not None:
            outros = outros.exclude(pk=self.user.pk)
        if outros.exists():
            raise forms.ValidationError('Este usuário já existe. Escolha outro.')
        return usuario

    def clean_email(self):
        return self.cleaned_data['email'].strip().lower()

    def clean(self):
        dados = super().clean()
        if dados.get('senha'):
            provisorio = User(username=dados.get('usuario', ''), email=dados.get('email', ''))
            try:
                validate_password(dados['senha'], provisorio)
            except forms.ValidationError as erro:
                self.add_error('senha', erro)
        return dados

    def salvar_usuario(self, nome, *, staff=False):
        user = self.user or User(is_staff=staff, is_superuser=staff)
        user.username = self.cleaned_data['usuario']
        user.email = self.cleaned_data['email']
        partes = nome.split(' ', 1)
        user.first_name = partes[0][:150]
        user.last_name = partes[1][:150] if len(partes) > 1 else ''
        if 'senha' in self.cleaned_data and self.cleaned_data['senha']:
            user.set_password(self.cleaned_data['senha'])
        user.save()
        return user


class ClienteForm(_ComUsuario):
    class Meta:
        model = Cliente
        fields = ['nome', 'usuario', 'senha', 'telefone', 'email', 'documento', 'endereco', 'observacoes']
        widgets = {
            'endereco': forms.Textarea(attrs={'rows': 2}),
            'observacoes': forms.Textarea(attrs={'rows': 2}),
            'telefone': forms.TextInput(attrs={'inputmode': 'tel', 'placeholder': '(51) 99999-9999'}),
        }

    def __init__(self, *args, **kwargs):
        instancia = kwargs.get('instance')
        super().__init__(*args, user=instancia.user if instancia else None, **kwargs)

    def save(self, commit=True):
        cliente = super().save(commit=False)
        if self.user is None:
            cliente.trocar_senha = True  # a senha foi definida pelo admin: é provisória
        cliente.user = self.salvar_usuario(cliente.nome)
        cliente.save()
        return cliente


class EquipeForm(_ComUsuario):
    nome = forms.CharField(label='Nome', max_length=300)

    class Meta:
        model = User
        fields = []

    def __init__(self, *args, **kwargs):
        instancia = kwargs.get('instance')
        super().__init__(*args, user=instancia, **kwargs)
        self.order_fields(['nome', 'usuario', 'senha', 'email'])
        if instancia is not None:
            self.fields['nome'].initial = instancia.get_full_name()

    def save(self, commit=True):
        return self.salvar_usuario(self.cleaned_data['nome'].strip(), staff=True)


class ProdutoForm(forms.ModelForm):
    class Meta:
        model = Produto
        fields = ['nome', 'unidade', 'preco_padrao', 'ativo']
        localized_fields = ['preco_padrao']
        widgets = {
            'unidade': forms.TextInput(attrs={'list': 'unidades'}),
            'preco_padrao': forms.TextInput(attrs={'inputmode': 'decimal'}),
        }

    unidades = UNIDADES

    def clean_nome(self):
        nome = ' '.join(self.cleaned_data['nome'].split())
        repetido = Produto.objects.filter(nome__iexact=nome).exclude(pk=self.instance.pk)
        if repetido.exists():
            raise forms.ValidationError('Já existe um produto com este nome.')
        return nome

    def clean_unidade(self):
        return self.cleaned_data['unidade'].strip().lower()

    def clean_preco_padrao(self):
        preco = self.cleaned_data['preco_padrao']
        if preco < 0:
            raise forms.ValidationError('O preço não pode ser negativo.')
        return preco


class ContratoForm(forms.ModelForm):
    copiar_de = forms.ModelChoiceField(
        label='Copiar as cotas de', required=False, queryset=None, empty_label='— começar sem cotas —',
        help_text='Para renovar: traz as escolas, produtos, quantidades e preços de outro contrato.',
    )

    class Meta:
        model = Contrato
        fields = ['nome', 'inicio', 'fim', 'observacoes']
        widgets = {
            'inicio': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'fim': forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d'),
            'observacoes': forms.Textarea(attrs={'rows': 2}),
        }
        help_texts = {'nome': 'Ex.: Chamada Pública 01/2026 — Escolas estaduais'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields['copiar_de']
        else:
            self.fields['copiar_de'].queryset = Contrato.objects.all()

    def clean(self):
        dados = super().clean()
        inicio, fim = dados.get('inicio'), dados.get('fim')
        if inicio and fim and fim < inicio:
            self.add_error('fim', 'O fim da vigência deve ser depois do início.')
        return dados
