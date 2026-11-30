import re

from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from . import perfis
from .models import UNIDADES, Chamada, Cliente, Contrato, MembroEquipe, Pedido, Produto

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

    def salvar_usuario(self, nome, *, staff=False, superuser=None):
        user = self.user or User(is_staff=staff, is_superuser=staff)
        if superuser is not None:
            user.is_superuser = superuser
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
        fields = ['nome', 'usuario', 'senha', 'telefone', 'email', 'documento', 'programa', 'endereco', 'observacoes']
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


_DATA_HTML = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')


class EquipeForm(_ComUsuario):
    nome = forms.CharField(label='Nome', max_length=300)
    perfil = forms.ChoiceField(
        label='Perfil ou cargo', choices=perfis.PERFIS_EQUIPE,
        help_text='Administrador: tudo, inclusive a equipe. Direção, Presidente e Vice-Presidente: gestão. '
                  'Tesoureiro: financeiro. Secretário: atas e cadastro dos cooperados. Conselho Fiscal: só consulta, '
                  'em tudo. Administrativo: pedidos e cadastros. Operador e Responsável técnico: só a sua área.',
    )
    cooperado = forms.ModelChoiceField(
        label='Associado que ocupa o cargo', required=False, queryset=None,
        help_text='Presidente, Vice, Tesoureiro, Secretário e Conselho Fiscal são associados (estatuto, art. 33 e 42). '
                  'Não podem ser parentes entre si até o 2º grau, e ninguém acumula o Conselho de Administração com o '
                  'Fiscal.')
    mandato_inicio = forms.DateField(label='Início do mandato', required=False, widget=_DATA_HTML)
    mandato_fim = forms.DateField(
        label='Fim do mandato', required=False, widget=_DATA_HTML,
        help_text='Em branco: 3 anos (Conselho de Administração) ou 1 ano (Conselho Fiscal) a partir do início.')

    class Meta:
        model = User
        fields = []

    def __init__(self, *args, editor=None, **kwargs):
        instancia = kwargs.get('instance')
        self.editor = editor
        super().__init__(*args, user=instancia, **kwargs)
        self.order_fields(['nome', 'perfil', 'cooperado', 'mandato_inicio', 'mandato_fim', 'usuario', 'senha', 'email'])
        from cooperados.models import Cooperado
        self.fields['cooperado'].queryset = Cooperado.objects.filter(situacao=Cooperado.ATIVO)
        if instancia is not None:
            self.fields['nome'].initial = instancia.get_full_name()
            self.fields['perfil'].initial = perfis.perfil(instancia)
            membro = getattr(instancia, 'equipe', None)
            if membro is not None:
                self.fields['cooperado'].initial = membro.cooperado
                self.fields['mandato_inicio'].initial = membro.mandato_inicio
                self.fields['mandato_fim'].initial = membro.mandato_fim

    def clean_perfil(self):
        novo = self.cleaned_data['perfil']
        if self.user is not None and self.user == self.editor and novo != perfis.ADMINISTRADOR:
            raise forms.ValidationError('Você não pode tirar o próprio perfil de administrador.')
        return novo

    def clean(self):
        """Cargo do estatuto: associado ativo, idade mínima, mandato, e uma pessoa por cargo."""
        dados = super().clean()
        perfil = dados.get('perfil')
        if perfil not in perfis.CARGOS:
            dados['cooperado'] = dados['mandato_inicio'] = dados['mandato_fim'] = None
            return dados
        from . import cargos
        cooperado, inicio = dados.get('cooperado'), dados.get('mandato_inicio')
        rotulo = perfis.NOMES[perfil]
        if cooperado is None:
            self.add_error('cooperado', f'O cargo de {rotulo} é de um associado: escolha o cooperado.')
        else:
            outro = MembroEquipe.objects.filter(cooperado=cooperado).exclude(user=self.user)
            if outro.exists():
                self.add_error('cooperado', f'{cooperado} já ocupa o cargo de {outro.first().get_perfil_display()}. '
                                            'Quem é do Conselho de Administração não pode ser do Fiscal.')
            orgao = cargos.FISCAL if perfil == perfis.CONSELHO_FISCAL else cargos.ADMINISTRACAO
            membro_atual = MembroEquipe.objects.filter(user=self.user).first() if self.user else None
            ignorar = [membro_atual.cooperado_id] if membro_atual and membro_atual.cooperado_id else []
            bloqueios, _ = cargos.impedimentos(cooperado, orgao, ignorar=ignorar)
            for b in bloqueios:
                self.add_error('cooperado', f'Parentesco até o 2º grau impede (Lei 5.764/71, arts. 51 e 56): {b}.')
            if cooperado.suplencias.filter(assumiu_em__isnull=True, encerrado_em__isnull=True).exists() \
                    and perfil != perfis.CONSELHO_FISCAL:
                self.add_error('cooperado', f'{cooperado} é suplente do Conselho Fiscal: não pode ser do Conselho de '
                                            'Administração.')
            if cooperado.nascimento and cargos.idade(cooperado.nascimento) < cargos.IDADE_MINIMA[perfil]:
                self.add_error('cooperado', f'{rotulo} exige no mínimo {cargos.IDADE_MINIMA[perfil]} anos '
                                            f'(estatuto, art. {"6º, b" if perfil == perfis.CONSELHO_FISCAL else "33"}).')
        if inicio is None:
            self.add_error('mandato_inicio', 'Informe quando o mandato começou (data da posse).')
        else:
            dados['mandato_fim'] = dados.get('mandato_fim') or cargos.fim_padrao(perfil, inicio)
            if dados['mandato_fim'] < inicio:
                self.add_error('mandato_fim', 'O fim do mandato é antes do início.')
        ocupantes = [m for m in cargos.ocupantes(perfil) if m.user_id != getattr(self.user, 'pk', None)]
        if perfil == perfis.CONSELHO_FISCAL:
            if len(ocupantes) >= cargos.TITULARES_FISCAL:
                self.add_error('perfil', f'O Conselho Fiscal tem {cargos.TITULARES_FISCAL} titulares '
                                         '(estatuto, art. 42) e já estão todos cadastrados.')
        elif ocupantes:
            nome = ocupantes[0].cooperado or ocupantes[0].user.get_full_name() or ocupantes[0].user.username
            self.add_error('perfil', f'Já há {rotulo}: {nome}. Troque o perfil dessa pessoa antes (fim de mandato) '
                                     'ou bloqueie o acesso dela.')
        return dados

    def save(self, commit=True):
        perfil = self.cleaned_data['perfil']
        # Só o administrador entra no /admin/ do Django.
        user = self.salvar_usuario(self.cleaned_data['nome'].strip(), staff=True,
                                   superuser=perfil == perfis.ADMINISTRADOR)
        MembroEquipe.objects.update_or_create(user=user, defaults={
            'perfil': perfil, 'cooperado': self.cleaned_data['cooperado'],
            'mandato_inicio': self.cleaned_data['mandato_inicio'], 'mandato_fim': self.cleaned_data['mandato_fim']})
        return user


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


