"""Operações que mudam o cadastro dos cooperados. As views só chamam estas funções."""

from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone

from pedidos.servicos import PALAVRAS_LIGACAO, sem_acento, usuario_livre

from .capital import _serializar
from django.core.exceptions import ValidationError

from .models import DocumentoCooperado, UnidadeProdutiva, VinculoUnidade


def sugerir_usuario(nome):
    """'Maria da Silva Souza' → 'maria.souza' (primeiro e último nome, sem acento)."""
    palavras = [p for p in ''.join(c if c.isalnum() else ' ' for c in sem_acento(nome).lower()).split()
                if p not in PALAVRAS_LIGACAO]
    if not palavras:
        palavras = ['cooperado']
    base = palavras[0] if len(palavras) == 1 else f'{palavras[0]}.{palavras[-1]}'
    return usuario_livre(base[:150])


@_serializar('cooperado')
def criar_acesso(cooperado, senha):
    """Cria o login do cooperado com senha provisória (troca obrigatória no primeiro acesso)."""
    if cooperado.user_id:raise ValidationError('Este cooperado já tem acesso.')
    with transaction.atomic():
        partes = cooperado.nome.split(' ', 1)
        user = User(username=sugerir_usuario(cooperado.nome), email=cooperado.email,
                    first_name=partes[0][:150], last_name=partes[1][:150] if len(partes) > 1 else '')
        user.set_password(senha)
        user.save()
        cooperado.user = user
        cooperado.trocar_senha = True
        cooperado.save()
    return user


def nova_senha(cooperado, senha):
    with transaction.atomic():
        cooperado.user.set_password(senha)
        cooperado.user.save()
        cooperado.trocar_senha = True
        cooperado.save(update_fields=['trocar_senha'])


def vincular(cooperado, papel, unidade=None, nome_nova=''):
    """Liga o cooperado a `unidade`, ou a uma unidade nova criada com `nome_nova`."""
    with transaction.atomic():
        if unidade is None:
            unidade = UnidadeProdutiva.objects.create(nome=' '.join(nome_nova.split()))
        return VinculoUnidade.objects.create(cooperado=cooperado, unidade=unidade, papel=papel)


def guardar_documento(documento, usuario):
    """Grava um documento novo. Se o tipo admite um só em vigor, o anterior fica como substituído."""
    with transaction.atomic():
        if documento.tipo in DocumentoCooperado.TIPOS_UNICOS:
            anteriores = DocumentoCooperado.objects.filter(
                cooperado=documento.cooperado, tipo=documento.tipo, substituido_em__isnull=True)
            for anterior in anteriores:  # um a um, para ficar na auditoria
                anterior.substituido_em = timezone.now()
                anterior.save()
        documento.enviado_por = usuario
        documento.save()
    return documento
