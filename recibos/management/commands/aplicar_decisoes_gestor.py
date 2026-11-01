"""
Decisões operacionais aprovadas pelo gestor em 01/11/2026 (idempotente; sem --executar só mostra o que faria).

1. Rótulos de grupo da SMED → modalidade operacional (NÃO é o programa fiscal da NF-e, que segue pendente):
   EMEFS→EMEF, EMEIS→EMEI, EJA→EJA, QUILOMBOLAS→Quilombolas, ABEMGRA→Filantrópica I, FILANTRÓPICAS II→Filantrópica II.
2. EMEF Antônio Aires de Almeida: rota 3 na EMEF e na EJA. A escola é indicada pela chave interna (--escola-aires=ID),
   nunca por semelhança de nome; o comando só lista as candidatas para conferência.

Não mexe em preço, NF, programa fiscal, numeração, modelo nem em recibo emitido.
"""
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from recibos import smed_servicos as ss
from recibos.models import Escola, Modalidade, Rede, Rota, normalizar

MOTIVO = 'Decisão do gestor COOPEMA de 01/11/2026'
ROTULOS = {'emef': 'EMEFS', 'emei': 'EMEIS', 'eja': 'EJA', 'quilombolas': 'QUILOMBOLAS',
           'filantropica-i': 'ABEMGRA', 'filantropica-ii': 'FILANTRÓPICAS II'}
ROTA_AIRES = 3


class Command(BaseCommand):
    help = 'Aplica as decisões operacionais aprovadas em 01/11/2026 (rótulos de grupo e rota da Antônio Aires).'

    def add_arguments(self, parser):
        parser.add_argument('--executar', action='store_true', help='grava (sem isto, só mostra)')
        parser.add_argument('--usuario', help='login de quem aplica (fica no histórico)')
        parser.add_argument('--escola-aires', type=int, help='ID interno da EMEF Antônio Aires de Almeida')

    def handle(self, *args, executar=False, usuario=None, escola_aires=None, **_):
        autor = None
        if executar:
            if not usuario:
                raise CommandError('--executar exige --usuario.')
            autor = User.objects.filter(username=usuario, is_active=True).first()
            if autor is None:
                raise CommandError(f'Usuário "{usuario}" não existe ou está inativo.')
        rede = Rede.objects.get(codigo=Rede.MUNICIPAL_GRAVATAI)
        modo = 'EXECUTANDO' if executar else 'SIMULAÇÃO (nada gravado)'
        self.stdout.write(f'== {modo} — {rede} ==')
        with transaction.atomic():
            self.rotulos(rede, autor)
            self.aires(rede, autor, escola_aires)
            if not executar:
                transaction.set_rollback(True)

    def rotulos(self, rede, autor):
        self.stdout.write('1. Rótulos de grupo (mapeamento operacional; programa fiscal da NF-e continua pendente):')
        for codigo, rotulo in ROTULOS.items():
            m = Modalidade.objects.get(rede=rede, codigo=codigo)
            antes = list(m.rotulos_planilha or [])
            if normalizar(rotulo) in {normalizar(r) for r in antes}:
                self.stdout.write(f'   {m} (id {m.pk}): "{rotulo}" já estava — {antes}')
                continue
            if autor:
                ss.confirmar_rotulo(m, rotulo, autor, f'{MOTIVO}: grupo {rotulo} = {m}')
                m.refresh_from_db()
            self.stdout.write(f'   {m} (id {m.pk}): {antes} → {list(m.rotulos_planilha or []) if autor else antes + [rotulo]}')

    def aires(self, rede, autor, escola_id):
        self.stdout.write(f'2. EMEF Antônio Aires de Almeida → rota {ROTA_AIRES} na EMEF e na EJA:')
        candidatas = [e for e in Escola.objects.filter(rede=rede) if 'antonio aires' in normalizar(e.nome)]
        for e in candidatas:
            vinc = ', '.join(f'{v.modalidade.codigo}: vínculo {v.pk} rota {v.rota.numero if v.rota_id else "(da escola)"}'
                             for v in e.vinculos.select_related('modalidade', 'rota'))
            self.stdout.write(f'   candidata id {e.pk} «{e.nome}», rota-padrão '
                              f'{e.rota_padrao.numero if e.rota_padrao_id else "—"}; {vinc or "sem vínculos"}')
        if not candidatas:
            self.stdout.write('   Nenhuma escola cadastrada com esse nome nesta rede: nada a aplicar. Rode de novo depois '
                              'de importar os cadastros.')
            return
        if escola_id is None:
            self.stdout.write('   Informe --escola-aires=ID (chave interna conferida) para aplicar.')
            return
        escola = next((e for e in candidatas if e.pk == escola_id), None)
        if escola is None:
            raise CommandError(f'ID {escola_id} não é nenhuma das candidatas acima.')
        vinculos = {v.modalidade.codigo: v for v in escola.vinculos.select_related('modalidade', 'rota')}
        faltam = [c for c in ('emef', 'eja') if c not in vinculos]
        if faltam:
            raise CommandError(f'{escola}: sem vínculo {", ".join(faltam)}; nada foi alterado.')
        rota = Rota.objects.filter(rede=rede, numero=ROTA_AIRES).first()
        if rota is None:
            raise CommandError(f'A rota {ROTA_AIRES} não existe nesta rede; nada foi alterado.')
        for codigo in ('emef', 'eja'):
            v = vinculos[codigo]
            efetiva = v.rota if v.rota_id else escola.rota_padrao
            if efetiva and efetiva.pk == rota.pk and v.rota_id == rota.pk:
                self.stdout.write(f'   {codigo.upper()} vínculo {v.pk}: já na rota {ROTA_AIRES}')
                continue
            if autor is None:
                self.stdout.write(f'   {codigo.upper()} vínculo {v.pk}: rota {efetiva.numero if efetiva else "—"} → {ROTA_AIRES}')
                continue
            r = ss.definir_rota_do_vinculo(v, rota, autor, f'{MOTIVO}: Antônio Aires {codigo.upper()} na rota {ROTA_AIRES}')
            self.stdout.write(f'   {codigo.upper()} vínculo {v.pk}: rota {r["antes"].numero if r["antes"] else "—"} → '
                              f'{ROTA_AIRES}; entregas movidas {[(e.pk, str(e.data)) for e in r["movidas"]]}; '
                              f'mantidas {[(e.pk, str(e.data), m) for e, m in r["mantidas"]]}')
        self.stdout.write(f'   rota-padrão da escola: {escola.rota_padrao.numero if escola.rota_padrao_id else "—"} (não alterada)')