DATA = forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d')


class _Vigencia(forms.ModelForm):
    def clean(self):
        dados = super().clean()
        inicio, fim = dados.get('inicio'), dados.get('fim')
        if inicio and fim and fim < inicio:
            self.add_error('fim', 'O fim da vigência deve ser depois do início.')
        return dados


class ChamadaForm(_Vigencia):
    copiar_de = forms.ModelChoiceField(
        label='Renovar a partir de', required=False, queryset=Chamada.objects.all(),
        empty_label='— chamada nova, sem contratos —',
        help_text='Cria um contrato novo (com as datas acima) para cada colégio da chamada escolhida, '
                  'com as mesmas cotas e preços. Os números dos contratos ficam em branco para você preencher.',
    )

    class Meta:
        model = Chamada
        fields = ['nome', 'inicio', 'fim', 'observacoes']
        widgets = {'inicio': DATA, 'fim': DATA, 'observacoes': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            del self.fields['copiar_de']


class ContratoForm(_Vigencia):
    class Meta:
        model = Contrato
        fields = ['cliente', 'chamada', 'numero', 'inicio', 'fim', 'arquivo', 'observacoes']
        widgets = {'inicio': DATA, 'fim': DATA, 'observacoes': forms.Textarea(attrs={'rows': 2}),
                   'arquivo': forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})}
        help_texts = {'inicio': 'Se ficar em branco, usa a da chamada.', 'fim': 'Se ficar em branco, usa a da chamada.'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['cliente'].queryset = Cliente.objects.order_by('nome')
        self.fields['inicio'].required = self.fields['fim'].required = False
        if self.instance.pk:
            self.fields['cliente'].disabled = True

    def clean(self):
        dados = super().clean()
        chamada = dados.get('chamada')
        for campo in ('inicio', 'fim'):
            if not dados.get(campo):
                if chamada:
                    dados[campo] = getattr(chamada, campo)
                else:
                    self.add_error(campo, 'Informe a data (ou escolha uma chamada pública).')
        cliente = dados.get('cliente') or (self.instance.cliente if self.instance.pk else None)
        if cliente and dados.get('inicio') and dados.get('fim') and not self.errors:
            outros = Contrato.objects.filter(cliente=cliente, inicio__lte=dados['fim'], fim__gte=dados['inicio'])
            if self.instance.pk:
                outros = outros.exclude(pk=self.instance.pk)
            conflito = outros.first()
            if conflito:
                raise forms.ValidationError(
                    f'{cliente} já tem o {conflito} vigente de {conflito.inicio:%d/%m/%Y} a {conflito.fim:%d/%m/%Y}, '
                    'que se sobrepõe a estas datas.'
                )
            if chamada and Contrato.objects.filter(chamada=chamada, cliente=cliente).exclude(pk=self.instance.pk).exists():
                raise forms.ValidationError(f'{cliente} já tem um contrato nesta chamada.')
        return dados


class AFForm(forms.ModelForm):
    class Meta:
        model = Pedido
        fields = ['af_numero', 'af_arquivo']
        widgets = {'af_arquivo': forms.ClearableFileInput(attrs={'accept': '.pdf,.jpg,.jpeg,.png'})}
