"""Conselhos do estatuto: composição, suplentes do Conselho Fiscal e parentesco entre associados. Tela do Django."""
from datetime import date

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from cooperados.models import Cooperado, Parentesco

from . import cargos, perfis
from .models import MembroEquipe, SuplenteFiscal
from .perfis import pode, requer


def _data(texto):
    try:
        return date.fromisoformat(texto) if texto else None
    except ValueError:
        return None


@transaction.atomic
def incluir_suplente(cooperado, inicio, fim, usuario):
    if cooperado.situacao != Cooperado.ATIVO:
        raise ValidationError(f'{cooperado} não é associado ativo.')
    if inicio is None:
        raise ValidationError('Informe o início do mandato (data da eleição/posse).')
    fim = fim or cargos.fim_padrao(perfis.CONSELHO_FISCAL, inicio)
    if fim < inicio:
        raise ValidationError('O fim do mandato é antes do início.')
    ativos = cargos.suplentes()
    if len(ativos) >= cargos.SUPLENTES_FISCAL:
        raise ValidationError(f'Já há {cargos.SUPLENTES_FISCAL} suplentes (Lei 5.764/71, art. 56).')
    if any(s.cooperado_id == cooperado.pk for s in ativos):
        raise ValidationError(f'{cooperado} já é suplente.')
    if MembroEquipe.objects.filter(cooperado=cooperado, perfil__in=perfis.CARGOS).exists():
        raise ValidationError(f'{cooperado} já ocupa um cargo do estatuto.')
    if cooperado.nascimento and cargos.idade(cooperado.nascimento) < cargos.IDADE_MINIMA[perfis.CONSELHO_FISCAL]:
        raise ValidationError(f'{cooperado} não tem a idade mínima para o Conselho Fiscal.')
    bloqueios, avisos = cargos.impedimentos(cooperado, cargos.FISCAL)
    if bloqueios:
        raise ValidationError(['Parentesco até o 2º grau impede (Lei 5.764/71, art. 56, § 1º):'] + bloqueios)
    ordem = max((s.ordem for s in ativos), default=0) + 1
    s = SuplenteFiscal(cooperado=cooperado, ordem=ordem, mandato_inicio=inicio, mandato_fim=fim)
    s._history_user = usuario
    s.save()
    return s, avisos


@transaction.atomic
def registrar_parentesco(a, b, tipo, usuario, observacao=''):
    if a == b:
        raise ValidationError('Escolha duas pessoas diferentes.')
    if tipo not in dict(Parentesco.TIPOS):
        raise ValidationError('Escolha o tipo de parentesco.')
    if Parentesco.objects.filter(cooperado=b, parente=a).exists() or Parentesco.objects.filter(cooperado=a, parente=b).exists():
        raise ValidationError(f'O parentesco entre {a} e {b} já está registrado.')
    p = Parentesco(cooperado=a, parente=b, tipo=tipo, observacao=(observacao or '')[:200], registrado_por=usuario)
    p._history_user = usuario
    p.save()
    return p


@requer('assembleias.ver')
def conselhos(request):
    editar = pode(request.user, 'assembleias.configurar') or pode(request.user, 'equipe')
    if request.method == 'POST':
        if not editar:
            raise Http404
        g, acao = request.POST.get, request.POST.get('acao')
        try:
            if acao == 'suplente':
                s, avisos = incluir_suplente(get_object_or_404(Cooperado, pk=g('cooperado')), _data(g('inicio')),
                                             _data(g('fim')), request.user)
                messages.success(request, f'{s} incluído.')
                for a in avisos:
                    messages.warning(request, f'Confira: {a}')
            elif acao in ('assumiu', 'saiu'):
                s = get_object_or_404(SuplenteFiscal, pk=g('suplente'))
                quando = _data(g('data')) or timezone.localdate()
                if acao == 'assumiu':
                    s.assumiu_em = quando
                    messages.success(request, f'{s.cooperado} assumiu como titular: cadastre em Equipe como Conselho '
                                              'Fiscal (com o acesso dele).')
                else:
                    s.encerrado_em = quando
                    messages.success(request, f'{s.cooperado} saiu da suplência.')
                s.observacao = (g('observacao') or s.observacao)[:200]
                s._history_user = request.user
                s.save()
            elif acao == 'parentesco':
                p = registrar_parentesco(get_object_or_404(Cooperado, pk=g('a')), get_object_or_404(Cooperado, pk=g('b')),
                                         g('tipo'), request.user, g('observacao'))
                messages.success(request, f'Parentesco registrado: {p}.')
            elif acao == 'tirar_parentesco':
                p = get_object_or_404(Parentesco, pk=g('parentesco'))
                p._history_user = request.user
                p.delete()
                messages.success(request, 'Parentesco removido.')
            else:
                raise Http404
        except ValidationError as erro:
            for m in erro.messages:
                messages.error(request, m)
        return redirect('conselhos')
    adm = [(perfis.NOMES[p], m) for p in perfis.CARGOS_ADMINISTRACAO for m in cargos.ocupantes(p)]
    return render(request, 'pedidos/conselhos.html', {
        'adm': adm, 'fiscais': cargos.ocupantes(perfis.CONSELHO_FISCAL), 'suplentes': cargos.suplentes(),
        'problemas': cargos.conferencia(), 'editar': editar, 'tipos': Parentesco.TIPOS,
        'parentescos': Parentesco.objects.select_related('cooperado', 'parente').order_by('cooperado__nome'),
        'cooperados': Cooperado.objects.filter(situacao=Cooperado.ATIVO).order_by('nome'),
        'antigos': SuplenteFiscal.objects.exclude(assumiu_em__isnull=True, encerrado_em__isnull=True)
                   .select_related('cooperado')[:20]})
