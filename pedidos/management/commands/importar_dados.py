"""
Importa produtos e clientes de planilhas TSV (colunas separadas por TAB).

    python manage.py importar_dados --produtos dados/produtos.tsv --clientes dados/clientes.tsv

Pode rodar mais de uma vez: o que já existe (mesmo nome) é mantido como está.
Clientes novos recebem a senha provisória e precisam trocá-la no primeiro acesso.
"""

import csv
import re
import unicodedata
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.db import transaction

from pedidos.models import Cliente, Produto

SENHA_PADRAO = 'pedidos0000'
DDD_PADRAO = '51'
PALAVRAS_LIGACAO = {'de', 'da', 'do', 'das', 'dos', 'e'}


def _ler_tsv(caminho):
    with open(caminho, newline='', encoding='utf-8') as arquivo:
        for linha in csv.DictReader(arquivo, delimiter='\t'):
            yield {k.strip().upper(): (v or '').strip() for k, v in linha.items() if k}


def _sem_acento(texto):
    return ''.join(c for c in unicodedata.normalize('NFKD', texto) if not unicodedata.combining(c))


def sugerir_usuario(nome):
    """'E.E.E.M. DR. LUÍZ BASTOS DO PRADO' → 'luiz.bastos.prado'."""
    partes = nome.split()
    while partes and '.' in partes[0]:  # siglas do início: C.E., E.E.E.M., DR.
        partes.pop(0)
    palavras = re.findall(r'[a-z0-9]+', _sem_acento(' '.join(partes)).lower())
    palavras = [p for p in palavras if p not in PALAVRAS_LIGACAO]
    return '.'.join(palavras)[:150] or 'cliente'


def _usuario_livre(base):
    usuario, n = base, 2
    while User.objects.filter(username__iexact=usuario).exists():
        usuario, n = f'{base}{n}', n + 1
    return usuario


def formatar_telefone(ddd, numero):
    digitos = re.sub(r'\D', '', numero)
    if not digitos:
        return ''
    ddd = re.sub(r'\D', '', ddd) or DDD_PADRAO
    meio = 5 if len(digitos) == 9 else 4
    return f'({ddd}) {digitos[:meio]}-{digitos[meio:]}'


def formatar_endereco(linha):
    cep = re.sub(r'\D', '', linha.get('CEP', ''))
    partes = [linha.get('ENDERECO', ''), linha.get('BAIRRO', '')]
    if len(cep) == 8:
        partes.append(f'CEP {cep[:5]}-{cep[5:]}')
    return ' — '.join(p for p in partes if p)


class Command(BaseCommand):
    help = 'Importa produtos e clientes de arquivos TSV (veja a pasta dados/).'

    def add_arguments(self, parser):
        parser.add_argument('--produtos', type=Path)
        parser.add_argument('--clientes', type=Path)
        parser.add_argument('--senha', default=SENHA_PADRAO, help='Senha provisória dos clientes novos.')

    @transaction.atomic
    def handle(self, *args, **opcoes):
        if opcoes['produtos']:
            self._produtos(opcoes['produtos'])
        if opcoes['clientes']:
            self._clientes(opcoes['clientes'], opcoes['senha'])

    def _produtos(self, caminho):
        novos = 0
        for linha in _ler_tsv(caminho):
            nome = ' '.join(linha['NOME'].split())
            if not nome or Produto.objects.filter(nome__iexact=nome).exists():
                continue
            Produto.objects.create(nome=nome, unidade=linha.get('UNIDADE') or 'kg')
            novos += 1
        self.stdout.write(self.style.SUCCESS(f'Produtos: {novos} novos.'))

    def _clientes(self, caminho, senha):
        criados = []
        for linha in _ler_tsv(caminho):
            nome = ' '.join(linha['FANTASIA'].split())
            if not nome or Cliente.objects.filter(nome__iexact=nome).exists():
                continue
            user = User(username=_usuario_livre(sugerir_usuario(nome)))
            user.set_password(senha)
            user.save()
            Cliente.objects.create(
                user=user,
                nome=nome,
                documento=re.sub(r'\D', '', linha.get('CNPJ', '')),
                telefone=formatar_telefone(linha.get('PFONE1', ''), linha.get('FONE1', '')),
                endereco=formatar_endereco(linha),
                trocar_senha=True,
            )
            criados.append((user.username, nome))

        self.stdout.write(self.style.SUCCESS(f'Clientes: {len(criados)} novos (senha provisória: {senha}).'))
        for usuario, nome in criados:
            self.stdout.write(f'  {usuario:<40} {nome}')
